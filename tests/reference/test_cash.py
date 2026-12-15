"""Hand-priced equations: each expected figure is typed here from paper arithmetic, never computed by the code under test."""
from __future__ import annotations

import unittest
from decimal import Decimal as D
from fractions import Fraction

import cash
from enumerator import enumerate_requests, legal_requests, uncovered_windows
from law import Law, load


class CashEquationTest(unittest.TestCase):
    law: Law

    @classmethod
    def setUpClass(cls) -> None:
        """Load the committed fixtures once."""
        cls.law = load()

    def test_e1_single_ordinary_tax(self) -> None:
        self.assertEqual(cash.e1_single_age_66(self.law), D('4700.00'))

    def test_e1_fails_when_one_bracket_floor_is_changed(self) -> None:
        floors = self.law.values('fed.ordinary.floors.single')
        planted = self.law.changed('fed.ordinary.floors.single', (floors[0], floors[1] + 100, *floors[2:]))
        self.assertEqual(cash.e1_single_age_66(planted), D('4698.00'))
        self.assertNotEqual(cash.e1_single_age_66(planted), cash.e1_single_age_66(self.law))

    def test_e2_joint_ordinary_tax(self) -> None:
        self.assertEqual(cash.e2_joint_both_65(self.law), D('25033.20'))

    def test_e3_dividends_in_the_zero_band(self) -> None:
        self.assertEqual(cash.e3_dividends_in_zero_band(self.law), D('265.00'))

    def test_e5_income_dividend_and_payroll_tax(self) -> None:
        self.assertEqual(cash.e5_income_dividend_and_payroll_tax(self.law), D('25510.8375'))

    def test_e6_sources_less_uses(self) -> None:
        self.assertEqual(cash.e6_sources_less_uses(self.law), D('36375.00'))

    def test_module_says_which_amounts_are_workbook_cell_values(self) -> None:
        text = ' '.join((cash.__doc__ or '').split())
        for phrase in ('195', '206.25', '288.75', '162.75', 'cells of the v1.7.0 workbook', 'finding H2 disputes', 'tax in E6 is 0 either way'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_h3_margins_match_the_audit_table(self) -> None:
        expected = {'0': '-499.50', '725': '2.5625', '750': '19.875', '750.01': '-506.118075', '760': '-499.20'}
        for draw, margin in expected.items():
            with self.subTest(draw=draw):
                self.assertEqual(cash.h3_margin(self.law, D(draw)), D(margin))
        self.assertEqual(cash.h3_margin(self.law, D(760), spending=159_600), D('-36.20'))
        self.assertEqual(cash.h3_taxes(self.law, Fraction(760)), (Fraction('25033.20'), Fraction(15413)))

    def test_e8_zero_cash_margin(self) -> None:
        root, tax = cash.e8_zero_margin_draw(self.law)
        self.assertEqual(root, Fraction(199_800, 277))
        self.assertEqual((round(root, 4), round(tax, 4)), (Fraction('721.2996'), Fraction('39908.2996')))
        self.assertEqual(199_250 + root - tax - 160_063, 0)
        self.assertLess(cash.h3_margin(self.law, D('721.29')), 0)
        self.assertEqual(cash.h3_margin(self.law, D('721.30')), D('0.00025'))

    def test_enumerator_funds_the_h3_year_that_v170_reported_unfunded(self) -> None:
        def quote(draw: D) -> D:
            """Price one draw in the H3 case."""
            return cash.h3_margin(self.law, draw)
        dollars = legal_requests(D(760))
        whole = enumerate_requests(quote, dollars)
        self.assertEqual((whole.funded, whole.request, whole.margin, whole.below, whole.below_margin),
                         (True, D(722), D('0.485'), D(721), D('-0.2075')))
        self.assertEqual((whole.paying_count, whole.later_failures, whole.priced), (29, 10, 761))
        self.assertEqual(uncovered_windows(quote, D(760), dollars), [])
        cents = enumerate_requests(quote, legal_requests(D(760), step=D('0.01')))
        self.assertEqual((cents.request, cents.below, cents.later_failures, cents.priced), (D('721.30'), D('721.29'), 1000, 76001))


    def test_oregon_window_is_swept_between_bounds_when_capacity_is_too_large_for_a_cent_grid(self) -> None:
        def quote(draw: D) -> D:
            """Price one draw in the H3 case at spending 160,063."""
            return cash.h3_margin(self.law, draw)
        capacity = D(199_250)
        with self.assertRaisesRegex(ValueError, 'exceeds 1000000'):
            uncovered_windows(quote, capacity, (D(0), capacity))
        self.assertEqual(uncovered_windows(quote, capacity, (D(0), capacity), D(700), D(760)), [(D('721.30'), D('750.00'))])
        self.assertEqual(uncovered_windows(quote, capacity, legal_requests(capacity), D(700), D(760)), [])
        self.assertEqual(uncovered_windows(quote, capacity, legal_requests(capacity, step=D(100)), D(700), D(760)),
                         [(D('721.30'), D('750.00'))])

if __name__ == '__main__':
    unittest.main()
