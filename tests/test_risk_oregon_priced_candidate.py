"""Verify same-draw Oregon liability and federal Marketplace credit."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import unittest
from unittest.mock import patch

from risk_engine.oregon_funding import OregonCandidatePricer, quote_oregon_candidate
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import OregonIncomeBasis
from risk_engine.tax import TaxInputs, TaxTables, YearTax
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY
from xlsx_read import Workbook


class OregonPricedCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use fictional annual brackets and eligibility bands from the workbook."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cls.cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def setUp(self) -> None:
        """Set up actual Marketplace coverage with a $60,000 MAGI cutoff."""
        self.federal = self.tables.for_year(2027, 0, 1, 'Single', 62, 0)
        self.inputs = TaxInputs(58_625, tax_exempt_interest=500, payroll_tax=1_245)
        self.context = dict(
            year=2027, filing_status='Single', federal_tax=self.federal, primary_age=62,
            income=self.inputs, aca_actual=6_500, aca_benchmark=9_000, aca_fpl=15_000,
        )
        self.pricer = OregonCandidatePricer(**self.context)

    def test_each_draw_uses_its_own_aca_magi_and_liability(self) -> None:
        """Test the inclusive ACA cap, Oregon subtraction, and a repeated quote after a different draw."""
        args = dict(traditional_draw=1_000, conversion=200, realized_gain=-325)
        at_cliff = self.pricer.price(**args)
        above = self.pricer.price(**(args | {'traditional_draw': 1000.01}))
        self.assertEqual(self.pricer.price(**args), at_cliff)
        self.assertAlmostEqual(at_cliff.federal.agi, 59_500)
        self.assertAlmostEqual(at_cliff.federal.aca_magi, 60_000)
        self.assertEqual(at_cliff.federal.federal_capital_income, -325)
        self.assertAlmostEqual(at_cliff.premium_credit, 2_868)
        self.assertAlmostEqual(at_cliff.oregon.federal_tax_subtraction, 2_024)
        self.assertAlmostEqual(at_cliff.oregon.income_tax, 4_193.025)
        self.assertAlmostEqual(at_cliff.tax_due, 10_330.025)
        self.assertGreater(above.federal.aca_magi, 60_000)
        self.assertEqual(above.premium_credit, 0)
        self.assertAlmostEqual(above.oregon.federal_tax_subtraction, 4_892.0012)
        self.assertLess(above.tax_due, at_cliff.tax_due)
        self.assertGreater(at_cliff.premium_credit - at_cliff.tax_due, above.premium_credit - above.tax_due)

    def test_pricer_evaluates_federal_candidate_once(self) -> None:
        """Count calls to federal pricing and reconcile to the original explicit-credit quote."""
        federal_result = self.federal.evaluate(self.inputs, 1_000, 200, -325)
        with patch.object(YearTax, 'evaluate', autospec=True, return_value=federal_result) as evaluate:
            quote = self.pricer.price(traditional_draw=1_000, conversion=200, realized_gain=-325)
        evaluate.assert_called_once_with(self.federal, self.inputs, 1_000, 200, -325)
        original = quote_oregon_candidate(
            2027, 'Single', federal_result, allowable_aca_credit=2_868, primary_age=62, federal_payroll_tax=1_245,
        )
        self.assertEqual(quote, original)

    def test_future_forecast_is_selected_explicitly(self) -> None:
        """Keep the indexed basis and the same candidate's capped enrollment premium."""
        federal = self.tables.for_year(2030, 0, 1.25, 'MFJ', 66, 61)
        forecast = OregonIndexedIncomeForecast(year=2030, observed_through_year=2026,
                                               cpi_u_average=Decimal('350'))
        pricer = OregonCandidatePricer(**(self.context | {
            'year': 2030, 'filing_status': 'MFJ', 'federal_tax': federal,
            'income': TaxInputs(60_000, social_security=4_000, tax_exempt_interest=500),
            'primary_age': 66, 'spouse_age': 61, 'income_forecast': forecast,
            'aca_actual': 1_000, 'aca_benchmark': 9_500, 'aca_fpl': 21_000,
            'oregon_income_additions': 700,
        }))
        quote = pricer.price(traditional_draw=0, conversion=2_000, realized_gain=0)
        self.assertEqual(quote.premium_credit, 1_000)
        self.assertAlmostEqual(quote.federal.aca_magi, 66_500)
        self.assertEqual(quote.oregon.standard_deduction, forecast.joint_deduction + 1_000)
        self.assertIs(quote.oregon.basis, OregonIncomeBasis.STATUTORY_INDEX_FORECAST)
        self.assertIs(quote.oregon.forecast, forecast)
        self.assertEqual(quote.oregon.oregon_adjusted_gross_income, 62_700)
        self.assertEqual(quote.oregon.eligible_federal_income_tax,
                         max(0, quote.federal.federal_ordinary + quote.federal.amt - 1_000))

    def test_mismatched_year_filing_and_senior_deduction_are_rejected_up_front(self) -> None:
        """Detect a stale federal context at construction before evaluating any draw."""
        california = TaxTables.from_cells(self.cells, state_policy=CALIFORNIA_POLICY)
        for options, message in (
            ({'federal_tax': self.tables.for_year(2026, 0, 1, 'Single', 62, 0)}, 'same tax year'),
            ({'federal_tax': replace(self.federal, tax_year=None)}, 'same tax year'),
            ({'federal_tax': self.tables.for_year(2027, 0, 1, 'MFJ', 62, 61)}, 'same filing status'),
            ({'federal_tax': replace(self.federal, filing_status=None)}, 'same filing status'),
            ({'primary_age': 65}, 'age'),
            ({'federal_tax': california.for_year(2027, 0, 1, 'Single', 62, 0)}, 'before state charges'),
            ({'spouse_age': 61}, 'spouse age'),
            ({'income_forecast': OregonIndexedIncomeForecast(
                year=2030, observed_through_year=2026, cpi_u_average=Decimal('350'),
            )}, 'match the tax year'),
        ):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                OregonCandidatePricer(**(self.context | options))

    def test_input_guard_keeps_missing_quotes_and_state_charges_out(self) -> None:
        """Accept explicit no coverage and reject incomplete or conflicting facts."""
        for options, message in (
            ({'aca_benchmark': 0}, 'benchmark'),
            ({'aca_fpl': 0}, 'poverty'),
            ({'aca_actual': float('nan')}, 'finite'),
            ({'income': replace(self.inputs, sdi=1)}, 'state payroll'),
            ({'income': replace(self.inputs, opening_ca_loss=1)}, 'California'),
            ({'year': 2030, 'federal_tax': self.tables.for_year(2030, 0, 1, 'Single', 62, 0)}, 'explicit income forecast'),
        ):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                OregonCandidatePricer(**(self.context | options))
        no_coverage = OregonCandidatePricer(**(self.context | {'aca_actual': 0, 'aca_benchmark': 0, 'aca_fpl': 0}))
        self.assertEqual(no_coverage.price(traditional_draw=0, conversion=0, realized_gain=0).premium_credit, 0)
        with self.assertRaisesRegex(ValueError, 'traditional draw'):
            self.pricer.price(traditional_draw=-1, conversion=0, realized_gain=0)
        with self.assertRaisesRegex(ValueError, 'realized gain'):
            self.pricer.price(traditional_draw=0, conversion=0, realized_gain=float('inf'))
