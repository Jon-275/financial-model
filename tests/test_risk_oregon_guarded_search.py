"""Witness the guarded Oregon draw selection at tax jumps and account boundaries."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import unittest

from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import quote_oregon_candidate
from risk_engine.oregon_guarded_search import solve_oregon_funding_2027
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class OregonGuardedSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the published federal settings from the fictional workbook."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cls.cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def setUp(self) -> None:
        """Keep the default receipt free of conversions, gains and ACA inputs."""
        self.cash = FundingInputs(
            cash_income=0, required_spending=0, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )

    def test_single_exemption_cliff_selects_the_earlier_feasible_cent(self) -> None:
        """Find the cent that endpoint bisection skips at the $100,000 AGI cliff."""
        cash = replace(self.cash, cash_income=95_000, required_spending=79_957.25,
                       traditional_available=12_000, opening_traditional=12_000)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(95_000), cash,
                                          filing_status='Single', primary_age=62)
        self.assertEqual(result.requested_draw, 4_992.78)
        self.assertEqual(result.traditional_draw, 4_992.78)
        self.assertEqual(result.tax.federal.agi, 99_992.78)
        self.assertEqual(result.tax.oregon.exemption_credit, 263)
        self.assertAlmostEqual(result.margin, .00015, places=7)
        self.assertTrue(result.funded)

    def test_exact_federal_agi_on_inclusive_credit_limit(self) -> None:
        """Preserve the exempt edge when the next cent loses the exemption."""
        cash = replace(self.cash, cash_income=95_000, required_spending=79_962.25,
                       traditional_available=5_001, opening_traditional=5_001)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(95_000), cash,
                                          filing_status='Single', primary_age=62)
        self.assertEqual(result.requested_draw, 5_000)
        self.assertEqual(result.tax.federal.agi, 100_000)
        self.assertEqual(result.tax.oregon.exemption_credit, 263)
        self.assertEqual(result.margin, 0)

    def test_rounded_chart_jump_keeps_the_best_infeasible_cent(self) -> None:
        """At the chart edge, the lower band still applies through exact equality."""
        cash = replace(self.cash, cash_income=14_300, required_spending=13_894.64,
                       traditional_available=10.20, opening_traditional=10.20)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(14_300), cash,
                                          filing_status='Single', primary_age=62)
        self.assertFalse(result.funded)
        self.assertEqual(result.requested_draw, 10)
        self.assertEqual(result.tax.oregon.taxable_income, 11_400)
        self.assertAlmostEqual(result.tax.oregon.income_tax, 415.375)
        self.assertAlmostEqual(result.margin, -.015)

    def test_joint_subtraction_step_keeps_the_last_cent_of_the_old_cap(self) -> None:
        """Fed AGI at the threshold takes the new cap, even while state taxable income is lower."""
        cash = replace(self.cash, cash_income=249_990, required_spending=249_980,
                       traditional_available=10.20, opening_traditional=10.20)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(249_990), cash,
                                          filing_status='MFJ', primary_age=62, spouse_age=61)
        self.assertFalse(result.funded)
        self.assertEqual(result.requested_draw, 9.99)
        self.assertEqual(result.tax.federal.agi, 249_999.99)
        self.assertEqual(result.tax.oregon.federal_tax_subtraction, 8_750)
        self.assertLess(result.tax.oregon.taxable_income, 250_000)

    def test_mandatory_plateau_and_brokerage_and_roth_phases(self) -> None:
        """Count mandatory cash once and choose the first funded cent on each path."""
        cash = replace(self.cash, required_spending=9, mandatory=10, headroom=5, order=2,
                       traditional_available=20, opening_traditional=20, taxable_available=5, roth_available=10)
        opening = solve_oregon_funding_2027(self.tables, TaxInputs(0), cash,
                                           filing_status='Single', primary_age=62)
        self.assertEqual((opening.requested_draw, opening.traditional_draw, opening.margin), (0, 10, 1))
        result = solve_oregon_funding_2027(self.tables, TaxInputs(0), replace(cash, required_spending=30.17),
                                          filing_status='Single', primary_age=62)
        self.assertEqual((result.requested_draw, result.taxable_draw, result.traditional_draw, result.roth_draw),
                         (30.17, 5, 20, 5.17))
        self.assertTrue(result.funded)

    def test_no_capacity_keeps_current_federal_payroll_and_opening_tax_due(self) -> None:
        """Preserve fixed liabilities and cash terms in an infeasible year."""
        cash = replace(self.cash, cash_income=125, required_spending=300, hsa_paid=25, opening_tax_payable=50)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(0, payroll_tax=10), cash,
                                          filing_status='MFJ', primary_age=62, spouse_age=61)
        self.assertEqual(result.requested_draw, 0)
        self.assertEqual(result.tax.tax_due, 10)
        self.assertEqual(result.margin, -210)
        self.assertFalse(result.funded)

    def test_equal_best_mandatory_quotes_keep_the_earliest_request(self) -> None:
        """Select the opening request when every cent releases the same mandatory cash."""
        cash = replace(self.cash, required_spending=20, mandatory=10,
                       traditional_available=10, opening_traditional=10)
        result = solve_oregon_funding_2027(self.tables, TaxInputs(0), cash,
                                          filing_status='Single', primary_age=62)
        self.assertEqual((result.requested_draw, result.traditional_draw, result.margin), (0, 10, -10))
        self.assertFalse(result.funded)

    def test_short_windows_match_exhaustive_cent_selection(self) -> None:
        """Enumerate all cent draws around state thresholds and both cash outcomes."""
        for filing, spouse, edges in (
            ('Single', None, (14_310, 100_000, 125_000, 130_000, 135_000, 140_000, 145_000)),
            ('MFJ', 61, (28_620, 200_000, 250_000, 260_000, 270_000, 280_000, 290_000)),
        ):
            year = self.tables.for_year(2027, 0, 1, filing, 62, spouse or 0)
            for edge in edges:
                income_cents = edge * 100 - 37
                ordinary = income_cents / 100
                costs = []
                for draw in range(71):
                    agi = (income_cents + draw) / 100
                    federal = year.evaluate(TaxInputs(agi), 0, 0, 0)
                    tax = quote_oregon_candidate(2027, filing, federal, allowable_aca_credit=0,
                                                 primary_age=62, spouse_age=spouse)
                    costs.append(Fraction(income_cents + draw, 100) - Fraction(str(tax.tax_due)))
                for offset in (-.03, .005):
                    with self.subTest(filing=filing, edge=edge, offset=offset):
                        spending = float(max(costs) + Fraction(str(offset)))
                        margins = [amount - Fraction(str(spending)) for amount in costs]
                        expected = next((i for i, margin in enumerate(margins) if margin >= 0),
                                        max(range(len(margins)), key=margins.__getitem__))
                        cash = replace(self.cash, cash_income=ordinary, required_spending=spending,
                                       traditional_available=.70, opening_traditional=.70)
                        result = solve_oregon_funding_2027(self.tables, TaxInputs(ordinary), cash,
                                                          filing_status=filing, primary_age=62, spouse_age=spouse)
                        self.assertEqual(result.requested_draw, expected / 100)
                        self.assertEqual(result.funded, margins[expected] >= 0)

    def test_unsupported_facts_are_rejected(self) -> None:
        """Guard the cent domain, ordinary income, protected ages and supported sources."""
        invalid = (
            (TaxInputs(-1), self.cash, 'ordinary income'),
            (TaxInputs(1.001), self.cash, 'whole cents'),
            (TaxInputs(1, qualified_dividends=1), self.cash, 'investment'),
            (TaxInputs(1, investment_interest=1), self.cash, 'investment'),
            (TaxInputs(1, tax_exempt_interest=1), self.cash, 'investment'),
            (TaxInputs(1, social_security=1), self.cash, 'Social Security'),
            (TaxInputs(1, opening_federal_loss=1), self.cash, 'loss'),
            (TaxInputs(1), replace(self.cash, aca_fpl=15_960), 'ACA'),
            (TaxInputs(1), replace(self.cash, requested_conversion=1), 'conversion'),
            (TaxInputs(1), replace(self.cash, conversion_allowed=True), 'conversion'),
            (TaxInputs(1), replace(self.cash, taxable_available=10, basis_ratio=.5), 'at-par'),
            (TaxInputs(1), replace(self.cash, roth_available=.001), 'whole cents'),
            (TaxInputs(1), replace(self.cash, mandatory=1), 'mandatory'),
            (TaxInputs(1), replace(self.cash, order=3), 'order'),
        )
        for income, cash, message in invalid:
            with self.subTest(income=income, cash=cash), self.assertRaisesRegex(ValueError, message):
                solve_oregon_funding_2027(self.tables, income, cash, filing_status='Single', primary_age=62)
        with self.assertRaisesRegex(ValueError, 'spouse age'):
            solve_oregon_funding_2027(self.tables, TaxInputs(0), self.cash, filing_status='MFJ', primary_age=62)
        with self.assertRaisesRegex(ValueError, 'published'):
            legacy_tables = TaxTables.from_cells({**self.cells, 'B219': 0}, state_policy=FLORIDA_POLICY)
            solve_oregon_funding_2027(legacy_tables, TaxInputs(0), self.cash, filing_status='Single', primary_age=62)
