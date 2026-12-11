"""Compose exact dollar amounts over half-open gross-withdrawal cent ranges."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise

from .missouri_editable_affine import AffineDollars, ExactNumber, _require_cent_range, affine_cut


@dataclass(frozen=True, slots=True)
class AffinePiece:
    """One exact amount on every cent of a half-open draw range."""

    start: int
    stop: int
    amount: AffineDollars

    def __post_init__(self) -> None:
        """Require a nonempty interval and a typed rational amount."""
        _require_cent_range(self.start, self.stop)
        if not isinstance(self.amount, AffineDollars):
            raise ValueError('Supply an affine amount for each funding range.')


@dataclass(frozen=True, slots=True)
class PiecewiseDollars:
    """A complete ordered cent cover with a linear dollar amount on each piece."""

    pieces: tuple[AffinePiece, ...]

    def __post_init__(self) -> None:
        """Require exact full coverage without gaps or overlapping cents."""
        if (not isinstance(self.pieces, tuple) or not self.pieces
                or any(not isinstance(piece, AffinePiece) for piece in self.pieces)
                or any(left.stop != right.start for left, right in pairwise(self.pieces))):
            raise ValueError('Supply contiguous affine pieces in increasing cent order.')

    @classmethod
    def affine(cls, start: int, stop: int, amount: AffineDollars) -> PiecewiseDollars:
        """Use one linear amount across an entire draw range."""
        return cls((AffinePiece(start, stop, amount),))

    @classmethod
    def constant(cls, start: int, stop: int, amount: ExactNumber) -> PiecewiseDollars:
        """Use the same amount at every cent of a draw range."""
        return cls.affine(start, stop, AffineDollars(amount, 0))

    @property
    def start(self) -> int:
        """Return the first included gross-draw cent."""
        return self.pieces[0].start

    @property
    def stop(self) -> int:
        """Return the first excluded gross-draw cent."""
        return self.pieces[-1].stop

    def at(self, cents: int) -> Fraction:
        """Read a defined cent using a binary search of the boundaries."""
        if type(cents) is not int or not self.start <= cents < self.stop:
            raise ValueError('Choose a whole cent inside the cent range.')
        index = bisect_right(self.pieces, cents, key=lambda piece: piece.start) - 1
        return self.pieces[index].amount.at(cents)

    def _align(self, other: PiecewiseDollars | ExactNumber) -> Iterator[tuple[int, int, AffineDollars, AffineDollars]]:
        """Join both piece boundaries in one pass and preserve jumps in either input."""
        right = other if isinstance(other, PiecewiseDollars) else self.constant(self.start, self.stop, other)
        if (self.start, self.stop) != (right.start, right.stop):
            raise ValueError('Piecewise amounts must have the same cent range.')
        i = j = 0
        while i < len(self.pieces) and j < len(right.pieces):
            a, b = self.pieces[i], right.pieces[j]
            yield max(a.start, b.start), min(a.stop, b.stop), a.amount, b.amount
            i += int(a.stop <= b.stop)
            j += int(b.stop <= a.stop)

    def __add__(self, other: PiecewiseDollars | ExactNumber) -> PiecewiseDollars:
        """Add corresponding amounts while retaining their combined boundaries."""
        return _coalesce(AffinePiece(start, stop, a + b) for start, stop, a, b in self._align(other))

    def __sub__(self, other: PiecewiseDollars | ExactNumber) -> PiecewiseDollars:
        """Subtract corresponding amounts while retaining their combined boundaries."""
        return _coalesce(AffinePiece(start, stop, a - b) for start, stop, a, b in self._align(other))

    def scaled(self, factor: ExactNumber) -> PiecewiseDollars:
        """Scale each piece by the same exact ratio."""
        return _coalesce(AffinePiece(piece.start, piece.stop, piece.amount.scaled(factor)) for piece in self.pieces)

    def minimum(self, other: PiecewiseDollars | ExactNumber) -> PiecewiseDollars:
        """Use the lower amount at every cent."""
        return _coalesce(self._extreme(other, choose_high=False))

    def maximum(self, other: PiecewiseDollars | ExactNumber) -> PiecewiseDollars:
        """Use the higher amount at every cent."""
        return _coalesce(self._extreme(other, choose_high=True))

    def _extreme(self, other: PiecewiseDollars | ExactNumber, *, choose_high: bool) -> Iterator[AffinePiece]:
        """Select an amount on each side of their exact crossing, if present."""
        for start, stop, a, b in self._align(other):
            difference = a - b
            cut = affine_cut(start, stop, difference, 0, inclusive=True)
            first, second = (a, b) if (difference.at(start) >= 0) == choose_high else (b, a)
            if cut is None:
                yield AffinePiece(start, stop, first)
            else:
                yield AffinePiece(start, cut, first)
                yield AffinePiece(cut, stop, second)


def _coalesce(pieces: Iterable[AffinePiece]) -> PiecewiseDollars:
    """Merge adjacent pieces with exactly the same amount formula."""
    result: list[AffinePiece] = []
    for piece in pieces:
        if result and result[-1].stop == piece.start and result[-1].amount == piece.amount:
            previous = result[-1]
            result[-1] = AffinePiece(previous.start, piece.stop, previous.amount)
        else:
            result.append(piece)
    return PiecewiseDollars(tuple(result))
