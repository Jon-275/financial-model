"""Opt-in annual employee payroll using accepted 401(k) and HSA receipts.

IRS Publication 15 and the qualified retirement plan contribution FAQ
define federal wage treatment. SSA supplies the per-earner OASDI cap.
California EDD DE 231EB and DE 231TP define SDI and PIT classifications.
All amounts are whole cents. Tax rounding is per earner and annual
category. The additional Medicare calculation is for a return rather
than employer withholding. Public workbook modes do not call this unit.
"""

from dataclasses import dataclass, replace
from enum import Enum
from typing import Literal

from contribution_policy import (
    HSAContributionQuote,
    HSAContributionRequest,
    WorkplaceContributionQuote,
    WorkplaceContributionRequest,
    quote_hsa,
    quote_married_hsas,
    quote_workplace,
)


SOCIAL_SECURITY_SOURCE = "https://www.ssa.gov/oact/cola/cbb.html"
FEDERAL_HSA_WAGES_SOURCE = "https://www.irs.gov/publications/p15"
FEDERAL_RETIREMENT_WAGES_SOURCE = (
    "https://www.irs.gov/retirement-plans/"
    "retirement-plan-faqs-regarding-contributions-are-retirement-plan-"
    "contributions-subject-to-withholding-for-fica-medicare-or-federal-income-tax"
)
ADDITIONAL_MEDICARE_SOURCE = "https://www.irs.gov/taxtopics/tc560"
CALIFORNIA_RATE_SOURCE = "https://edd.ca.gov/en/Payroll_Taxes/Rates_and_Withholding/"
CALIFORNIA_HSA_WAGES_SOURCE = "https://edd.ca.gov/siteassets/files/pdf_pub_ctr/de231eb.pdf#page=3"
CALIFORNIA_RETIREMENT_WAGES_SOURCE = "https://edd.ca.gov/siteassets/files/pdf_pub_ctr/de231tp.pdf#page=13"

_BASIS_POINTS = 10_000
_SOCIAL_SECURITY_BPS = 620
_MEDICARE_BPS = 145
_ADDITIONAL_MEDICARE_BPS = 90

FilingStatus = Literal["Single", "MFJ"]
_ADDITIONAL_MEDICARE_THRESHOLD_CENTS: dict[FilingStatus, int] = {
    "Single": 20_000_000,
    "MFJ": 25_000_000,
}


@dataclass(frozen=True, slots=True)
class PublishedPayrollYear:
    year: int
    social_security_wage_cap_cents: int
    california_sdi_bps: int


_PUBLISHED_PAYROLL = {
    2026: PublishedPayrollYear(2026, 18_450_000, 130),
    2027: PublishedPayrollYear(2027, 19_230_000, 140),
}


def published_payroll(year: int) -> PublishedPayrollYear:
    if type(year) is not int or year not in _PUBLISHED_PAYROLL:
        raise ValueError(f"No published employee payroll policy for {year!r}.")
    return _PUBLISHED_PAYROLL[year]


class CaliforniaMatchSDI(Enum):
    """Employer-confirmed SDI treatment of the accepted plan match."""

    EXCLUDED = "excluded"
    SUBJECT = "subject"


@dataclass(frozen=True, slots=True, kw_only=True)
class PayrollEarnerRequest:
    """One regular employee, covered by FICA and any selected California SDI.

    Gross cash wages are before the modeled elections, with employer-paid
    benefits supplied separately. The workplace request's available pay
    sets a plan-specific limit before this HSA election, apart from the
    gross wage limit. The HSA payroll capacity is eligible Section 125 pay.
    Employer HSA contributions and salary reductions belong to the employee
    who owns the HSA. Other payroll adjustments, cross-spouse employer HSA
    funding and unclassified 401(k) additions are outside scope.
    Supply an explicit year-end age when an annual ledger needs to bind an
    earner who has no workplace or HSA request.
    """

    gross_cash_wages_cents: int
    workplace: WorkplaceContributionRequest | None = None
    hsa: HSAContributionRequest | None = None
    california_match_sdi: CaliforniaMatchSDI | None = None
    age_at_year_end: int | None = None

    def __post_init__(self) -> None:
        gross = self.gross_cash_wages_cents
        if type(gross) is not int or gross < 0:
            raise ValueError("Gross cash wages must be nonnegative whole cents.")
        if self.california_match_sdi is not None and not isinstance(self.california_match_sdi, CaliforniaMatchSDI):
            raise ValueError("California employer match SDI treatment must be confirmed.")
        if self.age_at_year_end is not None and (type(self.age_at_year_end) is not int or self.age_at_year_end < 0):
            raise ValueError("Confirm the owner's year-end age in whole years.")
        workplace, hsa = self.workplace, self.hsa
        if workplace is not None:
            if workplace.available_pay_cents > gross:
                raise ValueError("Available workplace deferral pay cannot exceed gross cash wages.")
            if workplace.committed_additions_cents:
                raise ValueError("Classify other workplace additions before using them in payroll.")
        if hsa is not None and hsa.eligible_payroll_cents > gross:
            raise ValueError("Eligible HSA payroll cannot exceed gross cash wages.")
        age = self.confirmed_age_at_year_end
        if any(item is not None and item.age_at_year_end != age for item in (workplace, hsa)):
            raise ValueError("The contribution requests must use the same owner and year-end age.")

    @property
    def confirmed_age_at_year_end(self) -> int | None:
        """Preserve an explicit owner age or the agreed age on the contribution records."""
        if self.age_at_year_end is not None:
            return self.age_at_year_end
        if self.workplace is not None:
            return self.workplace.age_at_year_end
        return self.hsa.age_at_year_end if self.hsa is not None else None


@dataclass(frozen=True, slots=True)
class PayrollEarnerQuote:
    gross_cash_wages_cents: int
    federal_income_wages_cents: int
    federal_medicare_wages_cents: int
    federal_social_security_wages_cents: int
    social_security_cents: int
    medicare_cents: int
    california_pit_wages_cents: int | None
    california_sdi_wages_cents: int | None
    california_sdi_cents: int
    wage_cash_before_taxes_cents: int
    workplace: WorkplaceContributionQuote | None
    hsa: HSAContributionQuote | None
    age_at_year_end: int | None = None


@dataclass(frozen=True, slots=True)
class PayrollReturnQuote:
    year: int
    filing_status: FilingStatus
    primary: PayrollEarnerQuote
    spouse: PayrollEarnerQuote | None
    social_security_cents: int
    medicare_cents: int
    additional_medicare_cents: int
    california_sdi_cents: int
    net_cash_before_income_taxes_cents: int
    federal_direct_hsa_deduction_cents: int

    @property
    def federal_payroll_tax_cents(self) -> int:
        return self.social_security_cents + self.medicare_cents + self.additional_medicare_cents


def _tax_cents(wages: int, rate_bps: int) -> int:
    return (wages * rate_bps + _BASIS_POINTS // 2) // _BASIS_POINTS


def _quote_earner(
    schedule: PublishedPayrollYear,
    request: PayrollEarnerRequest,
    accepted_hsa: HSAContributionQuote | None,
    california: bool,
) -> PayrollEarnerQuote:
    gross = request.gross_cash_wages_cents
    hsa_payroll = accepted_hsa.payroll_cents if accepted_hsa else 0
    hsa_employer = accepted_hsa.employer_cents if accepted_hsa else 0
    workplace = None
    traditional = employee_deferrals = employer_match = 0
    if request.workplace:
        available = min(request.workplace.available_pay_cents, gross - hsa_payroll)
        workplace = quote_workplace(schedule.year, replace(request.workplace, available_pay_cents=available))
        traditional = workplace.employee_traditional_cents
        employee_deferrals = workplace.employee_pay_reduction_cents
        employer_match = workplace.employer_match_cents

    medicare_wages = gross - hsa_payroll
    social_security_wages = min(medicare_wages, schedule.social_security_wage_cap_cents)
    pit_wages = sdi_wages = None
    sdi = 0
    if california:
        if employer_match and request.california_match_sdi is None:
            raise ValueError("Confirm the employer workplace match's California SDI treatment.")
        pit_wages = gross - traditional + hsa_employer
        sdi_wages = gross + hsa_employer
        if request.california_match_sdi is CaliforniaMatchSDI.SUBJECT:
            sdi_wages += employer_match
        sdi = _tax_cents(sdi_wages, schedule.california_sdi_bps)
    return PayrollEarnerQuote(
        gross_cash_wages_cents=gross,
        federal_income_wages_cents=medicare_wages - traditional,
        federal_medicare_wages_cents=medicare_wages,
        federal_social_security_wages_cents=social_security_wages,
        social_security_cents=_tax_cents(social_security_wages, _SOCIAL_SECURITY_BPS),
        medicare_cents=_tax_cents(medicare_wages, _MEDICARE_BPS),
        california_pit_wages_cents=pit_wages,
        california_sdi_wages_cents=sdi_wages,
        california_sdi_cents=sdi,
        wage_cash_before_taxes_cents=gross - hsa_payroll - employee_deferrals,
        workplace=workplace,
        hsa=accepted_hsa,
        age_at_year_end=request.confirmed_age_at_year_end,
    )


def quote_payroll_return(
    year: int,
    filing_status: FilingStatus,
    primary: PayrollEarnerRequest,
    *,
    spouse: PayrollEarnerRequest | None = None,
    california: bool = False,
    primary_family_share_bps: int = 5_000,
) -> PayrollReturnQuote:
    """Price a Single or Joint tax return with dated federal and optional CA payroll.

    For Joint HSA calculations, supply both owners' eligibility facts even
    when only one contributes. Direct HSA is applied to household cash
    and federal AGI once. The receipt leaves that adjustment visible.
    A 2027 federal-only quote can retain a confirmed fixed employer deposit
    for the common year-end posting when no HSA or workplace Roth is modeled.
    """
    schedule = published_payroll(year)
    if filing_status not in ("Single", "MFJ"):
        raise ValueError("Choose Single or Married Filing Jointly for this payroll quote.")
    if (filing_status == "MFJ") != (spouse is not None):
        raise ValueError("A Joint quote requires both earners' facts. Use zero pay for a nonworking spouse.")
    if type(california) is not bool:
        raise ValueError("Confirm whether California SDI applies to these covered wages.")

    requests = (primary,) if spouse is None else (primary, spouse)
    workplaces = tuple(earner.workplace for earner in requests if earner.workplace is not None)
    if any(item.fixed_employer_traditional_cents is not None for item in workplaces):
        if (year != 2027 or california or any(earner.hsa is not None for earner in requests)
                or any(item.roth_requested_cents for item in workplaces)):
            raise ValueError("Confirmed fixed employer deposits require a verified annual posting.")

    primary_hsa = spouse_hsa = None
    if spouse is not None and (primary.hsa is not None or spouse.hsa is not None):
        if primary.hsa is None or spouse.hsa is None:
            raise ValueError("For a Joint HSA quote, supply both owners' HSA eligibility facts.")
        primary_hsa, spouse_hsa = quote_married_hsas(
            year, primary.hsa, spouse.hsa, primary_family_share_bps=primary_family_share_bps,
        )
    elif primary.hsa is not None:
        primary_hsa = quote_hsa(year, primary.hsa)

    first = _quote_earner(schedule, primary, primary_hsa, california)
    second = _quote_earner(schedule, spouse, spouse_hsa, california) if spouse is not None else None
    earners = (first,) if second is None else (first, second)
    social_security = sum(earner.social_security_cents for earner in earners)
    medicare = sum(earner.medicare_cents for earner in earners)
    medicare_wages = sum(earner.federal_medicare_wages_cents for earner in earners)
    threshold = _ADDITIONAL_MEDICARE_THRESHOLD_CENTS[filing_status]
    additional_medicare = _tax_cents(max(0, medicare_wages - threshold), _ADDITIONAL_MEDICARE_BPS)
    sdi = sum(earner.california_sdi_cents for earner in earners)
    available = sum(earner.wage_cash_before_taxes_cents for earner in earners)
    direct_hsa = sum(earner.hsa.direct_cents for earner in earners if earner.hsa is not None)
    employee_payroll = social_security + medicare + additional_medicare + sdi
    return PayrollReturnQuote(
        year=year,
        filing_status=filing_status,
        primary=first,
        spouse=second,
        social_security_cents=social_security,
        medicare_cents=medicare,
        additional_medicare_cents=additional_medicare,
        california_sdi_cents=sdi,
        net_cash_before_income_taxes_cents=available - employee_payroll - direct_hsa,
        federal_direct_hsa_deduction_cents=direct_hsa,
    )
