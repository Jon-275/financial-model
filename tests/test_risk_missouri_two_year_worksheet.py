"""Check a prepared two-year workbook against independently priced dated settlements."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from missouri_two_year_worksheet import CASE_2028, CALC_2028, RECEIPT, build_missouri_two_year_worksheet
from missouri_worksheet import CASE, CALC
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
import test_risk_missouri_2027_funding as funding_cases
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')
_FIRST_SINGLE = {
    'B4': 2027, 'B5': 'Single', 'B6': 1, 'B7': 1,
    'B10': 61, 'C10': 0, 'B11': 49_999.98, 'C11': 0, 'B12': 10_000, 'C12': 0,
    'B13': .06, 'C13': 0, 'B16': 0, 'B17': 0, 'B18': 0, 'B19': 0, 'B20': 44_908.93,
}
_SECOND_SINGLE = {'B6': 1, 'B7': 1, 'B11': 49_999.98, 'C11': 0, 'B13': .06, 'C13': 0, 'B16': 0, 'B20': 44_980.98}
_FIRST_JOINT = {
    **_FIRST_SINGLE, 'B5': 'Joint', 'C10': 61, 'B11': 10_000, 'C11': 5_000,
    'B12': 1000, 'C12': 2000, 'B13': 100, 'C13': 50, 'B16': 500, 'B20': 20_000,
}
_SECOND_JOINT = {
    **_SECOND_SINGLE, 'B11': 22_000, 'C11': 12_000, 'B13': 900, 'C13': 1950, 'B16': 700, 'B20': 30_000,
}
_FIRST_CASH = {**_FIRST_SINGLE, 'B11': 16_602, 'B13': .01, 'B16': .099, 'B20': 16_601.70}
_SECOND_CASH = {**_SECOND_SINGLE, 'B11': 17_000.40, 'B13': .01, 'B16': .101, 'B20': 17_000.10}
_FIRST_TAX = {**_FIRST_SINGLE, 'B11': 0, 'B13': 0, 'B18': .001, 'B20': 0}
_SECOND_TAX = {**_SECOND_SINGLE, 'B11': 1, 'B13': .01, 'B20': 1}


class MissouriTwoYearWorksheetTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the known federal schedule and explicitly forecast test basis."""
        cls.example = funding_cases.Missouri2027FundingTests
        cls.example.setUpClass()
        cls.forecast = Missouri2028PolicyForecast(state_chart=cls.example.brackets, federal_index=Decimal('1.024'))

    def test_refuses_missing_or_invalid_workbook_facts(self) -> None:
        """Require both years' complete facts, linked openings and exact-cent federal thresholds."""
        cases = (
            (_FIRST_SINGLE, _SECOND_SINGLE, replace(self.forecast, federal_index=Decimal('1.0251')), 'three decimals'),
            (_FIRST_SINGLE, _SECOND_SINGLE, replace(self.forecast, federal_index=Decimal('1.025')), 'whole cents'),
            ({**_FIRST_SINGLE, 'B4': 2028}, _SECOND_SINGLE, self.forecast, 'Use 2027'),
            (_FIRST_SINGLE, {**_SECOND_SINGLE, 'B12': 10_000}, self.forecast, '2028 case facts'),
            (_FIRST_SINGLE, {**_SECOND_SINGLE, 'B11': '=50000-0.02'}, self.forecast, 'literal'),
            (_FIRST_SINGLE, {**_SECOND_SINGLE, 'B6': 0}, self.forecast, 'confirm'),
            (_FIRST_SINGLE, {**_SECOND_SINGLE, 'B13': 10_000}, self.forecast, 'accessible and opening'),
            (_FIRST_SINGLE, {**_SECOND_SINGLE, 'B20': 75_001}, self.forecast, '75,000'),
            ({**_FIRST_SINGLE, 'B10': 63}, _SECOND_SINGLE, self.forecast, '60 to 64'),
        )
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / 'refused.xlsx'
            for first, second, policy, message in cases:
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    build_missouri_two_year_worksheet(target, policy, self.example.tables, first_year=first, second_year=second)
                self.assertFalse(target.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
    def test_2028_reprices_exact_dated_openings_and_withholds_stale_results(self) -> None:
        """Reconcile actual carry, the independently quoted taxes and all refusal gates."""
        changes = {
            'changed-2027-wage': {CASE: {'B11': 10_001}},
            'changed-2028-wage': {CASE_2028: {'C11': 12_001}},
            'changed-index': {CASE_2028: {'B15': 1.035}},
            'changed-draw': {CASE_2028: {'C14': 1378.38}},
            'changed-date': {CASE_2028: {'B4': 2028}},
            'changed-opening': {CASE_2028: {'B12': 900}},
            'changed-chart': {CALC_2028: {'F54': 100_000_000_000}},
            'changed-inactive-2027-chart': {CALC: {'G54': 40}},
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixtures = {
                'joint': (_FIRST_JOINT, _SECOND_JOINT), 'single': (_FIRST_SINGLE, _SECOND_SINGLE),
                'opening-cash': (_FIRST_CASH, _SECOND_CASH), 'prior-tax': (_FIRST_TAX, _SECOND_TAX),
            }
            for name, (first, second) in fixtures.items():
                build_missouri_two_year_worksheet(
                    root / f'{name}.xlsx', self.forecast, self.example.tables, first_year=first, second_year=second,
                )
            for label, edits in changes.items():
                source, target = root / 'joint.xlsx', root / f'{label}.xlsx'
                if label in ('changed-date', 'changed-opening'):
                    with closing(load_workbook(source)) as changed:
                        for address, value in edits[CASE_2028].items():
                            changed[CASE_2028][address] = value
                        changed.save(target)
                else:
                    write_values(source, target, edits)
            calculated = root / 'calculated'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*fixtures, *changes))],
                check=True, capture_output=True, text=True, timeout=45,
            )
            with Workbook(calculated / 'joint.xlsx') as workbook:
                scan_errors(workbook)
                before, after = workbook[CASE], workbook[CASE_2028]
                self.assertEqual(before['B22'].value, 'Ready')
                self.assertEqual(after['B22'].value, 'Ready')
                self.assertEqual((after['B4'].value, after['B31'].value), (2028, 2029))
                self.assertEqual((after['B10'].value, after['C10'].value), (62, 62))
                self.assertEqual((after['B12'].value, after['C12'].value), (900, 1950))
                self.assertEqual(after['B19'].value, 5350)
                self.assertEqual(after['B29'].value, 5350)
                self.assertEqual((after['B14'].value, after['C14'].value), (900, 1378.37))
                self.assertEqual(after['B24'].value, 228.157)
                self.assertAlmostEqual(after['B25'].value, .20908745, delta=1e-8)
                self.assertEqual((after['B33'].value, after['C33'].value), (0, 571.63))
                self.assertAlmostEqual(after['B34'].value, .00391255, delta=1e-8)
                self.assertEqual(after['B36'].value, 0)
                self.assertEqual(workbook[CALC_2028]['B9'].value, 3_399_680)
                self.assertTrue(workbook[RECEIPT]['B5'].value)
            with Workbook(calculated / 'single.xlsx') as workbook:
                scan_errors(workbook)
                before, after = workbook[CASE], workbook[CASE_2028]
                self.assertEqual(before['B23'].value, 'Shortfall')
                self.assertAlmostEqual(before['B36'].value, .005, delta=1e-8)
                self.assertEqual(after['B22'].value, 'Ready')
                self.assertEqual(after['B23'].value, 'Shortfall')
                self.assertAlmostEqual(after['B19'].value, .005, delta=1e-8)
                self.assertEqual(after['B14'].value, .02)
                self.assertAlmostEqual(after['B24'].value, 3698.048, delta=1e-8)
                self.assertAlmostEqual(after['B25'].value, 1320.984136, delta=1e-8)
                self.assertAlmostEqual(after['B36'].value, .017136, delta=1e-8)
                for sheet in (before, after):
                    for address in ('C32', 'C33', 'C37', 'C38'):
                        self.assertIsNone(sheet[address].value, address)
            with Workbook(calculated / 'opening-cash.xlsx') as workbook:
                scan_errors(workbook)
                before, after = workbook[CASE], workbook[CASE_2028]
                self.assertEqual(before['B34'].value, .001)
                self.assertEqual(after['B17'].value, .001)
                self.assertEqual(after['B22'].value, 'Ready')
                self.assertEqual(after['B23'].value, 'Exactly covered')
                self.assertEqual(after['B14'].value, 0)
                self.assertEqual(after['B26'].value, .301)
                self.assertEqual(after['B34'].value, 0)
            with Workbook(calculated / 'prior-tax.xlsx') as workbook:
                scan_errors(workbook)
                before, after = workbook[CASE], workbook[CASE_2028]
                self.assertEqual(before['B35'].value, .001)
                self.assertEqual(after['B18'].value, .001)
                self.assertEqual(after['B22'].value, 'Ready')
                self.assertEqual(after['B14'].value, .01)
                self.assertEqual(after['B27'].value, .001)
                self.assertEqual(after['B30'].value, 1)
                self.assertEqual(after['B34'].value, .009)
                self.assertEqual(after['B35'].value, 0)
            for label in changes:
                with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertFalse(workbook[RECEIPT]['B5'].value)
                    for name in (CASE, CASE_2028):
                        sheet = workbook[name]
                        self.assertNotEqual(sheet['B22'].value, 'Ready')
                        for address in ('B23', 'B24', 'B25', 'B31', 'B33', 'C33', 'B34', 'B35', 'B36'):
                            self.assertIsNone(sheet[address].value)
