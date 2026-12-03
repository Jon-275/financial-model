"""Search eligible cent intervals for a restricted Missouri Single case."""

from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import replace
from decimal import Decimal
from functools import cache
from itertools import pairwise

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_cash_intervals import (
    MAX_AGI, MAX_CASH_CENTS, CashIntervalEvidence, band_spans, first_true, require_cash_adjustment, select_cash_cent,
)
from .missouri_cash_oracle import Missouri2027CashSettlement
from .missouri_funding import (
    MissouriOwnerFundingQuote, MissouriFundingInputs, MissouriOwnerDraw, _quote_missouri_forecast_owner_draws,
)
from .missouri_tax import _FEDERAL_DEDUCTION_BOUNDS, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_SINGLE_LIMIT
from .missouri_tax_forecast import MissouriAgedYearPolicy, MissouriFundingBasis
from .tax import TaxTables


def _cash_spans(
    brackets: MissouriBracketForecast, ordinary: float, capacity: int,
    quote: Callable[[int], MissouriOwnerFundingQuote],
) -> Iterator[tuple[int, int]]:
    """Yield ascending cent spans without federal deduction or state-chart jumps."""
    cuts = {0, capacity + 1, min(capacity + 1, 100 * _PRIVATE_PENSION_CAP + 1)}
    phaseout_bounds = (_PRIVATE_PENSION_SINGLE_LIMIT, _PRIVATE_PENSION_SINGLE_LIMIT + _PRIVATE_PENSION_CAP)
    for bound in set(_FEDERAL_DEDUCTION_BOUNDS + phaseout_bounds):
        cuts.add(first_true(0, capacity + 1, lambda cents, threshold=bound: ordinary + cents / 100 > threshold))

    def state_band(cents: int) -> int:
        """Choose the same inclusive Missouri bracket as the forecast quote."""
        taxable = quote(cents).missouri.tax.owner_taxable_income[0]
        return bisect_left(brackets.upper_bounds, Decimal(str(taxable)))

    for start, stop in pairwise(sorted(cuts)):
        yield from band_spans(start, stop, state_band)


def settle_missouri_2027_single_cash(
    brackets: MissouriBracketForecast, tables: TaxTables, income: MissouriFundingInputs,
    owner: MissouriOwnerDraw, *, cash_before_draw_cents: int, bills_due_cents: int,
    cash_adjustment: Decimal = Decimal(0), capture_intervals: bool = False,
) -> Missouri2027CashSettlement:
    """Use the existing 2027 Single entry point with an explicit 2027 chart."""
    if not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Supply an explicit Missouri 2027 bracket forecast.')
    return _settle_missouri_single_cash(
        brackets, tables, income, owner, cash_before_draw_cents=cash_before_draw_cents, bills_due_cents=bills_due_cents,
        cash_adjustment=cash_adjustment, capture_intervals=capture_intervals,
    )


def _settle_missouri_single_cash(
    basis: MissouriFundingBasis, tables: TaxTables, income: MissouriFundingInputs,
    owner: MissouriOwnerDraw, *, cash_before_draw_cents: int, bills_due_cents: int,
    cash_adjustment: Decimal = Decimal(0), capture_intervals: bool = False, minimum_draw_cents: int = 0,
) -> Missouri2027CashSettlement:
    """Find the first funded or earliest best-margin cent under the dated forecast.

    Use owner 1, age 60–66, without a blindness or disability claim or pension. Confirm
    senior eligibility at ages 65–66, with ordinary income at least $25,000. The initial
    income and accessible draw together may reach $200,000. Federal payroll
    tax may be supplied as a fixed amount. Cash and bills may each reach
    $1 million. Other income and adjustments must be zero. The existing quote prices each
    tested cent. Prior cash net of liabilities is supplied in unrounded dollars.
    The result reports how many distinct points were quoted.
    """
    if any(type(cents) is not int or not 0 <= cents <= MAX_CASH_CENTS
           for cents in (cash_before_draw_cents, bills_due_cents)):
        raise ValueError('Supply cash and bills in nonnegative whole cents up to $1 million each.')
    require_cash_adjustment(cash_adjustment)
    if not isinstance(income, MissouriFundingInputs) or not isinstance(owner, MissouriOwnerDraw):
        raise ValueError('Supply the classified Missouri Single income and actual owner balances.')
    person = owner.income
    maximum_age = 68 if isinstance(basis, MissouriAgedYearPolicy) else 66
    if not 60 <= person.age <= maximum_age or person.blind or person.social_security_disability:
        raise ValueError(f'The Missouri Single search requires an unblinded owner aged 60 to {maximum_age} without disability benefits.')
    if (owner.withdrawal or person.qualified_private_pension or income.qualified_dividends
            or income.investment_interest or income.social_security or income.hsa_contribution
            or income.payroll_tax > income.ordinary_income
            or person.federal_ordinary_before_social_security != income.ordinary_income):
        raise ValueError('The Missouri Single search requires matching ordinary income, no existing pension or draws, '
                         'and any fixed payroll tax within that income.')
    ordinary = Decimal(str(income.ordinary_income))
    capacity = int(Decimal(str(owner.accessible_balance)).scaleb(2))
    if type(minimum_draw_cents) is not int or not 0 <= minimum_draw_cents <= capacity:
        raise ValueError('The required draw exceeds the owner’s accessible whole cents.')
    if ordinary + Decimal(capacity).scaleb(-2) > MAX_AGI:
        raise ValueError(f'The Missouri Single search has a maximum of ${MAX_AGI:,} of income plus accessible draws.')
    if ordinary != ordinary.quantize(Decimal('.01')):
        raise ValueError('Enter Missouri Single ordinary income in whole cents.')
    opening = _quote_missouri_forecast_owner_draws(basis, 'Single', tables, income, (owner,))
    chart = basis if isinstance(basis, MissouriBracketForecast) else basis.state_chart

    @cache
    def quote(cents: int) -> MissouriOwnerFundingQuote:
        """Cache the existing forecast quote for each distinct candidate."""
        if cents == 0:
            return opening
        proposed = replace(owner, withdrawal=cents / 100)
        return _quote_missouri_forecast_owner_draws(basis, 'Single', tables, income, (proposed,))

    def margin(cents: int) -> Decimal:
        """Use the exhaustive oracle's unrounded cash comparison."""
        return quote(cents).cash_margin(cash_before_draw_cents + cents - bills_due_cents, cash_adjustment=cash_adjustment)

    evidence: list[CashIntervalEvidence] = []
    selected, chosen_margin = select_cash_cent(
        _cash_spans(chart, income.ordinary_income, capacity, quote), margin,
        evidence=evidence if capture_intervals else None, minimum_cents=minimum_draw_cents,
    )
    return Missouri2027CashSettlement(
        1, cash_before_draw_cents, bills_due_cents, (selected,), chosen_margin, quote.cache_info().misses,
        quote(selected), cash_adjustment=cash_adjustment, intervals=tuple(evidence),
    )
