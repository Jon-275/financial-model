"""Verify the ordered layout and short-base stress admission for Oregon."""

from json import loads
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook

import input_order

from model_plan import _arguments
from oregon_native_market_fixtures import overrides
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from test_risk_oregon_ordered_marketplace import edit_state_cell
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx, q, sheet_parts
from xlsx_read import Workbook

OPTION = '--test-oregon-ordered-market-preflight'


class OregonOrderedPreflightTests(TestCase):
    def test_mode_is_distinct(self) -> None:
        """Keep the ordered preflight distinct from saved v7 and Marketplace."""
        args = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(args.test_oregon_ordered_market_preflight)
        self.assertFalse(args.test_oregon_native_market)
        self.assertFalse(args.test_oregon_ordered_marketplace)

    @skipUnless(SOFFICE, 'LibreOffice is needed for the ordered Oregon preflight')
    def test_stress_calendar_requires_both_worker_years(self) -> None:
        """Require 2028 worker data even if the base year ends in 2027."""
        from oregon_ordered_reader import read_market_preflight
        from oregon_state_details import MARKET_PREFLIGHT_VERSION, PREFLIGHT_SCHEMA, SHEET
        from package_macro import package_macro

        with TemporaryDirectory(prefix='oregon-ordered-v7-') as temporary:
            out = Path(temporary)
            template = ROOT / 'workbook' / 'build-template.xlsx'
            plan, draft, workbook = (out / name for name in ('plan.json', 'draft.xlsx', 'preview.xlsx'))
            for tool, arguments in (
                ('model_plan', (OPTION, template, plan)),
                ('author_model', (plan, draft)),
                ('package_model', (template, plan, draft, workbook)),
            ):
                run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, arguments)],
                    check=True, capture_output=True, text=True)
            authored = loads(plan.read_text())['cells']
            for sheet in ('Inputs', SHEET, 'Oregon_Market_Receipt', 'Trial_Funding_Calc'):
                self.assertLessEqual(max(len(value) for value in authored[sheet].values()
                                         if isinstance(value, str) and value.startswith('=')), 8192, sheet)
            self.assertIn('Inputs!$B$4', authored['Oregon_Market_Receipt']['R6'])
            with ZipFile(workbook) as archive:
                self.assertFalse(any('vbaProject' in member for member in archive.namelist()))
                editor = etree.fromstring(archive.read(sheet_parts(archive)[SHEET]))
                validations = editor.find(q('dataValidations'))
                self.assertEqual(len(validations), 1)
                self.assertEqual(validations[0].get('sqref'), 'D12:F12 D13:F13 D14:F14 D15:F15')
            layout = load_workbook(workbook, read_only=True)
            try:
                self.assertEqual(layout['Inputs']['J1'].value, MARKET_PREFLIGHT_VERSION)
                self.assertEqual(layout['Risk_Data']['Z2'].value, PREFLIGHT_SCHEMA)
                self.assertEqual(layout['Plan Inputs']['A118'].value, 'One-time expenses')
                self.assertEqual(layout['Plan Inputs'].max_row, 127)
                self.assertIsNone(layout[SHEET]['D6'].value)
                self.assertFalse(layout[SHEET]['D12'].protection.locked)
            finally:
                layout.close()
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, out / 'forbidden.xlsm', state_filing_preflight=True)

            fixture = overrides('joint', 5)
            fixture['Inputs']['D53'] = 63
            fixture['Risk_Trials']['B3'] = 2205
            for row in range(143, 147):
                fixture['Inputs'].pop(f'D{row}')
            facts = {'D12': 1920, 'D13': 1800, 'D14': 1880, 'D15': 1700}
            saved_dir = out / 'saved'
            saved_dir.mkdir()
            source = out / 'valid.xlsx'
            prepare_xlsx(workbook, source, fixture | {SHEET: facts})
            initial = read_market_preflight(source, require_calculated=False)
            self.assertEqual(initial.hours, ((1920, 1800), (1880, 1700)))
            self.assertEqual((initial.base_through_year, initial.stress_through_year), (2027, 2069))
            valid = recalculate(source, saved_dir, out / 'valid-profile', str(SOFFICE), 360)
            with Workbook(valid) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Projection']['B6'].value, 2027)
                self.assertIn(book['Projection']['B7'].value, (None, ''))
                self.assertEqual(book['Trial_Projection']['B48'].value, 2069)
                self.assertTrue(book['Oregon_Market_Receipt']['B2'].value)
                self.assertTrue(book['Oregon_Market_Receipt']['B5'].value)
                self.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'missing')
                self.assertEqual(tuple(book['Oregon_Market_Receipt'][f'{col}6'].value for col in 'NOPQR'),
                                 ('t' + MARKET_PREFLIGHT_VERSION, 1920, 1800, 1880, 1700))
                self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                # 2028 under the 5% trial has a $201,915 Paid Leave cap, two
                # earners, and 1,880 + 1,700 assessable worker hours.
                gross = 300_000 * 1.025 ** 2
                payroll = gross * .001 + (201_915 + gross / 3) * .006 + 3580 * .012
                self.assertAlmostEqual(book['Trial_Cash_Flow']['AN7'].value, gross - payroll, places=6)
            self.assertEqual(read_market_preflight(valid), initial)
            stale_basis = out / 'stale-basis.xlsx'
            edit_state_cell(valid, stale_basis, input_order.ENTRIES['D51'], value='90000', sheet=input_order.SHEET)
            with Workbook(stale_basis) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
            with self.assertRaisesRegex(ValueError, 'Recalculate the saved Oregon Plan Inputs value at row 51'):
                read_market_preflight(stale_basis)
            stale_return = out / 'stale-return.xlsx'
            edit_state_cell(valid, stale_return, 'B9', value='0.01', sheet='Asset_Allocation')
            with self.assertRaisesRegex(ValueError, 'Asset_Allocation!B99'):
                read_market_preflight(stale_return)
            stale = out / 'stale-hours.xlsx'
            edit_state_cell(valid, stale, 'D15', value='1600')
            with self.assertRaisesRegex(ValueError, 'Recalculate the saved Oregon 2028 spouse assessable hours'):
                read_market_preflight(stale)
            stale_receipt = out / 'stale-receipt.xlsx'
            edit_state_cell(valid, stale_receipt, 'R6', value='1600', sheet='Oregon_Market_Receipt')
            with self.assertRaisesRegex(ValueError, 'Recalculate the ordered Oregon fiscal preflight'):
                read_market_preflight(stale_receipt)

            for name, replacements, message in (
                ('missing-hours', {SHEET: facts | {'D15': None}}, '2028 spouse assessable hours'),
                ('wrong-adult', {SHEET: facts | {'B15': 'Primary'}}, 'year or adult'),
                ('wrong-stress-year', {SHEET: facts, 'Oregon_Dated_Schedule': {'A44': 2068}}, 'fiscal policy'),
            ):
                with self.subTest(case=name):
                    malformed = out / f'{name}.xlsx'
                    prepare_xlsx(workbook, malformed, fixture | replacements)
                    with self.assertRaisesRegex(ValueError, message):
                        read_market_preflight(malformed, require_calculated=False)
                    if name == 'missing-hours':
                        invalid = recalculate(malformed, saved_dir, out / 'invalid-profile', str(SOFFICE), 360)
                        with Workbook(invalid) as book:
                            self.assertIn('assessable hours', book['Inputs']['B147'].value)
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
