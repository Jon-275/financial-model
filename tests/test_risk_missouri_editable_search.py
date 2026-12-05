"""Verify editable Missouri's cent selection against an exhaustive cash oracle."""

from decimal import Decimal
from itertools import product
import unittest

from risk_engine.missouri_editable_search import CashMarginInterval, CashMarginSelection, search_missouri_cash


class MissouriEditableCashTests(unittest.TestCase):
    def test_first_funded_cent_can_precede_later_policy_cliffs(self) -> None:
        """A nonmonotone run of quotes can contain several funded regions."""
        margins = tuple(map(Decimal, (-9, -5, -1, 0, 1, -8, -4, -2, 3, -1)))
        result = search_missouri_cash((CashMarginInterval(0, 5), CashMarginInterval(5, 9),
                                       CashMarginInterval(9, 10)), margins.__getitem__,
                                      minimum_cents=0, maximum_cents=9)
        self.assertEqual(result, CashMarginSelection(3, Decimal(0)))
        self.assertTrue(result.funded)

    def test_unfunded_result_keeps_earliest_equal_maximum(self) -> None:
        """Find the first cent on a plateau, including a tie across policy cliffs."""
        margins = tuple(map(Decimal, (-4, -3, -2, -2, -2, -8, -2, -5, -8)))
        result = search_missouri_cash((CashMarginInterval(0, 5), CashMarginInterval(5, 6),
                                       CashMarginInterval(6, 9, rising=False)), margins.__getitem__,
                                      minimum_cents=0, maximum_cents=8)
        self.assertEqual(result, CashMarginSelection(2, Decimal(-2)))
        self.assertFalse(result.funded)

    def test_declining_segment_uses_its_first_cent(self) -> None:
        """A positive opening margin can disappear within the same policy interval."""
        intervals = (CashMarginInterval(2, 5), CashMarginInterval(5, 8, rising=False))
        margins = {2: Decimal(-5), 3: Decimal(-2), 4: Decimal(-1),
                   5: Decimal('0.00000000001'), 6: Decimal(-1), 7: Decimal(-4)}
        funded = search_missouri_cash(intervals, margins.__getitem__, minimum_cents=2, maximum_cents=7)
        self.assertEqual(funded, CashMarginSelection(5, Decimal('0.00000000001')))
        infeasible = {cent: margin - Decimal(1) for cent, margin in margins.items()}
        unfunded = search_missouri_cash(intervals, infeasible.__getitem__, minimum_cents=2, maximum_cents=7)
        self.assertEqual(unfunded, CashMarginSelection(5, Decimal('-.99999999999')))

    def test_exhaustive_small_grid_in_both_directions(self) -> None:
        """Compare all small two-interval curves to a direct ascending cent scan."""
        amounts = (-2, -1, 0, 1)
        for source in product(amounts, repeat=5):
            increments = source[0] <= source[1] <= source[2], source[3] <= source[4]
            if not (increments[0] or source[0] >= source[1] >= source[2]):
                continue
            margins = tuple(map(Decimal, source))
            intervals = (CashMarginInterval(0, 3, rising=increments[0]),
                         CashMarginInterval(3, 5, rising=increments[1]))
            expected = next((c for c, margin in enumerate(margins) if margin >= 0),
                            margins.index(max(margins)))
            self.assertEqual(search_missouri_cash(intervals, margins.__getitem__,
                                                  minimum_cents=0, maximum_cents=4),
                             CashMarginSelection(expected, margins[expected]))

    def test_high_dollar_search_uses_logarithmic_quotes(self) -> None:
        """Search a large balance using current cents without enumerating the range."""
        calls: list[int] = []
        threshold = 23_456_789

        def margin(cents: int) -> Decimal:
            """Record evaluations and retain a fraction of a cent of shortfall."""
            calls.append(cents)
            return Decimal(cents - threshold) / 100 - Decimal('0.00000000001')

        result = search_missouri_cash((CashMarginInterval(200_000, 100_000_001),), margin,
                                      minimum_cents=200_000, maximum_cents=100_000_000)
        self.assertEqual(result, CashMarginSelection(threshold + 1, Decimal('0.00999999999')))
        self.assertEqual(len(calls), len(set(calls)))
        self.assertLessEqual(len(calls), 31)

    def test_fixed_and_flexible_spending_use_their_own_margin(self) -> None:
        """Keep the pair's candidate evaluations separate when flexible bills change."""
        intervals = (CashMarginInterval(5, 101),)
        one_time_bill = Decimal('.20')
        fixed_budget, flexible_budget = Decimal('.65'), Decimal('.40')
        fixed = search_missouri_cash(intervals, lambda cents: Decimal(cents) / 100 - one_time_bill - fixed_budget,
                                     minimum_cents=5, maximum_cents=100)
        flexible = search_missouri_cash(intervals, lambda cents: Decimal(cents) / 100 - one_time_bill - flexible_budget,
                                        minimum_cents=5, maximum_cents=100)
        self.assertEqual((fixed.draw_cents, flexible.draw_cents), (85, 60))

    def test_rejects_invalid_domain_or_interval_coverage_before_quoting(self) -> None:
        """Reject gaps and overlaps even if the first interval would already fund the plan."""
        calls: list[int] = []

        def margin(cents: int) -> Decimal:
            """Distinguish invalid interval geometry from valid cash evaluation."""
            calls.append(cents)
            return Decimal(1)

        for intervals in ((), (CashMarginInterval(0, 2), CashMarginInterval(3, 5)),
                          (CashMarginInterval(0, 3), CashMarginInterval(2, 5)), (CashMarginInterval(0, 2),),
                          (CashMarginInterval(1, 5),), (CashMarginInterval(0, 6),),
                          ((0, 5),)):
            with self.subTest(intervals=intervals), self.assertRaisesRegex(ValueError, 'cover'):
                search_missouri_cash(intervals, margin, minimum_cents=0, maximum_cents=4)
        self.assertEqual(calls, [])
        with self.assertRaisesRegex(ValueError, 'draw range'):
            search_missouri_cash((), margin, minimum_cents=1, maximum_cents=0)
        with self.assertRaisesRegex(ValueError, 'whole cents'):
            CashMarginInterval(0, 0)
        with self.assertRaisesRegex(ValueError, 'whole cents'):
            CashMarginInterval(True, 2)
        with self.assertRaisesRegex(ValueError, 'rising or falling'):
            CashMarginInterval(0, 2, rising=1)

    def test_rejects_invalid_margin_or_direction(self) -> None:
        """Fail a quote with a nonexact amount or endpoints contrary to its certificate."""
        interval = (CashMarginInterval(0, 2),)
        for margin in (Decimal('NaN'), Decimal('Infinity'), 0.0):
            with self.subTest(margin=margin), self.assertRaisesRegex(ValueError, 'finite Decimal'):
                search_missouri_cash(interval, lambda cents: margin, minimum_cents=0, maximum_cents=1)
        with self.assertRaisesRegex(ValueError, 'direction'):
            search_missouri_cash(interval, lambda cents: Decimal(-cents), minimum_cents=0, maximum_cents=1)

    def test_single_eligible_cent(self) -> None:
        """A compulsory draw can also be the only available candidate."""
        result = search_missouri_cash((CashMarginInterval(500, 501),), lambda cents: Decimal(-3),
                                      minimum_cents=500, maximum_cents=500)
        self.assertEqual(result, CashMarginSelection(500, Decimal(-3)))
