"""Piecewise-linear rule schedules and the local arithmetic that walks them.

A rule is a schedule over one measure (for example federal AGI). A local value describes a
quantity near one draw as ``v + s*t + q*t*t``, with ``t`` the dollars of draw past that
position. The primitives combine local values and note, in a trace, how far the draw can
move before any rule changes piece.

A piece is chosen by where its measure stands ``T0`` dollars of draw past the position, in the
direction of travel, so a change at the position itself is already behind. A measure that
stands exactly on a knot there takes the side it is moving to; one that does not move takes
the piece that owns the knot. Changes are noted only beyond ``T0``, as positive distances.
The VBA kernel uses the same names with ``Double`` triples passed by reference.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from math import copysign, sqrt

BIG = 2.0 ** 900   # a distance meaning "no further change"
T0 = 1e-6          # probe offset: a piece is chosen by the measure this far past the position
JUMP = 1e-6        # a knot is a jump when the two pieces differ by more than this at the knot
NEAR = 1e-7        # changes within this distance of the nearest are reported together

Local = tuple[float, float, float]


class NeedsReview(ValueError):
    """A shape the schedules do not describe: a cubic term or an undeclared measure or rule."""


@dataclass(frozen=True, slots=True)
class Schedule:
    """One rule as pieces ``a + b * (measure - anchor)`` between ascending knots.

    There is one more piece than there are knots. ``anchors`` gives each piece the measure
    its value ``a`` is read at; without it every anchor is zero, so a piece is ``a + b * measure``.
    A tax chart anchors each band at its floor, ``base + rate * (amount - floor)``, as the
    return and the workbook price it. ``inclusive[k]`` says which piece owns the
    value exactly at knot ``k``: ``'left'`` for the piece below it, ``'right'`` for the piece
    above. Equal knots are allowed and give a piece of zero width. ``period`` describes knots
    that repeat at a fixed interval (first knot, interval, count); it is information for the
    walk and does not change ``value_at``.
    """

    rule: str
    measure: str
    knots: tuple[float, ...]
    pieces: tuple[tuple[float, float], ...]
    inclusive: tuple[str, ...]
    period: tuple[float, float, int] | None = None
    anchors: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        """Refuse a schedule whose parts do not fit together."""
        if len(self.pieces) != len(self.knots) + 1 or len(self.inclusive) != len(self.knots):
            raise ValueError(f'{self.rule}: expected one more piece than knots and one owner a knot.')
        if self.anchors is not None and len(self.anchors) != len(self.pieces):
            raise ValueError(f'{self.rule}: expected one anchor a piece.')
        if any(later < earlier for earlier, later in zip(self.knots, self.knots[1:])):
            raise ValueError(f'{self.rule}: knots must ascend.')
        if any(owner not in ('left', 'right') for owner in self.inclusive):
            raise ValueError(f'{self.rule}: a knot is owned by the left or the right piece.')

    def piece_at(self, x: float) -> int:
        """Return the index of the piece that owns the measure ``x``."""
        index = bisect_left(self.knots, x)
        while index < len(self.knots) and self.knots[index] == x and self.inclusive[index] == 'right':
            index += 1
        return index

    def anchor(self, index: int) -> float:
        """Return the measure piece ``index`` is anchored at: zero without ``anchors``."""
        return 0.0 if self.anchors is None else self.anchors[index]

    def piece_value(self, index: int, x: float) -> float:
        """Return piece ``index`` at the measure ``x``: ``a + b * x``, or ``a + b * (x - anchor)``."""
        a, b = self.pieces[index]
        return a + b * x if self.anchors is None else a + b * (x - self.anchors[index])

    def value_at(self, x: float) -> float:
        """Return the rule's value at the measure ``x``."""
        return self.piece_value(self.piece_at(x), x)

    def jumps(self) -> tuple[bool, ...]:
        """Say, for each knot, whether the value jumps there by more than ``JUMP``."""
        return tuple(abs(self.piece_value(at + 1, knot) - self.piece_value(at, knot)) > JUMP
                     for at, knot in enumerate(self.knots))


@dataclass(frozen=True, slots=True)
class Rule:
    """One draw-dependent rule: its name, its area of law, the measure it reads and its kind.

    ``kind`` is ``'K'`` for a continuous knot, ``'J'`` for a jump and ``'C'`` for a charge that
    does not depend on the draw. ``owner`` is ``'left'`` or ``'right'`` for a jump (the side
    that owns the knot value) and empty otherwise.
    """

    name: str
    area: str
    measure: str
    kind: str
    owner: str = ''


@dataclass(frozen=True, slots=True)
class Change:
    """One rule change ahead of the position: how far, which rule, and its kind.

    ``jump`` says the value is discontinuous there. ``owner`` is ``'left'`` or ``'right'``,
    the piece that owns the knot value itself; it is empty for the crossing of a ``max2`` or
    ``min2``, where both sides give the same value.
    """

    distance: float
    rule: str
    jump: bool
    owner: str


@dataclass(slots=True)
class Trace:
    """What one local evaluation found; it lives for one evaluation and is never stored in facts.

    ``side`` is ``+1`` to describe the piece just after the position and ``-1`` for the piece
    just before it.
    """

    side: int = 1
    changes: list[Change] = field(default_factory=list)
    quadratic: bool = False

    def nearest(self) -> tuple[float, tuple[Change, ...]]:
        """Return the distance to the nearest change and every change within ``NEAR`` of it.

        With no change ahead the distance is ``BIG`` and the tuple is empty.
        """
        if not self.changes:
            return BIG, ()
        distance = self.changes[0].distance
        for change in self.changes:
            if change.distance < distance:
                distance = change.distance
        return distance, tuple(change for change in self.changes if change.distance - distance <= NEAR)


def add(a: Local, b: Local) -> Local:
    """Return ``a + b``, part by part; no knot."""
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def sub(a: Local, b: Local) -> Local:
    """Return ``a - b``, part by part; no knot."""
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def scale(k: float, a: Local) -> Local:
    """Return ``k * a``, part by part; no knot."""
    return k * a[0], k * a[1], k * a[2]


def mul(a: Local, b: Local) -> Local:
    """Return the product of two local values; a cubic term raises ``NeedsReview``."""
    if a[1] * b[2] != 0.0 or a[2] * b[1] != 0.0 or a[2] * b[2] != 0.0:
        raise NeedsReview('A product of local values has a term above degree two.')
    return a[0] * b[0], a[0] * b[1] + a[1] * b[0], a[0] * b[2] + a[1] * b[1] + a[2] * b[0]


def _sign(value: float) -> int:
    """Return -1, 0 or 1 for a negative, zero or positive number."""
    return (value > 0.0) - (value < 0.0)


def _standing(side: int, v: float, s: float, q: float) -> int:
    """Say whether ``v + s*t + q*t*t`` is above (1) or below (-1) zero ``T0`` past the position.

    Exactly zero there, it takes the sign it has next in the direction of travel. The answer
    is 0 only for a value that is zero and does not move.
    """
    t = side * T0
    sign = _sign(v + s * t + q * t * t)
    if sign == 0:
        sign = _sign(side * (s + 2.0 * q * t))
    return sign if sign != 0 else _sign(q)


def _distance(side: int, v: float, s: float, q: float) -> float | None:
    """Return how far past the position, beyond ``T0``, ``v + s*t + q*t*t`` first reaches zero."""
    return first_root_after(v, side * s, q, T0)


def _extreme(tr: Trace, rule: str, a: Local, b: Local, want: int) -> Local:
    """Return ``a`` or ``b``: the larger for ``want`` 1, the smaller for -1; note where they cross."""
    v, s, q = sub(a, b)
    standing = _standing(tr.side, v, s, q)
    if standing == 0:
        return a
    crossing = _distance(tr.side, v, s, q)
    if crossing is not None:
        tr.changes.append(Change(crossing, rule, False, ''))
    return a if standing == want else b


def max2(tr: Trace, rule: str, a: Local, b: Local) -> Local:
    """Return the larger of two local values just past the position.

    The winner is decided at ``side * T0``; equal values return ``a``. The first crossing
    beyond ``T0`` is added to the trace as a continuous change named ``rule``.
    """
    return _extreme(tr, rule, a, b, 1)


def min2(tr: Trace, rule: str, a: Local, b: Local) -> Local:
    """Return the smaller of two local values just past the position; see ``max2``."""
    return _extreme(tr, rule, a, b, -1)


def _piece(tr: Trace, sch: Schedule, num: Local, den: Local) -> int:
    """Choose the piece for the ratio ``num / den`` and note the knots on either side of it.

    The ratio is compared with a knot through ``num - knot * den``, so no division decides a
    side. Each knot that bounds the chosen piece is noted where that difference first reaches
    zero beyond ``T0``; equal knots are each noted.
    """
    index = 0
    for knot, owner in zip(sch.knots, sch.inclusive):
        standing = _standing(tr.side, num[0] - knot * den[0], num[1] - knot * den[1], num[2] - knot * den[2])
        if standing > 0 or standing == 0 and owner == 'right':
            index += 1
    jumps = sch.jumps()
    bounds = {sch.knots[at] for at in (index - 1, index) if 0 <= at < len(sch.knots)}
    for at, knot in enumerate(sch.knots):
        if knot in bounds:
            crossing = _distance(tr.side, num[0] - knot * den[0], num[1] - knot * den[1], num[2] - knot * den[2])
            if crossing is not None:
                tr.changes.append(Change(crossing, sch.rule, jumps[at], sch.inclusive[at]))
    return index


def lookup(tr: Trace, sch: Schedule, x: Local) -> Local:
    """Return the schedule's value on the local measure ``x`` and note its next knot.

    The piece is chosen by the measure at ``side * T0``. The next knot in the direction of
    travel is added to the trace at the first root of ``x - knot`` beyond ``T0``, with the
    schedule's jump flag and owner.
    """
    index = _piece(tr, sch, x, (1.0, 0.0, 0.0))
    b = sch.pieces[index][1]
    return sch.piece_value(index, x[0]), b * x[1], b * x[2]


def ratio_lookup(tr: Trace, sch: Schedule, num: Local, den: Local) -> Local:
    """Look up a schedule on the ratio ``num / den``; a crossing is a root of ``num - knot * den``.

    The denominator must be positive ``T0`` past the position, where the piece is chosen; it
    may be zero at the position itself (a denominator that rises from zero there, as a
    Missouri AGI does where a full sale leaves no income), and a flat piece then needs no
    division. A sloped piece needs a denominator that does not move, since the ratio is
    otherwise not a quadratic; a moving one raises ``NeedsReview``.
    """
    t = tr.side * T0
    if den[0] < 0.0 or den[0] + den[1] * t + den[2] * t * t <= 0.0:
        raise NeedsReview(f'{sch.rule}: a ratio needs a positive denominator.')
    index = _piece(tr, sch, num, den)
    a, b = sch.pieces[index]
    if b == 0.0:
        return a, 0.0, 0.0
    if den[1] != 0.0 or den[2] != 0.0:
        raise NeedsReview(f'{sch.rule}: a sloped piece of a moving ratio is not a quadratic.')
    return sch.piece_value(index, num[0] / den[0]), b * (num[1] / den[0]), b * (num[2] / den[0])


def first_root_after(v: float, s: float, q: float, after: float) -> float | None:
    """Return the smallest ``t > after`` with ``v + s*t + q*t*t == 0``, or ``None``.

    A value that is zero everywhere has no first root and gives ``None``.
    """
    if q == 0.0:
        if s == 0.0:
            return None
        root = -v / s
        return root if root > after else None
    inside = s * s - 4.0 * q * v
    if inside < 0.0:
        return None
    half = -(s + copysign(sqrt(inside), s)) / 2.0
    roots = (half / q, v / half) if half != 0.0 else (0.0, 0.0)
    later = [root for root in roots if root > after]
    return min(later) if later else None
