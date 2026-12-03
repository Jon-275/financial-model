"""Reprice a guarded two-year Oregon path from observed annual market rates."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import isfinite

from state_policy import FLORIDA_POLICY

from .funding import FundingInputs
from .oregon_calendar import OregonPolicyCalendar
from .oregon_funding import OregonCandidatePricer
from .oregon_guarded_search import _MAX_DOLLARS
from .oregon_ira_credit_funding import (
    OregonIraCreditFundingResult, OregonIraExactCash, OregonIraExactMarketplace, OregonIraFundingFacts,
    solve_oregon_ira_credit_funding,
)
from .oregon_marketplace import OregonMarketplaceCoverage, _PUBLISHED_GUIDELINE
from .oregon_retirement_income_credit import OregonRetirementIncomeCreditQuote
from .oregon_signed_funding import OregonSignedFundingResult
from .paths import AccountReturns, Guardrail
from .tax import TaxInputs, TaxTables


YEARS = (2027, 2028)


@dataclass(frozen=True, slots=True)
class DatedCash:
    """Confirmed coverage and 2026 dollars for the stated retired year."""

    coverage: OregonMarketplaceCoverage
    ordinary: Decimal
    required_spending: Decimal
    actual_covered_premium: Decimal
    benchmark_premium: Decimal


@dataclass(frozen=True, slots=True)
class CombinedOregonPath:
    """Open the retired household with brokerage at cost and a single IRA."""

    filing: str
    primary_opening_age: int
    spouse_opening_age: int | None
    ira_owner: int
    opening_brokerage: Decimal
    opening_ira: Decimal
    dated_cash: tuple[DatedCash, DatedCash]


@dataclass(frozen=True, slots=True)
class MarketYear:
    """Read the fiscal year, actual CPI and actual per-account return vector."""

    year: int
    inflation: float
    returns: AccountReturns


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonHealthPricing:
    """Keep the standard healthcare stress separate from CPI and eligible ACA premiums."""

    baseline_inflation: Decimal
    medical_inflation: Decimal
    minimum_healthcare: Decimal
    marketplace_other_healthcare: tuple[Decimal, Decimal]

    def __post_init__(self) -> None:
        """Bind the reviewed medical costs and price rates before any annual quotes."""
        if any(not isinstance(rate, Decimal) or not rate.is_finite() or not -1 < rate <= 1
               for rate in (self.baseline_inflation, self.medical_inflation)):
            raise ValueError('Use finite Oregon medical and baseline rates above -100% and at most 100%.')
        if type(self.marketplace_other_healthcare) is not tuple or len(self.marketplace_other_healthcare) != 2:
            raise ValueError('Confirm nonpremium healthcare costs for both Oregon Marketplace years.')
        _opening(self.minimum_healthcare, 'healthcare floor')
        for amount in self.marketplace_other_healthcare:
            _opening(amount, 'other Marketplace healthcare')

    def index(self, elapsed: int, cash_index: Fraction) -> Fraction:
        """Follow the common annual medical index when sampled CPI diverges from its base."""
        return cash_index * ((1 + Fraction(self.medical_inflation)) / (1 + Fraction(self.baseline_inflation))) ** elapsed


@dataclass(frozen=True, slots=True)
class FlexibleOregonPath:
    """Supply the approved fixed comparison openings and 2026 living costs."""

    guardrail: Guardrail
    living_cost: tuple[Decimal, Decimal]
    planned_openings: tuple[Fraction, Fraction]

    def reduction(self, elapsed: int, opening: Fraction, index: Fraction, living_limit: Fraction) -> Fraction:
        """Apply an exact prior-balance comparison before reducing current living costs."""
        living = _opening(self.living_cost[elapsed],'flexible living cost')*index
        if living > living_limit:
            raise ValueError('The Oregon spending cut cannot include healthcare or prior liabilities.')
        return _living_reduction(self.guardrail, opening, self.planned_openings[elapsed], living)


def _living_reduction(guardrail: Guardrail, opening: Fraction, planned: Fraction, living: Fraction) -> Fraction:
    """Use the exact opening reserve and preserve everything outside the eligible living budget."""
    trigger, cut, share = (Fraction(str(rate)) for rate in (
        guardrail.trigger, guardrail.cut, guardrail.flexible_share,
    ))
    return living * cut * share if opening < trigger * planned else Fraction(0)


@dataclass(frozen=True, slots=True)
class OregonSampledCpi:
    """Record the separate annual indices and exact credit used on the sampled path."""

    rate: Fraction
    price_index: Fraction
    federal_index: Fraction
    marketplace_guideline: Fraction
    premium_credit: Fraction


@dataclass(frozen=True, slots=True)
class SettledMarketYear:
    """Keep the dated quote and exact cash carry from its decimal amounts."""

    year: int
    quote: OregonIraCreditFundingResult
    closing_brokerage: Fraction
    closing_ira: Fraction
    unpaid_tax: Fraction
    unpaid_spending: Fraction
    living_cut: Fraction
    sampled_cpi: OregonSampledCpi | None = None

    @property
    def funding(self) -> OregonSignedFundingResult:
        """Expose the existing fully priced funding result."""
        return self.quote.funding

    @property
    def retirement_credit(self) -> OregonRetirementIncomeCreditQuote:
        """Expose the existing selected owner credit quote."""
        return self.quote.retirement_credit


def _opening(value: Decimal, label: str) -> Fraction:
    """Read an exact bounded opening-year amount to four decimal places."""
    if not isinstance(value,Decimal) or not value.is_finite() or not 0<=value<=_MAX_DOLLARS:
        raise ValueError(f'Use a finite bounded decimal amount for Oregon {label}.')
    units=Fraction(value)
    if (units*10_000).denominator!=1:
        raise ValueError(f'Use four-decimal opening dollars for Oregon {label}.')
    return units


def _rate(value: float, label: str, minimum: int) -> Fraction:
    """Decode a whole basis-point rate from observed market arithmetic."""
    if type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=1:
        raise ValueError(f'Oregon {label} is outside the guarded range.')
    units=round(value*10_000)
    exact=Fraction(units,10_000)
    if abs(value-float(exact))>1e-12:
        raise ValueError(f'Oregon {label} requires whole basis points.')
    return exact


def _quote_amount(value: Fraction, label: str) -> float:
    """Refuse a cash input that loses decimal precision at the pricing interface."""
    numeric=float(value)
    if not isfinite(numeric) or Fraction(str(numeric))!=value:
        raise ValueError(f'Oregon {label} is outside the exact quote amount domain.')
    return numeric


def _observed_cpi(value: float) -> Fraction:
    """Preserve the observed binary64 rate, allowing deflation above -100%."""
    if type(value) not in (int, float) or not isfinite(value) or not -1 < value <= 1:
        raise ValueError('Oregon sampled inflation is outside the guarded range.')
    return Fraction(value)


def _household(plan: CombinedOregonPath) -> None:
    """Check retirement ages, filing and the single IRA owner for both years."""
    joint=plan.filing=='MFJ'
    owner_ids=(1,2) if joint else (1,)
    ages=(plan.primary_opening_age,plan.spouse_opening_age) if joint else (plan.primary_opening_age,)
    if (plan.filing not in ('Single','MFJ') or type(plan.ira_owner) is not int or plan.ira_owner not in owner_ids
            or any(type(age) is not int or not 18<=age<=62 for age in ages)
            or not joint and plan.spouse_opening_age is not None):
        raise ValueError('Choose a retired Single or Joint Oregon household before Medicare.')
    if ages[plan.ira_owner-1]<59:
        raise ValueError('The Oregon IRA owner must reach age 60 in the first cash year.')


def settle_oregon_path(
    plan: CombinedOregonPath, market: tuple[MarketYear,...], *, tables: TaxTables, calendar: OregonPolicyCalendar,
    sampled_ira: bool = False, flex: FlexibleOregonPath | None = None, sampled_cpi: bool = False,
    health: OregonHealthPricing | None = None,
) -> tuple[SettledMarketYear, ...]:
    """Roll both verified years or raise without returning a partial path.

    The default applies the same fixed CPI to bills and premiums. An explicit
    healthcare basis can reprice premiums and apply a separate gross healthcare
    floor. Sampled CPI and IRA modes preserve
    their binary64 observations exactly when selected. Brokerage stays at cost
    and there are no other accounts or income sources. A flexible path changes
    current living costs only after comparing verified prior balances.
    """
    if not isinstance(plan,CombinedOregonPath) or not isinstance(calendar,OregonPolicyCalendar):
        raise ValueError('Use a confirmed Oregon cash plan and fiscal calendar.')
    _household(plan)
    if (any(not isinstance(step,MarketYear) or type(step.year) is not int for step in market)
            or tuple(step.year for step in market)!=YEARS
            or any(not isinstance(item,DatedCash) or not isinstance(item.coverage,OregonMarketplaceCoverage)
                   for item in plan.dated_cash)
            or tuple(item.coverage.year for item in plan.dated_cash)!=YEARS):
        raise ValueError('Supply Oregon coverage and actual market rates for 2027 and 2028.')
    calendar.require_coverage(*YEARS)
    if not isinstance(tables,TaxTables) or tables.state_policy != FLORIDA_POLICY:
        raise ValueError('Use the federal-only table binding for Oregon income.')
    published=tables._cells.get('B219')
    if type(published) not in (int,float) or published!=1:
        raise ValueError('Restore the published federal tax tables.')
    if type(sampled_cpi) is not bool:
        raise ValueError('Choose fixed or sampled inflation explicitly.')
    cpi=tuple(_observed_cpi(step.inflation) if sampled_cpi else _rate(step.inflation,'inflation',0) for step in market)
    if not sampled_cpi and cpi[0]!=cpi[1]:
        raise ValueError('The guarded Oregon path requires fixed CPI in both cash years.')
    if type(sampled_ira) is not bool:
        raise ValueError('Choose a fixed-rate or sampled Oregon IRA path explicitly.')
    if health is not None and (not isinstance(health, OregonHealthPricing) or not sampled_cpi):
        raise ValueError('Use the dated Oregon healthcare basis with the actual rate path.')
    returns=[]
    for step in market:
        if len(step.returns)!=4 or any(type(value) not in (int,float) or not isfinite(value) for value in step.returns):
            raise ValueError('Use four finite Oregon market return rates per year.')
        if step.returns[0]!=0 or any(step.returns[2:]):
            raise ValueError('Use at-cost brokerage cash and no other account returns.')
        ira_rate = step.returns[1]
        if sampled_ira and not -1 <= ira_rate <= 1:
            raise ValueError('Sampled Oregon IRA returns require the guarded return range.')
        returns.append(Fraction(ira_rate) if sampled_ira else _rate(ira_rate,'IRA return',-1))

    brokerage=_opening(plan.opening_brokerage,'brokerage')
    ira=_opening(plan.opening_ira,'IRA')
    if flex is not None and (not isinstance(flex,FlexibleOregonPath) or not isinstance(flex.guardrail,Guardrail)
            or len(flex.living_cost)!=2 or len(flex.planned_openings)!=2
            or any(not isinstance(value,Fraction) or value<0 for value in flex.planned_openings)
            or any(type(rate) not in (int,float)
                   for rate in (flex.guardrail.trigger,flex.guardrail.cut,flex.guardrail.flexible_share))
            or flex.planned_openings[0] != ira+brokerage):
        raise ValueError('Confirm both fixed-plan openings and living costs for the Oregon flexible path.')
    unpaid_tax=unpaid_spending=Fraction(0)
    settled=[]
    tax_index=Fraction(1)
    exact_tax_lineage = True

    def quote_amount(value: Fraction, label: str) -> float:
        """Widen the tax representation only when the cash search also receives exact inputs."""
        return float(value) if sampled_cpi else _quote_amount(value, label)

    for elapsed,(item,step,ira_return) in enumerate(zip(plan.dated_cash,market,returns,strict=True),1):
        tax_index*=1+cpi[elapsed-1]
        ordinary,expenses,actual,benchmark=(
            _opening(getattr(item,key),key)*tax_index
            for key in ('ordinary','required_spending','actual_covered_premium','benchmark_premium')
        )
        if not 0<actual<=expenses or benchmark<=0:
            raise ValueError('Include the confirmed Marketplace premium in Oregon spending.')
        living_limit = expenses - actual
        if health is not None:
            other = Fraction(health.marketplace_other_healthcare[elapsed - 1]) * tax_index
            if other > living_limit:
                raise ValueError('Oregon Marketplace medical costs must be included once in the required spending.')
            living_limit -= other
            healthcare_index = health.index(elapsed, tax_index)
            ratio = healthcare_index / tax_index
            actual *= ratio
            benchmark *= ratio
            required_healthcare = max(actual + other * ratio, Fraction(health.minimum_healthcare) * healthcare_index)
            expenses = living_limit + required_healthcare
        living_cut=flex.reduction(elapsed-1,brokerage+ira,tax_index,living_limit) if flex else Fraction(0)
        expenses -= living_cut
        guideline=Fraction(_PUBLISHED_GUIDELINE[plan.filing])*(1+cpi[0] if elapsed==2 else 1)
        primary=plan.primary_opening_age+elapsed
        spouse=plan.spouse_opening_age+elapsed if plan.spouse_opening_age is not None else None
        federal_index = tax_index / (1 + cpi[0])
        # Published 2027 federal tables are already indexed through 2027.
        # Give the federal-only builder the remaining exact factor cast once.
        year_tax = (tables.for_year(step.year, 0, float(federal_index), plan.filing, primary, spouse or 0)
                    if sampled_cpi else
                    tables.for_year(step.year, float(cpi[0]), float(tax_index), plan.filing, primary, spouse or 0))
        policy=calendar.for_year(step.year,federal_tax=year_tax)
        income=quote_amount(ordinary,'ordinary cash')
        aca=tuple(quote_amount(value,label) for value,label in (
            (actual,'eligible premium'),(benchmark,'benchmark premium'),(guideline,'poverty guideline'),
        ))
        pricer=OregonCandidatePricer(year=step.year,filing_status=plan.filing,federal_tax=year_tax,income=TaxInputs(income),
            primary_age=primary,spouse_age=spouse,income_forecast=policy.income_forecast,
            aca_actual=aca[0],aca_benchmark=aca[1],aca_fpl=aca[2])
        taxable_available=quote_amount(brokerage,'carried brokerage')
        traditional_available=float(ira) if sampled_ira else quote_amount(ira,'carried IRA')
        spending_due=expenses+unpaid_spending
        cash=FundingInputs(cash_income=income,required_spending=quote_amount(spending_due,'required spending'),
            hsa_paid=0,opening_tax_payable=quote_amount(unpaid_tax,'carried tax'),taxable_available=taxable_available,
            traditional_available=traditional_available,roth_available=0,mandatory=0,headroom=0,
            opening_traditional=traditional_available,basis_ratio=1,requested_conversion=0,order=1,
            conversion_allowed=False,aca_actual=aca[0],aca_benchmark=aca[1],aca_fpl=aca[2])
        owner=OregonIraFundingFacts(traditional_owner=plan.ira_owner,primary_year_end_age=primary,
                                    spouse_year_end_age=spouse,nonpension_household_income=income)
        prior_cpi = cpi[0] if elapsed == 2 else None
        # A later exact tax cannot recover uncertainty in carried prior cash.
        exact_federal_index = federal_index if exact_tax_lineage else None
        result=solve_oregon_ira_credit_funding(
            pricer, cash, owner, marketplace_coverage=item.coverage,
            first_year_inflation=float(prior_cpi) if prior_cpi is not None else None,
            exact_traditional_capacity=ira if sampled_ira or sampled_cpi else None,
            exact_cash=OregonIraExactCash(brokerage, spending_due, unpaid_tax) if sampled_cpi else None,
            exact_marketplace=OregonIraExactMarketplace(ordinary, actual, benchmark, prior_cpi, exact_federal_index)
            if sampled_cpi else None,
        )
        selected=result.funding
        sampled = None
        if sampled_cpi:
            credit = result.exact_premium_credit
            if credit is None:
                raise ArithmeticError('The sampled Oregon quote is missing its exact Marketplace credit.')
            drawn_broker, drawn_ira = result.exact_brokerage_draw, result.exact_traditional_draw
            sampled = OregonSampledCpi(cpi[elapsed - 1], tax_index, federal_index, guideline, credit)
        else:
            # Preserve the existing decimal quote reconstruction at both endpoints.
            request=Fraction(str(selected.requested_draw))
            if selected.taxable_draw==taxable_available and selected.traditional_draw==traditional_available:
                drawn_broker,drawn_ira=brokerage,ira
            else:
                drawn_broker=min(brokerage,request)
                drawn_ira=min(ira,max(Fraction(0),request-drawn_broker))
            if (float(drawn_broker),float(drawn_ira))!=(selected.taxable_draw,selected.traditional_draw):
                raise ValueError('The selected Oregon draw does not match its exact account allocation.')
            credit=Fraction(str(selected.tax.premium_credit))
        available=ordinary+drawn_broker+drawn_ira+credit
        current_tax = Fraction(str(selected.tax.tax_due)) if result.exact_tax_due is None else result.exact_tax_due
        exact_tax_lineage = result.exact_tax_due is not None
        tax_due=unpaid_tax+current_tax
        tax_paid=min(tax_due,available)
        spending_paid=min(spending_due,available-tax_paid)
        brokerage=brokerage-drawn_broker+available-tax_paid-spending_paid
        ira=(ira-drawn_ira)*(1+ira_return)
        unpaid_tax,unpaid_spending=tax_due-tax_paid,spending_due-spending_paid
        settled.append(SettledMarketYear(step.year,result,brokerage,ira,unpaid_tax,unpaid_spending,living_cut,sampled))
    return tuple(settled)
