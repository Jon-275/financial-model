"""Quote the 2026 Missouri full-year standard-deduction cases.

Sources:
    2026 estimate and bracket chart: https://dor.mo.gov/forms/MO-1040ES_2026.pdf
    Married combined return: https://revisor.mo.gov/main/OneSection.aspx?section=143.031
    Modified AGI: https://revisor.mo.gov/main/OneSection.aspx?section=143.121
    Net capital gain examples: https://dor.mo.gov/faq/taxation/individual/capital-gains-subtraction.html
    Federal tax deduction: https://revisor.mo.gov/main/OneSection.aspx?section=143.171
    Pension and Social Security: https://dor.mo.gov/faq/taxation/individual/pension.html
    Form MO-1040 and MO-A allocation: https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf
"""

from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import isfinite
from typing import overload

from .cash_precision import decimal_product, decimal_sum


_UPPER_TAX_BOUNDS = (1_348, 2_696, 4_044, 5_392, 6_740, 8_088, 9_436)
_BASE_TAX = (0, 0, 27, 61, 101, 148, 202, 263)
_TAX_RATES = (0, .02, .025, .03, .035, .04, .045, .047)
_FEDERAL_DEDUCTION_BOUNDS = (25_000, 50_000, 100_000, 125_000)
_FEDERAL_DEDUCTION_RATES = (.35, .25, .15, .05, 0)
_PRIVATE_PENSION_CAP = 6_000
_PRIVATE_PENSION_SINGLE_LIMIT = 25_000
_PRIVATE_PENSION_COMBINED_LIMIT = 32_000


@dataclass(frozen=True, slots=True)
class MissouriOwner:
    """Form MO-A facts for one owner, using income already allocated federally.

    Signed owner capital amounts must sum to federal Form 1040 line 7a after
    netting gains, losses and carryovers.
    """

    age: int
    federal_agi: float
    federal_net_capital_gain: float = 0
    federal_taxable_social_security: float = 0
    qualified_public_pension: float = 0
    qualified_private_pension: float = 0
    other_state_additions: float = 0
    other_state_subtractions: float = 0
    social_security_disability: bool = False
    blind: bool = False

    def __post_init__(self) -> None:
        """Reject missing or invalid owner facts before computing household AGI."""
        if type(self.age) is not int or self.age < 0:
            raise ValueError('Missouri requires an age in whole years for each filer.')
        if type(self.social_security_disability) is not bool or type(self.blind) is not bool:
            raise ValueError('Missouri eligibility fields must be true or false.')
        for value in (self.federal_agi, self.federal_net_capital_gain):
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError('Missouri requires finite allocated federal income.')
        for value in (self.federal_taxable_social_security, self.qualified_public_pension,
                      self.qualified_private_pension, self.other_state_additions, self.other_state_subtractions):
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError('Missouri income adjustments must be finite nonnegative amounts.')


@dataclass(frozen=True, slots=True)
class MissouriTaxQuote:
    """Reconciliation fields and income tax before return-level dollar rounding."""

    owner_adjusted_gross_income: tuple[float, ...]
    owner_taxable_income: tuple[float, ...]
    owner_tax: tuple[float, ...]
    capital_gain_subtraction: float
    social_security_subtraction: float
    public_pension_subtraction: float
    private_pension_subtraction: float
    federal_tax_deduction: float
    standard_deduction: float

    @property
    def total_tax(self) -> float:
        """Add the taxes calculated for each owner."""
        return sum(self.owner_tax)


def _owner_federal_agi(owners: tuple[MissouriOwner, ...]) -> tuple[float, ...]:
    """Follow the return’s zero floor and combined-return loss allocation."""
    combined = sum(owner.federal_agi for owner in owners)
    if combined <= 0:
        return (0.0,) * len(owners)
    return tuple(min(combined, max(0, owner.federal_agi)) for owner in owners)


def _primary_income_percent(agi: tuple[float | Decimal, ...]) -> int:
    """Round the primary owner's share exactly as prescribed for a combined return."""
    owner_agi, spouse_agi = (Fraction(Decimal(str(amount))) for amount in agi)
    combined = owner_agi + spouse_agi
    if combined == 0:
        return 0
    percent = 100 * owner_agi / combined
    rounded = (2 * percent.numerator + percent.denominator) // (2 * percent.denominator)
    return min(100, max(0, rounded))


@overload
def _state_taxable_income(agi: tuple[float, ...], taxable_income: float) -> tuple[float, ...]: ...


@overload
def _state_taxable_income(agi: tuple[Decimal, ...], taxable_income: Decimal) -> tuple[Decimal, ...]: ...


def _state_taxable_income(
    agi: tuple[float | Decimal, ...], taxable_income: float | Decimal,
) -> tuple[float | Decimal, ...]:
    """Apply the return’s whole-percent shares and preserve their sum."""
    if len(agi) == 1:
        return (taxable_income,)
    if taxable_income == 0:
        return (taxable_income, taxable_income)
    primary_percent = _primary_income_percent(agi)
    if isinstance(taxable_income, Decimal):
        primary = decimal_product(taxable_income, Decimal(f'{primary_percent}e-2'))
        return primary, decimal_sum(taxable_income, primary.copy_negate())
    if primary_percent == 100:
        return (taxable_income, 0.0)
    if primary_percent == 0:
        return (0.0, taxable_income)
    primary = taxable_income * primary_percent / 100
    return primary, taxable_income - primary


@overload
def _federal_tax_deduction(household_agi: float, eligible_federal_tax: float, combined: bool) -> float: ...


@overload
def _federal_tax_deduction(household_agi: Decimal, eligible_federal_tax: Decimal, combined: bool) -> Decimal: ...


def _federal_tax_deduction(
    household_agi: float | Decimal, eligible_federal_tax: float | Decimal, combined: bool,
) -> float | Decimal:
    """Use one sourced rate and cap for the scalar and exact quote."""
    band = bisect_left(_FEDERAL_DEDUCTION_BOUNDS, household_agi)
    rate, cap = _federal_deduction_parameters(band, combined)
    if isinstance(eligible_federal_tax, Decimal):
        return min(Decimal(cap), decimal_product(eligible_federal_tax, Decimal(str(rate))))
    return min(cap, eligible_federal_tax * rate)


def _federal_deduction_parameters(band: int, combined: bool) -> tuple[float, int]:
    """Return the same deduction limits for a point quote or an income interval."""
    return _FEDERAL_DEDUCTION_RATES[band], 10_000 if combined else 5_000


def _owner_tax(taxable_income: float) -> float:
    """Price an owner’s taxable amount using the inclusive bracket ceilings."""
    band = bisect_left(_UPPER_TAX_BOUNDS, taxable_income)
    lower = _UPPER_TAX_BOUNDS[band - 1] if band else 0
    return _BASE_TAX[band] + _TAX_RATES[band] * (taxable_income - lower)


def estimate_missouri_tax(
    year: int, filing: str, owner: MissouriOwner, eligible_federal_tax: float, spouse: MissouriOwner | None = None,
) -> MissouriTaxQuote:
    """Apply the sourced resident rules to already classified owner income.

    Eligible federal tax is the Missouri return calculation after applicable
    adjustments. W-2 withholding and federal payroll taxes are outside that
    input. The estimate uses unrounded dollar amounts through the deduction
    and rate thresholds. It covers the standard deduction and listed adjustments.
    """
    if type(year) is not int or year != 2026:
        raise ValueError('The Missouri estimate has a verified annual bracket chart for 2026.')
    owners = _validated_owners(filing, owner, spouse, eligible_federal_tax)
    deduction = (32_200, 1_650) if filing == 'MFJ' else (16_100, 2_050)
    return _estimate_owner_tax(owners, eligible_federal_tax, deduction, _owner_tax)


def _validated_owners(
    filing: str, owner: MissouriOwner, spouse: MissouriOwner | None, eligible_federal_tax: float,
) -> tuple[MissouriOwner, ...]:
    """Validate the filing status, classified owner records and federal tax fact."""
    if filing not in ('Single', 'MFJ'):
        raise ValueError('Choose Single or married filing jointly for the Missouri estimate.')
    if not isinstance(owner, MissouriOwner) or (filing == 'MFJ' and not isinstance(spouse, MissouriOwner)):
        raise ValueError('Enter each filer’s Missouri income and eligibility facts.')
    if filing == 'Single' and spouse is not None:
        raise ValueError('A Single estimate uses one owner.')
    if type(eligible_federal_tax) not in (int, float) or not isfinite(eligible_federal_tax) or eligible_federal_tax < 0:
        raise ValueError('Eligible federal tax must be a finite nonnegative amount.')
    return (owner, spouse) if spouse is not None else (owner,)


def _estimate_owner_tax(
    owners: tuple[MissouriOwner, ...], eligible_federal_tax: float,
    standard_deduction: tuple[float, float], owner_tax: Callable[[float], float],
) -> MissouriTaxQuote:
    """Apply common resident adjustments with the supplied deduction and brackets."""
    combined = len(owners) == 2
    federal_gains = tuple(person.federal_net_capital_gain for person in owners)
    positive_gain = sum(max(0, value) for value in federal_gains)
    gain_subtraction = max(0, sum(federal_gains))
    gain_share = gain_subtraction / positive_gain if positive_gain else 0.0
    agi = tuple(federal + person.other_state_additions - person.other_state_subtractions - max(0, gain) * gain_share
                for federal, person, gain in zip(_owner_federal_agi(owners), owners, federal_gains, strict=True))
    household_agi = sum(agi)
    social = tuple(person.federal_taxable_social_security if person.age >= 62 or person.social_security_disability
                   else 0 for person in owners)
    public = sum(max(0, min(48_967, person.qualified_public_pension) - exempt_social)
                 for person, exempt_social in zip(owners, social, strict=True))
    private_limit = _PRIVATE_PENSION_COMBINED_LIMIT if combined else _PRIVATE_PENSION_SINGLE_LIMIT
    private_phaseout = max(0, household_agi - sum(person.federal_taxable_social_security for person in owners)
                           - private_limit)
    private = max(0, sum(min(_PRIVATE_PENSION_CAP, person.qualified_private_pension) for person in owners) - private_phaseout)
    federal_deduction = _federal_tax_deduction(household_agi, eligible_federal_tax, combined)
    senior_or_blind = sum(int(person.age >= 65) + int(person.blind) for person in owners)
    base, additional = standard_deduction
    standard = base + senior_or_blind * additional
    taxable = max(0, household_agi - sum(social) - public - private - federal_deduction - standard)
    owner_taxable = _state_taxable_income(agi, taxable)
    return MissouriTaxQuote(
        owner_adjusted_gross_income=agi, owner_taxable_income=owner_taxable,
        owner_tax=tuple(owner_tax(amount) for amount in owner_taxable),
        capital_gain_subtraction=gain_subtraction, social_security_subtraction=sum(social),
        public_pension_subtraction=public, private_pension_subtraction=private,
        federal_tax_deduction=federal_deduction, standard_deduction=standard,
    )
