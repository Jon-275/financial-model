"""Bind Oregon's dated policy and employee facts to annual and trial settlement."""

from dataclasses import dataclass, replace
from math import isclose, isfinite

from filing_profile import PROFILE_ROW
from state_catalog import OREGON_POLICY
from state_policy import FLORIDA_POLICY
from .annual import Period, State, YearResult, _CashSettlement
from .funding import FundingInputs
from .native_annual import NativeAnnualModel
from .oregon_calendar import OregonPolicyCalendar
from .oregon_funding import OregonCandidatePricer, OregonWageInputs, quote_oregon_wage_cash
from .oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from .oregon_marketplace import OregonMarketplaceCoverage
from .oregon_signed_funding import solve_oregon_signed_funding
from .oregon_tax import _amount
from .scenario import Scenario, YearSnapshot, _projection_phase
from .tax import TaxInputs, TaxTables


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonProjectionYear:
    """Supply the covered hours, deferral allocation and Marketplace facts."""

    year: int
    primary_hours: float
    spouse_hours: float
    aca_eligible: bool
    primary_deferral_share: float = 1.0
    marketplace_coverage: OregonMarketplaceCoverage | None = None
    ira_facts: OregonIraFundingFacts | None = None

    def __post_init__(self) -> None:
        """Require finite employee inputs and an explicit eligibility decision."""
        if type(self.year) is not int or type(self.aca_eligible) is not bool:
            raise ValueError('Oregon employment facts require a calendar year and explicit ACA eligibility.')
        for hours in (self.primary_hours, self.spouse_hours):
            if _amount(hours, 'Oregon assessable hours') > 8784:
                raise ValueError('Oregon allows up to 8,784 assessable hours per employee.')
        if _amount(self.primary_deferral_share, 'primary deferral share') > 1:
            raise ValueError('The primary deferral share must be between 0 and 1.')
        coverage = self.marketplace_coverage
        if self.aca_eligible and coverage is None:
            raise ValueError('Oregon Marketplace pricing requires confirmed coverage for the projection year.')
        if coverage is not None and (not isinstance(coverage, OregonMarketplaceCoverage)
                                     or coverage.year != self.year or not self.aca_eligible):
            raise ValueError('Confirmed Oregon Marketplace coverage must match the eligible projection year.')
        if self.ira_facts is not None and (not isinstance(self.ira_facts, OregonIraFundingFacts) or coverage is None):
            raise ValueError('The combined Oregon IRA route requires explicit owner facts and dated Marketplace coverage.')


class OregonProjectionModel(NativeAnnualModel):
    """Settle dated full-year Oregon Single and Joint projections."""

    def __init__(
        self, scenario: Scenario, calendar: OregonPolicyCalendar,
        annual_facts: tuple[OregonProjectionYear, ...], *, stress_through_age: int | None = None,
        cash_brokerage: bool = False,
    ) -> None:
        """Check every projection year and required stress year before pricing."""
        if not isinstance(scenario, Scenario) or scenario.state_policy != OREGON_POLICY:
            raise ValueError('The annual projection requires the Oregon planning policy.')
        if not isinstance(calendar, OregonPolicyCalendar):
            raise ValueError('Oregon projections require an explicit policy calendar.')
        if not scenario.retained_investment_basis:
            raise ValueError('Oregon projections require basis for retained brokerage investments.')
        if type(cash_brokerage) is not bool:
            raise ValueError('Choose the Oregon brokerage policy explicitly.')
        if cash_brokerage:
            opening = scenario.opening_projection
            if _amount(opening.get('BC'), 'opening brokerage balance') != _amount(
                    opening.get('BD'), 'opening brokerage basis'):
                raise ValueError('The Oregon cash brokerage balance must match its basis.')
        if type(scenario.tax.get('B219')) not in (int, float) or scenario.tax['B219'] != 1:
            raise ValueError('Oregon projections require the published federal tax tables.')
        inputs = scenario.inputs
        profile = inputs.get(PROFILE_ROW)
        if profile not in ('Single', 'Joint'):
            raise ValueError('Oregon projections require a Single or Joint household.')
        owners = (1, 2) if profile == 'Joint' else (1,)
        for field, account in ((97, 'traditional'), (121, 'HSA')):
            owner = inputs.get(field)
            if type(owner) not in (int, float) or owner not in owners:
                raise ValueError(f'Choose the {account} account owner for the Oregon household.')
        if profile == 'Joint' and (type(inputs.get(11)) not in (int, float) or inputs[11] not in (1, 2)):
            raise ValueError('Oregon Joint projections require one or two employee slots.')
        if inputs.get(47) != 0 or inputs.get(68) != 0:
            raise ValueError('Oregon projections currently exclude Roth conversions and SEPP.')
        if any(inputs.get(field) != 0 for field in (63, 64, 65, 66)):
            raise ValueError('Oregon projections currently require zero brokerage interest and dividends.')
        calendar_fields = (scenario.opening_projection.get('B'), inputs.get(8), inputs.get(53), inputs.get(10))
        if profile == 'Joint':
            calendar_fields += (inputs.get(9),)
        if not all(type(value) in (int, float) and float(value).is_integer() for value in calendar_fields):
            raise ValueError('Oregon projections require a whole opening year and whole ages.')
        opening_year, opening_age, end_age = map(int, calendar_fields[:3])
        if inputs.get(130, opening_year) != opening_year:
            raise ValueError('Oregon opening year must match the active scenario.')
        first_year = opening_year + 1
        years = tuple(row.year for row in scenario.years)
        if (not years or any(type(year) is not int for year in years)
                or years != tuple(range(first_year, first_year + len(years)))):
            raise ValueError('Oregon projection rows must cover consecutive years after the opening balance.')
        last_year = opening_year + end_age - opening_age
        stress_year = None
        if stress_through_age is not None:
            if type(stress_through_age) is not int or stress_through_age <= opening_age:
                raise ValueError('Oregon requires a valid stress end age.')
            stress_year = opening_year + stress_through_age - opening_age
        if not first_year <= last_year <= years[-1] or (stress_year is not None and stress_year > years[-1]):
            raise ValueError('Oregon projection rows must cover the selected horizon and required stress years.')
        calendar.require_coverage(first_year, years[-1])
        if (not isinstance(annual_facts, tuple)
                or not all(isinstance(facts, OregonProjectionYear) for facts in annual_facts)
                or tuple(facts.year for facts in annual_facts) != years):
            raise ValueError('Oregon requires employee and ACA facts for each active and stress year.')
        if opening_year != 2026 and any(facts.marketplace_coverage is not None for facts in annual_facts):
            raise ValueError('Use opening year 2026 for the first dated Oregon Marketplace mode.')

        self.oregon_calendar = calendar
        self.cash_brokerage = cash_brokerage
        self._first_oregon_year = first_year
        self._oregon_years = annual_facts
        self._combined_inflation = self._combined_scope(
            scenario, annual_facts, opening_year, opening_age, end_age, cash_brokerage,
        )
        super().__init__(scenario)
        self._oregon_stress_periods = self.periods
        selected = end_age - opening_age
        self.periods = self.periods[:selected]
        self.ages = self.ages[:selected]
        self.baseline_returns = self.baseline_returns[:selected]

    @staticmethod
    def _combined_scope(
        scenario: Scenario, facts: tuple[OregonProjectionYear, ...], opening_year: int,
        opening_age: int, end_age: int, cash_brokerage: bool,
    ) -> float | None:
        """Admit only the independently verified 2027 and 2028 retired cash path."""
        if not any(item.ira_facts is not None for item in facts):
            return None
        if (opening_year != 2026 or end_age != opening_age + 2 or len(facts) != 2
                or any(item.ira_facts is None for item in facts)):
            raise ValueError('Confirm both dated Oregon IRA years. The combined route covers only 2027 and 2028.')
        if not cash_brokerage:
            raise ValueError('Use the at-cost brokerage cash sleeve with combined Oregon credits.')
        inputs = scenario.inputs
        inflation = inputs.get(14)
        if (type(inflation) not in (int, float) or not isfinite(inflation) or not 0 <= inflation <= 1):
            raise ValueError('The combined Oregon route requires supported fixed inflation.')
        joint = inputs[PROFILE_ROW] == 'Joint'
        spouse_opening = int(inputs[9]) if joint else None
        if (not 18 <= opening_age <= 62 or (joint and not 18 <= spouse_opening <= 62)
                or inputs[10] > opening_age+1 or inputs.get(101) != 1
                or (inputs.get(52, 0) and inputs.get(86) != 1)):
            raise ValueError('Use a retired pre-Medicare household and fully taxable ordinary cash for both Oregon years.')
        for index in ((104, 105) if joint else (104,)):
            age = opening_age if index == 104 else spouse_opening
            if type(inputs.get(index)) not in (int, float) or inputs[index] <= age+2:
                raise ValueError('The combined Oregon route excludes Medicare in either year.')
        if any(inputs.get(row) != 0 for row in (12, 27, 31, 32, 33, 34, 35, 38, 44, 46, 47, 68, 127, 131)):
            raise ValueError('Use the combined Oregon route without payroll, transfers, HSA, Roth or other nonordinary cash.')
        if inputs.get(48) != 1 or any(scenario.opening_projection.get(key) != 0 for key in ('BG', 'BW', 'BY')):
            raise ValueError('Use taxable-first Oregon funding without an opening HSA or loss carryover.')
        if any(scenario.opening_roth.get(key) != 0 for key in ('AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL')):
            raise ValueError('The combined Oregon route excludes an opening Roth account.')
        for elapsed, dated in enumerate(facts, 1):
            ira = dated.ira_facts
            assert ira is not None
            expected_spouse = spouse_opening + elapsed if spouse_opening is not None else None
            if type(ira.traditional_owner) is not int or ira.traditional_owner != inputs[97]:
                raise ValueError(f'Match the confirmed Oregon IRA owner for {dated.year}.')
            if (type(ira.primary_year_end_age) is not int or ira.primary_year_end_age != opening_age+elapsed
                    or ira.spouse_year_end_age != expected_spouse
                    or (joint and type(ira.spouse_year_end_age) is not int)):
                raise ValueError(f'Match the confirmed Oregon December 31 ages for {dated.year}.')
            age = ira.primary_year_end_age if ira.traditional_owner == 1 else ira.spouse_year_end_age
            if age is None or age < 60:
                raise ValueError('Use a qualifying Oregon IRA owner aged 60 or older in both years.')
        return float(inflation)

    def _tax_tables(self, scenario: Scenario) -> TaxTables:
        """Use federal rules before adding the state income tax and payroll."""
        return TaxTables.from_cells(scenario.tax, state_policy=FLORIDA_POLICY)

    @property
    def _market_periods(self) -> tuple[Period, ...]:
        """Keep approved stress periods available without extending the base plan."""
        return self._oregon_stress_periods

    def _period(self, row: YearSnapshot) -> Period:
        """Build the base year with the same binding as a repriced risk year."""
        elapsed = row.year - self.opening_year
        age = self.opening_age + elapsed
        joint = self.inputs[PROFILE_ROW] == 'Joint'
        spouse = self.inputs[9] + elapsed if joint else 0
        numeric_fields = tuple(row.projection.get(key) for key in ('A', 'B', 'C', 'D'))
        if (any(type(value) not in (int, float) for value in numeric_fields)
                or numeric_fields != (elapsed, row.year, age, spouse)):
            raise ValueError(f'Oregon projection dates and ages do not match calendar year {row.year}.')
        phase = _projection_phase(elapsed, age, self.retirement_age)
        if row.projection.get('E') != phase:
            raise ValueError(f'Oregon projection work phase does not match retirement age for {row.year}.')
        self._check_saved_marketplace(row, self._oregon_years[elapsed - 1].marketplace_coverage)
        return self._bind_market_period(super()._period(row))

    def _check_saved_marketplace(self, row: YearSnapshot, coverage: OregonMarketplaceCoverage | None) -> None:
        """Reconcile the enrollment premium with the gross healthcare cash rows."""
        healthcare = row.health
        members = (coverage.primary_full_year, coverage.spouse_full_year) if coverage else (False, False)
        cached = tuple(_amount(healthcare.get(cell), 'Marketplace enrollee flag') for cell in ('U', 'V'))
        if cached != members:
            raise ValueError(f'Oregon Marketplace coverage does not match the eligible adults for {row.year}.')
        if coverage is None:
            return

        if not self.detailed_health or row.projection['E'] == 'Working':
            raise ValueError(f'Oregon Marketplace coverage needs a detailed enrollment premium for {row.year}.')
        medical_index = (1 + self.inputs[132]) ** (row.year - self.opening_year)
        enrollment = 0.
        for index, (covered, kind, premium, medicare) in enumerate(zip(members, 'DE', 'FG', 'WX', strict=True)):
            if not covered:
                continue
            amount = _amount(healthcare.get(premium), 'Marketplace enrollment premium')
            entered = _amount(self.inputs.get(106 + index), 'entered Marketplace enrollment premium')
            plan = _amount(self.inputs.get(102 + index), 'Marketplace coverage type')
            medicare_flag = _amount(healthcare.get(medicare), 'Medicare enrollee flag')
            if (plan not in (1, 4) or healthcare.get(kind) != 'Marketplace' or medicare_flag or amount <= 0
                    or not isclose(amount, entered * medical_index, rel_tol=1e-12)):
                raise ValueError(f'Oregon Marketplace enrollment premium does not match the entered coverage for {row.year}.')
            enrollment += amount
        actual = _amount(healthcare.get('M'), 'Marketplace enrollment premium')
        if not isclose(actual, enrollment, rel_tol=1e-12):
            raise ValueError(f'Oregon Marketplace enrollment premium does not match gross healthcare for {row.year}.')

        quote_row = 118 if all(members) else 119 if members[0] else 120
        quote = _amount(self.inputs.get(quote_row), 'Marketplace benchmark quote')
        benchmark = _amount(healthcare.get('N'), 'Marketplace benchmark premium')
        if quote <= 0 or not isclose(benchmark, quote * medical_index, rel_tol=1e-12):
            raise ValueError(f'Oregon Marketplace benchmark premium does not match the eligible adults for {row.year}.')

    def _bind_market_period(self, period: Period) -> Period:
        """Apply fiscal policy to the current year's wages and deductions."""
        year = period.sheet.year
        joint = self.inputs[PROFILE_ROW] == 'Joint'
        if period.survivor or period.filing_status != ('MFJ' if joint else 'Single'):
            raise ValueError(f'Oregon projection requires the household filing profile for {year}.')
        if period.social_security or period.exempt:
            raise ValueError(f'Oregon projections currently exclude Social Security and tax-exempt interest for {year}.')
        facts = self._oregon_years[year - self._first_oregon_year]
        if facts.ira_facts is not None:
            elapsed = year - self._first_oregon_year + 1
            if (self.inputs[14] != self._combined_inflation
                    or not isclose(period.cpi, (1 + self._combined_inflation) ** elapsed, rel_tol=1e-12)):
                raise ValueError('The combined Oregon route requires fixed inflation in both years.')
            ordinary = facts.ira_facts.nonpension_household_income
            if (type(ordinary) not in (int, float) or not isfinite(ordinary)
                    or ordinary < 0 or ordinary != period.other_income
                    or period.working or any((period.payroll, period.sdi, period.wages,
                                             period.deferral, period.match, period.hsa_contribution))):
                raise ValueError(f'Match the confirmed Oregon ordinary cash and retired facts for {year}.')
        schedule = self.oregon_calendar.for_year(year, federal_tax=period.year_tax)
        primary = _amount(period.sheet.projection['BT'], 'Oregon primary gross wages')
        spouse = _amount(period.sheet.projection['BU'], 'Oregon spouse gross wages')
        if not joint and (spouse or facts.spouse_hours
                          or period.hsa_contribution and self.inputs[121] == 2
                          or period.deferral and facts.primary_deferral_share != 1):
            raise ValueError(f'Oregon Single projection contains spouse employment facts for {year}.')
        if not isclose(primary + spouse, period.wages, rel_tol=0, abs_tol=1e-7):
            raise ValueError(f'Oregon worker wages do not reconcile to gross pay for {year}.')
        if not period.working and any((primary, spouse, facts.primary_hours, facts.spouse_hours)):
            raise ValueError(f'Oregon projections exclude employee payroll in retired year {year}.')
        if facts.primary_hours and not primary or facts.spouse_hours and not spouse:
            raise ValueError(f'Oregon assessable hours require covered employee wages for {year}.')
        if joint and self.inputs[11] == 1 and spouse:
            raise ValueError(f'Oregon one-earner joint plans require the primary wage record for {year}.')

        primary_deferral = period.deferral * facts.primary_deferral_share
        deferrals = (primary_deferral, period.deferral - primary_deferral)
        if deferrals[1 - self.owner] > 0:
            raise ValueError(f'Oregon traditional deferrals must belong to the modeled account owner for {year}.')
        if period.match and not (primary, spouse)[self.owner]:
            raise ValueError(f'Oregon employer contributions require wages for the traditional account owner in {year}.')
        jobs = tuple(OregonWageInputs(
            gross_wages=wage, elective_retirement_deferral=deferrals[worker],
            payroll_hsa_contribution=period.hsa_contribution if self.inputs[121] == worker + 1 else 0,
            assessable_hours=hours, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        ) for worker, (wage, hours) in enumerate(
            ((primary, facts.primary_hours), (spouse, facts.spouse_hours)) if joint
            else ((primary, facts.primary_hours),)
        ))
        wages = quote_oregon_wage_cash(year, period.filing_status, jobs, forecast=schedule.payroll_forecast)
        payroll, _ = period.year_tax.payroll_taxes(*wages.federal_payroll_wages)
        actual, benchmark, fpl = (_amount(value, 'ACA assumption') for value in period.aca)
        coverage = facts.marketplace_coverage
        if coverage is not None:
            fpl = coverage.bind_guideline(
                period.year_tax, primary_age=period.age, spouse_age=period.spouse_age if joint else None,
                cached_guideline=fpl, first_year_inflation=self.inputs[14],
            )
        if facts.aca_eligible and min(actual, benchmark, fpl) <= 0:
            raise ValueError(f'Oregon Marketplace eligibility requires premiums and a poverty guideline for {year}.')
        if not facts.aca_eligible and any((actual, benchmark, fpl)):
            raise ValueError(f'Oregon Marketplace pricing inputs require explicit eligibility for {year}.')
        aca = (actual, benchmark, fpl) if facts.aca_eligible else (0.0, 0.0, 0.0)
        return replace(period, payroll=payroll, cash_income=period.cash_income - wages.payroll.total, aca=aca)

    def _fund(self, period: Period, income: TaxInputs, cash: FundingInputs) -> _CashSettlement:
        """Use the selected year's single candidate for funding and settlement."""
        year = period.sheet.year
        facts = self._oregon_years[year - self._first_oregon_year]
        schedule = self.oregon_calendar.for_year(year, federal_tax=period.year_tax)
        pricer = OregonCandidatePricer(
            year=year, filing_status=period.filing_status, federal_tax=period.year_tax, income=income,
            primary_age=period.age, spouse_age=period.spouse_age if period.has_spouse else None,
            income_forecast=schedule.income_forecast,
            aca_actual=cash.aca_actual, aca_benchmark=cash.aca_benchmark, aca_fpl=cash.aca_fpl,
        )
        cash = replace(cash, conversion_allowed=False)
        if facts.ira_facts is None:
            candidate = solve_oregon_signed_funding(
                pricer, cash, aca_eligible=facts.aca_eligible, opening_brokerage_basis=cash.opening_brokerage_basis,
            )
        else:
            # The common ledger records a zero ratio when the cash sleeve is
            # empty. Its checked at-cost cash policy still has a par basis.
            if not cash.taxable_available:
                cash = replace(cash, basis_ratio=1.)
            candidate = solve_oregon_ira_credit_funding(
                pricer, cash, facts.ira_facts, marketplace_coverage=facts.marketplace_coverage,
                first_year_inflation=self._combined_inflation if year == 2028 else None,
            ).funding
        quote = candidate.tax
        return _CashSettlement(
            (candidate.taxable_draw, candidate.traditional_draw, candidate.roth_draw),
            quote.federal, quote.tax_due, quote.premium_credit, 0.0, candidate.realized_gain,
            brokerage_basis_removed=candidate.basis_removed,
            state_income=(quote.oregon.taxable_income, quote.oregon.income_tax),
        )

    def _advance(
        self, state: State, period: Period, rates: tuple[float, float, float, float], cut: float, audit: bool,
    ) -> YearResult:
        """Use zero cash-brokerage returns when the workbook declares that policy."""
        if self._combined_inflation is not None and (any(rates) or cut or self.medical_floor):
            raise ValueError('The combined Oregon route requires zero-return cash settlement without stress adjustments.')
        if self.cash_brokerage:
            if state.basis != state.taxable:
                raise ValueError(f'Oregon cash brokerage basis drifted in tax year {period.sheet.year}.')
            rates = (0., rates[1], rates[2], rates[3])
        return super()._advance(state, period, rates, cut, audit)
