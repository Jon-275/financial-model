"""Income-tax quotes for a bounded 2026 California household with one child."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


class UnsupportedDependentReturn(ValueError):
    """Explain why this quote cannot price the requested election and facts."""

    def __init__(self, reason: str, message: str) -> None:
        """Keep a stable reason code alongside the readable explanation."""
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class DependentHome:
    """Annual home and marital facts for one supported qualifying child.

    Confirm the child can be claimed in both jurisdictions and that the taxpayer
    paid more than half the child's support. Count the days the home was the
    main home of the taxpayer and child under the applicable absence rules.
    Enter only the costs of keeping up the home when reporting the cost share.
    A widowed taxpayer must have remained unmarried since the spouse's death.
    A California registered domestic partnership history is outside this case.
    """

    tax_year: int
    full_year_us_ca_resident: bool
    relationship: str
    dependent_confirmed: bool
    days_main_home: int
    home_cost: Decimal
    taxpayer_home_cost: Decimal
    marital_history: str
    california_registered_partner: bool
    spouse_death_year: int | None = None
    could_file_joint_in_death_year: bool | None = None


@dataclass(frozen=True, slots=True)
class DependentWageReturn:
    """Inputs for the same federal and California election with one child.

    Use taxable W-2 wages earned in California that are identical in both
    jurisdictions. Confirm the normal standard deduction, the child's
    citizenship or qualifying US residency, and valid-for-employment SSNs
    for both people issued before the return's due date, including extensions.
    Record the confirmation without the IDs.
    Confirm qualifying health coverage for both people in every month.
    List other income, adjustments, deductions, credits, additional taxes, or
    unusual dependency facts in other_tax_items so the quote refuses them.
    This includes dependent-care credits, stock option adjustments, and a
    child born or deceased during the year.
    """

    home: DependentHome
    elected_status: str
    wages: Decimal
    taxpayer_age: int
    child_age: int
    unadjusted_standard_deduction: bool
    child_tax_credit_facts_confirmed: bool
    full_year_qualifying_coverage: bool
    marketplace_credit_or_advance: bool
    other_tax_items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DependentIncomeTaxQuote:
    """Show the inputs to each jurisdiction's modeled liability before rounding."""

    tax_year: int
    filing_status: str
    federal_taxable: Decimal
    federal_regular: Decimal
    federal_tentative_amt: Decimal
    federal_child_credit: Decimal
    california_taxable: Decimal
    california_regular: Decimal
    california_personal_exemption: Decimal
    california_dependent_exemption: Decimal

    @property
    def federal_amt(self) -> Decimal:
        """Return federal AMT owed above regular federal tax."""
        return max(Decimal(0), self.federal_tentative_amt - self.federal_regular)

    @property
    def federal_income_tax(self) -> Decimal:
        """Return federal liability after the child credit and federal AMT."""
        return self.federal_regular + self.federal_amt - self.federal_child_credit

    @property
    def california_income_tax(self) -> Decimal:
        """Return state liability after the personal and dependent exemption credits."""
        return self.california_regular - self.california_personal_exemption - self.california_dependent_exemption


@dataclass(frozen=True, slots=True)
class _IncomeBand:
    """Published inputs for the supported wage interval."""

    federal_deduction: int
    federal_floor: int
    federal_base_tax: int
    federal_rate: Decimal
    federal_amt_exemption: int
    california_floor: int
    california_base_tax: Decimal
    california_rate: Decimal
    california_personal_credit: int


# IRS Rev. Proc. 2025-32 §§ 4.01, .05, .10 and .14. FTB 2026 Schedules Y and Z
# and the October 2026 indexing notice. See docs/development/filing-policy-evidence.md.
_BANDS = {
    'HOH': _IncomeBand(24150, 105700, 16155, Decimal('.24'), 90100, 102356,
                       Decimal('3739.45'), Decimal('.093'), 158),
    'QSS': _IncomeBand(32200, 100800, 11600, Decimal('.22'), 140200, 118996,
                       Decimal('4109.92'), Decimal('.08'), 316),
}
_CALIFORNIA_DEDUCTION = 11800
_MIN_WAGES = _BANDS['QSS'].federal_deduction + _BANDS['QSS'].federal_floor
_MAX_WAGES = _CALIFORNIA_DEDUCTION + 150394  # Top of the supported Schedule Y band.


def _require_supported_home(home: DependentHome, status: str) -> None:
    """Reject incomplete home facts and require eligibility for the requested status."""
    if type(home.tax_year) is not int or home.tax_year != 2026:
        raise UnsupportedDependentReturn('tax_year', 'Use calendar tax year 2026.')
    if home.full_year_us_ca_resident is not True:
        raise UnsupportedDependentReturn('residency', 'Use a full-year US and California resident.')
    if home.california_registered_partner is not False:
        raise UnsupportedDependentReturn('california_registered_partner',
                                         'Confirm there is no California registered domestic partnership.')
    if home.relationship not in ('birth child', 'adopted child', 'stepchild'):
        raise UnsupportedDependentReturn('relationship', 'Use a birth child, adopted child or stepchild.')
    if home.dependent_confirmed is not True:
        raise UnsupportedDependentReturn('dependent', 'Confirm the dependency claim and child support facts.')
    if type(home.days_main_home) is not int or not 0 <= home.days_main_home <= 365:
        raise UnsupportedDependentReturn('home_days', 'Enter 0 through 365 days in the shared main home.')
    if (any(not isinstance(cost, Decimal) or not cost.is_finite()
            for cost in (home.home_cost, home.taxpayer_home_cost))
            or not 0 < home.home_cost or not 0 <= home.taxpayer_home_cost <= home.home_cost):
        raise UnsupportedDependentReturn('home_cost', 'Give a positive home cost and a taxpayer share within it.')
    if 2 * Fraction(home.taxpayer_home_cost) <= Fraction(home.home_cost):
        raise UnsupportedDependentReturn('home_cost_share', 'The taxpayer must pay more than half of home costs.')

    death_year, could_file_joint = home.spouse_death_year, home.could_file_joint_in_death_year
    if home.marital_history == 'never married':
        if home.relationship == 'stepchild':
            raise UnsupportedDependentReturn('relationship', 'A stepchild requires a prior marriage in this quote.')
        if death_year is not None or could_file_joint is not None:
            raise UnsupportedDependentReturn('death_year_facts', 'Death-year facts conflict with never married.')
    elif home.marital_history == 'widowed and unmarried':
        if type(death_year) is not int or not 1900 <= death_year <= home.tax_year or type(could_file_joint) is not bool:
            raise UnsupportedDependentReturn('death_year_facts', 'Enter the year of death and joint eligibility then.')
        if death_year == home.tax_year:
            raise UnsupportedDependentReturn('death_year_return', 'The spouse died during the requested tax year.')
    else:
        raise UnsupportedDependentReturn('marital_history', 'Use a never-married taxpayer or an unmarried survivor.')

    in_qss_window = death_year in (home.tax_year - 1, home.tax_year - 2)
    if status == 'QSS':
        if not in_qss_window:
            raise UnsupportedDependentReturn('qss_window', 'QSS applies in the two years after the year of death.')
        if could_file_joint is not True:
            raise UnsupportedDependentReturn('qss_joint_eligibility', 'QSS requires joint eligibility in the death year.')
        if home.days_main_home != 365:
            raise UnsupportedDependentReturn('qss_home_days', 'QSS requires a shared main home for the full calendar year.')
    else:
        if in_qss_window and could_file_joint is True and home.days_main_home == 365:
            raise UnsupportedDependentReturn('eligible_for_qss', 'The supplied facts qualify for QSS instead of HOH.')
        if home.days_main_home < 183:
            raise UnsupportedDependentReturn('home_days', 'HOH requires a shared main home for at least 183 days in 2026.')


def price_dependent_wages_2026(facts: DependentWageReturn) -> DependentIncomeTaxQuote:
    """Price an eligible one-child CA wage case within the published 2026 bands."""
    if facts.elected_status not in ('HOH', 'QSS'):
        raise UnsupportedDependentReturn('filing_election', 'Elect HOH or QSS for both jurisdictions.')
    _require_supported_home(facts.home, facts.elected_status)
    if (not isinstance(facts.wages, Decimal) or not facts.wages.is_finite()
            or not _MIN_WAGES <= facts.wages <= _MAX_WAGES):
        raise UnsupportedDependentReturn('income_range', 'Use taxable wages from $133,000 through $162,194.')
    if type(facts.taxpayer_age) is not int or not 25 <= facts.taxpayer_age <= 64:
        raise UnsupportedDependentReturn('taxpayer_age', 'Use a taxpayer aged 25 through 64 for tax purposes.')
    if type(facts.child_age) is not int or not 1 <= facts.child_age <= 16:
        raise UnsupportedDependentReturn('child_age', 'Use a dependent child aged 1 through 16 at year-end.')
    if facts.unadjusted_standard_deduction is not True:
        raise UnsupportedDependentReturn('deduction', 'Use the unadjusted standard deduction in both jurisdictions.')
    if facts.child_tax_credit_facts_confirmed is not True:
        raise UnsupportedDependentReturn('child_tax_credit', 'Confirm citizenship or residency and valid SSN eligibility.')
    if facts.full_year_qualifying_coverage is not True:
        raise UnsupportedDependentReturn('coverage', 'Confirm qualifying health coverage for taxpayer and child all year.')
    if facts.marketplace_credit_or_advance is not False:
        raise UnsupportedDependentReturn('marketplace', 'Cases involving a Marketplace credit or advance need separate pricing.')
    if facts.other_tax_items != ():
        raise UnsupportedDependentReturn('other_tax_items', 'Use taxable wages and the specified deductions and credits only.')

    band = _BANDS[facts.elected_status]
    federal_taxable = facts.wages - band.federal_deduction
    california_taxable = facts.wages - _CALIFORNIA_DEDUCTION
    return DependentIncomeTaxQuote(
        tax_year=facts.home.tax_year, filing_status=facts.elected_status,
        federal_taxable=federal_taxable,
        federal_regular=band.federal_base_tax + (federal_taxable - band.federal_floor) * band.federal_rate,
        federal_tentative_amt=max(Decimal(0), facts.wages - band.federal_amt_exemption) * Decimal('.26'),
        federal_child_credit=Decimal(2200),
        california_taxable=california_taxable,
        california_regular=band.california_base_tax + (california_taxable - band.california_floor) * band.california_rate,
        california_personal_exemption=Decimal(band.california_personal_credit),
        california_dependent_exemption=Decimal(491),
    )
