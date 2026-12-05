"""Compare exact cent boundaries with direct Missouri policy classifications."""

from bisect import bisect_left
from decimal import Decimal
from fractions import Fraction
from itertools import product
from math import floor
import unittest

from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_editable_affine import (
    AffineDollars, affine_cut, missouri_agi_segments, missouri_chart_segments,
)


class MissouriAffineBoundariesTests(unittest.TestCase):
    def test_exact_threshold_matches_every_adjacent_cent_in_either_direction(self) -> None:
        """Split at the first cent with a different answer, including exact ties."""
        for intercept, slope, inclusive in product(range(-2, 5), range(-2, 3), (False, True)):
            amount = AffineDollars(Fraction(intercept, 3), Fraction(slope, 10))
            for threshold in (Decimal('0'), Fraction(1, 6), Decimal('.2')):
                values = tuple(amount.at(cent) for cent in range(1, 15))
                above = tuple(value >= threshold if inclusive else value > threshold for value in values)
                expected = next((cent for cent, a in enumerate(above, 1) if a != above[0]), None)
                self.assertEqual(affine_cut(1, 15, amount, threshold, inclusive=inclusive), expected)

    def test_exact_root_is_not_rounded_to_the_adjacent_cent(self) -> None:
        """Distinguish a tie from a rational offset below floating-point precision."""
        center = 2 ** 53
        amount = AffineDollars(-center, 1)
        self.assertEqual(affine_cut(center - 1, center + 2, amount, 0), center + 1)
        self.assertEqual(affine_cut(center - 1, center + 2, amount, 0, inclusive=True), center)
        tiny = Fraction(1, 10 ** 30)
        self.assertEqual(affine_cut(center - 1, center + 2, amount, tiny, inclusive=True), center + 1)

    def test_loss_allocation_and_adjustments_match_each_cent(self) -> None:
        """Floor the loss before applying adjustments to the appropriate owner."""
        first, second = AffineDollars(-2, 1), AffineDollars(5, -1)
        gains = AffineDollars(Decimal('-.25'), 0)
        segments = missouri_agi_segments(0, 9, (first, second), adjustments=(gains, AffineDollars(0, 0)))
        seen = []
        for segment in segments:
            for cent in range(segment.start, segment.stop):
                combined = first.at(cent) + second.at(cent)
                first_agi = min(combined, max(0, first.at(cent))) + gains.at(cent)
                second_agi = min(combined, max(0, second.at(cent)))
                self.assertEqual(tuple(owner.at(cent) for owner in segment.owner_agi), (first_agi, second_agi))
                household = first_agi + second_agi
                expected_share = min(100, max(0, floor(100 * first_agi / household + Fraction(1, 2))))
                self.assertEqual(segment.primary_percent, expected_share)
                seen.append(cent)
        self.assertEqual(seen, list(range(9)))

    def test_nonpositive_combined_income_starts_its_own_segment(self) -> None:
        """Eliminate federal losses from both owners when the federal return has no AGI."""
        segments = missouri_agi_segments(0, 8, (AffineDollars(-5, 1), AffineDollars(2, 0)))
        for segment in segments:
            for cent in range(segment.start, segment.stop):
                total = max(0, cent - 3)
                second = min(total, 2)
                self.assertEqual(tuple(owner.at(cent) for owner in segment.owner_agi), (total - second, second))
                if total == 0:
                    self.assertEqual(segment.primary_percent, 0)

    def test_small_income_curves_match_the_direct_owner_quote(self) -> None:
        """Exercise simultaneous gains and losses with all signs and directions."""
        adjustments = AffineDollars(Decimal('-.2'), Decimal('.1')), AffineDollars(Decimal('.3'), Decimal('-.2'))
        for primary, spouse, first_step, second_step in product(range(-2, 3), range(-2, 3), range(-1, 2), range(-1, 2)):
            owners = AffineDollars(primary, first_step), AffineDollars(spouse, second_step)
            segments = missouri_agi_segments(0, 8, owners, adjustments=adjustments)
            seen = []
            for segment in segments:
                for cent in range(segment.start, segment.stop):
                    values = tuple(owner.at(cent) for owner in owners)
                    total = max(0, sum(values))
                    first, second = tuple(min(total, max(0, income)) + adjustment.at(cent)
                                          for income, adjustment in zip(values, adjustments, strict=True))
                    stored = tuple(owner.at(cent) for owner in segment.owner_agi)
                    self.assertEqual(stored, (first, second))
                    household = first + second
                    percent = min(100, max(0, floor(100 * first / household + Fraction(1, 2)))) if household > 0 else 0
                    self.assertEqual(segment.primary_percent, percent)
                    seen.append(cent)
            self.assertEqual(seen, list(range(8)))

    def test_state_federal_deduction_tiers_keep_exact_upper_limit(self) -> None:
        """At each statutory maximum, one further cent changes the deduction tier."""
        for band, amount in enumerate((25_000, 50_000, 100_000, 125_000)):
            with self.subTest(amount=amount):
                segments = missouri_agi_segments(0, 3, (AffineDollars(Decimal(amount) - Decimal('.01'), Decimal('.01')),))
                self.assertEqual([(s.start, s.stop, s.federal_deduction_band) for s in segments],
                                 [(0, 2, band), (2, 3, band + 1)])
                self.assertTrue(all(s.primary_percent == 100 for s in segments))

    def test_rounded_share_handles_half_ties_and_the_extremes(self) -> None:
        """Allocate a half tie to the higher percentage, even on a falling ratio."""
        for low_share, slope in product((0, 49, 99), (Decimal('.01'), Decimal('-.01'))):
            first = Decimal(low_share) + Decimal('.50') - slope
            segments = missouri_agi_segments(0, 3, (AffineDollars(first, slope), AffineDollars(100 - first, -slope)))
            shares = [s.primary_percent for s in segments for _ in range(s.start, s.stop)]
            expected = [low_share, low_share + 1, low_share + 1] if slope > 0 else [low_share + 1, low_share + 1, low_share]
            self.assertEqual(shares, expected)

    def test_chart_bands_use_allocated_income_and_inclusive_forecast_ceilings(self) -> None:
        """Locate every crossing with the published shape, including a cent above a ceiling."""
        chart = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                        assumed_october_2025_cpi=Decimal('324.800'))
        for upper in chart.upper_bounds:
            joint, = missouri_agi_segments(0, 3, (AffineDollars(20_000, 0), AffineDollars(60_000, 0)))
            taxable = AffineDollars(4 * upper - Decimal('.04'), Decimal('.04'))
            segments = missouri_chart_segments(joint, taxable, chart.upper_bounds)
            owner_bands = []
            for segment in segments:
                for cent in range(segment.start, segment.stop):
                    expected = taxable.at(cent) / 4, 3 * taxable.at(cent) / 4
                    self.assertEqual(tuple(income.at(cent) for income in segment.owner_taxable), expected)
                    self.assertEqual(segment.owner_bands, tuple(bisect_left(chart.upper_bounds, agi) for agi in expected))
                    owner_bands.append(segment.owner_bands[0])
            expected_band = chart.upper_bounds.index(upper)
            self.assertEqual(owner_bands, [expected_band, expected_band, expected_band + 1])

    def test_chart_segments_isolate_zero_taxable_income_and_declining_values(self) -> None:
        """Preserve the zero floor even when the same chart band remains active."""
        single, = missouri_agi_segments(0, 4, (AffineDollars(50_000, 0),))
        taxable = AffineDollars(Decimal('.01'), Decimal('-.01'))
        segments = missouri_chart_segments(single, taxable, (1_391, 2_782))
        self.assertEqual([(s.start, s.stop) for s in segments], [(0, 1), (1, 4)])
        self.assertEqual([s.owner_taxable[0].at(cent) for s in segments for cent in range(s.start, s.stop)],
                         [Fraction(1, 100), 0, 0, 0])

    def test_rejects_inexact_inputs_or_unordered_boundaries(self) -> None:
        """Fail invalid shape and floating-point amounts before deriving a root."""
        with self.assertRaisesRegex(ValueError, 'exactly'):
            AffineDollars(.1, 0)
        with self.assertRaisesRegex(ValueError, 'exactly'):
            AffineDollars(0, Decimal('NaN'))
        with self.assertRaisesRegex(ValueError, 'whole cents'):
            affine_cut(1, 0, AffineDollars(0, 1), 0)
        with self.assertRaisesRegex(ValueError, 'one or two owners'):
            missouri_agi_segments(0, 2, ())
        with self.assertRaisesRegex(ValueError, 'each owner'):
            missouri_agi_segments(0, 2, (AffineDollars(5, 0),), adjustments=())
        single, = missouri_agi_segments(0, 2, (AffineDollars(50_000, 0),))
        for invalid in ((), (1391, 1200), (1391, 1391), (1, 2.2), (0, 1391)):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'ascending'):
                missouri_chart_segments(single, AffineDollars(1, 0), invalid)
