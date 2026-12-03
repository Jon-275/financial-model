"""Price retirement-income credits at each candidate in an at-cost IRA plan."""

from dataclasses import dataclass, replace
from fractions import Fraction

from .funding import FundingInputs
from .oregon_funding import OregonCandidatePricer, OregonFundingTax, quote_oregon_candidate
from .oregon_guarded_search import _MAX_DOLLARS
from .oregon_marketplace import OregonMarketplaceCoverage, _credit_at_exact_income
from .oregon_retirement_income_credit import (
    OregonPensionOwner, OregonRetirementIncomeCreditInputs, OregonRetirementIncomeCreditQuote,
    _CREDIT_OWNER_AGE, _CREDIT_RATE, _LAST_CREDIT_YEAR, estimate_oregon_retirement_income_credit,
)
from .oregon_signed_funding import OregonSignedFundingResult, _dollars, _draw_plan, _solve_quoted_funding, _validate_rates
from .oregon_tax import _age


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonIraFundingFacts:
    """Identify a fully taxable qualifying IRA and known household income.

    Confirm all traditional distributions are from the selected adult’s
    qualifying IRA and taxable in Oregon. Use December 31 ages, including
    the spouse for Joint. Report fully taxable ordinary household income
    before the IRA draw, with no other pension or statutory adjustment.
    """

    traditional_owner: int
    primary_year_end_age: int
    nonpension_household_income: float
    spouse_year_end_age: int | None = None


@dataclass(frozen=True, slots=True)
class OregonIraCreditFundingResult:
    """Report the exact selected funding result and applied retirement credit."""

    funding: OregonSignedFundingResult
    retirement_credit: OregonRetirementIncomeCreditQuote


def _validated_ages(pricer: OregonCandidatePricer, facts: OregonIraFundingFacts) -> tuple[int, int | None]:
    """Match the owner and reconcile year-end ages with the annual tax data."""
    joint = pricer.filing_status == 'MFJ'
    if type(facts.traditional_owner) is not int or facts.traditional_owner not in ((1, 2) if joint else (1,)):
        raise ValueError('Oregon IRA funding requires an eligible traditional account owner for the filing profile.')
    primary = _age(facts.primary_year_end_age, 'primary year-end age')
    if joint != (facts.spouse_year_end_age is not None):
        raise ValueError('Supply a spouse year-end age only for Oregon Joint IRA funding.')
    spouse = _age(facts.spouse_year_end_age, 'spouse year-end age') if joint else None
    annual_spouse_age = pricer.spouse_age
    if (pricer.primary_age - primary not in (0, 1)
            or spouse is not None and (annual_spouse_age is None or annual_spouse_age - spouse not in (0, 1))):
        raise ValueError('The pension owner year-end age must agree with the annual Oregon tax ages.')
    return primary, spouse


def solve_oregon_ira_credit_funding(
    pricer: OregonCandidatePricer, cash: FundingInputs, facts: OregonIraFundingFacts,
    *, marketplace_coverage: OregonMarketplaceCoverage | None = None, first_year_inflation: float | None = None,
    exact_traditional_capacity: Fraction | None = None,
) -> OregonIraCreditFundingResult:
    """Find the first funded cent or exact endpoint, or the earliest best shortfall.

    The contract covers nonnegative ordinary income, at-cost brokerage cash
    and a known, fully taxable IRA owned by one adult. Supply confirmed
    full-year coverage and matching actual covered and benchmark premiums
    for the published 2027 or projected 2028 Marketplace rules. The 2028
    guideline needs the prior year's inflation. Include incurred premiums
    in required spending. Social Security (including Tier 1), HSA, Roth
    and income adjustments are excluded.
    The credit reduces current Oregon liability only. Opening unpaid tax
    remains in the cash calculation. An exact IRA capacity may accompany
    its numeric quote value for a taxable-first path without mandatory or
    preferred draws. The search preserves the exact terminal balance.
    """
    if (not isinstance(pricer, OregonCandidatePricer) or not isinstance(cash, FundingInputs)
            or not isinstance(facts, OregonIraFundingFacts)):
        raise ValueError('Oregon IRA funding requires an annual pricer, funding inputs and explicit IRA owner facts.')
    primary_age, spouse_age = _validated_ages(pricer, facts)
    ordinary = _dollars(facts.nonpension_household_income, 'nonpension household income')
    if ordinary != _dollars(pricer.income.ordinary_income, 'ordinary income'):
        raise ValueError('The confirmed nonpension household income must match the annual ordinary income.')
    covered = marketplace_coverage is not None
    if not covered and first_year_inflation is not None:
        raise ValueError('Supply prior-year inflation only for dated Oregon Marketplace coverage.')
    if covered and not isinstance(marketplace_coverage, OregonMarketplaceCoverage):
        raise ValueError('Confirm dated Oregon Marketplace coverage before pricing the IRA draw.')
    if not covered and any(type(value) not in (int, float) or value != 0 for value in (
        cash.aca_actual, cash.aca_benchmark, cash.aca_fpl, pricer.aca_actual, pricer.aca_benchmark, pricer.aca_fpl,
    )):
        raise ValueError('Oregon IRA credit funding excludes ACA coverage without confirmed enrollment.')
    for label, values in (
        ('HSA cash or deductions', (cash.hsa_paid, pricer.income.hsa_contribution)),
        ('Roth withdrawals', (cash.roth_available,)),
        ('capital-loss carryover', (pricer.income.opening_federal_loss,)),
    ):
        if any(type(value) not in (int, float) or value != 0 for value in values):
            raise ValueError(f'Oregon IRA credit funding excludes {label}.')
    plan = _draw_plan(pricer, cash, cash.opening_brokerage_basis, covered)
    if exact_traditional_capacity is not None:
        # The ordinary quote still prices floats, while the search must use
        # the actual amount available at its fractional terminal endpoint.
        if (not isinstance(exact_traditional_capacity,Fraction)
                or not 0 <= exact_traditional_capacity <= _MAX_DOLLARS
                or float(exact_traditional_capacity) != cash.traditional_available
                or cash.opening_traditional != cash.traditional_available
                or cash.order != 1 or plan.mandatory or plan.preferred
                or ordinary+plan.brokerage+exact_traditional_capacity > _MAX_DOLLARS):
            raise ValueError('The exact Oregon IRA capacity must match the guarded taxable-first opening.')
        plan = replace(plan,traditional=exact_traditional_capacity)
    basis_matches = (cash.opening_brokerage_basis is None or
                     _dollars(cash.opening_brokerage_basis, 'opening brokerage basis') == plan.brokerage)
    if _dollars(cash.basis_ratio, 'basis ratio') != 1 or not basis_matches:
        raise ValueError('Oregon IRA credit funding requires brokerage cash held at cost.')
    guideline = None if marketplace_coverage is None else marketplace_coverage.bind_exact_guideline(
        pricer.federal_tax, primary_age=pricer.primary_age, spouse_age=pricer.spouse_age,
        cached_guideline=pricer.aca_fpl, first_year_inflation=first_year_inflation,
    )
    actual = _dollars(cash.aca_actual, 'ACA eligible premiums')
    benchmark = _dollars(cash.aca_benchmark, 'ACA benchmark premium')

    age_eligible = (primary_age >= _CREDIT_OWNER_AGE if facts.traditional_owner == 1 else
                    spouse_age is not None and spouse_age >= _CREDIT_OWNER_AGE)
    credit_loss_rate = _CREDIT_RATE if age_eligible and pricer.year <= _LAST_CREDIT_YEAR else 0.
    # With ordinary-only at-cost withdrawals, household income rises with the
    # IRA draw. The uncapped credit can decline at most nine cents per dollar.
    # Capping against Oregon tax can only raise the margin's minimum slope:
    # post-credit tax is max(0, pre-credit Oregon tax - uncapped credit).
    # The Marketplace path has no gains, investment income or NIIT, so its
    # federal bound only needs regular ordinary and tentative AMT tax.
    _validate_rates(pricer.federal_tax, covered, credit_loss_rate=credit_loss_rate, ordinary_only=covered)

    def price(traditional: Fraction) -> tuple[OregonFundingTax, OregonRetirementIncomeCreditQuote]:
        """Apply the statutory credit exactly once to the actual distribution."""
        distribution = float(traditional)
        if guideline is None:
            before = pricer.price(traditional_draw=distribution, conversion=0, realized_gain=0)
            household_income = before.federal.agi
        else:
            # Confirmed ordinary cash and the fully taxable IRA draw are all
            # MAGI. Compute the inclusive eligibility tests before float tax.
            magi = ordinary + traditional
            household_income = float(magi)
            federal = replace(pricer.federal_tax.evaluate(pricer.income, distribution, 0, 0),
                              agi=household_income, aca_magi=household_income)
            before = quote_oregon_candidate(
                pricer.year, pricer.filing_status, federal,
                allowable_aca_credit=_credit_at_exact_income(magi, guideline, actual, benchmark),
                primary_age=pricer.primary_age, spouse_age=pricer.spouse_age,
                federal_payroll_tax=pricer.income.payroll_tax, income_forecast=pricer.income_forecast,
            )
        primary = OregonPensionOwner(age=primary_age, taxable_pension=distribution if facts.traditional_owner == 1 else 0.)
        spouse = None if spouse_age is None else OregonPensionOwner(
            age=spouse_age, taxable_pension=distribution if facts.traditional_owner == 2 else 0.,
        )
        credit = estimate_oregon_retirement_income_credit(
            pricer.year, pricer.filing_status, OregonRetirementIncomeCreditInputs(
                primary=primary, spouse=spouse, household_income=household_income,
                social_security_and_tier_one=0, income_tax_before_credit=before.oregon.income_tax,
            ),
        )
        tax = replace(before, oregon=replace(before.oregon, income_tax=credit.income_tax_after_credit))
        return tax, credit

    def funding_price(traditional: Fraction, _gain: Fraction) -> OregonFundingTax:
        """Adapt the at-cost quote to the shared funding search."""
        return price(traditional)[0]

    funding, traditional = _solve_quoted_funding(pricer, plan, funding_price, exact_ordinary_fpl=guideline)
    _, retirement_credit = price(traditional)
    return OregonIraCreditFundingResult(funding, retirement_credit)
