"""Select cash candidates on intervals with certified income and margin bounds."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .cash_precision import decimal_product, decimal_sum

Money = float | Decimal


@dataclass(frozen=True, slots=True)
class FundingCutoff:
    """An income threshold and a Marketplace MAGI hint used to locate it."""

    value: float
    magi_hint: float
    metric: Literal['federal_agi', 'marketplace_magi']
    inclusive: bool = True
    divisor: float = 1.0

    def is_higher(self, quote: 'CashQuote') -> bool:
        """Classify the actual quote using the rule's exact comparison."""
        income = getattr(quote, self.metric) / self.divisor
        return income >= self.value if self.inclusive else income > self.value


@dataclass(frozen=True, slots=True)
class CashQuote:
    """Annual cash before tax, tax, premiums credited, and both income measures."""

    pre_tax_margin: Money
    tax: Money
    premium_credit: Money
    marketplace_magi: float
    federal_agi: float

    @property
    def margin(self) -> Money:
        """Use the same arithmetic as the final annual funding quote."""
        return _after_tax(self.pre_tax_margin, self.tax, self.premium_credit)


def _after_tax(pre_tax: Money, tax: Money, credit: Money) -> Money:
    """Keep the exact cash bound or use the released scalar arithmetic."""
    if isinstance(pre_tax, Decimal):
        return decimal_sum(pre_tax, Decimal(str(tax)).copy_negate(), Decimal(str(credit)))
    if isinstance(tax, Decimal) or isinstance(credit, Decimal):
        raise TypeError('A scalar cash amount cannot be combined with an exact tax or credit.')
    return pre_tax - tax + credit


def _last_cent(draw: Money) -> int:
    """Return the largest cent request within the supplied balance."""
    if isinstance(draw, Decimal):
        return int(decimal_product(draw, Decimal(100)))
    return int(Decimal(str(draw)) * 100)


def _first_changed_cent(
    quote: Callable[[int], CashQuote], left: int, right: int, cutoff: FundingCutoff,
) -> int | None:
    """Locate and reprice the first cent assigned to the other side of a cutoff."""
    start, stop = quote(left), quote(right)
    higher = cutoff.is_higher
    first_side = higher(start)
    if first_side == higher(stop):
        return None
    # MAGI is affine here. Federal AGI was translated back through the taxable
    # Social Security schedule. Verify the guess against the actual tax quote.
    delta = stop.marketplace_magi - start.marketplace_magi
    if delta:
        estimated = left + (cutoff.magi_hint - start.marketplace_magi) * (right - left) / delta
        guess = min(right, max(left + 1, round(estimated)))
        if higher(quote(guess)) == first_side:
            left = guess
        elif higher(quote(guess - 1)) == first_side:
            return guess
        else:
            right = guess - 1
    while right - left > 1:
        mid = (right + left) // 2
        if higher(quote(mid)) == first_side:
            left = mid
        else:
            right = mid
    return right


def _regions(
    quote: Callable[[int], CashQuote], capacity: int, structural: Iterable[Money], cutoffs: Iterable[FundingCutoff],
) -> Iterable[tuple[int, int]]:
    """Yield ordered, disjoint intervals with monotone tax, receipts, and premium credit."""
    starts = sorted({0, capacity + 1, *(
        _last_cent(draw) + 1 for draw in structural if draw >= 0 and _last_cent(draw) < capacity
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
    quote_draw: Callable[[Money], CashQuote], capacity: Money, structural: Iterable[Money],
    cutoffs: Iterable[FundingCutoff], *, exhaustion_endpoints: Iterable[Money] = (),
) -> tuple[Money, Money, bool]:
    """Return the earliest funded cent or the earliest draw at the best cash margin.

    On each supplied structural interval drawn cash is nondecreasing while
    the tax is monotone in either direction. The credit is monotone after the
    cutoff split. Combining separate endpoint bounds keeps the search valid
    even where the net cash margin has a turning point inside an interval.
    """
    def amount(cent: int) -> Money:
        """Keep cent and fractional liquidation requests distinct when using exact cash."""
        return Decimal(f'{cent}e-2') if isinstance(capacity, Decimal) else cent / 100

    def quote(cent: int) -> CashQuote:
        """Price a representable cent. A quote is a pure function of its draw, so none is remembered."""
        return quote_draw(amount(cent))

    best_tick, best_margin = 0, quote(0).margin
    if best_margin >= 0:
        return amount(0), amount(0), True

    partial = sorted({point for point in exhaustion_endpoints
                      if 0 < point < capacity and point != amount(_last_cent(point))})
    endpoint_margins = {point: quote_draw(point).margin for point in partial}
    first_funded = next((point for point in partial if endpoint_margins[point] >= 0), None)
    final_cent = _last_cent(capacity if first_funded is None else first_funded)

    def prior(draw: Money, lower_cent: int) -> Money:
        """Keep a permitted fractional endpoint in the lower-bound evidence."""
        return max((amount(lower_cent), *(point for point in partial if point < draw)))

    for left, right in _regions(quote, final_cent, structural, cutoffs):
        pending = [(left, right)]
        while pending:
            low, high = pending.pop()
            first, last = quote(low), quote(high)
            first_margin, last_margin = first.margin, last.margin
            if first_margin >= 0:
                return amount(low), prior(amount(low), low - 1), True
            for tick, margin in ((low, first_margin), (high, last_margin)):
                if (margin, -tick) > (best_margin, -best_tick):
                    best_tick, best_margin = tick, margin
            if low == high:
                continue
            upper = _after_tax(last.pre_tax_margin, min(first.tax, last.tax), max(first.premium_credit, last.premium_credit))
            if upper < min(best_margin, 0) or upper == best_margin < 0 and best_tick <= low:
                continue
            mid = (high + low) // 2
            pending.extend(((mid + 1, high), (low, mid)))

    if first_funded is not None:
        return first_funded, prior(first_funded, final_cent), True

    # Include exact exhaustion when one or more balances contain a fractional cent.
    best_draw = amount(best_tick)
    for point, margin in endpoint_margins.items():
        if margin > best_margin or margin == best_margin and point < best_draw:
            best_draw, best_margin = point, margin
    if capacity > amount(final_cent):
        final_margin = quote_draw(capacity).margin
        if final_margin >= 0:
            return capacity, prior(capacity, final_cent), True
        if final_margin > best_margin:
            return capacity, amount(0), False
    return best_draw, amount(0), False
