"""Select one Missouri cash draw across independently certified margin ranges."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from itertools import pairwise

from .missouri_cash_intervals import first_true


@dataclass(frozen=True, slots=True)
class CashMarginInterval:
    """Describe a half-open interval on the cent grid with a monotone cash margin."""

    start: int
    stop: int
    rising: bool = True

    def __post_init__(self) -> None:
        """Require a nonempty cent range and a declared direction."""
        if type(self.start) is not int or type(self.stop) is not int or not 0 <= self.start < self.stop:
            raise ValueError('Use nonempty Missouri funding intervals in nonnegative whole cents.')
        if type(self.rising) is not bool:
            raise ValueError('Declare each Missouri funding interval as rising or falling.')


@dataclass(frozen=True, slots=True)
class CashMarginSelection:
    """Record the selected draw and unrounded cash after the current obligations."""

    draw_cents: int
    margin: Decimal

    @property
    def funded(self) -> bool:
        """A zero cash margin covers the full modeled obligation."""
        return self.margin >= 0


def search_missouri_cash(
    intervals: Iterable[CashMarginInterval], margin: Callable[[int], Decimal], *,
    minimum_cents: int, maximum_cents: int,
) -> CashMarginSelection:
    """Choose the first funded cent or the earliest best shortfall.

    The caller partitions the entire inclusive draw range at all policy
    discontinuities and turns. Each interval's cash margin must be weakly
    monotone in its declared direction. The endpoint check detects a
    contradictory direction, while the caller establishes the interior proof.
    Supply a fresh evaluator for each plan year and each fixed or flexible path.
    """
    if (type(minimum_cents) is not int or type(maximum_cents) is not int
            or not 0 <= minimum_cents <= maximum_cents):
        raise ValueError('Supply a nonnegative whole-cent Missouri draw range.')
    spans = tuple(intervals)
    if (not spans or any(not isinstance(span, CashMarginInterval) for span in spans)
            or spans[0].start != minimum_cents or spans[-1].stop != maximum_cents + 1
            or any(left.stop != right.start for left, right in pairwise(spans))):
        raise ValueError('Missouri funding intervals must cover the draw range in order without gaps or overlaps.')

    @cache
    def checked_margin(cents: int) -> Decimal:
        """Quote one current cent without rounding and reject incomplete quotes."""
        amount = margin(cents)
        if not isinstance(amount, Decimal) or not amount.is_finite():
            raise ValueError('The Missouri cash quote must provide a finite Decimal margin.')
        return amount

    best_span = spans[0]
    best_margin = Decimal('-Infinity')
    for span in spans:
        opening, closing = checked_margin(span.start), checked_margin(span.stop - 1)
        lower, upper = (opening, closing) if span.rising else (closing, opening)
        if lower > upper:
            raise ValueError('The Missouri cash quote contradicts the certified interval direction.')
        if opening >= 0:
            return CashMarginSelection(span.start, opening)
        if upper >= 0:
            selected = first_true(span.start, span.stop, lambda cents: checked_margin(cents) >= 0)
            return CashMarginSelection(selected, checked_margin(selected))
        if upper > best_margin:
            best_span, best_margin = span, upper

    # Earlier spans win ties. A rising span may reach its best margin before
    # the final cent.
    selected = best_span.start
    if best_span.rising:
        selected = first_true(best_span.start, best_span.stop, lambda cents: checked_margin(cents) >= best_margin)
    return CashMarginSelection(selected, best_margin)
