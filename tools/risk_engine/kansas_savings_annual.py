"""Settle the private one-working-year Kansas fixed-employer savings case."""

from dataclasses import asdict, dataclass, replace
from math import isfinite

from contribution_policy import WorkplaceContributionRequest
from filing_profile import PROFILE_ROW
from payroll_policy import FilingStatus, PayrollEarnerRequest, quote_payroll_return
from state_policy import KANSAS_PLANNING_POLICY, WORKBOOK_JURISDICTION_ROW

from .annual import Period, _CashSettlement
from .annual_payroll import AnnualPay, _cents
from .funding import FundingInputs
from .native_annual import NativeAnnualModel
from .scenario import Scenario
from .tax import KansasTaxInputs, TaxInputs


PRICE_SCALE = 10_000
PRICE_GRID_TOLERANCE = 1e-9
MAX_DEPOSIT_PRODUCT = 10**13 - PRICE_SCALE // 2


@dataclass(frozen=True, slots=True)
class KansasOwnerElection:
    """Hold confirmed age, nominal pay and opening-dollar employee and employer elections."""

    year_end_age: int
    nominal_gross_wages_cents: int
    opening_employee_cents: int
    opening_employer_cents: int

    def __post_init__(self) -> None:
        """Keep whole-year ages and nonnegative whole-cent amounts."""
        for name, value in zip(('owner age', 'nominal wages', 'employee election', 'employer deposit'),
                               (self.year_end_age, self.nominal_gross_wages_cents,
                                self.opening_employee_cents, self.opening_employer_cents), strict=True):
            if type(value) is not int or value < 0:
                raise ValueError(f'Kansas {name} must be a nonnegative whole number.')

    def workplace_at_price(self, cpi: float) -> WorkplaceContributionRequest:
        """Apply actual price growth to elections and keep nominal pay unchanged."""
        scaled = cpi * PRICE_SCALE
        if not isfinite(scaled) or scaled <= 0:
            raise ValueError('Use a positive finite price index for Kansas savings.')
        # The private sheet and oracle only share fixed-price tapes on the basis-point grid.
        units = round(scaled)
        if units <= 0 or abs(scaled - units) >= PRICE_GRID_TOLERANCE:
            raise ValueError('Use a whole-basis-point price index for this Kansas savings proof.')
        products = tuple(value * units for value in (self.opening_employee_cents, self.opening_employer_cents))
        if max(products) > MAX_DEPOSIT_PRODUCT:
            raise ValueError('The Kansas election exceeds the exact worksheet calculation range.')
        employee, employer = ((value + PRICE_SCALE // 2) // PRICE_SCALE for value in products)
        return WorkplaceContributionRequest(
            age_at_year_end=self.year_end_age, compensation_cents=self.nominal_gross_wages_cents,
            available_pay_cents=self.nominal_gross_wages_cents, traditional_requested_cents=employee,
            fixed_employer_traditional_cents=employer,
        )


class KansasDatedSavingsModel(NativeAnnualModel):
    """Bind explicit Kansas facts to the common private projection and selected trial."""

    def __init__(
        self, scenario: Scenario, *, year: int, filing_status: FilingStatus, owners: tuple[KansasOwnerElection, ...],
        full_year_residence: bool, standard_deduction: bool, matching_capital_basis: bool,
    ) -> None:
        """Admit one 2027 working year before naturally retired rows."""
        if scenario.state_policy != KANSAS_PLANNING_POLICY or scenario.inputs.get(WORKBOOK_JURISDICTION_ROW) != 'KS':
            raise ValueError('Use the reviewed Kansas planning policy.')
        if not (full_year_residence is standard_deduction is matching_capital_basis is True):
            raise ValueError('Confirm Kansas residence, the standard deduction, and common capital basis.')
        if (type(year) is not int or year != 2027 or filing_status not in ('Single', 'MFJ')
                or scenario.inputs.get(PROFILE_ROW) != ('Single' if filing_status == 'Single' else 'Joint')
                or len(owners) != (1 if filing_status == 'Single' else 2)):
            raise ValueError('Supply each active owner for a 2027 Single or Joint Kansas return.')
        if any(scenario.inputs.get(row, 0) != 0 for row in (
            27, 31, 34, 35, 44, 46, 47, 63, 64, 65, 66, 68, 98, 101, 116, 117, 127, 128,
        )):
            raise ValueError('The plan contains inputs outside this Kansas savings scope.')
        if any(_cents(scenario.inputs[row]) != sum(opening) for row, opening in (
            (32, (owner.opening_employee_cents for owner in owners)),
            (33, (owner.opening_employer_cents for owner in owners)),
        )):
            raise ValueError('Match the Kansas owner elections to the plan totals.')
        super().__init__(scenario)
        years = tuple(period.sheet.year for period in self.periods)
        if (self.opening_year != 2026 or not years or years != tuple(range(year, year + len(years)))
                or tuple(period.sheet.year for period in self.periods if period.working) != (year,)):
            raise ValueError('Use a 2026 opening and one Kansas working year in 2027.')
        if any(period.age != self.opening_age + step or period.working != (period.age < self.retirement_age)
               for step, period in enumerate(self.periods, 1)):
            raise ValueError('Match each Kansas projection phase to the active retirement age and owner age.')
        if (any(period.filing_status != filing_status or period.survivor or period.rmd_divisor or period.sepp_window
                or any((period.social_security, period.other_income, period.exempt, *period.aca))
                for period in self.periods)
                or scenario.opening_projection['BC'] != scenario.opening_projection['BD']):
            raise ValueError('The projection contains returns or account facts outside this Kansas savings scope.')
        self._owners = owners
        self._payroll_for_period(self.periods[0])

    def _payroll_for_period(self, period: Period) -> AnnualPay | None:
        """Quote both actual-price elections and use standard federal payroll cash."""
        projection = period.sheet.projection
        if not period.working:
            if (any(projection[column] != 0 for column in ('I', 'J', 'K', 'L', 'BT', 'BU'))
                    or period.payroll or period.sdi):
                raise ValueError(f'Remove payroll amounts from retired year {period.sheet.year}.')
            return None
        single = period.filing_status == 'Single'
        ages = (period.age,) if single else (period.age, period.spouse_age)
        if tuple(owner.year_end_age for owner in self._owners) != ages:
            raise ValueError('Match the Kansas owner ages to the projection.')
        wages = tuple(_cents(projection[column]) for column in (('BT',) if single else ('BT', 'BU')))
        if (tuple(owner.nominal_gross_wages_cents for owner in self._owners) != wages
                or sum(wages) != _cents(period.wages) or (single and projection['BU'] != 0)):
            raise ValueError('Match the Kansas nominal wages to each projected owner.')
        earners = tuple(
            PayrollEarnerRequest(gross_cash_wages_cents=wage, workplace=owner.workplace_at_price(period.cpi))
            for owner, wage in zip(self._owners, wages, strict=True)
        )
        payroll = quote_payroll_return(period.sheet.year, 'Single' if single else 'MFJ', earners[0],
                                      spouse=None if single else earners[1])
        return AnnualPay.from_quote(payroll, period, self.tables.state_policy.jurisdiction)

    def _fund(self, period: Period, income: TaxInputs, cash: FundingInputs) -> _CashSettlement:
        """Price Kansas from the same credited ordinary wages that reach federal tax."""
        kansas = KansasTaxInputs(
            **asdict(income), full_year_kansas_resident=True, standard_deduction=True,
            matches_federal_capital_basis=True, unsupported_items=(), federal_taxable_kansas_exempt_retirement=0,
            federal_taxable_us_obligation_interest=0, federal_exempt_non_kansas_municipal_interest=0,
            federal_excluded_kpers_contributions=0,
        )
        result = super()._fund(period, kansas, cash)
        if result.tax.kansas is None:
            raise ValueError('The common funding quote omitted the Kansas return.')
        return replace(result, state_income=(result.tax.kansas.taxable_income, result.tax.kansas.income_tax))
