"""The quote near one draw: its value, slope, curvature and distance to the next rule change.

``local_quote`` walks the same steps as the plain quote, in form order, but on local values:
each amount is ``v + s*t + q*t*t`` for ``t`` dollars of draw past the position. Every
``max``, ``min`` and chart is read through a schedule primitive, which notes in a trace how
far the draw can move before that rule changes. The result describes the cash margin up to
the nearest change. ``STEPS`` and ``MEASURES`` are shared with the VBA kernel and fix the
order of evaluation and the names a rule may read.

Brokerage interest and dividends are the income of what a sale leaves invested, so they
fall as the brokerage draw rises: each is its sale-zero amount times ``retained_share``, the
share of the account that is kept, whose slope is minus one over the opening value while the
brokerage account pays the draw (``quote.pooled_sale``). A state reads the same share.

The plain quote stays the paying arithmetic. The local quote is a description of it, checked
against it; where the two are compared the tolerance is a check tolerance only.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from .allocation import knot_ahead, local_draws
from .quote import QuoteFacts, pooled_sale, quote_cash
from .schedule import Change, Local, NeedsReview, Schedule, Trace, add, lookup, max2, min2, mul, ratio_lookup, scale, sub
from .shared_state_quote import SharedStateQuote
from .state_quote import CaliforniaQuote, KansasQuote, NoStateIncomeTax
from .state_schedules import state_local
from .tax import TaxInputs, YearTax
from .tax_charts import _Brackets

STEPS = ('Allocation', 'Income', 'SocialSecurity', 'OrdinaryTax', 'GainsTax', 'Niit', 'Amt', 'Magi',
         'PremiumCredit', 'StateTax', 'Total', 'Margin')
MEASURES = ('draw', 'taxable_draw', 'traditional_draw', 'roth_draw', 'conversion', 'realized_gain',
            'federal_capital', 'provisional', 'taxable_ss', 'ordinary', 'federal_agi', 'ordinary_taxable',
            'amt_income', 'marketplace_magi', 'marketplace_ratio', 'eligible_federal_tax', 'state_agi',
            'state_taxable', 'mo_owner_taxable_1', 'mo_owner_taxable_2', 'retained_share')


@dataclass(frozen=True, slots=True)
class LocalQuote:
    """The cash margin at one draw and its shape up to the next rule change.

    ``value`` is the plain ``quote_cash`` margin at the position. ``piece`` describes the
    margin on ``(pos, pos + distance)``. ``changes`` are the nearest rule changes.
    """

    value: float
    piece: Local
    distance: float
    changes: tuple[Change, ...]
    quadratic: bool


ZERO: Local = (0.0, 0.0, 0.0)


def _const(value: float) -> Local:
    """Return a local value that does not move with the draw."""
    return (float(value), 0.0, 0.0)


class _Measures(dict[str, Local]):
    """The named local values of one evaluation, filled in step order."""

    def put(self, name: str, value: Local) -> Local:
        """Store a measure under a declared name and return it."""
        if name not in MEASURES:
            raise NeedsReview(f'The measure {name} is not declared.')
        self[name] = value
        return value

    def need(self, name: str) -> Local:
        """Return a measure an earlier step filled, or say which one is missing."""
        if name not in self:
            raise NeedsReview(f'The measure {name} was read before any step filled it.')
        return self[name]


@cache
def _chart(rule: str, measure: str, brackets: _Brackets) -> Schedule:
    """Return a cumulative bracket chart as a schedule; the band above a floor owns the floor."""
    pieces = tuple((base - floor * rate, rate)
                   for floor, rate, base in zip(brackets.floors, brackets.rates, brackets.bases))
    return Schedule(rule, measure, brackets.floors[1:], pieces, ('right',) * (len(pieces) - 1))


@cache
def _amt_rates(threshold: float, rate: float, upper: float) -> Schedule:
    """Return the two alternative minimum tax rates as a schedule of the amount taxed."""
    return Schedule('AmtRates', 'amt_income', (threshold,),
                    ((0.0, rate), (rate * threshold - upper * threshold, upper)), ('left',))


@cache
def _marketplace(bands: tuple[tuple[float, float, float, float], ...], poverty: float) -> tuple[Schedule, ...]:
    """Return the Marketplace eligibility floor and cliff and the contribution rate by income ratio.

    Income below the poverty line or above four times it earns no credit: the line itself is
    eligible, and so is exactly four times it. The rate is fixed in the first and last bands
    and rises along each band between; a band owns its start, not its end.
    """
    floor = Schedule('MarketplaceFloor', 'marketplace_magi', (poverty,), ((0.0, 0.0), (1.0, 0.0)), ('right',))
    cliff = Schedule('MarketplaceCliff', 'marketplace_magi', (4.0 * poverty,), ((1.0, 0.0), (0.0, 0.0)), ('left',))
    pieces = [(bands[0][2], 0.0)]
    for start, end, low, high in bands[1:-1]:
        rise = (high - low) / (end - start)
        pieces.append((low - start * rise, rise))
    pieces.append((bands[-1][2], 0.0))
    knots = (bands[0][1], *(band[1] for band in bands[1:-1]))
    rates = Schedule('MarketplaceBands', 'marketplace_ratio', knots, tuple(pieces), ('right',) * len(knots))
    return floor, cliff, rates


def _premium_credit(tr: Trace, tax: YearTax, magi: Local, amounts: tuple[float, float, float]) -> Local:
    """Return the premium credit near the position for one set of Marketplace amounts.

    The household pays its income times a rate that depends on income over the poverty line,
    so the credit is curved inside a band whose rate rises.
    """
    actual, benchmark, poverty = amounts
    if actual <= 0 or benchmark <= 0 or poverty <= 0:
        return ZERO
    floor, cliff, rates = _marketplace(tax._aca_bands, poverty)
    eligible = mul(lookup(tr, floor, magi), lookup(tr, cliff, magi))
    contribution = mul(magi, ratio_lookup(tr, rates, magi, _const(poverty)))
    credit = min2(tr, 'MarketplaceCap', _const(actual),
                  max2(tr, 'MarketplaceCreditFloor', ZERO, sub(_const(benchmark), contribution)))
    return mul(eligible, credit)


def _state_payroll(tax: YearTax, income: TaxInputs) -> float:
    """Return the employee state payroll charge, which does not depend on the draw."""
    state = tax.state
    if isinstance(state, (NoStateIncomeTax, KansasQuote)):
        return 0.0
    if isinstance(state, CaliforniaQuote):
        return income.sdi if state.sdi_rate is not None else 0.0
    if isinstance(state, SharedStateQuote):
        return income.sdi
    raise NeedsReview(f'No payroll rule describes the state quote {type(state).__name__}.')


def _federal(tr: Trace, facts: QuoteFacts, m: _Measures) -> tuple[Local, Local, Local]:
    """Walk the federal return on local values and return the federal tax, the NIIT and the cash premium credit.

    The steps and their order are those of the plain tax quote. The federal tax returned
    leaves out the NIIT, which the states do not count.
    """
    tax, income = facts.tax, facts.income
    share, social, exempt = m.need('retained_share'), income.social_security, income.tax_exempt_interest
    interest, dividends = scale(income.investment_interest, share), scale(income.qualified_dividends, share)
    # Income
    before_ss = add(add(add(_const(income.ordinary_income), m.need('traditional_draw')), m.need('conversion')),
                    interest)
    capital = m.put('federal_capital', max2(tr, 'FederalLossLimit', _const(-tax.loss_limit),
                                            sub(m.need('realized_gain'), _const(income.opening_federal_loss))))
    provisional = m.put('provisional', add(add(add(add(before_ss, capital), dividends), _const(exempt)),
                                           _const(0.5 * social)))
    # SocialSecurity
    taxable_ss = ZERO
    if social:
        over_low = max2(tr, 'SocialSecurityLow', ZERO, sub(provisional, _const(tax._ss_low)))
        band = min2(tr, 'SocialSecurityHigh', over_low, _const(tax._ss_high - tax._ss_low))
        lower = min2(tr, 'SocialSecurityPlateau', scale(tax._ss_low_rate, band), _const(tax._ss_low_rate * social))
        over_high = max2(tr, 'SocialSecurityHigh', ZERO, sub(provisional, _const(tax._ss_high)))
        taxable_ss = min2(tr, 'SocialSecurityCap', _const(tax._ss_high_rate * social),
                          add(lower, scale(tax._ss_high_rate, over_high)))
    m.put('taxable_ss', taxable_ss)
    # OrdinaryTax
    gains = max2(tr, 'GainSign', ZERO, capital)
    ordinary = m.put('ordinary', add(add(before_ss, taxable_ss), min2(tr, 'GainSign', ZERO, capital)))
    agi = m.put('federal_agi', add(add(ordinary, gains), dividends))
    deduction = _const(tax.federal_deduction)
    ordinary_taxable = m.put('ordinary_taxable', max2(tr, 'FederalDeduction', ZERO, sub(ordinary, deduction)))
    ordinary_chart = _chart('OrdinaryChart', 'ordinary_taxable', tax._ordinary)
    ordinary_tax = lookup(tr, ordinary_chart, ordinary_taxable)
    # GainsTax
    taxable = max2(tr, 'TaxableIncomeFloor', ZERO, sub(agi, deduction))
    gain_taxable = max2(tr, 'GainTaxableFloor', ZERO, sub(sub(agi, deduction), ordinary_taxable))
    gains_chart = _chart('GainsChart', 'ordinary_taxable', tax._gains)
    under = lookup(tr, gains_chart, ordinary_taxable)
    stacked = sub(lookup(tr, gains_chart, add(ordinary_taxable, gain_taxable)), under)
    gains_tax = max2(tr, 'GainsTaxFloor', ZERO, min2(tr, 'GainsTaxCap', stacked,
                                                    sub(lookup(tr, ordinary_chart, taxable), ordinary_tax)))
    # Niit
    investment = max2(tr, 'NiitIncomeFloor', ZERO, add(add(interest, dividends), capital))
    over = max2(tr, 'NiitThreshold', ZERO, sub(agi, _const(tax._niit_threshold)))
    niit = scale(tax._niit_rate, min2(tr, 'NiitSwitch', investment, over))
    # Amt
    phased = scale(tax._amt_phaseout_rate, max2(tr, 'AmtPhaseOut', ZERO, sub(agi, _const(tax._amt_phaseout))))
    exemption = max2(tr, 'AmtExemptionGone', ZERO, sub(_const(tax._amt_exemption), phased))
    amt_income = m.put('amt_income', max2(tr, 'AmtIncomeFloor', ZERO, sub(agi, exemption)))
    preferential = min2(tr, 'AmtPreferentialCap', amt_income, add(gains, dividends))
    rates = _amt_rates(tax._amt_threshold, tax._amt_rate, tax._amt_upper_rate)
    split = add(lookup(tr, rates, sub(amt_income, preferential)),
                sub(lookup(tr, gains_chart, add(ordinary_taxable, preferential)), under))
    tentative = min2(tr, 'AmtPreferentialSwitch', lookup(tr, rates, amt_income), split)
    amt = max2(tr, 'AmtFloor', ZERO, sub(sub(tentative, ordinary_tax), gains_tax))
    # Magi
    magi = m.put('marketplace_magi', add(sub(add(agi, _const(social)), taxable_ss), _const(exempt)))
    # PremiumCredit: priced from the cash facts; a shared state reads its own copy of the amounts.
    cash = facts.cash
    amounts = (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl)
    if cash.aca_fpl > 0:
        m.put('marketplace_ratio', scale(1.0 / cash.aca_fpl, magi))
    credit = _premium_credit(tr, tax, magi, amounts) if facts.marketplace else ZERO
    household = income.household
    state_credit = ZERO
    if household is not None:
        state_credit = credit if tuple(household.marketplace) == amounts else _premium_credit(
            tr, tax, magi, household.marketplace)
    federal = add(add(ordinary_tax, gains_tax), amt)
    m.put('eligible_federal_tax', sub(federal, state_credit))
    return federal, niit, credit


def _from_knot(facts: QuoteFacts, pos: float, knot: float, convert: bool, side: int) -> LocalQuote:
    """Describe a position less than ``T0`` short of a split knot by the piece beyond the knot.

    Every piece is chosen ``T0`` past the position, so at such a position the account draws
    would take their slopes from beyond the knot and their values from before it, and the
    piece would miss the margin by the gap times the change of slope. The piece is instead
    the one found at the knot, moved back to the position; the distances grow by the gap.
    The value stays the plain margin at the position.
    """
    found = local_quote(facts, knot, convert, side)
    gap = knot - pos
    v, s, q = found.piece
    shift = abs(gap)
    changes = tuple(Change(change.distance + shift, change.rule, change.jump, change.owner)
                    for change in found.changes)
    return LocalQuote(float(quote_cash(facts, pos, convert).margin), (v - s * gap + q * gap * gap, s - 2.0 * q * gap, q),
                      found.distance + shift, changes, found.quadratic)


def local_quote(facts: QuoteFacts, pos: float, convert: bool, side: int = 1) -> LocalQuote:
    """Evaluate the quote at ``pos`` and describe the piece just after it (or before, ``side=-1``).

    Raises ``NeedsReview`` for owned brokerage, the Missouri at-par quote, a term above
    degree two and an undeclared measure.
    """
    if facts.missouri_quote is not None:
        raise NeedsReview('The Missouri at-par quote is fixed over the whole range, outside the schedules.')
    if facts.ownership is not None:
        raise NeedsReview('Owned brokerage is priced in exact decimals by owner, outside the schedules.')
    if side not in (1, -1):
        raise ValueError('The side is 1 for the piece after the position or -1 for the piece before it.')
    knot = knot_ahead(facts.allocation, float(pos), side, convert)
    if knot is not None:
        return _from_knot(facts, float(pos), knot, convert, side)
    tr, m, cash = Trace(side=side), _Measures(), facts.cash
    # Allocation
    draw = m.put('draw', (float(pos), 1.0, 0.0))
    taxable, traditional, roth, conversion = local_draws(tr, facts.allocation, draw, convert)
    m.put('taxable_draw', taxable)
    m.put('traditional_draw', traditional)
    m.put('roth_draw', roth)
    m.put('conversion', conversion)
    m.put('realized_gain', scale(1.0 - cash.basis_ratio, taxable))
    # The share kept is the plain quote's own value; it moves only while the brokerage draw does.
    kept = pooled_sale(cash.taxable_available, 0.0, cash.basis_ratio, taxable[0], 0.0, 0.0).share
    m.put('retained_share', (kept, -taxable[1] / cash.taxable_available if cash.taxable_available > 0 else 0.0, 0.0))
    # Income to PremiumCredit
    federal, niit, credit = _federal(tr, facts, m)
    # StateTax
    state = state_local(tr, facts, m) if facts.tax.state.charges_state_tax else ZERO
    # Total
    total = add(add(add(add(federal, niit), _const(facts.income.payroll_tax)), state),
                _const(_state_payroll(facts.tax, facts.income)))
    # Margin
    before_tax = sub(add(sub(add(_const(float(cash.cash_income)), add(add(taxable, traditional), roth)),
                             _const(float(cash.required_spending))), _const(float(cash.hsa_paid))),
                     _const(float(cash.opening_tax_payable)))
    piece = add(sub(before_tax, total), credit)
    tr.quadratic = piece[2] != 0.0
    distance, changes = tr.nearest()
    return LocalQuote(float(quote_cash(facts, pos, convert).margin), piece, distance, changes, tr.quadratic)
