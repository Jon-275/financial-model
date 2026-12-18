"""Reconcile the opt-in Florida policy against independent cash and tax examples."""

from dataclasses import replace
import unittest

from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, MULTI_STATE_NATIVE_CONTEXT, MULTI_STATE_NATIVE_SCHEMA,
    MULTI_STATE_WORKBOOK_SCHEMA, resolve_multi_state_policy, resolve_state_policy,
)
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


class FloridaPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the workbook's numeric inputs with hand-calculated expected amounts."""
        path = fresh_risk_workbook()
        with Workbook(path) as workbook:
            cls.cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.cells['B219'] = 1
        cls.ca = TaxTables.from_cells(cls.cells, state_policy=CALIFORNIA_POLICY)
        cls.fl = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def test_canonical_resolution_is_only_available_in_the_new_schema(self) -> None:
        """Resolve Florida explicitly while the legacy resolver stays California only."""
        self.assertEqual((MULTI_STATE_WORKBOOK_SCHEMA, MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_NATIVE_CONTEXT),
                         ('workbook-state-policy-v2', 'retirement-risk-native-v4', 'native-risk-v4|'))
        self.assertIs(resolve_multi_state_policy('FL', 'fl-individual-v1'), FLORIDA_POLICY)
        self.assertIs(resolve_multi_state_policy('CA', 'ca-individual-v2'), CALIFORNIA_POLICY)
        self.assertIsNone(FLORIDA_POLICY.published_income_year)
        self.assertIsNone(FLORIDA_POLICY.published_sdi_year)
        with self.assertRaisesRegex(ValueError, 'Unsupported state tax jurisdiction'):
            resolve_state_policy('FL', 'fl-individual-v1')
        for code, version in (('fl', 'fl-individual-v1'), ('FL ', 'fl-individual-v1'),
                              ('FL', 'ca-individual-v2'), ('CA', 'fl-individual-v1'), ('FL', None), (True, 1)):
            with self.subTest(code=code, version=version), self.assertRaises(ValueError):
                resolve_multi_state_policy(code, version)
        with self.assertRaisesRegex(ValueError, 'State tax policy metadata'):
            TaxTables.from_cells(self.cells, state_policy=replace(FLORIDA_POLICY, published_income_year=2026))

    def test_single_wages_keep_federal_tax_and_exclude_state_charges(self) -> None:
        """Match federal tax and payroll when pricing the same W-2 wages in both states."""
        # IRS Rev. Proc. 2025-32 and 2026-35, standard deduction and ordinary
        # Single tax. Florida DOR confirms the two state items are zero.
        for year, federal, florida_total, california_sdi in (
            (2026, 18734, 28296.50, 1625),
            (2027, 18389.50, 27952, 1750),
        ):
            with self.subTest(year=year):
                california = self.ca.for_year(year, 0, 1, 'Single', 60, 0)
                florida = self.fl.for_year(year, 0, 1, 'Single', 60, 0)
                wages = 125000
                self.assertEqual(florida.payroll_taxes(wages, 0), (9562.50, 0))
                self.assertEqual(california.payroll_taxes(wages, 0), (9562.50, california_sdi))
                # A California charge supplied by the caller must not enter a Florida quote.
                income = TaxInputs(wages, payroll_tax=9562.50, sdi=california_sdi)
                actual = florida.evaluate(income, 0, 0, 0)
                self.assertAlmostEqual(actual.federal_ordinary, federal, places=2)
                self.assertAlmostEqual(actual.total_tax, florida_total, places=2)
                self.assertEqual(actual.california_tax, 0)
                self.assertEqual(florida.cash_tax(income, 0, 0, 0), (actual.total_tax, actual.aca_magi))
                self.assertAlmostEqual(california.evaluate(income, 0, 0, 0).california_tax, 7235.859, places=2)

    def test_two_earners_keep_each_social_security_wage_cap(self) -> None:
        """Verify federal payroll uses each earner's cap and the joint Medicare threshold."""
        for year, federal_payroll, california_sdi in ((2026, 18099, 3900), (2027, 18582.60, 4200)):
            with self.subTest(year=year):
                california = self.ca.for_year(year, 0, 1, 'MFJ', 59, 60)
                florida = self.fl.for_year(year, 0, 1, 'MFJ', 59, 60)
                fl_payroll, state_charge = florida.payroll_taxes(270000, 30000)
                self.assertAlmostEqual(fl_payroll, federal_payroll, places=2)
                self.assertEqual(state_charge, 0)
                self.assertEqual(california.payroll_taxes(270000, 30000), (fl_payroll, california_sdi))

    def test_retirement_distribution_does_not_require_california_tables(self) -> None:
        """Price a Florida-only year from federal cells after removing unused state rates."""
        california_cells = {
            'B42', 'B43', 'B44', 'B45', 'B46', 'B178', 'B179', 'B192', 'B193', 'B194', 'B195',
            'B241', 'B242', 'B243', 'B244', 'B251',
        }
        california_cells.update(f'{column}{row}' for column in 'CDE'
                                for row in (*range(30, 39), *range(160, 169)))
        florida = TaxTables.from_cells(
            {key: value for key, value in self.cells.items() if key not in california_cells},
            state_policy=FLORIDA_POLICY,
        )
        for year, federal_tax in ((2026, 13170), (2027, 12889.50)):
            with self.subTest(year=year):
                tax = florida.for_year(year, 0, 1, 'Single', 63, 0)
                self.assertEqual(tax.payroll_taxes(0, 0), (0, 0))
                result = tax.evaluate(TaxInputs(0), 100000, 0, 0)
                self.assertAlmostEqual(result.federal_ordinary, federal_tax, places=2)
                self.assertAlmostEqual(result.total_tax, federal_tax, places=2)
                self.assertEqual(result.california_tax, 0)

    def test_switching_to_florida_leaves_opening_california_losses_dormant(self) -> None:
        """Carry federal losses forward and preserve the caller's California assumptions."""
        income = TaxInputs(0, opening_ca_loss=12000)
        california = self.ca.for_year(2027, 0, 1, 'Single', 60, 0)
        florida = self.fl.for_year(2027, 0, 1, 'Single', 60, 0)
        before = california.evaluate(income, 0, 0, -6000)
        after = florida.evaluate(income, 0, 0, -6000)
        self.assertEqual(before.ca_loss, 18000)
        self.assertEqual(before.federal_loss, 6000)
        self.assertEqual(after.federal_loss, 6000)
        self.assertEqual((after.ca_loss, after.ca_capital_income, after.california_agi,
                          after.california_taxable, after.california_exemption_credit, after.california_tax),
                         (0, 0, 0, 0, 0, 0))
        self.assertEqual(income.opening_ca_loss, 12000)
        self.assertEqual(california.evaluate(income, 0, 0, -6000), before)

    def test_fixed_transaction_preserves_hsa_federal_income_and_aca(self) -> None:
        """Keep matched federal MAGI and projected premium credits under a state switch."""
        income = TaxInputs(25000, tax_exempt_interest=1000, hsa_contribution=1800)
        california = self.ca.for_year(2027, 0, 1, 'Single', 60, 0)
        florida = self.fl.for_year(2027, 0, 1, 'Single', 60, 0)
        ca = california.evaluate(income, 0, 0, -6000)
        fl = florida.evaluate(income, 0, 0, -6000)
        self.assertEqual((ca.agi, fl.agi, ca.aca_magi, fl.aca_magi), (22000, 22000, 23000, 23000))
        self.assertEqual((ca.california_agi, fl.california_agi), (23800, 0))
        self.assertEqual((ca.federal_ordinary, fl.federal_ordinary), (540, 540))
        for tax in (california, florida):
            self.assertAlmostEqual(tax.premium_credit(23000, 9000, 8000, 20000), 7505.50, places=2)

    def test_each_funding_quote_uses_the_selected_state(self) -> None:
        """A Florida year needs no extra draw to cover California tax."""
        cash = FundingInputs(
            cash_income=0, required_spending=20000, hsa_paid=0, opening_tax_payable=0,
            taxable_available=21000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=0, requested_conversion=0, order=1,
            conversion_allowed=False,
        )
        california = self.ca.for_year(2027, 0, 1, 'Single', 60, 0)
        florida = self.fl.for_year(2027, 0, 1, 'Single', 60, 0)
        ca = solve_funding(california, TaxInputs(0), cash)
        fl = solve_funding(florida, TaxInputs(0), cash)
        self.assertEqual((ca.status, fl.status), ('Funded', 'Funded'))
        self.assertEqual(fl.taxable_draw, 20000)
        self.assertEqual((fl.tax.total_tax, fl.margin), (0, 0))
        # Workbook continuous California calculation: d - (0.02d - 390.56) = $20,000 at d = 20,009.63;
        # the first legal request is the next whole dollar (P-5), which keeps the 0.36 left over.
        self.assertEqual(ca.taxable_draw, 20010)
        self.assertAlmostEqual(ca.tax.california_tax, .02 * 20010 - 390.56, places=2)
        self.assertAlmostEqual(ca.margin, 20010 - 20000 - ca.tax.california_tax, places=9)


if __name__ == '__main__':
    unittest.main()
