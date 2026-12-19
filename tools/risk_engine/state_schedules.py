"""State income tax as schedules: California, Kansas, Oregon and Missouri.

Each state's draw-dependent rules are data: a ``Schedule`` for every chart, tier table and
cutoff, built from the same law values the existing state quote reads, and a named switch
for every ``max`` or ``min``. ``STATE_RULES`` lists every rule name with its measure, its kind
(``'K'`` continuous, ``'J'`` jump) and, for a jump, the side that owns the knot value.
``RULE_SOURCES`` gives the lines of the plain state arithmetic each rule restates: a file of
``tools/risk_engine``, or ``state_plain.py``, the test-side oracle under ``tests``.

One composition a state serves three readers. ``price_state`` is the engine's one state
form: every pricing path (the quote, the cash quote, the tax floor, the settled year, the
native runner and the market paths) takes its state income tax from it, and the return's
lines (state AGI, taxable income, credit) from the same composition. ``state_value`` is the
tax alone at one point; ``state_local`` runs the same composition through the schedule
primitives, so the tax comes back as a local value and each rule change ahead is noted in
the trace. ``EXCEPTIONS`` names what the schedules do not express. The plain state classes
the engine paid with before stage S3 survive only as a test-side oracle
(``tests/state_plain.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING
from decimal import Decimal
from fractions import Fraction
from math import ceil, floor, isfinite

from state_policy import CALIFORNIA_POLICY_V1, KANSAS_SHARED_POLICY, MISSOURI_POLICY, OREGON_SHARED_POLICY

from . import kansas_shared_quote, schedule
from . import tax as _tax
from . import oregon_shared_quote as oregon
from .kansas_tax import KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE, KansasTaxQuote
from .missouri_bracket_forecast import MISSOURI_PLAN_CHART
from .missouri_shared_quote import _BASES, _BOUNDS, _RATES
from .missouri_tax import (
    _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_COMBINED_LIMIT,
    _PRIVATE_PENSION_SINGLE_LIMIT, _federal_deduction_parameters, _primary_income_percent,
)
from .oregon_indexed_forecast import _SINGLE_TOP
from .schedule import Local, NeedsReview, Rule, Schedule, Trace
from .shared_state_quote import SharedStateQuote
from .state_quote import CaliforniaQuote, KansasQuote, NoStateIncomeTax, StateQuoteRequest, StateQuoteResult
from .tax_charts import _Brackets, _closing_loss

if TYPE_CHECKING:  # tax.py prices with this module, and quote.py imports tax.py: read at run time through _tax.
    from .quote import QuoteFacts
    from .tax import TaxInputs, YearTax

# Each shared quote's area and its schedule's first year, as the plain quotes refuse earlier years.
_FIRST_YEARS = {KANSAS_SHARED_POLICY: ('Kansas', kansas_shared_quote.FIRST_YEAR),
                OREGON_SHARED_POLICY: ('Oregon', oregon.FIRST_YEAR),
                MISSOURI_POLICY: ('Missouri', MISSOURI_PLAN_CHART.year)}
# Each year's schedules are built once and kept: a year's quotes all read the same state facts.
_KEPT = 512
SHARE = 'mo_owner_share'   # the primary owner's Missouri AGI over the household's; not a quote measure

# name, area, measure, kind, owner of the knot value, lines of the existing engine
_TABLE: tuple[tuple[str, str, str, str, str, str], ...] = (
    ('CaliforniaLossLimit', 'California', 'realized_gain', 'K', '', 'state_plain.py:52'),
    ('CaliforniaDeduction', 'California', 'state_agi', 'K', '', 'state_plain.py:54'),
    ('CaliforniaChart', 'California', 'state_taxable', 'K', '', 'state_plain.py:64'),
    ('CaliforniaSurcharge', 'California', 'state_taxable', 'K', '', 'state_plain.py:64'),
    ('CaliforniaCreditFloor', 'California', 'state_taxable', 'K', '', 'state_plain.py:66'),
    ('CaliforniaExemptionSteps', 'California', 'federal_agi', 'J', 'right',
     'state_plain.py:59-60; california_exemption.py:70-90'),
    ('CaliforniaPhaseOutStart', 'California', 'federal_agi', 'K', '', 'state_plain.py:56'),
    ('CaliforniaPhaseOutEnd', 'California', 'federal_agi', 'K', '', 'state_plain.py:57'),
    ('KansasChart', 'Kansas', 'state_agi', 'K', '', 'kansas_tax.py:158-171'),
    ('OregonCapTier', 'Oregon', 'federal_agi', 'J', 'right', 'oregon_shared_quote.py:137'),
    ('OregonEligibleTaxFloor', 'Oregon', 'eligible_federal_tax', 'K', '', 'oregon_shared_quote.py:138'),
    ('OregonSubtractionCap', 'Oregon', 'eligible_federal_tax', 'K', '', 'oregon_shared_quote.py:138'),
    ('OregonTaxableFloor', 'Oregon', 'state_agi', 'K', '', 'oregon_shared_quote.py:140'),
    ('OregonChart', 'Oregon', 'state_taxable', 'J', 'left', 'oregon_shared_quote.py:141-143'),
    ('OregonExemptionCutoff', 'Oregon', 'federal_agi', 'J', 'left', 'oregon_shared_quote.py:144'),
    ('OregonCreditFloor', 'Oregon', 'state_taxable', 'K', '', 'oregon_shared_quote.py:145'),
    ('MissouriOwnerAgiFloor', 'Missouri', 'federal_agi', 'K', '', 'missouri_tax.py:88-93'),
    ('MissouriOwnerAgiCap', 'Missouri', 'federal_agi', 'K', '', 'missouri_tax.py:88-93'),
    ('MissouriGainSubtraction', 'Missouri', 'federal_capital', 'K', '', 'missouri_tax.py:204-209'),
    ('MissouriPensionCap', 'Missouri', 'traditional_draw', 'K', '', 'missouri_tax.py:213-218'),
    ('MissouriPensionPhaseOut', 'Missouri', 'state_agi', 'K', '', 'missouri_tax.py:213-218'),
    ('MissouriPensionFloor', 'Missouri', 'state_agi', 'K', '', 'missouri_tax.py:213-218'),
    ('MissouriEligibleTaxFloor', 'Missouri', 'eligible_federal_tax', 'K', '', 'missouri_shared_quote.py:102'),
    ('MissouriFederalDeductionTier', 'Missouri', 'state_agi', 'J', 'left', 'missouri_tax.py:147'),
    ('MissouriFederalDeductionCap', 'Missouri', 'eligible_federal_tax', 'K', '', 'missouri_tax.py:151'),
    ('MissouriTaxableFloor', 'Missouri', 'state_agi', 'K', '', 'missouri_tax.py:223'),
    ('MissouriOwnerShare', 'Missouri', SHARE, 'J', 'right', 'missouri_tax.py:123'),
    ('MissouriChartPrimary', 'Missouri', 'mo_owner_taxable_1', 'J', 'left', 'missouri_shared_quote.py:70'),
    ('MissouriChartSpouse', 'Missouri', 'mo_owner_taxable_2', 'J', 'left', 'missouri_shared_quote.py:70'),
)
STATE_RULES: tuple[Rule, ...] = tuple(Rule(*row[:5]) for row in _TABLE)
RULE_SOURCES: Mapping[str, str] = {row[0]: row[5] for row in _TABLE}

# What the schedules do not express, or express with a stated limit: name, then treatment.
EXCEPTIONS: tuple[tuple[str, str], ...] = (
    ('Missouri at-par quote',
     'Not expressed. A Decimal quote fixed over the whole range (funding.py:183-188). state_local raises '
     'NeedsReview.'),
    ('Unlisted state quote',
     'Not expressed. A state quote other than the four kinds tax.py:501-523 builds raises NeedsReview, '
     'naming the kind.'),
    ('California steps off whole dollars',
     'Not expressed as a staircase. A forecast credit whose threshold or interval is not a whole dollar, or '
     'whose reduction is negative, has no steps at threshold + k x interval + 0.50, so california_schedules and '
     'state_local raise NeedsReview. The point price does not read the staircase: it prices every forecast '
     'credit by the return\'s formula (_formula_credit), so such a table still prices.'),
    ('California dated credit with dependents',
     'Expressed. The steps are evenly spaced, so period is set, but the step height changes where the '
     'adult credit is used up: it is not one arithmetic progression.'),
    ('Missouri owner share at an exact tie',
     'Expressed. At one point the schedule rounds the share exactly as the return does (missouri_tax.py:96-104): '
     '100 x owner / (owner + spouse) on the shortest decimal text of the two owner amounts, half up, so a '
     'true half-percent tie takes the higher percent (owner_percent). Its owner amounts can differ from the '
     'plain arithmetic\'s by a unit in the last place, so within that of a half percent the two can choose '
     'percents one apart, which moves one whole percent of taxable income between the owners\' charts: '
     'dollars, not one unit in the last place.'),
)


def _const(value: float) -> Local:
    """Return a local value that does not move with the draw."""
    return (float(value), 0.0, 0.0)


@dataclass(frozen=True, slots=True)
class _Ops:
    """The arithmetic one composition runs on.

    With a trace it is the schedule primitives, which carry slope and curvature and note each
    rule change. Without one it is the plain value at a single point: only the first part of
    each local value is read, and a schedule is read with ``Schedule.value_at``. With
    ``notes`` the composition also keeps the return's lines there by name.
    """

    tr: Trace | None
    notes: dict[str, float] | None = None

    def note(self, name: str, value: Local) -> Local:
        """Keep one line of the return at a single point (``price_state`` reads it), and return the value."""
        if self.notes is not None:
            self.notes[name] = value[0]
        return value

    def add(self, a: Local, b: Local) -> Local:
        """Return ``a + b``."""
        return schedule.add(a, b) if self.tr is not None else _const(a[0] + b[0])

    def sub(self, a: Local, b: Local) -> Local:
        """Return ``a - b``."""
        return schedule.sub(a, b) if self.tr is not None else _const(a[0] - b[0])

    def scale(self, k: float, a: Local) -> Local:
        """Return ``k * a``."""
        return schedule.scale(k, a) if self.tr is not None else _const(k * a[0])

    def div(self, a: Local, k: float) -> Local:
        """Return ``a / k``, each part divided, as the return divides; no knot."""
        return (a[0] / k, a[1] / k, a[2] / k) if self.tr is not None else _const(a[0] / k)

    def mul(self, a: Local, b: Local) -> Local:
        """Return ``a * b``."""
        return schedule.mul(a, b) if self.tr is not None else _const(a[0] * b[0])

    def max2(self, rule: str, a: Local, b: Local) -> Local:
        """Return the larger of two values under a named switch."""
        return schedule.max2(self.tr, rule, a, b) if self.tr is not None else _const(max(a[0], b[0]))

    def min2(self, rule: str, a: Local, b: Local) -> Local:
        """Return the smaller of two values under a named switch."""
        return schedule.min2(self.tr, rule, a, b) if self.tr is not None else _const(min(a[0], b[0]))

    def lookup(self, sch: Schedule, x: Local) -> Local:
        """Return a schedule's value on a measure."""
        return schedule.lookup(self.tr, sch, x) if self.tr is not None else _const(sch.value_at(x[0]))

    def share_lookup(self, sch: Schedule, num: Local, other: Local, den: Local) -> Local:
        """Return the owner share schedule on ``num / den``, where ``den`` is ``num + other``.

        At one point the whole percent is the return's own rounding of ``num`` and ``other``
        (``owner_percent``), so a true half-percent tie takes the higher percent. With a trace
        the piece is chosen just past the position, where no tie remains; a zero denominator
        reads the schedule at zero.
        """
        if self.tr is not None and den != (0.0, 0.0, 0.0):
            return schedule.ratio_lookup(self.tr, sch, num, den)
        if self.tr is not None:
            return _const(sch.value_at(0.0))
        return _const(float(_primary_income_percent((num[0], other[0]))))


def owner_percent(owner: float, total: float) -> int:
    """Return the primary owner's whole percent of a joint Missouri return (missouri_tax.py:96-104).

    The share is ``100 x owner / total`` on the shortest decimal text of the amounts, the
    return's own reading, rounded half up exactly, so a true half-percent tie always takes the
    higher percent; it is held to 0 through 100, and a total of zero gives 0.
    """
    total_exact = Fraction(Decimal(repr(total)))
    if total_exact == 0:
        return 0
    percent = floor(100 * Fraction(Decimal(repr(owner))) / total_exact + Fraction(1, 2))
    return min(100, max(0, percent))


def refuse_request(tax: YearTax, income: TaxInputs, measures: Mapping[str, float]) -> None:
    """Refuse a request that is not a legal state request, before any schedule is read.

    Every measure must be finite and the draw, conversion and taxable Social Security not
    negative, for every state that charges income tax; Kansas facts go to the Kansas candidate
    and nowhere else (``KansasTaxInputs`` checks the facts themselves); a shared quote must be
    in or after its schedule's first year. This refuses all the plain state classes refused and
    more: the plain California, Kansas shared, Oregon and Missouri arithmetic priced some
    non-finite or negative measures (a counted refusal change of stage S3, named in
    ``test_risk_state_schedules.NEW_REFUSALS``; no request of any population reaches one).
    """
    state = tax.state
    if isinstance(state, NoStateIncomeTax):
        return
    if not all(isfinite(value) for value in measures.values()):
        raise ValueError('The state tax needs finite measures.')
    if min(measures.get(name, 0.0) for name in ('traditional_draw', 'conversion', 'taxable_ss')) < 0:
        raise ValueError('The state tax needs non-negative distributions and taxable Social Security.')
    if isinstance(income, _tax.KansasTaxInputs) != isinstance(state, KansasQuote):
        if isinstance(income, _tax.KansasTaxInputs):
            raise ValueError('Kansas income facts require the Kansas candidate policy.')
        raise ValueError('The Kansas policy requires explicit Kansas income facts.')
    if isinstance(state, SharedStateQuote):
        first = _FIRST_YEARS[state.policy]
        if state.year < first[1]:
            raise ValueError(f'The shared {first[0]} quote starts in {first[1]}.')
        if not (isfinite(state.tax_index) and isfinite(state.inflation)):
            raise ValueError(f'{first[0]} facts must be finite.')


def _need(measures: Mapping[str, Local], name: str) -> Local:
    """Return a measure the federal steps filled, or say which one is missing."""
    if name not in measures:
        raise NeedsReview(f'The state tax needs the measure {name}, which was not supplied.')
    return measures[name]


def _chart(rule: str, measure: str, brackets: _Brackets, owner: str = 'right') -> Schedule:
    """Return a cumulative bracket chart as a schedule; the band above a floor owns the floor unless ``owner`` says.

    Each band is read from its floor, ``base + rate * (amount - floor)``, as the return and
    ``_Brackets.tax`` price it, never as an intercept plus a slope.
    """
    return Schedule(rule, measure, brackets.floors[1:], tuple(zip(brackets.bases, brackets.rates, strict=True)),
                    (owner,) * (len(brackets.floors) - 1), anchors=brackets.floors)


@lru_cache(maxsize=_KEPT)
def _california_chart(state: CaliforniaQuote) -> Schedule:
    """Return California's bracket chart on taxable income."""
    return _chart('CaliforniaChart', 'state_taxable', state.brackets)


def _formula_credit(state: CaliforniaQuote, federal_agi: float) -> float:
    """Return a formula exemption credit at one AGI, by the return's own formula (``state_plain.py:55-61``).

    The continuous phase-out (``CALIFORNIA_POLICY_V1``) takes the reduction in proportion to
    AGI past the threshold. A forecast year rounds AGI half up to a dollar, and each started
    interval past the threshold takes one reduction. Each credit is floored at zero.
    """
    if state.policy == CALIFORNIA_POLICY_V1:
        reduction = state.credit_reduction * max(0.0, federal_agi - state.credit_threshold) / state.credit_step
        return max(0.0, state.credit_count * (state.credit - reduction))
    excess = max(0.0, floor(federal_agi + 0.5) - state.credit_threshold)
    return state.credit_count * max(0.0, state.credit - state.credit_reduction * ceil(excess / state.credit_step))


@lru_cache(maxsize=_KEPT)
def california_schedules(state: CaliforniaQuote) -> tuple[Schedule, ...]:
    """Return California's chart and, unless the credit phases out continuously, its credit staircase.

    The staircase is on federal AGI. Step ``k`` starts at the threshold plus ``k`` intervals
    plus 0.50 dollars, because AGI is rounded half up to a dollar first, and the higher step
    owns that amount. ``period`` gives the first knot, the interval and the number of steps.
    """
    chart = _california_chart(state)
    policy = state.exemption
    if policy is not None:
        first, interval, count = float(policy.threshold), float(policy.interval), len(policy.agi_cutoffs())
        groups = tuple(policy.credit(policy.threshold + step * policy.interval) for step in range(count + 1))
        values = tuple(float(adult + dependent) for adult, dependent in groups)
    elif state.policy == CALIFORNIA_POLICY_V1:
        return (chart,)
    else:
        first, interval, reduction = state.credit_threshold, state.credit_step, state.credit_reduction
        if first != floor(first) or interval != floor(interval) or interval <= 0 or reduction < 0:
            raise NeedsReview('CaliforniaExemptionSteps: the credit steps need a whole-dollar threshold and '
                              'interval and a reduction that is not negative.')
        count = ceil(state.credit / reduction) if reduction > 0 and state.credit > 0 else 0
        values = tuple(state.credit_count * max(0.0, state.credit - reduction * step) for step in range(count + 1))
    knots = tuple(first + step * interval + 0.5 for step in range(count))
    steps = Schedule('CaliforniaExemptionSteps', 'federal_agi', knots, tuple((value, 0.0) for value in values),
                     ('right',) * count, period=(first + 0.5, interval, count) if count else None)
    return chart, steps


@lru_cache(maxsize=_KEPT)
def kansas_schedules(joint: bool, primary_age: int, spouse_age: int | None) -> tuple[Schedule, ...]:
    """Return the Kansas chart on Kansas AGI: zero up to the deduction and exemption, then two rates."""
    amounts = KANSAS_JOINT_AMOUNTS if joint else KANSAS_SINGLE_AMOUNTS
    aged = int(primary_age >= 65) + int(joint and spouse_age is not None and spouse_age >= 65)
    start = float(amounts.standard_deduction + amounts.age_addition * aged + amounts.personal_exemption)
    band = start + amounts.lower_band_limit
    pieces = ((0.0, 0.0), (0.0, KANSAS_LOWER_RATE), (amounts.lower_band_limit * KANSAS_LOWER_RATE, KANSAS_UPPER_RATE))
    return (Schedule('KansasChart', 'state_agi', (start, band), pieces, ('left', 'left'), anchors=(0.0, start, band)),)


def _oregon_deduction(state: SharedStateQuote) -> float:
    """Return Oregon's standard deduction for the year, with the age additions (lines 86-88)."""
    aged = int(state.primary_age >= oregon.AGE) + int(state.joint and state.spouse_age >= oregon.AGE)
    year = oregon.amounts(state.tax_index)
    if state.joint:
        return year.joint_deduction + oregon.JOINT_AGE_ADDITION * aged
    return year.single_deduction + oregon.SINGLE_AGE_ADDITION * aged


@lru_cache(maxsize=_KEPT)
def oregon_schedules(state: SharedStateQuote) -> tuple[Schedule, Schedule, Schedule]:
    """Return Oregon's subtraction cap by AGI tier, its chart, and its exemption credit by AGI.

    A tier starts at its whole-dollar limit, which the higher tier owns. The credit ends
    above its limit, which the lower side owns. Limits double on a joint return. Every
    indexed amount is the quote's own (``oregon_shared_quote.amounts``). The chart's bases
    are the whole dollars the return prints (``oregon_shared_quote.chart_bases``), so the tax
    may jump at a floor, which the band below owns ("not over"). With ``CHART_ROUNDED`` off
    the bases are the exact cumulative tax and the band above owns the floor, as before OR-2.
    """
    year, filers = oregon.amounts(state.tax_index), 2 if state.joint else 1
    lower, middle = (floor_ * filers for floor_ in year.single_floors)
    brackets = _Brackets.from_slopes(
        (0.0, float(lower), float(middle), float(_SINGLE_TOP * filers)), (oregon.LOWER_RATE, *oregon.STEPS))
    if oregon.CHART_ROUNDED:
        brackets = replace(brackets, bases=(0.0, *(float(base) for base in oregon.chart_bases(year, filers))))
    chart = _chart('OregonChart', 'state_taxable', brackets, 'left' if oregon.CHART_ROUNDED else 'right')
    caps = tuple((float(cap), 0.0) for cap in year.caps)
    tiers = Schedule('OregonCapTier', 'federal_agi', tuple(float(limit * filers) for limit in oregon.CAP_TIERS),
                     caps, ('right',) * len(oregon.CAP_TIERS))
    credit = float(year.exemption_credit * filers)
    cutoff = Schedule('OregonExemptionCutoff', 'federal_agi', (float(oregon.EXEMPTION_LIMIT * filers),),
                      ((credit, 0.0), (0.0, 0.0)), ('left',))
    return tiers, chart, cutoff


@lru_cache(maxsize=_KEPT)
def missouri_schedules(state: SharedStateQuote) -> tuple[Schedule, Schedule, Schedule, Schedule]:
    """Return Missouri's deduction rate by AGI tier, the owner share, and each owner's chart.

    The share schedule gives the primary owner's whole percent from the ratio of the owners'
    amounts: percent ``n`` ends at ``n + 0.5`` percent, which the higher percent owns. Each
    owner's chart is the 2027 chart itself, read as the return reads it
    (``missouri_shared_quote.chart_tax``): on taxable income divided by the year's scale,
    against the unscaled floors, then multiplied by the scale (``_missouri``). The chart's
    bases are rounded dollars, so the tax jumps at each floor; the lower band owns it.
    """
    tiers = Schedule('MissouriFederalDeductionTier', 'state_agi', tuple(float(b) for b in _FEDERAL_DEDUCTION_BOUNDS),
                     tuple((rate, 0.0) for rate in _FEDERAL_DEDUCTION_RATES), ('left',) * len(_FEDERAL_DEDUCTION_BOUNDS))
    share = Schedule('MissouriOwnerShare', SHARE, tuple((2 * percent + 1) / 200 for percent in range(100)),
                     tuple((float(percent), 0.0) for percent in range(101)), ('right',) * 100)
    pieces = tuple((float(base), rate) for base, rate in zip(_BASES, _RATES, strict=True))
    knots = tuple(float(bound) for bound in _BOUNDS)
    primary, spouse = (Schedule(rule, measure, knots, pieces, ('left',) * len(knots), anchors=(0.0, *knots))
                       for rule, measure in (('MissouriChartPrimary', 'mo_owner_taxable_1'),
                                             ('MissouriChartSpouse', 'mo_owner_taxable_2')))
    return tiers, share, primary, spouse


def year_schedules(tax: YearTax) -> tuple[Schedule, ...]:
    """Return every schedule the year's state tax reads; none for a state with no income tax."""
    state = tax.state
    if isinstance(state, NoStateIncomeTax):
        return ()
    if isinstance(state, CaliforniaQuote):
        return california_schedules(state)
    if isinstance(state, KansasQuote):
        return kansas_schedules(state.filing_status == 'MFJ', state.primary_age, state.spouse_age)
    if isinstance(state, SharedStateQuote):
        if state.policy == KANSAS_SHARED_POLICY:
            return kansas_schedules(state.joint, state.primary_age, state.spouse_age)
        if state.policy == OREGON_SHARED_POLICY:
            return oregon_schedules(state)
        if state.policy == MISSOURI_POLICY:
            return missouri_schedules(state)
    raise NeedsReview(f'No schedule describes the state quote {type(state).__name__}.')


def _california(ops: _Ops, state: CaliforniaQuote, tax: YearTax, income: TaxInputs,
                measures: Mapping[str, Local]) -> Local:
    """Price California (state_plain.py:52-66): its own loss limit, chart, surcharge and credit."""
    zero, chart = _const(0.0), _california_chart(state)
    federal_agi = _need(measures, 'federal_agi')
    capital = ops.max2('CaliforniaLossLimit', _const(-tax.loss_limit),
                       ops.sub(_need(measures, 'realized_gain'), _const(income.opening_ca_loss)))
    # The plain order: income before Social Security, then the HSA add-back, capital and dividends.
    before_ss = ops.add(ops.add(ops.add(_const(income.ordinary_income), _need(measures, 'traditional_draw')),
                                _need(measures, 'conversion')), _kept(ops, income.investment_interest, measures))
    agi = ops.note('state_agi', ops.add(ops.add(ops.add(before_ss, _const(income.hsa_contribution)),
                                                ops.note('capital', capital)),
                                        _kept(ops, income.qualified_dividends, measures)))
    taxable = ops.note('taxable', ops.max2('CaliforniaDeduction', zero, ops.sub(agi, _const(state.deduction))))
    surcharge = ops.max2('CaliforniaSurcharge', zero, ops.sub(taxable, _const(state.surtax_threshold)))
    before = ops.note('before_credit', ops.add(ops.lookup(chart, taxable), ops.scale(state.surtax_rate, surcharge)))
    if state.exemption is None and ops.tr is None:
        # At one point a formula credit is the return's own formula: a forecast table off whole dollars still prices.
        credit = _const(_formula_credit(state, federal_agi[0]))
    elif state.exemption is not None or state.policy != CALIFORNIA_POLICY_V1:
        credit = ops.lookup(california_schedules(state)[1], federal_agi)
    else:
        excess = ops.max2('CaliforniaPhaseOutStart', zero, ops.sub(federal_agi, _const(state.credit_threshold)))
        credit = ops.max2('CaliforniaPhaseOutEnd', zero, ops.sub(
            _const(state.credit_count * state.credit),
            ops.scale(state.credit_count * state.credit_reduction / state.credit_step, excess)))
    return ops.max2('CaliforniaCreditFloor', zero, ops.sub(before, ops.note('credit', credit)))


def _kept(ops: _Ops, amount: float, measures: Mapping[str, Local]) -> Local:
    """Return the part of a sale-zero income amount that what stays invested earns.

    The income of what stays invested is the amount times ``retained_share``
    (``quote.pooled_sale``), computed directly as the H2 rule writes it, never as the whole
    amount less the part sold. A caller that gives no share prices a point with no sale.
    """
    share = measures.get('retained_share')
    return _const(amount) if share is None else ops.scale(amount, share)


def _kansas(ops: _Ops, chart: Schedule, income: TaxInputs, measures: Mapping[str, Local]) -> Local:
    """Price Kansas (kansas_tax.py:158-171): Kansas AGI in the plain order, on one chart."""
    agi = _need(measures, 'federal_agi')
    if isinstance(income, _tax.KansasTaxInputs):
        agi = ops.add(ops.add(agi, _const(income.federal_exempt_non_kansas_municipal_interest)),
                      _const(income.federal_excluded_kpers_contributions))
        agi = ops.sub(ops.sub(ops.sub(agi, _need(measures, 'taxable_ss')),
                              _const(income.federal_taxable_kansas_exempt_retirement)),
                      _kept(ops, income.federal_taxable_us_obligation_interest, measures))
    else:
        agi = ops.sub(agi, _need(measures, 'taxable_ss'))
    return ops.lookup(chart, ops.note('state_agi', agi))


def _oregon(ops: _Ops, state: SharedStateQuote, measures: Mapping[str, Local]) -> Local:
    """Price Oregon (oregon_shared_quote.py:137-145): capped federal-tax subtraction, chart, credit."""
    zero, (tiers, chart, cutoff) = _const(0.0), oregon_schedules(state)
    federal_agi = _need(measures, 'federal_agi')
    eligible = ops.max2('OregonEligibleTaxFloor', zero, _need(measures, 'eligible_federal_tax'))
    subtraction = ops.min2('OregonSubtractionCap', eligible, ops.lookup(tiers, federal_agi))
    agi = ops.note('state_agi', ops.sub(federal_agi, _need(measures, 'taxable_ss')))
    taxable = ops.note('taxable', ops.max2('OregonTaxableFloor', zero,
                                           ops.sub(ops.sub(agi, _const(_oregon_deduction(state))), subtraction)))
    return ops.max2('OregonCreditFloor', zero, ops.sub(ops.lookup(chart, taxable),
                                                       ops.note('credit', ops.lookup(cutoff, federal_agi))))


def _missouri(ops: _Ops, state: SharedStateQuote, income: TaxInputs, measures: Mapping[str, Local]) -> Local:
    """Price Missouri (missouri_shared_quote.py:75-104, missouri_tax.py:198-231) owner by owner."""
    household = income.household
    if household is None:
        raise NeedsReview('The Missouri schedules need the household amounts.')
    zero, (tiers, share, primary_chart, spouse_chart) = _const(0.0), missouri_schedules(state)
    federal_agi, benefits = _need(measures, 'federal_agi'), _need(measures, 'taxable_ss')
    capital, draw = _need(measures, 'federal_capital'), _need(measures, 'traditional_draw')
    gain = ops.max2('MissouriGainSubtraction', zero, capital)
    if state.joint:
        wage_share = household.primary_wages / household.wages if household.wages > 0 else 0.0
        # The plain order (missouri_shared_quote.owners): the shared half, then the primary's own lines.
        shared = ops.scale(0.5, ops.add(ops.add(ops.add(ops.add(
            _const(household.other_income), _kept(ops, income.investment_interest, measures)),
            _kept(ops, income.qualified_dividends, measures)), benefits), capital))
        first = _const(household.primary_wages - (household.deferral + household.hsa_contribution) * wage_share)
        if household.account_owner == 1:
            first = ops.add(first, ops.add(draw, _need(measures, 'conversion')))
        first = ops.add(first, shared)
        owners = [first, ops.sub(federal_agi, first)]
        aged = (int(state.primary_age >= 62) + int(state.spouse_age >= 62)) / 2
    else:
        owners, aged = [federal_agi], float(state.primary_age >= 62)
    # Each owner's federal AGI is floored at zero and capped at the return's, which is itself floored.
    owners = [ops.sub(ops.max2('MissouriOwnerAgiFloor', zero, ops.min2(
        'MissouriOwnerAgiCap', federal_agi, ops.max2('MissouriOwnerAgiFloor', zero, owner))),
        ops.scale(1 / len(owners), gain)) for owner in owners]
    agi = ops.note('state_agi', ops.add(owners[0], owners[1]) if state.joint else owners[0])
    limit = _PRIVATE_PENSION_COMBINED_LIMIT if state.joint else _PRIVATE_PENSION_SINGLE_LIMIT
    phase_out = ops.max2('MissouriPensionPhaseOut', zero, ops.sub(ops.sub(agi, benefits), _const(limit)))
    pension = ops.max2('MissouriPensionFloor', zero, ops.sub(
        ops.min2('MissouriPensionCap', _const(_PRIVATE_PENSION_CAP), draw), phase_out))
    eligible = ops.max2('MissouriEligibleTaxFloor', zero, _need(measures, 'eligible_federal_tax'))
    cap = _federal_deduction_parameters(0, state.joint)[1]
    deduction = ops.min2('MissouriFederalDeductionCap', _const(cap), ops.mul(ops.lookup(tiers, agi), eligible))
    # The return's order (missouri_tax._estimate_owner_tax): each subtraction in turn; public pensions are zero.
    remaining = ops.sub(ops.sub(ops.sub(agi, ops.scale(aged, benefits)), pension), deduction)
    taxable = ops.note('taxable', ops.max2('MissouriTaxableFloor', zero,
                                           ops.sub(remaining, _const(state.federal_deduction))))
    scale = state.tax_index / (1 + state.inflation)

    def owner_tax(chart: Schedule, amount: Local) -> Local:
        """Price one owner as the return does: the 2027 chart on amount / scale, times scale."""
        return ops.scale(scale, ops.lookup(chart, ops.div(amount, scale)))

    if not state.joint:
        return owner_tax(primary_chart, taxable)
    # The return's split (missouri_tax._state_taxable_income): taxable x percent / 100, whole at 0 and 100.
    percent = ops.share_lookup(share, owners[0], owners[1], agi)
    if percent[0] >= 100:
        first_taxable = taxable
    elif percent[0] <= 0:
        first_taxable = zero
    else:
        first_taxable = ops.div(ops.mul(taxable, percent), 100.0)
    return ops.add(owner_tax(primary_chart, first_taxable), owner_tax(spouse_chart, ops.sub(taxable, first_taxable)))


def _state(ops: _Ops, tax: YearTax, income: TaxInputs, measures: Mapping[str, Local]) -> Local:
    """Price the year's state income tax on the given arithmetic."""
    state = tax.state
    if isinstance(state, NoStateIncomeTax):
        return _const(0.0)
    if isinstance(state, CaliforniaQuote):
        return _california(ops, state, tax, income, measures)
    if isinstance(state, SharedStateQuote) and state.policy == OREGON_SHARED_POLICY:
        return _oregon(ops, state, measures)
    if isinstance(state, SharedStateQuote) and state.policy == MISSOURI_POLICY:
        return _missouri(ops, state, income, measures)
    return _kansas(ops, year_schedules(tax)[0], income, measures)


def state_value(tax: YearTax, income: TaxInputs, measures: Mapping[str, float]) -> float:
    """Return the state income tax at one point, read from the schedules alone.

    ``measures`` holds plain amounts under the names ``state_local`` reads. This is the value
    the schedule data stands for; it uses no primitive and notes no rule change. A request
    the plain state classes refused raises ``ValueError`` (``refuse_request``).
    """
    refuse_request(tax, income, measures)
    return _state(_Ops(None), tax, income, {name: _const(value) for name, value in measures.items()})[0]


def request_measures(request: StateQuoteRequest, share: float) -> dict[str, float]:
    """Return the measures of one priced request, as ``state_value`` reads them.

    ``share`` is the share of the brokerage account a sale keeps (one with no sale); the
    eligible federal tax is the federal tax without the investment surtax less the premium credit.
    """
    return {'federal_agi': request.federal_agi, 'taxable_ss': request.federal_taxable_social_security,
            'traditional_draw': request.traditional_draw, 'conversion': request.conversion,
            'realized_gain': request.realized_gain, 'federal_capital': request.federal_capital_income,
            'eligible_federal_tax': request.federal_tax_without_niit - request.premium_credit,
            'retained_share': share}


def _kansas_return(state: KansasQuote, agi: float, tax: float) -> KansasTaxQuote:
    """Return the Kansas candidate's return lines around the schedule's tax (kansas_tax.py:158-181)."""
    joint = state.filing_status == 'MFJ'
    amounts = KANSAS_JOINT_AMOUNTS if joint else KANSAS_SINGLE_AMOUNTS
    aged = int(state.primary_age >= 65) + int(joint and state.spouse_age is not None and state.spouse_age >= 65)
    deduction = amounts.standard_deduction + amounts.age_addition * aged
    return KansasTaxQuote(state.year.tax_year, state.year.source_year, state.year.projected, agi, deduction,
                          amounts.personal_exemption, max(0.0, agi - deduction - amounts.personal_exemption), tax)


def price_state(tax: YearTax, income: TaxInputs, request: StateQuoteRequest, share: float, *,
                detail: bool) -> StateQuoteResult:
    """Price one request's state income tax and payroll from the schedules: the engine's one state form.

    The tax is ``state_value`` on the request's measures, bit for bit. The return's lines come
    from the same composition: state AGI, taxable income, the credit and the tax before it;
    with ``detail`` California's closing loss carry as well. Payroll is the request's own
    (SDI, or Oregon's employee payroll), as before. A state with no income tax is zero.
    """
    state = tax.state
    if isinstance(state, NoStateIncomeTax):
        if request.kansas is not None:
            raise ValueError('Kansas income facts require the Kansas policy.')
        return StateQuoteResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    if isinstance(state, SharedStateQuote) and request.household is None:
        raise ValueError('The shared state rows need the household amounts.')
    if isinstance(state, KansasQuote) and any(
            type(value) not in (int, float) for value in (request.traditional_draw, request.conversion, request.realized_gain)):
        raise ValueError('The Kansas funding candidate requires finite gains and non-negative distributions.')
    measures = request_measures(request, share)
    refuse_request(tax, income, measures)
    notes: dict[str, float] = {}
    found = _state(_Ops(None, notes), tax, income, {name: _const(value) for name, value in measures.items()})[0]
    agi, taxable, credit = notes['state_agi'], notes.get('taxable', 0.0), notes.get('credit', 0.0)
    if isinstance(state, CaliforniaQuote):
        capital = notes['capital']
        closing = (_closing_loss(request.realized_gain, request.opening_state_loss, capital, agi, state.deduction)
                   if detail else 0.0)
        return StateQuoteResult(agi, capital, taxable, credit, found, request.sdi if state.sdi_rate is not None else 0.0,
                                closing, state_deduction=state.deduction, tax_before_credit=notes['before_credit'])
    if isinstance(state, KansasQuote):
        return StateQuoteResult(0.0, 0.0, 0.0, 0.0, found, 0.0, 0.0, tax_before_credit=found,
                                kansas=_kansas_return(state, agi, found))
    if state.policy == KANSAS_SHARED_POLICY:
        joint = state.joint
        aged = int(state.primary_age >= 65) + int(joint and state.spouse_age >= 65)
        amounts = KANSAS_JOINT_AMOUNTS if joint else KANSAS_SINGLE_AMOUNTS
        taxable = max(0.0, agi - (amounts.standard_deduction + amounts.age_addition * aged) - amounts.personal_exemption)
    return StateQuoteResult(agi, 0.0, taxable, credit, found, request.sdi, 0.0, tax_before_credit=found + credit)


def state_local(tr: Trace, facts: QuoteFacts, measures: Mapping[str, Local]) -> Local:
    """Return the state income tax near the position as a local value.

    ``measures`` holds the local values named in ``quote_local.MEASURES`` that the federal
    steps have filled. A state with no income tax returns zero and adds nothing to the trace.
    A measure the state needs and does not find raises ``NeedsReview``; a measure that is not
    finite raises ``ValueError``. The sign checks of ``refuse_request`` are left to the point
    price: a local measure can sit a rounding below zero where the plain one is floored.
    """
    if facts.missouri_quote is not None:
        raise NeedsReview('The Missouri at-par quote is priced outside the schedules.')
    if not all(isfinite(part) for value in measures.values() for part in value):
        raise ValueError('The state tax needs finite measures.')
    return _state(_Ops(tr), facts.tax, facts.income, measures)
