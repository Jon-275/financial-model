"""Search a guarded Missouri Joint cash case in a caller-chosen owner order."""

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
from .missouri_tax import (
    _FEDERAL_DEDUCTION_BOUNDS, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_COMBINED_LIMIT, _primary_income_percent,
)
from .missouri_tax_forecast import MissouriAgedYearPolicy, MissouriFundingBasis
from .tax import TaxTables


def _joint_spans(
    brackets: MissouriBracketForecast, first_limit: int, capacity: int,
    quote: Callable[[int], MissouriOwnerFundingQuote],
) -> Iterator[tuple[int, int]]:
    """Split at changes in draw owner, deductions, rounded share and either tax band."""
    end = capacity + 1
    pension_cut = 100 * _PRIVATE_PENSION_CAP + 1
    # Keep zero separate. With zero AGI the rounded share has no denominator.
    cuts = {0, 1, end, first_limit + 1, min(end, pension_cut), min(end, first_limit + pension_cut)}

    def agi(cents: int) -> float:
        """Match the Missouri quote's own addition across the two allocated AGIs."""
        return sum(quote(cents).missouri.tax.owner_adjusted_gross_income)

    for bound in sorted(set((*_FEDERAL_DEDUCTION_BOUNDS, _PRIVATE_PENSION_COMBINED_LIMIT))):
        cuts.add(first_true(0, end, lambda cents, threshold=bound: agi(cents) > threshold))

    def primary_share(cents: int) -> int:
        """Read the actual quote's rounded allocation, even when taxable income is zero."""
        return _primary_income_percent(quote(cents).missouri.tax.owner_adjusted_gross_income)

    def band(cents: int, owner_index: int) -> int:
        """Apply the chart's inclusive upper bounds to one owner's taxable share."""
        taxed = quote(cents).missouri.tax.owner_taxable_income[owner_index]
        return bisect_left(brackets.upper_bounds, Decimal(str(taxed)))

    for lo, hi in pairwise(sorted(cuts)):
        for share_lo, share_hi in band_spans(lo, hi, primary_share):
            for primary_lo, primary_hi in band_spans(share_lo, share_hi, lambda cents: band(cents, 0)):
                yield from band_spans(primary_lo, primary_hi, lambda cents: band(cents, 1))


def settle_missouri_2027_joint_cash(
    brackets: MissouriBracketForecast, tables: TaxTables, income: MissouriFundingInputs,
    owners: tuple[MissouriOwnerDraw, MissouriOwnerDraw], *, first_owner: int,
    cash_before_draw_cents: int, bills_due_cents: int,
    cash_adjustment: Decimal = Decimal(0), capture_intervals: bool = False,
) -> Missouri2027CashSettlement:
    """Use the existing 2027 Joint entry point with an explicit 2027 chart."""
    if not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Supply an explicit Missouri 2027 bracket forecast.')
    return _settle_missouri_joint_cash(
        brackets, tables, income, owners, first_owner=first_owner,
        cash_before_draw_cents=cash_before_draw_cents, bills_due_cents=bills_due_cents,
        cash_adjustment=cash_adjustment, capture_intervals=capture_intervals,
    )


def _settle_missouri_joint_cash(
    basis: MissouriFundingBasis, tables: TaxTables, income: MissouriFundingInputs,
    owners: tuple[MissouriOwnerDraw, MissouriOwnerDraw], *, first_owner: int,
    cash_before_draw_cents: int, bills_due_cents: int,
    cash_adjustment: Decimal = Decimal(0), capture_intervals: bool = False, minimum_draw_cents: int = 0,
) -> Missouri2027CashSettlement:
    """Find the first funded or earliest best-margin cent for a restricted Joint plan.

    Supply both owners' ordinary income without separate pensions, disability
    or blindness claims. Ages must be 60 to 66, with confirmation for ages 65 to 66.
    Total income plus accessible
    draws may reach $200,000. Cash and bills may each reach $1 million. Use
    the specified first owner's accessible whole cents before the other owner's.
    Prior cash net of liabilities is supplied in unrounded dollars. This is
    a one-year diagnostic with the existing Missouri forecast quote.
    """
    if any(type(cents) is not int or not 0 <= cents <= MAX_CASH_CENTS
           for cents in (cash_before_draw_cents, bills_due_cents)):
        raise ValueError('Supply cash and bills in nonnegative whole cents up to $1 million each.')
    require_cash_adjustment(cash_adjustment)
    if not isinstance(income, MissouriFundingInputs) or not isinstance(owners, tuple) or len(owners) != 2:
        raise ValueError('Supply classified Missouri Joint income and two actual owner records.')
    if (not all(isinstance(owner, MissouriOwnerDraw) for owner in owners)
            or tuple(owner.owner_number for owner in owners) != (1, 2)
            or type(first_owner) is not int or first_owner not in (1, 2)):
        raise ValueError('Supply Missouri Joint owners 1 and 2 in filer order and choose the first owner explicitly.')
    maximum_age = 68 if isinstance(basis, MissouriAgedYearPolicy) else 66
    if any(not 60 <= owner.income.age <= maximum_age or owner.income.blind or owner.income.social_security_disability
           for owner in owners):
        raise ValueError(f'The Missouri Joint search requires both owners to be 60 to {maximum_age} without blindness or disability.')
    if (any(owner.withdrawal or owner.income.qualified_private_pension for owner in owners)
            or any((income.qualified_dividends, income.investment_interest, income.social_security, income.hsa_contribution))
            or income.payroll_tax > income.ordinary_income):
        raise ValueError('The Missouri Joint search requires ordinary income, no existing pensions or draws, '
                         'and any fixed payroll tax within that income.')
    ordinary = Decimal(str(income.ordinary_income))
    allocated = tuple(Decimal(str(owner.income.federal_ordinary_before_social_security)) for owner in owners)
    limits = tuple(int(Decimal(str(owner.accessible_balance)).scaleb(2)) for owner in owners)
    capacity = sum(limits)
    if ordinary + Decimal(capacity).scaleb(-2) > MAX_AGI:
        raise ValueError(f'The Missouri Joint search has a maximum of ${MAX_AGI:,} of income plus accessible draws.')
    if sum(allocated) != ordinary or any(amount != amount.quantize(Decimal('.01')) for amount in (ordinary, *allocated)):
        raise ValueError('Missouri Joint ordinary income must match the two owner amounts exactly in whole cents.')
    opening = _quote_missouri_forecast_owner_draws(basis, 'MFJ', tables, income, owners)
    chart = basis if isinstance(basis, MissouriBracketForecast) else basis.state_chart
    first_limit = limits[first_owner - 1]
    if type(minimum_draw_cents) is not int or not 0 <= minimum_draw_cents <= first_limit:
        raise ValueError('The required draw exceeds the first owner’s accessible whole cents.')
    if minimum_draw_cents and limits[2 - first_owner]:
        raise ValueError('The required draw search uses one traditional account owner.')

    def draws(cents: int) -> tuple[int, int]:
        """Keep the owner-specific cent counts in the original filer order."""
        first = min(first_limit, cents)
        remainder = cents - first
        return (first, remainder) if first_owner == 1 else (remainder, first)

    @cache
    def quote(cents: int) -> MissouriOwnerFundingQuote:
        """Cache each distinct policy quote used to locate the boundaries."""
        if cents == 0:
            return opening
        changes = tuple(replace(owner, withdrawal=draw / 100) for owner, draw in zip(owners, draws(cents), strict=True))
        return _quote_missouri_forecast_owner_draws(basis, 'MFJ', tables, income, changes)

    def margin(cents: int) -> Decimal:
        """Use the unrounded, current-tax cash comparison of the exhaustive oracle."""
        return quote(cents).cash_margin(cash_before_draw_cents + cents - bills_due_cents, cash_adjustment=cash_adjustment)

    evidence: list[CashIntervalEvidence] = []
    selected, selected_margin = select_cash_cent(
        _joint_spans(chart, first_limit, capacity, quote), margin, evidence=evidence if capture_intervals else None,
        minimum_cents=minimum_draw_cents,
    )
    return Missouri2027CashSettlement(
        first_owner, cash_before_draw_cents, bills_due_cents, draws(selected), selected_margin,
        quote.cache_info().misses, quote(selected), cash_adjustment=cash_adjustment, intervals=tuple(evidence),
    )
