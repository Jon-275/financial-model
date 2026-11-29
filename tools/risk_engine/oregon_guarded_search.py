"""Independent Oregon funding verification for a restricted 2027 cent domain.

The workbook and annual engine retain their real-valued balances and searches.
Qualifying that domain, conversions and investment income is required before
this verification approach can be used in the production model.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cache
from itertools import pairwise
from math import inf

from state_policy import FLORIDA_POLICY
from .funding import FundingInputs, _FundingSearch
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .oregon_tax import OregonIncomeBasis, _age, _amount, _federal_agi_boundaries, _income_chart
from .tax import TaxInputs, TaxTables, YearTax


# Bound the verification domain so binary64 quote noise is much smaller than
# the minimum change between adjacent cents in a strictly increasing interval.
_MAX_DOLLARS = 10_000_000
_ACA_BREAKS = (1, 1.33, 1.50, 2, 2.50, 3, 4)


@dataclass(frozen=True, slots=True)
class OregonGuardedFundingResult:
    """Report the selected draw and the liability used to price it."""

    requested_draw: float
    taxable_draw: float
    traditional_draw: float
    roth_draw: float
    tax: OregonFundingTax
    margin: float
    funded: bool


@dataclass(frozen=True, slots=True)
class _Candidate:
    """Keep the three account draws in cents until the result is selected."""

    draws: tuple[int, int, int]
    tax: OregonFundingTax
    margin: Fraction


def _bounded(value: object, label: str) -> float:
    """Validate ordinary nonnegative cash and tax amounts in this domain."""
    amount = _amount(value, label)
    if amount > _MAX_DOLLARS:
        raise ValueError(f'Oregon verification {label} exceeds the supported amount.')
    return amount


def _cents(value: object, label: str) -> int:
    """Require whole cents without rounding a supplied input."""
    amount = _bounded(value, label)
    cents = round(amount * 100)
    if cents / 100 != amount:
        raise ValueError(f'Oregon verification {label} must be in whole cents.')
    return cents


def _validate_ordinary_inputs(income: TaxInputs, cash: FundingInputs, aca_eligible: bool) -> None:
    """Check the economic assumptions shared by both verification domains."""
    if not isinstance(income, TaxInputs) or not isinstance(cash, FundingInputs):
        raise ValueError('Oregon verification requires ordinary income and funding inputs.')
    for label, values in (
        ('investment income', (income.qualified_dividends, income.investment_interest, income.tax_exempt_interest)),
        ('Social Security', (income.social_security,)),
        ('loss carryovers', (income.opening_federal_loss, income.opening_ca_loss)),
        ('California payroll', (income.sdi,)),
        ('conversion requests', (cash.requested_conversion,)),
    ):
        if any(type(value) not in (int, float) or value != 0 for value in values):
            raise ValueError(f'Oregon verification excludes {label}.')
    if cash.conversion_allowed is not False:
        raise ValueError('Oregon verification requires conversion to be disabled.')
    if type(cash.order) is not int or cash.order not in (1, 2):
        raise ValueError('Oregon verification requires withdrawal order 1 or 2.')
    premiums = (_bounded(cash.aca_actual, 'ACA eligible premium'),
                _bounded(cash.aca_benchmark, 'ACA benchmark premium'),
                _bounded(cash.aca_fpl, 'ACA poverty guideline'))
    if type(aca_eligible) is not bool or (not aca_eligible and any(premiums)):
        raise ValueError('Oregon verification requires explicit ACA eligibility for coverage.')
    if aca_eligible and not all(premiums):
        raise ValueError('Oregon ACA verification requires positive premiums and poverty guideline.')
    for label, amount in (
        ('cash income', cash.cash_income), ('required spending', cash.required_spending),
        ('HSA payment', cash.hsa_paid), ('opening unpaid tax', cash.opening_tax_payable),
        ('HSA contribution', income.hsa_contribution), ('federal payroll tax', income.payroll_tax),
    ):
        _bounded(amount, label)


def _validate_facts(income: TaxInputs, cash: FundingInputs, aca_eligible: bool) -> tuple[int, int]:
    """Check the cent inputs and return ordinary income and draw capacity."""
    _validate_ordinary_inputs(income, cash, aca_eligible)
    ordinary = _cents(income.ordinary_income, 'ordinary income')
    taxable = _cents(cash.taxable_available, 'brokerage capacity')
    traditional = _cents(cash.traditional_available, 'traditional capacity')
    roth = _cents(cash.roth_available, 'Roth capacity')
    if _cents(cash.mandatory, 'mandatory draw') > traditional:
        raise ValueError('Oregon verification mandatory draw exceeds traditional capacity.')
    if traditional > _cents(cash.opening_traditional, 'opening traditional balance'):
        raise ValueError('Oregon verification traditional capacity exceeds the opening balance.')
    _cents(cash.headroom, 'traditional headroom')
    ratio = _bounded(cash.basis_ratio, 'brokerage basis ratio')
    if taxable and ratio != 1:
        raise ValueError('Oregon verification requires at-par brokerage.')
    if taxable + traditional + roth + ordinary > _MAX_DOLLARS * 100:
        raise ValueError('Oregon verification combined income and draw capacity exceed the supported amount.')
    return ordinary, taxable + traditional + roth


def _aca_max_slope(year: YearTax) -> float:
    """Bound the credit's decrease per dollar of MAGI inside an eligible band."""
    bands = year._aca_bands
    if tuple((start, end) for start, end, _, _ in bands) != tuple(pairwise(_ACA_BREAKS)):
        raise ValueError('Oregon verification requires the reviewed ACA income band limits.')
    slopes = []
    for index, (start, end, low, high) in enumerate(bands):
        _bounded(low, 'ACA contribution rate')
        _bounded(high, 'ACA contribution rate')
        flat = index in (0, len(bands) - 1)
        if high < low or (flat and low != high):
            raise ValueError('Oregon verification requires nondecreasing rates within each ACA band.')
        # The contribution is MAGI times its rate. Its derivative is the rate
        # plus the MAGI/FPL ratio times the rate slope. The maximum is at the
        # band's upper edge. Limiting the credit to 0 through actual premiums
        # can only reduce its slope magnitude.
        slopes.append(high + end * (high - low) / (end - start))
    return max(slopes)


def _federal_year(
    tables: TaxTables, filing_status: str, primary_age: int, spouse_age: int | None, aca_eligible: bool,
) -> YearTax:
    """Obtain the federal-only 2027 schedule and verify the slope proof applies."""
    if filing_status not in ('Single', 'MFJ'):
        raise ValueError('Oregon verification requires Single or MFJ filing status.')
    primary_age = _age(primary_age, 'primary age')
    if filing_status == 'MFJ':
        spouse = _age(spouse_age, 'spouse age')
    elif spouse_age is not None:
        raise ValueError('Remove spouse age for Oregon Single verification.')
    else:
        spouse = 0
    if (not isinstance(tables, TaxTables) or tables.state_policy != FLORIDA_POLICY
            or type(tables._cells.get('B219')) not in (int, float) or tables._cells['B219'] != 1):
        raise ValueError('Oregon verification requires published federal-only tax tables.')
    year = tables.for_year(2027, 0, 1, filing_status, primary_age, spouse)
    _validate_marginal_rates(year, aca_eligible)
    return year


def _validate_marginal_rates(year: YearTax, aca_eligible: bool) -> None:
    """Verify the smooth-segment slope bound on this federal schedule."""
    # A negative limit would create capital income even on a zero-gain sale.
    _amount(year.loss_limit, 'federal capital loss limit')

    # With ordinary income, federal income tax is max(regular tax, tentative
    # AMT). Each component is nondecreasing. Their slope bound stays valid
    # through federal bracket and AMT branches, including the AMT crossover.
    rates = (*year._ordinary.rates, year._amt_rate, year._amt_upper_rate, year._amt_phaseout_rate)
    for rate in rates:
        _bounded(rate, 'federal rate')
    for amount in (*year._ordinary.floors, year.federal_deduction, year._amt_exemption,
                   year._amt_phaseout, year._amt_threshold):
        _bounded(amount, 'federal threshold')
    max_amt_slope = max(year._amt_rate, year._amt_upper_rate) * (1 + year._amt_phaseout_rate)
    max_federal_slope = max(*year._ordinary.rates, max_amt_slope)
    if max_federal_slope > .75:
        raise ValueError('Oregon verification requires bounded federal marginal rates.')
    if aca_eligible and max_federal_slope + _aca_max_slope(year) > .75:
        raise ValueError('Oregon verification requires bounded combined federal and ACA marginal rates.')


def _first_true(lo: int, hi: int, predicate: Callable[[int], bool]) -> int | None:
    """Find the first true rank in a false-then-true ordered interval."""
    if predicate(lo):
        return lo
    if not predicate(hi):
        return None
    while hi - lo > 1:
        step = (hi + lo) // 2
        if predicate(step):
            hi = step
        else:
            lo = step
    return hi


def _search_points(
    draw: _FundingSearch, capacity: int, quote: Callable[[int], _Candidate], joint: bool, aca_eligible: bool,
) -> list[int]:
    """Partition both sides of every reachable state tax discontinuity by cents."""
    # These scratch nodes were derived from validated cent-denominated inputs.
    points = {round(value * 100) for value in draw._structural_nodes()}
    points.update((0, capacity, round(draw.cash.mandatory * 100)))
    chart = _income_chart(joint, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
    return _partition_candidate_intervals(
        points, capacity, lambda d: quote(d).tax, joint, draw.cash.aca_fpl if aca_eligible else 0,
        tuple(upper for upper, _, _, _ in chart if upper != inf),
    )


def _partition_candidate_intervals(
    points: set[int], capacity: int, tax: Callable[[int], OregonFundingTax],
    joint: bool, fpl: float, chart_limits: tuple[float, ...],
) -> list[int]:
    """Split an ordered draw domain into ACA, federal AGI and state chart regimes."""
    def add(lo: int, hi: int, predicate: Callable[[int], bool]) -> None:
        """Keep the first rank on the new side and its immediate predecessor."""
        cut = _first_true(lo, hi, predicate)
        if cut is not None and cut > lo:
            points.update((cut - 1, cut))

    if fpl > 0:
        add(0, capacity, lambda d: tax(d).federal.aca_magi >= fpl)
        add(0, capacity, lambda d: tax(d).federal.aca_magi > 4 * fpl)
        for edge in _ACA_BREAKS[1:-1]:
            # Match the federal quote's ratio test, even near binary64 equality.
            add(0, capacity, lambda d, edge=edge: tax(d).federal.aca_magi / fpl >= edge)

    exemption, subtraction = _federal_agi_boundaries(joint)
    add(0, capacity, lambda d: tax(d).federal.agi > exemption)
    for limit in subtraction:
        add(0, capacity, lambda d, limit=limit: tax(d).federal.agi >= limit)

    # Within a cap and ACA band, the eligible federal subtraction increases
    # by at most .75 per dollar of AGI. Oregon taxable income then increases
    # by at most one dollar and cannot decrease. A loss of ACA credit can
    # lower Oregon taxable income at a band boundary, so find chart crossings
    # within each interval. Adjacent ranks already probe a discontinuity.
    for lo, hi in pairwise(sorted(points)):
        if hi - lo <= 1:
            continue
        low_taxable = tax(lo).oregon.taxable_income
        high_taxable = tax(hi).oregon.taxable_income
        for upper in chart_limits:
            if low_taxable <= upper < high_taxable:
                add(lo, hi, lambda d, upper=upper: tax(d).oregon.taxable_income > upper)
    return sorted(points)


def solve_oregon_funding_2027(
    tables: TaxTables, income: TaxInputs, cash: FundingInputs, *,
    filing_status: str, primary_age: int, spouse_age: int | None = None,
    aca_eligible: bool = False,
) -> OregonGuardedFundingResult:
    """Find the earliest feasible cent, or the earliest cent with the best cash margin.

    Use the verified federal cells with the no-state-tax Florida policy, then
    apply the Oregon forecast separately. Ages are the model ages used for the
    tax-year deduction. Cash income may already reflect Oregon payroll costs.
    Confirm the household meets ACA eligibility requirements apart from the
    modeled income limits before setting aca_eligible and supplying premiums.
    """
    ordinary, capacity = _validate_facts(income, cash, aca_eligible)
    year = _federal_year(tables, filing_status, primary_age, spouse_age, aca_eligible)
    draw = _FundingSearch(year, income, cash)
    mandatory = round(cash.mandatory * 100)
    fixed_cash = (Fraction(str(cash.cash_income)) - Fraction(str(cash.required_spending))
                  + Fraction(str(cash.hsa_paid)) - Fraction(str(cash.opening_tax_payable)))

    @cache
    def quote(cents: int) -> _Candidate:
        """Apply the existing draw order and price the actual candidate."""
        taxable, traditional, roth, _ = draw._draws(cents / 100, False)
        withdrawals = round(taxable * 100), round(traditional * 100), round(roth * 100)
        if sum(withdrawals) != max(cents, mandatory):
            raise ArithmeticError('Oregon verification draw did not conserve cash.')
        # Canonical dollar AGI prevents cent representations from choosing the
        # wrong side of the federal AGI exemption and subtraction thresholds.
        candidate_income = replace(income, ordinary_income=(ordinary + withdrawals[1]) / 100)
        tax = OregonCandidatePricer(
            year=2027, filing_status=filing_status, federal_tax=year, income=candidate_income,
            primary_age=primary_age, spouse_age=spouse_age, aca_actual=cash.aca_actual,
            aca_benchmark=cash.aca_benchmark, aca_fpl=cash.aca_fpl,
        ).price(traditional_draw=0, conversion=0, realized_gain=0)
        # Use the existing funding cash identity and the actual candidate's
        # quote. Combine cash without rounding to cents or dropping tiny deficits.
        margin = (fixed_cash + Fraction(sum(withdrawals), 100) - Fraction(str(tax.tax_due))
                  + Fraction(str(tax.premium_credit)))
        return _Candidate(withdrawals, tax, margin)

    points = _search_points(draw, capacity, quote, filing_status == 'MFJ', aca_eligible)
    chosen = max(points, key=lambda d: (quote(d).margin, -d))
    if quote(chosen).margin >= 0:
        # Within a partition, state rates add at most .099 to the combined
        # federal and ACA bound. Cash margin rises by at least .151 per dollar
        # after the mandatory plateau. Consecutive cents probe each jump.
        first_funded_probe = next(d for d in points if quote(d).margin >= 0)
        index = points.index(first_funded_probe)
        prior = points[max(0, index - 1)]
        selected = _first_true(prior, first_funded_probe, lambda d: quote(d).margin >= 0)
        assert selected is not None
        chosen = selected

    result = quote(chosen)
    taxable, traditional, roth = result.draws
    return OregonGuardedFundingResult(chosen / 100, taxable / 100, traditional / 100, roth / 100,
                                      result.tax, float(result.margin), result.margin >= 0)
