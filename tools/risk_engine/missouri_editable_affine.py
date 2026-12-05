"""Partition a Missouri funding range at exact state policy changes."""

from bisect import bisect_left
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from math import ceil, floor
from typing import TypeAlias

from .missouri_tax import _FEDERAL_DEDUCTION_BOUNDS


ExactNumber: TypeAlias = int | Decimal | Fraction


def _exact(amount: ExactNumber) -> Fraction:
    """Interpret a defined input exactly without importing binary float error."""
    if type(amount) is int or isinstance(amount, Fraction) or isinstance(amount, Decimal) and amount.is_finite():
        return Fraction(amount)
    raise ValueError('Give Missouri policy amounts exactly as integers, Decimals, or Fractions.')


@dataclass(frozen=True, slots=True, init=False)
class AffineDollars:
    """Represent dollar income as an offset plus a fixed amount per draw cent."""

    intercept: Fraction
    per_cent: Fraction

    def __init__(self, intercept: ExactNumber, per_cent: ExactNumber) -> None:
        """Normalize the intercept and slope to exact rational amounts."""
        object.__setattr__(self, 'intercept', _exact(intercept))
        object.__setattr__(self, 'per_cent', _exact(per_cent))

    def at(self, cents: int | Fraction) -> Fraction:
        """Evaluate the dollars at an exact cent position."""
        return self.intercept + self.per_cent * cents

    def __add__(self, other: 'AffineDollars') -> 'AffineDollars':
        """Add two linear income components at every eligible cent."""
        return AffineDollars(self.intercept + other.intercept, self.per_cent + other.per_cent)

    def __sub__(self, other: 'AffineDollars') -> 'AffineDollars':
        """Subtract two linear income components at every eligible cent."""
        return AffineDollars(self.intercept - other.intercept, self.per_cent - other.per_cent)

    def scaled(self, factor: ExactNumber) -> 'AffineDollars':
        """Scale both coefficients by an exact share or statutory percentage."""
        ratio = _exact(factor)
        return AffineDollars(self.intercept * ratio, self.per_cent * ratio)


_ZERO = AffineDollars(0, 0)


def _require_cent_range(start: int, stop: int) -> None:
    """Require a half-open range with at least one available cent."""
    if type(start) is not int or type(stop) is not int or not 0 <= start < stop:
        raise ValueError('Give a nonempty Missouri policy interval in nonnegative whole cents.')


def affine_cut(start: int, stop: int, amount: AffineDollars, threshold: ExactNumber, *,
               inclusive: bool = False) -> int | None:
    """Return the first cent where amount > threshold changes within the interval.

    Use inclusive=True for amount >= threshold. The change can go from true
    to false when the slope is negative. Keep both ranges if a cut exists.
    """
    _require_cent_range(start, stop)
    boundary = _exact(threshold)
    if not amount.per_cent:
        return None
    root = (boundary - amount.intercept) / amount.per_cent
    cut = ceil(root) if inclusive == (amount.per_cent > 0) else floor(root) + 1
    return cut if start < cut < stop else None


def _ranges(start: int, stop: int, cuts: Iterable[int | None]) -> Iterator[tuple[int, int]]:
    """Form adjacent half-open ranges after dropping absent or duplicate cuts."""
    yield from pairwise(sorted({start, stop} | {cut for cut in cuts if cut is not None}))


def _income(owners: tuple[AffineDollars, ...]) -> AffineDollars:
    """Add the current filer income records."""
    return sum(owners, start=_ZERO)


def _allocated_agi(federal: AffineDollars, total: AffineDollars, probe: Fraction) -> AffineDollars:
    """Floor or clip federal income using a point inside a range with fixed signs."""
    if federal.at(probe) <= 0 or total.at(probe) <= 0:
        return _ZERO
    return total if federal.at(probe) > total.at(probe) else federal


def _primary_share(owners: tuple[AffineDollars, ...], combined: AffineDollars, cents: int) -> int:
    """Round the first owner's share half up when household taxable income can be positive."""
    if len(owners) == 1:
        return 100
    household = combined.at(cents)
    if household <= 0:
        return 0
    exact_share = 100 * owners[0].at(cents) / household
    return min(100, max(0, floor(exact_share + Fraction(1, 2))))


def _share_ranges(
    start: int, stop: int, owners: tuple[AffineDollars, ...], combined: AffineDollars,
) -> Iterator[tuple[int, int]]:
    """Split a positive-denominator ratio at its whole-percent rounding thresholds."""
    first, last = _primary_share(owners, combined, start), _primary_share(owners, combined, stop - 1)
    # P / (P+S) is monotone here. Multiply through the positive denominator
    # so each half-up threshold is one affine comparison on the cent grid.
    numerator = owners[0].scaled(200)
    cuts = (affine_cut(start, stop, numerator - combined.scaled(2 * edge + 1), 0, inclusive=True)
            for edge in range(min(first, last), max(first, last)))
    yield from _ranges(start, stop, cuts)


@dataclass(frozen=True, slots=True)
class MissouriAgiSegment:
    """Describe an income segment with a fixed state deduction tier and owner share."""

    start: int
    stop: int
    owner_agi: tuple[AffineDollars, ...]
    federal_deduction_band: int
    primary_percent: int


def missouri_agi_segments(
    start: int, stop: int, federal_agi: tuple[AffineDollars, ...], *,
    adjustments: tuple[AffineDollars, ...] | None = None,
) -> tuple[MissouriAgiSegment, ...]:
    """Split one candidate range at the Missouri loss, deduction and ownership changes.

    Give federal owner AGI before applying the Missouri loss allocation. Supply
    a signed Missouri adjustment for each owner to apply after that allocation,
    such as an already classified capital gain subtraction. The source income
    and adjustments must each be affine throughout the requested range.
    """
    _require_cent_range(start, stop)
    if len(federal_agi) not in (1, 2) or any(not isinstance(owner, AffineDollars) for owner in federal_agi):
        raise ValueError('Supply affine federal AGI for one or two owners in filer order.')
    if adjustments is None:
        adjustments = (_ZERO,) * len(federal_agi)
    if len(adjustments) != len(federal_agi) or any(not isinstance(amount, AffineDollars) for amount in adjustments):
        raise ValueError('Supply an affine Missouri adjustment for each owner.')

    total = _income(federal_agi)
    # At the endpoints an allocation formula can tie at zero. Use the interior
    # point to choose the formula that applies to the rest of the range.
    losses = (affine_cut(start, stop, amount, 0, inclusive=True) for amount in (*federal_agi, total))
    segments = []
    for lower, upper in _ranges(start, stop, losses):
        probe = Fraction(lower + upper - 1, 2)
        owners = tuple(_allocated_agi(federal, total, probe) + adjustment
                       for federal, adjustment in zip(federal_agi, adjustments, strict=True))
        combined = _income(owners)
        tiers = (affine_cut(lower, upper, combined, cutoff) for cutoff in (0, *_FEDERAL_DEDUCTION_BOUNDS))
        for band_start, band_stop in _ranges(lower, upper, tiers):
            band = bisect_left(_FEDERAL_DEDUCTION_BOUNDS, combined.at(band_start))
            for share_start, share_stop in _share_ranges(band_start, band_stop, owners, combined):
                primary = _primary_share(owners, combined, share_start)
                segments.append(MissouriAgiSegment(share_start, share_stop, owners, band, primary))
    return tuple(segments)


@dataclass(frozen=True, slots=True)
class MissouriChartSegment:
    """Describe state taxable income curves with fixed individual chart bands."""

    start: int
    stop: int
    owner_taxable: tuple[AffineDollars, ...]
    owner_bands: tuple[int, ...]


def missouri_chart_segments(
    agi: MissouriAgiSegment, household_taxable: AffineDollars, upper_bounds: Sequence[int],
) -> tuple[MissouriChartSegment, ...]:
    """Split the pre-floor household taxable income at zero and owner chart ceilings.

    Supply the household result after the current deductions. The coefficients
    must be affine within this AGI segment. Split earlier if a deduction changes
    direction or has a separate break within the AGI segment.
    """
    if (not upper_bounds or any(type(bound) is not int or bound <= 0 for bound in upper_bounds)
            or any(left >= right for left, right in pairwise(upper_bounds))):
        raise ValueError('Supply the chart ceilings in strictly ascending positive whole dollars.')
    percentages = (agi.primary_percent,) if len(agi.owner_agi) == 1 else (agi.primary_percent, 100 - agi.primary_percent)
    zero = affine_cut(agi.start, agi.stop, household_taxable, 0)
    segments = []
    for start, stop in _ranges(agi.start, agi.stop, (zero,)):
        taxable = household_taxable if household_taxable.at(start) > 0 else _ZERO
        allocations = tuple(taxable.scaled(Fraction(percent, 100)) for percent in percentages)
        cuts = (affine_cut(start, stop, amount, bound) for amount in allocations for bound in upper_bounds)
        for lower, upper in _ranges(start, stop, cuts):
            bands = tuple(bisect_left(upper_bounds, amount.at(lower)) for amount in allocations)
            segments.append(MissouriChartSegment(lower, upper, allocations, bands))
    return tuple(segments)
