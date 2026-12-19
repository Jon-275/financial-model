"""A margin built by hand, piece by piece, for checking the funding walk against the legal set (P-5).

``Margin`` describes a year's cash margin as pieces ``a + b*x + c*x*x`` of the total draw
between knots, each knot owned by the piece on one side and declared a jump or a kink.
``patched(margin)`` puts it in place of the plain and local quotes the walk reads, so the walk
runs on it as on a year; ``reference(margin)`` answers the same year with the test-side legal
set (``reference/legal_requests``): every legal request priced in order, no walk. A knot
declared a jump whose two pieces meet lists no cents there (a rule step that leaves the margin
continuous). All amounts are fictional.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any
from unittest import mock

from reference.legal_requests import Edge, exhaustion_points, first_legal, jump_threshold, legal_set
from risk_engine import funding_direct
from risk_engine.allocation import AllocationFacts, allocation_facts
from risk_engine.funding import FundingInputs
from risk_engine.quote_local import LocalQuote
from risk_engine.schedule import BIG, T0, Change

Coefficients = tuple[float, float, float]
CASH = FundingInputs(cash_income=0.0, required_spending=0.0, hsa_paid=0.0, opening_tax_payable=0.0,
                     taxable_available=0.0, traditional_available=0.0, roth_available=0.0, mandatory=0.0,
                     headroom=0.0, opening_traditional=0.0, basis_ratio=0.0, requested_conversion=0.0, order=1,
                     conversion_allowed=False)


@dataclass(frozen=True)
class Margin:
    """A margin of the total draw: pieces between ascending knots, and how each knot behaves.

    ``pieces[i]`` holds ``(a, b, c)`` on the stretch after ``knots[i - 1]``. ``owners[i]`` is
    ``'left'`` or ``'right'``: the piece that owns ``knots[i]`` itself. ``jumps[i]`` says the
    knot is declared a jump. The year's accounts are ``cash`` (brokerage, traditional and Roth
    access, the forced distribution) and ``access`` its Roth layers. ``reported`` holds the knots
    as the local quote reports them when a rounding error puts them off the true ones (W3, seed
    v4-6916); empty, the local quote reports the true knots.
    """

    knots: tuple[float, ...]
    pieces: tuple[Coefficients, ...]
    owners: tuple[str, ...]
    jumps: tuple[bool, ...]
    cash: FundingInputs
    access: tuple[float, ...] = ()
    reported: tuple[float, ...] = ()

    @property
    def allocation(self) -> AllocationFacts:
        """The year's account split."""
        return allocation_facts(self.cash)

    def index(self, x: float, side: int = 0) -> int:
        """Return the piece that owns ``x``; with ``side`` 1 the piece just after it."""
        found = 0
        for knot, owner in zip(self.knots, self.owners):
            if x > knot or (x == knot and (side > 0 or side == 0 and owner == 'right')):
                found += 1
        return found

    def value(self, x: float, piece: int | None = None) -> float:
        """Return the margin at ``x``, on its own piece or the piece named."""
        a, b, c = self.pieces[self.index(x) if piece is None else piece]
        return a + b * x + c * x * x


@dataclass(frozen=True)
class _Cash:
    """The cash quote of one draw, as the walk reads it."""

    margin: float


@dataclass(frozen=True)
class Facts:
    """The facts the walk reads: the account split, no ownership, and the margin behind them."""

    allocation: AllocationFacts
    margin: Margin
    ownership: None = None

    @property
    def cash(self) -> FundingInputs:
        """The year's cash facts, for its scale."""
        return self.margin.cash


def facts(margin: Margin) -> Any:
    """Return facts for the walk."""
    return Facts(margin.allocation, margin)


def local(year: Any, pos: float, convert: bool, side: int = 1) -> LocalQuote:
    """Describe the margin just after ``pos``: the piece, the distance to the next knot and that knot's kind."""
    true: Margin = year.margin
    # The local quote sees the knots where it reports them; the plain quote keeps the true ones.
    margin = replace(true, knots=true.reported) if true.reported else true
    index = margin.index(pos + T0)
    a, b, c = margin.pieces[index]
    piece = (a + b * pos + c * pos * pos, b + 2 * c * pos, c)
    if index < len(margin.knots):
        distance = margin.knots[index] - pos
        changes = tuple(Change(distance, 'Synthetic', jump, owner) for knot, jump, owner
                        in zip(margin.knots, margin.jumps, margin.owners) if knot == margin.knots[index])
    else:
        distance, changes = BIG, ()
    return LocalQuote(true.value(pos), piece, distance, changes, c != 0.0)


def cash(year: Any, draw: float, convert: bool) -> _Cash:
    """Return the plain margin of a draw."""
    return _Cash(year.margin.value(float(draw)))


@contextmanager
def patched() -> Iterator[None]:
    """Make the walk read synthetic margins through ``facts(margin)``."""
    with mock.patch.object(funding_direct, 'local_quote', local), mock.patch.object(funding_direct, 'quote_cash', cash):
        yield


def walked(margin: Margin) -> tuple[float, bool]:
    """Run the walk on a synthetic margin and return its request and whether it pays."""
    with patched():
        found = funding_direct.walk(facts(margin), False, margin.access)
    return float(found.draw), found.funded


def reference(margin: Margin) -> tuple[float, bool]:
    """Answer a synthetic year with the test-side legal set, every request priced in order.

    The exhaustion points come from the test side's own code (``exhaustion_points``), not the
    engine's ``allocation.exhaustion``, so a defect there cannot pass on both sides.
    """
    allocation, cash = margin.allocation, margin.cash
    points = list(exhaustion_points(taxable=cash.taxable_available, traditional=cash.traditional_available,
                                    roth=cash.roth_available, mandatory=cash.mandatory, headroom=cash.headroom,
                                    order=cash.order, access=margin.access))
    # Only a real jump gives cents: the pieces either side differ at the knot by more than I11's threshold
    # (a millionth, or 8 last places of the year's scale).
    scale = max(allocation.capacity, abs(cash.cash_income), abs(cash.required_spending))
    threshold = jump_threshold(scale)
    edges = [Edge(knot, owner, 'Synthetic') for number, (knot, owner, jump)
             in enumerate(zip(margin.knots, margin.owners, margin.jumps))
             if jump and allocation.mandatory < knot < allocation.capacity
             and abs(margin.value(knot, number + 1) - margin.value(knot, number)) > threshold]
    legal = legal_set(mandatory=allocation.mandatory, capacity=allocation.capacity, exhaustion=points, jumps=edges)
    draw, _, pays = first_legal(margin.value, legal)
    return draw, pays


def with_capacity(capacity: float, *, mandatory: float = 0.0, roth: float = 0.0, taxable: float = 0.0) -> FundingInputs:
    """Return cash facts whose traditional account makes up the rest of ``capacity``."""
    return replace(CASH, taxable_available=taxable, traditional_available=capacity - roth - taxable, roth_available=roth,
                   mandatory=mandatory, opening_traditional=capacity - roth - taxable)
