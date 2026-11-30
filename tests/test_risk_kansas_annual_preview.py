"""Exercise the packaged 2027 Kansas settlement workbook in Calc."""

from contextlib import redirect_stderr
from io import StringIO
from json import loads
import os
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from fixtures import COMMON
from model_plan import _arguments
from openpyxl import load_workbook
from package_model import paths, read, x
from package_macro import _require_compatible_layout
from risk_engine.kansas_tax import KansasAgiInputs, KansasTaxQuote, quote_kansas_resident
from risk_engine.scenario import ScenarioError, load_scenario, load_state_runtime_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


ROOT = Path(__file__).resolve().parents[1]
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
OPTION = '--test-kansas-annual-preview'


def quote(filing: str, age: int, spouse: int | None, agi: float, exempt: float = 0) -> KansasTaxQuote:
    """Calculate the independently sourced Kansas liability for the fictional case."""
    return quote_kansas_resident(2027, filing, age, spouse, KansasAgiInputs(
        federal_agi=agi, federal_taxable_social_security=0,
        federal_taxable_kansas_exempt_retirement=exempt, federal_taxable_us_obligation_interest=0,
        federal_exempt_non_kansas_municipal_interest=0, federal_excluded_kpers_contributions=0,
    ))


class KansasAnnualPreviewTests(unittest.TestCase):
    def test_author_option_can_only_be_used_independently(self) -> None:
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([OPTION, *paths]).test_kansas_annual_preview)
        self.assertFalse(_arguments(paths).test_kansas_annual_preview)
        for other in ('--test-oregon-annual-preview', '--test-single-filing-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([OPTION, other, *paths])

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Kansas workbook parity')
    def test_packaged_single_joint_and_unsupported_kansas_facts(self) -> None:
        with TemporaryDirectory() as directory:
            out = Path(directory)
            plan, authored, preview = (out / file for file in ('plan.json', 'authored.xlsx', 'preview.xlsx'))
            template = ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (
                ('model_plan', (OPTION, template, plan)),
                ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, preview)),
            ):
                completed = run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)],
                                check=False, capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr)

            authored_cells = loads(plan.read_text())['cells']
            print_record = authored_cells['Summary']['B166']
            for address in ('Inputs!$B$148', 'Inputs!$B$149'):
                self.assertIn(address, print_record)
            solver = authored_cells['Funding_Calc']
            self.assertIn('withdrawal amounts', solver['AR2'])
            self.assertIn('SMALL($AS$2:$AS$10', solver['D2'])
            self.assertTrue(solver['AS2'].startswith('=IF('))
            with ZipFile(preview) as package:
                self.assertNotIn('xl/vbaProject.bin', package.namelist())
                parts = paths(package)
                inputs = read(package, parts['Inputs'])
                summary = read(package, parts['Summary'])
                self.assertIn('B166:I166', {merge.get('ref') for merge in summary.iter(x('mergeCell'))})
                footer = summary.find(x('headerFooter')).findtext(x('oddFooter'))
                self.assertIn('Planning estimate. US federal and Kansas taxes.', footer)
                options = {element.get('sqref'): element.findtext(x('formula1'))
                           for element in inputs.iter(x('dataValidation')) if element.get('type') == 'list'}
                self.assertEqual(options['D136:F136'], '"KS"')
                self.assertEqual(options['D137:F137'], '"Joint,Single"')
                self.assertEqual(options['D148:F148'], '"Yes,No"')
                xfs = read(package, 'xl/styles.xml').find(x('cellXfs'))
                inputs_styles = {cell.get('r'): xfs[int(cell.get('s', '0'))] for cell in inputs.iter(x('c'))}
                for row in (148, 149):
                    active_protection = inputs_styles[f'B{row}'].find(x('protection'))
                    self.assertTrue(active_protection is None or active_protection.get('locked', '1') == '1')
                    for column in 'DEF':
                        self.assertEqual(inputs_styles[f'{column}{row}'].find(x('protection')).get('locked'), '0')

            for reader in (load_scenario, load_state_runtime_scenario):
                with self.subTest(reader=reader.__name__), self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                    reader(preview)
            workbook = load_workbook(preview, read_only=True, keep_links=False)
            try:
                with self.assertRaisesRegex(ValueError, 'macro-free'):
                    _require_compatible_layout(workbook, multi_state_preflight=False, state_catalog_preflight=True)
            finally:
                workbook.close()

            base = {**COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'B132': 0, 'D8': 62, 'D9': 60, 'D10': 64,
                    'D53': 63, 'D98': 0, 'D101': 0, 'D116': 0, 'D117': 0, 'D127': 0, 'D128': 0,
                    'D136': 'KS', 'D137': 'Single', 'D148': 'Yes', 'D149': 0}
            scenarios = {
                'package-example': (None, quote('Single', 63, None, 50_000), 3752, 3825),
                'single': ({**base, 'D12': 50_000, 'D25': 8_000, 'D51': 8_000, 'D36': 42_000},
                           quote('Single', 63, None, 50_000), 3752, 3825),
                'joint': ({'B4': 2}, quote('MFJ', 67, 64, 65_000, 5000), 3100, 0),
                'unsupported': ({'D148': 'No'}, None, 0, 0),
            }
            saved = out / 'saved'
            saved.mkdir()
            for case, (overrides, state, federal, fica) in scenarios.items():
                with self.subTest(case=case):
                    source = out / f'{case}.xlsx'
                    if overrides is None:
                        source = preview
                    else:
                        prepare_xlsx(preview, source, {
                            'Inputs': overrides, 'Asset_Allocation': COMMON['Asset_Allocation'],
                            'Tax_Tables': {'B219': 1},
                        })
                    copy = recalculate(source, saved, out / f'{case}-profile', str(SOFFICE), 360)
                    with Workbook(copy) as book:
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                        self.assertEqual(book['Income_Targeting']['B6'].value, 0)
                        if state is None:
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertIn('residence', book['Inputs']['B129'].value)
                            self.assertIn(book['Projection']['AT6'].value, (None, ''))
                            self.assertIn(book['Cash_Flow']['N6'].value, (None, ''))
                            self.assertEqual(book['Summary']['B166'].value, 'Review the Kansas tax inputs.')
                            continue
                        self.assertEqual(book['Inputs']['B70'].value, 2)
                        self.assertEqual(book['Inputs']['B129'].value, 'OK')
                        self.assertEqual(book['Projection']['F6'].value, 'MFJ' if case == 'joint' else 'Single')
                        total = federal + fica + state.income_tax
                        draw = max(0, 42_000 + total - 50_000) if case == 'single' else 0
                        self.assertEqual(book['Cash_Flow']['L6'].value, 'Funded')
                        for sheet, checks in (
                            ('Projection', {'B6': 2027, 'AS6': state.taxable_income, 'AT6': state.income_tax,
                                            'AU6': 0, 'AR6': fica, 'AN6': federal, 'AV6': total, 'V6': draw}),
                            ('Cash_Flow', {'F6': 0, 'M6': total, 'N6': total, 'O6': 0, 'Q6': 0}),
                        ):
                            for address, expected in checks.items():
                                with self.subTest(sheet=sheet, address=address):
                                    self.assertAlmostEqual(book[sheet][address].value, expected, places=5)
                        self.assertIn(book['Projection']['AT7'].value, (None, ''))
                        self.assertIn('Kansas • 2027', book['Summary']['B6'].value)
                        expected_exemption = '$5,000.00' if case == 'joint' else '$0.00'
                        self.assertEqual(
                            book['Summary']['B166'].value,
                            f'Full-year Kansas residence • Yes   |   Kansas-exempt retirement • {expected_exemption}',
                        )
