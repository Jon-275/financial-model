"""Exhaustive reference enumerator for funding requests. Standard library only.

The caller supplies the whole legal domain; the quote returns only the cash margin
(cash left after tax and spending, negative when bills are unpaid). Every domain
element is priced exactly once, in ascending order, with no early exit and no
tolerance, so the answer never depends on the margin being monotone.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, Inexact, localcontext

MAX_DOMAIN = 1_000_000
CENT = Decimal('0.01')
QuoteFunction = Callable[[Decimal], Decimal]
Window = tuple[Decimal, Decimal]


@dataclass(frozen=True)
class Selection:
    """Result of pricing every legal request once.

    Funded: `request` is the smallest request whose margin is at least zero and `below`
    is the next smaller domain element (None only at the domain minimum). Unfunded:
    `request` is the best failed request (largest margin, ties to the smaller request)
    and `below` is None. `later_failures` counts failing requests above a funded one.
    """
    funded: bool
    request: Decimal
    margin: Decimal
    below: Decimal | None
    below_margin: Decimal | None
    priced: int
    domain_size: int
    paying_count: int
    later_failures: int


def _exact(value: object, label: str) -> Decimal:
    """Return a finite Decimal unchanged; reject floats, ints, bools, subclasses, NaN and infinity."""
    if type(value) is not Decimal or not value.is_finite():
        raise TypeError(f'{label} must be a finite Decimal, got {value!r}')
    return value


def legal_requests(capacity: Decimal, extras: Iterable[Decimal] = (),
                   step: Decimal = Decimal(1)) -> tuple[Decimal, ...]:
    """Return 0, step, 2*step ... up to capacity, plus extras, plus capacity itself, sorted and unique.

    Capacity is always present so an account that exhausts between two steps is priced.
    Extras are cutoff edges supplied by the caller; one outside [0, capacity] is an error.
    Arithmetic that would round raises decimal.Inexact instead of rounding.
    """
    _exact(capacity, 'capacity')
    _exact(step, 'step')
    if capacity < 0:
        raise ValueError(f'capacity {capacity} is negative')
    if step <= 0:
        raise ValueError(f'step {step} is not positive')
    with localcontext() as context:
        context.traps[Inexact] = True
        count = int(capacity // step) + 1
        if count > MAX_DOMAIN:
            raise ValueError(f'domain of {count} requests exceeds {MAX_DOMAIN}')
        points = {step * n for n in range(count)}
    points.add(capacity)
    for extra in extras:
        if not 0 <= _exact(extra, 'extra request') <= capacity:
            raise ValueError(f'extra request {extra} is outside [0, {capacity}]')
        points.add(extra)
    if len(points) > MAX_DOMAIN:
        raise ValueError(f'domain of {len(points)} requests exceeds {MAX_DOMAIN}')
    return tuple(sorted(points))


def _checked_domain(domain: Sequence[Decimal]) -> tuple[Decimal, ...]:
    """Return the domain as a tuple after requiring it to be non-empty, exact, nonnegative and strictly ascending."""
    ordered = tuple(domain)
    if not ordered:
        raise ValueError('domain is empty: there is no legal request to price')
    for value in ordered:
        _exact(value, 'domain request')
    if ordered[0] < 0 or any(b <= a for a, b in zip(ordered, ordered[1:])):
        raise ValueError('domain must be strictly ascending and nonnegative')
    return ordered


def _price(quote: QuoteFunction, ordered: Sequence[Decimal]) -> list[Decimal]:
    """Quote every request once, in the order given; errors from the quote propagate."""
    return [_exact(quote(request), f'margin at request {request}') for request in ordered]


def enumerate_requests(quote: QuoteFunction, domain: Sequence[Decimal]) -> Selection:
    """Price the whole domain and return the smallest paying request, or the best failed one."""
    ordered = _checked_domain(domain)
    margins = _price(quote, ordered)
    paying = [index for index, margin in enumerate(margins) if margin >= 0]
    size = len(ordered)
    if not paying:
        best = max(range(size), key=lambda index: (margins[index], -ordered[index]))
        return Selection(False, ordered[best], margins[best], None, None, size, size, 0, 0)
    first = paying[0]
    below, below_margin = (ordered[first - 1], margins[first - 1]) if first else (None, None)
    if below_margin is not None and not below_margin < 0:
        raise AssertionError('the request below the smallest paying request must fail')
    later = sum(1 for margin in margins[first + 1:] if margin < 0)
    return Selection(True, ordered[first], margins[first], below, below_margin, size, size, len(paying), later)


def _cent_grid(low: Decimal, high: Decimal) -> tuple[Decimal, ...]:
    """Return low, every whole cent between low and high, and high, ascending; more than MAX_DOMAIN cents raises."""
    with localcontext() as context:
        context.traps[Inexact] = True
        first = int(low // CENT) + (1 if low % CENT else 0)
        last = int(high // CENT)
        if last - first + 1 > MAX_DOMAIN:
            raise ValueError(f'sweep of {last - first + 1} cents exceeds {MAX_DOMAIN}; pass narrower low and high bounds')
        points = {CENT * n for n in range(first, last + 1)}
    return tuple(sorted(points | {low, high}))


def uncovered_windows(quote: QuoteFunction, capacity: Decimal, domain: Sequence[Decimal],
                      low: Decimal = Decimal(0), high: Decimal | None = None) -> list[Window]:
    """Sweep every cent in [low, high] and return each paying run that holds no domain element.

    The bounds are inclusive, are priced themselves and default to the whole of [0, capacity].
    A sweep of more than 1,000,000 cents is refused, so a large capacity needs bounds around
    the edge under test. Each window is (first paying amount, last paying amount) of a maximal
    run of consecutive paying amounts inside the bounds; a run cut by a bound is reported as it
    appears inside them. A non-empty result means the domain missed an edge: a request can pay
    between two domain elements. A paying window narrower than one cent is not seen, and
    nothing outside the bounds is priced.
    """
    members = _checked_domain(domain)
    limit = _exact(capacity, 'capacity')
    top = limit if high is None else _exact(high, 'high')
    if not 0 <= _exact(low, 'low') <= top <= limit:
        raise ValueError(f'sweep bounds [{low}, {top}] must lie inside [0, {capacity}]')
    grid = _cent_grid(low, top)
    margins = _price(quote, grid)
    windows: list[Window] = []
    start: int | None = None
    for index in range(len(grid) + 1):
        pays = index < len(grid) and margins[index] >= 0
        if pays and start is None:
            start = index
        elif not pays and start is not None:
            first, last = grid[start], grid[index - 1]
            if not any(first <= member <= last for member in members):
                windows.append((first, last))
            start = None
    return windows


def is_pure(quote: QuoteFunction, domain: Sequence[Decimal]) -> bool:
    """Quote the domain ascending, then again descending, and report whether every margin repeated."""
    ordered = _checked_domain(domain)
    forward = _price(quote, ordered)
    backward = _price(quote, ordered[::-1])
    return forward == backward[::-1]
