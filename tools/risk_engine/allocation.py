"""Split one total draw across the accounts, and describe the split as schedules.

``allocation_facts`` and ``plain_draws`` are the released arithmetic, moved here from the
funding search unchanged. ``schedules`` and ``roth_layer_schedules`` say the same thing as
pieces of the total draw, and ``exhaustion`` lists the draws at which an account, a Roth
access layer or all capacity is used up.
The coordinate is the total draw between the mandatory distribution and capacity; a draw
below the mandatory amount is the transaction at the mandatory amount.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import accumulate
from math import ulp
from typing import TYPE_CHECKING

from .schedule import T0, Local, Schedule, Trace, lookup, max2, min2, sub

if TYPE_CHECKING:
    from .funding import FundingInputs

EXHAUSTION_KINDS = ('brokerage', 'traditional', 'roth', 'roth_layer', 'capacity')
ACCOUNT_RULES = ('Brokerage draw', 'Traditional draw', 'Roth draw')
# The conversion is capped by what is left of the opening balance, by the request and,
# in the second withdrawal order, by the unused headroom.
CONVERSION_RULES = ('Conversion balance cap', 'Conversion request cap', 'Conversion headroom cap')


@dataclass(frozen=True, slots=True)
class AllocationFacts:
    """Account access for one year and the draw at which each account takes over."""

    taxable: float
    traditional: float
    roth: float
    mandatory: float
    headroom: float
    opening_traditional: float
    requested_conversion: float
    order: int
    broker_low: float
    broker_high: float
    traditional_high: float
    capacity: float


@dataclass(frozen=True, slots=True)
class Exhaustion:
    """A draw at which an account, a Roth access layer or all capacity is used up.

    ``kind`` is one of ``EXHAUSTION_KINDS``. A ``roth_layer`` point is tagged, not judged:
    whether it is a legal request is decided where requests are chosen, not here.
    """

    draw: float
    account: str
    kind: str


def allocation_facts(cash: FundingInputs) -> AllocationFacts:
    """Derive the takeover draws from a year's account access and withdrawal order."""
    capacity = cash.taxable_available + cash.traditional_available + cash.roth_available
    room = max(0.0, cash.traditional_available - cash.mandatory)
    preferred = min(room, cash.headroom) if cash.order == 2 else 0.0
    broker_low = (cash.traditional_available if preferred >= room
                  else cash.mandatory + preferred)
    broker_high = broker_low + cash.taxable_available
    traditional_high = cash.traditional_available + cash.taxable_available
    return AllocationFacts(
        cash.taxable_available, cash.traditional_available, cash.roth_available, cash.mandatory,
        cash.headroom, cash.opening_traditional, cash.requested_conversion, cash.order,
        broker_low, broker_high, traditional_high, capacity)


def plain_draws(a: AllocationFacts, draw: float, convert: bool) -> tuple[float, float, float, float]:
    """Return the brokerage, traditional and Roth draws and the conversion for a total draw.

    An account pays its whole balance once the draw reaches its takeover point, so the
    balance itself is returned there and not a difference that can fall a last bit short.
    """
    taxable = (a.taxable if draw >= a.broker_high
               else min(a.taxable, max(0.0, draw - a.broker_low)))
    if draw >= a.traditional_high:
        traditional = a.traditional
    elif draw <= a.broker_high:
        traditional = min(max(draw, a.mandatory), a.broker_low)
    else:
        traditional = min(a.traditional, max(a.broker_low, draw - a.taxable))
    roth = (a.roth if draw >= a.capacity
            else min(a.roth, max(0.0, draw - a.traditional_high)))
    conversion = 0.0
    if convert:
        conversion = min(max(0.0, a.opening_traditional - traditional), a.requested_conversion)
        if a.order == 2:
            conversion = min(conversion, max(0.0, a.headroom - max(0.0, traditional - a.mandatory)))
    return taxable, traditional, roth, conversion


def _checked(a: AllocationFacts) -> None:
    """Refuse facts whose takeover draws do not ascend from the mandatory amount."""
    if not 0.0 <= a.mandatory <= a.broker_low <= a.broker_high <= a.traditional_high <= a.capacity:
        raise ValueError('The takeover draws must ascend from a mandatory distribution of zero or more to capacity.')


def _layer_knots(a: AllocationFacts, access: tuple[float, ...]) -> tuple[tuple[float, float], ...]:
    """Return, for each Roth access layer, the total draws at which it starts and stops paying.

    The Roth access is the layers added up, but two ways of adding them can differ in the
    last place, so a knot is held at capacity and only a larger difference is refused.
    """
    _checked(a)
    through = tuple(accumulate(access))
    close = max(1e-9, 8 * ulp(a.capacity))
    if any(limit < 0 for limit in access) or (access and abs(through[-1] - a.roth) > close):
        raise ValueError('The Roth access layers must be non-negative and add up to the Roth access.')
    return tuple((min(a.capacity, a.traditional_high + used), min(a.capacity, a.traditional_high + covered))
                 for used, covered in zip((0.0,) + through, through))


def _traditional_exhausted(a: AllocationFacts) -> float:
    """Return the draw at which the traditional account is used up.

    In the second order, headroom at or above the room empties the account before the
    brokerage is touched; otherwise it empties after the brokerage.
    """
    return a.broker_low if a.broker_low >= a.traditional else a.traditional_high


def schedules(a: AllocationFacts) -> tuple[Schedule, Schedule, Schedule]:
    """Return the brokerage, traditional and Roth draws as schedules of the total draw.

    Each schedule equals ``plain_draws`` at every draw. An exhaustion knot is owned by the
    piece above it, whose constant is the balance itself. The traditional account pays the
    mandatory amount, then (second order) its headroom slice up to ``broker_low``, waits
    while the brokerage pays, and pays the rest between ``broker_high`` and ``traditional_high``.
    """
    _checked(a)
    brokerage = Schedule(
        ACCOUNT_RULES[0], 'draw', (a.broker_low, a.broker_high),
        ((0.0, 0.0), (-a.broker_low, 1.0), (a.taxable, 0.0)), ('right', 'right'))
    # The released split holds the traditional draw at ``broker_low`` up to and including
    # ``broker_high``; when no later traditional segment exists the balance owns that knot.
    waits = 'left' if a.broker_high < a.traditional_high else 'right'
    traditional = Schedule(
        ACCOUNT_RULES[1], 'draw', (a.mandatory, a.broker_low, a.broker_high, a.traditional_high),
        ((a.mandatory, 0.0), (0.0, 1.0), (a.broker_low, 0.0), (-a.taxable, 1.0), (a.traditional, 0.0)),
        ('right', 'right', waits, 'right'))
    roth = Schedule(
        ACCOUNT_RULES[2], 'draw', (a.traditional_high, a.capacity),
        ((0.0, 0.0), (-a.traditional_high, 1.0), (a.roth, 0.0)), ('right', 'right'))
    return brokerage, traditional, roth


def _valued(value: float, local: Local) -> Local:
    """Return a local value with its slopes kept and its value replaced."""
    return value, local[1], local[2]


def local_draws(tr: Trace, a: AllocationFacts, d: Local, convert: bool) -> tuple[Local, Local, Local, Local]:
    """Return the three draws and the conversion as local values; their values equal ``plain_draws``.

    The slopes come from the account schedules and the conversion caps, each of which notes
    in the trace how far the draw can move before it changes. The values are the released
    split's own, so a balance is the balance itself. A draw above capacity is refused.
    """
    if d[0] > a.capacity:
        raise ValueError('A draw above capacity has no account split.')
    plain = plain_draws(a, d[0], convert)
    brokerage, traditional, roth = (
        _valued(value, lookup(tr, schedule, d)) for value, schedule in zip(plain, schedules(a)))
    zero = (0.0, 0.0, 0.0)
    if not convert:
        return brokerage, traditional, roth, zero
    left = max2(tr, CONVERSION_RULES[0], zero, sub((a.opening_traditional, 0.0, 0.0), traditional))
    conversion = min2(tr, CONVERSION_RULES[1], left, (a.requested_conversion, 0.0, 0.0))
    if a.order == 2:
        # The traditional draw is never below the mandatory amount, so the headroom used needs no floor.
        used = sub(traditional, (a.mandatory, 0.0, 0.0))
        unused = max2(tr, CONVERSION_RULES[2], zero, sub((a.headroom, 0.0, 0.0), used))
        conversion = min2(tr, CONVERSION_RULES[2], conversion, unused)
    return brokerage, traditional, roth, _valued(plain[3], conversion)


def split_knots(a: AllocationFacts, convert: bool) -> tuple[float, ...]:
    """Return, ascending, every total draw at which a draw or the conversion changes piece.

    These are the knots of the three account schedules and, when converting, the draws at
    which the traditional draw reaches a conversion cap: what is left of the opening balance
    runs out or falls to the request and, in the second order, the unused headroom meets the
    request. A traditional amount maps to a draw on the two pieces where the traditional
    account pays dollar for dollar.
    """
    found = {knot for schedule in schedules(a) for knot in schedule.knots}
    if convert:
        targets = [a.opening_traditional, a.opening_traditional - a.requested_conversion]
        if a.order == 2:
            targets += [a.mandatory + a.headroom, a.mandatory + a.headroom - a.requested_conversion]
        for target in targets:
            if a.mandatory < target < a.broker_low:
                found.add(target)
            elif a.broker_low < target < a.traditional:
                found.add(target + a.taxable)
    return tuple(sorted(knot for knot in found if a.mandatory <= knot <= a.capacity))


def knot_ahead(a: AllocationFacts, pos: float, side: int, convert: bool) -> float | None:
    """Return the nearest split knot strictly between ``pos`` and ``T0`` past it, or ``None``.

    The local draws choose their piece ``T0`` past the position, so a knot inside that gap
    is already behind them while the released split at ``pos`` has not reached it. Their
    values and slopes would then come from two pieces; the local quote describes such a
    position from the knot instead.
    """
    inside = [knot for knot in split_knots(a, convert) if 0.0 < side * (knot - pos) < T0]
    return min(inside, key=lambda knot: side * (knot - pos)) if inside else None


def exhaustion(a: AllocationFacts, access: tuple[float, ...] = ()) -> tuple[Exhaustion, ...]:
    """List the exhaustion points in ascending draw order, the last one capacity.

    ``access`` is the Roth access by layer. Points equal to the mandatory amount and
    duplicates are kept and named. Headroom and conversion-cap knots are not exhaustion points.
    Accounts are ``brokerage``, ``traditional``, ``roth_layer_1`` and so on, ``roth`` and
    ``all``; points at one draw keep that order.
    """
    layers = _layer_knots(a, access)
    points = (
        Exhaustion(a.broker_high, 'brokerage', 'brokerage'),
        Exhaustion(_traditional_exhausted(a), 'traditional', 'traditional'),
        *(Exhaustion(stop, f'roth_layer_{number}', 'roth_layer') for number, (_, stop) in enumerate(layers, 1)),
        Exhaustion(a.capacity, 'roth', 'roth'),
        Exhaustion(a.capacity, 'all', 'capacity'),
    )
    return tuple(sorted(points, key=lambda point: point.draw))


def roth_layer_schedules(a: AllocationFacts, access: tuple[float, ...]) -> tuple[Schedule, ...]:
    """Return each Roth access layer's draw as a schedule of the total draw.

    A layer pays nothing up to the draw that uses up the layers before it, then dollar for
    dollar, then its whole access from its exhaustion knot, which the access itself owns.
    """
    return tuple(
        Schedule(f'Roth layer {number} draw', 'draw', (start, stop),
                 ((0.0, 0.0), (-start, 1.0), (float(limit), 0.0)), ('right', 'right'))
        for number, ((start, stop), limit) in enumerate(zip(_layer_knots(a, access), access), 1))
