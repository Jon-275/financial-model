"""The cent oracle: the certified cent search, fed every jump of the year, for all six state quotes. Standard library only.

``first_paying_cent`` is the search of ``funding_domain.select_funding_cent`` restated here
for float amounts, so the oracle stands apart from the engine (design CP2 part 3, PR D moves
the engine's copy under ``tests/reference`` and deletes it from ``tools``). Until then
``test_risk_h3_cent_oracle`` holds the two equal by hex. It splits the cents of ``[0, capacity]``
into regions at the structural draws and at the first cent on the other side of every
cutoff, then halves each region from the left, discarding an interval only when an upper
bound on its margin shows no cent in it pays (or beats the best margin so far).

A cutoff here is any object with ``is_higher(priced)``: the caller's quote decides what a
priced draw carries, so a cutoff can read federal AGI, Marketplace MAGI or any state measure.
``magi_hint`` (or ``None``) is the Marketplace MAGI at the cutoff, used only to guess where
to start halving; it never changes the answer while the measure is monotone in the region.

``oracle`` runs the engine's pass rule: the conversion pass first when a conversion can
apply, then, if it pays nothing and the year is not a conversion comparison, the pass
without a conversion. The jumps come from the caller's inventory, never from the engine's
``funding_requirements``, so no year reaches the released grid search (``LegacyGrid``).

Owned brokerage prices exact decimals and is outside this oracle: a decimal amount is refused.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol


class Priced(Protocol):
    """What the search reads from a priced draw."""

    @property
    def margin(self) -> float:
        """Cash after tax."""
        ...

    @property
    def pre_tax_margin(self) -> float:
        """Cash before tax."""
        ...

    @property
    def tax(self) -> float:
        """Tax."""
        ...

    @property
    def premium_credit(self) -> float:
        """Premium credit."""
        ...


class Cutoff(Protocol):
    """A jump the search fences: which side a priced draw is on, and an optional MAGI hint."""

    @property
    def magi_hint(self) -> float | None:
        """Marketplace MAGI at the cutoff, or ``None``."""
        ...

    def is_higher(self, priced: Any) -> bool:
        """Say whether the priced draw is on the higher side."""
        ...


@dataclass(frozen=True)
class Answer:
    """The oracle's answer for one year: the request, the request below it, whether it pays, and the pass."""
    draw: float
    lower: float
    funded: bool
    convert: bool


def _last_cent(draw: float) -> int:
    """Return the largest whole cent within the draw, read from its shortest decimal text."""
    return int(Decimal(str(draw)) * 100)


def _after_tax(pre_tax: float, tax: float, credit: float) -> float:
    """Return cash after tax with the engine's scalar arithmetic."""
    return pre_tax - tax + credit


def _first_changed_cent(quote: Callable[[int], Any], left: int, right: int, cutoff: Cutoff) -> int | None:
    """Locate the first cent of [left, right] on the other side of a cutoff, or ``None`` when both ends agree."""
    start, stop = quote(left), quote(right)
    higher = cutoff.is_higher
    first_side = higher(start)
    if first_side == higher(stop):
        return None
    delta = stop.marketplace_magi - start.marketplace_magi if cutoff.magi_hint is not None else 0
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


def _regions(quote: Callable[[int], Any], capacity: int, structural: Iterable[float],
             cutoffs: Iterable[Cutoff]) -> Iterator[tuple[int, int]]:
    """Yield ordered, disjoint cent intervals with no structural draw and no cutoff inside."""
    starts = sorted({0, capacity + 1, *(_last_cent(draw) + 1 for draw in structural
                                         if draw >= 0 and _last_cent(draw) < capacity)})
    fences_by = tuple(cutoffs)
    for left, after in zip(starts, starts[1:]):
        right = after - 1
        fences = {left, after}
        for cutoff in fences_by:
            crossing = _first_changed_cent(quote, left, right, cutoff)
            if crossing is not None:
                fences.add(crossing)
        ordered = sorted(fences)
        yield from ((low, end - 1) for low, end in zip(ordered, ordered[1:]))


def _no_better(upper: float, best_margin: float, best_tick: int, low: int) -> bool:
    """Say whether an interval from ``low`` whose margin is at most ``upper`` can hold no better cent."""
    return upper < min(best_margin, 0) or upper == best_margin < 0 and best_tick <= low


def first_paying_cent(quote_draw: Callable[[float], Any], capacity: float, structural: Iterable[float],
                      cutoffs: Iterable[Cutoff], *, exhaustion_endpoints: Iterable[float] = (),
                      tax_floor: Callable[[float, float], float] | None = None) -> tuple[float, float, bool]:
    """Return (draw, lower, funded): the earliest paying cent or fractional exhaustion point, or the earliest best."""
    if isinstance(capacity, Decimal):
        raise TypeError('Owned brokerage prices exact decimals and is outside the cent oracle.')

    def quote(cent: int) -> Any:
        """Price one whole cent."""
        return quote_draw(cent / 100)

    best_tick, best_margin = 0, quote(0).margin
    if best_margin >= 0:
        return 0.0, 0.0, True
    partial = sorted({point for point in exhaustion_endpoints
                      if 0 < point < capacity and point != _last_cent(point) / 100})
    endpoint_margins = {point: quote_draw(point).margin for point in partial}
    first_funded = next((point for point in partial if endpoint_margins[point] >= 0), None)
    final_cent = _last_cent(capacity if first_funded is None else first_funded)

    def prior(draw: float, lower_cent: int) -> float:
        """Keep a permitted fractional endpoint in the lower-bound evidence."""
        return max((lower_cent / 100, *(point for point in partial if point < draw)))

    for left, right in _regions(quote, final_cent, structural, cutoffs):
        pending = [(left, right)]
        while pending:
            low, high = pending.pop()
            first, last = quote(low), quote(high)
            first_margin, last_margin = first.margin, last.margin
            if first_margin >= 0:
                return low / 100, prior(low / 100, low - 1), True
            for tick, margin in ((low, first_margin), (high, last_margin)):
                if (margin, -tick) > (best_margin, -best_tick):
                    best_tick, best_margin = tick, margin
            if low == high:
                continue
            credit = max(first.premium_credit, last.premium_credit)
            upper = _after_tax(last.pre_tax_margin, min(first.tax, last.tax), credit)
            if tax_floor is not None and _no_better(upper, best_margin, best_tick, low):
                upper = _after_tax(last.pre_tax_margin, min(first.tax, last.tax, tax_floor(low / 100, high / 100)),
                                   credit)
            if _no_better(upper, best_margin, best_tick, low):
                continue
            mid = (high + low) // 2
            pending.extend(((mid + 1, high), (low, mid)))

    if first_funded is not None:
        return first_funded, prior(first_funded, final_cent), True
    best_draw = best_tick / 100
    for point, margin in endpoint_margins.items():
        if margin > best_margin or margin == best_margin and point < best_draw:
            best_draw, best_margin = point, margin
    if capacity > final_cent / 100:
        final_margin = quote_draw(capacity).margin
        if final_margin >= 0:
            return capacity, prior(capacity, final_cent), True
        if final_margin > best_margin:
            return capacity, 0.0, False
    return best_draw, 0.0, False


def _no_floor(convert: bool) -> None:
    """Give no tax floor to either pass."""
    return None


def oracle(quote_for: Callable[[bool], Callable[[float], Any]], capacity: float, structural: Iterable[float],
           cutoffs: Iterable[Cutoff], *, conversion: bool, exact: bool = False,
           exhaustion_endpoints: Iterable[float] = (),
           tax_floor_for: Callable[[bool], Callable[[float, float], float] | None] = _no_floor,
           cutoffs_for: Callable[[bool], Iterable[Cutoff]] | None = None) -> Answer:
    """Answer one year with the engine's pass rule: convert first when allowed, then without unless ``exact``.

    ``cutoffs_for(convert)``, when given, supplies each pass's own cutoffs in place of ``cutoffs``.
    """
    nodes, fences, ends = tuple(structural), tuple(cutoffs), tuple(exhaustion_endpoints)

    def search(convert: bool) -> tuple[float, float, bool]:
        """Run the cent search for one pass."""
        own = fences if cutoffs_for is None else tuple(cutoffs_for(convert))
        return first_paying_cent(quote_for(convert), capacity, nodes, own, exhaustion_endpoints=ends,
                                 tax_floor=tax_floor_for(convert))

    convert = conversion
    draw, lower, funded = search(convert)
    if not funded and convert and not exact:
        convert = False
        draw, lower, funded = search(convert)
    return Answer(draw, lower, funded, convert)
