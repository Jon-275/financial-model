"""Independent Oregon planning estimates for full-year resident households.

Income estimates use either the 2026 OR-ESTIMATE figures or the February 2026
Legislative Revenue Office liability schedule and indexed figures. Both apply
OR-17's current-year federal tax worksheet, Social Security subtraction and
exemption eligibility. Standard deductions apply to Single and Joint returns
for taxpayers who cannot be claimed as dependents. This quote excludes itemized
deductions, local taxes, special rate schedules, nonresident tax and other
credits. The quote uses the chosen chart's base amounts and retains cents.
The planner prices the OR-ESTIMATE 2026 basis, indexed in oregon_shared_quote;
LEGISLATIVE_REVENUE_2026 only reproduces v1.7.0, and no pricer reads it.

Income sources:
https://www.oregon.gov/dor/forms/FormsPubs/publication-or-estimate_101-026_2026.pdf
https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf (report #1-26, pp. C2 and A12)
https://www.oregon.gov/dor/forms/FormsPubs/publication-or-17_101-431_2025.pdf
https://www.oregon.gov/dor/forms/FormsPubs/form-or-W-4-instr_101-402-1_2026.pdf

Payroll sources:
https://www.oregon.gov/dor/programs/businesses/pages/statewide-transit-tax.aspx
https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx
https://paidleave.oregon.gov/employees/overview.html/
https://www.oregonlegislature.gov/bills_laws/ors/ors657b.html (ORS 657B.150)
https://www.oregon.gov/DCBS/reports/cost/Documents/3256-WCD-DO-rate-postcard-notice-2026.pdf
https://www.oregon.gov/DCBS/reports/cost/Documents/3256-WCD-DO-rate-postcard-notice-2027.pdf
"""

from bisect import bisect_right
from dataclasses import InitVar, dataclass, field
from enum import StrEnum
from math import inf
from sys import float_info

from .oregon_indexed_forecast import OregonDorIndexedForecast, OregonIndexedIncomeForecast
from .state_payroll import _PAID_LEAVE_EMPLOYEE_MAX_SHARE, _PAID_LEAVE_TOTAL_RATE, _STATEWIDE_TRANSIT_RATE
from .tax import YearTax


_INCOME_ASSUMPTION_YEAR = 2026
_FEDERAL_SUBTRACTION_CAPS = (8_750, 7_000, 5_250, 3_500, 1_750, 0)
SINGLE_AGE_OR_BLIND_INCREASE = 1_200
JOINT_AGE_OR_BLIND_INCREASE = 1_000
# Published annual wage cap per employee and employer, and total hourly WBF/BEF rate.
_EMPLOYEE_PAYROLL_RULES = {2026: (184_500, .018), 2027: (192_300, .024)}
_PAID_LEAVE_MAX_RATE = .01


class OregonIncomeBasis(StrEnum):
    """Identify the publication behind an Oregon income tax quote."""

    OR_ESTIMATE_2026 = 'or-estimate-2026'
    LEGISLATIVE_REVENUE_2026 = 'legislative-revenue-2026'
    STATUTORY_INDEX_FORECAST, DOR_INDEX_FORECAST = 'statutory-index-forecast', 'dor-index-forecast'


@dataclass(frozen=True, slots=True)
class _IncomeSchedule:
    """Keep each publication's deduction, exemption and Single chart together."""

    single_deduction: int
    joint_deduction: int
    exemption_credit: int
    single_chart: tuple[tuple[float, int, int, float], ...]


# Each chart row gives the inclusive upper bound, base tax, excess threshold and marginal rate.
_INCOME_SCHEDULES = {
    OregonIncomeBasis.OR_ESTIMATE_2026: _IncomeSchedule(
        2_900, 5_800, 260,
        ((4_550, 0, 0, .0475), (11_400, 216, 4_550, .0675),
         (125_000, 678, 11_400, .0875), (inf, 10_618, 125_000, .099)),
    ),
    OregonIncomeBasis.LEGISLATIVE_REVENUE_2026: _IncomeSchedule(
        2_910, 5_820, 263,
        ((4_550, 0, 0, .0475), (11_400, 216, 4_550, .0675),
         (125_000, 679, 11_400, .0875), (inf, 10_619, 125_000, .099)),
    ),
}
_JOINT_CHART = ((9_100, 0, 0, .0475), (22_800, 432, 9_100, .0675),
                (250_000, 1_357, 22_800, .0875), (inf, 21_237, 250_000, .099))


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonFederalTaxInputs:
    """Explicit federal worksheet components for the candidate Oregon deduction.

    Use federal income tax after federal nonrefundable credits, including AMT,
    and the total allowable ACA premium tax credit from Form 8962 line 24.
    Exclude payroll, self-employment tax, NIIT and other ineligible taxes.
    """

    federal_form_1040_line_22: float
    allowable_aca_premium_credit: float
    excess_advance_premium_credit_repayment: float = 0
    other_eligible_federal_income_tax: float = 0
    refundable_education_and_adoption_credits: float = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonIncomeInputs:
    """Resident scenario facts for ordinary rates and standard deductions.

    Supply ages as of January 1 following the tax year for the age deduction.
    Other Oregon adjustments are already classified amounts, such as a
    verified federal-service pension subtraction or out-of-state bond interest
    addition. The Social Security field is only the amount in federal AGI.
    """

    federal_agi: float
    federally_taxable_social_security: float
    federal_tax: OregonFederalTaxInputs
    primary_age: int
    spouse_age: int | None = None
    primary_blind: bool = False
    spouse_blind: bool = False
    oregon_income_additions: float = 0
    other_oregon_income_subtractions: float = 0


@dataclass(frozen=True, slots=True)
class OregonIncomeTaxQuote:
    """Show the adjustments and assumption year that produced an income estimate."""

    year: int
    assumption_year: int
    basis: OregonIncomeBasis
    oregon_adjusted_gross_income: float
    standard_deduction: float
    eligible_federal_income_tax: float
    federal_tax_subtraction: float
    taxable_income: float
    tax_before_exemption_credit: float
    exemption_credit: float
    income_tax: float
    forecast: OregonIndexedIncomeForecast | None = None

    @property
    def is_forecast(self) -> bool:
        """Identify a projection built from a prior year's planning data."""
        return self.year != self.assumption_year


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonEmployment:
    """Annual employee/employer totals for each separate taxable basis.

    Use positive scenario-local IDs. Combine pay from the same employee and
    employer before calling the quote. Specify employee fractions of each
    program's total assessment, accounting for any employer-paid share.
    """

    employee_id: int
    employer_id: int
    transit_taxable_wages: float
    paid_leave_subject_wages: float
    workers_benefit_assessable_hours: float
    employee_paid_leave_share: float
    employee_workers_benefit_share: float


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonPayrollForecast:
    """Dated Oregon payroll assumptions for a year after the published rates.

    Supply the dated YearTax object used for the same year's federal payroll. Its
    projected OASDI wage cap is also the Paid Leave cap, with no separate
    state indexing or rounding. Supply the total rates before employee shares.
    The statewide transit rate continues under current law.
    """

    year: int
    federal_tax: InitVar[YearTax]
    paid_leave_total_rate: float
    statewide_hours_rate: float
    oasdi_wage_cap: float = field(init=False)

    def __post_init__(self, federal_tax: YearTax) -> None:
        """Validate the dated forecast and copy the cap from its federal source."""
        if type(self.year) is not int or self.year <= max(_EMPLOYEE_PAYROLL_RULES):
            raise ValueError('Oregon employee payroll forecasts require tax year 2028 or later.')
        if not isinstance(federal_tax, YearTax):
            raise ValueError('Oregon payroll requires the forecast year’s federal tax calculation.')
        if type(federal_tax.tax_year) is not int or federal_tax.tax_year != self.year:
            raise ValueError('Oregon payroll requires a federal tax calculation for the same tax year.')
        wage_cap = _amount(federal_tax._payroll_wage_cap, 'federal OASDI wage cap')
        if wage_cap <= 0:
            raise ValueError('Oregon payroll requires a positive federal OASDI wage cap.')
        paid_leave = _amount(self.paid_leave_total_rate, 'Paid Leave total rate')
        if paid_leave > _PAID_LEAVE_MAX_RATE:
            raise ValueError('Oregon Paid Leave total rate must be at most 1% of subject wages.')
        hours = _amount(self.statewide_hours_rate, 'statewide hours assessment rate')
        object.__setattr__(self, 'oasdi_wage_cap', wage_cap)
        object.__setattr__(self, 'paid_leave_total_rate', paid_leave)
        object.__setattr__(self, 'statewide_hours_rate', hours)


@dataclass(frozen=True, slots=True)
class OregonEmployeePayrollQuote:
    """Annual employee payroll estimates, apart from income tax liability."""

    year: int
    statewide_transit_tax: float
    paid_leave_contribution: float
    workers_benefit_assessment: float
    forecast: OregonPayrollForecast | None = None

    @property
    def is_forecast(self) -> bool:
        """Distinguish an assumed future estimate from published rates."""
        return self.forecast is not None

    @property
    def total(self) -> float:
        """Sum the three modeled employee payroll costs."""
        return self.statewide_transit_tax + self.paid_leave_contribution + self.workers_benefit_assessment


def _amount(value: object, label: str, *, allow_negative: bool = False) -> float:
    """Require a finite numeric amount and distinguish blanks from explicit zeros."""
    if (not isinstance(value, (float, int)) or isinstance(value, bool)
            or not -float_info.max <= value <= float_info.max):
        raise ValueError(f'Oregon {label} must be a finite number.')
    if not allow_negative and value < 0:
        raise ValueError(f'Oregon {label} must be nonnegative.')
    return float(value)


def _age(age: object, label: str) -> int:
    """Require a supplied filing-age fact."""
    if not isinstance(age, int) or isinstance(age, bool) or age < 0:
        raise ValueError(f'Oregon {label} must be a nonnegative whole number.')
    return age


def _check_year(year: int) -> None:
    """Restrict the quote to the reviewed planning years."""
    if type(year) is not int or year not in (2026, 2027):
        raise ValueError('Oregon quotes require tax year 2026 or 2027.')


def _eligible_federal_tax(inputs: OregonFederalTaxInputs) -> float:
    """Evaluate OR-17 Part A through line 10, before the state AGI cap."""
    if not isinstance(inputs, OregonFederalTaxInputs):
        raise ValueError('Oregon needs the candidate federal income tax and allowable ACA premium tax credit.')
    line_22 = _amount(inputs.federal_form_1040_line_22, 'federal Form 1040 line 22 tax')
    repayment = _amount(inputs.excess_advance_premium_credit_repayment, 'excess advance premium tax credit repayment')
    other_tax = _amount(inputs.other_eligible_federal_income_tax, 'other eligible federal income tax')
    premium_credit = _amount(inputs.allowable_aca_premium_credit, 'allowable ACA premium tax credit')
    other_credits = _amount(inputs.refundable_education_and_adoption_credits, 'refundable education and adoption credits')
    eligible = max(0.0, max(0.0, line_22 - repayment) + other_tax - premium_credit - other_credits)
    return _amount(eligible, 'eligible federal income tax')


def _federal_agi_boundaries(joint: bool) -> tuple[int, tuple[int, ...]]:
    """Return the exemption limit and federal subtraction cap steps."""
    scale = 2 if joint else 1
    return 100_000 * scale, tuple(step * scale for step in (125_000, 130_000, 135_000, 140_000, 145_000))


def _income_chart(joint: bool, basis: OregonIncomeBasis) -> tuple[tuple[float, int, int, float], ...]:
    """Return the Oregon taxable-income chart for the chosen quote."""
    return _JOINT_CHART if joint else _INCOME_SCHEDULES[basis].single_chart


def estimate_oregon_income_tax(
    year: int, filing_status: str, inputs: OregonIncomeInputs, *,
    basis: OregonIncomeBasis | None = None, forecast: OregonIndexedIncomeForecast | OregonDorIndexedForecast | None = None,
) -> OregonIncomeTaxQuote:
    """Price state income tax on an identified liability schedule.

    A 2026 quote defaults to OR-ESTIMATE, the basis the planner prices. A later
    year needs an explicit basis: OR_ESTIMATE_2026 carries the estimate forward in
    nominal dollars; LEGISLATIVE_REVENUE_2026 reproduces v1.7.0. For a CPI-indexed
    quote, supply an explicit forecast for the tax year; for the DoR basis indexed, an OregonDorIndexedForecast.
    """
    if forecast is None:
        _check_year(year)
        if basis is None:
            if year != _INCOME_ASSUMPTION_YEAR:
                raise ValueError('An Oregon forecast requires an explicit income basis.')
            basis = OregonIncomeBasis.OR_ESTIMATE_2026
        if basis is OregonIncomeBasis.STATUTORY_INDEX_FORECAST:
            raise ValueError('The indexed Oregon income basis requires an explicit CPI-U forecast.')
        if not isinstance(basis, OregonIncomeBasis):
            raise ValueError('Choose a published Oregon income basis.')
        schedule = _INCOME_SCHEDULES[basis]
        assumption_year = _INCOME_ASSUMPTION_YEAR
        caps = _FEDERAL_SUBTRACTION_CAPS
    else:
        if basis is not None:
            raise ValueError('Choose one Oregon income basis for the quote.')
        if not isinstance(forecast, (OregonIndexedIncomeForecast, OregonDorIndexedForecast)) or type(year) is not int or forecast.year != year:
            raise ValueError('The Oregon forecast must match the quote tax year.')
        basis = OregonIncomeBasis.DOR_INDEX_FORECAST if isinstance(forecast, OregonDorIndexedForecast) else OregonIncomeBasis.STATUTORY_INDEX_FORECAST
        schedule = forecast
        assumption_year = forecast.observed_through_year
        caps = forecast.federal_subtraction_caps
    if filing_status not in ('Single', 'MFJ'):
        raise ValueError('Oregon filing status must be Single or MFJ.')
    if not isinstance(inputs, OregonIncomeInputs):
        raise ValueError('Oregon income tax needs resident household inputs.')

    joint = filing_status == 'MFJ'
    primary_age = _age(inputs.primary_age, 'primary age')
    if type(inputs.primary_blind) is not bool or type(inputs.spouse_blind) is not bool:
        raise ValueError('Oregon blindness qualifications must be explicit true or false values.')
    senior_or_blind_count = int(primary_age >= 65) + int(inputs.primary_blind)
    if joint:
        senior_or_blind_count += int(_age(inputs.spouse_age, 'spouse age') >= 65) + int(inputs.spouse_blind)
    elif inputs.spouse_age is not None or inputs.spouse_blind:
        raise ValueError('Remove spouse age and blindness facts from an Oregon Single quote.')
    deduction = (schedule.joint_deduction + JOINT_AGE_OR_BLIND_INCREASE * senior_or_blind_count if joint
                 else schedule.single_deduction + SINGLE_AGE_OR_BLIND_INCREASE * senior_or_blind_count)

    federal_agi = _amount(inputs.federal_agi, 'federal AGI', allow_negative=True)
    additions = _amount(inputs.oregon_income_additions, 'income additions')
    social_security = _amount(inputs.federally_taxable_social_security, 'federally taxable Social Security')
    other_subtractions = _amount(inputs.other_oregon_income_subtractions, 'other income subtractions')
    oregon_agi = federal_agi + additions - social_security - other_subtractions
    oregon_agi = _amount(oregon_agi, 'adjusted gross income', allow_negative=True)

    exemption_limit, thresholds = _federal_agi_boundaries(joint)
    eligible_federal_tax = _eligible_federal_tax(inputs.federal_tax)
    federal_subtraction = min(eligible_federal_tax, caps[bisect_right(thresholds, federal_agi)])
    taxable_income = max(0.0, oregon_agi - deduction - federal_subtraction)
    if forecast is not None:
        chart = forecast.joint_chart if joint else forecast.single_chart
    else:
        chart = _income_chart(joint, basis)
    _, base, excess, rate = next(bracket for bracket in chart if taxable_income <= bracket[0])
    gross_tax = base + (taxable_income - excess) * rate

    available_credit = schedule.exemption_credit * (2 if joint else 1) if federal_agi <= exemption_limit else 0
    credit = min(available_credit, gross_tax)
    return OregonIncomeTaxQuote(
        year, assumption_year, basis, oregon_agi, deduction, eligible_federal_tax,
        federal_subtraction, taxable_income, gross_tax, credit, gross_tax - credit, forecast,
    )


def estimate_oregon_employee_payroll(
    year: int, employments: tuple[OregonEmployment, ...], *, forecast: OregonPayrollForecast | None = None,
) -> OregonEmployeePayrollQuote:
    """Estimate annual employee charges using published rates or a dated forecast.

    Use totals per employee and employer. Keep planning precision in the
    annual estimate. Pay-period withholding and report rounding are outside
    these calculations.
    """
    if forecast is None:
        if type(year) is not int or year not in _EMPLOYEE_PAYROLL_RULES:
            raise ValueError('Oregon payroll requires tax year 2026 or 2027 or an explicit forecast.')
        wage_cap, assessment_rate = _EMPLOYEE_PAYROLL_RULES[year]
        paid_leave_rate = _PAID_LEAVE_TOTAL_RATE
    else:
        if type(year) is not int or not isinstance(forecast, OregonPayrollForecast):
            raise ValueError('Oregon payroll requires a valid tax year and forecast.')
        if year in _EMPLOYEE_PAYROLL_RULES:
            raise ValueError('Oregon payroll uses the published rates for this tax year.')
        if year != forecast.year:
            raise ValueError('The Oregon payroll forecast must match the quote tax year.')
        wage_cap = forecast.oasdi_wage_cap
        assessment_rate = forecast.statewide_hours_rate
        paid_leave_rate = forecast.paid_leave_total_rate
    if not isinstance(employments, tuple):
        raise ValueError('Oregon payroll needs annual employment totals or an explicit empty tuple.')
    transit_tax, paid_leave, workers_benefit = 0.0, 0.0, 0.0
    seen: set[tuple[int, int]] = set()
    for job in employments:
        if not isinstance(job, OregonEmployment):
            raise ValueError('Oregon payroll needs an employee and employer record.')
        key = job.employee_id, job.employer_id
        if any(type(identifier) is not int or identifier <= 0 for identifier in key):
            raise ValueError('Oregon employee and employer IDs must be positive whole numbers.')
        if key in seen:
            raise ValueError('Oregon payroll has duplicate employee and employer totals.')
        seen.add(key)

        transit_wages = _amount(job.transit_taxable_wages, 'transit wages')
        leave_wages = _amount(job.paid_leave_subject_wages, 'Paid Leave subject wages')
        hours = _amount(job.workers_benefit_assessable_hours, 'Workers’ Benefit Fund assessable hours')
        leave_share = _amount(job.employee_paid_leave_share, 'Paid Leave employee share')
        workers_share = _amount(job.employee_workers_benefit_share, 'Workers’ Benefit Fund employee share')
        if leave_share > _PAID_LEAVE_EMPLOYEE_MAX_SHARE:
            raise ValueError('Oregon Paid Leave employee share must be at most 60% of the total contribution.')
        if workers_share > .5:
            raise ValueError('Oregon Workers’ Benefit Fund employee share must be at most half of the assessment.')
        transit_tax += _STATEWIDE_TRANSIT_RATE * transit_wages
        paid_leave += paid_leave_rate * leave_share * min(wage_cap, leave_wages)
        workers_benefit += assessment_rate * workers_share * hours
    if forecast is not None:
        _amount(transit_tax + paid_leave + workers_benefit, 'total employee payroll estimate')
    return OregonEmployeePayrollQuote(year, transit_tax, paid_leave, workers_benefit, forecast)
