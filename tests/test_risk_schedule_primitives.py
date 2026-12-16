"""Check the local arithmetic by hand: values, the piece chosen, and the distance to each change."""

from __future__ import annotations

from unittest import TestCase

from risk_engine.schedule import (
    BIG, T0, Change, Local, NeedsReview, Schedule, Trace, add, first_root_after, lookup, max2, min2, mul,
    ratio_lookup, scale, sub,
)

CHART = Schedule('chart', 'income', (1000.0, 5000.0), ((0.0, 0.0), (-100.0, 0.1), (-600.0, 0.2)), ('left', 'left'))
PAIR = Schedule('pair', 'draw', (100.0, 100.0), ((1.0, 0.0), (2.0, 0.0), (3.0, 0.0)), ('right', 'left'))
STEP = Schedule('share', 'ratio', (0.5,), ((0.0, 0.0), (1.0, 0.0)), ('right',))


def cliff(owner: str) -> Schedule:
    """Return a credit of 50 that ends at 400, the knot owned by the named piece."""
    return Schedule('cliff', 'magi', (400.0,), ((50.0, 0.0), (0.0, 0.0)), (owner,))


class ArithmeticTests(TestCase):
    """Sums, differences, scalings and products are taken part by part."""

    def test_sums_and_products_by_hand(self) -> None:
        """(2 + 3t) and (5 + 7t): sum, difference, three times, and product 10 + 29t + 21t²."""
        a, b = (2.0, 3.0, 0.0), (5.0, 7.0, 0.0)
        self.assertEqual(add(a, b), (7.0, 10.0, 0.0))
        self.assertEqual(sub(a, b), (-3.0, -4.0, 0.0))
        self.assertEqual(scale(3.0, (2.0, 3.0, 1.0)), (6.0, 9.0, 3.0))
        self.assertEqual(mul(a, b), (10.0, 29.0, 21.0))
        self.assertEqual(mul((2.0, 0.0, 0.0), (1.0, 1.0, 4.0)), (2.0, 2.0, 8.0))

    def test_a_cubic_or_higher_product_needs_review(self) -> None:
        """A curved value times a sloped one, in either order, and two curved values all raise."""
        for a, b in (((1.0, 1.0, 1.0), (1.0, 1.0, 0.0)), ((1.0, 1.0, 0.0), (1.0, 0.0, 1.0)),
                     ((1.0, 0.0, 1.0), (1.0, 0.0, 1.0)), ((0.0, 1.0, -1.0), (0.0, 1.0, 1.0))):
            with self.subTest(a=a, b=b), self.assertRaises(NeedsReview):
                mul(a, b)


class RootTests(TestCase):
    """The first root after a point, strictly after it."""

    def test_roots_by_hand(self) -> None:
        """Lines, two roots (taken in turn), a double root, and no root."""
        cases: tuple[tuple[Local, float, float | None], ...] = (
            ((-4.0, 2.0, 0.0), 0.0, 2.0), ((-4.0, 2.0, 0.0), 2.0, None), ((4.0, 0.0, 0.0), 0.0, None),
            ((0.0, 0.0, 0.0), 0.0, None), ((6.0, -5.0, 1.0), 0.0, 2.0), ((6.0, -5.0, 1.0), 2.0, 3.0),
            ((6.0, -5.0, 1.0), 3.0, None), ((-6.0, 1.0, 1.0), -5.0, -3.0), ((-6.0, 1.0, 1.0), 0.0, 2.0),
            ((1.0, -2.0, 1.0), 0.0, 1.0), ((1.0, 0.0, 1.0), -9.0, None), ((0.0, 0.0, 2.0), -1.0, 0.0),
            ((0.0, 0.0, 2.0), 0.0, None), ((-200.0, 30.0, -1.0), 0.0, 10.0), ((-200.0, 30.0, -1.0), 10.0, 20.0),
        )
        for (v, s, q), after, expected in cases:
            with self.subTest(v=v, s=s, q=q, after=after):
                self.assertEqual(first_root_after(v, s, q, after), expected)


class ExtremeTests(TestCase):
    """The larger or smaller value is the one that wins just past the position."""

    def test_the_crossing_is_noted_as_a_continuous_change(self) -> None:
        """t against 10: 10 is larger until they cross at 10; looking back they never cross."""
        rising, flat = (0.0, 1.0, 0.0), (10.0, 0.0, 0.0)
        trace = Trace()
        self.assertIs(max2(trace, 'floor', rising, flat), flat)
        self.assertIs(min2(trace, 'cap', rising, flat), rising)
        self.assertEqual(trace.changes, [Change(10.0, 'floor', False, ''), Change(10.0, 'cap', False, '')])
        back = Trace(side=-1)
        self.assertIs(max2(back, 'floor', rising, flat), flat)
        self.assertEqual(back.changes, [])

    def test_a_tie_at_the_position_goes_to_the_side_travelled(self) -> None:
        """5 against 5 + t: ahead the rising one is larger, behind the flat one; no change is noted."""
        flat, rising = (5.0, 0.0, 0.0), (5.0, 1.0, 0.0)
        for side, larger, smaller in ((1, rising, flat), (-1, flat, rising)):
            trace = Trace(side=side)
            self.assertIs(max2(trace, 'm', flat, rising), larger)
            self.assertIs(min2(trace, 'm', flat, rising), smaller)
            self.assertEqual(trace.changes, [])

    def test_identical_values_return_the_first_argument(self) -> None:
        """Equal everywhere: the first argument, whichever way round, and nothing noted."""
        a = (5.0, 1.0, 0.0)
        b = add(a, (0.0, 0.0, 0.0))
        self.assertIsNot(a, b)
        trace = Trace()
        self.assertIs(max2(trace, 'm', a, b), a)
        self.assertIs(max2(trace, 'm', b, a), b)
        self.assertIs(min2(trace, 'm', a, b), a)
        self.assertEqual(trace.changes, [])

    def test_a_tie_exactly_at_the_probe_goes_to_the_side_beyond_it(self) -> None:
        """t - T0 against 0 is zero at the probe itself: beyond it the rising value is larger."""
        rising, zero = (-T0, 1.0, 0.0), (0.0, 0.0, 0.0)
        trace = Trace()
        self.assertIs(max2(trace, 'm', zero, rising), rising)
        self.assertEqual(trace.changes, [])

    def test_two_crossings_are_met_one_at_a_time(self) -> None:
        """30t - t² against 200 crosses at 10 and 20: the first from 0, the second from 10."""
        trace = Trace()
        self.assertEqual(max2(trace, 'm', (0.0, 30.0, -1.0), (200.0, 0.0, 0.0)), (200.0, 0.0, 0.0))
        self.assertEqual(trace.nearest(), (10.0, (Change(10.0, 'm', False, ''),)))
        trace = Trace()
        self.assertEqual(max2(trace, 'm', (200.0, 10.0, -1.0), (200.0, 0.0, 0.0)), (200.0, 10.0, -1.0))
        self.assertEqual(trace.nearest(), (10.0, (Change(10.0, 'm', False, ''),)))


class LookupTests(TestCase):
    """A schedule read on a moving measure: the piece, its value and the knots ahead."""

    def test_the_piece_and_the_next_knot_by_hand(self) -> None:
        """Income 900 + t/2 on the chart: no tax until the knot at 1,000, 200 dollars of draw away."""
        trace = Trace()
        self.assertEqual(lookup(trace, CHART, (900.0, 0.5, 0.0)), (0.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [Change(200.0, 'chart', False, 'left')])
        trace = Trace()
        self.assertEqual(lookup(trace, CHART, (3000.0, 0.5, 0.25)), (200.0, 0.05, 0.025))

    def test_a_measure_on_a_knot_takes_the_side_it_moves_to(self) -> None:
        """At 1,000 moving up: the 10% piece and the knot at 5,000 ahead. Looking back: the 0% piece."""
        trace = Trace()
        self.assertEqual(lookup(trace, CHART, (1000.0, 0.5, 0.0)), (0.0, 0.05, 0.0))
        self.assertEqual(trace.changes, [Change(8000.0, 'chart', False, 'left')])
        back = Trace(side=-1)
        self.assertEqual(lookup(back, CHART, (1000.0, 0.5, 0.0)), (0.0, 0.0, 0.0))
        self.assertEqual(back.nearest(), (BIG, ()))

    def test_a_falling_measure_meets_the_knot_below(self) -> None:
        """Income 3,000 - t: the 10% piece, and the knot at 1,000 after 2,000 dollars."""
        trace = Trace()
        self.assertEqual(lookup(trace, CHART, (3000.0, -1.0, 0.0)), (200.0, -0.1, 0.0))
        self.assertEqual(trace.changes, [Change(2000.0, 'chart', False, 'left')])
        back = Trace(side=-1)
        lookup(back, CHART, (3000.0, -1.0, 0.0))
        self.assertEqual(back.changes, [Change(2000.0, 'chart', False, 'left')])

    def test_a_measure_that_does_not_move_takes_the_owner_of_the_knot(self) -> None:
        """Standing on 400: the credit is 50 when the left piece owns the knot and 0 when the right does."""
        for owner, expected in (('left', 50.0), ('right', 0.0)):
            for side in (1, -1):
                trace = Trace(side=side)
                self.assertEqual(lookup(trace, cliff(owner), (400.0, 0.0, 0.0)), (expected, 0.0, 0.0))
                self.assertEqual(trace.changes, [])

    def test_a_jump_carries_its_flag_and_owner(self) -> None:
        """Ten dollars before the cliff: the credit still applies and the change is a left-owned jump."""
        trace = Trace()
        self.assertEqual(lookup(trace, cliff('left'), (390.0, 1.0, 0.0)), (50.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [Change(10.0, 'cliff', True, 'left')])

    def test_a_piece_of_zero_width_is_met_only_standing_still(self) -> None:
        """Two knots at 100: standing there gives the middle piece, moving gives the piece travelled to."""
        self.assertEqual(lookup(Trace(), PAIR, (100.0, 0.0, 0.0)), (2.0, 0.0, 0.0))
        self.assertEqual(lookup(Trace(), PAIR, (100.0, 1.0, 0.0)), (3.0, 0.0, 0.0))
        self.assertEqual(lookup(Trace(side=-1), PAIR, (100.0, 1.0, 0.0)), (1.0, 0.0, 0.0))
        trace = Trace()
        self.assertEqual(lookup(trace, PAIR, (90.0, 1.0, 0.0)), (1.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [Change(10.0, 'pair', True, 'right'), Change(10.0, 'pair', True, 'left')])

    def test_a_knot_within_the_probe_offset_is_already_behind(self) -> None:
        """A knot half a millionth ahead is passed; one two millionths ahead is still to come."""
        trace = Trace()
        self.assertEqual(lookup(trace, cliff('left'), (400.0 - 5e-7, 1.0, 0.0)), (0.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [])
        trace = Trace()
        self.assertEqual(lookup(trace, cliff('left'), (400.0 - 2e-6, 1.0, 0.0)), (50.0, 0.0, 0.0))
        (change,) = trace.changes
        self.assertAlmostEqual(change.distance, 2e-6, delta=1e-12)
        self.assertGreater(change.distance, T0)

    def test_a_measure_exactly_on_a_knot_at_the_probe_is_past_it(self) -> None:
        """Zero exactly at the probe, rising: the upper piece, and the knot is not noted again."""
        zero = Schedule('floor', 'x', (0.0,), ((1.0, 0.0), (2.0, 0.0)), ('left',))
        trace = Trace()
        self.assertEqual(lookup(trace, zero, (-T0, 1.0, 0.0)), (2.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [])

    def test_a_curved_measure_meets_a_knot_twice(self) -> None:
        """30t - t² against a knot at 200: reached at 10; from there it is left again after 10 more."""
        knot = Schedule('band', 'x', (200.0,), ((0.0, 1.0), (5.0, 1.0)), ('right',))
        trace = Trace()
        self.assertEqual(lookup(trace, knot, (0.0, 30.0, -1.0)), (0.0, 30.0, -1.0))
        self.assertEqual(trace.changes, [Change(10.0, 'band', True, 'right')])
        trace = Trace()
        self.assertEqual(lookup(trace, knot, (200.0, 10.0, -1.0)), (205.0, 10.0, -1.0))
        self.assertEqual(trace.changes, [Change(10.0, 'band', True, 'right')])


class NearestTests(TestCase):
    """Changes at the same draw keep every rule name."""

    def test_coincident_knots_of_two_rules_are_both_named(self) -> None:
        """Two rules with a knot at 250 and a third at 300: the nearest is 50 away, with two names."""
        trace = Trace()
        agi = (200.0, 1.0, 0.0)
        lookup(trace, Schedule('niit', 'agi', (250.0,), ((0.0, 0.0), (-9.5, 0.038)), ('left',)), agi)
        lookup(trace, Schedule('far', 'agi', (300.0,), ((0.0, 0.0), (0.0, 0.0)), ('left',)), agi)
        lookup(trace, Schedule('oregon', 'agi', (250.0,), ((8.0, 0.0), (6.0, 0.0)), ('right',)), agi)
        lookup(trace, Schedule('close', 'agi', (250.00000005,), ((0.0, 0.0), (0.0, 0.0)), ('left',)), agi)
        lookup(trace, Schedule('beyond', 'agi', (250.000001,), ((0.0, 0.0), (0.0, 0.0)), ('left',)), agi)
        distance, changes = trace.nearest()
        self.assertEqual(distance, 50.0)
        self.assertEqual([change.rule for change in changes], ['niit', 'oregon', 'close'])
        self.assertEqual([(change.jump, change.owner) for change in changes[:2]], [(False, 'left'), (True, 'right')])

    def test_no_change_ahead_is_the_big_distance(self) -> None:
        """An empty trace says nothing changes."""
        self.assertEqual(Trace().nearest(), (BIG, ()))


class RatioTests(TestCase):
    """A schedule read on a ratio, compared with its knots without dividing."""

    def test_a_step_on_a_ratio_by_hand(self) -> None:
        """(40 + t) / 100 reaches one half after 10; over 100 - t it gets there after 20/3."""
        trace = Trace()
        self.assertEqual(ratio_lookup(trace, STEP, (40.0, 1.0, 0.0), (100.0, 0.0, 0.0)), (0.0, 0.0, 0.0))
        self.assertEqual(trace.changes, [Change(10.0, 'share', True, 'right')])
        trace = Trace()
        self.assertEqual(ratio_lookup(trace, STEP, (40.0, 1.0, 0.0), (100.0, -1.0, 0.0)), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(trace.changes[0].distance, 20.0 / 3.0, delta=1e-12)
        self.assertEqual(ratio_lookup(Trace(), STEP, (50.0, 0.0, 0.0), (100.0, 0.0, 0.0)), (1.0, 0.0, 0.0))

    def test_a_sloped_piece_divides_by_a_fixed_denominator_only(self) -> None:
        """Twice the ratio: (40 + t) / 100 gives 0.8 + 0.02t; a moving denominator needs review."""
        double = Schedule('double', 'ratio', (), ((0.0, 2.0),), ())
        self.assertEqual(ratio_lookup(Trace(), double, (40.0, 1.0, 0.0), (100.0, 0.0, 0.0)), (0.8, 0.02, 0.0))
        with self.assertRaisesRegex(NeedsReview, 'double'):
            ratio_lookup(Trace(), double, (40.0, 1.0, 0.0), (100.0, 1.0, 0.0))
        for den in ((0.0, 0.0, 0.0), (-1.0, 0.0, 0.0)):
            with self.assertRaisesRegex(NeedsReview, 'double'):
                ratio_lookup(Trace(), double, (40.0, 1.0, 0.0), den)

    def test_a_denominator_rising_from_zero_reads_the_flat_piece_beyond(self) -> None:
        """t / t is one past the position, though 0 / 0 there: the flat piece above one half is read.

        A Missouri AGI is zero at a full sale that leaves no income and rises after it. Looking
        back, or with a denominator below zero, the ratio still needs review.
        """
        self.assertEqual(ratio_lookup(Trace(), STEP, (0.0, 1.0, 0.0), (0.0, 1.0, 0.0)), (1.0, 0.0, 0.0))
        for side, den in ((-1, (0.0, 1.0, 0.0)), (1, (-1e-9, 1.0, 0.0))):
            with self.assertRaisesRegex(NeedsReview, 'share'):
                ratio_lookup(Trace(side=side), STEP, (0.0, 1.0, 0.0), den)
