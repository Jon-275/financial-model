"""Connect Oregon policy to federal candidate tax and annual wage cash.

This adapter covers one ordinary W-2 job per earner, full employee shares of
statewide charges and Single or Joint standard-deduction returns. The caller
supplies the allowed ACA credit for the same draw being priced. State wage
charges reduce spendable wages. State income tax enters the annual liability
that the funding and settlement calculations pay.

https://www.oregon.gov/dor/forms/FormsPubs/combined-payroll_211-155-2_2026.pdf
https://www.oregon.gov/dor/programs/businesses/Documents/Workers%E2%80%99%20Benefit%20Fund%20%28WBF%29%20Assessment.pdf
https://www.irs.gov/irb/2026-02_IRB
https://www.irs.gov/publications/p15
"""

from dataclasses import dataclass
from math import isclose

from .oregon_tax import (
    OregonEmployeePayrollQuote, OregonEmployment, OregonFederalTaxInputs, OregonIncomeBasis,
    OregonIncomeInputs, OregonIncomeTaxQuote, OregonPayrollForecast, _amount, estimate_oregon_employee_payroll,
    estimate_oregon_income_tax,
)
from .tax import TaxResult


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

    @property
    def tax_due(self) -> float:
        """Return current tax before prior unpaid amounts and payment."""
        return self.federal.total_tax + self.oregon.income_tax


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
    ), basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
    return OregonFundingTax(federal, oregon)
