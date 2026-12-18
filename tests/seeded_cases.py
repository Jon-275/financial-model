"""Build seeded, stratified funding years for H3-2 and check the walk on each against the test-side oracles.

A case is a recorded, constructed or state-variant year (``test_risk_h3_jump_inventory.years``)
with a few facts changed so that the year's first paying request lands near one target:

- ``jump`` and ``knot``: the end of a piece of the year's schedules, with or without a declared jump;
- ``exhaustion``: the brokerage or traditional account used up; ``roth layer``: a Roth access
  layer used up (``reference.legal_requests.exhaustion_points``);
- ``mandatory``: the forced distribution itself; ``interior``: any draw between it and capacity.

The required spending is moved so that the margin at a point next to the target is a chosen
offset (the margin falls one for one with spending), and a case aimed at ``unfunded`` sets the
margin at capacity below zero. ``yielding`` cases give a brokerage account of at least $100 a yield
(interest 0.5% to 6% and dividends up to 4% of its value), so a sale moves its interest and
dividends (H2); others carry none. ``small`` cases cut the accounts to
at most $300 of discretionary draw so every cent can be swept.

A case is named by its recipe (``Recipe``), which rebuilds it without the generator: kept
failing seeds are stored as recipes in ``reference/walk_seeds.json`` and run first.

Strata (design CP2 part 3, section 5): state quote x target x yielding or not x outcome
(``funded``, ``unfunded``, ``between dollars``). The outcome is read from the answer, not
from the aim. All data is fictional.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Any

import jump_inventory
import schedule_cases
from reference.legal_requests import (
    Edge, Point, cent_jumps, exhaustion_points, first_legal, is_legal, legal_set, pays,
)
from risk_engine.funding import FundingResult, solve_funding_counted
from risk_engine.funding_direct import Selection
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.quote_local import local_quote
from risk_engine.schedule import NeedsReview

# Named classes of disagreement found by the seeded cases, each with the seed that first showed it.
# A case in a named class is counted and named, never passed silently; an expected-failure test
# in ``test_risk_seeded_cases`` holds each class's seed until the class is fixed.
W1 = ('W1 the walk sends a fundable year to review: the root sits on a legal request whose margin rounds just below '
      'the paying line, and the walk reads the paying window as closed')
NEAR_TIE = 1e-8
W2 = 'W2 the walk posts an edge cent at a declared jump where the margin does not jump'
E1 = 'E1 the whole-dollar enumerator misses a crossing of a stepping rule that the walk and the quote show'
KNOWN = (W1, W2, E1)

TARGETS = ('jump', 'knot', 'exhaustion', 'roth layer', 'mandatory', 'interior')
OUTCOMES = ('funded', 'unfunded', 'between dollars')
SMALL = 300.0
WINDOW = 50
CENT_WINDOW = 5.0
OFFSETS = (0.0, 1e-10, -5e-10, 0.003, -0.003, 0.2, -0.2, 1.0)
NUDGES = (0.0, 0.004, -0.004, 0.01, -0.01, 0.5, -0.5)


@dataclass(frozen=True)
class Recipe:
    """What a case is made of: the base year and every fact changed, enough to rebuild it exactly."""

    seed: int
    base: str
    target: str
    yielding: bool
    small: bool
    taxable: float
    traditional: float
    interest: float
    dividends: float
    spending: float

    def as_json(self) -> dict[str, Any]:
        """Return the recipe as JSON: floats as hex, so a rebuilt case is the same case by bits."""
        found: dict[str, Any] = {}
        for name, value in vars(self).items():
            found[name] = value.hex() if isinstance(value, float) else value
        return found

    @classmethod
    def from_json(cls, entry: dict[str, Any]) -> Recipe:
        """Rebuild a recipe stored by ``as_json``."""
        return cls(**{name: float.fromhex(value) if isinstance(value, str) and name not in ('base', 'target')
                      else value for name, value in entry.items()})


@dataclass(frozen=True)
class Case:
    """One seeded year, ready to solve."""

    recipe: Recipe
    state: str
    year: schedule_cases.Year
    access: tuple[float, ...]


@dataclass
class Checked:
    """What one case's checks found: its stratum, its answer and every problem, each named."""

    case: Case
    outcome: str = ''
    draw: float = 0.0
    problems: list[str] = field(default_factory=list)
    allowance: list[str] = field(default_factory=list)
    known: list[tuple[str, str]] = field(default_factory=list)
    swept_cents: int = 0
    probe_gap: float = 0.0

    @property
    def stratum(self) -> tuple[str, str, bool, str]:
        """Return (state quote, target, yielding, outcome)."""
        recipe = self.case.recipe
        return self.case.state, recipe.target, recipe.yielding, self.outcome


@cache
def pool() -> tuple[schedule_cases.Year, ...]:
    """Return every base year that has something to draw: recorded, constructed and the state-quote variants."""
    from test_risk_h3_jump_inventory import years
    return tuple(year for year in years() if year.facts.allocation.capacity > year.facts.allocation.mandatory)


@cache
def by_name() -> dict[str, schedule_cases.Year]:
    """Return the base years by ``'household year'``."""
    return {f'{year.household} {year.year}': year for year in pool()}


@cache
def by_state() -> dict[str, tuple[schedule_cases.Year, ...]]:
    """Return the base years grouped by state quote, in pool order."""
    grouped: dict[str, list[schedule_cases.Year]] = {}
    for year in pool():
        grouped.setdefault(jump_inventory.state_quote(year.tax), []).append(year)
    return {state: tuple(years) for state, years in grouped.items()}


def access_of(year: schedule_cases.Year) -> tuple[float, ...]:
    """Return the year's Roth access by layer (none for a constructed year)."""
    return jump_inventory.year_access(year)


def points_of(facts: QuoteFacts, access: tuple[float, ...]) -> tuple[Point, ...]:
    """Return the year's exhaustion points from its account facts, by the reference's own code."""
    cash = facts.cash
    return exhaustion_points(taxable=cash.taxable_available, traditional=cash.traditional_available,
                             roth=cash.roth_available, mandatory=cash.mandatory, headroom=cash.headroom,
                             order=cash.order, access=access)


def piece_ends(facts: QuoteFacts, convert: bool, limit: int = 400) -> tuple[list[float], list[float]]:
    """Return the piece ends of one pass inside (M, capacity): (with a declared jump, without one).

    Used only to aim a case; the checks never read it.
    """
    allocation = facts.allocation
    pos, jumps, knots = allocation.mandatory, [], []
    for _ in range(limit):
        local = local_quote(facts, pos, convert)
        end = pos + local.distance
        if not end < allocation.capacity:
            break
        (jumps if any(change.jump for change in local.changes) else knots).append(end)
        pos = end
    return jumps, knots


def build(recipe: Recipe) -> Case:
    """Rebuild a case from its recipe."""
    base = by_name()[recipe.base]
    access = access_of(base)
    cash, income = base.cash, base.income
    if recipe.small:
        access = ()
        cash = replace(cash, taxable_available=recipe.taxable, traditional_available=recipe.traditional,
                       opening_traditional=max(cash.opening_traditional, recipe.traditional), roth_available=0.0,
                       roth_access=(), opening_brokerage_basis=None if cash.opening_brokerage_basis is None
                       else min(cash.opening_brokerage_basis, recipe.taxable * cash.basis_ratio))
    income = replace(income, investment_interest=recipe.interest, qualified_dividends=recipe.dividends)
    cash = replace(cash, required_spending=recipe.spending)
    year = replace(base, income=income, cash=cash)
    return Case(recipe, jump_inventory.state_quote(base.tax), year, access)


def _margin(facts: QuoteFacts, draw: float, convert: bool) -> float:
    """Return the plain margin of one draw."""
    return float(quote_cash(facts, draw, convert).margin)


def generate(seed: int) -> Case | None:
    """Make the case of one seed, or ``None`` when its stratum has no base year that holds the target.

    Seeds cycle through the state quotes, then the targets, then yielding or not, so any run of
    ``2 x states x targets`` seeds visits every (state, target, yielding) cell once.
    """
    states = sorted(by_state())
    state = states[seed % len(states)]
    target = TARGETS[(seed // len(states)) % len(TARGETS)]
    yielding = (seed // (len(states) * len(TARGETS))) % 2 == 1
    rng = random.Random(f'h3-2 seed {seed}')
    candidates = [base for base in by_state()[state] if target in kinds(base) and (
        not yielding or base.cash.taxable_available >= 100.0)]
    rng.shuffle(candidates)
    small = rng.random() < 0.1
    for base in candidates[:20]:
        found = _aim(base, target, yielding, small, rng, seed)
        if found is not None:
            return found
    return None


@cache
def kinds(base: schedule_cases.Year) -> frozenset[str]:
    """Return the target kinds a base year holds as recorded (a yield or a cut can still remove one)."""
    facts = base.facts
    try:
        jumps, knots = piece_ends(facts, facts.conversion)
    except NeedsReview:
        return frozenset()
    low, high = facts.allocation.mandatory, facts.allocation.capacity
    names = {point.name.split('_')[0] for point in points_of(facts, access_of(base)) if low < point.draw < high}
    found = {'mandatory', 'interior'}
    found |= {'jump'} if jumps else set()
    found |= {'knot'} if knots else set()
    found |= {'exhaustion'} if names & {'brokerage', 'traditional'} else set()
    found |= {'roth layer'} if 'roth' in names and any(point.name.startswith('roth_layer') and low < point.draw < high
                                                       for point in points_of(facts, access_of(base))) else set()
    return frozenset(found)


def _aim(base: schedule_cases.Year, target: str, yielding: bool, small: bool, rng: random.Random,
         seed: int) -> Case | None:
    """Try to aim one base year at the target; return the case, or ``None`` when the year has no such target."""
    cash = base.cash
    mandatory = float(cash.mandatory)
    taxable, traditional = float(cash.taxable_available), float(cash.traditional_available)
    if small:
        room = rng.uniform(5.0, SMALL)
        share = rng.random() if taxable > 0 else 0.0
        taxable = round(min(taxable, room * share), 2)
        traditional = mandatory + max(0.0, min(traditional - mandatory, room - taxable))
    interest = round(taxable * rng.uniform(0.005, 0.06), 2) if yielding else 0.0
    dividends = round(taxable * rng.uniform(0.0, 0.04), 2) if yielding else 0.0
    plain = Recipe(seed, f'{base.household} {base.year}', target, yielding, small, taxable, traditional, interest,
                   dividends, float(cash.required_spending))
    try:
        case = _built(plain)
    except ValueError:
        # A Kansas return refuses less interest than its U.S. obligation interest: keep the year's own at least.
        income = base.income
        plain = replace(plain, interest=max(interest, float(income.investment_interest)),
                        dividends=max(dividends, float(income.qualified_dividends)))
        try:
            case = _built(plain)
        except ValueError:
            return None
    facts = case.year.facts
    convert, allocation = facts.conversion, facts.allocation
    low, high = allocation.mandatory, allocation.capacity
    if not high > low:
        return None
    try:
        aims = _targets(facts, convert, case.access, target, rng)
    except NeedsReview:
        return None
    if not aims:
        return None
    at = rng.choice(aims)
    if rng.random() < 0.25:
        point, offset = high, -round(rng.uniform(0.001, 30.0), 3)
    else:
        point = min(high, max(low, at + rng.choice(NUDGES)))
        if rng.random() < 0.2 and low <= round(point) <= high:
            point = float(round(point))  # a root on a whole dollar, as whole-dollar plans make
        offset = rng.choice(OFFSETS)
    spending = float(cash.required_spending) + _margin(facts, point, convert) - offset
    if rng.random() < 0.7:
        spending = round(spending, 2)
    return build(replace(plain, spending=spending))


def _built(recipe: Recipe) -> Case:
    """Build a case and its quote facts, so a refused fact raises here."""
    case = build(recipe)
    case.year.facts
    return case


def _targets(facts: QuoteFacts, convert: bool, access: tuple[float, ...], target: str,
             rng: random.Random) -> list[float]:
    """Return the draws of one target kind in the year's discretionary range."""
    low, high = facts.allocation.mandatory, facts.allocation.capacity
    if target == 'mandatory':
        return [low]
    if target == 'interior':
        return [rng.uniform(low, high)]
    if target in ('jump', 'knot'):
        jumps, knots = piece_ends(facts, convert)
        return jumps if target == 'jump' else knots
    points = points_of(facts, access)
    wanted = ('roth_layer',) if target == 'roth layer' else ('brokerage', 'traditional')
    return [point.draw for point in points if point.name.startswith(wanted) and low < point.draw < high]


def total(posted: float, mandatory: float) -> float:
    """Return a posted request as a total draw: the engine posts the forced distribution as 0."""
    return mandatory if posted == 0.0 else posted


def check(case: Case, *, solve: Callable[..., tuple[FundingResult, tuple[Selection, ...]]] = solve_funding_counted,
          probe: bool = False) -> Checked:
    """Solve the case with the walk and hold it to the enumerator, the cent oracle and the plain quote.

    C1 the walk equals the whole-dollar enumerator (``jump_inventory.legal_answer``) by hex:
       request, status and pass; C2 (I3) against the cent oracle's first paying point ``c``:
       an unfunded oracle means an unfunded walk; a funded one means the walk's request is at
       or after ``c`` and no whole dollar or exhaustion point from ``c`` up to it pays; C3 no
       whole dollar in the $50 before a funded request pays, and in an unfunded pass none
       within $50 of the best failed request beats it, nor ties it earlier; C4 zero bisection
       and zero cent searches; C5 no review; C6 the cent sweep from $5 before ``c`` to ``c``
       agrees with ``c``; C7 a small case equals the reference's whole legal set over every cent,
       its jumps read from the cent sweep; C9 (I1) the posted request is legal with its jumps
       judged from the quote; with ``probe``, C8 each piece's midpoint is predicted within the
       year's check tolerance. A disagreement of a named class (``KNOWN``) is kept in ``known``.
    """
    year, checked = case.year, Checked(case)
    facts = year.facts
    mandatory = float(facts.allocation.mandatory)
    legal = jump_inventory.legal_answer(year.tax, year.income, year.cash, exact=year.exact, access=case.access)
    try:
        result, passes = solve(year.tax, year.income, year.cash, exact=year.exact)
    except NeedsReview as review:
        checked.outcome = 'review'
        tie = float(quote_cash(facts, total(legal.lower, mandatory), legal.convert).margin) if legal.funded else 0.0
        if legal.funded and -1e-9 - NEAR_TIE <= tie < -1e-9:
            checked.known.append((W1, f'{review}; the enumerator funds {legal.draw!r}, the request below fails by '
                                      f'{tie!r}'))
        else:
            checked.problems.append(f'C5 the walk needs review: {review}')
        return checked
    except ValueError as refused:
        checked.outcome = 'review'
        checked.problems.append(f'C5 the settlement refuses the walk\'s answer: {refused}')
        return checked
    chosen = passes[-1]
    draw = total(float(result.requested_draw), mandatory)
    checked.draw = draw
    quote = lambda amount: _margin(facts, amount, chosen.convert)  # noqa: E731
    points = points_of(facts, case.access)
    flat = not _legal_by_quote(draw, facts, points, quote)
    if flat:
        if draw in chosen.points:
            checked.known.append((W2, f'C9 the walk posts {draw!r}, a listed edge where the quote shows no jump'))
        else:
            checked.problems.append(f'C9 the walk posts {draw!r}, not a legal request by the quote')
    if (float(result.requested_draw).hex(), result.status, chosen.convert) != (
            legal.draw.hex(), 'Funded' if legal.funded else 'Unfunded', legal.convert):
        text = (f'C1 walk {float(result.requested_draw)!r} {result.status} pass {chosen.convert} but '
                f'the enumerator {legal.draw!r} funded={legal.funded} pass {legal.convert}')
        missed = (not flat and draw != math.floor(draw) and result.status == 'Funded' and legal.funded
                  and chosen.convert == legal.convert and draw < total(legal.draw, mandatory) and pays(quote(draw)))
        if flat:
            pass
        elif missed:
            checked.known.append((E1, text))
        else:
            checked.problems.append(text)
    if any(p.counters.bisection_steps or p.counters.cent_searches for p in passes):
        checked.problems.append('C4 the walk bisected or searched cents')
    oracle = jump_inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact, access=case.access)
    cent = total(float(oracle.draw), mandatory)
    funded = result.status == 'Funded'
    checked.outcome = 'funded' if funded else 'unfunded'
    if oracle.funded and oracle.convert != chosen.convert:
        checked.outcome = 'between dollars'
    elif oracle.funded:
        if not funded or draw > max(cent, float(math.ceil(cent))):
            checked.outcome = 'between dollars'
        if funded:
            checked.problems += _from_c(quote, cent, draw, points, checked.allowance)
        checked.problems += _sweep_to_c(quote, cent, mandatory, checked.allowance)
        checked.swept_cents += int(min(CENT_WINDOW, cent - mandatory) * 100) + 1
    elif not oracle.funded and funded:
        _before_c('C2 the walk funds', draw, quote(draw), math.inf, checked.problems, checked.allowance)
    checked.problems += _window(quote, draw, funded, mandatory, facts.allocation.capacity)
    if case.recipe.small:
        found, swept = _small(facts, case.access, year.exact, draw, funded, chosen.convert)
        if flat:
            checked.known += [(W2, text) for text in found]
        else:
            checked.problems += found
        checked.swept_cents += swept
    if probe:
        checked.probe_gap = _midpoints(facts, chosen.convert, checked.problems)
    return checked


def _legal_by_quote(draw: float, facts: QuoteFacts, points: tuple[Point, ...], quote: Callable[[float], float]) -> bool:
    """C9 (I1): the posted request is legal, its jumps judged from the quote at adjacent cents, not from any list."""
    allocation = facts.allocation
    return is_legal(draw, mandatory=float(allocation.mandatory), capacity=float(allocation.capacity),
                    exhaustion=points, quote=quote)


def _before_c(what: str, amount: float, margin: float, cent: float, problems: list[str], allowance: list[str]) -> None:
    """Name a point before the oracle's ``c`` that pays: inside the -1e-9 allowance it is counted, else a problem.

    The cent oracle keeps strict zero (``margin >= 0``); the walk and the enumerators pay from
    the double -1e-9. A point paying only by the allowance is the named difference of the two
    rules (decision record, "The oracle"), never a disagreement and never hidden.
    """
    if margin < 0:
        allowance.append(f'{what} {amount!r} pays inside the allowance ({margin!r}) '
                         f'before the strict oracle\'s {cent!r}')
    else:
        problems.append(f'{what} {amount!r} pays ({margin!r}) before the first paying cent {cent!r}')


def _from_c(quote: Callable[[float], float], cent: float, draw: float, points: Iterable[Point],
            allowance: list[str]) -> list[str]:
    """C2: nothing legal from ``c`` up to the walk's request pays; a request before ``c`` pays by the allowance."""
    problems: list[str] = []
    if draw < cent:
        _before_c('C2 the walk funds', draw, quote(draw), cent, problems, allowance)
    for dollar in range(math.ceil(cent), math.ceil(draw)):
        if cent <= dollar < draw and pays(quote(float(dollar))):
            problems.append(f'C2 the whole dollar {dollar} pays, after c {cent!r} and before the walk\'s {draw!r}')
    for point in points:
        if cent <= point.draw < draw and pays(quote(point.draw)):
            problems.append(f'C2 the exhaustion point {point.name} {point.draw!r} pays before the walk\'s {draw!r}')
    return problems


def _sweep_to_c(quote: Callable[[float], float], cent: float, mandatory: float, allowance: list[str]) -> list[str]:
    """C6: every whole cent from $5 before ``c`` up to ``c`` fails (or pays by the allowance only), and ``c`` pays."""
    problems: list[str] = []
    if not pays(quote(cent)):
        problems.append(f'C6 the oracle\'s first paying point {cent!r} does not pay')
    first = max(math.ceil(mandatory * 100), math.ceil((cent - CENT_WINDOW) * 100))
    for count in range(first, math.ceil(cent * 100)):
        amount = count / 100
        margin = quote(amount)
        if mandatory <= amount < cent and pays(margin):
            _before_c('C6 the cent', amount, margin, cent, problems, allowance)
            break
    return problems


def _window(quote: Callable[[float], float], draw: float, funded: bool, mandatory: float,
            capacity: float) -> list[str]:
    """C3: the whole dollars around the walk's request in its own pass."""
    problems = []
    at = quote(draw)
    if funded != pays(at):
        problems.append(f'C3 the request {draw!r} posts funded={funded} but its margin is {at!r}')
    low = max(math.floor(mandatory) + 1, math.ceil(draw) - WINDOW)
    high = math.floor(draw) - 1 if funded else min(math.floor(capacity), math.floor(draw) + WINDOW)
    for dollar in range(low, high + 1):
        amount = float(dollar)
        if amount == draw or not mandatory < amount <= capacity:
            continue
        margin = quote(amount)
        if funded and amount < draw and pays(margin):
            problems.append(f'C3 the whole dollar {dollar} pays before the request {draw!r}')
            break
        if not funded and (margin > at or margin == at and amount < draw):
            problems.append(f'C3 the whole dollar {dollar} ({margin!r}) beats the best failed {draw!r} ({at!r})')
            break
    return problems


def _small(facts: QuoteFacts, access: tuple[float, ...], exact: bool, draw: float, funded: bool,
           convert: bool) -> tuple[list[str], int]:
    """C7: the reference's legal set over every cent of a small domain, jumps from the sweep, equals the walk."""
    allocation = facts.allocation
    mandatory, capacity = float(allocation.mandatory), float(allocation.capacity)
    low, high = math.ceil(mandatory * 100), math.floor(capacity * 100)
    passes = (facts.conversion, False) if facts.conversion and not exact else (facts.conversion,)
    answer: tuple[float, float, bool] = (0.0, 0.0, False)
    used = passes[0]
    for used in passes:
        quote = lambda amount, used=used: _margin(facts, amount, used)  # noqa: E731
        edges = [Edge((below + 0.5) / 100) for below, _, _ in cent_jumps(quote, low, high)]
        legal = legal_set(mandatory=mandatory, capacity=capacity, exhaustion=points_of(facts, access), jumps=edges)
        answer = first_legal(quote, legal)
        if answer[2]:
            break
    problems = []
    if (float(answer[0]).hex(), answer[2], used) != (draw.hex(), funded, convert):
        problems.append(f'C7 the reference over every cent gives {answer[0]!r} funded={answer[2]} pass {used}, '
                        f'the walk {draw!r} funded={funded} pass {convert}')
    return problems, (high - low + 1) * len(passes)


def _midpoints(facts: QuoteFacts, convert: bool, problems: list[str]) -> float:
    """C8: each piece's prediction at its midpoint against the plain margin; return the largest gap."""
    tolerance = schedule_cases.tolerance(facts)
    allocation = facts.allocation
    pos, worst = allocation.mandatory, 0.0
    for _ in range(400):
        local = local_quote(facts, pos, convert)
        end = min(pos + local.distance, allocation.capacity)
        if end - pos > 0.002:
            half = (end - pos) / 2
            value, slope, curve = local.piece
            gap = abs(_margin(facts, pos + half, convert) - (value + slope * half + curve * half * half))
            worst = max(worst, gap)
            if gap > tolerance:
                problems.append(f'C8 the midpoint of the piece at {pos!r} is off its prediction by {gap!r}')
                break
        if not end < allocation.capacity:
            break
        pos = end
    return worst
