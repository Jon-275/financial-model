"""The legal funding requests of one year, built from the year's facts with this module's own code. Standard library only.

This is the test-side enumerator for the owner's rulings of 2026-12-16 (round 3). Every
amount is a total draw in dollars, a float, as the engine prices it.

Legal set ``L`` of a year with forced distribution ``M`` and capacity ``C``
    1. ``M`` at its exact amount (the zero-discretionary request).
    2. Whole dollars of the total draw ``n`` with ``M < n <= C``: ``float(n)``, never ``M`` plus
       a whole number of dollars.
    3. At every jump in the margin, both adjacent whole cents of the total draw, ``k / 100``
       computed directly. A jump is on a cent only when it is the double ``k / 100`` itself
       (no tolerance); then the side of the draw that owns the cent decides the pair:
       ``'left'`` gives that cent and the next, ``'right'`` the cent below and that cent. A
       rule's owner is on its measure's side; ``draw_owner`` turns it round when the measure
       falls as the draw rises. An edge is kept when ``M < edge <= C``; one outside is named
       in ``dropped``.
    4. Every exhaustion point at its exact amount: the brokerage account, the traditional
       account, each Roth access layer, the Roth account and capacity.

``exhaustion_points`` derives the points from the year's account facts. It restates the
released account split in its own words (the engine's ``allocation`` module is never read):
the brokerage pays from ``broker_low`` to ``broker_low + taxable``; the traditional account
is used up at ``broker_low`` when the headroom slice already empties it, and otherwise after
the brokerage; the Roth layers follow the traditional account in order.

``is_legal`` judges one request without the jump list: a whole cent is legal at a jump when
the quote itself shows the jump between that cent and a neighbour (``cent_jumps``). So the
legal set (built from a jump inventory) and ``is_legal`` (built from the quote) check each other.

``cent_sweep`` prices whole cents of the total draw; ``first_paying`` is the first paying
point of whole cents plus exhaustion points, the reference ``c`` of invariant I3.

A request pays when its margin is at least the double ``-1e-9``. There is no other tolerance.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

ALLOWANCE = 1e-9
JUMP_THRESHOLD = 1e-6
MAX_POINTS = 2_000_000
Quote = Callable[[float], float]


@dataclass(frozen=True)
class Point:
    """One exhaustion point: the total draw at which an account, a Roth layer or all capacity is used up."""
    draw: float
    name: str


@dataclass(frozen=True)
class Edge:
    """A jump in the margin at total draw ``at``; ``owner`` says which side of the draw owns it when it sits on a cent."""
    at: float
    owner: str = ''
    rule: str = ''


@dataclass(frozen=True)
class LegalSet:
    """The legal requests of one year, ascending, with what each came from."""
    mandatory: float
    capacity: float
    requests: tuple[float, ...]
    dollars: int
    edges: tuple[float, ...]
    dropped: tuple[float, ...]
    exhaustion: tuple[Point, ...]
    window: tuple[float, float] | None = None

    def __contains__(self, request: object) -> bool:
        """Say whether a request is a member, by exact equality; outside a window the whole dollars are not held."""
        if not isinstance(request, float):
            return False
        index = bisect_left(self.requests, request)
        return index < len(self.requests) and self.requests[index] == request


def jump_threshold(scale: float) -> float:
    """Return the real-jump threshold of invariant I11 for a year's scale: 1e-6, or 8 units in its last place.

    This restates the walk's ``reprice_threshold`` in this folder's words, so the walk and the
    enumerator judge a real jump by one rule: 1e-6 below a scale of 2**30 dollars, then 8 units
    in the last place of the scale (the largest of capacity, cash income and required spending).
    """
    return max(JUMP_THRESHOLD, 8 * math.ulp(abs(scale)))


def pays(margin: float) -> bool:
    """Report whether a margin pays: at least the double -1e-9, inclusive."""
    return margin >= -ALLOWANCE


def exhaustion_points(*, taxable: float, traditional: float, roth: float, mandatory: float, headroom: float,
                      order: int, access: tuple[float, ...] = ()) -> tuple[Point, ...]:
    """Return the exhaustion points of a year from its account facts, ascending by draw.

    ``traditional`` is the traditional access of the year (the forced distribution alone
    while the owner may take no more), ``access`` the Roth access by layer; when given, the
    layers must add up to ``roth`` within eight units in the last place of capacity.
    """
    if order not in (1, 2):
        raise ValueError(f'withdrawal order {order} is not 1 or 2')
    capacity = taxable + traditional + roth
    room = max(0.0, traditional - mandatory)
    slice_ = min(room, headroom) if order == 2 else 0.0
    broker_low = traditional if slice_ >= room else mandatory + slice_
    broker_high = broker_low + taxable
    after_traditional = traditional + taxable
    traditional_done = broker_low if broker_low >= traditional else after_traditional
    points = [Point(broker_high, 'brokerage'), Point(traditional_done, 'traditional')]
    used = 0.0
    for number, limit in enumerate(access, 1):
        if limit < 0:
            raise ValueError(f'Roth layer {number} is negative')
        used += limit
        points.append(Point(min(capacity, after_traditional + used), f'roth_layer_{number}'))
    if access and abs(used - roth) > max(1e-9, 8 * math.ulp(capacity)):
        raise ValueError(f'the Roth layers add up to {used!r}, not the Roth access {roth!r}')
    points += [Point(capacity, 'roth'), Point(capacity, 'capacity')]
    return tuple(sorted(points, key=lambda point: point.draw))


def draw_owner(owner: str, *, rising: bool) -> str:
    """Return the side of the draw that owns a knot, from the side of its measure that owns it.

    A measure that rises with the draw keeps its owner; one that falls turns it round.
    """
    if owner not in ('left', 'right'):
        raise ValueError(f'owner {owner!r} is not left or right')
    return owner if rising else {'left': 'right', 'right': 'left'}[owner]


def edge_cents(edge: Edge) -> tuple[int, int]:
    """Return the two whole cents either side of a jump; a jump at the double ``k / 100`` needs its draw-side owner.

    The test side's rule is exact: a jump is on a cent only when its double is ``k / 100``. That
    is right for an edge given at its true knot. The walk's invariant I13 (its own cent test) is
    looser on purpose: it takes a knot within its reprice threshold of a cent as on the cent,
    because the walk reads knots from local quotes that can put them a rounding error off. The
    two agree on true knots; a caller that hands this function a reported knot (a piece end
    read from a local quote, as ``test_risk_h3_jump_inventory._edges`` does) gets the exact
    rule, and a W3-shaped knot there shows up as an unseen edge, not a silent pass.
    """
    at = Fraction(edge.at)
    near = round(at * 100)
    if near / 100 != edge.at:
        below = math.floor(at * 100)
        return below, below + 1
    if edge.owner == 'left':
        return near, near + 1
    if edge.owner == 'right':
        return near - 1, near
    raise ValueError(f'jump {edge.rule or ""} at {edge.at!r} is on a whole cent: say which side owns it')


def legal_set(*, mandatory: float, capacity: float, exhaustion: Iterable[Point] = (),
              jumps: Iterable[Edge] = (), window: tuple[float, float] | None = None) -> LegalSet:
    """Build the legal set of the round-3 rulings from the forced distribution, capacity, exhaustion points and jumps.

    With a ``window`` (low, high) only the whole dollars inside it are listed; the forced
    distribution, capacity, every exhaustion point and every edge are listed wherever they are.
    """
    if not 0 <= mandatory <= capacity or not math.isfinite(capacity):
        raise ValueError(f'need 0 <= mandatory {mandatory!r} <= capacity {capacity!r}, both finite')
    first, last = math.floor(mandatory) + 1, math.floor(capacity)
    if window is not None:
        first, last = max(first, math.ceil(window[0])), min(last, math.floor(window[1]))
    if last - first + 1 > MAX_POINTS:
        raise ValueError(f'{last - first + 1} whole dollars exceed {MAX_POINTS}')
    points = {mandatory, capacity, *(float(n) for n in range(first, last + 1))}
    listed = tuple(exhaustion)
    for point in listed:
        if not mandatory <= point.draw <= capacity:
            raise ValueError(f'exhaustion point {point.name} at {point.draw!r} is outside [{mandatory!r}, {capacity!r}]')
        points.add(point.draw)
    kept: set[float] = set()
    dropped: set[float] = set()
    for edge in jumps:
        for cent in edge_cents(edge):
            amount = cent / 100
            (kept if mandatory < amount <= capacity else dropped).add(amount)
    points |= kept
    return LegalSet(mandatory, capacity, tuple(sorted(points)), max(0, last - first + 1), tuple(sorted(kept)),
                    tuple(sorted(dropped)), listed, window)


def _priced(quote: Quote, cents: range) -> list[float]:
    """Price whole cents of the total draw in order."""
    if len(cents) > MAX_POINTS:
        raise ValueError(f'{len(cents)} cents exceed {MAX_POINTS}; sweep a narrower window')
    return [quote(cent / 100) for cent in cents]


def cent_sweep(quote: Quote, low_cent: int, high_cent: int) -> list[tuple[float, float]]:
    """Price every whole cent from ``low_cent`` to ``high_cent`` inclusive and return (draw, margin) pairs."""
    cents = range(low_cent, high_cent + 1)
    return list(zip((cent / 100 for cent in cents), _priced(quote, cents)))


def cent_jumps(quote: Quote, low_cent: int, high_cent: int,
               threshold: float = JUMP_THRESHOLD) -> list[tuple[int, int, float]]:
    """Return each pair of adjacent whole cents between which the margin jumps, with the size of the jump.

    The change between cents ``k`` and ``k + 1`` is a jump when it differs from the change on
    both neighbouring cent steps by more than ``threshold``, in the same direction. A kink
    moves the change once and is not a jump; a jump smaller than ``threshold`` is not seen,
    nor one at the first or last step of the window, which has only one neighbour.
    """
    margins = _priced(quote, range(low_cent, high_cent + 1))
    steps = [later - earlier for earlier, later in zip(margins, margins[1:])]
    found = []
    for index in range(1, len(steps) - 1):
        before, here, after = steps[index - 1], steps[index], steps[index + 1]
        up, down = here - before, here - after
        if abs(up) > threshold and abs(down) > threshold and (up > 0) == (down > 0):
            found.append((low_cent + index, low_cent + index + 1, here - (before + after) / 2))
    return found


def is_legal(request: float, *, mandatory: float, capacity: float, exhaustion: Iterable[Point], quote: Quote,
             threshold: float = JUMP_THRESHOLD) -> bool:
    """Say whether one request is legal, judging jumps from the quote at adjacent cents and not from any list."""
    if request == mandatory or request == capacity:
        return True
    if not mandatory < request <= capacity:
        return False
    if any(request == point.draw for point in exhaustion):
        return True
    if request == math.floor(request) and request > mandatory:
        return True
    cent = round(request * 100)
    if cent / 100 != request:
        return False
    return any(cent in pair[:2] for pair in cent_jumps(quote, cent - 2, cent + 2, threshold))


def first_paying(quote: Quote, low: float, high: float, exhaustion: Iterable[Point] = ()) -> tuple[float, float, bool]:
    """Return the first paying point of whole cents in [low, high] plus the exhaustion points, or the earliest best.

    Each point is priced once, ascending. The result is (draw, margin, pays); unpaid, the draw
    is the earliest point with the largest margin.
    """
    cents = range(math.ceil(Fraction(low) * 100), math.floor(Fraction(high) * 100) + 1)
    if len(cents) > MAX_POINTS:
        raise ValueError(f'{len(cents)} cents exceed {MAX_POINTS}; sweep a narrower window')
    points = sorted({cent / 100 for cent in cents} | {low, high}
                    | {point.draw for point in exhaustion if low <= point.draw <= high})
    best: tuple[float, float] | None = None
    for draw in points:
        margin = quote(draw)
        if pays(margin):
            return draw, margin, True
        if best is None or margin > best[1]:
            best = (draw, margin)
    assert best is not None
    return best[0], best[1], False


def first_legal(quote: Quote, legal: LegalSet) -> tuple[float, float, bool]:
    """Price every legal request once, ascending; return the first that pays, or the earliest best failed one."""
    best: tuple[float, float] | None = None
    found: tuple[float, float, bool] | None = None
    for request in legal.requests:
        margin = quote(request)
        if found is None and pays(margin):
            found = (request, margin, True)
        if best is None or margin > best[1]:
            best = (request, margin)
    if found is not None:
        return found
    assert best is not None
    return best[0], best[1], False


def _last_cent(draw: float) -> int:
    """Return the largest whole cent within the draw, read from its shortest decimal text."""
    from decimal import Decimal
    return int(Decimal(str(draw)) * 100)


def _after_tax(pre_tax: float, tax: float, credit: float) -> float:
    """Return cash after tax with the engine's scalar arithmetic."""
    return pre_tax - tax + credit


def _first_changed_cent(quote: Callable[[int], Any], left: int, right: int, cutoff: Any) -> int | None:
    """Return the first tick of [left, right] on the other side of a cutoff, or ``None`` when both ends agree.

    The cent oracle's search, restated: a guess from the Marketplace MAGI hint, then halving.
    """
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


def _crossings(quote: Callable[[int], Any], left: int, right: int, cutoffs: tuple[Any, ...]) -> dict[int, set[int]]:
    """Return the first changed tick of each cutoff in [left, right], fenced again at every crossing found.

    ``_first_changed_cent`` finds one crossing of a cutoff whose two ends differ, and none where
    a measure crosses and comes back. A crossing of any cutoff splits the range, and each part
    is searched again for every cutoff, until no part adds a crossing; so a cutoff crossed twice
    with another cutoff's crossing between is seen twice (a Missouri owner's taxable income
    falls back at each owner-share step). Two crossings of one cutoff with no other crossing
    between are still seen once: a named limit. The result maps each crossing tick to the
    indices of the cutoffs crossed there. Ticks are priced once.
    """
    priced: dict[int, Any] = {}

    def cached(tick: int) -> Any:
        """Price one tick once."""
        if tick not in priced:
            priced[tick] = quote(tick)
        return priced[tick]

    found: dict[int, set[int]] = {}
    pending = [(left, right)]
    while pending:
        low, high = pending.pop()
        new: set[int] = set()
        for index, cutoff in enumerate(cutoffs):
            crossing = _first_changed_cent(cached, low, high, cutoff)
            if crossing is not None:
                if crossing not in found:
                    new.add(crossing)
                found.setdefault(crossing, set()).add(index)
        if new:
            ends = sorted({low, *new, high + 1})
            pending += [(start, stop - 1) for start, stop in zip(ends, ends[1:]) if stop - 1 > start]
    return found


def _margin_jumps(quote_draw: Callable[[float], Any], cutoff: Any, crossing: int, low: int, high: int,
                  threshold: float = JUMP_THRESHOLD) -> bool:
    """Say whether the margin jumps where ``cutoff`` changes between the cents ``crossing - 1`` and ``crossing``.

    First the adjacent cents, as ``cent_jumps`` judges: the change across the pair is a jump
    when it differs from the change on each neighbouring step inside [low, high] by more than
    ``threshold``, in the same direction, and no jump when it differs from each by no more. Any
    other pattern (a kink, two jumps on neighbouring steps, a pair at the end of the range) is
    settled on the draw itself: the two cents are halved, by the cutoff's own side, down to two
    neighbouring doubles, and the margin jumps when their margins differ by more than ``threshold``.
    """
    def margin(draw: float) -> float:
        """Return the margin at one draw."""
        return float(quote_draw(draw).margin)
    here = margin(crossing / 100) - margin((crossing - 1) / 100)
    sides = []
    if crossing - 2 >= low:
        sides.append(here - (margin((crossing - 1) / 100) - margin((crossing - 2) / 100)))
    if crossing + 1 <= high:
        sides.append(here - (margin((crossing + 1) / 100) - margin(crossing / 100)))
    if sides and all(abs(side) > threshold for side in sides) and len({side > 0 for side in sides}) == 1:
        return True
    if sides and all(abs(side) <= threshold for side in sides):
        return False
    left, right = (crossing - 1) / 100, crossing / 100
    side = cutoff.is_higher(quote_draw(left))
    while math.nextafter(left, math.inf) < right:
        middle = (left + right) / 2
        if not left < middle < right:
            break
        if cutoff.is_higher(quote_draw(middle)) == side:
            left = middle
        else:
            right = middle
    return abs(margin(right) - margin(left)) > threshold


def _no_better_legal(upper: float, best_margin: float, best_tick: int, low: int) -> bool:
    """Say whether dollars from ``low`` whose margin is at most ``upper`` hold none that pays or beats the best so far."""
    floor_ = min(best_margin, -ALLOWANCE)
    return upper < floor_ or upper == best_margin < -ALLOWANCE and best_tick <= low


def first_legal_request(quote_draw: Callable[[float], Any], mandatory: float, capacity: float,
                        structural: Iterable[float], cutoffs: Iterable[Any], *, exhaustion: Iterable[float] = (),
                        stepping: Iterable[Any] = (),
                        tax_floor: Callable[[float, float], float] | None = None,
                        threshold: float = JUMP_THRESHOLD) -> tuple[float, float, bool]:
    """Return (draw, lower, pays): the first paying member of ``L``, or the earliest member with the largest margin.

    This is the whole-dollar enumerator of stage S4b, built with this folder's code only. ``L``
    is ``mandatory`` at its exact amount, whole dollars of the total draw in ``(mandatory,
    capacity]``, the exhaustion points, and both adjacent whole cents of every crossing of a
    ``stepping`` cutoff (a jump whose rule value steps) where the margin itself jumps between
    the two cents by more than ``threshold`` (``_margin_jumps``, judged from the quote: a rule
    step that leaves the margin continuous gives no cents). Each crossing is found as the cent oracle finds it, the first
    cent on the other side of the cutoff, within a structural region fenced again at every
    crossing of any cutoff (``_crossings``). The whole dollars are searched as the cent oracle
    searches cents (``cent_oracle``'s bound: an interval is discarded only when an upper bound
    on its margin shows that no dollar in it pays or beats the best so far), in regions fenced
    at the structural draws and at every crossing of every cutoff found the same way; every
    other member is priced one by one. ``lower`` is the member of ``L`` below the answer when
    it pays, else ``mandatory``.
    """
    nodes, fences, steps = tuple(structural), tuple(cutoffs), tuple(stepping)
    last_cent = _last_cent(capacity)

    def by_cent(cent: int) -> Any:
        """Price one whole cent."""
        return quote_draw(cent / 100)

    cent_starts = sorted({0, last_cent + 1, *(_last_cent(draw) + 1 for draw in nodes
                                               if draw >= 0 and _last_cent(draw) < last_cent)})
    edges: set[float] = set()
    every = fences + tuple(step for step in steps if all(step is not cutoff for cutoff in fences))
    stepping = {index for index, cutoff in enumerate(every) if any(cutoff is step for step in steps)}
    first_cent = math.ceil(Fraction(mandatory) * 100)
    for left, after in zip(cent_starts, cent_starts[1:]):
        for crossing, crossed in _crossings(by_cent, left, after - 1, every).items():
            if any(_margin_jumps(quote_draw, every[index], crossing, first_cent, last_cent, threshold)
                   for index in sorted(crossed & stepping)):
                edges.update(cent / 100 for cent in (crossing - 1, crossing))
    listed = sorted({mandatory, capacity, *(point for point in exhaustion if mandatory <= point <= capacity),
                     *(edge for edge in edges if mandatory < edge <= capacity)})

    first, last = math.floor(mandatory) + 1, math.floor(capacity)

    def by_dollar(dollar: int) -> Any:
        """Price one whole dollar of the total draw."""
        return quote_draw(float(dollar))

    best_tick, best_margin = -1, -math.inf
    found: int | None = None
    if first <= last:
        starts = sorted({first, last + 1, *(math.floor(draw) + 1 for draw in nodes if first <= math.floor(draw) + 1 <= last)})
        regions: list[tuple[int, int]] = []
        for left, after in zip(starts, starts[1:]):
            cuts = {left, after, *_crossings(by_dollar, left, after - 1, fences)}
            ordered = sorted(cuts)
            regions += [(low, end - 1) for low, end in zip(ordered, ordered[1:])]
        for left, right in regions:
            pending = [(left, right)]
            while pending and found is None:
                low, high = pending.pop()
                start, stop = by_dollar(low), by_dollar(high)
                if pays(start.margin):
                    found = low
                    break
                for tick, margin in ((low, start.margin), (high, stop.margin)):
                    if (margin, -tick) > (best_margin, -best_tick):
                        best_tick, best_margin = tick, margin
                if low == high:
                    continue
                credit = max(start.premium_credit, stop.premium_credit)
                upper = _after_tax(stop.pre_tax_margin, min(start.tax, stop.tax), credit)
                if tax_floor is not None and _no_better_legal(upper, best_margin, best_tick, low):
                    upper = _after_tax(stop.pre_tax_margin, min(start.tax, stop.tax, tax_floor(float(low), float(high))),
                                       credit)
                if _no_better_legal(upper, best_margin, best_tick, low):
                    continue
                mid = (high + low) // 2
                pending.extend(((mid + 1, high), (low, mid)))
            if found is not None:
                break

    paying = [point for point in listed if (found is None or point < found) and pays(quote_draw(point).margin)]
    if found is not None or paying:
        answer = min([*paying[:1], *([float(found)] if found is not None else [])])
        below = [point for point in listed if point < answer]
        dollar = math.ceil(answer) - 1
        if dollar > mandatory:
            below.append(float(dollar))
        return answer, max(below, default=mandatory), True
    best: tuple[float, float] | None = (float(best_tick), best_margin) if best_tick >= 0 else None
    for point in listed:
        margin = quote_draw(point).margin
        if best is None or margin > best[1] or margin == best[1] and point < best[0]:
            best = (point, margin)
    assert best is not None
    return best[0], mandatory, False
