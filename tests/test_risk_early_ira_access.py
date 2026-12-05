"""Check the opt-in taxable traditional IRA access and additional tax contract."""

from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase

from risk_engine.early_ira_access import traditional_ira_access


class EarlyIraAccessTests(TestCase):
    def setUp(self) -> None:
        """Use the owner's confirmed age-59½ date in each fictional case."""
        self.limit = date(2027, 8, 31)
        self.balance = Decimal('1000000.00')

    def test_discretionary_cash_requires_an_election_before_the_boundary(self) -> None:
        """Show a real access limit even when the account has assets."""
        before = traditional_ira_access(self.balance, date(2027, 8, 30), self.limit, 'TX', elect_early_cash=False)
        self.assertEqual(before.available_cash, 0)
        with self.assertRaisesRegex(ValueError, 'available'):
            before.additional_tax(Decimal('1'))

    def test_federal_and_california_taxes_are_separate(self) -> None:
        """Price the actual taxable IRA draw at each applicable rate."""
        for state, expected in (('CA', Decimal('1250')), ('FL', Decimal('0')), ('TX', Decimal('0'))):
            with self.subTest(state=state):
                access = traditional_ira_access(self.balance, date(2027, 8, 30), self.limit, state, elect_early_cash=True)
                self.assertEqual(access.available_cash, self.balance)
                self.assertEqual(access.additional_tax(Decimal('50000')), (Decimal('5000'), expected))

    def test_the_exact_boundary_ends_the_early_tax(self) -> None:
        """Use the supplied date without rounding to an annual age."""
        for distribution in (self.limit, date(2027, 9, 1)):
            for election in (False, True):
                with self.subTest(distribution=distribution, election=election):
                    access = traditional_ira_access(self.balance, distribution, self.limit, 'CA', elect_early_cash=election)
                    self.assertEqual(access.available_cash, self.balance)
                    self.assertEqual(access.additional_tax(self.balance), (Decimal('0'), Decimal('0')))

    def test_unreviewed_treatment_and_invalid_money_are_rejected(self) -> None:
        """Require a supported state and explicit calendar dates and amounts."""
        with self.assertRaisesRegex(ValueError, 'state'):
            traditional_ira_access(self.balance, date(2027, 8, 30), self.limit, 'MO', elect_early_cash=True)
        with self.assertRaisesRegex(ValueError, 'dates'):
            traditional_ira_access(self.balance, datetime(2027, 8, 30), self.limit, 'TX', elect_early_cash=True)
        with self.assertRaisesRegex(ValueError, 'balance'):
            traditional_ira_access(Decimal('NaN'), date(2027, 8, 30), self.limit, 'TX', elect_early_cash=True)
        access = traditional_ira_access(self.balance, date(2027, 8, 30), self.limit, 'TX', elect_early_cash=True)
        with self.assertRaisesRegex(ValueError, 'available'):
            access.additional_tax(self.balance + 1)
