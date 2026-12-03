"""Replay guarded Oregon Medicare paths before required distributions."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .oregon_actual_paths import CombinedOregonPath, MarketYear, SettledMarketYear, _observed_cpi, _opening, settle_oregon_path
from .oregon_calendar import OregonPolicyCalendar
from .oregon_depleted_medicare import OregonMedicareCash, _dated_pricer, _medical_costs, _require_zero_surcharge, _retired_ira_return
from .oregon_positive_ira_medicare import OregonMedicareBalances, OregonPositiveIraMedicareSettlement, _settle_medicare_cash
from .tax import TaxTables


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
    opening: OregonMedicareBalances
    settlement: OregonPositiveIraMedicareSettlement

    @property
    def closing(self) -> OregonMedicareBalances:
        """Keep the nominal carry unrounded for next year."""
        annual = self.settlement
        return OregonMedicareBalances(annual.closing_brokerage, annual.closing_ira, annual.unpaid_tax,
                                       annual.unpaid_spending)


@dataclass(frozen=True, slots=True)
class OregonSampledMedicareHorizon:
    """Retain the selected Marketplace history and every verified Medicare year."""

    marketplace: tuple[SettledMarketYear, ...]
    medicare: tuple[OregonSampledMedicareYear, ...]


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


def continue_sampled_medicare_horizon(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: tuple[OregonMedicareCashYear, ...], *,
    tables: TaxTables, calendar: OregonPolicyCalendar,
) -> OregonSampledMedicareHorizon:
    """Settle 2027 onward through age 74 with dated low-MAGI Medicare.

    The path supports at-cost brokerage cash and one taxable IRA. Required
    distributions, other income, surcharges and additional accounts remain
    outside the reviewed cash scope. Publish a path only after every row passes.
    """
    if (not isinstance(plan, CombinedOregonPath) or not isinstance(calendar, OregonPolicyCalendar)
            or plan.filing not in ('Single', 'MFJ') or plan.primary_opening_age != 62
            or plan.filing == 'MFJ' and plan.spouse_opening_age != 62
            or type(costs) is not tuple or not 1 <= len(costs) <= 10):
        raise ValueError('Use a reviewed Oregon household with all owners at Medicare ages 65 through 74.')
    years = tuple(range(2027, 2029 + len(costs)))
    if (type(market) is not tuple or any(not isinstance(row, MarketYear) or type(row.year) is not int for row in market)
            or tuple(row.year for row in market) != years
            or any(not isinstance(row, OregonMedicareCashYear) or type(row.year) is not int
                   or row.no_new_income_or_accounts is not True for row in costs)
            or tuple(row.year for row in costs) != years[2:]):
        raise ValueError('Match every dated market and medical year and confirm no new income or accounts.')
    calendar.require_coverage(years[0], years[-1])
    history = settle_oregon_path(plan, market[:2], tables=tables, calendar=calendar, sampled_cpi=True, sampled_ira=True)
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
    rows = []
    for observation, year in zip(market[2:], costs, strict=True):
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
        medical = healthcare * price
        spending = living * price + medical
        settled = _settle_medicare_cash(pricer, opening, spending, ira_return, sampled=True,
                                        traditional_owner=plan.ira_owner)
        row = OregonSampledMedicareYear(observation, age, lookback, price, federal_factor, medical, spending, opening, settled)
        rows.append(row)
        magi[year.year] = settled.quote.exact_traditional_draw
        opening = row.closing
    return OregonSampledMedicareHorizon(history, tuple(rows))
