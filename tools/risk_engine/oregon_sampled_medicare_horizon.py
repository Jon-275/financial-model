"""Replay guarded Oregon Medicare paths with dated cash and required distributions."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import ceil
from types import MappingProxyType

from .oregon_actual_paths import (
    CombinedOregonPath, FlexibleOregonPath, MarketYear, OregonHealthPricing, SettledMarketYear, _living_reduction,
    _observed_cpi, _opening, settle_oregon_path,
)
from .oregon_calendar import OregonPolicyCalendar
from .oregon_depleted_medicare import OregonMedicareCash, _dated_pricer, _medical_costs, _require_zero_surcharge, _retired_ira_return
from .oregon_positive_ira_medicare import OregonMedicareBalances, OregonPositiveIraMedicareSettlement, _settle_medicare_cash
from .paths import Guardrail
from .tax import TaxTables


# IRS Publication 590-B, Appendix B, Uniform Lifetime Table III.
# https://www.irs.gov/publications/p590b
_DIVISOR_TENTHS = (
    246, 237, 229, 220, 211, 202, 194, 185, 177, 168, 160, 152, 144, 137, 129, 122,
    115, 108, 101, 95, 89, 84, 78, 73, 68, 64, 60, 56, 52, 49, 46,
)


@dataclass(frozen=True, slots=True)
class OregonOwnerMedicalCash:
    """Confirm one covered adult's premium and other healthcare costs."""

    coverage_months: int
    premium: Decimal
    other_healthcare: Decimal


@dataclass(frozen=True, slots=True)
class OregonJointMedicareCash:
    """Keep the household budget and both residents' Medicare costs separate."""

    living: Decimal
    primary: OregonOwnerMedicalCash
    spouse: OregonOwnerMedicalCash


@dataclass(frozen=True, slots=True)
class OregonMedicareCashYear:
    """Supply the confirmed costs and no other taxable income for one cash year."""

    year: int
    costs: OregonMedicareCash | OregonJointMedicareCash
    no_new_income_or_accounts: bool


@dataclass(frozen=True, slots=True)
class OregonSampledMedicareYear:
    """Carry the observed prices, the actual lookback and the separate settlement."""

    observation: MarketYear
    age: int
    lookback_magi: Fraction
    price: Fraction
    federal_factor: Fraction
    medical: Fraction
    spending: Fraction
    mandatory: Fraction
    opening: OregonMedicareBalances
    settlement: OregonPositiveIraMedicareSettlement
    living_cut: Fraction = Fraction(0)

    @property
    def closing(self) -> OregonMedicareBalances:
        """Keep the nominal carry unrounded for next year."""
        annual = self.settlement
        return OregonMedicareBalances(annual.closing_brokerage, annual.closing_ira, annual.unpaid_tax,
                                       annual.unpaid_spending)


@dataclass(frozen=True, slots=True)
class OregonSampledMedicareHorizon:
    """Retain the selected Marketplace history and every verified Medicare year."""

    filing: str
    marketplace: tuple[SettledMarketYear, ...]
    medicare: tuple[OregonSampledMedicareYear, ...]


@dataclass(frozen=True, slots=True)
class _FlexibleMedicarePlan:
    """Pin the household, expenses and exact fixed-plan openings for every trial."""

    household: CombinedOregonPath
    costs: tuple[OregonMedicareCashYear, ...]
    tables: TaxTables
    calendar: OregonPolicyCalendar
    confirm_owned_ira: bool
    marketplace: FlexibleOregonPath
    medicare_openings: tuple[Fraction, ...]
    health: OregonHealthPricing | None


def prepare_flexible_medicare_plan(
    plan: CombinedOregonPath, baseline: tuple[MarketYear, ...], costs: tuple[OregonMedicareCashYear, ...], *,
    guardrail: Guardrail, marketplace_living: tuple[Decimal, Decimal],
    tables: TaxTables, calendar: OregonPolicyCalendar, confirm_owned_ira: bool = False,
    health: OregonHealthPricing | None = None,
) -> _FlexibleMedicarePlan:
    """Price one fixed baseline and reuse its opening balances across sampled paths."""
    if (not isinstance(tables, TaxTables) or not isinstance(guardrail, Guardrail)
            or any(type(value) not in (int, float)
                   for value in (guardrail.trigger, guardrail.cut, guardrail.flexible_share))
            or type(marketplace_living) is not tuple or len(marketplace_living) != 2):
        raise ValueError('Supply the reviewed Oregon tables, living budgets and flexible spending settings.')
    fiscal_tables = TaxTables(MappingProxyType(dict(tables._cells)), tables.state_policy)
    planned = continue_sampled_medicare_horizon(
        plan, baseline, costs, tables=fiscal_tables, calendar=calendar, confirm_owned_ira=confirm_owned_ira, health=health,
    )
    start = Fraction(plan.opening_brokerage) + Fraction(plan.opening_ira)
    first = planned.marketplace[0]
    other = (Decimal(0), Decimal(0)) if health is None else health.marketplace_other_healthcare
    for item, amount, medical in zip(plan.dated_cash, marketplace_living, other, strict=True):
        living = _opening(amount, 'Marketplace living costs')
        if living > Fraction(item.required_spending) - Fraction(item.actual_covered_premium) - Fraction(medical):
            raise ValueError('Exclude Marketplace premiums from the flexible living budget.')
    earlier = FlexibleOregonPath(guardrail, marketplace_living, (start, first.closing_brokerage + first.closing_ira))
    openings = tuple(row.opening.brokerage + row.opening.ira for row in planned.medicare)
    return _FlexibleMedicarePlan(plan, costs, fiscal_tables, calendar, confirm_owned_ira, earlier, openings, health)


def _household_costs(year: OregonMedicareCashYear, filing: str) -> tuple[Fraction, Fraction]:
    """Verify the full-year coverage of every actual member before summing cash."""
    costs = year.costs
    if filing == 'Single' and isinstance(costs, OregonMedicareCash):
        return _medical_costs(costs, year.year)
    if filing != 'MFJ' or not isinstance(costs, OregonJointMedicareCash) or any(
        not isinstance(member, OregonOwnerMedicalCash) for member in (costs.primary, costs.spouse)
    ):
        raise ValueError('Confirm full-year Medicare costs for each filing household member.')
    medical = sum((_medical_costs(OregonMedicareCash(member.coverage_months, Decimal(0), member.premium,
                                                   member.other_healthcare), year.year)[1]
                   for member in (costs.primary, costs.spouse)), Fraction(0))
    return _opening(costs.living, 'Medicare-year living costs'), medical


def _verify_required_distribution_table(tables: TaxTables) -> None:
    """Verify the exact age and denominator for each supported forecast year."""
    for row, divisor in enumerate(_DIVISOR_TENTHS, 101):
        age, factor = (tables._cells.get(f'{column}{row}') for column in 'AB')
        if (type(age) is not int or age != row - 26
                or type(factor) not in (int, float) or factor != divisor / 10):
            raise ValueError('Use the reviewed Uniform Lifetime Table for Oregon required withdrawals.')


def _mandatory_amount(age: int, prior_close: Fraction) -> Fraction:
    """Round up to whole cents unless the only eligible balance is fractional."""
    divisor = _DIVISOR_TENTHS[age - 75]
    return min(prior_close, Fraction(ceil(prior_close * 1000 / divisor), 100))


def continue_sampled_medicare_horizon(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: tuple[OregonMedicareCashYear, ...], *,
    tables: TaxTables, calendar: OregonPolicyCalendar, confirm_owned_ira: bool = False,
    flexible: _FlexibleMedicarePlan | None = None, health: OregonHealthPricing | None = None,
) -> OregonSampledMedicareHorizon:
    """Settle 2027 onward with dated low-MAGI Medicare.

    To extend after age 74, confirm an owned IRA using Uniform Lifetime Table
    III and same-year distributions. The path supports at-cost brokerage cash,
    one taxable IRA and no other income, surcharges or additional accounts.
    """
    if (not isinstance(plan, CombinedOregonPath) or not isinstance(calendar, OregonPolicyCalendar)
            or not isinstance(tables, TaxTables)
            or plan.filing not in ('Single', 'MFJ') or plan.primary_opening_age != 62
            or plan.filing == 'MFJ' and plan.spouse_opening_age != 62
            or type(confirm_owned_ira) is not bool or type(costs) is not tuple
            or not 1 <= len(costs) <= (41 if confirm_owned_ira else 10)):
        raise ValueError('Use a reviewed Oregon household with all owners at Medicare ages 65 through 74.')
    years = tuple(range(2027, 2029 + len(costs)))
    if (type(market) is not tuple or any(not isinstance(row, MarketYear) or type(row.year) is not int for row in market)
            or tuple(row.year for row in market) != years
            or any(not isinstance(row, OregonMedicareCashYear) or type(row.year) is not int
                   or row.no_new_income_or_accounts is not True for row in costs)
            or tuple(row.year for row in costs) != years[2:]):
        raise ValueError('Match every dated market and medical year and confirm no new income or accounts.')
    calendar.require_coverage(years[0], years[-1])
    if len(costs) > 10:
        _verify_required_distribution_table(tables)
    flex = None
    if flexible is not None:
        if (not isinstance(flexible, _FlexibleMedicarePlan) or flexible.household != plan or flexible.costs != costs
                or flexible.tables != tables or flexible.calendar != calendar
                or flexible.confirm_owned_ira != confirm_owned_ira or flexible.health != health):
            raise ValueError('Use the fixed Oregon comparison for the same household, budgets and fiscal policy.')
        flex = flexible.marketplace
    history = settle_oregon_path(
        plan, market[:2], tables=tables, calendar=calendar, sampled_cpi=True, sampled_ira=True, flex=flex, health=health,
    )
    first_path, previous_path = history[0].sampled_cpi, history[-1].sampled_cpi
    if first_path is None or previous_path is None:
        raise ValueError('Retain the actual sampled Marketplace prices for the Medicare carry.')
    price, first_cpi = previous_path.price_index, first_path.rate
    magi = {}
    for inputs, settled in zip(plan.dated_cash, history, strict=True):
        basis = settled.sampled_cpi
        if basis is None:
            raise ValueError('Retain the actual 2027 and 2028 income for each Medicare lookback.')
        magi[settled.year] = _opening(inputs.ordinary, 'lookback income') * basis.price_index + settled.quote.exact_traditional_draw
    prior = history[-1]
    opening = OregonMedicareBalances(prior.closing_brokerage, prior.closing_ira, prior.unpaid_tax, prior.unpaid_spending)
    exact_tax_lineage = prior.quote.exact_tax_due is not None
    rows = []
    for index, (observation, year) in enumerate(zip(market[2:], costs, strict=True)):
        living, healthcare = _household_costs(year, plan.filing)
        ira_return = _retired_ira_return(observation, sampled=True)
        price *= 1 + _observed_cpi(observation.inflation)
        lookback = magi[year.year - 2]
        _require_zero_surcharge(tables, lookback, price, first_cpi, year=year.year, filing=plan.filing)
        federal_factor = price / (1 + first_cpi)
        age = year.year - 1964
        spouse_age = age if plan.filing == 'MFJ' else None
        pricer = _dated_pricer(year.year, age, tables, calendar, 0., float(federal_factor),
                               filing=plan.filing, spouse_age=spouse_age)
        medical = (healthcare * price if health is None else
                   max(healthcare, Fraction(health.minimum_healthcare)) * health.index(index + 3, price))
        living *= price
        cut = Fraction(0) if flexible is None else _living_reduction(
            flexible.marketplace.guardrail, opening.brokerage + opening.ira, flexible.medicare_openings[index], living,
        )
        spending = living - cut + medical
        mandatory = _mandatory_amount(age, opening.ira) if age >= 75 else None
        settled = _settle_medicare_cash(pricer, opening, spending, ira_return, sampled=True,
                                        traditional_owner=plan.ira_owner, mandatory=mandatory,
                                        exact_federal_index=federal_factor if exact_tax_lineage else None)
        exact_tax_lineage = settled.quote.exact_tax_due is not None
        row = OregonSampledMedicareYear(observation, age, lookback, price, federal_factor, medical, spending,
                                       mandatory or Fraction(0), opening, settled, cut)
        rows.append(row)
        magi[year.year] = settled.quote.exact_traditional_draw
        opening = row.closing
    return OregonSampledMedicareHorizon(plan.filing, history, tuple(rows))
