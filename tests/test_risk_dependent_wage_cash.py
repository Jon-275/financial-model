"""Verify bounded 2026 dependent-filer cash flows with fictional data."""

from dataclasses import replace
from decimal import Decimal as D
import unittest

from risk_engine.dependent_cash import DependentSpending, DependentWageCash, fund_dependent_wages_2026
from risk_engine.dependent_filing import UnsupportedDependentReturn
from test_risk_dependent_filing_pricing import HOH, QSS


WAGES = DependentWageCash(
    gross_cash_wages=D('150000'), social_security_wages=D('150000'),
    medicare_wages=D('150000'), california_sdi_wages=D('150000'),
    other_cash=D(0), other_payroll_deductions=D(0),
)
SPENDING = DependentSpending(
    core_household=D('95000'), dependent=D('12000'), health_premiums=D('8000'),
    categories_disjoint=True, excludes_income_and_payroll_tax=True,
)


class DependentWageCashTest(unittest.TestCase):
    def test_hoh_shortfall_and_qss_surplus_price_the_same_cash_facts(self) -> None:
        """Preserve each return's tax while adding employee payroll obligations once."""
        for facts, income_tax, net_wages, margin, shortfall, surplus in (
            (HOH, '25214.942', '111360.058', '-3639.942', '3639.942', '0'),
            (QSS, '17979.24', '118595.76', '3595.76', '0', '3595.76'),
        ):
            with self.subTest(filing_status=facts.elected_status):
                ledger = fund_dependent_wages_2026(facts, WAGES, SPENDING)
                self.assertEqual(ledger.income_tax.filing_status, facts.elected_status)
                self.assertEqual(ledger.income_tax_due, D(income_tax))
                self.assertEqual(ledger.payroll.social_security, D('9300'))
                self.assertEqual(ledger.payroll.medicare, D('2175'))
                self.assertEqual(ledger.payroll.additional_medicare, D(0))
                self.assertEqual(ledger.payroll.california_sdi, D('1950'))
                self.assertEqual(ledger.payroll.total, D('13425'))
                self.assertEqual(ledger.cash_after_tax, D(net_wages))
                self.assertEqual(ledger.spending.total, D('115000'))
                self.assertEqual(ledger.cash_margin, D(margin))
                self.assertEqual(ledger.shortfall, D(shortfall))
                self.assertEqual(ledger.surplus, D(surplus))
                self.assertEqual(ledger.cash_covered, D(margin) >= 0)

    def test_wage_band_edges_include_payroll_and_exclude_additional_medicare(self) -> None:
        """Check the full quoted wage band for both household statuses."""
        for facts in (HOH, QSS):
            for wages, payroll in (('133000', '11903.50'), ('162194', '14516.363')):
                with self.subTest(status=facts.elected_status, wages=wages):
                    amounts = DependentWageCash(D(wages), D(wages), D(wages), D(wages), D(0), D(0))
                    ledger = fund_dependent_wages_2026(replace(facts, wages=D(wages)), amounts, SPENDING)
                    self.assertEqual(ledger.payroll.total, D(payroll))
                    self.assertEqual(ledger.payroll.additional_medicare, D(0))

    def test_zero_margin_and_exact_spending_boundary(self) -> None:
        """Keep a tiny shortfall distinct from a fully covered expense plan."""
        for amount, shortfall in (('111360.058', '0'), ('111360.059', '0.001')):
            with self.subTest(amount=amount):
                costs = replace(SPENDING, core_household=D(amount), dependent=D(0), health_premiums=D(0))
                ledger = fund_dependent_wages_2026(HOH, WAGES, costs)
                self.assertEqual(ledger.cash_covered, D(shortfall) == 0)
                self.assertEqual(ledger.shortfall, D(shortfall))
                self.assertEqual(ledger.surplus, D(0))

    def test_eligibility_home_cost_is_not_an_extra_cash_outflow(self) -> None:
        """Use home maintenance cost only for the eligibility test."""
        larger_eligible_home = replace(
            QSS, home=replace(QSS.home, home_cost=D('48000'), taxpayer_home_cost=D('48000')),
        )
        baseline = fund_dependent_wages_2026(QSS, WAGES, SPENDING)
        self.assertEqual(fund_dependent_wages_2026(larger_eligible_home, WAGES, SPENDING), baseline)

    def test_alternate_wage_bases_and_external_resources_fail_closed(self) -> None:
        """Do not infer gross wages, outside funding, or deductions from another fact."""
        for wages, reason in (
            *((replace(WAGES, **{name: D('149999.99')}), 'wage_bases') for name in (
                'gross_cash_wages', 'social_security_wages', 'medicare_wages', 'california_sdi_wages',
            )),
            (replace(WAGES, other_cash=D('.01')), 'other_cash'),
            (replace(WAGES, other_payroll_deductions=D('.01')), 'payroll_deductions'),
            (replace(WAGES, gross_cash_wages=True), 'cash_amount'),
            (replace(WAGES, other_cash=D('NaN')), 'cash_amount'),
            (replace(WAGES, other_payroll_deductions=D('-1')), 'cash_amount'),
        ):
            with self.subTest(reason=reason, change=wages):
                with self.assertRaises(UnsupportedDependentReturn) as error:
                    fund_dependent_wages_2026(HOH, wages, SPENDING)
                self.assertEqual(error.exception.reason, reason)

    def test_overlapping_spending_and_tax_items_fail_closed(self) -> None:
        """Require disjoint cash buckets and preserve the pricer's return guard."""
        for facts, costs, reason in (
            (HOH, replace(SPENDING, categories_disjoint=False), 'spending_overlap'),
            (HOH, replace(SPENDING, categories_disjoint=1), 'spending_overlap'),
            (HOH, replace(SPENDING, excludes_income_and_payroll_tax=False), 'spending_taxes'),
            (HOH, replace(SPENDING, health_premiums=D('-1')), 'cash_amount'),
            (HOH, replace(SPENDING, dependent=D('Infinity')), 'cash_amount'),
            (HOH, replace(SPENDING, core_household=D('1e1000000')), 'cash_amount'),
            (replace(HOH, marketplace_credit_or_advance=True), SPENDING, 'marketplace'),
            (replace(QSS, other_tax_items=('pension',)), SPENDING, 'other_tax_items'),
            (replace(QSS, unadjusted_standard_deduction=False), SPENDING, 'deduction'),
            (replace(HOH, wages=D('162194.01')), SPENDING, 'income_range'),
        ):
            with self.subTest(reason=reason):
                with self.assertRaises(UnsupportedDependentReturn) as error:
                    fund_dependent_wages_2026(facts, WAGES, costs)
                self.assertEqual(error.exception.reason, reason)


if __name__ == '__main__':
    unittest.main()
