"""Connect Oregon policy to federal candidate tax and annual wage cash.

This adapter covers one ordinary W-2 job per earner, full employee shares of
statewide charges and Single or Joint standard-deduction returns. The annual
candidate pricer computes ACA credit from the draw's federal income. State
wage charges reduce spendable wages, and state income tax enters the annual
liability that the funding and settlement calculations pay.

https://www.oregon.gov/dor/forms/FormsPubs/combined-payroll_211-155-2_2026.pdf
https://www.oregon.gov/dor/programs/businesses/Documents/Workers%E2%80%99%20Benefit%20Fund%20%28WBF%29%20Assessment.pdf
https://www.irs.gov/irb/2026-02_IRB
https://www.irs.gov/publications/p15
"""

from dataclasses import dataclass
from math import isclose

from .oregon_indexed_forecast import OregonIndexedIncomeForecast
from .oregon_tax import (
    OregonEmployeePayrollQuote, OregonEmployment, OregonFederalTaxInputs, OregonIncomeBasis,
    OregonIncomeInputs, OregonIncomeTaxQuote, OregonPayrollForecast, _age, _amount,
    estimate_oregon_employee_payroll, estimate_oregon_income_tax,
)
from .tax import TaxInputs, TaxResult, YearTax


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonWageInputs:
    """Annual pay after external adjustments for one covered job.

    Enter traditional pre-tax 401(k) contributions and Section 125 HSA
    salary reductions as separate deductions from gross cash wages.
    """

    gross_wages: float
    elective_retirement_deferral: float
    payroll_hsa_contribution: float
    assessable_hours: float
    employee_paid_leave_share: float
    employee_hours_assessment_share: float


@dataclass(frozen=True, slots=True)
class OregonWageCash:
    """Track federal income wages and cash after statewide payroll charges."""

    federal_income_wages: float
    federal_payroll_wages: tuple[float, float]
    payroll: OregonEmployeePayrollQuote

    @property
    def spendable_wages(self) -> float:
        """Return wage cash before federal payroll and annual tax settlement."""
        return self.federal_income_wages - self.payroll.total


@dataclass(frozen=True, slots=True)
class OregonFundingTax:
    """Keep the federal inputs and Oregon amount used to settle this draw."""

    federal: TaxResult
    oregon: OregonIncomeTaxQuote
    premium_credit: float = 0.0

    @property
    def tax_due(self) -> float:
        """Return current tax before prior unpaid amounts and payment."""
        return self.federal.total_tax + self.oregon.income_tax


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonCandidatePricer:
    """Bind a federal schedule and health facts for one Oregon plan year.

    Supply actual eligible Marketplace premiums, the benchmark premium, and
    the poverty guideline for that year. Enter zero actual premiums without
    eligible coverage. Premium credit is a separate cash item in the quote.
    """

    year: int
    filing_status: str
    federal_tax: YearTax
    income: TaxInputs
    primary_age: int
    aca_actual: float
    aca_benchmark: float
    aca_fpl: float
    spouse_age: int | None = None
    income_forecast: OregonIndexedIncomeForecast | None = None
    oregon_income_additions: float = 0
    oregon_income_subtractions: float = 0

    def __post_init__(self) -> None:
        """Reject mismatched annual, federal, and health facts before pricing."""
        if self.filing_status not in ('Single', 'MFJ'):
            raise ValueError('Oregon candidate pricing requires Single or MFJ filing status.')
        senior_count = int(_age(self.primary_age, 'primary age') >= 65)
        if self.filing_status == 'MFJ':
            senior_count += int(_age(self.spouse_age, 'spouse age') >= 65)
        elif self.spouse_age is not None:
            raise ValueError('Remove the spouse age for Oregon Single candidate pricing.')

        federal = self.federal_tax
        if (not isinstance(federal, YearTax) or type(self.year) is not int
                or type(federal.tax_year) is not int or federal.tax_year != self.year):
            raise ValueError('Oregon candidate pricing requires federal rules for the same tax year.')
        if federal.filing_status != self.filing_status:
            raise ValueError('Oregon candidate pricing requires federal rules for the same filing status.')
        if federal.senior_deduction_count != senior_count:
            raise ValueError('Oregon candidate pricing requires federal rules matching the household age deductions.')
        if federal._california is not None or federal._sdi_rate is not None:
            raise ValueError('Oregon candidate pricing requires federal rules before state charges.')
        if self.income_forecast is None:
            if self.year not in (2026, 2027):
                raise ValueError('An Oregon candidate after 2027 requires an explicit income forecast.')
        elif not isinstance(self.income_forecast, OregonIndexedIncomeForecast) or self.income_forecast.year != self.year:
            raise ValueError('The Oregon income forecast must match the tax year.')

        actual = _amount(self.aca_actual, 'ACA eligible premiums')
        benchmark = _amount(self.aca_benchmark, 'ACA benchmark premium')
        fpl = _amount(self.aca_fpl, 'ACA poverty guideline')
        if actual > 0 and (benchmark == 0 or fpl == 0):
            raise ValueError('Oregon ACA coverage requires a positive benchmark premium and poverty guideline.')
        if not isinstance(self.income, TaxInputs):
            raise ValueError('Oregon candidate pricing requires annual federal income facts.')
        if _amount(self.income.sdi, 'state payroll') != 0 or _amount(
            self.income.opening_ca_loss, 'California loss',
        ) != 0:
            raise ValueError('Oregon candidate pricing excludes state payroll and California losses.')
        _amount(self.income.ordinary_income, 'ordinary income', allow_negative=True)
        for amount, label in (
            (self.income.qualified_dividends, 'qualified dividends'), (self.income.investment_interest, 'interest'),
            (self.income.tax_exempt_interest, 'tax-exempt interest'), (self.income.social_security, 'Social Security'),
            (self.income.hsa_contribution, 'HSA contribution'), (self.income.payroll_tax, 'federal payroll tax'),
            (self.income.opening_federal_loss, 'opening federal loss'),
            (self.oregon_income_additions, 'income additions'), (self.oregon_income_subtractions, 'income subtractions'),
        ):
            _amount(amount, label)

    def price(self, *, traditional_draw: float, conversion: float, realized_gain: float) -> OregonFundingTax:
        """Price one specified draw, conversion and signed gain."""
        traditional_draw = _amount(traditional_draw, 'traditional draw')
        conversion = _amount(conversion, 'Roth conversion')
        gain = _amount(realized_gain, 'realized gain or loss', allow_negative=True)
        federal = self.federal_tax.evaluate(self.income, traditional_draw, conversion, gain)
        magi = _amount(federal.aca_magi, 'ACA MAGI', allow_negative=True)
        premium_credit = self.federal_tax.premium_credit(magi, self.aca_actual, self.aca_benchmark, self.aca_fpl)
        tax = quote_oregon_candidate(
            self.year, self.filing_status, federal, allowable_aca_credit=premium_credit,
            primary_age=self.primary_age, spouse_age=self.spouse_age, federal_payroll_tax=self.income.payroll_tax,
            oregon_income_additions=self.oregon_income_additions, oregon_income_subtractions=self.oregon_income_subtractions,
            income_forecast=self.income_forecast,
        )
        _amount(tax.tax_due, 'current federal and Oregon tax')
        return tax


def quote_oregon_wage_cash(
    year: int, filing_status: str, jobs: tuple[OregonWageInputs, ...], *,
    forecast: OregonPayrollForecast | None = None,
) -> OregonWageCash:
    """Calculate spendable pay with separate transit and Paid Leave wage bases.

    Supply the primary worker first and the spouse second. Use an explicit
    zero-pay primary record for a Joint scenario with only spouse wages.
    Later years also need a dated Oregon payroll forecast.
    """
    if filing_status not in ('Single', 'MFJ'):
        raise ValueError('Oregon wage cash requires Single or MFJ filing status.')
    if not isinstance(jobs, tuple) or len(jobs) > (1 if filing_status == 'Single' else 2):
        raise ValueError('Oregon wage cash requires an explicit job list with at most one job per earner.')
    employments = []
    for index, job in enumerate(jobs, 1):
        if not isinstance(job, OregonWageInputs):
            raise ValueError('Oregon wage cash requires a covered wage record per job.')
        if (job.employee_paid_leave_share, job.employee_hours_assessment_share) != (.6, .5):
            raise ValueError('This Oregon wage quote requires the employee to pay the full employee shares.')
        gross = _amount(job.gross_wages, 'gross wages')
        deferral = _amount(job.elective_retirement_deferral, 'retirement deferral')
        hsa = _amount(job.payroll_hsa_contribution, 'payroll HSA contribution')
        after_deductions = gross - (deferral + hsa)
        if after_deductions < 0:
            raise ValueError('Oregon payroll deductions exceed gross wages.')
        employments.append(OregonEmployment(
            employee_id=index, employer_id=index, transit_taxable_wages=after_deductions,
            paid_leave_subject_wages=gross - hsa, workers_benefit_assessable_hours=job.assessable_hours,
            employee_paid_leave_share=job.employee_paid_leave_share,
            employee_workers_benefit_share=job.employee_hours_assessment_share,
        ))
    payroll = estimate_oregon_employee_payroll(year, tuple(employments), forecast=forecast)
    payroll_wages = [job.paid_leave_subject_wages for job in employments] + [0.0, 0.0]
    income_wages = sum(job.transit_taxable_wages for job in employments)
    if forecast is not None:
        _amount(income_wages, 'combined federal income wages')
        _amount(sum(payroll_wages), 'combined federal payroll wages')
    return OregonWageCash(income_wages, (payroll_wages[0], payroll_wages[1]), payroll)


def quote_oregon_candidate(
    year: int, filing_status: str, federal: TaxResult, *, allowable_aca_credit: float,
    primary_age: int, spouse_age: int | None = None, federal_payroll_tax: float = 0,
    oregon_income_additions: float = 0, oregon_income_subtractions: float = 0,
    income_forecast: OregonIndexedIncomeForecast | None = None,
) -> OregonFundingTax:
    """Price Oregon income tax using federal AGI and the candidate's ACA credit."""
    if not isinstance(federal, TaxResult):
        raise ValueError('Oregon requires the federal calculation for the funding candidate.')
    payroll = _amount(federal_payroll_tax, 'federal payroll tax')
    eligible_federal = federal.federal_ordinary + federal.federal_gains + federal.amt
    if (federal.california_tax != 0 or federal.ca_loss != 0 or not isclose(
            federal.total_tax, eligible_federal + federal.niit + payroll, rel_tol=1e-12, abs_tol=1e-7)):
        raise ValueError('Oregon requires federal income and payroll taxes before state charges.')
    oregon = estimate_oregon_income_tax(year, filing_status, OregonIncomeInputs(
        federal_agi=federal.agi, federally_taxable_social_security=federal.taxable_ss,
        federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=eligible_federal,
                                         allowable_aca_premium_credit=allowable_aca_credit),
        primary_age=primary_age, spouse_age=spouse_age, oregon_income_additions=oregon_income_additions,
        other_oregon_income_subtractions=oregon_income_subtractions,
    ), basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026 if income_forecast is None else None, forecast=income_forecast)
    return OregonFundingTax(federal, oregon, allowable_aca_credit)
