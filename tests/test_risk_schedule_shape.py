"""Check the schedule shape: which piece owns a value, the value there, and where it jumps."""

from __future__ import annotations

from unittest import TestCase

from risk_engine.schedule import Schedule


class ScheduleShapeTests(TestCase):
    """A schedule gives hand-checked values on, between and at its knots."""

    def test_a_continuous_schedule_gives_the_same_value_from_either_piece_at_a_knot(self) -> None:
        """A 10% then 20% bracket above 1,000 and 5,000: values by hand."""
        tax = Schedule('chart', 'income', (1000.0, 5000.0), ((0.0, 0.0), (-100.0, 0.1), (-600.0, 0.2)),
                       ('left', 'left'))
        for income, expected in ((0.0, 0.0), (1000.0, 0.0), (3000.0, 200.0), (5000.0, 400.0), (6000.0, 600.0)):
            self.assertEqual(tax.value_at(income), expected)
        self.assertEqual(tax.jumps(), (False, False))

    def test_the_owner_decides_the_value_at_a_jump(self) -> None:
        """A credit of 50 that ends above 400: the left piece owns 400; with a right owner it does not."""
        left = Schedule('cliff', 'ratio', (400.0,), ((50.0, 0.0), (0.0, 0.0)), ('left',))
        right = Schedule('cliff', 'ratio', (400.0,), ((50.0, 0.0), (0.0, 0.0)), ('right',))
        self.assertEqual([left.value_at(x) for x in (399.99, 400.0, 400.01)], [50.0, 50.0, 0.0])
        self.assertEqual([right.value_at(x) for x in (399.99, 400.0, 400.01)], [50.0, 0.0, 0.0])
        self.assertEqual(left.jumps(), (True,))
        self.assertEqual((left.piece_at(400.0), right.piece_at(400.0)), (0, 1))

    def test_equal_knots_give_a_piece_of_zero_width(self) -> None:
        """Two knots at 100: the middle piece owns only the value 100, and only when both owners point at it."""
        pieces = ((1.0, 0.0), (2.0, 0.0), (3.0, 0.0))
        middle = Schedule('pair', 'draw', (100.0, 100.0), pieces, ('right', 'left'))
        self.assertEqual([middle.value_at(x) for x in (99.0, 100.0, 101.0)], [1.0, 2.0, 3.0])
        skipped = Schedule('pair', 'draw', (100.0, 100.0), pieces, ('right', 'right'))
        self.assertEqual([skipped.value_at(x) for x in (99.0, 100.0, 101.0)], [1.0, 3.0, 3.0])
        first = Schedule('pair', 'draw', (100.0, 100.0), pieces, ('left', 'left'))
        self.assertEqual(first.value_at(100.0), 1.0)
        self.assertEqual(middle.jumps(), (True, True))

    def test_a_schedule_with_no_knot_is_one_piece(self) -> None:
        """One piece covers every measure."""
        flat = Schedule('rate', 'wages', (), ((2.0, 0.5),), ())
        self.assertEqual([flat.value_at(x) for x in (-10.0, 0.0, 10.0)], [-3.0, 2.0, 7.0])
        self.assertEqual(flat.jumps(), ())

    def test_a_small_step_is_not_a_jump_and_a_period_does_not_change_the_value(self) -> None:
        """A step of a millionth or less is continuous; repeating-knot information is carried only."""
        small = Schedule('step', 'agi', (10.0,), ((0.0, 0.0), (1e-6, 0.0)), ('right',), period=(10.0, 2500.0, 32))
        self.assertEqual(small.jumps(), (False,))
        self.assertEqual(small.value_at(10.0), 1e-6)
        self.assertEqual(Schedule('step', 'agi', (10.0,), ((0.0, 0.0), (2e-6, 0.0)), ('right',)).jumps(), (True,))

    def test_parts_that_do_not_fit_are_refused(self) -> None:
        """Too few pieces, descending knots and an unknown owner each raise, naming the rule."""
        for knots, pieces, owners in (
            ((1.0,), ((0.0, 0.0),), ('left',)),
            ((2.0, 1.0), ((0.0, 0.0),) * 3, ('left', 'left')),
            ((1.0,), ((0.0, 0.0),) * 2, ('both',)),
            ((1.0,), ((0.0, 0.0),) * 2, ()),
        ):
            with self.assertRaisesRegex(ValueError, 'broken'):
                Schedule('broken', 'draw', knots, pieces, owners)
        with self.assertRaisesRegex(ValueError, 'broken: expected one anchor a piece'):
            Schedule('broken', 'draw', (1.0,), ((0.0, 0.0),) * 2, ('left',), anchors=(0.0,))

    def test_an_anchored_piece_is_read_from_its_anchor(self) -> None:
        """A chart band read from its floor: 437 + 931.50 + 0.0875 x 2,430 is 1,581.125 exactly.

        The same band as an intercept and a slope, -644 + 0.0875 x 25,430, rounds below the half
        cent; read from the floor it is the exact amount, as the return prices it.
        """
        rate = 0.0475 + 0.02 + 0.02
        chart = Schedule('chart', 'taxable', (9_200.0, 23_000.0), ((0.0, 0.0475), (437.0, 0.0675), (1_368.5, rate)),
                         ('right', 'right'), anchors=(0.0, 9_200.0, 23_000.0))
        self.assertEqual([chart.value_at(x) for x in (0.0, 9_200.0, 23_000.0, 25_430.0)], [0.0, 437.0, 1_368.5, 1_581.125])
        intercept = Schedule('chart', 'taxable', (9_200.0, 23_000.0),
                             ((0.0, 0.0475), (437.0 - 9_200.0 * 0.0675, 0.0675), (1_368.5 - 23_000.0 * rate, rate)),
                             ('right', 'right'))
        self.assertNotEqual(intercept.value_at(25_430.0), 1_581.125)
        self.assertEqual((chart.jumps(), chart.anchor(2), intercept.anchor(2)), ((False, False), 23_000.0, 0.0))
