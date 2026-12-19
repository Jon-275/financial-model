"""Choose a year's draw by walking the pieces of its cash margin (P-5, owner rulings of 2026-12-16 and 12-17).

The variable is the total draw ``x``. ``M`` is the forced distribution (RMD or SEPP) and ``C``
the year's capacity. Every draw from 0 to ``M`` is the same transaction, so ``M`` is the
zero-discretionary request.

Legal requests ``L`` (``next_legal_request`` and ``legal_below`` are the only code that builds them):
    1. ``M`` at its exact amount;
    2. whole dollars of the total draw in ``(M, C]``;
    3. at every jump of the margin the walk meets, both adjacent whole cents of the total draw. A
       jump is a piece end where the schedules declare a jump rule and the margin itself jumps:
       the value just after the end (the next piece's start, or the plain margin at capacity)
       differs from the ending piece's prediction by more than the reprice threshold. A declared
       rule whose step leaves the margin continuous (a cap that does not bind, an owner share
       whose tax effect cancels) lists no cents (``flat_jumps``);
    4. every exhaustion point at its exact amount: brokerage, traditional, each Roth access
       layer, the Roth account and capacity (``allocation.exhaustion``).

States of one pass: ``zero`` (``M`` priced), ``on_piece`` (a local quote describes the
margin up to the next rule change), ``candidate_priced`` (the first legal request at or above
the predicted root is priced with the plain quote), ``moved_down`` (the legal request below
it paid too; at most once), ``exhausted`` (capacity reached). A pass ends in exactly one of
``Funded(r)``, ``Unfunded(best_failed)`` or ``WalkNeedsReview(rule, piece, pass)``. At
``exhausted`` every listed request is priced; one that pays is review (``MissedKnot``), except
capacity past a real jump at capacity, which the last piece does not predict: it funds there.

Invariants (``test_risk_funding_direct`` holds each one):
    I1 Funded: ``r`` is the smallest member of ``L`` whose plain ``quote_cash`` margin is at
       least ``PAYING`` (-1e-9, inclusive), and the legal request below ``r`` fails.
    I2 Unfunded: no member of ``L`` pays; ``best_failed`` is the earliest member with the
       largest plain margin. A paying window that holds no legal request is counted
       (``between_dollars``).
    I11 Real jumps only: the cents beside a piece end are listed only where the margin jumps
       there by more than ``reprice_threshold`` of the year's scale (item 3 of ``L``); a
       declared rule step that leaves the margin continuous is counted (``flat_jumps``) and
       lists nothing. This threshold defines a real jump; the test side restates it
       (``reference/legal_requests.jump_threshold``) and is held equal to it.
    I12 A rising root is not a closed window: a candidate that fails where its piece also
       predicts a failing margin closes the paying window only where the piece does not rise
       at it (past a falling root). On a rising piece the candidate sits on the root and its
       margin rounds just below the paying line: a near tie (``near_ties``), and the walk
       prices the next legal request.
    I13 A knot on a cent is on the cent: a jump's knot within ``near`` (the reprice threshold,
       as a distance) of a whole cent ``k / 100`` is on that cent, whatever its double; the
       cent is priced and the side whose prediction it matches owns it, so the two listed
       cents are the last cent before the jump and the first after it. A knot farther from
       every cent lies between the two cents around it, and so does a knot whose cent lies
       outside the draw range (above capacity or below ``M``): that cent is never priced.
       (W3: the Marketplace band step on $27,442.00 arrived at $27,442.000000000007 and the
       walk listed $27,442.00/.01, passing the paying $27,441.99.)
    I4 Needs review, never a fallback: a repriced margin more than ``reprice_threshold``
       from the predicted one (a failing candidate, a paying candidate, or a best-failed
       candidate inside its piece), a request below the chosen one that pays by more than
       the threshold or a second move down, a piece that does not advance, more than
       ``STEP_BUDGET`` local quotes, or a rule the schedules cannot describe (their own
       ``NeedsReview``, named ``UnknownShape``) ends the pass in ``WalkNeedsReview``, which
       names the rule, the piece and the pass. Nothing bisects and nothing searches cents.

Detection limits. An undeclared rule is seen only where it changes the margin at a point the
walk reprices with the plain quote: a candidate, the request below it, a listed point, or a
best-failed candidate inside its piece. A rule that changes the margin only between those
points (a bump over a few dollars before the root, for example) is not seen.
    I7 The walk reads only the year's ``QuoteFacts`` through ``quote_cash`` and
       ``local_quote``; the same facts give the same selection, by hex.

The piece shapes: affine, quadratic (both roots, from ``schedule.first_root_after``), a jump
at a piece end (both adjacent cents), and, for owned brokerage (the Missouri at-par quote
among them), a registered constant-tax shape with margin slope exactly 1, admitted only
where both ends of the range reprice to the predicted margin.

Large draws. Whole cents of the total draw are exact below 2**53 cents
($90,071,992,547,409.91); a year whose capacity passes that is refused with
``DrawAboveCentLimit`` before anything is priced. Above 2**46 dollars ($70,368,744,177,664)
a double cannot hold every whole cent, so the two cents beside a jump can be one double, listed
once; whole dollars stay exact up to the limit. The paying rule (-1e-9) is absolute,
as the owner ruled. The missed-knot threshold is ``max(REPRICE, REPRICE_ULPS * ulp(G))``, where
``G`` is the year's scale: the largest of capacity, cash income and required spending. It is
1e-6 below a scale of 2**30 dollars ($1,073,741,824), from which 8 units in the last place of
the scale govern (1e-6 alone falls below one unit in the last place from about $8.6e9), so a
correct walk is not sent to review by the spacing of doubles: a margin is a sum of amounts
as large as ``G``, and is no more exact than they are.
"""

from __future__ import annotations

from bisect import bisect_left, insort
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal
from fractions import Fraction
from math import ceil, floor, inf, nextafter, ulp

from .allocation import exhaustion
from .funding_domain import Money
from .quote import QuoteFacts, quote_cash
from .quote_local import LocalQuote, local_quote
from .schedule import NeedsReview, first_root_after

PAYING = -1e-9
REPRICE = 1e-6
REPRICE_ULPS = 8
STEP_BUDGET = 600
CENT_LIMIT = 2 ** 53


class DrawAboveCentLimit(ValueError):
    """A year whose capacity passes 2**53 whole cents: its cents cannot all be told apart."""

    status = 'DrawAboveCentLimit'

    def __init__(self, capacity: float) -> None:
        """Name the capacity and the limit."""
        super().__init__(f'DrawAboveCentLimit: the year can draw {capacity!r} dollars, past 2**53 cents '
                         f'($90,071,992,547,409.91); its whole cents cannot all be told apart.')
        self.capacity = capacity


class WalkNeedsReview(NeedsReview):
    """A pass the walk cannot prove: it names the rule, the piece and the pass; ``year`` is set by the caller."""

    def __init__(self, rule: str, piece: int, convert: bool, detail: str) -> None:
        """Keep what the review names."""
        super().__init__(f'NeedsReview {rule} at piece {piece} of the {"conversion" if convert else "plain"} '
                         f'pass: {detail}')
        self.rule, self.piece, self.convert, self.detail = rule, piece, convert, detail
        self.year: int | None = None


@dataclass
class Counters:
    """What one pass cost and met. ``bisection_steps`` and ``cent_searches`` stay 0: the walk never does either.

    ``staircase_runs`` counts California staircase runs solved as one progression; it stays 0
    while the walk crosses each step as its own jump (no staircase acceleration is built).
    ``paid_inside_the_allowance`` is 1 when the posted request paid with a margin in
    ``[-1e-9, 0)``; the settlement sets it. ``declared_jumps`` counts the piece ends the walk
    meets where a declared jump rule changes (at or before capacity); each is judged a jump of the
    margin (``edges``), or ``flat_jumps`` when the margin does not jump there and no cents are
    listed, or is never judged: the end of the piece where the walk funds below the cents it
    could list. So ``declared_jumps - edges - flat_jumps`` is the count never judged.
    """

    def add(self, other: Counters) -> None:
        """Add another pass's counters to these, field by field."""
        self.local_quotes += other.local_quotes
        self.plain_quotes += other.plain_quotes
        self.pieces += other.pieces
        self.near_ties += other.near_ties
        self.moves_down += other.moves_down
        self.between_dollars += other.between_dollars
        self.edges += other.edges
        self.edges_on_a_cent += other.edges_on_a_cent
        self.declared_jumps += other.declared_jumps
        self.flat_jumps += other.flat_jumps
        self.constant_tax += other.constant_tax
        self.paid_inside_the_allowance += other.paid_inside_the_allowance
        self.staircase_runs += other.staircase_runs
        self.bisection_steps += other.bisection_steps
        self.cent_searches += other.cent_searches

    local_quotes: int = 0
    plain_quotes: int = 0
    pieces: int = 0
    near_ties: int = 0
    moves_down: int = 0
    between_dollars: int = 0
    edges: int = 0
    edges_on_a_cent: int = 0
    declared_jumps: int = 0
    flat_jumps: int = 0
    constant_tax: int = 0
    paid_inside_the_allowance: int = 0
    staircase_runs: int = 0
    bisection_steps: int = 0
    cent_searches: int = 0


@dataclass(frozen=True)
class Selection:
    """One pass's outcome: the request, the legal request below it, whether it pays, and what it cost.

    ``points`` are the listed legal requests of the pass: its exhaustion points and the cents
    either side of each jump it met, for the settlement's legality check.
    """

    draw: Money
    lower: Money
    funded: bool
    convert: bool
    counters: Counters
    trace: tuple[tuple[float, int, str], ...] = ()
    points: tuple[float, ...] = ()


def pays(margin: Money) -> bool:
    """Report whether a plain margin pays: at least the double -1e-9, inclusive."""
    return margin >= PAYING


def reprice_threshold(scale: float) -> float:
    """Return the missed-knot threshold of a year: 1e-6, or 8 units in the last place of its scale when larger."""
    return max(REPRICE, REPRICE_ULPS * ulp(scale))


def year_scale(facts: QuoteFacts) -> float:
    """Return a year's scale: the largest of its capacity, cash income and required spending."""
    cash = facts.cash
    return max(float(facts.allocation.capacity), abs(float(cash.cash_income)), abs(float(cash.required_spending)))


def refuse_large(capacity: float) -> None:
    """Refuse a year whose capacity passes 2**53 whole cents."""
    if Fraction(capacity) * 100 > CENT_LIMIT:
        raise DrawAboveCentLimit(capacity)


@dataclass
class Legal:
    """The legal requests of one pass: ``M``, whole dollars in ``(M, C]``, and the listed points (exhaustion and edges)."""

    mandatory: float
    capacity: float
    points: list[float] = field(default_factory=list)

    def add(self, point: float) -> None:
        """List one exhaustion point or edge cent inside ``[M, C]``; one outside is not a request."""
        if self.mandatory <= point <= self.capacity:
            index = bisect_left(self.points, point)
            if index == len(self.points) or self.points[index] != point:
                insort(self.points, point)


def next_legal_request(x: float, legal: Legal) -> float | None:
    """Return the first legal request at or above ``x``, or ``None`` above capacity."""
    mandatory, capacity = legal.mandatory, legal.capacity
    if x <= mandatory:
        return mandatory
    if x > capacity:
        return None
    found = capacity
    dollar = ceil(x)
    if dollar <= capacity:
        found = min(found, float(dollar))
    index = bisect_left(legal.points, x)
    if index < len(legal.points):
        found = min(found, legal.points[index])
    return found


def legal_below(r: float, legal: Legal) -> float | None:
    """Return the largest legal request below ``r``, or ``None`` at or below ``M``."""
    mandatory = legal.mandatory
    if r <= mandatory:
        return None
    found = mandatory
    dollar = ceil(r) - 1
    if dollar > mandatory:
        found = max(found, float(dollar))
    index = bisect_left(legal.points, r) - 1
    if index >= 0:
        found = max(found, legal.points[index])
    return found


def cent_of(at: float, near: float, low: float, high: float) -> int | None:
    """Return the whole cent (in hundredths) a knot sits on: the nearest one, if the knot is within ``near`` of it exactly.

    A knot the rules put on a whole cent can arrive a rounding error off it (the local quote's
    distance is a difference of doubles), and most cents have no double at all, so the test is
    against the exact cent ``k / 100``, not the double. A cent whose double lies outside the draw
    range ``[low, high]`` (the forced distribution and capacity) is no cent the knot can sit on:
    it has no account split to price. ``None``: the knot lies between cents.
    """
    hundredths = Fraction(at) * 100
    cent = round(hundredths)
    if not low <= cent / 100 <= high:
        return None
    return cent if abs(Fraction(at) - Fraction(cent, 100)) <= Fraction(near) else None


def edge_pair(at: float, left_owns: bool, cent: int | None) -> tuple[float, float]:
    """Return the two whole cents either side of a jump at ``at``.

    ``cent`` is the whole cent the knot sits on (``cent_of``); there the owning side decides.
    ``None``: the knot lies between cents, and the pair is the cents below and above it.
    """
    if cent is None:
        below = floor(Fraction(at) * 100)
        return below / 100, (below + 1) / 100
    return (cent / 100, (cent + 1) / 100) if left_owns else ((cent - 1) / 100, cent / 100)


class _Pass:
    """One pass of the walk over a pooled year: its legal set, its priced points and its counters."""

    def __init__(self, facts: QuoteFacts, convert: bool, access: tuple[float, ...], keep_trace: bool) -> None:
        """Start a pass at the forced distribution with the year's exhaustion points listed."""
        self.facts, self.convert = facts, convert
        allocation = facts.allocation
        self.mandatory, self.capacity = allocation.mandatory, allocation.capacity
        self.legal = Legal(self.mandatory, self.capacity)
        for point in exhaustion(allocation, access):
            self.legal.add(point.draw)
        self.threshold = reprice_threshold(year_scale(facts))
        self.near = self.threshold
        self.counters = Counters()
        self.priced: dict[float, float] = {}
        self.trace: list[tuple[float, int, str]] | None = [] if keep_trace else None
        self.pieces: list[tuple[float, float, tuple[float, float, float]]] = []
        self.window_open = False
        # A declared jump at the current piece's end, not yet judged: (end, piece start, piece).
        self.pending: tuple[float, float, tuple[float, float, float]] | None = None
        self.following: LocalQuote | None = None
        # A real jump judged at capacity: capacity's own margin is then not the last piece's to predict.
        self.jump_at_capacity = False

    def cent(self, at: float) -> int | None:
        """Return the whole cent inside the draw range a knot at ``at`` sits on, within ``near`` (I13), or ``None``."""
        return cent_of(at, self.near, self.mandatory, self.capacity)

    def review(self, rule: str, detail: str) -> WalkNeedsReview:
        """Return the review that ends this pass."""
        return WalkNeedsReview(rule, self.counters.pieces, self.convert, detail)

    def margin_at(self, draw: float, kind: str = 'plain') -> float:
        """Return the plain margin of a draw, priced once."""
        if draw not in self.priced:
            self.counters.plain_quotes += 1
            try:
                self.priced[draw] = float(quote_cash(self.facts, draw, self.convert).margin)
            except WalkNeedsReview:
                raise
            except NeedsReview as unknown:
                raise self.review('UnknownShape', f'the plain quote cannot price {draw!r}: {unknown}') from unknown
            if self.trace is not None:
                self.trace.append((draw, 0, kind))
        return self.priced[draw]

    def local(self, draw: float) -> LocalQuote:
        """Return the local quote at a draw, within the step budget."""
        self.counters.local_quotes += 1
        if self.counters.local_quotes > STEP_BUDGET:
            raise self.review('StepBudget', f'more than {STEP_BUDGET} local quotes')
        if self.trace is not None:
            self.trace.append((draw, 1, 'local'))
        try:
            found = local_quote(self.facts, draw, self.convert)
        except WalkNeedsReview:
            raise
        except NeedsReview as unknown:
            raise self.review('UnknownShape', f'the schedules cannot describe the margin at {draw!r}: {unknown}') \
                from unknown
        self.priced.setdefault(draw, found.value)
        return found

    def selected(self, draw: float, lower: float, funded: bool) -> Selection:
        """Return the pass's selection."""
        return Selection(draw, lower, funded, self.convert, self.counters,
                         tuple(self.trace) if self.trace is not None else (), tuple(self.legal.points))

    def found(self, r: float) -> Selection:
        """Confirm a paying request: the legal request below it must fail.

        If it pays by no more than the reprice threshold, move down to it once and check the
        request below that. A request below that pays by more, or a second move, is review.
        """
        below = legal_below(r, self.legal)
        if below is None or not pays(margin := self.margin_at(below, 'below')):
            return self.selected(r, self.mandatory if below is None else below, True)
        if margin > self.threshold:
            raise self.review('MissedKnot', f'the legal request {below!r} below {r!r} pays by {margin!r}, '
                                            f'more than {self.threshold!r}')
        self.counters.moves_down += 1
        lower = legal_below(below, self.legal)
        if lower is None or not pays(self.margin_at(lower, 'below')):
            return self.selected(below, self.mandatory if lower is None else lower, True)
        raise self.review('MissedKnot', f'the legal requests below {below!r} pay as well: a second move down')

    def predicted(self, r: float, pos: float, end: float, piece: tuple[float, float, float]) -> float | None:
        """Return the piece's prediction at ``r`` when ``r`` lies inside the piece, away from both ends."""
        if pos + self.near < r < end - self.near:
            v, s, q = piece
            t = r - pos
            return v + s * t + q * t * t
        return None

    @staticmethod
    def rising(r: float, pos: float, piece: tuple[float, float, float]) -> bool:
        """Say whether the piece's margin rises at ``r``: its slope there is above zero."""
        _, s, q = piece
        return s + 2 * q * (r - pos) > 0

    @staticmethod
    def at_end(end: float, pos: float, piece: tuple[float, float, float]) -> float:
        """Return the piece's prediction at its own end: the margin's value just before ``end``."""
        v, s, q = piece
        t = end - pos
        return v + s * t + q * t * t

    def jumps(self, end: float, pos: float, piece: tuple[float, float, float], after: LocalQuote | None) -> bool:
        """Say whether the margin jumps at a declared jump's piece end.

        The value just after the end is the next piece's start, or at capacity the plain margin
        there; it jumps when it differs from the ending piece's prediction by more than the
        reprice threshold.
        """
        right = after.piece[0] if after is not None else self.margin_at(end, 'edge')
        return abs(right - self.at_end(end, pos, piece)) > self.threshold

    def settle(self) -> None:
        """Judge the declared jump at the current piece's end, once: list its cents only if the margin jumps there.

        The local quote at the end is kept for the next piece, so judging costs a quote only
        when the walk funds inside the piece at or past the lower cent the jump could list.
        """
        if self.pending is None:
            return
        end, pos, piece = self.pending
        self.pending = None
        self.following = self.local(end) if end < self.capacity else None
        if self.jumps(end, pos, piece, self.following):
            self.edges(end, piece, pos)
        else:
            self.counters.flat_jumps += 1

    def next_request(self, x: float) -> float | None:
        """Return the first legal request at or above ``x``, judging a pending jump first if its cents could come first."""
        r = next_legal_request(x, self.legal)
        if self.pending is not None and r is not None:
            at = self.pending[0]
            if r >= edge_pair(at, False, self.cent(at))[0]:
                self.settle()
                r = next_legal_request(x, self.legal)
        return r

    def check(self, r: float, margin: float, predicted: float | None) -> None:
        """Send the pass to review when a repriced margin is more than the threshold from its prediction."""
        if predicted is not None and abs(margin - predicted) > self.threshold:
            raise self.review('MissedKnot', f'{r!r} reprices to {margin!r}, predicted {predicted!r}')

    def edges(self, end: float, piece: tuple[float, float, float], pos: float) -> None:
        """List the two whole cents either side of a jump at ``end``; on a cent, price it to see which side owns it (I13).

        A knot within ``near`` of a whole cent is on that cent: the cent's plain margin is held to
        the ending piece's prediction at the cent, and the side it falls on owns it. A cent outside
        the draw range is never priced; the knot is then read between cents.
        """
        left_owns = True
        cent = self.cent(end)
        if cent is not None:
            at = cent / 100
            left_owns = abs(self.margin_at(at, 'edge') - self.at_end(at, pos, piece)) <= self.threshold
            self.counters.edges_on_a_cent += 1
        for listed in edge_pair(end, left_owns, cent):
            self.legal.add(listed)
        self.counters.edges += 1
        if end >= self.capacity:
            self.jump_at_capacity = True

    def first_paying(self, pos: float, end: float, piece: tuple[float, float, float]) -> Selection | None:
        """Return the first paying legal request in ``(pos, end]``, as the piece predicts and the plain quote confirms."""
        v, s, q = piece
        if v >= PAYING:
            t0: float | None = 0.0
        else:
            t0 = first_root_after(v - PAYING, s, q, 0.0)
        if t0 is None or pos + t0 > end:
            return None
        # A legal request within ``near`` of the piece's start sits on the knot: it is priced, never predicted.
        start = pos + t0 if t0 > 0 else pos - self.near
        r = self.next_request(start)
        if r is None or r > end + self.near:
            self.window_open = True
            return None
        while r is not None and r <= end + self.near:
            margin = self.margin_at(r, 'candidate')
            predicted = self.predicted(r, pos, end, piece)
            if pays(margin):
                self.check(r, margin, predicted)
                return self.found(r)
            if predicted is not None:
                if not pays(predicted) and not self.rising(r, pos, piece):
                    # The predicted window closed before this request: it held no legal request.
                    self.counters.between_dollars += 1
                    return None
                # A paying prediction, or a rising piece whose root rounds just past this request.
                self.check(r, margin, predicted)
                self.counters.near_ties += 1
            after = self.next_request(nextafter(r, inf))
            if after is not None and not after > r:
                raise self.review('NoProgress', f'the legal request after {r!r} is {after!r}')
            r = after
        return None

    def best_failed(self) -> tuple[float, float]:
        """Return the earliest legal request with the largest plain margin over every piece walked."""
        best_draw, best_margin = self.mandatory, self.margin_at(self.mandatory)
        candidates: set[float] = set()
        for pos, end, (v, s, q) in self.pieces:
            first = next_legal_request(nextafter(pos, inf), self.legal)
            last = legal_below(nextafter(end + self.near, inf), self.legal)
            for point in (first, last):
                if point is not None and pos < point <= end + self.near:
                    candidates.add(point)
            index = bisect_left(self.legal.points, nextafter(pos, inf))
            while index < len(self.legal.points) and self.legal.points[index] <= end + self.near:
                candidates.add(self.legal.points[index])
                index += 1
            if q < 0:
                turn = pos - s / (2 * q)
                if pos < turn < end:
                    for point in (next_legal_request(turn, self.legal), legal_below(turn, self.legal)):
                        if point is not None and pos < point <= end + self.near:
                            candidates.add(point)
        ordered = sorted(candidates)
        for pos, end, piece in self.pieces:
            # Each candidate inside a piece is checked against the piece, so a rule the
            # schedules left out reaches review in an Unfunded pass too.
            index = bisect_left(ordered, nextafter(pos + self.near, inf))
            while index < len(ordered) and ordered[index] < end - self.near:
                point = ordered[index]
                self.check(point, self.margin_at(point, 'best'), self.predicted(point, pos, end, piece))
                index += 1
        for point in ordered:
            margin = self.margin_at(point, 'best')
            if margin > best_margin:
                best_draw, best_margin = point, margin
        return best_draw, best_margin

    def run(self) -> Selection:
        """Walk the pass from ``M`` to capacity."""
        zero = self.margin_at(self.mandatory, 'zero')
        if pays(zero):
            return self.selected(self.mandatory, self.mandatory, True)
        if self.capacity <= self.mandatory:
            return self.selected(self.mandatory, self.mandatory, False)
        pos, here = self.mandatory, self.local(self.mandatory)
        while True:
            end = min(pos + here.distance, self.capacity)
            if not end > pos:
                raise self.review('NoProgress', f'the piece at {pos!r} does not advance')
            self.counters.pieces += 1
            if self.window_open and here.piece[0] < PAYING:
                self.counters.between_dollars += 1
            self.window_open = False
            self.following = None
            # A jump at capacity counts too: the cent below it is a legal request inside the range.
            if pos + here.distance <= self.capacity and any(change.jump for change in here.changes):
                self.pending = (end, pos, here.piece)
                self.counters.declared_jumps += 1
            self.pieces.append((pos, end, here.piece))
            found = self.first_paying(pos, end, here.piece)
            if found is not None:
                return found
            self.settle()
            if end >= self.capacity:
                break
            pos, here = end, self.following if self.following is not None else self.local(end)
        for point in self.legal.points:
            if pays(self.margin_at(point, 'listed')):
                if point == self.capacity and self.jump_at_capacity:
                    # Past a real jump at capacity, capacity is the first paying request (no listed point below pays).
                    return self.found(point)
                raise self.review('MissedKnot', f'the listed request {point!r} pays and the walk passed it')
        best, _ = self.best_failed()
        return self.selected(best, self.mandatory, False)


def _constant(facts: QuoteFacts, convert: bool, keep_trace: bool) -> Selection:
    """Walk an owned brokerage year: tax fixed over the whole range, so the margin rises one dollar a dollar.

    The shape is admitted only when the first account's exhaustion point and capacity both
    reprice to the predicted margin; otherwise the pass needs review. Amounts are exact decimals.
    """
    ownership = facts.ownership
    assert ownership is not None
    counters = Counters(constant_tax=1)
    trace: list[tuple[float, int, str]] = []
    capacity, first = ownership.pool.value, ownership.first_limit
    points = sorted({first, capacity})

    def priced(draw: Decimal, kind: str) -> Decimal:
        """Price one exact request."""
        counters.plain_quotes += 1
        if keep_trace:
            trace.append((float(draw), 0, kind))
        margin = quote_cash(facts, draw, convert).margin
        assert isinstance(margin, Decimal)
        return margin

    def done(draw: Decimal, lower: Decimal, funded: bool) -> Selection:
        """Return the pass's selection."""
        return Selection(draw, lower, funded, convert, counters, tuple(trace))

    zero = priced(Decimal(0), 'zero')
    if pays(zero):
        return done(Decimal(0), Decimal(0), True)
    threshold = Decimal(repr(reprice_threshold(max(float(capacity), year_scale(facts)))))
    for point in points:
        if abs(priced(point, 'end') - (zero + point)) > threshold:
            raise WalkNeedsReview('ConstantTax', 1, convert, f'the margin at {point} is not the constant-tax margin')

    def below(r: Decimal) -> Decimal:
        """Return the largest legal request below ``r``: a whole dollar, a listed point or zero."""
        dollar = r.to_integral_value(rounding=ROUND_CEILING) - 1
        return max([Decimal(0), *(p for p in points if p < r), *([dollar] if dollar > 0 else [])])

    # The margin is zero + draw, so it first pays (at least PAYING) at -zero + PAYING.
    root = -zero + Decimal(PAYING)
    if root > capacity:
        return done(capacity, Decimal(0), False)
    dollar = root.to_integral_value(rounding=ROUND_CEILING)
    r = min([capacity, *(p for p in points if p >= root), *([dollar] if dollar <= capacity else [])])
    margin = priced(r, 'candidate')
    if pays(margin) and abs(margin - (zero + r)) > threshold:
        raise WalkNeedsReview('ConstantTax', 1, convert, f'{r} reprices to {margin}, predicted {zero + r}')
    if not pays(margin):
        if abs(margin - (zero + r)) > threshold:
            raise WalkNeedsReview('ConstantTax', 1, convert, f'{r} reprices to {margin}')
        counters.near_ties += 1
        later = [p for p in (*points, r.to_integral_value(rounding=ROUND_CEILING) + 1) if p > r and p <= capacity]
        if not later:
            return done(capacity, Decimal(0), False)
        r = min(later)
        if not pays(priced(r, 'candidate')):
            raise WalkNeedsReview('ConstantTax', 1, convert, f'{r} does not pay after a near tie')
    for step in range(2):
        lower = below(r)
        if lower == r or not pays(found := priced(lower, 'below')) or lower == 0:
            return done(r, lower, True)
        if step or found > threshold:
            raise WalkNeedsReview('ConstantTax', 1, convert, f'the legal request {lower} below {r} pays by {found}: '
                                  'a move down past the threshold or a second move')
        counters.moves_down += 1
        r = lower
    raise AssertionError('unreachable: the second step returns or raises')


def walk(facts: QuoteFacts, convert: bool, access: tuple[float, ...] = (), *, keep_trace: bool = False) -> Selection:
    """Choose one pass's request: the first paying legal request, or the earliest best failed one.

    ``access`` is the year's Roth access by layer; each layer's end is an exhaustion point.
    With ``keep_trace`` the selection keeps every priced position as ``(draw, side, kind)``:
    side 1 for a local quote (the piece just after the draw), 0 for a plain quote.
    """
    if facts.ownership is not None:
        try:
            return _constant(facts, convert, keep_trace)
        except WalkNeedsReview:
            raise
        except NeedsReview as unknown:
            raise WalkNeedsReview('UnknownShape', 1, convert, f'the owned brokerage quote: {unknown}') from unknown
    refuse_large(facts.allocation.capacity)
    return _Pass(facts, convert, access, keep_trace).run()
