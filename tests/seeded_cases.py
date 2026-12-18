"""Build seeded, stratified funding years for H3-2 and check the walk on each against the test-side oracles.

A case is a recorded, constructed or state-variant year (``test_risk_h3_jump_inventory.years``)
with a few facts changed so that the year's first paying request lands near one target:

- ``jump`` and ``knot``: the end of a piece of the year's schedules, with or without a declared jump;
- ``staircase``: the end of a California exemption step; ``quadratic``: inside a curved piece;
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

Strata (nightly design N8, amending design CP2 part 3, section 5): state quote x intended target
x yielding or not, from the pinned table ``STRATA``. ``derive`` gives a seed its stratum from
inputs only (master seed 2026, the table, ``GENERATOR_VERSION``). Building the case then aims a
base year with the engine's quote; a seed with no case is counted by reason, never dropped
silently. The outcome (funded, unfunded, between dollars, review) is read from the answer and
counted per stratum. No base year of the pool has a falling piece (held by test), so no case
reaches a paying window between dollars on a falling margin: only the synthetic margins of
``test_risk_funding_direct`` hold the 'assume rising' defect. All data is fictional.
"""

from __future__ import annotations

import itertools
import math
import random
from collections import Counter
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
# in ``test_risk_seeded_cases`` holds each class's seed until the class is fixed. W1, W2, E1 and E2
# are fixed (fix/cp2-walk-w1-w2): their classes stay, so a case that falls in one again is named,
# and red, because no seed is pinned to them any more. W3 is open.
W1 = ('W1 the walk sends a fundable year to review: the root sits on a legal request whose margin rounds just below '
      'the paying line, and the walk reads the paying window as closed')
NEAR_TIE = 1e-8
W2 = 'W2 the walk posts an edge cent at a declared jump where the margin does not jump'
W3 = ('W3 the walk lists a jump\'s edge cents one cent late: the local quote puts a knot that sits on a whole cent a '
      'rounding error past it, and the walk passes the paying edge cent below the jump')
E1 = 'E1 the whole-dollar enumerator misses a crossing of a stepping rule that the walk and the quote show'
E2 = ('E2 the whole-dollar enumerator posts an edge cent at a declared jump where the margin does not jump '
      '(W2 in the enumerator); the walk posts the next legal request by the quote')
KNOWN = (W1, W2, W3, E1, E2)

TARGETS = ('jump', 'knot', 'exhaustion', 'roth layer', 'mandatory', 'interior', 'quadratic', 'staircase')
STAIRCASE = 'CaliforniaExemptionSteps'
# The seed set is a pure function of these three and the stratum table below (nightly design N8).
MASTER_SEED = 2026
GENERATOR_VERSION = 4
# The state quotes of the pool, and the strata no base year can reach. Pinned; ``test_risk_seeded_cases``
# recomputes both from the pool (``by_state``, ``empty_strata``), so the table cannot drift silently.
STATES = ('California continuous', 'California dated', 'California forecast', 'Kansas', 'Kansas shared', 'Missouri',
          'Oregon', 'no tax')
_NONE_OF = {  # target: the states with no base year that holds it, with and without a yield (38 strata in all)
    'jump': ('California continuous', 'Kansas', 'Kansas shared'),
    'roth layer': ('California continuous', 'California dated', 'Kansas'),
    'quadratic': ('California continuous', 'California dated', 'California forecast', 'Kansas', 'Kansas shared',
                  'Oregon'),
    'staircase': ('California continuous', 'Kansas', 'Kansas shared', 'Missouri', 'Oregon', 'no tax'),
}
EMPTY: frozenset[tuple[str, str, bool]] = frozenset(
    {(state, target, yielding) for target, states in _NONE_OF.items() for state in states for yielding in (False, True)}
    | {('California dated', 'jump', True), ('California dated', 'staircase', True)})
STRATA = tuple(cell for cell in itertools.product(STATES, TARGETS, (False, True)) if cell not in EMPTY)
REFUSED_ONCE = "refused, retried with the year's own yield"
UNBUILT = ('no candidate base year', 'every fact refused', 'no aim point', 'needs review')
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


@dataclass(frozen=True)
class Piece:
    """One piece of a pass's margin inside (M, capacity): its ends, its curve, whether it falls, its jump rules."""

    start: float
    end: float
    curve: float
    falling: bool
    jumps: frozenset[str]


def pieces(facts: QuoteFacts, convert: bool, limit: int = 400) -> tuple[Piece, ...]:
    """Return the pieces of one pass from the forced distribution to capacity, by the engine's local quote.

    Used only to aim a case and to name the targets a base year holds; the checks never read it.
    A piece falls when its slope at either end is below zero. ``jumps`` are the rules with a
    declared jump at the piece's end.
    """
    allocation = facts.allocation
    pos, found = allocation.mandatory, []
    for _ in range(limit):
        local = local_quote(facts, pos, convert)
        end = min(pos + local.distance, allocation.capacity)
        _, slope, curve = local.piece
        found.append(Piece(pos, end, curve, slope < 0 or slope + 2 * curve * (end - pos) < 0,
                           frozenset(change.rule for change in local.changes if change.jump)))
        if not end < allocation.capacity:
            break
        pos = end
    return tuple(found)


def piece_targets(facts: QuoteFacts, convert: bool, target: str) -> list[float]:
    """Return the draws of one piece target: a piece end with or without a jump, a staircase step or a curve."""
    capacity = facts.allocation.capacity
    found = pieces(facts, convert)
    if target == 'quadratic':
        return [(piece.start + piece.end) / 2 for piece in found if piece.curve != 0.0 and piece.end - piece.start > 0.01]
    ends = [piece for piece in found if piece.end < capacity]
    if target == 'staircase':
        return [piece.end for piece in ends if STAIRCASE in piece.jumps]
    return [piece.end for piece in ends if bool(piece.jumps) == (target == 'jump')]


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


@dataclass(frozen=True)
class Spec:
    """What a seed asks for, derived from inputs only (nightly design N8): its stratum and whether it is small."""

    seed: int
    state: str
    target: str
    yielding: bool
    small: bool

    @property
    def key(self) -> str:
        """Return the text that seeds this case's random streams: master seed, generator version, seed."""
        return f'{MASTER_SEED} v{GENERATOR_VERSION} {self.seed}'


def derive(seed: int) -> Spec:
    """Derive a seed's stratum and size from the stratum table, the master seed and the generator version.

    A pure function of its inputs: it reads no base year and calls no engine. Seeds cycle
    through ``STRATA``, so any ``len(STRATA)`` seeds in a row visit every stratum once.
    """
    state, target, yielding = STRATA[seed % len(STRATA)]
    small = random.Random(f'{MASTER_SEED} v{GENERATOR_VERSION} {seed} small').random() < 0.1
    return Spec(seed, state, target, yielding, small)


@dataclass
class Attempt:
    """What building one seed's case did: the case, or the reason none was built, and every try counted."""

    spec: Spec
    case: Case | None = None
    reason: str = ''
    tries: Counter[str] = field(default_factory=Counter)
    reviews: list[str] = field(default_factory=list)


def candidates(state: str, target: str, yielding: bool) -> list[schedule_cases.Year]:
    """Return the base years of a stratum: the state's years that hold the target (and $100 to sell, yielding)."""
    return [base for base in by_state().get(state, ()) if target in kinds(base) and (
        not yielding or base.cash.taxable_available >= 100.0)]


def attempt(seed: int) -> Attempt:
    """Build the case of one seed: up to 20 of its stratum's base years are tried in a seeded order.

    A seed without a case has one reason (``UNBUILT``); each try's result is counted, and a
    try that needs review is named, since it is a year the walk could also review.
    """
    spec = derive(seed)
    found = Attempt(spec)
    rng = random.Random(f'{spec.key} aim')
    bases = candidates(spec.state, spec.target, spec.yielding)
    rng.shuffle(bases)
    for base in bases[:20]:
        case = _aim(base, spec, rng, found)
        if case is not None:
            found.case = case
            found.tries['built'] += 1
            return found
    tried = set(found.tries) - {REFUSED_ONCE}
    found.reason = ('no candidate base year' if not bases else 'needs review' if found.reviews
                    else 'every fact refused' if tried == {'refused fact'} else 'no aim point')
    return found


def generate(seed: int) -> Case | None:
    """Return the case of one seed, or ``None`` when none could be built (``attempt`` says why)."""
    return attempt(seed).case


@cache
def kinds(base: schedule_cases.Year) -> frozenset[str]:
    """Return the target kinds a base year holds as recorded (a yield or a cut can still remove one).

    ``falling`` marks a year with a falling piece and ``review`` one whose pieces need review;
    neither is a target, and the stratum test holds both at none in the pool.
    """
    facts = base.facts
    try:
        found_pieces = pieces(facts, facts.conversion)
    except NeedsReview:
        return frozenset({'review'})
    low, high = facts.allocation.mandatory, facts.allocation.capacity
    points = points_of(facts, access_of(base))
    names = {point.name.split('_')[0] for point in points if low < point.draw < high}
    ends = [piece for piece in found_pieces if piece.end < high]
    found = {'mandatory', 'interior'}
    found |= {'jump'} if any(piece.jumps for piece in ends) else set()
    found |= {'knot'} if any(not piece.jumps for piece in ends) else set()
    found |= {'staircase'} if any(STAIRCASE in piece.jumps for piece in ends) else set()
    found |= {'quadratic'} if any(piece.curve != 0.0 and piece.end - piece.start > 0.01
                                  for piece in found_pieces) else set()
    found |= {'falling'} if any(piece.falling for piece in found_pieces) else set()
    found |= {'exhaustion'} if names & {'brokerage', 'traditional'} else set()
    found |= {'roth layer'} if any(point.name.startswith('roth_layer') and low < point.draw < high
                                   for point in points) else set()
    return frozenset(found)


def empty_strata() -> frozenset[tuple[str, str, bool]]:
    """Return the (state, target, yielding) cells no base year of the pool can reach, computed from ``kinds``."""
    return frozenset(cell for cell in itertools.product(sorted(by_state()), TARGETS, (False, True))
                     if not candidates(*cell))


def _aim(base: schedule_cases.Year, spec: Spec, rng: random.Random, found: Attempt) -> Case | None:
    """Try to aim one base year at the target; return the case, or ``None`` with the reason counted in ``found``."""
    cash = base.cash
    mandatory = float(cash.mandatory)
    taxable, traditional = float(cash.taxable_available), float(cash.traditional_available)
    if spec.small:
        room = rng.uniform(5.0, SMALL)
        share = rng.random() if taxable > 0 else 0.0
        taxable = round(min(taxable, room * share), 2)
        traditional = mandatory + max(0.0, min(traditional - mandatory, room - taxable))
    interest = round(taxable * rng.uniform(0.005, 0.06), 2) if spec.yielding else 0.0
    dividends = round(taxable * rng.uniform(0.0, 0.04), 2) if spec.yielding else 0.0
    plain = Recipe(spec.seed, f'{base.household} {base.year}', spec.target, spec.yielding, spec.small, taxable,
                   traditional, interest, dividends, float(cash.required_spending))
    try:
        case = _built(plain)
    except ValueError:
        # A Kansas return refuses less interest than its U.S. obligation interest: keep the year's own at least.
        found.tries[REFUSED_ONCE] += 1
        income = base.income
        plain = replace(plain, interest=max(interest, float(income.investment_interest)),
                        dividends=max(dividends, float(income.qualified_dividends)))
        try:
            case = _built(plain)
        except ValueError:
            found.tries['refused fact'] += 1
            return None
    facts = case.year.facts
    convert, allocation = facts.conversion, facts.allocation
    low, high = allocation.mandatory, allocation.capacity
    if not high > low:
        found.tries['no room after the change'] += 1
        return None
    try:
        aims = _targets(facts, convert, case.access, spec.target, rng)
    except NeedsReview as review:
        found.tries['needs review'] += 1
        found.reviews.append(f'{plain.base}: {review}')
        return None
    if not aims:
        found.tries['no aim point'] += 1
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
    if target in ('jump', 'knot', 'staircase', 'quadratic'):
        return piece_targets(facts, convert, target)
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
    w2: list[str] = []  # disagreements that may be W2; kept whole, and W2 only if the case has W2's shape
    if flat:
        if draw in chosen.points:
            w2.append(f'C9 the walk posts {draw!r}, a listed edge where the quote shows no jump')
        else:
            checked.problems.append(f'C9 the walk posts {draw!r}, not a legal request by the quote')
    enumerator: list[str] = []
    if (float(result.requested_draw).hex(), result.status, chosen.convert) != (
            legal.draw.hex(), 'Funded' if legal.funded else 'Unfunded', legal.convert):
        text = (f'C1 walk {float(result.requested_draw)!r} {result.status} pass {chosen.convert} but '
                f'the enumerator {legal.draw!r} funded={legal.funded} pass {legal.convert}')
        missed = (not flat and draw != math.floor(draw) and result.status == 'Funded' and legal.funded
                  and chosen.convert == legal.convert and draw < total(legal.draw, mandatory) and pays(quote(draw)))
        listed = total(legal.draw, mandatory)
        same = result.status == 'Funded' and legal.funded and chosen.convert == legal.convert
        if missed:
            checked.known.append((E1, text))
        elif same and not flat and not _legal_by_quote(listed, facts, points, quote) and _next_legal(
                listed, facts, points, quote) == draw:
            checked.known.append((E2, text))
        elif (same and listed < draw and listed != math.floor(listed) and listed not in chosen.points
              and (round(listed * 100) + 1) / 100 in chosen.points and pays(quote(listed))
              and _legal_by_quote(listed, facts, points, quote)):
            checked.known.append((W3, text))
        else:
            enumerator.append(text)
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
    reference: list[str] = []
    answer: tuple[float, float, bool] | None = None
    used = chosen.convert
    if case.recipe.small:
        reference, swept, answer, used = _small(facts, case.access, year.exact, draw, funded, chosen.convert)
        checked.swept_cents += swept
    if w2:
        # W2's shape: a funded walk on a listed edge the quote does not jump at, where the true answer is the
        # next legal request by the quote, at or before the next whole dollar; the enumerator (when it differs)
        # and the reference (on a small case) give exactly that request, funded, in the walk's pass.
        after = _next_legal(draw, facts, points, quote)
        shaped = funded and after is not None and pays(quote(after)) and (not enumerator or (
            legal.funded and legal.convert == chosen.convert and total(legal.draw, mandatory) == after)) and (
            answer is None or (answer[0] == after and answer[2] and used == chosen.convert))
        if shaped:
            checked.known.append((W2, '; '.join(w2 + enumerator + reference)))
        else:
            checked.problems += [f'not W2\'s shape (next legal request by the quote {after!r}): {text}'
                                 for text in w2 + enumerator + reference]
    else:
        checked.problems += enumerator + reference
    if probe:
        checked.probe_gap = _midpoints(facts, chosen.convert, checked.problems)
    return checked


def _next_legal(draw: float, facts: QuoteFacts, points: tuple[Point, ...],
                quote: Callable[[float], float]) -> float | None:
    """Return the first request after ``draw`` that is legal by the quote, up to the next whole dollar or capacity."""
    capacity = float(facts.allocation.capacity)
    stop = min(float(math.floor(draw) + 1), capacity)
    cents = {count / 100 for count in range(round(draw * 100) + 1, round(stop * 100) + 1)}
    found = sorted({amount for amount in cents | {stop} | {point.draw for point in points} if draw < amount <= stop})
    return next((amount for amount in found if _legal_by_quote(amount, facts, points, quote)), None)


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
           convert: bool) -> tuple[list[str], int, tuple[float, float, bool], bool]:
    """C7: the reference's legal set over every cent of a small domain, jumps from the sweep, equals the walk.

    Returns the problems, the cents swept, the reference's answer (draw, margin, pays) and its pass.
    """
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
    return problems, (high - low + 1) * len(passes), answer, used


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
