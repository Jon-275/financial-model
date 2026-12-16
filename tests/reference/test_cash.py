"""Hand-priced equations: each expected figure is typed here from paper arithmetic, never computed by the code under test."""
from __future__ import annotations

import unittest
from decimal import Decimal as D
from fractions import Fraction

import cash
from enumerator import enumerate_non_contract_domain, enumerate_requests, legal_requests, non_contract_grid, uncovered_windows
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

    def test_e4_taxable_social_security_benefits(self) -> None:
        self.assertEqual(cash.e4_taxable_benefits_at_the_cap(self.law), D('34000.00'))
        expected = {('single', 18_000): '1500', ('mfj', 18_000): '0', ('single', 26_000): '6200', ('mfj', 26_000): '2000',
                    ('mfj', 40_000): '11100', ('single', 40_000): '17000', ('single', 0): '0'}
        for (status, other), taxable in expected.items():
            with self.subTest(status=status, other=other):
                self.assertEqual(cash.e4_taxable_benefits_between_the_amounts(self.law, status, other), D(taxable))

    def test_taxable_benefits_stop_at_half_the_benefit_below_the_adjusted_base_amount(self) -> None:
        # Single, benefit 4,000, other income 30,000: provisional income 30,000 + 2,000 = 32,000, between 25,000 and 34,000.
        # 50% x (32,000 - 25,000) = 3,500; 50% x 4,000 = 2,000, the lesser: taxable benefits = 2,000.
        self.assertEqual(cash.taxable_benefits(self.law, 'single', Fraction(4_000), Fraction(30_000)), 2_000)
        # One dollar more of benefit moves the cap by 50 cents: 50% x 4,001 = 2,000.50.
        self.assertEqual(cash.taxable_benefits(self.law, 'single', Fraction(4_001), Fraction(30_000)), Fraction('2000.50'))

    def test_e4_fails_when_one_benefit_fixture_is_changed(self) -> None:
        planted = self.law.changed('ss.benefit.adjusted_base_amount.single', (D(35_000),))
        # 85% x (36,000 - 35,000) = 850 plus the lesser of 5,500 and 50% x (35,000 - 25,000) = 5,000 -> 5,850
        self.assertEqual(cash.e4_taxable_benefits_between_the_amounts(planted, 'single', 26_000), D('5850'))
        rates = self.law.changed('ss.benefit.inclusion_rates', (D('0.50'), D('0.80')))
        self.assertEqual(cash.e4_taxable_benefits_at_the_cap(rates), D('32000.00'))
        base = self.law.changed('ss.benefit.base_amount.single', (D(26_000),))
        self.assertEqual(cash.e4_taxable_benefits_between_the_amounts(base, 'single', 18_000), D('1000'))

    def test_e5_income_dividend_and_payroll_tax(self) -> None:
        self.assertEqual(cash.e5_income_dividend_and_payroll_tax(self.law), D('25510.8375'))

    def test_e5_takes_its_taxable_benefits_from_the_fixtures(self) -> None:
        # At 80% the taxable benefit is 32,000, so ordinary taxable income falls by 2,000 and the tax by 22% x 2,000 = 440.
        rates = self.law.changed('ss.benefit.inclusion_rates', (D('0.50'), D('0.80')))
        self.assertEqual(cash.e5_income_dividend_and_payroll_tax(rates), D('25070.8375'))

    def test_e7_required_distribution_and_tax(self) -> None:
        required, tax = cash.e7_required_distribution(self.law)
        self.assertEqual((required, tax), (Fraction(2_000_000, 53), Fraction(1_264_515, 106)))
        self.assertEqual((round(required, 4), round(tax, 4)), (Fraction('37735.8491'), Fraction('11929.3868')))
        divisors = self.law.values('rmd.uniform_lifetime.divisors.age72_to_80')
        planted = self.law.changed('rmd.uniform_lifetime.divisors.age72_to_80', (divisors[0], D(25), *divisors[2:]))
        self.assertEqual(cash.e7_required_distribution(planted)[0], 40_000)

    def test_e6_sources_less_uses(self) -> None:
        self.assertEqual(cash.e6_sources_less_uses(self.law), D('36375.00'))

    def test_module_says_which_amounts_are_workbook_cell_values(self) -> None:
        text = ' '.join((cash.__doc__ or '').split())
        for phrase in ('195', '206.25', '288.75', '162.75', 'cells of the v1.7.0 workbook', 'finding H2 disputes', 'tax in E6 is 0 either way',
                       '2026 figures used here for 2027', "'lro' prices", 'not the basis in force', 'the owner chose on 2026-12-15'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_h3_margins_on_the_v170_basis_match_the_audit_table(self) -> None:
        expected = {'0': '-499.50', '725': '2.5625', '750': '19.875', '750.01': '-506.118075', '760': '-499.20'}
        for draw, margin in expected.items():
            with self.subTest(draw=draw):
                self.assertEqual(cash.h3_margin(self.law, D(draw), basis='lro'), D(margin))
        self.assertEqual(cash.h3_margin(self.law, D(760), spending=159_600, basis='lro'), D('-36.20'))
        self.assertEqual(cash.h3_taxes(self.law, Fraction(760), 'lro'), (Fraction('25033.20'), Fraction(15413)))

    def test_h3_margins_on_the_department_of_revenue_basis(self) -> None:
        expected = {'0': '-507.25', '732': '-0.34', '733': '0.3525', '750': '12.125', '750.01': '-507.868075', '760': '-500.95'}
        for draw, margin in expected.items():
            with self.subTest(draw=draw):
                self.assertEqual(cash.h3_margin(self.law, D(draw), basis='dor'), D(margin))
        self.assertEqual(cash.h3_taxes(self.law, Fraction(0), 'dor'), (Fraction(24866), Fraction('14828.25')))
        self.assertEqual(cash.h3_taxes(self.law, Fraction(760), 'dor'), (Fraction('25033.20'), Fraction('15414.75')))
        lower = {'0': '-44.25', '63': '-0.6225', '64': '0.07'}
        for draw, margin in lower.items():
            with self.subTest(draw=draw, spending=159_600):
                self.assertEqual(cash.h3_margin(self.law, D(draw), spending=159_600, basis='dor'), D(margin))

    def test_h3_basis_must_be_named_and_each_basis_reads_its_own_fixtures(self) -> None:
        self.assertIsNone(cash.h3_margin.__kwdefaults__, 'basis must have no default, so no caller prices Oregon without naming one')
        for priced in (cash.h3_taxes, cash.e8_zero_margin_draw):
            with self.subTest(function=priced.__name__):
                self.assertIsNone(priced.__defaults__, 'basis must have no default')
                self.assertIsNone(priced.__kwdefaults__, 'basis must have no default')
        with self.assertRaisesRegex(ValueError, "'dor' or 'lro'"):
            cash.h3_taxes(self.law, Fraction(0), '2026')
        with self.assertRaisesRegex(ValueError, "'dor' or 'lro'"):
            cash.e8_zero_margin_draw(self.law, '2026')
        with self.assertRaisesRegex(ValueError, "'dor' or 'lro'"):
            cash.h3_margin(self.law, D(0), basis='2026')
        # A deduction 100 higher lowers Oregon tax by 8.75; a credit 10 higher lowers it by 20.
        for basis, prefix, start in (('dor', 'or.', '-507.25'), ('lro', 'or.lro.', '-499.50')):
            other = 'lro' if basis == 'dor' else 'dor'
            deduction = self.law.value(f'{prefix}standard_deduction.mfj')
            planted = self.law.changed(f'{prefix}standard_deduction.mfj', (deduction + 100,))
            credit = self.law.changed(f'{prefix}exemption_credit', (self.law.value(f'{prefix}exemption_credit') + 10,))
            with self.subTest(basis=basis):
                self.assertEqual(cash.h3_margin(planted, D(0), basis=basis), D(start) + D('8.75'))
                self.assertEqual(cash.h3_margin(credit, D(0), basis=basis), D(start) + 20)
                self.assertEqual(cash.h3_margin(planted, D(0), basis=other), cash.h3_margin(self.law, D(0), basis=other))

    def test_e8_zero_cash_margin(self) -> None:
        root, tax = cash.e8_zero_margin_draw(self.law, 'lro')
        self.assertEqual(root, Fraction(199_800, 277))
        self.assertEqual((round(root, 4), round(tax, 4)), (Fraction('721.2996'), Fraction('39908.2996')))
        self.assertEqual(199_250 + root - tax - 160_063, 0)
        self.assertLess(cash.h3_margin(self.law, D('721.29'), basis='lro'), 0)
        self.assertEqual(cash.h3_margin(self.law, D('721.30'), basis='lro'), D('0.00025'))

    def test_e8_zero_cash_margin_on_the_department_of_revenue_basis(self) -> None:
        root, tax = cash.e8_zero_margin_draw(self.law, 'dor')
        self.assertEqual(root, Fraction(202_900, 277))
        self.assertEqual((round(root, 4), round(tax, 4)), (Fraction('732.4910'), Fraction('39919.4910')))
        self.assertEqual(199_250 + root - tax - 160_063, 0)
        self.assertEqual(cash.h3_margin(self.law, D('732.49'), basis='dor'), D('-0.000675'))
        self.assertEqual(cash.h3_margin(self.law, D('732.50'), basis='dor'), D('0.00625'))

    def test_enumerator_funds_the_h3_year_that_v170_reported_unfunded(self) -> None:
        def quote(draw: D) -> D:
            """Price one draw in the H3 case on the v1.7.0 basis."""
            return cash.h3_margin(self.law, draw, basis='lro')
        dollars = legal_requests(D(760))
        whole = enumerate_requests(quote, dollars)
        self.assertEqual((whole.funded, whole.request, whole.margin, whole.below, whole.below_margin),
                         (True, D(722), D('0.485'), D(721), D('-0.2075')))
        self.assertEqual((whole.paying_count, whole.later_failures, whole.priced), (29, 10, 761))
        self.assertEqual(uncovered_windows(quote, dollars), [])
        # A cent grid is not the funding contract; it is priced only to show where the margin first reaches zero.
        cents = enumerate_non_contract_domain(quote, non_contract_grid(D(760), step=D('0.01')))
        self.assertEqual((cents.request, cents.below, cents.later_failures, cents.priced), (D('721.30'), D('721.29'), 1000, 76001))

    def test_enumerator_on_the_department_of_revenue_basis_selects_733_and_64(self) -> None:
        def quote(draw: D) -> D:
            """Price one draw in the H3 case on the Department of Revenue basis."""
            return cash.h3_margin(self.law, draw, basis='dor')
        whole = enumerate_requests(quote, legal_requests(D(760)))
        self.assertEqual((whole.funded, whole.request, whole.margin, whole.below, whole.below_margin),
                         (True, D(733), D('0.3525'), D(732), D('-0.34')))
        self.assertEqual((whole.paying_count, whole.later_failures, whole.priced), (18, 10, 761))
        lower = enumerate_requests(lambda draw: cash.h3_margin(self.law, draw, spending=159_600, basis='dor'), legal_requests(D(760)))
        self.assertEqual((lower.funded, lower.request, lower.margin, lower.below, lower.below_margin),
                         (True, D(64), D('0.07'), D(63), D('-0.6225')))


    def test_oregon_window_is_swept_between_bounds_when_capacity_is_too_large_for_a_cent_grid(self) -> None:
        def quote(draw: D) -> D:
            """Price one draw in the H3 case at spending 160,063 on the v1.7.0 basis."""
            return cash.h3_margin(self.law, draw, basis='lro')
        legal = legal_requests(D(199_250))
        with self.assertRaisesRegex(ValueError, 'exceeds 1000000'):
            uncovered_windows(quote, legal)
        # The paying run 721.30 to 750.00 holds the legal whole-dollar requests 722 to 750, which pay, so no window is uncovered.
        self.assertEqual(uncovered_windows(quote, legal, D(700), D(760)), [])

if __name__ == '__main__':
    unittest.main()
