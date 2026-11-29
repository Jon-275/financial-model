"""Independent Oregon funding verification for a restricted 2027 cent domain.

The workbook and annual engine retain their real-valued balances and searches.
Qualifying that domain, conversions, investment income, and candidate ACA is
required before this verification approach can be used in the production model.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cache
from itertools import pairwise
from math import inf

from state_policy import FLORIDA_POLICY
from .funding import FundingInputs, _FundingSearch
from .oregon_funding import OregonFundingTax, quote_oregon_candidate
from .oregon_tax import OregonIncomeBasis, _age, _amount, _federal_agi_boundaries, _income_chart
from .tax import TaxInputs, TaxTables, YearTax


# Bound the verification domain so binary64 quote noise is much smaller than
# the minimum change between adjacent cents in a strictly increasing interval.
_MAX_DOLLARS = 10_000_000


@dataclass(frozen=True, slots=True)
class OregonGuardedFundingResult:
    """Report the selected cent and the liability used to price it."""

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


def _validate_facts(income: TaxInputs, cash: FundingInputs) -> tuple[int, int]:
    """Check the admitted facts and return ordinary income and draw capacity."""
    if not isinstance(income, TaxInputs) or not isinstance(cash, FundingInputs):
        raise ValueError('Oregon verification requires ordinary income and funding inputs.')
    ordinary = _cents(income.ordinary_income, 'ordinary income')
    for label, values in (
        ('investment income', (income.qualified_dividends, income.investment_interest, income.tax_exempt_interest)),
        ('Social Security', (income.social_security,)),
        ('loss carryovers', (income.opening_federal_loss, income.opening_ca_loss)),
        ('California payroll', (income.sdi,)),
        ('ACA assumptions', (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl)),
        ('conversion requests', (cash.requested_conversion,)),
    ):
        if any(type(value) not in (int, float) or value != 0 for value in values):
            raise ValueError(f'Oregon verification excludes {label}.')
    if cash.conversion_allowed is not False:
        raise ValueError('Oregon verification requires conversion to be disabled.')
    if type(cash.order) is not int or cash.order not in (1, 2):
        raise ValueError('Oregon verification requires withdrawal order 1 or 2.')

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
    for label, amount in (
        ('cash income', cash.cash_income), ('required spending', cash.required_spending),
        ('HSA payment', cash.hsa_paid), ('opening unpaid tax', cash.opening_tax_payable),
        ('HSA contribution', income.hsa_contribution), ('federal payroll tax', income.payroll_tax),
    ):
        _bounded(amount, label)
    return ordinary, taxable + traditional + roth


def _federal_year(tables: TaxTables, filing_status: str, primary_age: int, spouse_age: int | None) -> YearTax:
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
    if max(*year._ordinary.rates, max_amt_slope) > .75:
        raise ValueError('Oregon verification requires bounded federal marginal rates.')
    return year


def _first_true(lo: int, hi: int, predicate: Callable[[int], bool]) -> int | None:
    """Find the exact first true cent in a false-then-true integer interval."""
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
    draw: _FundingSearch, capacity: int, quote: Callable[[int], _Candidate], joint: bool,
) -> list[int]:
    """Partition both sides of every reachable state tax discontinuity."""
    # These scratch nodes were derived from validated cent-denominated inputs.
    points = {round(value * 100) for value in draw._structural_nodes()}
    points.update((0, capacity, round(draw.cash.mandatory * 100)))

    def add(predicate: Callable[[int], bool]) -> None:
        """Keep the first cent on the new side and its immediate predecessor."""
        cut = _first_true(0, capacity, predicate)
        if cut:
            points.update((cut - 1, cut))

    exemption, subtraction = _federal_agi_boundaries(joint)
    add(lambda d: quote(d).tax.federal.agi > exemption)
    for limit in subtraction:
        add(lambda d, limit=limit: quote(d).tax.federal.agi >= limit)
    # Oregon taxable income is globally nondecreasing: the eligible federal
    # deduction grows by at most .75 per dollar of AGI within each cap and
    # can only fall at an AGI cap step. The chart uses its own taxable base.
    for upper, _, _, _ in _income_chart(joint, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026):
        if upper != inf:
            add(lambda d, upper=upper: quote(d).tax.oregon.taxable_income > upper)
    return sorted(points)


def solve_oregon_funding_2027(
    tables: TaxTables, income: TaxInputs, cash: FundingInputs, *,
    filing_status: str, primary_age: int, spouse_age: int | None = None,
) -> OregonGuardedFundingResult:
    """Find the earliest feasible cent, or the earliest cent with the best cash margin.

    Use the verified federal cells with the no-state-tax Florida policy, then
    apply the Oregon forecast separately. Ages are the model ages used for the
    tax-year deduction. Cash income may already reflect Oregon payroll costs.
    """
    ordinary, capacity = _validate_facts(income, cash)
    year = _federal_year(tables, filing_status, primary_age, spouse_age)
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
        federal = year.evaluate(candidate_income, 0, 0, 0)
        tax = quote_oregon_candidate(2027, filing_status, federal, allowable_aca_credit=0,
                                     primary_age=primary_age, spouse_age=spouse_age,
                                     federal_payroll_tax=income.payroll_tax)
        # Use the existing funding cash identity and the actual candidate's
        # quote. Combine cash without rounding to cents or dropping tiny deficits.
        margin = fixed_cash + Fraction(sum(withdrawals), 100) - Fraction(str(tax.tax_due))
        return _Candidate(withdrawals, tax, margin)

    points = _search_points(draw, capacity, quote, filing_status == 'MFJ')
    chosen = max(points, key=lambda d: (quote(d).margin, -d))
    if quote(chosen).margin >= 0:
        # Within each partition, state rates add at most .099 to the federal
        # bound. Cash margin strictly rises after the mandatory plateau. A
        # bracket or credit jump is bounded by consecutive cents.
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
