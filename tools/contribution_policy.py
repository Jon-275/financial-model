"""Dated contribution limits for a prospective annual plan.

Amounts are nonnegative integer cents. Rates are integer basis points.
A quote separates what goes into an account from what comes out of pay.
The workbook does not call this policy until the cash and tax inputs can
use those classified amounts consistently.
"""

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True, slots=True)
class ContributionLimits:
    year: int
    elective_deferral_cents: int
    annual_additions_cents: int
    match_compensation_cents: int
    standard_catch_up_cents: int
    age_60_to_63_catch_up_cents: int
    prior_pay_roth_threshold_cents: int
    hsa_self_only_cents: int
    hsa_family_cents: int
    retirement_source: str
    hsa_source: str

    def workplace_catch_up(self, age_at_year_end: int) -> int:
        if 60 <= age_at_year_end <= 63:
            return self.age_60_to_63_catch_up_cents
        return self.standard_catch_up_cents if age_at_year_end >= 50 else 0


_PUBLISHED_LIMITS = {
    2026: ContributionLimits(
        2026, 2_450_000, 7_200_000, 36_000_000, 800_000, 1_125_000, 15_000_000,
        440_000, 875_000, "https://www.irs.gov/pub/irs-drop/n-25-67.pdf",
        "https://www.irs.gov/pub/irs-drop/rp-25-19.pdf",
    ),
    2027: ContributionLimits(
        2027, 2_550_000, 7_500_000, 37_500_000, 850_000, 1_175_000, 15_500_000,
        450_000, 900_000, "https://www.irs.gov/pub/irs-drop/n-26-66.pdf",
        "https://www.irs.gov/pub/irs-drop/rp-26-24.pdf",
    ),
}

_BASIS_POINTS = 10_000
_MONTHS = 12
_HSA_CATCH_UP_CENTS = 100_000  # IRC section 223(b)(3).


def published_limits(year: int) -> ContributionLimits:
    """Require a published row. A later date needs a separate forecast policy."""
    if type(year) is not int or year not in _PUBLISHED_LIMITS:
        raise ValueError(f"No published contribution policy for {year!r}.")
    return _PUBLISHED_LIMITS[year]


def _nonnegative(name: str, value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer.")


def _basis_points(name: str, value: int) -> None:
    _nonnegative(name, value)
    if value > _BASIS_POINTS:
        raise ValueError(f"{name} must be at most 10,000 basis points.")


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkplaceContributionRequest:
    """One employee and one conventional 401(k) for a calendar year.

    Compensation is the amount eligible under the annual additions rules.
    Available pay can be lower after other payroll deductions. The optional
    wage base for matching covers only the pay the employer matches.
    Committed additions reserve capacity for noncatch-up amounts determined
    outside this quote. A confirmed fixed traditional employer deposit is
    a separate amount in nominal cents with no matching formula.
    A single-tier annual match uses accepted regular deferrals, with an
    explicit option to match catch-ups. The quote does not model per-pay-period
    matching without a true-up, multiple plans, or employer deduction limits.
    """

    age_at_year_end: int
    compensation_cents: int
    available_pay_cents: int
    traditional_requested_cents: int = 0
    roth_requested_cents: int = 0
    committed_additions_cents: int = 0
    plan_regular_limit_cents: int | None = None
    match_eligible_compensation_cents: int | None = None
    match_rate_bps: int = 0
    match_pay_share_bps: int = 0
    catch_up_permitted: bool = False
    roth_permitted: bool = False
    match_catch_up: bool = False
    prior_sponsor_fica_wages_cents: int | None = None
    fixed_employer_traditional_cents: int | None = None

    def __post_init__(self) -> None:
        _nonnegative("year-end age", self.age_at_year_end)
        _nonnegative("compensation", self.compensation_cents)
        _nonnegative("available pay", self.available_pay_cents)
        _nonnegative("requested traditional deferral", self.traditional_requested_cents)
        _nonnegative("requested Roth deferral", self.roth_requested_cents)
        _nonnegative("committed additions", self.committed_additions_cents)
        _nonnegative("matching rate", self.match_rate_bps)
        _basis_points("matched share of pay", self.match_pay_share_bps)
        for flag in (self.catch_up_permitted, self.roth_permitted, self.match_catch_up):
            if type(flag) is not bool:
                raise ValueError("401(k) feature flags must be confirmed as true or false.")
        for name, value in (
            ("plan regular deferral limit", self.plan_regular_limit_cents),
            ("eligible match compensation", self.match_eligible_compensation_cents),
            ("prior sponsor FICA wages", self.prior_sponsor_fica_wages_cents),
            ("fixed employer deposit", self.fixed_employer_traditional_cents),
        ):
            if value is not None:
                _nonnegative(name, value)
        if self.fixed_employer_traditional_cents is not None and (
            self.match_rate_bps or self.match_pay_share_bps
            or self.match_eligible_compensation_cents is not None or self.match_catch_up
        ):
            raise ValueError("A confirmed fixed employer deposit cannot be combined with rate-based matching.")
        if self.available_pay_cents > self.compensation_cents:
            raise ValueError("Available pay cannot exceed compensation.")
        if (
            self.match_eligible_compensation_cents is not None
            and self.match_eligible_compensation_cents > self.compensation_cents
        ):
            raise ValueError("Eligible match pay cannot exceed compensation.")
        if self.roth_requested_cents and not self.roth_permitted:
            raise ValueError("The plan must offer designated Roth deferrals.")


@dataclass(frozen=True, slots=True)
class WorkplaceContributionQuote:
    regular_traditional_cents: int
    regular_roth_cents: int
    catch_up_traditional_cents: int
    catch_up_roth_cents: int
    unaccepted_traditional_cents: int
    unaccepted_roth_cents: int
    employer_match_cents: int
    unaccepted_employer_match_cents: int
    committed_additions_cents: int
    fixed_employer_traditional_cents: int | None = None

    @property
    def employee_traditional_cents(self) -> int:
        return self.regular_traditional_cents + self.catch_up_traditional_cents

    @property
    def employee_roth_cents(self) -> int:
        return self.regular_roth_cents + self.catch_up_roth_cents

    @property
    def employee_pay_reduction_cents(self) -> int:
        return self.employee_traditional_cents + self.employee_roth_cents

    @property
    def annual_additions_cents(self) -> int:
        return (
            self.regular_traditional_cents + self.regular_roth_cents
            + self.employer_match_cents + self.committed_additions_cents
            + (self.fixed_employer_traditional_cents or 0)
        )


def quote_workplace(year: int, request: WorkplaceContributionRequest) -> WorkplaceContributionQuote:
    """Price one year, honoring fixed additions before voluntary deferrals.

    Apply traditional elections first for regular capacity. Use residual
    elections for catch-ups in the same order, skipping traditional amounts
    when only Roth catch-ups are available to this employee.
    """
    limits = published_limits(year)
    additions_limit = min(limits.annual_additions_cents, request.compensation_cents)
    additions_room = additions_limit - request.committed_additions_cents
    if additions_room < 0:
        raise ValueError("Committed additions exceed the annual additions ceiling.")
    fixed_employer = request.fixed_employer_traditional_cents or 0
    if fixed_employer > additions_room:
        raise ValueError("Confirmed fixed employer deposit exceeds the remaining annual additions ceiling.")
    additions_room -= fixed_employer

    regular_plan_limit = limits.elective_deferral_cents
    if request.plan_regular_limit_cents is not None:
        regular_plan_limit = min(regular_plan_limit, request.plan_regular_limit_cents)
    regular_room = min(regular_plan_limit, additions_room, request.available_pay_cents)
    traditional = min(request.traditional_requested_cents, regular_room)
    roth = min(request.roth_requested_cents, regular_room - traditional)
    traditional_left = request.traditional_requested_cents - traditional
    roth_left = request.roth_requested_cents - roth
    catch_up_room = 0
    if request.catch_up_permitted:
        catch_up_room = min(
            limits.workplace_catch_up(request.age_at_year_end),
            request.available_pay_cents - traditional - roth,
            traditional_left + roth_left,
        )

    catch_traditional = 0
    if catch_up_room and traditional_left:
        prior_wages = request.prior_sponsor_fica_wages_cents
        if prior_wages is None:
            raise ValueError("Confirm prior-year FICA wages with this employer to price a catch-up.")
        if prior_wages <= limits.prior_pay_roth_threshold_cents:
            catch_traditional = min(traditional_left, catch_up_room)
    catch_roth = min(roth_left, catch_up_room - catch_traditional)

    match_pay = request.match_eligible_compensation_cents
    if match_pay is None:
        match_pay = request.compensation_cents
    match_pay = min(match_pay, limits.match_compensation_cents)
    eligible_deferrals = traditional + roth
    if request.match_catch_up:
        eligible_deferrals += catch_traditional + catch_roth
    match_base = min(eligible_deferrals, match_pay * request.match_pay_share_bps // _BASIS_POINTS)
    requested_match = match_base * request.match_rate_bps // _BASIS_POINTS
    accepted_match = min(requested_match, additions_room - traditional - roth)
    return WorkplaceContributionQuote(
        regular_traditional_cents=traditional,
        regular_roth_cents=roth,
        catch_up_traditional_cents=catch_traditional,
        catch_up_roth_cents=catch_roth,
        unaccepted_traditional_cents=traditional_left - catch_traditional,
        unaccepted_roth_cents=roth_left - catch_roth,
        employer_match_cents=accepted_match,
        unaccepted_employer_match_cents=requested_match - accepted_match,
        committed_additions_cents=request.committed_additions_cents,
        fixed_employer_traditional_cents=request.fixed_employer_traditional_cents,
    )


class HSACoverage(Enum):
    SELF_ONLY = "self-only"
    FAMILY = "family"


@dataclass(frozen=True, slots=True, kw_only=True)
class HSAMonth:
    """Confirm facts for the first day of a month, including retroactive Medicare.

    Coverage is the confirmed HSA-qualified coverage tier. For a month with
    no qualifying coverage use None. The caller must resolve uncertain facts.
    """

    coverage: HSACoverage | None = None
    medicare: bool = False
    disqualifying_other_coverage: bool = False
    claimable_dependent: bool = False

    def __post_init__(self) -> None:
        if self.coverage is not None and not isinstance(self.coverage, HSACoverage):
            raise ValueError("HSA coverage must be a confirmed coverage tier or None.")
        for flag in (self.medicare, self.disqualifying_other_coverage, self.claimable_dependent):
            if type(flag) is not bool:
                raise ValueError("HSA eligibility flags must be confirmed as true or false.")

    @property
    def eligible_coverage(self) -> HSACoverage | None:
        if self.medicare or self.disqualifying_other_coverage or self.claimable_dependent:
            return None
        return self.coverage


@dataclass(frozen=True, slots=True, kw_only=True)
class HSAContributionRequest:
    """Prospective money by source for one owner and one calendar year.

    Payroll means the employee's Section 125 salary reduction, which counts
    as an employer contribution on Form 8889. Direct means a personal cash
    contribution. Employer funding is a separate employer-paid amount.
    """

    age_at_year_end: int
    months: tuple[HSAMonth, ...]
    employer_requested_cents: int = 0
    payroll_requested_cents: int = 0
    direct_requested_cents: int = 0
    eligible_payroll_cents: int = 0

    def __post_init__(self) -> None:
        _nonnegative("year-end age", self.age_at_year_end)
        _nonnegative("requested employer funding", self.employer_requested_cents)
        _nonnegative("requested cafeteria deduction", self.payroll_requested_cents)
        _nonnegative("requested direct contribution", self.direct_requested_cents)
        _nonnegative("eligible payroll", self.eligible_payroll_cents)
        if (
            not isinstance(self.months, tuple)
            or len(self.months) != _MONTHS
            or any(not isinstance(month, HSAMonth) for month in self.months)
        ):
            raise ValueError("Supply all 12 confirmed HSA eligibility months.")


@dataclass(frozen=True, slots=True)
class HSAContributionQuote:
    eligible_months: int
    base_limit_cents: int
    catch_up_limit_cents: int
    employer_cents: int
    payroll_cents: int
    direct_cents: int
    unaccepted_employer_cents: int
    unaccepted_payroll_cents: int
    unaccepted_direct_cents: int

    @property
    def form_8889_employer_cents(self) -> int:
        return self.employer_cents + self.payroll_cents

    @property
    def account_contribution_cents(self) -> int:
        return self.form_8889_employer_cents + self.direct_cents


def _price_hsa(
    limits: ContributionLimits,
    request: HSAContributionRequest,
    personal_coverage: tuple[HSACoverage | None, ...],
    shared_base_numerator: int,
) -> HSAContributionQuote:
    """Keep personal, shared, and catch-up fractions until the annual limit."""
    monthly_numerator = (
        personal_coverage.count(HSACoverage.SELF_ONLY) * limits.hsa_self_only_cents
        + personal_coverage.count(HSACoverage.FAMILY) * limits.hsa_family_cents
    )
    denominator = _MONTHS * _BASIS_POINTS
    base_numerator = monthly_numerator * _BASIS_POINTS + shared_base_numerator
    base_cents = base_numerator // denominator
    eligible_months = sum(month.eligible_coverage is not None for month in request.months)
    catch_up_numerator = 0
    if request.age_at_year_end >= 55:
        catch_up_numerator = eligible_months * _HSA_CATCH_UP_CENTS * _BASIS_POINTS

    remaining = (base_numerator + catch_up_numerator) // denominator
    catch_up_cents = remaining - base_cents
    employer = min(request.employer_requested_cents, remaining)
    remaining -= employer
    payroll = min(request.payroll_requested_cents, request.eligible_payroll_cents, remaining)
    direct = min(request.direct_requested_cents, remaining - payroll)
    return HSAContributionQuote(
        eligible_months=eligible_months,
        base_limit_cents=base_cents,
        catch_up_limit_cents=catch_up_cents,
        employer_cents=employer,
        payroll_cents=payroll,
        direct_cents=direct,
        unaccepted_employer_cents=request.employer_requested_cents - employer,
        unaccepted_payroll_cents=request.payroll_requested_cents - payroll,
        unaccepted_direct_cents=request.direct_requested_cents - direct,
    )


def quote_hsa(year: int, owner: HSAContributionRequest) -> HSAContributionQuote:
    """Use monthly eligibility and leave last-month-rule elections outside this quote."""
    limits = published_limits(year)
    coverage = tuple(month.eligible_coverage for month in owner.months)
    return _price_hsa(limits, owner, coverage, 0)


def quote_married_hsas(
    year: int,
    primary: HSAContributionRequest,
    spouse: HSAContributionRequest,
    *,
    primary_family_share_bps: int = 5_000,
) -> tuple[HSAContributionQuote, HSAContributionQuote]:
    """Share one family limit for months where both spouses qualify.

    When both qualify and either has family coverage, both use the family
    pool for that month. Otherwise each uses their own eligible coverage.
    Both owners keep their own age-55 catch-up. Allocate the family pool
    only after prorating. Floor each annual cap to whole cents.
    """
    limits = published_limits(year)
    _basis_points("primary spouse's shared family allocation", primary_family_share_bps)
    primary_coverage = tuple(month.eligible_coverage for month in primary.months)
    spouse_coverage = tuple(month.eligible_coverage for month in spouse.months)
    shared = tuple(
        first is not None and second is not None and HSACoverage.FAMILY in (first, second)
        for first, second in zip(primary_coverage, spouse_coverage, strict=True)
    )
    family_base = sum(shared) * limits.hsa_family_cents
    first_share = family_base * primary_family_share_bps
    spouse_share = family_base * (_BASIS_POINTS - primary_family_share_bps)
    return (
        _price_hsa(limits, primary, _exclude_shared_months(primary_coverage, shared), first_share),
        _price_hsa(limits, spouse, _exclude_shared_months(spouse_coverage, shared), spouse_share),
    )


def _exclude_shared_months(
    coverage: tuple[HSACoverage | None, ...], shared: tuple[bool, ...],
) -> tuple[HSACoverage | None, ...]:
    return tuple(None if pooled else month for month, pooled in zip(coverage, shared, strict=True))
