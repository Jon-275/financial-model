"""Reconcile the Kansas candidate with independent taxes and funding arithmetic."""

from dataclasses import replace
import unittest

from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.tax import KansasTaxInputs, TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY, KANSAS_CANDIDATE_POLICY, resolve_engine_state_policy, resolve_multi_state_policy
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


WAGES = KansasTaxInputs(
    ordinary_income=50000,
    full_year_kansas_resident=True,
    standard_deduction=True,
    matches_federal_capital_basis=True,
    unsupported_items=(),
    federal_taxable_kansas_exempt_retirement=0,
    federal_taxable_us_obligation_interest=0,
    federal_exempt_non_kansas_municipal_interest=0,
    federal_excluded_kpers_contributions=0,
)


class KansasCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the existing 2027 federal tables from the fictional workbook."""
        path = fresh_risk_workbook()
        with Workbook(path) as workbook:
            cls.cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.kansas = TaxTables.from_cells(cls.cells, state_policy=KANSAS_CANDIDATE_POLICY)
        cls.florida = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def test_single_wages_add_state_income_tax_once(self) -> None:
        year_tax = self.kansas.for_year(2027, .02, 1.02, 'Single', 45, 0)
        payroll, employee_state_charge = year_tax.payroll_taxes(50000, 0)
        self.assertEqual((payroll, employee_state_charge), (3825, 0))
        wages = replace(WAGES, payroll_tax=payroll)
        state = year_tax.evaluate(wages, 0, 0, 0)
        florida = self.florida.for_year(2027, .02, 1.02, 'Single', 45, 0)
        federal = florida.evaluate(TaxInputs(50000, payroll_tax=payroll), 0, 0, 0)
        self.assertAlmostEqual(state.federal_ordinary, 3752)
        self.assertAlmostEqual(state.state_income_tax, 1990.313)
        self.assertAlmostEqual(state.total_tax, federal.total_tax + 1990.313)
        self.assertEqual(state.california_tax, 0)
        self.assertIsNotNone(state.kansas)
        self.assertIsNone(federal.kansas)
        self.assertEqual(state.aca_magi, federal.aca_magi)
        self.assertEqual(year_tax.cash_tax(wages, 0, 0, 0), (state.total_tax, state.aca_magi))

    def test_joint_candidate_quotes_taxable_social_security_and_state_adjustments(self) -> None:
        year_tax = self.kansas.for_year(2027, 0, 1, 'MFJ', 67, 64)
        income = replace(
            WAGES, qualified_dividends=500, investment_interest=1500,
            tax_exempt_interest=2000, social_security=20000, opening_federal_loss=1000,
            federal_taxable_kansas_exempt_retirement=4000, federal_taxable_us_obligation_interest=1200,
            federal_exempt_non_kansas_municipal_interest=2000, federal_excluded_kpers_contributions=500,
        )
        result = year_tax.evaluate(income, 10000, 4000, 3000)
        self.assertEqual(result.agi, 85000)
        self.assertEqual(result.taxable_ss, 17000)
        self.assertEqual(result.federal_capital_income, 2000)
        self.assertEqual(result.aca_magi, 90000)
        self.assertIsNotNone(result.kansas)
        assert result.kansas is not None
        self.assertEqual(result.kansas.kansas_agi, 65300)
        self.assertEqual(result.kansas.standard_deduction, 8940)
        self.assertEqual(result.kansas.taxable_income, 38040)
        self.assertAlmostEqual(result.state_income_tax, 1978.08)
        self.assertEqual(year_tax.cash_tax(income, 10000, 4000, 3000), (result.total_tax, result.aca_magi))

    def test_signed_federal_capital_income_changes_state_tax_once(self) -> None:
        year_tax = self.kansas.for_year(2027, 0, 1, 'Single', 45, 0)
        gain = year_tax.evaluate(replace(WAGES, opening_federal_loss=2500), 0, 0, 10000)
        self.assertEqual(gain.federal_capital_income, 7500)
        self.assertAlmostEqual(gain.state_income_tax, 2408.813)
        self.assertEqual(gain.federal_loss, 0)
        loss = year_tax.evaluate(replace(WAGES, ordinary_income=17000), 0, 0, -6000)
        self.assertEqual(loss.federal_capital_income, -3000)
        self.assertEqual(loss.agi, 14000)
        self.assertAlmostEqual(loss.state_income_tax, 64.22)
        self.assertEqual(loss.federal_loss, 5600)
        self.assertEqual(loss.ca_loss, 0)

    def test_shared_funding_settles_current_and_opening_liability_once(self) -> None:
        kansas = self.kansas.for_year(2027, 0, 1, 'Single', 45, 0)
        florida = self.florida.for_year(2027, 0, 1, 'Single', 45, 0)
        cash = FundingInputs(
            cash_income=50000, required_spending=42000, hsa_paid=0, opening_tax_payable=500,
            taxable_available=8000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        funded = solve_funding(kansas, replace(WAGES, payroll_tax=3825), cash)
        comparator = solve_funding(florida, TaxInputs(50000, payroll_tax=3825), cash)
        self.assertEqual(funded.status, 'Funded')
        self.assertAlmostEqual(comparator.requested_draw, 77)
        # The need is 2,067.313; a sale at cost moves the margin dollar for dollar, so the first
        # legal request is the whole dollar 2,068 (P-5) and 0.687 is left over.
        self.assertEqual(funded.requested_draw, 2068)
        self.assertAlmostEqual(funded.margin, .687)
        self.assertAlmostEqual(funded.requested_draw - funded.margin - comparator.requested_draw + comparator.margin,
                               funded.tax.state_income_tax)

    def test_candidate_guard_does_not_admit_kansas_to_archived_workbooks(self) -> None:
        for year in (2026, 2028):
            with self.subTest(year=year), self.assertRaisesRegex(ValueError, '2027'):
                self.kansas.for_year(year, 0, 1, 'Single', 45, 0)
        with self.assertRaisesRegex(ValueError, 'published federal tables'):
            tables = TaxTables.from_cells({**self.cells, 'B219': 0}, state_policy=KANSAS_CANDIDATE_POLICY)
            tables.for_year(2027, 0, 1, 'Single', 45, 0)
        with self.assertRaisesRegex(ValueError, 'first projection year'):
            self.kansas.for_year(2027, .025, 1.05, 'Single', 45, 0)
        # The workbook resolver has no Kansas; the engine prices only the shared table's Kansas version.
        for resolver, reason in ((resolve_multi_state_policy, 'jurisdiction'), (resolve_engine_state_policy, 'policy version')):
            with self.subTest(resolver=resolver), self.assertRaisesRegex(ValueError, f'Unsupported state tax {reason}'):
                resolver('KS', KANSAS_CANDIDATE_POLICY.version)
        with self.assertRaisesRegex(ValueError, 'metadata'):
            TaxTables.from_cells(self.cells, state_policy=replace(KANSAS_CANDIDATE_POLICY, published_income_year=2028))
        with self.assertRaisesRegex(ValueError, 'Filing status'):
            self.kansas.for_year(2027, 0, 1, 'MFS', 45, 46)
        with self.assertRaisesRegex(ValueError, 'spouse age'):
            self.kansas.for_year(2027, 0, 1, 'Single', 45, 46)

    def test_candidate_fails_closed_for_missing_or_misclassified_income(self) -> None:
        kansas = self.kansas.for_year(2027, 0, 1, 'Single', 45, 0)
        florida = self.florida.for_year(2027, 0, 1, 'Single', 45, 0)
        with self.assertRaisesRegex(ValueError, 'Kansas income facts'):
            kansas.evaluate(TaxInputs(50000), 0, 0, 0)
        with self.assertRaisesRegex(ValueError, 'Kansas policy'):
            florida.evaluate(WAGES, 0, 0, 0)
        for updates, message in (
            ({'full_year_kansas_resident': False}, 'full-year'),
            ({'standard_deduction': False}, 'standard deduction'),
            ({'matches_federal_capital_basis': False}, 'basis'),
            ({'unsupported_items': ('local tax',)}, 'unsupported'),
            ({'investment_interest': True}, 'interest'),
            ({'federal_taxable_us_obligation_interest': 1}, 'U.S. obligation interest'),
            ({'federal_exempt_non_kansas_municipal_interest': 1}, 'municipal interest'),
            ({'federal_taxable_kansas_exempt_retirement': 50001}, 'retirement'),
            ({'opening_ca_loss': 1}, 'California'),
            ({'sdi': 1}, 'California'),
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, message):
                kansas.evaluate(replace(WAGES, **updates), 0, 0, 0)
        with self.assertRaisesRegex(ValueError, 'funding candidate'):
            kansas.cash_tax(WAGES, 0, 0, True)
