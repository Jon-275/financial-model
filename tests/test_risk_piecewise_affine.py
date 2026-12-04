"""Verify cent-grid arithmetic before using it for annual tax schedules."""

from decimal import Decimal
from fractions import Fraction
from itertools import product
import unittest

from risk_engine.missouri_editable_affine import AffineDollars
from risk_engine.piecewise_affine import AffinePiece, PiecewiseDollars


class PiecewiseAffineTests(unittest.TestCase):
    def test_sum_subtract_and_scale_join_misaligned_discontinuous_ranges(self) -> None:
        """Keep each component's start and discontinuities through the arithmetic."""
        first = PiecewiseDollars((AffinePiece(2, 4, AffineDollars(0, 1)), AffinePiece(4, 8, AffineDollars(-12, 2))))
        second = PiecewiseDollars((AffinePiece(2, 5, AffineDollars(2, 3)), AffinePiece(5, 8, AffineDollars(1, -1))))
        result = (first + second - Decimal('.1')).scaled(Decimal('.25'))
        self.assertEqual([(piece.start, piece.stop) for piece in result.pieces], [(2, 4), (4, 5), (5, 8)])
        for cent in range(2, 8):
            self.assertEqual(result.at(cent), (first.at(cent) + second.at(cent) - Fraction(1, 10)) / 4)
            self.assertEqual((first - second).at(cent), first.at(cent) - second.at(cent))

    def test_minimum_and_maximum_match_direct_comparison_at_every_cent(self) -> None:
        """Split at strict, inclusive and between-cent roots over rising and falling inputs."""
        for lo, hi, left_step, right_step in product(range(-2, 3), range(-2, 3), range(-1, 2), range(-1, 2)):
            left = PiecewiseDollars.affine(1, 10, AffineDollars(Fraction(lo, 3), Fraction(left_step, 8)))
            right = PiecewiseDollars.affine(1, 10, AffineDollars(Fraction(hi, 5), Fraction(right_step, 9)))
            low, high = left.minimum(right), left.maximum(right)
            for cent in range(1, 10):
                expected = left.at(cent), right.at(cent)
                self.assertEqual((low.at(cent), high.at(cent)), (min(expected), max(expected)))

    def test_scalar_rails_and_exact_equality(self) -> None:
        """Floor and cap a candidate amount on a small signed draw grid."""
        curve = PiecewiseDollars.affine(0, 7, AffineDollars(Decimal('-.02'), Decimal('.01')))
        self.assertEqual([curve.maximum(0).minimum(Decimal('.03')).at(cent) for cent in range(7)],
                         [0, 0, 0, Fraction(1, 100), Fraction(2, 100), Fraction(3, 100), Fraction(3, 100)])

    def test_adjacent_identical_pieces_are_merged_after_arithmetic(self) -> None:
        """Drop no-op boundaries rather than increasing downstream formula work."""
        curve = PiecewiseDollars((AffinePiece(0, 2, AffineDollars(0, 1)), AffinePiece(2, 4, AffineDollars(1, 2))))
        self.assertEqual((curve - curve).pieces, (AffinePiece(0, 4, AffineDollars(0, 0)),))

    def test_domain_and_type_checks(self) -> None:
        """Require exact complete and aligned cent grids and in-range evaluation."""
        amount = AffineDollars(1, 1)
        for invalid in ((), (AffinePiece(0, 2, amount), AffinePiece(3, 4, amount)),
                        (AffinePiece(0, 2, amount), AffinePiece(1, 4, amount))):
            with self.subTest(pieces=invalid), self.assertRaisesRegex(ValueError, 'contiguous'):
                PiecewiseDollars(invalid)
        curve = PiecewiseDollars.affine(0, 3, amount)
        with self.assertRaisesRegex(ValueError, 'same cent range'):
            curve + PiecewiseDollars.affine(1, 3, amount)
        with self.assertRaisesRegex(ValueError, 'exactly'):
            curve.minimum(.1)
        for cent in (-1, 3, True):
            with self.subTest(cent=cent), self.assertRaisesRegex(ValueError, 'inside the cent range'):
                curve.at(cent)
