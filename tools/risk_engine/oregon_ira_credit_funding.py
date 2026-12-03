"""Price retirement-income credits at each candidate in an at-cost IRA plan."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from sys import float_info

from .funding import FundingInputs
from .oregon_funding import OregonCandidatePricer, OregonFundingTax, quote_oregon_candidate
from .oregon_guarded_search import _MAX_DOLLARS
from .oregon_marketplace import OregonMarketplaceCoverage, _PUBLISHED_GUIDELINE, _credit_at_exact_income, _exact_credit
from .oregon_rational_margin import bind_sampled_margin_tax
from .oregon_retirement_income_credit import (
    OregonPensionOwner, OregonRetirementIncomeCreditInputs, OregonRetirementIncomeCreditQuote,
    _CREDIT_OWNER_AGE, _CREDIT_RATE, _LAST_CREDIT_YEAR, estimate_oregon_retirement_income_credit,
)
from .oregon_signed_funding import (
    OregonSignedFundingResult, _OREGON_PRECISION_BUFFER, _dollars, _draw_plan, _solve_quoted_funding, _validate_rates,
)
from .oregon_tax import OregonIncomeBasis, _age, _federal_agi_boundaries, _income_chart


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
class OregonIraExactCash:
    """Carry the exact at-cost brokerage and obligations past the float quote interface."""

    brokerage: Fraction
    required_spending: Fraction
    opening_tax_payable: Fraction


@dataclass(frozen=True, slots=True)
class OregonIraExactMarketplace:
    """Continue observed prices without rounding cash or Marketplace cutoffs."""

    ordinary: Fraction
    actual_premium: Fraction
    benchmark_premium: Fraction
    prior_year_inflation: Fraction | None
    federal_index: Fraction | None = None


@dataclass(frozen=True, slots=True)
class OregonIraCreditFundingResult:
    """Report the exact selected funding result and applied retirement credit."""

    funding: OregonSignedFundingResult
    retirement_credit: OregonRetirementIncomeCreditQuote
    exact_brokerage_draw: Fraction
    exact_traditional_draw: Fraction
    exact_premium_credit: Fraction | None = None
    exact_tax_due: Fraction | None = None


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


def _marketplace_amounts(
    exact: OregonIraExactMarketplace, pricer: OregonCandidatePricer, cash: FundingInputs, inflation: float | None,
) -> tuple[Fraction, Fraction, Fraction, Fraction]:
    """Bind exact ordinary income and healthcare amounts to their binary64 quote inputs."""
    prior = exact.prior_year_inflation
    if ((prior is not None) != (pricer.year == 2028)
            or (prior is not None and (not isinstance(prior, Fraction) or not -1 < prior <= 1
                                       or float(prior) != inflation))
            or any(not isinstance(value, Fraction) or not 0 <= value <= _MAX_DOLLARS for value in
                   (exact.ordinary, exact.actual_premium, exact.benchmark_premium))
            or tuple(map(float, (exact.ordinary, exact.actual_premium, exact.benchmark_premium))) !=
            (pricer.income.ordinary_income, cash.aca_actual, cash.aca_benchmark)
            or float(exact.ordinary) != cash.cash_income):
        raise ValueError('Match the exact observed Oregon Marketplace income, premiums and prior-year inflation.')
    guideline = _PUBLISHED_GUIDELINE[pricer.filing_status] * (1 + (prior if prior is not None else Fraction(0)))
    if float(guideline) != pricer.aca_fpl:
        raise ValueError('Match the exact observed Oregon Marketplace poverty guideline.')
    return exact.ordinary, exact.actual_premium, exact.benchmark_premium, guideline


def _require_certified_state_chart(
    magi: Fraction, household_income: float, before: OregonFundingTax,
    state_agi_thresholds: tuple[int, tuple[int, ...]], chart_edges: tuple[float, ...],
    exact_taxable: Callable[[], Fraction | None],
) -> None:
    """Decline a state tax discontinuity that can depend on binary64 representation."""
    exemption, caps = state_agi_thresholds
    if ((magi <= exemption) != (household_income <= exemption)
            or any((magi >= edge) != (household_income >= edge) for edge in caps)):
        raise ValueError(f'Oregon {before.oregon.year} sampled inflation cannot certify the state AGI cliff at tax precision.')
    taxable = before.oregon.taxable_income
    nearby = tuple(edge for edge in chart_edges if abs(taxable - edge) <= float(_OREGON_PRECISION_BUFFER))
    if nearby:
        exact = exact_taxable()
        if exact is None or any((exact > edge) != (taxable > edge) for edge in nearby):
            raise ValueError(f'Oregon {before.oregon.year} sampled inflation cannot certify the rounded state chart cliff.')


def solve_oregon_ira_credit_funding(
    pricer: OregonCandidatePricer, cash: FundingInputs, facts: OregonIraFundingFacts,
    *, marketplace_coverage: OregonMarketplaceCoverage | None = None, first_year_inflation: float | None = None,
    exact_traditional_capacity: Fraction | None = None,
    exact_cash: OregonIraExactCash | None = None,
    exact_marketplace: OregonIraExactMarketplace | None = None,
    require_separated_margin: bool = False, exact_mandatory: Fraction | None = None,
    exact_federal_index: Fraction | None = None,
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
    its numeric quote value for a taxable-first path without preferred draws.
    In a reviewed Medicare distribution year, the exact mandatory amount
    comes from the prior nominal IRA close. The search preserves the exact
    terminal balance.
    Exact cash preserves brokerage and obligations through the search.
    With Marketplace coverage, supply exact cash together with the observed
    Marketplace amounts and prior year's inflation for the projected cutoff.
    A sampled Medicare case requires separated state and cash comparisons.
    Supply its exact cumulative federal factor to reprice a near-cent quote.
    """
    if (not isinstance(pricer, OregonCandidatePricer) or not isinstance(cash, FundingInputs)
            or not isinstance(facts, OregonIraFundingFacts)):
        raise ValueError('Oregon IRA funding requires an annual pricer, funding inputs and explicit IRA owner facts.')
    last_reviewed_age = 105 if exact_mandatory is not None else 74
    if (type(require_separated_margin) is not bool or require_separated_margin and
            (exact_cash is None or not 65 <= pricer.primary_age <= last_reviewed_age or pricer.year != 1964 + pricer.primary_age
             or marketplace_coverage is not None or pricer.filing_status == 'MFJ' and pricer.spouse_age != pricer.primary_age)):
        raise ValueError(f'Use the separate sampled cash check for the reviewed Medicare ages 65 through {last_reviewed_age}.')
    if exact_mandatory is not None and (
        not isinstance(exact_mandatory, Fraction) or not isinstance(exact_traditional_capacity, Fraction)
        or not 0 <= exact_mandatory <= exact_traditional_capacity <= _MAX_DOLLARS
        or not 75 <= pricer.primary_age <= 105 or not require_separated_margin
        or float(exact_mandatory) != cash.mandatory
    ):
        raise ValueError('Use the exact required withdrawal for the reviewed Oregon owned IRA and Medicare year.')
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
    if exact_marketplace is not None and (
        not isinstance(exact_marketplace, OregonIraExactMarketplace) or not covered or exact_cash is None
    ):
        raise ValueError('Exact Oregon Marketplace pricing requires dated coverage and exact cash.')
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
                or cash.order != 1 or plan.preferred or (plan.mandatory and exact_mandatory is None)
                or ordinary+plan.brokerage+exact_traditional_capacity > _MAX_DOLLARS):
            raise ValueError('The exact Oregon IRA capacity must match the guarded taxable-first opening.')
        plan = replace(plan, traditional=exact_traditional_capacity, mandatory=exact_mandatory or Fraction(0))
    basis_matches = (cash.opening_brokerage_basis is None or
                     _dollars(cash.opening_brokerage_basis, 'opening brokerage basis') == plan.brokerage)
    if _dollars(cash.basis_ratio, 'basis ratio') != 1 or not basis_matches:
        raise ValueError('Oregon IRA credit funding requires brokerage cash held at cost.')
    guideline = None if marketplace_coverage is None else marketplace_coverage.bind_exact_guideline(
        pricer.federal_tax, primary_age=pricer.primary_age, spouse_age=pricer.spouse_age,
        cached_guideline=pricer.aca_fpl, first_year_inflation=first_year_inflation,
    )
    actual = _dollars(cash.aca_actual, 'ACA eligible premiums')
    benchmark = _dollars(cash.aca_benchmark, 'ACA benchmark premiums')
    if exact_marketplace is not None:
        ordinary, actual, benchmark, guideline = _marketplace_amounts(
            exact_marketplace, pricer, cash, first_year_inflation,
        )
    if exact_cash is not None:
        if (not isinstance(exact_cash, OregonIraExactCash) or covered and exact_marketplace is None
                or exact_traditional_capacity is None
                or not isinstance(exact_cash.brokerage, Fraction)
                or not 0 <= exact_cash.brokerage <= _MAX_DOLLARS - ordinary - plan.traditional
                or any(not isinstance(value, Fraction) or not 0 <= value <= float_info.max for value in (
                    exact_cash.required_spending, exact_cash.opening_tax_payable,
                ))
                or exact_cash.required_spending + exact_cash.opening_tax_payable > float_info.max
                or (float(exact_cash.brokerage), float(exact_cash.required_spending), float(exact_cash.opening_tax_payable))
                != (cash.taxable_available, cash.required_spending, cash.opening_tax_payable)):
            raise ValueError('Exact Oregon cash requires matching taxable-first brokerage and unpaid obligations.')
        plan = replace(
            plan, brokerage=exact_cash.brokerage,
            fixed_cash=((ordinary if exact_marketplace is not None else _dollars(cash.cash_income, 'cash income'))
                        - exact_cash.required_spending - exact_cash.opening_tax_payable),
        )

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

    joint = pricer.filing_status == 'MFJ'
    thresholds = _federal_agi_boundaries(joint)
    forecast = pricer.income_forecast
    chart = ((forecast.joint_chart if joint else forecast.single_chart) if forecast else
             _income_chart(joint, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026))
    chart_edges = tuple(edge for edge, *_ in chart if edge < float_info.max)
    index = exact_marketplace.federal_index if exact_marketplace is not None else exact_federal_index
    exact_price = bind_sampled_margin_tax(pricer, index, owner_eligible=age_eligible)

    def premium(traditional: Fraction) -> Fraction:
        """Compute the selected credit and all search candidates with the same exact inputs."""
        if guideline is None:
            raise ValueError('Supply the dated Marketplace guideline for the exact Oregon credit.')
        return _exact_credit(ordinary + traditional, guideline, actual, benchmark)

    def price(traditional: Fraction) -> tuple[OregonFundingTax, OregonRetirementIncomeCreditQuote]:
        """Apply the statutory credit exactly once to the actual distribution."""
        distribution = float(traditional)
        magi = ordinary + traditional
        exact_premium = Fraction(0)
        if guideline is None:
            before = pricer.price(traditional_draw=distribution, conversion=0, realized_gain=0)
            household_income = before.federal.agi
        else:
            # Confirmed ordinary cash and the fully taxable IRA draw are all
            # MAGI. Compute the inclusive eligibility tests before float tax.
            household_income = float(magi)
            if exact_marketplace is None:
                federal = replace(pricer.federal_tax.evaluate(pricer.income, distribution, 0, 0),
                                  agi=household_income, aca_magi=household_income)
                allowable_credit = _credit_at_exact_income(magi, guideline, actual, benchmark)
            else:
                # Cast total income once. Per-account casts can shift a state AGI crossing.
                federal = pricer.federal_tax.evaluate(replace(pricer.income, ordinary_income=household_income), 0, 0, 0)
                exact_premium = premium(traditional)
                allowable_credit = float(exact_premium)
            before = quote_oregon_candidate(
                pricer.year, pricer.filing_status, federal,
                allowable_aca_credit=allowable_credit,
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
        if require_separated_margin or exact_marketplace is not None:
            def exact_chart_coordinate() -> Fraction | None:
                """Certify a nearby chart cut without changing its displayed side."""
                quote = exact_price(magi, traditional, exact_premium, tax) if exact_price is not None else None
                return quote.taxable_income if quote is not None else None

            _require_certified_state_chart(magi, household_income, tax, thresholds, chart_edges, exact_chart_coordinate)
        return tax, credit

    def funding_price(traditional: Fraction, _gain: Fraction) -> OregonFundingTax:
        """Adapt the at-cost quote to the shared funding search."""
        return price(traditional)[0]

    def exact_liability(magi: Fraction, traditional: Fraction, credit: Fraction, tax: OregonFundingTax) -> Fraction | None:
        """Retain the exact liability only where the separate quote reconciles."""
        quote = exact_price(magi, traditional, credit, tax) if exact_price is not None else None
        return quote.liability if quote is not None else None

    funding, selected = _solve_quoted_funding(
        pricer, plan, funding_price, exact_ordinary_fpl=guideline,
        exact_ordinary=ordinary if exact_marketplace is not None else None,
        exact_aca_credit=premium if exact_marketplace is not None else None,
        exact_tax=exact_liability if exact_price is not None else None,
        require_separated_margin=require_separated_margin,
    )
    brokerage, traditional, _ = selected.draws
    _, retirement_credit = price(traditional)
    return OregonIraCreditFundingResult(
        funding, retirement_credit, brokerage, traditional, premium(traditional) if exact_marketplace is not None else None,
        selected.exact_tax_due,
    )
