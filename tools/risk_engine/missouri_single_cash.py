"""Search all eligible cent intervals for one restricted 2027 Missouri Single case."""

from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import replace
from decimal import Decimal
from functools import cache
from itertools import pairwise

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_cash_oracle import Missouri2027CashSettlement
from .missouri_funding import Missouri2027OwnerFundingQuote, MissouriFundingInputs, MissouriOwnerDraw, quote_missouri_2027_owner_draws
from .missouri_tax import _FEDERAL_DEDUCTION_BOUNDS, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_SINGLE_LIMIT
from .tax import TaxTables


_MAX_AGI = 200_000
_MAX_CASH_CENTS = 100_000_000


def _first_true(start: int, stop: int, predicate: Callable[[int], bool]) -> int:
    """Find the first true cent in a false-to-true interval, or its exclusive end."""
    while start < stop:
        middle = (start + stop) // 2
        if predicate(middle):
            stop = middle
        else:
            start = middle + 1
    return start


def _cash_spans(
    brackets: MissouriBracketForecast, ordinary: float, capacity: int,
    quote: Callable[[int], Missouri2027OwnerFundingQuote],
) -> Iterator[tuple[int, int]]:
    """Yield ascending cent spans without federal deduction or state-chart jumps."""
    cuts = {0, capacity + 1, min(capacity + 1, 100 * _PRIVATE_PENSION_CAP + 1)}
    phaseout_bounds = (_PRIVATE_PENSION_SINGLE_LIMIT, _PRIVATE_PENSION_SINGLE_LIMIT + _PRIVATE_PENSION_CAP)
    for bound in set(_FEDERAL_DEDUCTION_BOUNDS + phaseout_bounds):
        cuts.add(_first_true(0, capacity + 1, lambda cents, threshold=bound: ordinary + cents / 100 > threshold))

    def state_band(cents: int) -> int:
        """Choose the same inclusive Missouri bracket as the forecast quote."""
        taxable = quote(cents).missouri.tax.owner_taxable_income[0]
        return bisect_left(brackets.upper_bounds, Decimal(str(taxable)))

    for start, stop in pairwise(sorted(cuts)):
        first, last = state_band(start), state_band(stop - 1)
        boundaries = {start, stop}
        for band in range(min(first, last), max(first, last)):
            if first > last:
                past_band = _first_true(start, stop, lambda cents, edge=band: state_band(cents) <= edge)
            else:
                past_band = _first_true(start, stop, lambda cents, edge=band: state_band(cents) > edge)
            boundaries.add(past_band)
        yield from pairwise(sorted(boundaries))


def settle_missouri_2027_single_cash(
    brackets: MissouriBracketForecast, tables: TaxTables, income: MissouriFundingInputs,
    owner: MissouriOwnerDraw, *, cash_before_draw_cents: int, bills_due_cents: int,
) -> Missouri2027CashSettlement:
    """Find the first funded or earliest best-margin cent for one ordinary-income filer.

    Use owner 1, age 60–64, without a blindness or disability claim or pension. The initial
    income and accessible draw together may reach $200,000. Federal payroll
    tax may be supplied as a fixed amount. Cash and bills may each reach
    $1 million. Other income and adjustments must be zero. The existing quote prices each
    tested cent. The result reports how many distinct points were quoted.
    """
    if any(type(cents) is not int or not 0 <= cents <= _MAX_CASH_CENTS
           for cents in (cash_before_draw_cents, bills_due_cents)):
        raise ValueError('Supply cash and bills in nonnegative whole cents up to $1 million each.')
    if not isinstance(income, MissouriFundingInputs) or not isinstance(owner, MissouriOwnerDraw):
        raise ValueError('Supply the classified Missouri Single income and actual owner balances.')
    person = owner.income
    if not 60 <= person.age <= 64 or person.blind or person.social_security_disability:
        raise ValueError('The Missouri Single search requires an unblinded owner aged 60 to 64 without disability benefits.')
    if (owner.withdrawal or person.qualified_private_pension or income.qualified_dividends
            or income.investment_interest or income.social_security or income.hsa_contribution
            or income.payroll_tax > income.ordinary_income
            or person.federal_ordinary_before_social_security != income.ordinary_income):
        raise ValueError('The Missouri Single search requires matching ordinary income, no existing pension or draws, '
                         'and any fixed payroll tax within that income.')
    ordinary = Decimal(str(income.ordinary_income))
    capacity = int(Decimal(str(owner.accessible_balance)).scaleb(2))
    if ordinary + Decimal(capacity).scaleb(-2) > _MAX_AGI:
        raise ValueError(f'The Missouri Single search has a maximum of ${_MAX_AGI:,} of income plus accessible draws.')
    if ordinary != ordinary.quantize(Decimal('.01')):
        raise ValueError('Enter Missouri Single ordinary income in whole cents.')
    opening = quote_missouri_2027_owner_draws(brackets, 'Single', tables, income, (owner,))

    @cache
    def quote(cents: int) -> Missouri2027OwnerFundingQuote:
        """Cache the existing forecast quote for each distinct candidate."""
        if cents == 0:
            return opening
        proposed = replace(owner, withdrawal=cents / 100)
        return quote_missouri_2027_owner_draws(brackets, 'Single', tables, income, (proposed,))

    def margin(cents: int) -> Decimal:
        """Use the exhaustive oracle's unrounded cash comparison."""
        available = Decimal(cash_before_draw_cents + cents - bills_due_cents).scaleb(-2)
        return available - Decimal(str(quote(cents).current_tax_due))

    selected = 0
    best = margin(selected)
    if best < 0:
        for start, stop in _cash_spans(brackets, income.ordinary_income, capacity, quote):
            endpoint = stop - 1
            cash = margin(endpoint)
            if cash >= 0:
                selected = _first_true(start, stop, lambda cents: margin(cents) >= 0)
                break
            if cash > best:
                selected, best = endpoint, cash
    chosen_margin = margin(selected)
    return Missouri2027CashSettlement(
        1, cash_before_draw_cents, bills_due_cents, (selected,), chosen_margin, quote.cache_info().misses,
        quote(selected),
    )
