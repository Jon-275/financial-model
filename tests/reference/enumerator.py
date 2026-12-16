"""Exhaustive reference enumerator for funding requests. Standard library only.

This is the independent oracle for one year's withdrawal. It follows the contract in
docs/decisions/engine-architecture.md ("Legal requests and the selection rule").

Coordinate
    Every amount is a total draw `d`, in dollars. `M` is the mandatory amount and `C` the
    discretionary capacity, so `d` runs from `M` to `M + C`. The quote takes a total draw
    and returns the cash margin (cash left after tax and spending). A quote written on the
    discretionary request must be wrapped by the caller.

The contract path
    `legal_draws` builds the legal set, a `LegalDraws`. `enumerate_requests`,
    `uncovered_windows`, `paying_runs` and `unlisted_jumps` accept a `LegalDraws` built by
    `legal_draws` and nothing else, and read the mandatory amount, the capacity and the
    jumps from it, so a sweep cannot run over a different range from the selection.
    `legal_requests(C)` is `legal_draws(0, C)`: it takes no step and no extra amounts.
    Outside the contract: `non_contract_grid` and `enumerate_non_contract_domain` price
    any grid the caller likes, for comparison only. Their result has `contract` False and
    is not a funding answer.

States of a year
    funded     At least one legal request pays. The smallest one is chosen.
    unfunded   No legal request pays. The best failed request is the legal request with
               the largest margin; equal margins go to the smaller request.
    A paying amount that is not a legal request never funds a year. `uncovered_windows`
    counts and names each run of such amounts that the cent sweep can see and that holds
    no paying legal request.

Legal set (`legal_draws`)
    1. `M + n` for every whole n from 0 while `M + n <= M + C`. n = 0 is the request with
       no discretionary draw.
    2. `M + C`, the point where the last account is exhausted.
    3. Each account's exhaustion point, as supplied. It may carry any fraction of a cent.
       One outside [M, M + C] is an error.
    4. At each supplied jump, two whole cents of the total draw. An edge is `k / 100`
       computed directly, never as `M` plus a discretionary amount. A jump that is not
       within 1e-7 of a whole cent gives the cent below and the cent above. A jump within
       1e-7 (inclusive) of a cent counts as on that cent, and the caller must say which
       piece owns the cent: 'left' gives that cent and the next, 'right' gives the cent
       below and that cent. An edge is kept only when `M < edge <= M + C`. A dropped edge
       is named in `dropped_edges`; it never raises.
    The jump and exhaustion lists come from the caller, built from the rule definitions.
    This module never derives them, and never reads the walk. `unlisted_jumps` reports a
    discontinuity the cent sweep can see that no supplied jump explains.

Paying
    A request pays when `margin >= -1e-9`, inclusive, where the threshold is the double
    literal 1e-9. There is no other tolerance. A request with `-1e-9 <= margin < 0` pays
    only because of the allowance; every such legal request is counted and named in
    `Selection.allowance_count` and `Selection.allowance_requests`, chosen or not.
    `Selection.by_allowance` says whether the chosen request is one of them.

Arithmetic
    All inputs to one call must share one type: Decimal, Fraction or float.
    - Decimal and Fraction are exact. Decimal arithmetic that would round raises
      decimal.Inexact. The threshold is the exact value of the double 1e-9, that is
      Decimal(1e-9) or Fraction(1e-9), which is about 1.0000000000000000623e-9. It is
      not Decimal('1e-9'): a margin of -1.00000000000000003e-9 pays under the double and
      would fail under Decimal('1e-9').
    - float uses the engines' formulas (`M + n`, `k / 100`) and compares with the double
      -1e-9 itself. It is not exact. `M + n` and `k / 100` for the same cent can differ by
      one unit in the last place (252.84 + 7 is 259.84000000000003; about 4.7% of random
      cases). So a float legal set can hold two members that are nearly equal, a whole
      dollar and an edge. And `uncovered_windows` can report a one-cent window that is
      false: the sweep's `k / 100` pays, the legal `M + n` beside it pays too, but it is
      not the same number, so it is not inside the window. The error is on the safe
      side: a window is reported that is not there, never the reverse.
    The 1e-7 on-a-cent test is done in exact arithmetic on the exact value of the inputs.

Invariants
    I1 The returned request is a member of the domain it was given. On the contract path
       that domain is a legal set built by `legal_draws`.
    I2 Funded: no smaller domain member pays. Unfunded: no domain member pays.
    I3 Every domain member is priced exactly once, ascending, with no early exit, so the
       answer never depends on the margin being monotone.
    I4 Allowance cases are counted and named, never hidden and never called unfunded.
    I5 An edge outside (M, M + C] is not legal and is named.

Limits, stated so they are not mistaken for proof
    - The cent sweep prices whole cents of the total draw and its two bounds. A paying
      window that holds no whole cent is not seen.
    - A `LegalDraws` is marked by `legal_draws`. The mark stops a hand-built or copied
      set by accident. It does not stop code that sets the mark on purpose.
    - `unlisted_jumps` sees a jump only when the margin changes by more than
      `slope_limit` dollars per dollar of draw between two neighbouring sweep points.
    - A sweep is refused above 1,000,000 points; larger ranges need bounds.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction

MAX_DOMAIN = 1_000_000
ALLOWANCE = 1e-9
ON_CENT = 1e-7
Number = Decimal | Fraction | float
QuoteFunction = Callable[[Number], Number]
Window = tuple[Number, Number]
# Built from the negated double: unary minus on a Decimal would round to the context's precision.
_PAYS_FROM = {float: -ALLOWANCE, Decimal: Decimal(-ALLOWANCE), Fraction: Fraction(-ALLOWANCE)}
_ON_CENT_EXACT = Fraction(ON_CENT)
_BUILT = object()


@dataclass(frozen=True)
class Selection:
    """Result of pricing every legal request once.

    Funded: `request` is the smallest request that pays and `below` is the next smaller
    domain element (None only at the domain minimum). Unfunded: `request` is the best
    failed request (largest margin, ties to the smaller request) and `below` is None.
    `later_failures` counts failing requests above a funded one.

    `allowance_count` counts every priced domain member whose margin is in the allowance
    band (`-1e-9 <= margin < 0`), chosen or not, and `allowance_requests` names them. It is
    not the design record's per-run count, which is of requests that counted as paying:
    a member above the chosen request is in `allowance_count` and never counted as paying.
    `by_allowance` is the figure to compare with the record: add it up over the years of a run.

    `contract` is True only for a selection over a legal set built by `legal_draws`. A
    selection with `contract` False priced a grid outside the contract and is not a
    funding answer, whatever `funded` says.
    """
    funded: bool
    request: Number
    margin: Number
    below: Number | None
    below_margin: Number | None
    priced: int
    domain_size: int
    paying_count: int
    later_failures: int
    allowance_count: int = 0
    allowance_requests: tuple[Number, ...] = ()
    contract: bool = False

    @property
    def by_allowance(self) -> bool:
        """Report whether the chosen request pays only because of the allowance."""
        return self.funded and self.request in self.allowance_requests


@dataclass(frozen=True)
class Jump:
    """A draw at which the margin jumps. `owner` ('left' or 'right') names the piece that owns a jump on a whole cent."""
    at: Number
    owner: str | None = None


@dataclass(frozen=True)
class LegalDraws:
    """The legal set for one year, built only by `legal_draws`.

    `requests` ascending, the `edges` kept, the `dropped_edges` outside (M, M + C], the
    `mandatory` amount M, the `top` M + C and the `jumps` it was built from. `built` is
    the mark `legal_draws` sets; one made any other way, `dataclasses.replace` included,
    lacks it and is refused by the selection and the sweeps.
    """
    requests: tuple[Number, ...]
    edges: tuple[Number, ...]
    dropped_edges: tuple[Number, ...]
    mandatory: Number
    top: Number
    jumps: tuple[Jump, ...] = ()
    built: object = field(default=None, init=False, repr=False, compare=False)


def _number(value: object, label: str, kind: type | None = None) -> type:
    """Return the type of a finite Decimal, Fraction or float; reject every other type and a type that is not `kind`."""
    found = type(value)
    if found not in _PAYS_FROM or (found is not Fraction and not math.isfinite(value)):
        raise TypeError(f'{label} must be a finite Decimal, Fraction or float, got {value!r}')
    if kind is not None and found is not kind:
        raise TypeError(f'{label} must be a {kind.__name__} like the other amounts, got {value!r}')
    return found


def pays(margin: Number) -> bool:
    """Report whether a margin pays: at least minus the double 1e-9, inclusive, in the margin's own type."""
    return margin >= _PAYS_FROM[_number(margin, 'margin')]


def _on_allowance(margin: Number) -> bool:
    """Report whether a margin pays only because of the allowance."""
    return pays(margin) and margin < 0


def _sum(left: Number, right: Number | int) -> Number:
    """Add two amounts; a Decimal sum that would round raises decimal.Inexact."""
    with localcontext() as context:
        context.traps[Inexact] = True
        return left + right


def _cent(kind: type, count: int) -> Number:
    """Return `count` whole cents as `count / 100` computed directly; a Decimal cent that would round raises."""
    if kind is Decimal:
        with localcontext() as context:
            context.traps[Inexact] = True
            return Decimal(count).scaleb(-2)
    return Fraction(count, 100) if kind is Fraction else count / 100


def non_contract_grid(capacity: Number, extras: Iterable[Number] = (),
                      step: Number | None = None) -> tuple[Number, ...]:
    """Return a grid that is NOT the funding contract: 0, step, 2*step ... up to capacity, plus extras, plus capacity.

    Any step and any extra amount is accepted, so the grid can hold requests the contract forbids,
    a cent grid for example. Use it only to compare against the contract, with
    `enumerate_non_contract_domain`. The legal set comes from `legal_draws`. The step defaults to
    one dollar. An extra outside [0, capacity] is an error. Decimal arithmetic that would round
    raises decimal.Inexact instead of rounding.
    """
    kind = _number(capacity, 'capacity')
    step = kind(1) if step is None else step
    _number(step, 'step', kind)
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
        _number(extra, 'extra request', kind)
        if not 0 <= extra <= capacity:
            raise ValueError(f'extra request {extra} is outside [0, {capacity}]')
        points.add(extra)
    if len(points) > MAX_DOMAIN:
        raise ValueError(f'domain of {len(points)} requests exceeds {MAX_DOMAIN}')
    return tuple(sorted(points))


def _edge_cents(jump: Jump) -> tuple[int, int]:
    """Return the two whole-cent counts either side of a jump, using the owner when the jump is on a cent."""
    if jump.owner not in (None, 'left', 'right'):
        raise ValueError(f"jump owner must be 'left', 'right' or None, got {jump.owner!r}")
    at = Fraction(jump.at)
    near = round(at * 100)
    if abs(at - Fraction(near, 100)) > _ON_CENT_EXACT:
        below = math.floor(at * 100)
        return below, below + 1
    if jump.owner is None:
        raise ValueError(f'jump at {jump.at} is on a whole cent: say which piece owns the cent')
    return (near, near + 1) if jump.owner == 'left' else (near - 1, near)


def _as_jumps(jumps: Iterable[Jump | Number], kind: type) -> list[Jump]:
    """Return the supplied jumps as Jump records after checking each amount's type."""
    listed = [item if isinstance(item, Jump) else Jump(item) for item in jumps]
    for jump in listed:
        _number(jump.at, 'jump', kind)
    return listed


def legal_draws(mandatory: Number, capacity: Number, exhaustion: Iterable[Number] = (),
                jumps: Iterable[Jump | Number] = ()) -> LegalDraws:
    """Build the legal set of total draws from the mandatory amount, the capacity and the supplied points.

    See the module docstring for the four kinds of legal request. Exhaustion points and jumps are
    total draws. A bare number in `jumps` is a jump with no owner. The result carries the mandatory
    amount, the top and the jumps, and is the only thing the selection and the sweeps accept.
    """
    kind = _number(mandatory, 'mandatory amount')
    _number(capacity, 'capacity', kind)
    if mandatory < 0 or capacity < 0:
        raise ValueError(f'mandatory amount {mandatory} and capacity {capacity} must not be negative')
    count = int(capacity) + 1
    if count > MAX_DOMAIN:
        raise ValueError(f'domain of {count} requests exceeds {MAX_DOMAIN}')
    top = _sum(mandatory, capacity)
    points = {_sum(mandatory, n) for n in range(count)}
    points.add(top)
    for point in exhaustion:
        _number(point, 'exhaustion point', kind)
        if not mandatory <= point <= top:
            raise ValueError(f'exhaustion point {point} is outside [{mandatory}, {top}]')
        points.add(point)
    kept: set[Number] = set()
    dropped: set[Number] = set()
    listed = _as_jumps(jumps, kind)
    for jump in listed:
        for cents in _edge_cents(jump):
            edge = _cent(kind, cents)
            (kept if mandatory < edge <= top else dropped).add(edge)
    points |= kept
    if len(points) > MAX_DOMAIN:
        raise ValueError(f'domain of {len(points)} requests exceeds {MAX_DOMAIN}')
    legal = LegalDraws(tuple(sorted(points)), tuple(sorted(kept)), tuple(sorted(dropped)), mandatory, top,
                       tuple(listed))
    object.__setattr__(legal, 'built', _BUILT)
    return legal


def legal_requests(capacity: Number) -> LegalDraws:
    """Return the legal set for a year with no mandatory amount, no exhaustion point and no jump: `legal_draws(0, capacity)`.

    It takes no step and no extra amounts, so it cannot hold a request the contract forbids.
    """
    return legal_draws(_number(capacity, 'capacity')(0), capacity)


def _legal(legal: object) -> LegalDraws:
    """Return the legal set after requiring that `legal_draws` built it; a bare domain or a copy is refused."""
    if not isinstance(legal, LegalDraws) or legal.built is not _BUILT:
        raise TypeError('the contract path takes a LegalDraws built by legal_draws; '
                        f'got {type(legal).__name__}. Use enumerate_non_contract_domain for any other grid')
    return legal


def _checked_domain(domain: Sequence[Number]) -> tuple[Number, ...]:
    """Return the domain as a tuple after requiring it to be non-empty, one type, nonnegative and strictly ascending."""
    ordered = tuple(domain)
    if not ordered:
        raise ValueError('domain is empty: there is no legal request to price')
    kind = _number(ordered[0], 'domain request')
    for value in ordered:
        _number(value, 'domain request', kind)
    if ordered[0] < 0 or any(b <= a for a, b in zip(ordered, ordered[1:])):
        raise ValueError('domain must be strictly ascending and nonnegative')
    return ordered


def _price(quote: QuoteFunction, ordered: Sequence[Number]) -> list[Number]:
    """Quote every request once, in the order given; errors from the quote propagate."""
    kind = type(ordered[0])
    margins = [quote(request) for request in ordered]
    for request, margin in zip(ordered, margins):
        _number(margin, f'margin at request {request}', kind)
    return margins


def enumerate_requests(quote: QuoteFunction, legal: LegalDraws) -> Selection:
    """Price every legal request and return the smallest that pays, or the best failed one. This is the contract.

    `legal` must be a `LegalDraws` built by `legal_draws`; a bare sequence raises TypeError.
    """
    return _select(quote, _legal(legal).requests, True)


def enumerate_non_contract_domain(quote: QuoteFunction, domain: Sequence[Number]) -> Selection:
    """Price any ascending domain with the selection rule. This is NOT the funding contract.

    The domain may hold requests the contract forbids, so a `funded` result here does not mean the
    year is funded. The result has `contract` False. Use it only to compare a grid with the
    contract answer from `enumerate_requests`.
    """
    return _select(quote, _checked_domain(domain), False)


def _select(quote: QuoteFunction, ordered: Sequence[Number], contract: bool) -> Selection:
    """Price the whole ordered domain once and apply the selection rule; `contract` is recorded in the result."""
    margins = _price(quote, ordered)
    paying = [index for index, margin in enumerate(margins) if pays(margin)]
    allowed = tuple(ordered[index] for index in paying if _on_allowance(margins[index]))
    size = len(ordered)
    if not paying:
        best = margins.index(max(margins))
        return Selection(False, ordered[best], margins[best], None, None, size, size, 0, 0, contract=contract)
    first = paying[0]
    below, below_margin = (ordered[first - 1], margins[first - 1]) if first else (None, None)
    later = sum(1 for margin in margins[first + 1:] if not pays(margin))
    return Selection(True, ordered[first], margins[first], below, below_margin, size, size,
                     len(paying), later, len(allowed), allowed, contract)


def _cent_grid(low: Number, high: Number) -> tuple[Number, ...]:
    """Return low, every whole cent of the total draw between low and high, and high, ascending; too many points raises."""
    first = math.ceil(Fraction(low) * 100)
    last = math.floor(Fraction(high) * 100)
    if last - first + 1 > MAX_DOMAIN:
        raise ValueError(f'sweep of {last - first + 1} cents exceeds {MAX_DOMAIN}; pass narrower low and high bounds')
    points = {_cent(type(low), count) for count in range(first, last + 1)}
    return tuple(sorted(points | {low, high}))


def _sweep(quote: QuoteFunction, legal: LegalDraws, low: Number | None,
           high: Number | None) -> tuple[tuple[Number, ...], list[Number]]:
    """Check the sweep bounds against the legal set's own [M, M + C], then price the cent grid between them."""
    base, limit = _legal(legal).mandatory, legal.top
    kind = type(base)
    bottom = base if low is None else low
    top = limit if high is None else high
    _number(bottom, 'low', kind)
    _number(top, 'high', kind)
    if not base <= bottom <= top <= limit:
        raise ValueError(f'sweep bounds [{bottom}, {top}] must lie inside [{base}, {limit}]')
    grid = _cent_grid(bottom, top)
    return grid, _price(quote, grid)


def _runs(margins: Sequence[Number]) -> list[tuple[int, int]]:
    """Return (first index, last index) of each maximal run of consecutive paying margins."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index in range(len(margins) + 1):
        paying = index < len(margins) and pays(margins[index])
        if paying and start is None:
            start = index
        elif not paying and start is not None:
            runs.append((start, index - 1))
            start = None
    return runs


def paying_runs(quote: QuoteFunction, legal: LegalDraws, low: Number | None = None,
                high: Number | None = None) -> list[Window]:
    """Sweep every whole cent of the total draw in [low, high] and return every paying run, covered or not.

    The sweep is the one `uncovered_windows` makes. Each run is (first paying amount, last paying
    amount). It shows what the sweep saw before any run is set aside as covered.
    """
    grid, margins = _sweep(quote, legal, low, high)
    return [(grid[first], grid[last]) for first, last in _runs(margins)]


def uncovered_windows(quote: QuoteFunction, legal: LegalDraws, low: Number | None = None,
                      high: Number | None = None) -> list[Window]:
    """Sweep every whole cent of the total draw in [low, high] and return each paying run that holds no paying legal request.

    `legal` must be a `LegalDraws` built by `legal_draws`. The mandatory amount M and the top
    M + C are read from it and cannot be passed, so the sweep and the selection share one range.
    The bounds are inclusive, are priced themselves and default to the whole of [M, M + C]. The
    cents are `k / 100`, never M plus cents of the request. Paying uses the same -1e-9 rule as the
    selection. A sweep of more than 1,000,000 cents is refused, so a large capacity needs bounds
    around the edge under test. Each window is (first paying amount, last paying amount) of a
    maximal run of consecutive paying sweep points inside the bounds; a run cut by a bound is
    reported as it appears inside them.

    A run is covered only when a legal request inside it pays. A legal request inside the run
    that is not a sweep point is priced once more and must pay itself: lying between two paying
    cents is not enough. A non-empty result means paying amounts exist that no paying legal
    request stands for: the count is the length of the list. A paying window that holds no whole
    cent is not seen, and nothing outside the bounds is priced apart from those legal requests.
    In float a one-cent window can be false, on the safe side: see "Arithmetic" in the module
    docstring.
    """
    grid, margins = _sweep(quote, legal, low, high)
    members = legal.requests
    swept = dict(zip(grid, margins))
    windows: list[Window] = []
    for start, end in _runs(margins):
        first, last = grid[start], grid[end]
        inside = members[bisect_left(members, first):bisect_right(members, last)]
        if not any(pays(swept[member] if member in swept else _price(quote, (member,))[0]) for member in inside):
            windows.append((first, last))
    return windows


def unlisted_jumps(quote: QuoteFunction, legal: LegalDraws, low: Number | None = None,
                   high: Number | None = None,
                   slope_limit: Fraction = Fraction(2)) -> list[tuple[Number, Number, Fraction]]:
    """Sweep the cents of the total draw and return each discontinuity that no jump of the legal set explains.

    `legal` must be a `LegalDraws` built by `legal_draws`; the range and the jump list are read
    from it, so the check is made against the jumps the legal set was really built from. Two
    neighbouring sweep points show a discontinuity when the margin changes between them by more
    than `slope_limit` dollars per dollar of draw. It is explained when a jump of the legal set
    lies between the two points, or within 1e-7 of either. Each result is (point below, point
    above, change in margin). A non-empty result means the caller's jump list is incomplete, so
    the legal set is missing edges. A jump smaller than `slope_limit` times the gap is not seen.
    """
    grid, margins = _sweep(quote, legal, low, high)
    listed = [Fraction(jump.at) for jump in legal.jumps]
    missed: list[tuple[Number, Number, Fraction]] = []
    for index in range(1, len(grid)):
        lower, upper = Fraction(grid[index - 1]), Fraction(grid[index])
        change = Fraction(margins[index]) - Fraction(margins[index - 1])
        if abs(change) <= slope_limit * (upper - lower):
            continue
        if not any(lower - _ON_CENT_EXACT <= at <= upper + _ON_CENT_EXACT for at in listed):
            missed.append((grid[index - 1], grid[index], change))
    return missed


def is_pure(quote: QuoteFunction, domain: LegalDraws | Sequence[Number]) -> bool:
    """Quote a legal set or any ascending domain ascending, then again descending, and report whether every margin repeated."""
    ordered = _legal(domain).requests if isinstance(domain, LegalDraws) else _checked_domain(domain)
    forward = _price(quote, ordered)
    backward = _price(quote, ordered[::-1])
    return forward == backward[::-1]
