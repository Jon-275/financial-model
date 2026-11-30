"""Check the Oregon calendar's assumptions and its derived annual policy."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
import json
from pathlib import Path
from unittest import TestCase

from risk_engine.oregon_calendar import OregonCalendarYear, OregonPolicyCalendar
from risk_engine.oregon_tax import (
    OregonEmployment, OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs,
    estimate_oregon_employee_payroll, estimate_oregon_income_tax,
)
from risk_engine.tax import TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class OregonCalendarTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the current fictional workbook's federal tax settings."""
        workbook = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(workbook) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def setUp(self) -> None:
        """Use one published payroll year and two explicit planning years."""
        self.base = OregonCalendarYear(year=2027)
        self.future = OregonCalendarYear(
            year=2028, cpi_u_average=Decimal('330'), cpi_observed_through_year=2026,
            cpi_source='Synthetic September–August CPI-U average',
            paid_leave_total_rate=.01, statewide_hours_rate=.024,
            payroll_source='Hold 2027 total rates for this plan', payroll_source_year=2027,
        )
        self.calendar = OregonPolicyCalendar(
            years=(self.base, self.future, replace(self.future, year=2029, cpi_u_average=Decimal('340'))),
        )

    def test_labeled_2027_income_and_published_payroll_keep_reviewed_dollars(self) -> None:
        """Use the 2026 legislative table in 2027 and the actual 2027 payroll cap."""
        federal = self.tables.for_year(2027, 0, 1, 'Single', 63, 0)
        annual = self.calendar.for_year(2027, federal_tax=federal)
        self.assertEqual(annual.year, 2027)
        self.assertIs(annual.income_basis, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        self.assertIsNone(annual.income_forecast)
        self.assertIsNone(annual.payroll_forecast)

        # $60,000 - $2,910 - $4,952 = $52,138 Oregon taxable. The state
        # tax is $679 + 8.75% of the excess over $11,400 - $263.
        income = estimate_oregon_income_tax(2027, 'Single', OregonIncomeInputs(
            federal_agi=60_000, federally_taxable_social_security=0, primary_age=63,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=4_952, allowable_aca_premium_credit=0),
        ), basis=annual.income_basis)
        self.assertEqual(income.taxable_income, 52_138)
        self.assertAlmostEqual(income.income_tax, 3_980.575)
        self.assertTrue(income.is_forecast)
        self.assertEqual(income.assumption_year, 2026)

        job = OregonEmployment(employee_id=1, employer_id=1, transit_taxable_wages=200_000,
                               paid_leave_subject_wages=200_000, workers_benefit_assessable_hours=2_000,
                               employee_paid_leave_share=.6, employee_workers_benefit_share=.5)
        payroll = estimate_oregon_employee_payroll(2027, (job,), forecast=annual.payroll_forecast)
        self.assertAlmostEqual(payroll.total, 200 + 1_153.80 + 24)
        self.assertFalse(payroll.is_forecast)

    def test_2028_applies_indexed_state_values_and_the_shared_federal_cap(self) -> None:
        """Keep the state CPI and federal payroll assumptions separate."""
        federal = self.tables.for_year(2028, 0, 1.02, 'MFJ', 64, 62)
        annual = self.calendar.for_year(2028, federal_tax=federal)
        self.assertEqual(annual.year, 2028)
        self.assertIs(annual.income_basis, OregonIncomeBasis.STATUTORY_INDEX_FORECAST)
        self.assertIs(annual.income_forecast, self.future.income_forecast)
        forecast = annual.income_forecast
        assert forecast is not None
        self.assertEqual((forecast.single_deduction, forecast.joint_deduction, forecast.exemption_credit),
                         (3_005, 6_015, 272))
        self.assertEqual(forecast.federal_subtraction_caps, (9_050, 7_200, 5_400, 3_600, 1_800, 0))
        income = estimate_oregon_income_tax(2028, 'MFJ', OregonIncomeInputs(
            federal_agi=300_000, federally_taxable_social_security=0, primary_age=64, spouse_age=62,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=48_285, allowable_aca_premium_credit=0),
        ), forecast=forecast)
        self.assertEqual(income.taxable_income, 293_985)
        self.assertAlmostEqual(income.income_tax, 25_569.515)

        payroll = annual.payroll_forecast
        assert payroll is not None
        self.assertEqual(payroll.oasdi_wage_cap, 196_146)
        primary = OregonEmployment(employee_id=1, employer_id=1, transit_taxable_wages=200_000,
                                   paid_leave_subject_wages=200_000, workers_benefit_assessable_hours=2_000,
                                   employee_paid_leave_share=.6, employee_workers_benefit_share=.5)
        spouse = replace(primary, employee_id=2, transit_taxable_wages=100_000, paid_leave_subject_wages=100_000)
        quote = estimate_oregon_employee_payroll(2028, (primary, spouse), forecast=payroll)
        self.assertAlmostEqual(quote.total, 2_124.876)
        self.assertTrue(quote.is_forecast)

    def test_coverage_rejects_gaps_reordering_and_incomplete_stress_periods(self) -> None:
        """Fail before a plan begins when any required policy year is missing."""
        self.calendar.require_coverage(2027, 2028, stress_through_year=2029)
        self.calendar.require_coverage(2028, 2029)
        for bad in ((), (self.future,), (self.base, replace(self.future, year=2029)),
                    (self.base, self.base), (self.future, self.base), [self.base]):
            with self.subTest(years=bad), self.assertRaisesRegex(ValueError, 'contiguous'):
                OregonPolicyCalendar(years=bad)
        for first, last, stress in ((2026, 2028, None), (2027, 2030, None), (2027, 2028, 2030)):
            with self.subTest(first=first, last=last, stress=stress), self.assertRaisesRegex(ValueError, 'cover'):
                self.calendar.require_coverage(first, last, stress_through_year=stress)
        for first, last, stress in ((2028, 2027, None), (2027, 2029, 2028), (2027.0, 2028, None), (2027, 2028, True)):
            with self.subTest(first=first, last=last, stress=stress), self.assertRaisesRegex(ValueError, 'ordered'):
                self.calendar.require_coverage(first, last, stress_through_year=stress)

    def test_invalid_or_undated_inputs_cannot_create_a_calendar_policy(self) -> None:
        """Reject missing assumptions, unsupported rates and stale federal rules."""
        with self.assertRaisesRegex(ValueError, 'published'):
            replace(self.base, paid_leave_total_rate=.01)
        for changes, message in (
            ({'year': 2026}, '2027'), ({'cpi_u_average': None}, 'CPI'), ({'cpi_u_average': 330}, 'Decimal'),
            ({'cpi_observed_through_year': 2028}, 'precede'), ({'cpi_source': '  '}, 'CPI provenance'),
            ({'payroll_source': None}, 'payroll provenance'), ({'payroll_source_year': 2028}, 'payroll source year'),
            ({'paid_leave_total_rate': .01001}, '1%'), ({'paid_leave_total_rate': False}, 'finite'),
            ({'statewide_hours_rate': float('inf')}, 'finite'), ({'statewide_hours_rate': -.001}, 'nonnegative'),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                replace(self.future, **changes)
        federal = self.tables.for_year(2028, 0, 1.02, 'MFJ', 64, 62)
        for wrong_year in (2027, 2029, None):
            with self.subTest(wrong_year=wrong_year), self.assertRaisesRegex(ValueError, 'same tax year'):
                self.calendar.for_year(2028, federal_tax=replace(federal, tax_year=wrong_year))
        wrong_cap = replace(federal, tax_year=2027)
        with self.assertRaisesRegex(ValueError, 'published federal payroll wage cap'):
            self.calendar.for_year(2027, federal_tax=wrong_cap)

    def test_receipt_is_detached_canonical_and_sensitive_to_material_policy(self) -> None:
        """Identify later schedule edits without ordering or Decimal text noise."""
        receipt = self.calendar.receipt()
        self.assertEqual(json.loads(json.dumps(receipt, allow_nan=False)), receipt)
        self.assertEqual(receipt['schema'], 'oregon-policy-calendar-v1')
        self.assertEqual(receipt['years'][0]['income']['source_year'], 2026)
        self.assertTrue(receipt['years'][0]['income']['is_forecast'])
        self.assertEqual(receipt['years'][0]['payroll']['basis'], 'published')
        self.assertEqual(receipt['years'][0]['payroll']['oasdi_wage_cap'], 192_300)
        self.assertEqual(receipt['years'][1]['income']['cpi_u_average'], '330')
        self.assertEqual(receipt['years'][1]['payroll']['cap_basis'], 'same-year-federal-oasdi')
        self.assertNotIn('oasdi_wage_cap', receipt['years'][1]['payroll'])

        equivalent = OregonPolicyCalendar(years=(self.base, replace(self.future, cpi_u_average=Decimal('330.000')),
                                                  self.calendar.years[2]))
        self.assertEqual(self.calendar.identity, equivalent.identity)
        receipt['years'].clear()
        self.assertEqual(self.calendar.identity, equivalent.identity)
        self.assertRegex(self.calendar.identity, r'^oregon-policy-calendar-v1:[a-f0-9]{64}$')
        for changes in ({'cpi_u_average': Decimal('330.01')}, {'statewide_hours_rate': .023},
                        {'cpi_source': 'Different CPI assumption'}, {'payroll_source_year': 2026}):
            with self.subTest(changes=changes):
                revised = OregonPolicyCalendar(years=(self.base, replace(self.future, **changes), self.calendar.years[2]))
                self.assertNotEqual(self.calendar.identity, revised.identity)
        with self.assertRaises(FrozenInstanceError):
            self.future.paid_leave_total_rate = .008
        with self.assertRaises(FrozenInstanceError):
            self.calendar.years = ()
