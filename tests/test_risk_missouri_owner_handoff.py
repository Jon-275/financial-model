"""Verify owner-level Missouri facts reconcile to the federal funding candidate."""

from dataclasses import replace
from pathlib import Path
import unittest

from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner, price_missouri_owner_income
from risk_engine.missouri_tax import estimate_missouri_tax
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class MissouriOwnerHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build a fictional asymmetric 2026 Joint case using the workbook tax tables."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as workbook:
            cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        cls.income = TaxInputs(60_000, qualified_dividends=1000, investment_interest=150, social_security=30_000)
        cls.primary = MissouriIncomeByOwner(
            age=67, federal_ordinary_before_social_security=46_100, federal_qualified_dividends=800,
            federal_net_capital_gain=2200, gross_social_security=20_000,
        )
        cls.spouse = MissouriIncomeByOwner(
            age=59, federal_ordinary_before_social_security=18_050, federal_qualified_dividends=200,
            federal_net_capital_gain=-700, gross_social_security=10_000,
        )

    def test_joint_income_allocates_taxable_social_security_by_benefit_share(self) -> None:
        """Preserve source ownership, the signed net capital line and total federal AGI."""
        federal, (primary, spouse) = price_missouri_owner_income(
            2026, 'MFJ', self.tables, self.income, (self.primary, self.spouse), traditional_draw=4000, realized_gain=1500,
        )
        self.assertAlmostEqual(primary.federal_taxable_social_security, federal.taxable_ss * (2 / 3))
        self.assertAlmostEqual(spouse.federal_taxable_social_security, federal.taxable_ss / 3)
        self.assertAlmostEqual(primary.federal_agi, 49_100 + primary.federal_taxable_social_security)
        self.assertAlmostEqual(spouse.federal_agi, 17_550 + spouse.federal_taxable_social_security)
        self.assertAlmostEqual(sum(owner.federal_agi for owner in (primary, spouse)), federal.agi)
        quote = estimate_missouri_tax(2026, 'MFJ', primary, federal.federal_ordinary + federal.federal_gains + federal.amt, spouse)
        self.assertEqual(quote.capital_gain_subtraction, 1500)
        self.assertEqual(quote.social_security_subtraction, primary.federal_taxable_social_security)
        self.assertGreater(quote.owner_tax[0], quote.owner_tax[1])

    def test_same_household_totals_can_have_different_state_tax(self) -> None:
        """Pass actual income across owners without repurposing a cash or wage percentage."""
        amounts = self.primary, self.spouse
        moved = (replace(self.primary, federal_ordinary_before_social_security=64_150),
                 replace(self.spouse, federal_ordinary_before_social_security=0))
        federal, (first, second) = price_missouri_owner_income(
            2026, 'MFJ', self.tables, self.income, amounts, traditional_draw=4000, realized_gain=1500,
        )
        updated, (moved_first, moved_second) = price_missouri_owner_income(
            2026, 'MFJ', self.tables, self.income, moved, traditional_draw=4000, realized_gain=1500,
        )
        self.assertEqual(federal, updated)
        deduction = federal.federal_ordinary + federal.federal_gains + federal.amt
        original = estimate_missouri_tax(2026, 'MFJ', first, deduction, second)
        shifted = estimate_missouri_tax(2026, 'MFJ', moved_first, deduction, moved_second)
        self.assertEqual(sum(original.owner_taxable_income), sum(shifted.owner_taxable_income))
        self.assertNotAlmostEqual(original.total_tax, shifted.total_tax)

    def test_single_allocation_accepts_signed_federal_loss(self) -> None:
        """Keep the ordinary deduction and signed capital line when there is one owner."""
        source = TaxInputs(40_000, opening_federal_loss=4000)
        federal, (owner,) = price_missouri_owner_income(
            2026, 'Single', self.tables, source, (MissouriIncomeByOwner(
                age=40, federal_ordinary_before_social_security=40_000, federal_qualified_dividends=0,
                federal_net_capital_gain=-3000, gross_social_security=0,
            ),), realized_gain=500,
        )
        self.assertEqual(owner.federal_net_capital_gain, -3000)
        self.assertEqual(owner.federal_agi, 37_000)
        self.assertEqual(estimate_missouri_tax(2026, 'Single', owner, federal.federal_ordinary).capital_gain_subtraction, 0)

    def test_blindness_uses_dated_federal_and_missouri_deductions(self) -> None:
        """Apply blindness for each filer as well as the Joint senior increase."""
        blind_primary = MissouriIncomeByOwner(
            age=55, federal_ordinary_before_social_security=50_000,
            federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0, blind=True,
        )
        cases = (
            ('Single', (blind_primary,), 50_000, 18_150, 3_574, 893.50, 1_274.4635),
            ('MFJ', (replace(blind_primary, age=67, federal_ordinary_before_social_security=55_000),
                     replace(blind_primary, age=61, federal_ordinary_before_social_security=35_000)),
             90_000, 37_150, 5_846, 876.90, 2_081.7517),
        )
        for filing, facts, ordinary, deduction, federal_tax, state_deduction, state_tax in cases:
            with self.subTest(filing=filing):
                federal, owners = price_missouri_owner_income(2026, filing, self.tables, TaxInputs(ordinary), facts)
                self.assertEqual(federal.ordinary_taxable, ordinary - deduction)
                self.assertAlmostEqual(federal.total_tax, federal_tax)
                primary, *other = owners
                quote = estimate_missouri_tax(2026, filing, primary, federal.total_tax, *other)
                self.assertEqual(quote.standard_deduction, deduction)
                self.assertAlmostEqual(quote.federal_tax_deduction, state_deduction)
                self.assertAlmostEqual(quote.total_tax, state_tax)

    def test_federal_blind_increment_comes_from_the_candidate_tables(self) -> None:
        """Use the selected federal input while preserving the independent Missouri allowance."""
        tables = TaxTables.from_cells({**self.tables._cells, 'B172': 2_200}, state_policy=FLORIDA_POLICY)
        facts = MissouriIncomeByOwner(
            age=55, federal_ordinary_before_social_security=50_000,
            federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0, blind=True,
        )
        federal, (owner,) = price_missouri_owner_income(2026, 'Single', tables, TaxInputs(50_000), (facts,))
        self.assertEqual(federal.ordinary_taxable, 31_700)
        quote = estimate_missouri_tax(2026, 'Single', owner, federal.total_tax)
        self.assertEqual(quote.standard_deduction, 18_150)
        self.assertEqual(quote.federal_tax_deduction, 889.)

    def test_partial_or_stale_owner_facts_are_rejected(self) -> None:
        """Reject any classifications that no longer represent the quoted draw."""
        for label, changed in (
            ('ordinary', {'federal_ordinary_before_social_security': 46_101}),
            ('dividends', {'federal_qualified_dividends': 801}),
            ('capital', {'federal_net_capital_gain': 2201}),
            ('Social Security', {'gross_social_security': 20_001}),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                price_missouri_owner_income(2026, 'MFJ', self.tables, self.income,
                                            (replace(self.primary, **changed), self.spouse),
                                            traditional_draw=4000, realized_gain=1500)
        with self.assertRaisesRegex(ValueError, '2'):
            price_missouri_owner_income(2026, 'MFJ', self.tables, self.income, (self.primary,))
        with self.assertRaisesRegex(ValueError, '2026'):
            price_missouri_owner_income(2027, 'MFJ', self.tables, self.income, (self.primary, self.spouse))

    def test_stale_tax_exempt_interest_cannot_reuse_old_taxable_benefits(self) -> None:
        """Match the federal result to the declared interest and gross benefits."""
        source = TaxInputs(30_000, social_security=20_000)
        updated = replace(source, tax_exempt_interest=20_000)
        owner = MissouriIncomeByOwner(
            age=67, federal_ordinary_before_social_security=15_000, federal_qualified_dividends=0,
            federal_net_capital_gain=0, gross_social_security=10_000,
        )
        spouse = replace(owner, age=61)
        earlier, _ = price_missouri_owner_income(2026, 'MFJ', self.tables, source, (owner, spouse))
        federal, (first, second) = price_missouri_owner_income(2026, 'MFJ', self.tables, updated, (owner, spouse))
        single, _ = price_missouri_owner_income(
            2026, 'Single', self.tables, source,
            (replace(owner, federal_ordinary_before_social_security=30_000, gross_social_security=20_000),),
        )
        self.assertEqual(earlier.taxable_ss, 4000)
        self.assertEqual(single.taxable_ss, 9600)
        deduction = federal.federal_ordinary + federal.federal_gains + federal.amt
        self.assertEqual(first.federal_taxable_social_security, 8500)
        self.assertEqual(second.federal_taxable_social_security, 8500)
        self.assertEqual(estimate_missouri_tax(2026, 'MFJ', first, deduction, second).social_security_subtraction, 8500)
        birthday = replace(second, age=62)
        self.assertEqual(estimate_missouri_tax(2026, 'MFJ', first, deduction, birthday).social_security_subtraction, 17_000)


if __name__ == '__main__':
    unittest.main()
