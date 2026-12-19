"""The jump and knot inventory of a year's quote, by state quote, with the law each jump comes from (H3-1).

``jump_inventory(facts)`` lists every knot of every rule that the schedule inventory
declares a jump (kind ``'J'``): the rule, its measure, the knot, the side that owns the
knot value, whether the knot sits on a whole cent of its measure, whether the rule's value
actually changes there, and the law citation. It is built from the quote objects and the law
constants the quote reads, not from ``state_schedules``, so the schedules and the inventory
check each other. ``knot_inventory(facts)`` lists the continuous knots (kind ``'K'``) of
the state schedules the year reads; it is a count, not a second derivation.

Six state quotes: no income tax; California (dated Form 540 steps or the forecast steps);
Kansas; Kansas on the shared rows; Oregon; Missouri. The federal Marketplace credit adds its
own jumps in any state when a premium credit can apply.

``Measures`` runs the local quote and keeps, for each jump rule it reads, the value of the
rule's measure at the position, so a jump can be placed on the total draw.

``oracle_answer`` asks the cent oracle (``tests/reference/cent_oracle.py``) one year's
question with every jump of the inventory as a cutoff, so no year reaches the released grid
search. It searches whole cents plus the year's exhaustion points (design invariant I3),
which ``reference/legal_requests.exhaustion_points`` builds from the account facts and the
Roth access by layer (``year_access``). All data in the tests is fictional.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from math import ceil
from typing import Any
from unittest.mock import patch

from state_policy import CALIFORNIA_POLICY_V1, KANSAS_SHARED_POLICY, MISSOURI_POLICY, OREGON_SHARED_POLICY

import python_baseline
import python_baseline_model
import schedule_cases
from reference import cent_oracle
from reference.legal_requests import exhaustion_points, first_legal_request
from reference.legal_requests import jump_threshold as legal_jump_threshold
from risk_engine import annual, quote_local, schedule
from risk_engine.allocation import split_knots
from risk_engine import oregon_shared_quote as oregon
from funding_s3 import _FundingSearch, tax_floor
from risk_engine.funding import FundingInputs
from risk_engine.funding_domain import CashQuote
from risk_engine.missouri_shared_quote import _BASES, _BOUNDS, _RATES
from risk_engine.missouri_tax import _FEDERAL_DEDUCTION_BOUNDS
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.schedule import Schedule
from risk_engine.shared_state_quote import SharedStateQuote
from risk_engine.state_quote import CaliforniaQuote, KansasQuote, NoStateIncomeTax
from risk_engine.state_schedules import year_schedules
from risk_engine.tax import TaxInputs, YearTax

STATE_QUOTES = ('no tax', 'California dated', 'California forecast', 'Kansas', 'Kansas shared', 'Oregon', 'Missouri')
MEASURE_TOLERANCE = 1e-5

# The law each jump rule restates, and the lines of the engine that price it.
LAW: dict[str, str] = {
    'MarketplaceFloor': '26 U.S.C. 36B(c)(1)(A): a household below 100% of the poverty line is not an applicable '
                        'taxpayer; tax.py premium credit',
    'MarketplaceCliff': '26 U.S.C. 36B(c)(1)(A): no credit above 400% of the poverty line (the enhanced credit has '
                        'expired); tax.py premium credit',
    'MarketplaceBands': '26 U.S.C. 36B(b)(3)(A)(i): the applicable percentage table, a fixed rate below 133% and a '
                        'rising rate in each band above; tax.py premium credit',
    'CaliforniaExemptionSteps': 'Cal. Rev. & Tax. Code 17054.1 and Form 540 line 32: each $2,500 ($1,250 married '
                                'filing separately) of federal AGI over the threshold, or part of one, reduces each '
                                'exemption credit; california_exemption.py',
    'OregonCapTier': 'ORS 316.680(1)(b) and 316.685: the federal tax subtraction cap falls by tier of federal AGI; '
                     'law.json or.federal_tax_subtraction.cap.first_tier and first_step_per_filer',
    'OregonExemptionCutoff': 'ORS 316.085(3): no personal exemption credit above the federal AGI limit; law.json '
                             'or.exemption_credit.federal_agi_limit_per_filer',
    'OregonChart': 'ORS 316.037 and the Department of Revenue rate charts (OR-ESTIMATE p.3, OR-40 instructions), '
                   'whose bases are whole dollars, each band\'s tax rounded to the dollar; law.json '
                   'or.chart.base_tax.mfj; oregon_shared_quote.chart_bases',
    'MissouriFederalDeductionTier': 'RSMo 143.171.2: the share of federal tax deductible falls by tier of Missouri '
                                    'AGI; missouri_tax.py',
    'MissouriOwnerShare': 'RSMo 143.031 and Form MO-1040 (income percentage of a combined return, rounded to a '
                          'whole percent); missouri_tax.py',
    'MissouriChartPrimary': 'RSMo 143.011 and the MO-1040ES rate chart, whose base taxes are whole dollars; '
                            'missouri_shared_quote.py',
    'MissouriChartSpouse': 'RSMo 143.011 and the MO-1040ES rate chart, whose base taxes are whole dollars; '
                           'missouri_shared_quote.py',
}


@dataclass(frozen=True)
class InventoryJump:
    """One knot of a jump rule in one year: where it is on its measure, who owns it, and why it is there."""

    rule: str
    measure: str
    knot: float
    owner: str
    on_cent: bool
    steps: bool
    law: str


def state_quote(tax: YearTax) -> str:
    """Name the year's state quote as one of ``STATE_QUOTES``; a continuous California credit is named apart."""
    state = tax.state
    if isinstance(state, NoStateIncomeTax):
        return 'no tax'
    if isinstance(state, CaliforniaQuote):
        if state.exemption is not None:
            return 'California dated'
        return 'California continuous' if state.policy == CALIFORNIA_POLICY_V1 else 'California forecast'
    if isinstance(state, KansasQuote):
        return 'Kansas'
    if isinstance(state, SharedStateQuote):
        return {KANSAS_SHARED_POLICY: 'Kansas shared', OREGON_SHARED_POLICY: 'Oregon',
                MISSOURI_POLICY: 'Missouri'}[state.policy]
    raise ValueError(f'No inventory describes the state quote {type(state).__name__}.')


def _on_cent(value: float) -> bool:
    """Say whether a dollar amount is a whole number of cents."""
    return round(value * 100) / 100 == value


def _jumps(rule: str, measure: str, knots: tuple[float, ...], owner: str, values: tuple[float, ...],
           money: bool = True) -> list[InventoryJump]:
    """List one rule's knots; ``values`` holds the rule's value on each piece, one more than the knots."""
    return [InventoryJump(rule, measure, knot, owner, money and _on_cent(knot), below != above, LAW[rule])
            for knot, below, above in zip(knots, values, values[1:])]


def _marketplace(tax: YearTax, amounts: tuple[float, float, float]) -> list[InventoryJump]:
    """Return the credit's eligibility floor and cliff and its band knots for one set of Marketplace amounts."""
    actual, benchmark, poverty = amounts
    if actual <= 0 or benchmark <= 0 or poverty <= 0:
        return []
    bands = tax._aca_bands
    rates = [bands[0][2], *(band[2] for band in bands[1:-1]), bands[-1][2]]
    ends = (bands[0][1], *(band[1] for band in bands[1:-1]))
    # A band's rate at its end against the next band's rate at its start.
    reached = [bands[0][2], *(band[3] for band in bands[1:-1])]
    return [*_jumps('MarketplaceFloor', 'marketplace_magi', (poverty,), 'right', (0.0, 1.0)),
            *_jumps('MarketplaceCliff', 'marketplace_magi', (4.0 * poverty,), 'left', (1.0, 0.0)),
            *(InventoryJump('MarketplaceBands', 'marketplace_ratio', end, 'right', False, before != after,
                            LAW['MarketplaceBands'])
              for end, before, after in zip(ends, reached, rates[1:]))]


def _california(state: CaliforniaQuote) -> list[InventoryJump]:
    """Return the exemption credit steps on federal AGI: dated Form 540 limits, or the forecast steps."""
    if state.exemption is not None:
        policy = state.exemption
        knots = tuple(float(cutoff) for cutoff in policy.agi_cutoffs())
        values = tuple(float(sum(policy.credit(policy.threshold + step * policy.interval)))
                       for step in range(len(knots) + 1))
        return _jumps('CaliforniaExemptionSteps', 'federal_agi', knots, 'right', values)
    if state.policy == CALIFORNIA_POLICY_V1:
        return []
    count = ceil(state.credit / state.credit_reduction) if state.credit_reduction > 0 and state.credit > 0 else 0
    knots = tuple(state.credit_threshold + step * state.credit_step + 0.5 for step in range(count))
    values = tuple(state.credit_count * max(0.0, state.credit - state.credit_reduction * step) for step in range(count + 1))
    return _jumps('CaliforniaExemptionSteps', 'federal_agi', knots, 'right', values)


def _oregon(state: SharedStateQuote) -> list[InventoryJump]:
    """Return the cap tiers and the credit cutoff on federal AGI, and the chart's floors on taxable income.

    The chart's floors are jumps once its bases are whole dollars (``CHART_ROUNDED``, unit OR-2):
    the tax steps at a floor by the rounding of the band below it, and the band below owns the floor.
    """
    filers, year = 2 if state.joint else 1, oregon.amounts(state.tax_index)
    caps = tuple(float(cap) for cap in year.caps)
    credit = float(year.exemption_credit * filers)
    found = [*_jumps('OregonCapTier', 'federal_agi', tuple(float(limit * filers) for limit in oregon.CAP_TIERS),
                     'right', caps),
             *_jumps('OregonExemptionCutoff', 'federal_agi', (float(oregon.EXEMPTION_LIMIT * filers),), 'left',
                     (credit, 0.0))]
    if oregon.CHART_ROUNDED:
        floors = (*(float(floor_ * filers) for floor_ in year.single_floors), float(oregon._SINGLE_TOP * filers))
        found += [InventoryJump('OregonChart', 'state_taxable', knot, 'left', _on_cent(knot),
                                abs(step) > schedule.JUMP, LAW['OregonChart'])
                  for knot, step in zip(floors, oregon.band_roundings(year, filers), strict=True)]
    return found


def _missouri(state: SharedStateQuote) -> list[InventoryJump]:
    """Return the federal deduction tiers, the owner share percents and each owner's chart floors.

    The chart floors are on the measure the schedule reads (``state_schedules.missouri_schedules``):
    taxable income divided by the year's scale, so each knot is the unscaled 2027 floor. Whether
    the floor falls on a cent is judged in taxable dollars (floor x scale), where the draw meets it.
    """
    scale = state.tax_index / (1 + state.inflation)
    found = _jumps('MissouriFederalDeductionTier', 'state_agi', tuple(float(bound) for bound in _FEDERAL_DEDUCTION_BOUNDS),
                   'left', (0.35, 0.25, 0.15, 0.05, 0.0))
    owners = (('MissouriChartPrimary', 'mo_owner_taxable_1'),)
    if state.joint:
        found += _jumps('MissouriOwnerShare', 'mo_owner_share', tuple((2 * n + 1) / 200 for n in range(100)), 'right',
                        tuple(float(n) for n in range(101)), money=False)
        owners += (('MissouriChartSpouse', 'mo_owner_taxable_2'),)
    # The tax just below a floor, from the band below, against the next band's whole-dollar base.
    reached = [scale * (base + rate * (bound - low))
               for base, rate, low, bound in zip(_BASES, _RATES, (0, *_BOUNDS), _BOUNDS)]
    # Each floor is listed unscaled, on the measure the quote notes; whether it falls on a cent is judged in
    # taxable dollars (floor x scale); the step is in tax dollars.
    for rule, measure in owners:
        found += [InventoryJump(rule, measure, float(bound), 'left', _on_cent(bound * scale),
                                abs(scale * base - below) > schedule.JUMP, LAW[rule])
                  for bound, below, base in zip(_BOUNDS, reached, _BASES[1:])]
    return found


def jump_inventory(facts: QuoteFacts) -> tuple[InventoryJump, ...]:
    """Return every jump knot the year's quote can meet, state rules first, then the Marketplace credit."""
    tax, state = facts.tax, facts.tax.state
    kind = state_quote(tax)
    found: list[InventoryJump] = []
    if kind.startswith('California'):
        found += _california(state)
    elif kind == 'Oregon':
        found += _oregon(state)
    elif kind == 'Missouri':
        found += _missouri(state)
    cash = facts.cash
    amounts = (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl)
    if facts.marketplace:
        found += _marketplace(tax, amounts)
    household = facts.income.household
    if household is not None and tuple(household.marketplace) != amounts:
        found += _marketplace(tax, tuple(household.marketplace))
    return tuple(found)


def knot_inventory(facts: QuoteFacts) -> tuple[tuple[str, float], ...]:
    """Return the continuous knots of the year's state schedules: (rule, knot)."""
    jump_rules = {'CaliforniaExemptionSteps', 'OregonCapTier', 'OregonExemptionCutoff', 'MissouriFederalDeductionTier',
                  'MissouriOwnerShare', 'MissouriChartPrimary', 'MissouriChartSpouse',
                  *(('OregonChart',) if oregon.CHART_ROUNDED else ())}
    return tuple((sch.rule, knot) for sch in year_schedules(facts.tax) if sch.rule not in jump_rules
                 for knot in sch.knots)


class Measures:
    """Keep, while active, the measure value of each schedule a local quote reads, by rule name.

    A plain lookup records its measure; a ratio lookup records the ratio. A rule read twice in
    one quote (the Marketplace credit of a shared state's own amounts) keeps both values.
    """

    def __init__(self) -> None:
        """Start with nothing recorded."""
        self.seen: dict[str, list[float]] = defaultdict(list)

    @contextmanager
    def active(self) -> Iterator[Measures]:
        """Record every schedule lookup the local quote and the state schedules make."""
        plain, ratio = schedule.lookup, schedule.ratio_lookup

        def kept(tr: schedule.Trace, sch: Schedule, x: schedule.Local) -> schedule.Local:
            """Record the measure, then look up."""
            self.seen[sch.rule].append(x[0])
            return plain(tr, sch, x)

        def kept_ratio(tr: schedule.Trace, sch: Schedule, num: schedule.Local, den: schedule.Local) -> schedule.Local:
            """Record the ratio, then look up."""
            self.seen[sch.rule].append(num[0] / den[0] if den[0] else 0.0)
            self.seen[f'{sch.rule} denominator'].append(den[0])
            return ratio(tr, sch, num, den)

        with patch.object(schedule, 'lookup', kept), patch.object(schedule, 'ratio_lookup', kept_ratio), \
                patch.object(quote_local, 'lookup', kept), patch.object(quote_local, 'ratio_lookup', kept_ratio):
            yield self

    def at(self, facts: QuoteFacts, draw: float, convert: bool,
           side: int = 1) -> tuple[quote_local.LocalQuote, dict[str, tuple[float, ...]]]:
        """Return the local quote at one draw and the measure value of every schedule it read, by rule."""
        self.seen.clear()
        local = quote_local.local_quote(facts, draw, convert, side)
        return local, {rule: tuple(values) for rule, values in self.seen.items()}


# State measures read on the piece before a draw because the piece after it needs review (``_reader``): each
# rule once per such draw, so a rule that only rode along on the quote is counted too.
SIDE_BEFORE: Counter[str] = Counter()


def side_before_line(start: Counter[str]) -> str:
    """Name the state measures read on the piece before a split knot since ``start`` (E3), by rule: never hidden."""
    found = SIDE_BEFORE - start
    return (f'measures read on the piece before a split knot (E3): {sum(found.values())} (draw, rule) reads'
            + (', ' + ', '.join(f'{rule} {count}' for rule, count in sorted(found.items())) if found else ''))


# How far ahead of a draw a split knot may lie for a refused ratio to be read on the piece before (E3): two
# probe offsets. The ratio's denominator is checked ``T0`` past the draw and reaches zero at the knot; at
# v4-10405 the knot lies 1.0012e-6 ahead, just past one offset, so one offset is not enough.
SIDE_BEFORE_REACH = 2 * schedule.T0
DENOMINATOR = 'a ratio needs a positive denominator'


def _falls_back(facts: QuoteFacts, draw: float, convert: bool, refused: schedule.NeedsReview) -> bool:
    """Say whether a refused local quote is read on the piece before: a ratio's denominator just before a split knot."""
    return (DENOMINATOR in str(refused)
            and any(draw < knot <= draw + SIDE_BEFORE_REACH for knot in split_knots(facts.allocation, convert)))


@dataclass(frozen=True)
class _Priced:
    """A priced draw for the oracle: the cash quote, and the draw so a state cutoff can read its measure."""

    draw: float
    cash: CashQuote

    def __getattr__(self, name: str) -> Any:
        """Read the cash quote's fields."""
        return getattr(self.cash, name)


@dataclass(frozen=True)
class _Cutoff:
    """One inventory jump as a cutoff of the cent oracle, named by its rule."""

    rule: str
    knot: float
    inclusive: bool
    magi_hint: float | None
    read: Callable[[_Priced], float]

    def is_higher(self, priced: _Priced) -> bool:
        """Classify a priced draw with the rule's own comparison."""
        value = self.read(priced)
        return value >= self.knot if self.inclusive else value > self.knot


def _reader(facts: QuoteFacts, convert: bool, rule: str, measure: str, measures: Measures,
            memo: dict[float, tuple[dict[str, tuple[float, ...]], set[str] | None]]) -> Callable[[_Priced], float]:
    """Return how a cutoff reads its measure: from the cash quote for federal AGI and MAGI, else from the local quote."""
    if measure == 'federal_agi':
        return lambda priced: priced.federal_agi
    if measure == 'marketplace_magi':
        return lambda priced: priced.marketplace_magi
    if measure == 'marketplace_ratio':
        poverty = facts.cash.aca_fpl
        return lambda priced: priced.marketplace_magi / poverty

    def state(priced: _Priced) -> float:
        """Read a state measure at the draw from the recorded local quote.

        The piece after the draw is read first. The piece before is read only when the piece
        after is refused for a ratio's denominator and a split knot lies after the draw within
        ``SIDE_BEFORE_REACH`` (E3, seed v4-10405: the enumerator's halving reached
        $2,599,999.999998999, 1.0012e-6 short of the brokerage exhaustion point; the Missouri
        owner share's denominator, $4.75e-8 there, falls to zero at the full sale, so ``T0``
        past the draw it is not positive). Any other refusal is raised. Every rule read from
        such a quote is counted in ``SIDE_BEFORE``, once per draw.
        """
        if priced.draw not in memo:
            with measures.active():
                try:
                    memo[priced.draw] = (measures.at(facts, priced.draw, convert)[1], None)
                except schedule.NeedsReview as refused:
                    if not _falls_back(facts, priced.draw, convert, refused):
                        raise
                    memo[priced.draw] = (measures.at(facts, priced.draw, convert, -1)[1], set())
        found, counted = memo[priced.draw]
        if counted is not None and rule not in counted:
            counted.add(rule)
            SIDE_BEFORE[rule] += 1
        return found.get(rule, (0.0,))[0]
    return state


def oracle_cutoffs(facts: QuoteFacts, convert: bool) -> tuple[_Cutoff, ...]:
    """Return every inventory jump of the year as a cutoff; the Marketplace ones as the engine states them."""
    tax, income = facts.tax, facts.income
    measures = Measures()
    memo: dict[float, tuple[dict[str, tuple[float, ...]], set[str] | None]] = {}
    found = []
    for jump in jump_inventory(facts):
        if jump.rule.startswith('Marketplace') and jump.measure == 'marketplace_ratio' and not facts.marketplace:
            continue
        hint = (tax.marketplace_magi_at_agi(jump.knot, income) if jump.measure == 'federal_agi'
                else jump.knot if jump.measure == 'marketplace_magi'
                else jump.knot * facts.cash.aca_fpl if jump.measure == 'marketplace_ratio' else None)
        found.append(_Cutoff(jump.rule, jump.knot, jump.owner == 'right', hint,
                             _reader(facts, convert, jump.rule, jump.measure, measures, memo)))
    return tuple(found)


def endpoints(cash: FundingInputs, access: tuple[float, ...] = ()) -> tuple[float, ...]:
    """Return the year's exhaustion points as draws, from the account facts and the Roth access by layer."""
    return tuple(point.draw for point in exhaustion_points(
        taxable=cash.taxable_available, traditional=cash.traditional_available, roth=cash.roth_available,
        mandatory=cash.mandatory, headroom=cash.headroom, order=cash.order, access=access))


def oracle_answer(year_tax: YearTax, income: TaxInputs, cash: FundingInputs, *, exact: bool = False,
                  access: tuple[float, ...] = (),
                  cutoffs: Callable[[QuoteFacts, bool], tuple[Any, ...]] = oracle_cutoffs) -> cent_oracle.Answer:
    """Answer one year's funding question with the cent oracle and the inventory's cutoffs.

    The structural draws, the tax floor of a yielding sale and the pass rule are the engine's
    certified search's own (``funding_s3._FundingSearch.solve``); the cutoffs are the inventory's.
    The search covers whole cents plus the exhaustion points of ``endpoints(cash, access)``,
    ``access`` being the year's Roth access by layer (``year_access``).
    """
    search = _FundingSearch(year_tax, income, cash)
    facts = search.facts
    if facts.ownership is not None:
        raise TypeError('Owned brokerage prices exact decimals and is outside the cent oracle.')
    structural = (*search._structural_nodes(), facts.cash.mandatory)
    moving = bool(facts.income.investment_interest or facts.income.qualified_dividends)

    def quote_for(convert: bool) -> Callable[[float], _Priced]:
        """Price one pass's draws."""
        return lambda draw: _Priced(draw, quote_cash(facts, draw, convert))

    def floor_for(convert: bool) -> Callable[[float, float], float] | None:
        """Give the tax floor to a year whose sale moves its yield."""
        return (lambda low, high: tax_floor(facts, low, high, convert)) if moving else None

    fences: dict[bool, tuple[Any, ...]] = {}

    def fenced(convert: bool) -> tuple[Any, ...]:
        """Build each pass's cutoffs once."""
        if convert not in fences:
            fences[convert] = cutoffs(facts, convert)
        return fences[convert]

    return cent_oracle.oracle(quote_for, search.capacity, structural, (), conversion=facts.conversion, exact=exact,
                              exhaustion_endpoints=endpoints(cash, access), tax_floor_for=floor_for, cutoffs_for=fenced)


def jump_threshold(facts: QuoteFacts) -> float:
    """Return the enumerator's real-jump threshold: I11's, a millionth or 8 last places of the year's scale.

    The scale is the largest of capacity, cash income and required spending, as the walk reads it.
    """
    cash = facts.cash
    scale = max(facts.allocation.capacity, abs(float(cash.cash_income)), abs(float(cash.required_spending)))
    return legal_jump_threshold(scale)


def legal_answer(year_tax: YearTax, income: TaxInputs, cash: FundingInputs, *, exact: bool = False,
                 access: tuple[float, ...] = ()) -> cent_oracle.Answer:
    """Answer one year's funding question with the whole-dollar enumerator of stage S4b.

    The legal set is the round-3 rulings': the forced distribution, whole dollars of the total
    draw, both adjacent cents of each crossing of an inventory jump whose rule value steps and
    where the margin itself jumps (by more than ``jump_threshold``), and the exhaustion points
    of ``endpoints(cash, access)``. The regions, the tax floor and
    the pass rule are the cent oracle's (``oracle_answer``); only the grid differs. An answer
    at the forced distribution is given as the draw 0, the form the engine posts it in.
    """
    search = _FundingSearch(year_tax, income, cash)
    facts = search.facts
    if facts.ownership is not None:
        raise TypeError('Owned brokerage prices exact decimals and is outside the enumerator.')
    structural = (*search._structural_nodes(), facts.cash.mandatory)
    moving = bool(facts.income.investment_interest or facts.income.qualified_dividends)
    inventory = {(jump.rule, jump.knot): jump.steps for jump in jump_inventory(facts)}
    mandatory = facts.allocation.mandatory

    def solve(convert: bool) -> tuple[float, float, bool]:
        """Run the enumerator for one pass."""
        cutoffs = oracle_cutoffs(facts, convert)
        stepping = tuple(cutoff for cutoff in cutoffs if inventory.get((cutoff.rule, cutoff.knot), True))
        floor = (lambda low, high: tax_floor(facts, low, high, convert)) if moving else None
        zero = quote_cash(facts, mandatory, convert)
        if zero.margin >= -1e-9:
            return mandatory, mandatory, True
        return first_legal_request(lambda draw: _Priced(draw, quote_cash(facts, draw, convert)), mandatory,
                                   search.capacity, structural, cutoffs, exhaustion=endpoints(cash, access),
                                   stepping=stepping, tax_floor=floor, threshold=jump_threshold(facts))

    convert = facts.conversion
    draw, lower, funded = solve(convert)
    if not funded and convert and not exact:
        convert = False
        draw, lower, funded = solve(convert)
    posted = (lambda amount: 0.0 if amount == mandatory else amount)
    return cent_oracle.Answer(posted(draw), posted(lower), funded, convert)


@dataclass(frozen=True)
class Piece:
    """One piece of a pass, as the schedule probe walks it, with each jump rule's measure at both ends.

    ``declared`` names the jump rules noted at the piece's end; ``stepped`` says the plain
    margin steps there by more than the probe's allowance, and ``step`` by how much.
    """

    start: float
    end: float
    first: dict[str, tuple[float, ...]]
    last: dict[str, tuple[float, ...]]
    declared: tuple[str, ...]
    stepped: bool
    step: float


def walk(facts: QuoteFacts, convert: bool, measures: Measures, tol: float) -> tuple[Piece, ...]:
    """Walk one pass from the forced distribution to capacity, piece by piece, as ``test_risk_schedule_probe`` does.

    A jump the schedules declare at capacity itself is declared on the last piece, as the walk
    lists its cents (PR 476); it steps when the plain margin at capacity is off the piece's
    prediction there.
    """
    capacity = facts.allocation.capacity
    pos = facts.allocation.mandatory
    pieces: list[Piece] = []
    with measures.active():
        local, here = measures.at(facts, pos, convert)
        while pos < capacity:
            end = min(pos + local.distance, capacity)
            behind, last = measures.at(facts, end, convert, -1)
            # A declared jump at capacity counts too, as in the walk (``funding_direct``): its rule changes inside the range.
            reached = pos + local.distance <= capacity
            declared = tuple(sorted({change.rule for change in local.changes if change.jump})) if reached else ()
            stepped, step = False, 0.0
            if end >= capacity:
                if declared:
                    # Nothing lies past capacity: the plain margin there is the value after the knot when the
                    # right side owns it, and a left-owned knot at capacity takes no step inside the range.
                    value, slope, curve = local.piece
                    t = end - pos
                    step = float(quote_cash(facts, end, convert).margin) - (value + slope * t + curve * t * t)
                    stepped = abs(step) > schedule.JUMP + tol
                pieces.append(Piece(pos, end, here, last, declared, stepped, step))
                break
            following, after = measures.at(facts, end, convert)
            if end + schedule.T0 <= capacity:
                value, slope, curve = local.piece
                past = end - pos + schedule.T0
                step = float(quote_cash(facts, end + schedule.T0, convert).margin) - (value + slope * past + curve * past * past)
                turn = abs(following.piece[1] - (slope + 2 * curve * (end - pos)))
                stepped = abs(step) > schedule.JUMP + schedule.T0 * turn + tol
            pieces.append(Piece(pos, end, here, last, declared, stepped, step))
            pos, local, here = end, following, after
    return tuple(pieces)


@cache
def roth_access(name: str) -> tuple[tuple[float, ...], ...]:
    """Run one recorded household's base plan and return each year's Roth access by layer, in year order."""
    kept: list[tuple[float, ...]] = []
    original = annual.AnnualModel._roth_access

    def keep(model: Any, state: Any, period: Any, year: int) -> Any:
        """Ask the model, and keep the layers it gives."""
        found = original(model, state, period, year)
        kept.append(tuple(float(limit) for limit in found[1]))
        return found

    model = python_baseline_model.model(python_baseline.read(name))
    with patch.object(annual.AnnualModel, '_roth_access', keep):
        plan = model.run(model.baseline_returns, audit=True)
    if len(kept) != len(plan.years):
        raise ValueError(f'{name}: expected one Roth access for each plan year, found {len(kept)}.')
    return tuple(kept)


def year_access(year: schedule_cases.Year) -> tuple[float, ...]:
    """Return a year's Roth access by layer: a recorded household's from its base plan, none for a constructed year."""
    if year.household not in schedule_cases.names():
        return ()
    found = [kept for recorded, kept in zip(schedule_cases.years(year.household), roth_access(year.household),
                                            strict=True) if recorded is year]
    if len(found) != 1:
        raise ValueError(f'{year.household} {year.year} is not one of the recorded years')
    return found[0]
