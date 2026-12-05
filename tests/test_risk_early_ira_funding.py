"""Reconcile optional taxable IRA cash against discrete and continuous funding."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.early_ira_access import traditional_ira_access
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.tax import TaxInputs
from test_risk_tax_funding import joint_2027


class EarlyIraFundingTests(TestCase):
    def setUp(self) -> None:
        """Give the fictional owner a fully taxable IRA and no other savings."""
        self.cash = FundingInputs(
            cash_income=0, required_spending=60000, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=1000000, basis_ratio=0, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        self.tax = replace(joint_2027(), _california=None, _sdi_rate=None, state_code='TX')
        self.income = TaxInputs(0)
        self.boundary = date(2041, 7, 1)

    def test_penalty_enters_the_search_and_the_final_tax(self) -> None:
        """At 45, settled IRA cash must cover spending, ordinary tax, and the additional tax."""
        elected = traditional_ira_access(
            Decimal('1000000'), date(2027, 1, 1), self.boundary, 'TX', elect_early_cash=True,
        )
        quote = solve_funding(self.tax, self.income, replace(self.cash, early_ira=elected))
        expected_draw = (60000 - 33200 * .12 - 25600 * .02) / .78
        self.assertAlmostEqual(quote.traditional_draw, expected_draw, places=6)
        self.assertAlmostEqual(quote.tax.federal_early_distribution_tax, expected_draw * .10)
        self.assertEqual(quote.tax.state_early_distribution_tax, 0)
        self.assertAlmostEqual(quote.tax.total_tax, expected_draw - self.cash.required_spending, places=6)
        self.assertEqual(quote.status, 'Funded')
        self.assertAlmostEqual(quote.tax.agi, expected_draw)
        self.assertAlmostEqual(quote.tax.aca_magi, expected_draw)

    def test_before_and_on_the_boundary(self) -> None:
        """Show ineligible funds before the boundary and unrestricted eligible funds on it."""
        limit = date(2027, 7, 1)
        before = traditional_ira_access(Decimal('1000000'), date(2027, 6, 30), limit, 'TX', elect_early_cash=False)
        self.assertEqual(solve_funding(self.tax, self.income, replace(self.cash, early_ira=before)).margin, -60000)
        on_date = traditional_ira_access(Decimal('1000000'), limit, limit, 'TX', elect_early_cash=False)
        quote = solve_funding(self.tax, self.income, replace(self.cash, early_ira=on_date))
        self.assertEqual(quote.status, 'Funded')
        self.assertEqual(quote.tax.federal_early_distribution_tax, 0)

    def test_california_ticket_is_priced_with_both_taxes(self) -> None:
        """The CA search checks the preceding legal cent under the same terms."""
        policy = CaliforniaExemptionPolicy(2026, 'MFJ', 2)
        california = replace(joint_2027(), tax_year=2026, state_code='CA', california_exemption=policy)
        access = traditional_ira_access(
            Decimal('1000000'), date(2026, 1, 1), self.boundary, 'CA', elect_early_cash=True,
        )
        quote = solve_funding(california, self.income, replace(self.cash, early_ira=access))
        self.assertEqual(quote.status, 'Funded')
        self.assertAlmostEqual(quote.tax.state_early_distribution_tax, quote.traditional_draw * .025)
        self.assertGreaterEqual(quote.margin, 0)
        preceding = quote.traditional_draw - .01
        previous_tax = california.evaluate(self.income, preceding, 0, 0)
        self.assertLess(preceding - self.cash.required_spending - previous_tax.total_tax - preceding * .125, 0)

    def test_wrong_return_balance_and_mandatory_distribution_fail_closed(self) -> None:
        """Prevent using a different account or charging a scheduled exception as discretionary cash."""
        elected = traditional_ira_access(
            Decimal('1000000'), date(2027, 1, 1), self.boundary, 'TX', elect_early_cash=True,
        )
        for tax, cash in (
            (replace(self.tax, tax_year=2028), self.cash),
            (replace(self.tax, state_code='FL'), self.cash),
            (self.tax, replace(self.cash, opening_traditional=500000)),
            (self.tax, replace(self.cash, mandatory=100)),
        ):
            with self.subTest(year=tax.tax_year, state=tax.state_code, cash=cash):
                with self.assertRaises(ValueError):
                    solve_funding(tax, self.income, replace(cash, early_ira=elected))
