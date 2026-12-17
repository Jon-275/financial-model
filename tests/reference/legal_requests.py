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
    """Return the two whole cents either side of a jump; a jump at the double ``k / 100`` needs its draw-side owner."""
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
