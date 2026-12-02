"""Exhaust a small, fixed-order search for the 2027 Missouri cash diagnostic."""

from dataclasses import dataclass, replace
from decimal import Decimal

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_cash_intervals import CashIntervalEvidence, require_cash_adjustment
from .missouri_funding import (
    Missouri2027OwnerFundingQuote, MissouriFundingInputs, MissouriOwnerDraw, quote_missouri_2027_owner_draws,
)
from .tax import TaxTables


_MAX_ACCESSIBLE_CENTS = 10_000


@dataclass(frozen=True, slots=True)
class MissouriCashSettlement:
    """Hold the selected draw, unrounded cash margin and search evidence."""

    first_owner: int
    cash_before_draw_cents: int
    bills_due_cents: int
    owner_draw_cents: tuple[int, ...]
    cash_margin: Decimal
    candidates_checked: int
    quote: Missouri2027OwnerFundingQuote
    cash_adjustment: Decimal = Decimal(0)
    intervals: tuple[CashIntervalEvidence, ...] = ()

    @property
    def funded(self) -> bool:
        """Report whether all due cash is available at the chosen draw."""
        return self.cash_margin >= 0

    @property
    def unpaid(self) -> Decimal:
        """Report the unpaid amount in dollars without rounding it to cents."""
        return max(Decimal(0), -self.cash_margin)


Missouri2027CashSettlement = MissouriCashSettlement


def settle_missouri_2027_cash(
    brackets: MissouriBracketForecast, filing: str, tables: TaxTables, income: MissouriFundingInputs,
    owners: tuple[MissouriOwnerDraw, ...], *, first_owner: int, cash_before_draw_cents: int, bills_due_cents: int,
    cash_adjustment: Decimal = Decimal(0),
) -> Missouri2027CashSettlement:
    """Choose the first funded cent or the earliest cent with the best margin.

    Cash is measured before federal and Missouri tax and before the draw.
    Bills exclude the tax priced by the quote. Supply each actual accessible
    balance and start with zero draws. Search at most $100 of accessible
    whole cents, exhausting the specified first owner's cents before using the
    second owner's. Prior cash net of liabilities is supplied separately in
    unrounded dollars. This is an oracle for one fixed draw order and one cash year.
    """
    if any(type(cents) is not int or cents < 0 for cents in (cash_before_draw_cents, bills_due_cents)):
        raise ValueError('Supply cash and bills in nonnegative cents.')
    require_cash_adjustment(cash_adjustment)
    opening = quote_missouri_2027_owner_draws(brackets, filing, tables, income, owners)
    if type(first_owner) is not int or first_owner not in range(1, len(owners) + 1):
        raise ValueError('Choose an actual first owner for the Missouri cash search.')
    if any(owner.withdrawal != 0 for owner in owners):
        raise ValueError('Start the Missouri cash search with zero proposed withdrawals.')
    limits = tuple(int(Decimal(str(owner.accessible_balance)).scaleb(2)) for owner in owners)
    capacity = sum(limits)
    if capacity > _MAX_ACCESSIBLE_CENTS:
        raise ValueError(f'The Missouri cash oracle has a maximum of {_MAX_ACCESSIBLE_CENTS} accessible cents.')

    def margin(cents: int, quote: Missouri2027OwnerFundingQuote) -> Decimal:
        """Price remaining cash after bills and current tax without cash rounding."""
        return quote.cash_margin(cash_before_draw_cents + cents - bills_due_cents, cash_adjustment=cash_adjustment)

    best = Missouri2027CashSettlement(
        first_owner, cash_before_draw_cents, bills_due_cents, (0,) * len(owners), margin(0, opening), 1, opening,
        cash_adjustment=cash_adjustment,
    )
    if best.funded:
        return best

    first_limit = limits[first_owner - 1]
    for total in range(1, capacity + 1):
        first = min(total, first_limit)
        amounts = tuple(first if owner.owner_number == first_owner else total - first for owner in owners)
        proposed = tuple(replace(owner, withdrawal=cents / 100) for owner, cents in zip(owners, amounts, strict=True))
        quote = quote_missouri_2027_owner_draws(brackets, filing, tables, income, proposed)
        trial = replace(best, owner_draw_cents=amounts, cash_margin=margin(total, quote),
                        candidates_checked=total + 1, quote=quote)
        if trial.funded:
            return trial
        if trial.cash_margin > best.cash_margin:
            best = trial
    return replace(best, candidates_checked=capacity + 1)
