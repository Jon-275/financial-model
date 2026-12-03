"""Independently price a reviewed Oregon Medicare year after exact IRA depletion."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor, isfinite
from decimal import Decimal

from .oregon_actual_paths import (
    CombinedOregonPath, MarketYear, SettledMarketYear, _observed_cpi, _opening, _rate, settle_oregon_path,
)
from .oregon_calendar import OregonPolicyCalendar
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .tax import TaxInputs, TaxTables


_REVIEWED_MEDICARE_LIMITS = (109_000, 137_000, 171_000, 205_000, 500_000)


@dataclass(frozen=True, slots=True)
class OregonMedicareCash:
    """Confirm full-year Medicare and medical and living costs in opening-year dollars."""

    coverage_months: int
    living: Decimal
    premium: Decimal
    other_healthcare: Decimal


@dataclass(frozen=True, slots=True)
class OregonMedicareSettlement:
    """Keep the selected at-cost payment and the exact next-year cash balances."""

    funding_tax: OregonFundingTax
    brokerage_draw: Fraction
    closing_brokerage: Fraction
    closing_basis: Fraction
    unpaid_tax: Fraction
    unpaid_spending: Fraction


@dataclass(frozen=True, slots=True)
class OregonMedicareContinuation:
    """Bind the 2029 settlement to the reviewed lookback and the same path's 2028 close."""

    history: tuple[SettledMarketYear, ...]
    opening_brokerage: Fraction
    opening_basis: Fraction
    opening_unpaid_tax: Fraction
    opening_unpaid_spending: Fraction
    lookback_magi: Fraction
    price: Fraction
    medical: Fraction
    annual: OregonMedicareSettlement


def _require_zero_surcharge(
    tables: TaxTables, magi: Fraction, price: Fraction, first_cpi: Fraction, *, year: int = 2029, filing: str = 'Single',
) -> None:
    """Apply the detailed Medicare thresholds to the selected path's actual lookback."""
    limits = tuple(tables._cells.get(f'B{row}') for row in range(183, 188))
    bottom = tables._cells.get('E89')
    if (filing not in ('Single', 'MFJ') or type(bottom) not in (int, float) or bottom != 0
            or any(type(limit) not in (int, float) for limit in limits) or limits != _REVIEWED_MEDICARE_LIMITS):
        raise ValueError('Supply the verified Medicare surcharge table with a zero first tier.')

    def threshold(amount: float, factor: Fraction) -> int:
        """Round the applicable indexed limit to the nearest $1,000."""
        return 1000 * floor(Fraction(str(amount)) * factor / 1000 + Fraction(1, 2))

    top_index = max(Fraction(1), price / (1 + first_cpi))
    ordinary_multiple, top_multiple = (2, Fraction(3, 2)) if filing == 'MFJ' else (1, Fraction(1))
    if (any(magi > ordinary_multiple * threshold(limit, price) for limit in limits[:-1])
            or magi >= top_multiple * threshold(limits[-1], top_index)):
        raise ValueError(f'The {year} continuation requires no Medicare surcharge on the actual {year - 2} return.')


def _medicare_inputs(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash, *, sampled: bool = False,
) -> tuple[Fraction, Fraction, Fraction]:
    """Check the existing Single Medicare assumptions before settling either IRA route."""
    if type(sampled) is not bool:
        raise ValueError('Choose fixed or sampled Oregon Medicare observations explicitly.')
    if (not isinstance(plan, CombinedOregonPath) or plan.filing != 'Single'
            or plan.primary_opening_age != 62):
        raise ValueError('Use the retired Single Oregon profile at age 65 in 2029.')
    if (type(market) is not tuple or len(market) != 3 or any(not isinstance(row, MarketYear) for row in market)
            or type(market[-1].year) is not int or market[-1].year != 2029):
        raise ValueError('Supply the two Marketplace years followed by the actual 2029 market row.')
    living, medical = _medical_costs(costs, 2029)
    return living, medical, _retired_ira_return(market[-1], sampled=sampled)


def _medical_costs(costs: OregonMedicareCash, year: int) -> tuple[Fraction, Fraction]:
    """Confirm full existing coverage and separate nominal cash inputs."""
    if not isinstance(costs, OregonMedicareCash) or type(costs.coverage_months) is not int or costs.coverage_months != 12:
        raise ValueError(f'Confirm twelve months of {year} Medicare coverage.')
    living = _opening(costs.living, 'Medicare-year living costs')
    premium = _opening(costs.premium, 'Medicare premium')
    other_health = _opening(costs.other_healthcare, 'other medical costs')
    if premium <= 0:
        raise ValueError('Supply the approved full-year Medicare premium.')
    return living, premium + other_health


def _retired_ira_return(current: MarketYear, *, sampled: bool) -> Fraction:
    """Use the signed return only for the sole eligible traditional account."""
    if (len(current.returns) != 4
            or any(type(rate) not in (int, float) or not isfinite(rate) for rate in current.returns)
            or any(current.returns[i] != 0 for i in (0, 2, 3))):
        raise ValueError('Require at-cost Oregon brokerage cash and no other funded investment accounts.')
    if sampled and not -1 <= current.returns[1] <= 1:
        raise ValueError(f'Use an Oregon {current.year} IRA return from -100% to 100%.')
    return Fraction(current.returns[1]) if sampled else _rate(current.returns[1], f'{current.year} IRA return', -1)


def _medicare_pricer(
    market: tuple[MarketYear, ...], history: tuple[SettledMarketYear, ...],
    tables: TaxTables, calendar: OregonPolicyCalendar, *, plan: CombinedOregonPath | None = None,
) -> tuple[OregonCandidatePricer, Fraction, Fraction]:
    """Bind 2029 income policy and no IRMAA to the actual settled 2027 lookback."""
    calendar.require_coverage(2027, 2029)
    if plan is None:
        first_cpi = _rate(market[0].inflation, 'opening inflation', 0)
        price = (1 + first_cpi) ** 2 * (1 + _rate(market[-1].inflation, '2029 inflation', 0))
        lookback = Fraction(str(history[0].funding.tax.federal.agi))
        federal_inflation, federal_factor = float(first_cpi), float(price)
    else:
        opening_path, last_path = history[0].sampled_cpi, history[-1].sampled_cpi
        if opening_path is None or last_path is None:
            raise ValueError('Supply the settled sampled Oregon Medicare lookback and prior cash path.')
        first_cpi = opening_path.rate
        price = last_path.price_index * (1 + _observed_cpi(market[-1].inflation))
        ordinary = _opening(plan.dated_cash[0].ordinary, 'lookback income') * opening_path.price_index
        lookback = ordinary + history[0].quote.exact_traditional_draw
        # The published federal basis already includes 2027's inflation.
        federal_inflation, federal_factor = 0., float(price / (1 + first_cpi))
    _require_zero_surcharge(tables, lookback, price, first_cpi)
    pricer = _dated_pricer(2029, 65, tables, calendar, federal_inflation, federal_factor)
    return pricer, price, lookback


def _dated_pricer(year: int, age: int, tables: TaxTables, calendar: OregonPolicyCalendar,
                  federal_inflation: float, federal_factor: float, *, filing: str = 'Single',
                  spouse_age: int | None = None) -> OregonCandidatePricer:
    """Supply the dated federal and Oregon quotes with zero ACA and ordinary income."""
    federal = tables.for_year(year, federal_inflation, federal_factor, filing, age, spouse_age or 0)
    dated = calendar.for_year(year, federal_tax=federal)
    return OregonCandidatePricer(year=year, filing_status=filing, federal_tax=federal, income=TaxInputs(0),
                                 primary_age=age, spouse_age=spouse_age, aca_actual=0, aca_benchmark=0, aca_fpl=0,
                                 income_forecast=dated.income_forecast)


def continue_after_ira_depletion(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash, *,
    tables: TaxTables, calendar: OregonPolicyCalendar, sampled: bool = False,
) -> OregonMedicareContinuation:
    """Continue a retired Single resident at 65 with no new income or IRA activity.

    Use sampled to retain all three observed price changes and exact lookback income.
    """
    living, medical_opening, _ = _medicare_inputs(plan, market, costs, sampled=sampled)
    history = settle_oregon_path(plan, market[:2], tables=tables, calendar=calendar,
                                 sampled_cpi=sampled, sampled_ira=sampled)
    previous = history[-1]
    if previous.closing_ira != 0:
        raise ValueError('Use a verified 2028 close with exactly zero IRA balance.')
    pricer, price, lookback = _medicare_pricer(market, history, tables, calendar, plan=plan if sampled else None)
    quote = pricer.price(traditional_draw=0, conversion=0, realized_gain=0)
    tax_due = previous.unpaid_tax + Fraction(str(quote.tax_due))
    medical = medical_opening * price
    expenses = previous.unpaid_spending + living * price + medical
    draw = min(previous.closing_brokerage, Fraction(ceil((tax_due+expenses)*100), 100))
    tax_paid = min(draw, tax_due)
    expenses_paid = min(draw - tax_paid, expenses)
    closing = previous.closing_brokerage - tax_paid - expenses_paid
    annual = OregonMedicareSettlement(
        quote, draw, closing, closing, tax_due - tax_paid, expenses - expenses_paid,
    )
    return OregonMedicareContinuation(
        history, previous.closing_brokerage, previous.closing_brokerage, previous.unpaid_tax,
        previous.unpaid_spending, lookback, price, medical, annual,
    )
