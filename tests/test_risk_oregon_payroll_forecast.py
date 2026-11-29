"""Verify Oregon employee payroll forecasts and their annual wage-cash effect."""

from dataclasses import replace
from pathlib import Path
import unittest

from risk_engine.oregon_funding import OregonWageInputs, quote_oregon_wage_cash
from risk_engine.oregon_tax import OregonEmployment, OregonPayrollForecast, estimate_oregon_employee_payroll
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class OregonPayrollForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use one fictional federal projection as the source of the future wage cap."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        cls.federal = cls.tables.for_year(2030, 0, 1.25, 'MFJ', 62, 61)

    def setUp(self) -> None:
        """Use a varied rate and a cap above the published 2027 amount."""
        self.forecast = OregonPayrollForecast(
            year=2030, federal_tax=self.federal, paid_leave_total_rate=.008, statewide_hours_rate=.030,
        )
        self.job = OregonEmployment(
            employee_id=1, employer_id=1, transit_taxable_wages=220_000, paid_leave_subject_wages=300_000,
            workers_benefit_assessable_hours=2_000, employee_paid_leave_share=.6, employee_workers_benefit_share=.5,
        )

    def test_cap_is_sourced_from_federal_and_applies_to_each_worker_and_employer(self) -> None:
        """Apply the shared future cap independently to each annual job record."""
        self.assertEqual(self.forecast.oasdi_wage_cap, 240_375)
        self.assertEqual(self.forecast.oasdi_wage_cap, self.federal._payroll_wage_cap)
        second_job = replace(self.job, employer_id=2, transit_taxable_wages=10_000, paid_leave_subject_wages=10_000,
                             workers_benefit_assessable_hours=80)
        second_worker = replace(self.job, employee_id=2, transit_taxable_wages=240_374.50,
                                paid_leave_subject_wages=240_374.50, workers_benefit_assessable_hours=1_900)
        quote = estimate_oregon_employee_payroll(2030, (self.job, second_job, second_worker), forecast=self.forecast)
        self.assertIs(quote.forecast, self.forecast)
        self.assertTrue(quote.is_forecast)
        self.assertAlmostEqual(quote.statewide_transit_tax, 470.3745)
        self.assertAlmostEqual(quote.paid_leave_contribution, 2_355.5976)
        self.assertAlmostEqual(quote.workers_benefit_assessment, 59.70)
        self.assertAlmostEqual(quote.total, 2_885.6721)

    def test_paid_leave_stops_at_cap_but_transit_continues(self) -> None:
        """Check one cent on each side of the OASDI cap with annual precision."""
        for annual_wages, leave in ((240_374.99, 1_153.799952), (240_375, 1_153.80), (240_375.01, 1_153.80)):
            with self.subTest(annual_wages=annual_wages):
                job = replace(self.job, transit_taxable_wages=annual_wages, paid_leave_subject_wages=annual_wages)
                quote = estimate_oregon_employee_payroll(2030, (job,), forecast=self.forecast)
                self.assertAlmostEqual(quote.paid_leave_contribution, leave)
                self.assertAlmostEqual(quote.statewide_transit_tax, annual_wages * .001)

    def test_forecast_rejects_a_federal_snapshot_priced_for_another_year(self) -> None:
        """Check provenance even when the other year's projected cap happens to match."""
        wrong_year = self.tables.for_year(2031, 0, 1.25, 'MFJ', 62, 61)
        self.assertEqual(wrong_year._payroll_wage_cap, self.federal._payroll_wage_cap)
        with self.assertRaisesRegex(ValueError, 'same tax year'):
            OregonPayrollForecast(
                year=2030, federal_tax=wrong_year, paid_leave_total_rate=.008, statewide_hours_rate=.030,
            )
        self.assertEqual(self.federal.tax_year, 2030)

    def test_undated_federal_snapshot_can_price_tax_but_cannot_supply_the_oregon_cap(self) -> None:
        """Keep legacy tax behavior while requiring dated evidence for Oregon forecasts."""
        undated = replace(self.federal, tax_year=None)
        self.assertEqual(undated, self.federal)
        self.assertEqual(
            undated.evaluate(TaxInputs(250_000), 0, 0, 0),
            self.federal.evaluate(TaxInputs(250_000), 0, 0, 0),
        )
        self.assertEqual(undated.payroll_taxes(300_000, 90_000), self.federal.payroll_taxes(300_000, 90_000))
        with self.assertRaisesRegex(ValueError, 'same tax year'):
            OregonPayrollForecast(
                year=2030, federal_tax=undated, paid_leave_total_rate=.008, statewide_hours_rate=.030,
            )

    def test_wage_cash_keeps_income_payroll_and_oregon_charges_separate(self) -> None:
        """Retain each wage base and deduct the annual Oregon charges once."""
        primary = OregonWageInputs(
            gross_wages=250_000, elective_retirement_deferral=10_000, payroll_hsa_contribution=3_000,
            assessable_hours=2_000, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )
        spouse = replace(primary, gross_wages=100_000, elective_retirement_deferral=5_000, assessable_hours=1_000)
        cash = quote_oregon_wage_cash(2030, 'MFJ', (primary, spouse), forecast=self.forecast)
        self.assertEqual(cash.federal_income_wages, 329_000)
        self.assertEqual(cash.federal_payroll_wages, (247_000, 97_000))
        self.assertIs(cash.payroll.forecast, self.forecast)
        self.assertAlmostEqual(cash.payroll.statewide_transit_tax, 329)
        self.assertAlmostEqual(cash.payroll.paid_leave_contribution, 1_619.40)
        self.assertEqual(cash.payroll.workers_benefit_assessment, 45)
        self.assertAlmostEqual(cash.spendable_wages, 327_006.60)

    def test_published_quotes_retain_their_rates_and_reject_forecast_overrides(self) -> None:
        """Distinguish posted employee estimates from an assumed future wage path."""
        for year, leave, hours in ((2026, 1_107, 18), (2027, 1_153.80, 24)):
            with self.subTest(year=year):
                quote = estimate_oregon_employee_payroll(year, (self.job,))
                self.assertFalse(quote.is_forecast)
                self.assertIsNone(quote.forecast)
                self.assertAlmostEqual(quote.paid_leave_contribution, leave)
                self.assertAlmostEqual(quote.workers_benefit_assessment, hours)
                self.assertEqual(quote.statewide_transit_tax, 220)
                with self.assertRaisesRegex(ValueError, 'published'):
                    estimate_oregon_employee_payroll(year, (), forecast=self.forecast)

    def test_scope_and_rate_boundaries_fail_closed(self) -> None:
        """Require the forecast for the actual tax year and reject invalid rate inputs."""
        for assumptions, message in (
            ({'year': 2027}, '2028'),
            ({'year': 2030.0}, '2028'),
            ({'federal_tax': None}, 'federal'),
            ({'federal_tax': replace(self.federal, _payroll_wage_cap=0)}, 'positive'),
            ({'federal_tax': replace(self.federal, _payroll_wage_cap=float('nan'))}, 'finite'),
            ({'paid_leave_total_rate': .0100001}, '1%'),
            ({'paid_leave_total_rate': -.001}, 'nonnegative'),
            ({'paid_leave_total_rate': True}, 'finite'),
            ({'statewide_hours_rate': float('inf')}, 'finite'),
            ({'statewide_hours_rate': -.001}, 'nonnegative'),
        ):
            defaults = dict(year=2030, federal_tax=self.federal, paid_leave_total_rate=.008, statewide_hours_rate=.030)
            with self.subTest(assumptions=assumptions), self.assertRaisesRegex(ValueError, message):
                OregonPayrollForecast(**(defaults | assumptions))
        with self.assertRaisesRegex(ValueError, 'explicit forecast'):
            estimate_oregon_employee_payroll(2030, ())
        with self.assertRaisesRegex(ValueError, 'tax year'):
            estimate_oregon_employee_payroll(2031, (), forecast=self.forecast)
        with self.assertRaisesRegex(ValueError, 'tax year'):
            quote_oregon_wage_cash(2030.0, 'Single', (), forecast=self.forecast)
        with self.assertRaisesRegex(ValueError, 'assessable hours'):
            estimate_oregon_employee_payroll(2030, (replace(self.job, workers_benefit_assessable_hours=None),),
                                             forecast=self.forecast)

    def test_zero_is_explicit_for_retirement_and_assumed_rates(self) -> None:
        """Keep explicit zero hours, empty jobs and zero rate assumptions distinct from missing facts."""
        no_rates = OregonPayrollForecast(
            year=2030, federal_tax=self.federal, paid_leave_total_rate=0, statewide_hours_rate=0,
        )
        no_jobs = quote_oregon_wage_cash(2030, 'Single', (), forecast=self.forecast)
        no_hours = estimate_oregon_employee_payroll(2030, (replace(self.job, workers_benefit_assessable_hours=0),),
                                                   forecast=self.forecast)
        self.assertEqual(no_jobs.spendable_wages, 0)
        self.assertTrue(no_jobs.payroll.is_forecast)
        self.assertEqual(no_hours.workers_benefit_assessment, 0)
        self.assertEqual(estimate_oregon_employee_payroll(2030, (self.job,), forecast=no_rates).total, 220)

    def test_unrepresentable_annual_totals_fail(self) -> None:
        """Reject an overflow instead of exposing it as spendable annual cash."""
        extreme = OregonPayrollForecast(
            year=2030, federal_tax=self.federal, paid_leave_total_rate=.01, statewide_hours_rate=1e308,
        )
        with self.assertRaisesRegex(ValueError, 'total employee payroll estimate'):
            estimate_oregon_employee_payroll(2030, (self.job,), forecast=extreme)
        worker = OregonWageInputs(
            gross_wages=1e308, elective_retirement_deferral=0, payroll_hsa_contribution=0,
            assessable_hours=0, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )
        with self.assertRaisesRegex(ValueError, 'combined federal income wages'):
            quote_oregon_wage_cash(2030, 'MFJ', (worker, worker), forecast=self.forecast)
