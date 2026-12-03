"""Independent Oregon funding search for signed brokerage gains and losses.

The request domain is the whole-cent lattice plus exact account and capital
loss phase endpoints. Balances, basis, cash facts and tax quotes retain their
precision. The search finds the earliest funded request on this domain or the
earliest request with the best shortfall. It is a reference for ordinary
income and proportional long-term brokerage gains or losses. It excludes
conversions, Social Security, other investment income and state adjustments.
"""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from itertools import chain, pairwise
from math import ceil, floor, inf
from sys import float_info

from .funding import FundingInputs
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .oregon_guarded_search import _ACA_BREAKS, _MAX_DOLLARS, _aca_max_slope, _bounded, _first_true
from .oregon_tax import OregonIncomeBasis, _amount, _federal_agi_boundaries, _income_chart
from .tax import YearTax


# The established chart guard allows $0.000002 at the $10m income limit.
# Continue to separate certified signs from this band after exact cash and ACA pricing.
_OREGON_PRECISION_BUFFER = Fraction(2, 1_000_000)


@dataclass(frozen=True, slots=True)
class OregonSignedFundingResult:
    """Selected actual draws, basis, tax quote and unrounded cash settlement."""

    requested_draw: float
    taxable_draw: float
    traditional_draw: float
    roth_draw: float
    realized_gain: float
    basis_removed: float
    tax: OregonFundingTax
    margin: float
    funded: bool


@dataclass(frozen=True, slots=True)
class _DrawPlan:
    """Keep the opening values, account order and proportional basis in exact dollars."""

    brokerage: Fraction
    traditional: Fraction
    roth: Fraction
    mandatory: Fraction
    preferred: Fraction
    gain_share: Fraction
    fixed_cash: Fraction

    def phases(self, loss_limit: Fraction, opening_loss: Fraction) -> list[Fraction]:
        """Identify draw-order changes and the federal capital-loss thresholds."""
        broker_start = self.mandatory + self.preferred
        broker_end = broker_start + self.brokerage
        traditional_end = self.traditional + self.brokerage
        points = {Fraction(0), self.mandatory, broker_start, broker_end, traditional_end, traditional_end + self.roth}
        if self.gain_share:
            for target in (opening_loss - loss_limit, opening_loss):
                brokerage = target / self.gain_share
                if 0 < brokerage < self.brokerage:
                    points.add(broker_start + brokerage)
        return sorted(points)

    def draws(self, request: Fraction) -> tuple[Fraction, Fraction, Fraction]:
        """Draw mandatory traditional funds, then preferred, brokerage, remaining traditional, and Roth."""
        remaining = max(Fraction(0), request - self.mandatory)
        preferred = min(self.preferred, remaining)
        brokerage = min(self.brokerage, remaining - preferred)
        traditional = min(self.traditional, self.mandatory + remaining - brokerage)
        roth = max(Fraction(0), remaining - brokerage - (traditional - self.mandatory))
        return brokerage, traditional, roth


@dataclass(frozen=True, slots=True)
class _Quote:
    """Keep exact cash accounting and the federal and state candidate quote."""

    draws: tuple[Fraction, Fraction, Fraction]
    gain: Fraction
    tax: OregonFundingTax
    margin: Fraction
    exact_tax_due: Fraction | None


def _dollars(value: object, label: str) -> Fraction:
    """Read the supplied decimal value with the existing Oregon amount guard."""
    return Fraction(str(_bounded(value, label)))


def _draw_plan(
    pricer: OregonCandidatePricer, cash: FundingInputs, opening_brokerage_basis: float | None, aca_eligible: bool,
) -> _DrawPlan:
    """Reject unsupported income and cash facts before searching."""
    if not isinstance(pricer, OregonCandidatePricer) or not isinstance(cash, FundingInputs):
        raise ValueError('Oregon signed funding requires a candidate pricer and funding inputs.')
    income = pricer.income
    for label, values in (
        ('investment income', (income.qualified_dividends, income.investment_interest, income.tax_exempt_interest)),
        ('Social Security', (income.social_security,)),
        ('state income adjustments', (pricer.oregon_income_additions, pricer.oregon_income_subtractions)),
        ('conversion requests', (cash.requested_conversion,)),
    ):
        if any(type(value) not in (int, float) or value != 0 for value in values):
            raise ValueError(f'Oregon signed funding excludes {label}.')
    if cash.conversion_allowed is not False:
        raise ValueError('Oregon signed funding requires conversion to be disabled.')
    if type(cash.order) is not int or cash.order not in (1, 2):
        raise ValueError('Oregon signed funding requires withdrawal order 1 or 2.')
    premiums = tuple(_bounded(value, label) for value, label in
                     ((cash.aca_actual, 'ACA eligible premiums'), (cash.aca_benchmark, 'ACA benchmark premium'),
                      (cash.aca_fpl, 'ACA poverty guideline')))
    covered = all(premiums) if aca_eligible else not any(premiums)
    if (type(aca_eligible) is not bool or not covered
            or premiums != (pricer.aca_actual, pricer.aca_benchmark, pricer.aca_fpl)):
        raise ValueError('Oregon signed funding requires matching ACA facts and explicit eligibility.')

    brokerage = _dollars(cash.taxable_available, 'brokerage capacity')
    traditional = _dollars(cash.traditional_available, 'traditional capacity')
    roth = _dollars(cash.roth_available, 'Roth capacity')
    mandatory = _dollars(cash.mandatory, 'mandatory draw')
    headroom = _dollars(cash.headroom, 'traditional headroom')
    if mandatory > traditional or traditional > _dollars(cash.opening_traditional, 'opening traditional balance'):
        raise ValueError('Oregon signed funding requires mandatory and eligible traditional balances in order.')
    ratio = _dollars(cash.basis_ratio, 'brokerage basis ratio')
    basis = (brokerage * ratio if opening_brokerage_basis is None else
             _dollars(opening_brokerage_basis, 'opening brokerage basis'))
    gain_share = 1 - basis / brokerage if brokerage else Fraction(0)
    _bounded(income.opening_federal_loss, 'opening federal loss')
    _bounded(income.hsa_contribution, 'HSA contribution')
    _bounded(income.payroll_tax, 'federal payroll tax')
    ordinary = _amount(income.ordinary_income, 'ordinary income', allow_negative=True)
    if abs(ordinary) + brokerage + traditional + roth > _MAX_DOLLARS or basis > _MAX_DOLLARS:
        raise ValueError('Oregon signed funding exceeds the supported income, capacity or basis.')
    # Fixed costs move each margin by the same amount. They can accumulate
    # over long stress horizons without affecting the tax quote's precision.
    obligations = (Fraction(str(_amount(cash.required_spending, 'required spending')))
                   + Fraction(str(_amount(cash.opening_tax_payable, 'opening unpaid tax'))))
    if obligations > Fraction.from_float(float_info.max):
        raise ValueError('Oregon signed funding combined nominal obligations exceed the finite settlement range.')
    fixed_cash = _dollars(cash.cash_income, 'cash income') + _dollars(cash.hsa_paid, 'HSA payment') - obligations
    return _DrawPlan(brokerage, traditional, roth, mandatory, min(traditional - mandatory, headroom)
                     if cash.order == 2 else Fraction(0), gain_share, fixed_cash)


def _validate_rates(year: YearTax, aca_eligible: bool, *, credit_loss_rate: float = 0,
                    ordinary_only: bool = False) -> None:
    """Certify continuous federal schedules and a positive smooth cash-margin slope."""
    for label, brackets in (('ordinary', year._ordinary), ('gains', year._gains)):
        if (not brackets.floors or brackets.floors[0] != 0 or not brackets.bases or brackets.bases[0] != 0
                or len(brackets.floors) != len(brackets.rates) or len(brackets.floors) != len(brackets.bases)):
            raise ValueError(f'Oregon signed funding requires complete federal {label} brackets.')
        for rate in brackets.rates:
            _bounded(rate, f'federal {label} marginal rate')
        for threshold in brackets.floors:
            _bounded(threshold, f'federal {label} threshold')
        for index, (lower, upper) in enumerate(pairwise(brackets.floors)):
            if (lower > upper or brackets.rates[index] > brackets.rates[index + 1]
                    or brackets.bases[index + 1] != brackets.bases[index] + (upper - lower) * brackets.rates[index]):
                raise ValueError(f'Oregon signed funding requires continuous federal {label} brackets.')
    for threshold in (year.loss_limit, year.federal_deduction, year._amt_exemption, year._amt_phaseout,
                      year._amt_threshold, year._niit_threshold):
        _bounded(threshold, 'federal threshold')
    for rate in (year._amt_rate, year._amt_upper_rate, year._amt_phaseout_rate, year._niit_rate):
        _bounded(rate, 'federal marginal rate')

    # Regular or tentative AMT tax is nondecreasing in the only changing
    # income (ordinary or gain). Moving a fixed gain up the preferential
    # stack adds at most the difference between the highest and lowest gain
    # rates. Applying preferential AMT rates cannot increase the bound on
    # the AMT taxable amount's slope when those rates stay below AMT rates.
    gains = year._gains.rates
    if max(gains) > min(year._amt_rate, year._amt_upper_rate) or year._amt_phaseout_rate > 1:
        raise ValueError('Oregon signed funding requires bounded preferential marginal rates.')
    amt = max(year._amt_rate, year._amt_upper_rate) * (1 + year._amt_phaseout_rate)
    federal = max(max(year._ordinary.rates), amt)
    if not ordinary_only:
        federal = federal + max(gains) - min(gains) + year._niit_rate
    aca = _aca_max_slope(year) if aca_eligible else 0
    if federal + aca > .89:
        raise ValueError('Oregon signed funding requires bounded combined federal and ACA marginal rates.')
    if federal + aca + credit_loss_rate > .89:
        raise ValueError('Oregon IRA funding requires bounded tax and retirement-credit marginal rates.')


def _near_par_chart_ranks(
    lo: int, hi: int, quote: Callable[[int], OregonFundingTax], edge: float, direction: int,
) -> tuple[int, int] | None:
    """Locate the ranks that need exact quotes near a rounded Oregon chart edge."""
    def offset(rank: int) -> float:
        """Orient the chart test with the phase's exact income direction."""
        return direction * (quote(rank).oregon.taxable_income - edge)

    # The verified operations stay within the bounded dollar domain. Allow
    # a millionth of a dollar of rounding error, over 500 binary64 spacings
    # at the domain scale. A quote two error bounds below or above the edge
    # certifies all earlier or later ranks by mathematical monotonicity,
    # even if the quotes within the band are not themselves monotone.
    buffer = float(_OREGON_PRECISION_BUFFER)
    before = _first_true(lo, hi, lambda rank: offset(rank) >= -buffer)
    if before is None or offset(lo) > buffer:
        return None
    after = _first_true(lo, hi, lambda rank: offset(rank) > buffer)
    return max(lo, before - 1), hi if after is None else after


def _tax_boundaries(
    lo: int, hi: int, quote: Callable[[int], OregonFundingTax], *, joint: bool, fpl: float | Fraction,
    chart_limits: tuple[float, ...], near_par_direction: int, exact_magi: Callable[[int], Fraction] | None,
) -> tuple[set[int], int | None]:
    """Choose neighboring cent ranks and identify any region beyond the direct-pricing limit."""
    points = {lo, hi}
    last_verified = None

    def add(lower: int, upper: int, predicate: Callable[[int], bool]) -> None:
        """Look for the first boolean change in an ascending or descending phase."""
        initial = predicate(lower)
        if initial == predicate(upper):
            return
        cut = _first_true(lower, upper, lambda rank: predicate(rank) != initial)
        if cut is None:
            raise ArithmeticError('Oregon signed funding could not reconcile a tax boundary.')
        points.update((cut - 1, cut))

    if fpl:
        def magi(rank: int) -> float | Fraction:
            """Use the priced income definition at every Marketplace edge."""
            return exact_magi(rank) if exact_magi is not None else quote(rank).federal.aca_magi

        add(lo, hi, lambda rank: magi(rank) >= fpl)
        add(lo, hi, lambda rank: magi(rank) > 4 * fpl)
        for edge in _ACA_BREAKS[1:-1]:
            ratio = Fraction(str(edge)) if exact_magi is not None else edge
            add(lo, hi, lambda rank, ratio=ratio: magi(rank) / fpl >= ratio)

    exemption, subtraction = _federal_agi_boundaries(joint)
    add(lo, hi, lambda rank: quote(rank).federal.agi > exemption)
    for edge in subtraction:
        add(lo, hi, lambda rank, edge=edge: quote(rank).federal.agi >= edge)

    # In one ACA and federal-cap regime, the subtraction increases by
    # less than a dollar per AGI dollar. Oregon taxable income moves with
    # AGI. The chart bases are rounded and can jump either way at equality.
    for lower, upper in pairwise(sorted(points)):
        if upper - lower <= 1:
            continue
        for edge in chart_limits:
            if not near_par_direction:
                add(lower, upper, lambda rank, edge=edge: quote(rank).oregon.taxable_income > edge)
                continue
            interval = _near_par_chart_ranks(lower, upper, quote, edge, near_par_direction)
            if interval is None:
                continue
            start, end = interval
            if end - start < 10_000:
                points.update(range(start, end + 1))
            else:
                points.add(start)
                last_verified = start if last_verified is None else min(last_verified, start)
    return points, last_verified


def solve_oregon_signed_funding(
    pricer: OregonCandidatePricer, cash: FundingInputs, *, aca_eligible: bool = False,
    opening_brokerage_basis: float | None = None,
) -> OregonSignedFundingResult:
    """Search whole-cent requests and exact account and loss-phase endpoints.

    The annual pricer supplies federal and Oregon rules for the same year.
    Supply explicit opening basis when available. Otherwise use the supplied
    proportional basis ratio. Balances up to $10 million retain fractional
    dollars. Fixed spending and prior unpaid tax can grow independently of
    the quote limits, up to a combined finite settlement amount. Brokerage
    with less than $0.001 of gain or loss per sale dollar
    uses direct pricing when it can reach an Oregon chart edge. Such edge
    intervals have a limit of 10,000 ranks to guard eligibility decisions
    against binary64 noise.
    """
    plan = _draw_plan(pricer, cash, opening_brokerage_basis, aca_eligible)
    _validate_rates(pricer.federal_tax, aca_eligible)
    result, _ = _solve_quoted_funding(pricer, plan, lambda traditional, gain: pricer.price(
        traditional_draw=float(traditional), conversion=0, realized_gain=float(gain),
    ))
    return result


def _solve_quoted_funding(
    pricer: OregonCandidatePricer, plan: _DrawPlan, price: Callable[[Fraction, Fraction], OregonFundingTax], *,
    exact_ordinary_fpl: Fraction | None = None,
    exact_ordinary: Fraction | None = None,
    exact_aca_credit: Callable[[Fraction], Fraction] | None = None,
    exact_tax: Callable[[Fraction, Fraction, Fraction, OregonFundingTax], Fraction | None] | None = None,
    require_separated_margin: bool = False,
) -> tuple[OregonSignedFundingResult, _Quote]:
    """Search after the slope check and retain the exact selected cash quote."""
    joint = pricer.filing_status == 'MFJ'
    forecast = pricer.income_forecast
    chart = ((forecast.joint_chart if joint else forecast.single_chart) if forecast else
             _income_chart(joint, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026))
    chart_limits = tuple(upper for upper, _, _, _ in chart if upper != inf)
    phases = plan.phases(_dollars(pricer.federal_tax.loss_limit, 'federal loss limit'),
                         _dollars(pricer.income.opening_federal_loss, 'opening federal loss'))
    # In every cash-producing phase, apart from captured jumps, one dollar
    # yields at least $1 - .89 - .099 if income rises and at least $1 if it
    # falls. Use exact cash and the existing binary64 tax quote as supplied.
    ordinary = Fraction(str(pricer.income.ordinary_income)) if exact_ordinary is None else exact_ordinary

    @cache
    def quote(request: Fraction) -> _Quote:
        """Apply the exact balances and price the resulting candidate."""
        brokerage, traditional, roth = plan.draws(request)
        gain = brokerage * plan.gain_share
        tax = price(traditional, gain)
        credit = Fraction(str(tax.premium_credit)) if exact_aca_credit is None else exact_aca_credit(traditional)
        exact = exact_tax(ordinary + traditional, traditional, credit, tax) if exact_tax is not None else None
        liability = Fraction(str(tax.tax_due)) if exact is None else exact
        margin = plan.fixed_cash + brokerage + traditional + roth + credit - liability
        if (exact_aca_credit is not None or require_separated_margin) and exact is None and abs(margin) <= _OREGON_PRECISION_BUFFER:
            raise ValueError(f'Oregon {pricer.year} sampled inflation cannot certify the funding margin at tax precision.')
        return _Quote((brokerage, traditional, roth), gain, tax, margin, exact)

    def rank_tax(rank: int) -> OregonFundingTax:
        """Quote the account and tax state of a whole-cent request."""
        return quote(Fraction(rank, 100)).tax

    def rank_ordinary_magi(rank: int) -> Fraction:
        """Read exact MAGI for the confirmed ordinary-income at-cost path."""
        return ordinary + plan.draws(Fraction(rank, 100))[1]

    chosen = Fraction(0)
    near_par = 0 < abs(plan.gain_share) < Fraction('.001')
    for lower, upper in pairwise(phases):
        if quote(chosen).margin >= 0:
            break
        # Keep the endpoints as individual quotes. A fractional edge may
        # lie too close to a cent to infer its outcome from marginal rates.
        lo, hi = floor(lower * 100) + 1, ceil(upper * 100) - 1
        ranks: set[int] = set()
        last_verified = None
        if lo <= hi and upper > plan.mandatory:
            direction = (1 if plan.gain_share > 0 else -1) if (
                near_par and plan.draws(lower)[0] != plan.draws(upper)[0]
            ) else 0
            ranks, last_verified = _tax_boundaries(
                lo, hi, rank_tax, joint=joint, chart_limits=chart_limits, near_par_direction=direction,
                fpl=pricer.aca_fpl if exact_ordinary_fpl is None else exact_ordinary_fpl,
                exact_magi=None if exact_ordinary_fpl is None else rank_ordinary_magi,
            )
        previous = lower
        for request in chain((Fraction(rank, 100) for rank in sorted(ranks)), (upper,)):
            if last_verified is not None and request > Fraction(last_verified, 100):
                raise ValueError('Oregon signed funding near-par chart crossing exceeds the direct-pricing limit.')
            margin = quote(request).margin
            if margin > quote(chosen).margin:
                chosen = request
            if margin >= 0:
                lo, hi = floor(previous * 100) + 1, ceil(request * 100) - 1
                earlier = _first_true(lo, hi, lambda rank: quote(Fraction(rank, 100)).margin >= 0) if lo <= hi else None
                chosen = request if earlier is None else Fraction(earlier, 100)
                break
            previous = request

    selected = quote(chosen)
    brokerage, traditional, roth = selected.draws
    result = OregonSignedFundingResult(
        float(chosen), float(brokerage), float(traditional), float(roth), float(selected.gain),
        float(brokerage - selected.gain), selected.tax, float(selected.margin), selected.margin >= 0,
    )
    return result, selected
