"""Split one total draw across the accounts, and describe the split as schedules.

``allocation_facts`` and ``plain_draws`` are the released arithmetic, moved here from the
funding search unchanged. The schedule functions are interface only: unit P-4 writes them.
The coordinate is the total draw between the mandatory distribution and capacity; a draw
below the mandatory amount is the transaction at the mandatory amount.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .schedule import Local, Schedule, Trace

if TYPE_CHECKING:
    from .funding import FundingInputs

EXHAUSTION_KINDS = ('brokerage', 'traditional', 'roth', 'roth_layer', 'capacity')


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


def schedules(a: AllocationFacts) -> tuple[Schedule, Schedule, Schedule]:
    """Return the brokerage, traditional and Roth draws as schedules of the total draw."""
    raise NotImplementedError('Unit P-4 writes the allocation schedules.')


def local_draws(tr: Trace, a: AllocationFacts, d: Local, convert: bool) -> tuple[Local, Local, Local, Local]:
    """Return the three draws and the conversion as local values; their values equal ``plain_draws``."""
    raise NotImplementedError('Unit P-4 writes the allocation schedules.')


def exhaustion(a: AllocationFacts, access: tuple[float, ...] = ()) -> tuple[Exhaustion, ...]:
    """List the exhaustion points in ascending draw order, the last one capacity.

    ``access`` is the Roth access by layer. Points equal to the mandatory amount and
    duplicates are kept and named. Headroom and conversion-cap knots are not exhaustion points.
    """
    raise NotImplementedError('Unit P-4 writes the allocation schedules.')


def roth_layer_schedules(a: AllocationFacts, access: tuple[float, ...]) -> tuple[Schedule, ...]:
    """Return each Roth access layer's draw as a schedule of the total draw."""
    raise NotImplementedError('Unit P-4 writes the allocation schedules.')
