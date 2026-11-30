"""Independent settlement for the one-year Oregon workbook preview.

Synthetic checks may use sub-cent amounts and other ordinary income. The
workbook retains its narrower wages-only and whole-cent entry requirements.
"""

from dataclasses import dataclass, replace
from math import isclose

from filing_profile import PROFILE_ROW
from state_catalog import OREGON_POLICY
from state_policy import FLORIDA_POLICY
from .annual import AnnualModel, Period, _CashSettlement
from .funding import FundingInputs
from .oregon_funding import OregonCandidatePricer, OregonWageInputs, quote_oregon_wage_cash
from .oregon_real_funding import solve_oregon_funding_real
from .oregon_tax import _amount
from .scenario import Scenario, YearSnapshot
from .tax import TaxInputs, TaxTables


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonAnnualYear:
    """Supply covered jobs and confirm ACA eligibility apart from income."""

    jobs: tuple[OregonWageInputs, ...]
    aca_eligible: bool


class OregonAnnualModel(AnnualModel):
    """Roll forward the scoped Oregon annual preview with explicit resident facts."""

    def __init__(self, scenario: Scenario, assumptions: OregonAnnualYear) -> None:
        """Require the Oregon preview identity and one active 2027 snapshot."""
        if not isinstance(scenario, Scenario) or scenario.state_policy != OREGON_POLICY:
            raise ValueError('Oregon annual verification requires the Oregon preview policy.')
        if tuple(row.year for row in scenario.years) != (2027,):
            raise ValueError('Oregon annual verification requires one active 2027 projection year.')
        if type(scenario.tax.get('B219')) not in (int, float) or scenario.tax['B219'] != 1:
            raise ValueError('Oregon annual verification requires the published federal tax tables.')
        if not isinstance(assumptions, OregonAnnualYear) or type(assumptions.aca_eligible) is not bool:
            raise ValueError('Oregon annual verification requires explicit payroll and ACA eligibility facts.')
        self.oregon_assumptions = assumptions
        super().__init__(scenario)

    def _tax_tables(self, scenario: Scenario) -> TaxTables:
        """Use the federal-only schedule before adding Oregon tax to each quote."""
        return TaxTables.from_cells(scenario.tax, state_policy=FLORIDA_POLICY)

    def _require_preview_household(self, row: YearSnapshot) -> None:
        """Require the preview's participating adults, ages, and filing controls."""
        profile = self.inputs.get(PROFILE_ROW)
        if profile not in ('Joint', 'Single'):
            raise ValueError('Oregon annual verification requires a Joint or Single household.')
        joint = profile == 'Joint'
        ages = ((8, 'C'), (9, 'D')) if joint else ((8, 'C'),)
        for opening_row, column in ages:
            opening = _amount(self.inputs.get(opening_row), 'opening age')
            if not opening.is_integer() or opening >= 71:
                raise ValueError('Oregon annual verification requires each participating adult\'s opening age below 71.')
            if _amount(row.projection.get(column), 'projection age') != opening + 1:
                raise ValueError('Oregon annual verification requires projection ages one year after opening.')
        if self.inputs.get(68) != 0:
            raise ValueError('Oregon annual verification excludes SEPP.')
        if joint and _amount(self.inputs.get(54), 'first death age') < row.projection['C']:
            raise ValueError('Oregon annual verification excludes survivor years.')
        if row.projection.get('F') != ('MFJ' if joint else 'Single'):
            raise ValueError('Oregon annual verification requires filing status to match the household profile.')

    def _period(self, row: YearSnapshot) -> Period:
        """Reconcile the federal wage bases and subtract Oregon employee charges."""
        self._require_preview_household(row)
        period = super()._period(row)
        jobs = self.oregon_assumptions.jobs
        wages = quote_oregon_wage_cash(row.year, period.filing_status, jobs)
        if any(job.assessable_hours > 8784 for job in jobs):
            raise ValueError('Oregon annual verification allows up to 8,784 assessable hours per worker.')
        if not period.working and any(job.gross_wages or job.assessable_hours for job in jobs):
            raise ValueError('Oregon annual verification excludes employee payroll in a retired year.')
        # The projection stores gross wages per earner before payroll HSA.
        primary_gross, spouse_gross = row.projection['BT'], row.projection['BU']
        gross_wages = [job.gross_wages for job in jobs] + [0.0, 0.0]
        hsa_owner = self.inputs[121]
        expected_payroll_wages = (
            primary_gross - (period.hsa_contribution if hsa_owner == 1 else 0),
            spouse_gross - (period.hsa_contribution if hsa_owner == 2 else 0),
        )
        expected = (period.wages, period.deferral, period.hsa_contribution,
                    primary_gross, spouse_gross, *expected_payroll_wages)
        supplied = (
            sum(job.gross_wages for job in jobs), sum(job.elective_retirement_deferral for job in jobs),
            sum(job.payroll_hsa_contribution for job in jobs), *gross_wages[:2], *wages.federal_payroll_wages,
        )
        if not all(isclose(actual, expected, abs_tol=1e-7, rel_tol=0)
                   for actual, expected in zip(supplied, expected, strict=True)):
            raise ValueError('Oregon job wage facts must match the annual federal wage bases.')
        actual, benchmark, fpl = (_amount(value, 'ACA assumption') for value in period.aca)
        if self.oregon_assumptions.aca_eligible:
            if min(actual, benchmark, fpl) <= 0:
                raise ValueError('Oregon ACA eligibility requires positive premiums and poverty guideline.')
        elif actual > 0:
            raise ValueError('Oregon Marketplace premiums require explicit ACA eligibility.')
        else:
            # A poverty guideline can be present in years without Marketplace coverage.
            benchmark = fpl = 0.0
        payroll, _ = period.year_tax.payroll_taxes(*wages.federal_payroll_wages)
        return replace(period, payroll=payroll, cash_income=period.cash_income - wages.payroll.total,
                       aca=(actual, benchmark, fpl))

    def _fund(self, period: Period, income: TaxInputs, cash: FundingInputs) -> _CashSettlement:
        """Use the Oregon and federal liabilities from the same unrounded draw."""
        pricer = OregonCandidatePricer(
            year=period.sheet.year, filing_status=period.filing_status, federal_tax=period.year_tax,
            income=income, primary_age=period.age, spouse_age=period.spouse_age if period.filing_status == 'MFJ' else None,
            aca_actual=cash.aca_actual, aca_benchmark=cash.aca_benchmark, aca_fpl=cash.aca_fpl,
        )
        if cash.requested_conversion == 0:
            # Account access alone cannot execute a conversion with a zero request.
            cash = replace(cash, conversion_allowed=False)
        result = solve_oregon_funding_real(pricer, cash, aca_eligible=self.oregon_assumptions.aca_eligible)
        return _CashSettlement(
            (result.taxable_draw, result.traditional_draw, result.roth_draw), result.tax.federal,
            result.tax.tax_due, result.tax.premium_credit, 0.0, 0.0,
        )
