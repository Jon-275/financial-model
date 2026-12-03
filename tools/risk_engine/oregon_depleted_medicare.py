"""Independently price a reviewed Oregon Medicare year after exact IRA depletion."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor, isfinite
from decimal import Decimal

from .oregon_actual_paths import CombinedOregonPath, MarketYear, SettledMarketYear, _opening, _rate, settle_oregon_path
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


def _require_zero_surcharge(tables: TaxTables, magi: Fraction, price: Fraction, first_cpi: Fraction) -> None:
    """Apply the detailed Medicare thresholds to the selected path's actual lookback."""
    limits = tuple(tables._cells.get(f'B{row}') for row in range(183, 188))
    bottom = tables._cells.get('E89')
    if (type(bottom) not in (int, float) or bottom != 0
            or any(type(limit) not in (int, float) for limit in limits) or limits != _REVIEWED_MEDICARE_LIMITS):
        raise ValueError('Supply the verified Medicare surcharge table with a zero first tier.')

    def threshold(amount: float, factor: Fraction) -> int:
        """Round the applicable indexed limit to the nearest $1,000."""
        return 1000 * floor(Fraction(str(amount)) * factor / 1000 + Fraction(1, 2))

    top_index = max(Fraction(1), price / (1 + first_cpi))
    if (any(magi > threshold(limit, price) for limit in limits[:-1])
            or magi >= threshold(limits[-1], top_index)):
        raise ValueError('The 2029 continuation requires no Medicare surcharge on the actual 2027 return.')


def _medicare_inputs(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash,
) -> tuple[Fraction, Fraction, Fraction]:
    """Check the existing Single Medicare assumptions before settling either IRA route."""
    if (not isinstance(plan, CombinedOregonPath) or plan.filing != 'Single'
            or plan.primary_opening_age != 62):
        raise ValueError('Use the retired Single Oregon profile at age 65 in 2029.')
    if (type(market) is not tuple or len(market) != 3 or any(not isinstance(row, MarketYear) for row in market)
            or type(market[-1].year) is not int or market[-1].year != 2029):
        raise ValueError('Supply the two Marketplace years followed by the actual 2029 market row.')
    if not isinstance(costs, OregonMedicareCash) or type(costs.coverage_months) is not int or costs.coverage_months != 12:
        raise ValueError('Confirm twelve months of 2029 Medicare coverage.')
    living = _opening(costs.living, 'Medicare-year living costs')
    premium = _opening(costs.premium, 'Medicare premium')
    other_health = _opening(costs.other_healthcare, 'other medical costs')
    if premium <= 0:
        raise ValueError('Supply the approved full-year Medicare premium.')
    current = market[-1]
    if (len(current.returns) != 4
            or any(type(rate) not in (int, float) or not isfinite(rate) for rate in current.returns)
            or any(current.returns[i] != 0 for i in (0, 2, 3))):
        raise ValueError('Require at-cost Oregon brokerage cash and no other funded investment accounts.')
    ira_return = _rate(current.returns[1], '2029 IRA return', -1)
    return living, premium + other_health, ira_return


def _medicare_pricer(
    market: tuple[MarketYear, ...], history: tuple[SettledMarketYear, ...],
    tables: TaxTables, calendar: OregonPolicyCalendar,
) -> tuple[OregonCandidatePricer, Fraction, Fraction]:
    """Bind 2029 income policy and no IRMAA to the actual settled 2027 lookback."""
    calendar.require_coverage(2027, 2029)
    first_cpi = _rate(market[0].inflation, 'opening inflation', 0)
    price = (1 + first_cpi) ** 2 * (1 + _rate(market[-1].inflation, '2029 inflation', 0))
    lookback = Fraction(str(history[0].funding.tax.federal.agi))
    _require_zero_surcharge(tables, lookback, price, first_cpi)

    federal = tables.for_year(2029, float(first_cpi), float(price), 'Single', 65, 0)
    dated = calendar.for_year(2029, federal_tax=federal)
    pricer = OregonCandidatePricer(
        year=2029, filing_status='Single', federal_tax=federal, income=TaxInputs(0), primary_age=65,
        aca_actual=0, aca_benchmark=0, aca_fpl=0, income_forecast=dated.income_forecast,
    )
    return pricer, price, lookback


def continue_after_ira_depletion(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash, *,
    tables: TaxTables, calendar: OregonPolicyCalendar,
) -> OregonMedicareContinuation:
    """Continue a retired Single resident at 65 with no new income or IRA activity."""
    living, medical_opening, _ = _medicare_inputs(plan, market, costs)
    history = settle_oregon_path(plan, market[:2], tables=tables, calendar=calendar)
    previous = history[-1]
    if previous.closing_ira != 0:
        raise ValueError('Use a verified 2028 close with exactly zero IRA balance.')
    pricer, price, lookback = _medicare_pricer(market, history, tables, calendar)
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
