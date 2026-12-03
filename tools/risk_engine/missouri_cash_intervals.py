"""Shared cent-grid stepping for the guarded Missouri cash searches."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise


MAX_AGI = 200_000
MAX_CASH_CENTS = 100_000_000


@dataclass(frozen=True, slots=True)
class CashIntervalEvidence:
    """Record the margins at both inclusive ends of a visited cent interval."""

    first_cent: int
    last_cent: int
    first_margin: Decimal
    last_margin: Decimal


def require_cash_adjustment(amount: Decimal) -> None:
    """Require a finite, explicit carry from prior cash and liabilities."""
    if not isinstance(amount, Decimal) or not amount.is_finite() or abs(amount) > MAX_CASH_CENTS // 100:
        raise ValueError('Missouri cash carry must be finite Decimal dollars up to $1 million in either direction.')


def first_true(start: int, stop: int, predicate: Callable[[int], bool]) -> int:
    """Find the first true cent in a false-to-true interval, or its exclusive end."""
    while start < stop:
        middle = (start + stop) // 2
        if predicate(middle):
            stop = middle
        else:
            start = middle + 1
    return start


def band_spans(start: int, stop: int, band_at: Callable[[int], int]) -> Iterator[tuple[int, int]]:
    """Split a span at all changes in its monotone integer band."""
    first, last = band_at(start), band_at(stop - 1)
    boundaries = {start, stop}
    for band in range(min(first, last), max(first, last)):
        if first > last:
            past_band = first_true(start, stop, lambda cents, edge=band: band_at(cents) <= edge)
        else:
            past_band = first_true(start, stop, lambda cents, edge=band: band_at(cents) > edge)
        boundaries.add(past_band)
    yield from pairwise(sorted(boundaries))


def select_cash_cent(
    spans: Iterable[tuple[int, int]], margin: Callable[[int], Decimal], *,
    evidence: list[CashIntervalEvidence] | None = None, minimum_cents: int = 0,
) -> tuple[int, Decimal]:
    """Find first funding or best cash across ordered spans with rising margins."""
    selected = minimum_cents
    best = margin(selected)
    if best >= 0:
        if evidence is not None:
            evidence.append(CashIntervalEvidence(selected, selected, best, best))
        return selected, best
    for start, stop in spans:
        endpoint = stop - 1
        if endpoint < minimum_cents:
            continue
        start = max(start, minimum_cents)
        cash = margin(endpoint)
        if evidence is not None:
            evidence.append(CashIntervalEvidence(start, endpoint, margin(start), cash))
        if cash >= 0:
            selected = first_true(start, stop, lambda cents: margin(cents) >= 0)
            return selected, margin(selected)
        if cash > best:
            selected, best = endpoint, cash
    return selected, best
