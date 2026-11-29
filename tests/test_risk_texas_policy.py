"""Check Texas planning estimates independently of the workbook picker."""

from dataclasses import replace
from pathlib import Path
import unittest

from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import (
    FLORIDA_POLICY, TEXAS_POLICY, resolve_engine_state_policy, resolve_multi_state_policy, resolve_state_policy,
)
from xlsx_read import Workbook


class TexasPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Price fictional cases using the current federal planning tables."""
        source = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(source) as book:
            cls.cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.cells['B219'] = 1
        cls.texas = TaxTables.from_cells(cls.cells, state_policy=TEXAS_POLICY)
        cls.florida = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def test_texas_is_distinct_and_old_workbooks_do_not_admit_it(self) -> None:
        """Require the exact engine policy while keeping prior workbook formats closed."""
        self.assertIs(resolve_engine_state_policy('TX', 'tx-individual-v1'), TEXAS_POLICY)
        self.assertNotEqual(TEXAS_POLICY.version, FLORIDA_POLICY.version)
        for resolver in (resolve_state_policy, resolve_multi_state_policy):
            with self.subTest(resolver=resolver.__name__), self.assertRaisesRegex(ValueError, 'jurisdiction'):
                resolver('TX', 'tx-individual-v1')
        for state, version in (('tx', 'tx-individual-v1'), ('TX ', 'tx-individual-v1'), ('TX', 'fl-individual-v1')):
            with self.subTest(state=state, version=version), self.assertRaises(ValueError):
                resolve_engine_state_policy(state, version)
        with self.assertRaisesRegex(ValueError, 'does not match its version'):
            TaxTables.from_cells(self.cells, state_policy=replace(TEXAS_POLICY, published_income_year=2026))

    def test_texas_keeps_federal_wage_tax_and_payroll_for_both_profiles(self) -> None:
        """The state calculation contributes zero to each matched federal case."""
        for year, status, federal, payroll in (
            (2026, 'Single', 18_734, 9_562.50), (2027, 'Single', 18_389.50, 9_562.50),
            (2026, 'MFJ', None, 9_562.50), (2027, 'MFJ', None, 9_562.50),
        ):
            with self.subTest(year=year, status=status):
                policy = self.texas.for_year(year, 0, 1, status, 60, 60)
                equivalent = self.florida.for_year(year, 0, 1, status, 60, 60)
                self.assertEqual(policy.payroll_taxes(125_000, 0), (payroll, 0))
                income = TaxInputs(125_000, payroll_tax=payroll, sdi=1_625, opening_ca_loss=12_000)
                result = policy.evaluate(income, 0, 0, 0)
                self.assertEqual(result, equivalent.evaluate(income, 0, 0, 0))
                if federal is not None:
                    self.assertAlmostEqual(result.federal_ordinary, federal, places=2)
                self.assertAlmostEqual(result.total_tax, result.federal_ordinary + payroll, places=2)
                self.assertEqual((result.california_tax, result.ca_loss), (0, 0))
                self.assertEqual(income.opening_ca_loss, 12_000)

    def test_funding_uses_federal_tax_without_a_state_draw(self) -> None:
        """Compare the complete draw decision for the same retirement spending in Texas and Florida."""
        funding = FundingInputs(
            cash_income=0, required_spending=60_000, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=100_000, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=100_000, basis_ratio=0, requested_conversion=0,
            order=2, conversion_allowed=False,
        )
        income = TaxInputs(0, opening_ca_loss=12_000)
        texas = self.texas.for_year(2027, 0, 1, 'Single', 63, 0)
        florida = self.florida.for_year(2027, 0, 1, 'Single', 63, 0)
        result = solve_funding(texas, income, funding)
        self.assertEqual(result, solve_funding(florida, income, funding))
        self.assertEqual(result.status, 'Funded')
        self.assertGreater(result.tax.federal_ordinary, 0)
        self.assertEqual(result.tax.california_tax, 0)


if __name__ == '__main__':
    unittest.main()
