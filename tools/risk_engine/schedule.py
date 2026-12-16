"""Piecewise-linear rule schedules and the local arithmetic that walks them.

A rule is a schedule over one measure (for example federal AGI). A local value describes a
quantity near one draw as ``v + s*t + q*t*t``, with ``t`` the dollars of draw past that
position. The primitives combine local values and note, in a trace, how far the draw can
move before any rule changes piece.

Interface only, except ``Schedule.value_at`` and ``Schedule.jumps``: unit P-3a writes the
primitives. The VBA kernel uses the same names with ``Double`` triples passed by reference.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field

BIG = 2.0 ** 900   # a distance meaning "no further change"
T0 = 1e-6          # probe offset: a piece is chosen by the measure this far past the position
JUMP = 1e-6        # a knot is a jump when the two pieces differ by more than this at the knot
NEAR = 1e-7        # changes within this distance of the nearest are reported together

Local = tuple[float, float, float]


class NeedsReview(ValueError):
    """A shape the schedules do not describe: a cubic term or an undeclared measure or rule."""


@dataclass(frozen=True, slots=True)
class Schedule:
    """One rule as pieces ``a + b * measure`` between ascending knots.

    There is one more piece than there are knots. ``inclusive[k]`` says which piece owns the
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

    def __post_init__(self) -> None:
        """Refuse a schedule whose parts do not fit together."""
        if len(self.pieces) != len(self.knots) + 1 or len(self.inclusive) != len(self.knots):
            raise ValueError(f'{self.rule}: expected one more piece than knots and one owner a knot.')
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

    def value_at(self, x: float) -> float:
        """Return the rule's value at the measure ``x``."""
        a, b = self.pieces[self.piece_at(x)]
        return a + b * x

    def jumps(self) -> tuple[bool, ...]:
        """Say, for each knot, whether the value jumps there by more than ``JUMP``."""
        return tuple(
            abs((right[0] + right[1] * knot) - (left[0] + left[1] * knot)) > JUMP
            for knot, left, right in zip(self.knots, self.pieces, self.pieces[1:]))


@dataclass(frozen=True, slots=True)
class Rule:
    """One draw-dependent rule: its name, its area of law, the measure it reads and its kind.

    ``kind`` is ``'K'`` for a continuous knot and ``'J'`` for a jump. ``owner`` is ``'left'``
    or ``'right'`` for a jump (the side that owns the knot value) and empty otherwise.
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
    the piece that owns the knot value itself.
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
        raise NotImplementedError('Unit P-3a writes the trace.')


def add(a: Local, b: Local) -> Local:
    """Return ``a + b``, part by part; no knot."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def sub(a: Local, b: Local) -> Local:
    """Return ``a - b``, part by part; no knot."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def scale(k: float, a: Local) -> Local:
    """Return ``k * a``, part by part; no knot."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def mul(a: Local, b: Local) -> Local:
    """Return the product of two local values; a cubic term raises ``NeedsReview``."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def max2(tr: Trace, rule: str, a: Local, b: Local) -> Local:
    """Return the larger of two local values just past the position.

    The winner is decided at ``side * T0``; equal values return ``a``. The first crossing
    beyond ``T0`` is added to the trace as a continuous change named ``rule``.
    """
    raise NotImplementedError('Unit P-3a writes the primitives.')


def min2(tr: Trace, rule: str, a: Local, b: Local) -> Local:
    """Return the smaller of two local values just past the position; see ``max2``."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def lookup(tr: Trace, sch: Schedule, x: Local) -> Local:
    """Return the schedule's value on the local measure ``x`` and note its next knot.

    The piece is chosen by the measure at ``side * T0``. The next knot in the direction of
    travel is added to the trace at the first root of ``x - knot`` beyond ``T0``, with the
    schedule's jump flag and owner.
    """
    raise NotImplementedError('Unit P-3a writes the primitives.')


def ratio_lookup(tr: Trace, sch: Schedule, num: Local, den: Local) -> Local:
    """Look up a schedule on the ratio ``num / den``; a crossing is a root of ``num - knot * den``."""
    raise NotImplementedError('Unit P-3a writes the primitives.')


def first_root_after(v: float, s: float, q: float, after: float) -> float | None:
    """Return the smallest ``t > after`` with ``v + s*t + q*t*t == 0``, or ``None``."""
    raise NotImplementedError('Unit P-3a writes the primitives.')
