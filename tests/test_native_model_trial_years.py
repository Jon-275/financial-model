"""A trial's workbook ledger is held to the engine up to the first yielding sale (ruling 2026-12-16).

The trial sheets' formulas tax brokerage income on the whole opening value; the engine taxes
it on what a sale leaves invested (H2). ``native_model_acceptance.compare_years`` holds every
value before the first brokerage sale with a yield, read from both sides by
``annual.compared_prefix``, and counts the later years as known H2 differences. The two sides
may disagree on that year only where their taxable withdrawals agree within a cent.
All data is fictional.
"""

from __future__ import annotations

from unittest import TestCase

from native_model_acceptance import compare_years, walk_moves


def year(sale: float, interest: float, other: float = 0.0) -> dict[str, dict[str, float]]:
    """One fictional year of the audited sheets: a taxable sale, brokerage interest and one other amount."""
    return {'Projection': {'V': sale, 'AC': interest, 'AF': 0.0, 'Z': other}}


class CompareYearsTests(TestCase):
    """What is held, what is counted, and where the cut falls."""

    def test_years_before_the_first_yielding_sale_are_held_and_later_years_counted(self) -> None:
        """Workbook and engine first sell in year 2: years 0-1 are held; year 2 on differs and is counted."""
        saved = [year(0, 5), year(0, 5), year(100, 5, 10.0), year(100, 5, 20.0)]
        engine = [year(0, 5), year(0, 5), year(100, 5, 11.0), year(100, 5, 20.0)]
        found = compare_years(saved, engine, 1)
        self.assertEqual((found.prefix, found.compared, found.later, found.later_differing), (2, 8, 8, 1))
        self.assertEqual(found.later_largest, 1.0)

    def test_a_difference_before_the_first_sale_fails(self) -> None:
        """A cent and a half off in a year before any sale is a failure, as before H2."""
        saved = [year(0, 5, 1.0), year(100, 5)]
        engine = [year(0, 5, 1.015), year(100, 5)]
        with self.assertRaises(AssertionError):
            compare_years(saved, engine, 1)

    def test_the_earlier_of_the_two_first_sales_is_used(self) -> None:
        """The engine's 0.012 sells with a yield in year 1 and the workbook's 0.005 does not: the cut is year 1."""
        saved = [year(0, 5), year(0.005, 5, 3.0), year(100, 5)]
        engine = [year(0, 5), year(0.012, 5, 9.0), year(100, 5)]
        found = compare_years(saved, engine, 1)
        self.assertEqual((found.prefix, found.workbook_first, found.engine_first), (1, 2, 1))

    def test_an_engine_that_sells_before_the_workbook_is_refused(self) -> None:
        """The engine sells 100 in year 1 where the workbook sells 0.005: H2 cannot explain it, so it fails."""
        saved = [year(0, 5), year(0.005, 5, 3.0), year(100, 5)]
        engine = [year(0, 5), year(100, 5, 9.0), year(100, 5)]
        with self.assertRaisesRegex(ValueError, 'in plan year 3 and the engine in plan year 2, and their taxable '
                                                'withdrawals differ by 99.995 in plan year 2'):
            compare_years(saved, engine, 1)

    def test_a_plan_with_no_yielding_sale_is_held_in_every_year(self) -> None:
        """No sale with a yield: every year is compared and none is counted."""
        saved = [year(100, 0), year(0, 5)]
        found = compare_years(saved, saved, 1)
        self.assertEqual((found.prefix, found.compared, found.later), (2, 8, 0))


class WalkMovesTests(TestCase):
    """What whole-dollar requests move is counted beside the held comparison, never inside it."""

    def test_values_past_a_cent_are_counted_with_their_years_and_the_largest(self) -> None:
        """Two values past a cent in one year of three; a value half a cent off is not counted."""
        held = [year(0, 5, 1.0), year(100, 5, 2.0), year(100, 5, 3.0)]
        shown = [year(0, 5, 1.005), year(100.4, 5, 2.6), year(100, 5, 3.0)]
        self.assertEqual(walk_moves(shown, held)[:3], (2, 12, 1))
        self.assertAlmostEqual(walk_moves(shown, held)[3], 0.6)
        self.assertEqual(walk_moves(held, held), (0, 12, 0, 0.0))
