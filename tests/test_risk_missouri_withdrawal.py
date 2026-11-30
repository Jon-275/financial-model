"""Witness ownership, private pension treatment and cash liability on one draw."""

from dataclasses import replace
from pathlib import Path
from unittest import TestCase

from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.missouri_withdrawal import price_missouri_private_withdrawal
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class MissouriPrivateWithdrawalTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the repository's federal-only 2026 tax assumptions."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as workbook:
            cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def owner(self, ordinary: float) -> MissouriIncomeByOwner:
        """Supply an owner's ordinary income before any proposed withdrawal."""
        return MissouriIncomeByOwner(
            age=62, federal_ordinary_before_social_security=ordinary,
            federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0,
        )

    def test_single_draw_is_taxable_private_pension_with_once_only_payroll(self) -> None:
        """Include the actual draw in AGI before the private pension phaseout."""
        inputs = TaxInputs(22_000, payroll_tax=500)
        before = self.owner(22_000)
        quote = price_missouri_private_withdrawal(
            2026, 'Single', self.tables, inputs, (before,), account_owner=1,
            traditional_available=4_000.007, traditional_draw=4_000,
        )
        self.assertEqual(quote.federal.agi, 26_000)
        self.assertEqual(quote.owners[0].qualified_private_pension, 4_000)
        self.assertEqual(before.qualified_private_pension, 0)
        self.assertAlmostEqual(quote.traditional_remaining, .007)
        self.assertAlmostEqual(quote.federal.total_tax, 1_490)
        self.assertAlmostEqual(quote.eligible_federal_income_tax, 990)
        self.assertEqual(quote.missouri.private_pension_subtraction, 3_000)
        self.assertAlmostEqual(quote.missouri.federal_tax_deduction, 247.5)
        self.assertAlmostEqual(quote.missouri.owner_taxable_income[0], 6_652.5)
        self.assertAlmostEqual(quote.missouri.total_tax, 145.1175)
        self.assertAlmostEqual(quote.tax_due, 1_635.1175)

    def test_joint_owner_changes_state_bracket_with_same_federal_income(self) -> None:
        """Price each owner's state bracket after attributing the same household draw."""
        owners = self.owner(30_000), self.owner(6_000)
        input_facts = (2026, 'MFJ', self.tables, TaxInputs(36_000), owners)
        primary = price_missouri_private_withdrawal(
            *input_facts, account_owner=1, traditional_available=8_000, traditional_draw=8_000,
        )
        spouse = price_missouri_private_withdrawal(
            *input_facts, account_owner=2, traditional_available=8_000, traditional_draw=8_000,
        )
        self.assertEqual(primary.federal, spouse.federal)
        self.assertEqual(primary.federal.agi, 44_000)
        self.assertAlmostEqual(primary.eligible_federal_income_tax, 1_180)
        self.assertEqual(tuple(owner.federal_agi for owner in primary.owners), (38_000, 6_000))
        self.assertEqual(tuple(owner.federal_agi for owner in spouse.owners), (30_000, 14_000))
        self.assertEqual(tuple(owner.qualified_private_pension for owner in primary.owners), (8_000, 0))
        self.assertEqual(tuple(owner.qualified_private_pension for owner in spouse.owners), (0, 8_000))
        for quote, expected_tax in ((primary, 289.7941), (spouse, 242.976)):
            self.assertEqual(quote.traditional_remaining, 0)
            self.assertEqual(quote.missouri.private_pension_subtraction, 0)
            self.assertAlmostEqual(sum(quote.missouri.owner_taxable_income), 11_505)
            self.assertAlmostEqual(quote.missouri.total_tax, expected_tax)

    def test_signed_realized_capital_income_reconciles_with_the_draw(self) -> None:
        """Carry a household capital gain or loss through both income calculations."""
        inputs = TaxInputs(22_000)
        scope = dict(account_owner=1, traditional_available=4_000, traditional_draw=4_000)
        for amount in (1_000, -1_000):
            with self.subTest(amount=amount):
                owner = replace(self.owner(22_000), federal_net_capital_gain=amount)
                quote = price_missouri_private_withdrawal(
                    2026, 'Single', self.tables, inputs, (owner,), realized_gain=amount, **scope,
                )
                self.assertEqual(quote.federal.agi, 26_000 + amount)
                self.assertEqual(quote.owners[0].federal_net_capital_gain, amount)
                self.assertEqual(quote.missouri.capital_gain_subtraction, max(0, amount))
                with self.assertRaisesRegex(ValueError, 'capital income'):
                    price_missouri_private_withdrawal(2026, 'Single', self.tables, inputs, (owner,), **scope)

    def test_starting_private_pension_is_valid_before_adding_a_draw(self) -> None:
        """Keep a positive withdrawal from concealing an invalid opening fact."""
        for invalid in (-100, True, float('nan')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'opening private pension'):
                owner = replace(self.owner(22_000), qualified_private_pension=invalid)
                price_missouri_private_withdrawal(
                    2026, 'Single', self.tables, TaxInputs(22_000), (owner,),
                    account_owner=1, traditional_available=4_000, traditional_draw=4_000,
                )

    def test_scope_and_pre_draw_income_fail_closed(self) -> None:
        """Reject a wrong owner, inaccessible cash or already counted withdrawal."""
        inputs = TaxInputs(22_000)
        owner = self.owner(22_000)
        scope = dict(account_owner=1, traditional_available=4_000, traditional_draw=4_000)
        for changes in (
            {'account_owner': 2}, {'account_owner': True}, {'account_owner': 1.0},
            {'traditional_available': 3_999.99}, {'traditional_available': float('inf')},
            {'traditional_draw': -.01}, {'traditional_draw': float('nan')}, {'traditional_draw': True},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                price_missouri_private_withdrawal(2026, 'Single', self.tables, inputs, (owner,), **(scope | changes))
        with self.assertRaisesRegex(ValueError, 'ordinary income'):
            price_missouri_private_withdrawal(
                2026, 'Single', self.tables, inputs,
                (replace(owner, federal_ordinary_before_social_security=26_000),), **scope,
            )
        with self.assertRaisesRegex(ValueError, '2026'):
            price_missouri_private_withdrawal(2027, 'Single', self.tables, inputs, (owner,), **scope)

    def test_zero_draw_preserves_the_owner_pension_already_in_income(self) -> None:
        """Keep prior pension classification and the full accessible balance."""
        owner = replace(self.owner(24_000), qualified_private_pension=5_000)
        quote = price_missouri_private_withdrawal(
            2026, 'Single', self.tables, TaxInputs(24_000), (owner,),
            account_owner=1, traditional_available=2_000.003, traditional_draw=0,
        )
        self.assertEqual(quote.owners[0].qualified_private_pension, 5_000)
        self.assertEqual(quote.missouri.private_pension_subtraction, 5_000)
        self.assertEqual(quote.traditional_remaining, 2_000.003)
