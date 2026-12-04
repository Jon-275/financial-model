"""Cent selection for cash candidates with dated California credit steps."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from functools import cache


@dataclass(frozen=True, slots=True)
class Cutoff:
    """A policy threshold and the Marketplace MAGI used to locate it."""

    value: float
    marketplace_magi: float
    is_higher: Callable[['CashQuote', float], bool]


@dataclass(frozen=True, slots=True)
class CashQuote:
    """Annual cash before tax, tax, premiums credited, and both income measures."""

    pre_tax_margin: float
    tax: float
    premium_credit: float
    marketplace_magi: float
    federal_agi: float

    @property
    def margin(self) -> float:
        """Use the same arithmetic as the final annual funding quote."""
        return self.pre_tax_margin - self.tax + self.premium_credit


def _last_cent(draw: float) -> int:
    """Return the largest cent request within the supplied balance."""
    return int(Decimal(str(draw)) * 100)


def _first_changed_cent(
    quote: Callable[[int], CashQuote], left: int, right: int, cutoff: Cutoff,
) -> int | None:
    """Locate and reprice the first cent assigned to the other side of a cutoff."""
    start, stop = quote(left), quote(right)
    higher = cutoff.is_higher
    value = cutoff.value
    first_side = higher(start, value)
    if first_side == higher(stop, value):
        return None
    # MAGI is affine here. Federal AGI was translated back through the taxable
    # Social Security schedule. Verify the guess against the actual tax quote.
    delta = stop.marketplace_magi - start.marketplace_magi
    if delta:
        estimated = left + (cutoff.marketplace_magi - start.marketplace_magi) * (right - left) / delta
        guess = min(right, max(left + 1, round(estimated)))
        if higher(quote(guess), value) == first_side:
            left = guess
        elif higher(quote(guess - 1), value) == first_side:
            return guess
        else:
            right = guess - 1
    while right - left > 1:
        mid = (right + left) // 2
        if higher(quote(mid), value) == first_side:
            left = mid
        else:
            right = mid
    return right


def _regions(
    quote: Callable[[int], CashQuote], capacity: int, structural: Iterable[float], cutoffs: Iterable[Cutoff],
) -> Iterable[tuple[int, int]]:
    """Yield ordered, disjoint intervals with monotone tax, receipts, and premium credit."""
    starts = sorted({0, capacity + 1, *(
        _last_cent(draw) + 1 for draw in structural if 0 <= draw < capacity / 100
    )})
    thresholds = tuple(cutoffs)
    for left, after in zip(starts, starts[1:]):
        right = after - 1
        fences = {left, after}
        for cutoff in thresholds:
            crossing = _first_changed_cent(quote, left, right, cutoff)
            if crossing is not None:
                fences.add(crossing)
        ordered = sorted(fences)
        yield from ((lo, end - 1) for lo, end in zip(ordered, ordered[1:]))


def select_funding_cent(
    quote_draw: Callable[[float], CashQuote], capacity: float, structural: Iterable[float],
    cutoffs: Iterable[Cutoff],
) -> tuple[float, float, bool]:
    """Return the earliest funded cent or the earliest draw at the best cash margin.

    On each supplied structural interval drawn cash is nondecreasing while
    the tax is monotone in either direction. The credit is monotone after the
    cutoff split. Combining separate endpoint bounds keeps the search valid
    even where the net cash margin has a turning point inside an interval.
    """
    @cache
    def quote(cent: int) -> CashQuote:
        """Reprice a representable cent once per conversion policy."""
        return quote_draw(cent / 100)

    final_cent = _last_cent(capacity)
    best_tick, best_margin = 0, quote(0).margin
    if best_margin >= 0:
        return 0.0, 0.0, True

    for left, right in _regions(quote, final_cent, structural, cutoffs):
        pending = [(left, right)]
        while pending:
            low, high = pending.pop()
            first, last = quote(low), quote(high)
            first_margin, last_margin = first.margin, last.margin
            if first_margin >= 0:
                return low / 100, (low - 1) / 100, True
            for tick, margin in ((low, first_margin), (high, last_margin)):
                if (margin, -tick) > (best_margin, -best_tick):
                    best_tick, best_margin = tick, margin
            if low == high:
                continue
            upper = last.pre_tax_margin - min(first.tax, last.tax) + max(first.premium_credit, last.premium_credit)
            if upper < min(best_margin, 0) or upper == best_margin < 0 and best_tick <= low:
                continue
            mid = (high + low) // 2
            pending.extend(((mid + 1, high), (low, mid)))

    # The last available fraction of a cent is eligible only as full liquidation.
    if capacity > final_cent / 100:
        final_margin = quote_draw(capacity).margin
        if final_margin >= 0:
            return capacity, final_cent / 100, True
        if final_margin > best_margin:
            return capacity, 0.0, False
    return best_tick / 100, 0.0, False
