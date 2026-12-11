"""Reconcile the Kansas forecast and settlement through the long annual horizon."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from json import loads
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from model_plan import _arguments
from openpyxl import Workbook as RawWorkbook
from package_macro import _require_compatible_layout
from risk_engine.tax import TaxTables
from state_policy import KANSAS_HORIZON_PREVIEW_SCHEMA, KANSAS_PLANNING_POLICY
import test_risk_kansas_dated_settlement as dated
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


OPTION = '--test-kansas-full-horizon'
SINGLE = {**dated.BASE, 'D10': 65, 'D14': .02, 'D25': 10000, 'D26': 1_000_000, 'D36': 45000, 'D37': 25000,
          'D51': 10000, 'D53': 105, 'D67': 73, 'D87': 65, 'D149': 8000}
JOINT_OWNER = {**dated.JOINT, 'D8': 68, 'D9': 64, 'D10': 69, 'D26': 650000, 'D37': 54000, 'D53': 105,
               'D67': 73, 'D97': 2}


class KansasFullHorizonTests(unittest.TestCase):
    def test_mode_is_explicit(self) -> None:
        """Keep the public and shorter Kansas authoring modes separate."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([OPTION, *paths]).test_kansas_full_horizon)
        self.assertFalse(_arguments(paths).test_kansas_full_horizon)
        for other in ('--test-kansas-dated-settlement', '--test-ordered-inputs-runtime', '--test-single-filing-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([OPTION, other, *paths])

    def test_either_marker_keeps_the_horizon_workbook_macro_free(self) -> None:
        """Block the native runner even if only one preview marker is present."""
        for sheet, address in (('Tax_Tables', 'B266'), ('Risk_Data', 'Z2')):
            with self.subTest(sheet=sheet):
                book = RawWorkbook()
                book.active.title = sheet
                book.active[address] = KANSAS_HORIZON_PREVIEW_SCHEMA
                with self.assertRaisesRegex(ValueError, 'macro-free'):
                    _require_compatible_layout(book, multi_state_preflight=False, state_catalog_preflight=True)
                book.close()

    @unittest.skipUnless(dated.SOFFICE, 'LibreOffice is required for Kansas worksheet parity')
    def test_state_tax_and_owner_distributions_across_all_cash_years(self) -> None:
        """Match a long Single plan and a Joint plan with the spouse as account owner."""
        with (TemporaryDirectory() as scratch,
              Workbook(fresh_risk_workbook()) as approved):
            federal = {cell.coordinate: cell.value for row in approved['Tax_Tables'].iter_rows()
                       for cell in row if type(cell.value) in (int, float)}
            taxes = TaxTables.from_cells(federal, state_policy=KANSAS_PLANNING_POLICY)
            divisors = {72: 27.4, **{age: federal[f'B{99 + age - 73}'] for age in range(73, 106)}}
            folder = Path(scratch)
            template = dated.ROOT / 'workbook' / 'build-template.xlsx'
            plan, authored, workbook = (folder / file for file in ('plan.json', 'authored.xlsx', 'full-horizon.xlsx'))
            for tool, arguments in (
                ('model_plan', (OPTION, template, plan)), ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, workbook)),
            ):
                completed = run([executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, arguments)],
                                check=False, capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr)
            compiled = loads(plan.read_text(encoding='utf-8'))['cells']
            self.assertNotIn('Kansas adjusted gross income', compiled['Funding_Calc'].values())
            self.assertIn('Kansas income tax', compiled['Funding_Calc'].values())
            self.assertIn('Kansas nominal forecast', compiled['Summary']['B6'])
            self.assertEqual(compiled['Inputs']['E54'], 999)

            saved_folder = folder / 'saved'
            saved_folder.mkdir()

            def calculate(name: str, inputs: dict) -> Path:
                """Keep each saved fixture and Calc profile separate."""
                fixture = folder / f'{name}.xlsx'
                prepare_xlsx(workbook, fixture, {'Inputs': inputs,
                                                'Asset_Allocation': dated.COMMON['Asset_Allocation']}, compact=True)
                return recalculate(fixture, saved_folder, folder / f'{name}-profile', str(dated.SOFFICE), 360)

            cases = (('single', SINGLE), ('joint', JOINT_OWNER), ('default-joint', {'B4': 2}),
                     ('not-qualified', {**SINGLE, 'D53': 106}))
            with ThreadPoolExecutor(max_workers=2) as pool:
                captures = [pool.submit(calculate, name, inputs) for name, inputs in cases]
                for (name, inputs), capture in zip(cases, captures, strict=True):
                    with self.subTest(name=name), Workbook(capture.result()) as saved:
                        self.assertEqual(saved['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(saved['Trial_Inputs']['B70'].value, 0)
                        self.assertIn('unavailable', saved['Market_Paths']['AL4'].value)
                        if name == 'not-qualified':
                            self.assertEqual(saved['Inputs']['B70'].value, 0)
                            self.assertIn('105', saved['Inputs']['B129'].value)
                            self.assertIn(saved['Projection']['AT6'].value, (None, ''))
                            self.assertIn(saved['Cash_Flow']['N6'].value, (None, ''))
                        elif name == 'default-joint':
                            self.assertEqual(saved['Inputs']['B137'].value, 'Joint')
                            self.assertEqual(saved['Inputs']['B129'].value, 'OK')
                            self.assertEqual(saved['Inputs']['B70'].value, 40)
                            self.assertIs(type(saved['Projection']['AT6'].value), float)
                        else:
                            dated.KansasDatedSettlementTests().check_settlement(saved, taxes, inputs, divisors=divisors)
