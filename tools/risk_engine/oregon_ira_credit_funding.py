"""Price retirement-income credits at each candidate in an at-cost IRA plan."""

from dataclasses import dataclass, replace

from .funding import FundingInputs
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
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
) -> OregonIraCreditFundingResult:
    """Find the first funded cent or exact endpoint, or the earliest best shortfall.

    The contract covers nonnegative ordinary income, at-cost brokerage cash
    and a known, fully taxable IRA owned by one adult. It excludes ACA,
    Social Security (including Tier 1), HSA, Roth and income adjustments.
    The credit reduces current Oregon liability only. Opening unpaid tax
    remains in the cash calculation.
    """
    if (not isinstance(pricer, OregonCandidatePricer) or not isinstance(cash, FundingInputs)
            or not isinstance(facts, OregonIraFundingFacts)):
        raise ValueError('Oregon IRA funding requires an annual pricer, funding inputs and explicit IRA owner facts.')
    primary_age, spouse_age = _validated_ages(pricer, facts)
    ordinary = _dollars(facts.nonpension_household_income, 'nonpension household income')
    if ordinary != _dollars(pricer.income.ordinary_income, 'ordinary income'):
        raise ValueError('The confirmed nonpension household income must match the annual ordinary income.')
    for label, values in (
        ('ACA coverage', (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl,
                          pricer.aca_actual, pricer.aca_benchmark, pricer.aca_fpl)),
        ('HSA cash or deductions', (cash.hsa_paid, pricer.income.hsa_contribution)),
        ('Roth withdrawals', (cash.roth_available,)),
        ('capital-loss carryover', (pricer.income.opening_federal_loss,)),
    ):
        if any(type(value) not in (int, float) or value != 0 for value in values):
            raise ValueError(f'Oregon IRA credit funding excludes {label}.')
    plan = _draw_plan(pricer, cash, cash.opening_brokerage_basis, False)
    basis_matches = (cash.opening_brokerage_basis is None or
                     _dollars(cash.opening_brokerage_basis, 'opening brokerage basis') == plan.brokerage)
    if _dollars(cash.basis_ratio, 'basis ratio') != 1 or not basis_matches:
        raise ValueError('Oregon IRA credit funding requires brokerage cash held at cost.')

    age_eligible = (primary_age >= _CREDIT_OWNER_AGE if facts.traditional_owner == 1 else
                    spouse_age is not None and spouse_age >= _CREDIT_OWNER_AGE)
    credit_loss_rate = _CREDIT_RATE if age_eligible and pricer.year <= _LAST_CREDIT_YEAR else 0.
    # With ordinary-only at-cost withdrawals, household income rises with the
    # IRA draw. The uncapped credit can decline at most nine cents per dollar.
    # Capping against Oregon tax can only raise the margin's minimum slope:
    # post-credit tax is max(0, pre-credit Oregon tax - uncapped credit).
    _validate_rates(pricer.federal_tax, False, credit_loss_rate=credit_loss_rate)

    def price(traditional: float, gain: float) -> tuple[OregonFundingTax, OregonRetirementIncomeCreditQuote]:
        """Apply the statutory credit exactly once to the actual distribution."""
        before = pricer.price(traditional_draw=traditional, conversion=0, realized_gain=gain)
        primary = OregonPensionOwner(age=primary_age, taxable_pension=traditional if facts.traditional_owner == 1 else 0.)
        spouse = None if spouse_age is None else OregonPensionOwner(
            age=spouse_age, taxable_pension=traditional if facts.traditional_owner == 2 else 0.,
        )
        credit = estimate_oregon_retirement_income_credit(
            pricer.year, pricer.filing_status, OregonRetirementIncomeCreditInputs(
                primary=primary, spouse=spouse, household_income=before.federal.agi,
                social_security_and_tier_one=0, income_tax_before_credit=before.oregon.income_tax,
            ),
        )
        tax = replace(before, oregon=replace(before.oregon, income_tax=credit.income_tax_after_credit))
        return tax, credit

    funding = _solve_quoted_funding(pricer, plan, lambda traditional, gain: price(traditional, gain)[0])
    _, retirement_credit = price(funding.traditional_draw, funding.realized_gain)
    return OregonIraCreditFundingResult(funding, retirement_credit)
