"""Price a current full-year Missouri resident candidate in the planning model.

Use the 2026 published chart and the workbook's named, nominally held 2027
chart forecast. The model applies the dated federal standard deduction to the
state estimate. The separate federal senior deduction changes federal tax only.

Missouri DOR: https://dor.mo.gov/forms/MO-1040ES_2026.pdf
Missouri instructions: https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf#page=7
Federal senior deduction: https://www.irs.gov/pub/irs-pdf/f1040s1a.pdf#page=3
"""

from dataclasses import dataclass, fields, replace
from decimal import Decimal
from math import isfinite

from state_policy import StatePolicy

from .cash_precision import decimal_sum
from .missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from .missouri_owner_handoff import MissouriIncomeByOwner, _allocate_missouri_owner_income
from .missouri_tax import MissouriOwner, MissouriTaxQuote, _estimate_owner_tax, _owner_tax
from .tax import TaxInputs, TaxResult, YearTax


MISSOURI_PLAN_CHART = MissouriBracketForecast(
    year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES, assumed_october_2025_cpi=Decimal('324.800'),
)
MISSOURI_OWNER_PREVIEW = StatePolicy(
    jurisdiction='MO', version='mo-2027-ordinary-owner-preview-v1', published_income_year=2026,
    published_sdi_year=None, income_source='https://dor.mo.gov/forms/MO-1040ES_2026.pdf', sdi_source='',
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriAtParFacts:
    """Confirm one year of owned ordinary income when brokerage sales carry no gain."""

    year: int
    owners: tuple[MissouriIncomeByOwner, ...]
    full_year_residents: bool
    standard_deduction: bool

    def __post_init__(self) -> None:
        """Admit the reviewed forecast year and retiree income under the standard deduction."""
        if type(self.year) is not int or self.year != MISSOURI_PLAN_CHART.year:
            raise ValueError('Use the reviewed 2027 Missouri estimate year for this preview.')
        if self.full_year_residents is not True or self.standard_deduction is not True:
            raise ValueError('Confirm full-year Missouri residence and the standard deduction.')
        if (not isinstance(self.owners, tuple) or len(self.owners) not in (1, 2)
                or any(not isinstance(owner, MissouriIncomeByOwner) for owner in self.owners)):
            raise ValueError('Supply confirmed Missouri ordinary income for each active owner.')
        for owner in self.owners:
            if (type(owner.age) is not int or not 0 <= owner.age < 65
                    or owner.federal_ordinary_before_social_security < 0
                    or any((owner.federal_qualified_dividends, owner.federal_net_capital_gain,
                            owner.gross_social_security, owner.qualified_public_pension, owner.qualified_private_pension,
                            owner.other_state_additions, owner.other_state_subtractions,
                            owner.social_security_disability, owner.blind))):
                raise ValueError('Confirm ordinary income without senior, pension or other Missouri adjustments.')

    def quote(self, year_tax: YearTax, income: TaxInputs) -> 'MissouriPlanTaxQuote':
        """Return the same Missouri quote for all at-cost proposals in the year."""
        if year_tax.tax_year != self.year:
            raise ValueError('The Missouri owner facts must match the active tax year.')
        confirmed = decimal_sum(*(Decimal(str(owner.federal_ordinary_before_social_security))
                                  for owner in self.owners))
        if confirmed != Decimal(str(income.ordinary_income)):
            raise ValueError('Missouri owner ordinary income must match the shared federal amount.')
        return quote_missouri_plan_tax(year_tax, income, self.owners)


@dataclass(frozen=True, slots=True)
class MissouriPlanTaxQuote:
    """Keep the matching federal result, owner records and Missouri calculation."""

    federal: TaxResult
    owners: tuple[MissouriOwner, ...]
    state: MissouriTaxQuote
    eligible_federal_tax: float
    premium_tax_credit: float
    enhanced_senior_deduction: float

    @property
    def total_tax(self) -> float:
        """Add state income tax to the annual federal income and payroll bill."""
        return self.federal.total_tax + self.state.total_tax


def _finite(amount: object) -> bool:
    """Accept finite numbers rather than boolean or formatted text."""
    return isinstance(amount, (int, float)) and not isinstance(amount, bool) and isfinite(amount)


def _forecast_chart_tax(taxable_income: float) -> float:
    """Use the reviewed forecast's inclusive bounds and rounded chart bases."""
    return float(MISSOURI_PLAN_CHART.tax_for_owner(Decimal(str(taxable_income))))


def _enhanced_senior_deduction(year: int, filing: str, agi: float, qualifying_count: int) -> float:
    """Apply the separate federal deduction using modeled AGI for Schedule 1-A MAGI."""
    if year > 2028 or not qualifying_count:
        return 0.0
    threshold = 150_000 if filing == 'MFJ' else 75_000
    return qualifying_count * max(0.0, 6_000 - .06 * max(0.0, agi - threshold))


def quote_missouri_plan_tax(
    year_tax: YearTax, income: TaxInputs, owners: tuple[MissouriIncomeByOwner, ...], *,
    traditional_draw: float = 0, conversion: float = 0, realized_gain: float = 0,
    marketplace: tuple[float, float, float] | None = None, enhanced_senior_owners: tuple[int, ...] = (),
) -> MissouriPlanTaxQuote:
    """Price classified Single or Joint owner facts at one funding candidate.

    Owners supply the signed federal capital line, dividends, gross benefits,
    and ordinary income including this candidate's actual withdrawals and
    conversions. Only amounts qualifying for the Missouri private pension
    subtraction belong in that field. The caller confirms any owner eligible
    for the federal enhanced senior deduction without recording an SSN.
    Marketplace inputs are actual premiums, benchmark premiums and the poverty
    guideline. The quote retains the premium credit separately from taxes.
    """
    if not isinstance(year_tax, YearTax) or year_tax.tax_year is None or year_tax.tax_year < 2026:
        raise ValueError('Missouri planning tax requires a dated federal schedule from 2026 onwards.')
    if year_tax.filing_status not in ('Single', 'MFJ'):
        raise ValueError('Missouri planning tax requires Single or Joint filing.')
    if year_tax._california is not None or year_tax._kansas_filers is not None or year_tax._sdi_rate is not None:
        raise ValueError('Missouri planning tax requires a federal-only schedule.')
    filing = year_tax.filing_status
    count = 2 if filing == 'MFJ' else 1
    if (not isinstance(owners, tuple) or len(owners) != count
            or any(not isinstance(owner, MissouriIncomeByOwner) for owner in owners)):
        raise ValueError(f'Missouri planning tax requires {count} owner income records in filer order.')
    if any(type(owner.age) is not int or owner.age < 0 for owner in owners):
        raise ValueError('Missouri owner ages must be whole years.')
    if any(owner.blind or owner.qualified_public_pension for owner in owners):
        raise ValueError('Missouri planning tax excludes blindness and public pension adjustments.')
    seniors = tuple(number for number, owner in enumerate(owners, 1) if owner.age >= 65)
    if len(seniors) != year_tax.senior_deduction_count:
        raise ValueError('The federal standard deduction must match the Missouri owner ages.')
    if (not isinstance(enhanced_senior_owners, tuple)
            or any(type(number) is not int or number not in seniors for number in enhanced_senior_owners)
            or tuple(sorted(set(enhanced_senior_owners))) != enhanced_senior_owners):
        raise ValueError('Confirm each eligible senior owner once in filer order.')
    if (not isinstance(income, TaxInputs) or any(not _finite(getattr(income, field.name)) for field in fields(TaxInputs))
            or income.sdi or income.opening_ca_loss):
        raise ValueError('Use finite federal income facts without other state payroll charges or losses.')
    if (any(not _finite(amount) for amount in (traditional_draw, conversion, realized_gain))
            or min(traditional_draw, conversion) < 0):
        raise ValueError('Use nonnegative distributions and conversions and a finite signed gain or loss.')
    if (marketplace is not None and (not isinstance(marketplace, tuple) or len(marketplace) != 3
            or any(not _finite(amount) or amount <= 0 for amount in marketplace))):
        raise ValueError('Supply positive Marketplace actual and benchmark premiums and poverty guideline.')

    federal = year_tax.evaluate(income, traditional_draw, conversion, realized_gain)
    enhanced = _enhanced_senior_deduction(year_tax.tax_year, filing, federal.agi, len(enhanced_senior_owners))
    if enhanced:
        # Form 6251 adds the separate senior deduction back before pricing AMT.
        regular_tax = replace(year_tax, federal_deduction=year_tax.federal_deduction + enhanced)
        federal = regular_tax.evaluate(income, traditional_draw, conversion, realized_gain)
    allocated = _allocate_missouri_owner_income(federal, income, owners)
    premium_tax_credit = 0.0 if marketplace is None else year_tax.premium_credit(federal.aca_magi, *marketplace)
    eligible = max(0.0, federal.federal_ordinary + federal.federal_gains + federal.amt - premium_tax_credit)
    chart = _owner_tax if year_tax.tax_year == 2026 else _forecast_chart_tax
    state = _estimate_owner_tax(allocated, eligible, (year_tax.federal_deduction, 0), chart)
    return MissouriPlanTaxQuote(federal, allocated, state, eligible, premium_tax_credit, enhanced)
