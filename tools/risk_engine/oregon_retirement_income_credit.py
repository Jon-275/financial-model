"""Price the Oregon full-year retirement-income credit from attributed annual facts."""

from dataclasses import dataclass

from .oregon_tax import _age, _amount


# ORS 316.157(1), (2)(a), (2)(d)-(f), as amended by 2026 Oregon Laws chapter 142, section 40.
# https://apps.oregonlegislature.gov/liz/2026R1/Downloads/MeasureDocument/SB1507/Enrolled#page=21
# The note following ORS 316.157 sets the enacted expiration after tax year 2031.
# https://www.oregonlegislature.gov/bills_laws/ors/ors316.html
_FIRST_REVIEWED_YEAR = 2026
_LAST_CREDIT_YEAR = 2031
_CREDIT_OWNER_AGE = 62
_CREDIT_RATE = .09


def _income_and_pension_limits(joint: bool) -> tuple[int, int]:
    """Return the nominal phaseout base and pension cap for the filing profile."""
    return (30_000, 15_000) if joint else (15_000, 7_500)


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonPensionOwner:
    """Supply the owner’s age at year end and taxable Oregon pension receipts.

    Identify qualifying plan distributions under ORS 316.157(2)(e). Deduct
    any Oregon-subtracted federal pension amount before entering the receipts.
    """

    age: int
    taxable_pension: float


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonRetirementIncomeCreditInputs:
    """Carry the adjusted household and owner facts for a full-year state return.

    Household income applies the ORS 316.157 modifications and excludes the
    Social Security and Tier 1 Railroad Retirement Board amounts. Supply the
    household’s gross Social Security and Tier 1 benefits separately, including
    benefits of an adult who does not qualify for this credit.
    """

    primary: OregonPensionOwner
    household_income: float
    social_security_and_tier_one: float
    income_tax_before_credit: float
    spouse: OregonPensionOwner | None = None


@dataclass(frozen=True, slots=True)
class OregonRetirementIncomeCreditQuote:
    """Show the annual qualification and tax amounts as unrounded dollars."""

    year: int
    eligible_pension: float
    net_pension: float
    credit: float
    income_tax_after_credit: float


def estimate_oregon_retirement_income_credit(
    year: int, filing_status: str, inputs: OregonRetirementIncomeCreditInputs,
) -> OregonRetirementIncomeCreditQuote:
    """Apply the enacted nominal limits and cap the credit at available tax."""
    if type(year) is not int or year < _FIRST_REVIEWED_YEAR:
        raise ValueError('The reviewed Oregon retirement-income credit starts in tax year 2026.')
    if filing_status not in ('Single', 'MFJ') or not isinstance(inputs, OregonRetirementIncomeCreditInputs):
        raise ValueError('The Oregon retirement-income credit needs a full-year Single or MFJ household.')
    joint = filing_status == 'MFJ'
    if joint != (inputs.spouse is not None):
        raise ValueError('Supply exactly the pension owners for the selected Oregon filing status.')

    owners = (inputs.primary, inputs.spouse) if joint else (inputs.primary,)
    eligible_pension = 0.0
    for owner in owners:
        if not isinstance(owner, OregonPensionOwner):
            raise ValueError('Supply the age and taxable pension amount for each Oregon owner.')
        age = _age(owner.age, 'pension owner age')
        pension = _amount(owner.taxable_pension, 'owner’s taxable pension')
        if age >= _CREDIT_OWNER_AGE:
            eligible_pension += pension
    eligible_pension = _amount(eligible_pension, 'eligible household pension')
    household = _amount(inputs.household_income, 'adjusted household income', allow_negative=True)
    benefits = _amount(inputs.social_security_and_tier_one, 'household Social Security and Tier 1 RRB benefits')
    available_tax = _amount(inputs.income_tax_before_credit, 'income tax before retirement credit')

    income_base, pension_limit = _income_and_pension_limits(joint)
    if year > _LAST_CREDIT_YEAR:
        return OregonRetirementIncomeCreditQuote(year, eligible_pension, 0., 0., available_tax)
    limit = max(0., pension_limit - benefits - max(0., household - income_base))
    net_pension = min(eligible_pension, limit)
    credit = min(available_tax, net_pension * _CREDIT_RATE)
    return OregonRetirementIncomeCreditQuote(year, eligible_pension, net_pension, credit, available_tax - credit)
