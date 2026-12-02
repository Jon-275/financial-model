"""Qualify variable paired returns and inflation in the guarded Kansas cash ledger."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

from kansas_native_acceptance import VARIABLE_SETTINGS, references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.tax import TaxTables
import test_risk_kansas_standard_stresses as stresses
from test_risk_kansas_standard_stresses import ALLOCATION, INPUTS, SETTINGS, dated
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from xlsx_values import X, sheet_parts


FLAG = '--test-kansas-variable-cpi'
SCHEMA = 'workbook-kansas-variable-cpi-preview-v1'
SETUP = {**VARIABLE_SETTINGS, 'B29': 3}
JOINT = {**INPUTS, 'D137': 'Joint', 'D97': 2}


def tamper_formula(source: Path, target: Path, sheet_name: str, address: str, formula: str) -> None:
    """Create a disposable copy with one deliberately invalid formula."""
    with ZipFile(source) as previous, ZipFile(target, 'x', ZIP_DEFLATED) as output:
        part = sheet_parts(previous)[sheet_name]
        for entry in previous.infolist():
            data = previous.read(entry)
            if entry.filename == part:
                sheet = etree.fromstring(data)
                cell, = sheet.xpath('//*[local-name()="c" and @r=$address]', address=address)
                cell.find(X + 'f').text = formula
                data = etree.tostring(sheet)
            output.writestr(entry, data)


def tamper_index(source: Path, target: Path) -> None:
    """Change both linked values by corrupting their common market index input."""
    tamper_formula(source, target, 'Market_Paths', 'J8', '1.5')


class KansasVariableCpiTests(unittest.TestCase):
    def test_preview_mode_is_separate_from_fixed_and_native(self) -> None:
        """Require an explicit authoring mode for varying CPI."""
        files = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *files]).test_kansas_variable_cpi)
        self.assertFalse(_arguments(files).test_kansas_variable_cpi)
        for mode in ('--test-kansas-native-market', '--test-kansas-standard-stresses', '--test-single-native-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *files])

    @unittest.skipUnless(dated.SOFFICE, 'LibreOffice is required for Kansas variable-CPI parity')
    def test_period_prices_and_cash_reconcile(self) -> None:
        """Compare each active trial after real calculation and mutate one path index."""
        tax, divisors = references()
        reference = stresses.KansasStressTests()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = dated.ROOT / 'workbook/build-template.xlsx'
            plan, author, workbook = (folder / name for name in ('plan.json', 'author.xlsx', 'variable.xlsx'))
            for tool, args in (('model_plan', (FLAG, source, plan)), ('author_model', (plan, author)),
                               ('package_model', (source, plan, author, workbook))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, folder / 'with-macro.xlsm')
            out = folder / 'saved'
            out.mkdir()
            cases = (
                ('single-variable', INPUTS, 2, SETUP, False), ('joint-flexible', JOINT, 1003, SETUP, False),
                ('named-fixed', JOINT, 2205, SETUP, False), ('paired-fixed', INPUTS, 2, SETTINGS, False),
                ('invalid-index', INPUTS, 2, SETUP, True),
            )

            def recalc(case: tuple[str, dict, int, dict, bool]) -> Path:
                """Calculate one disposable path in its own profile."""
                name, inputs, code, settings, altered = case
                fixture = folder / f'{name}.xlsx'
                prepare_xlsx(workbook, fixture, {'Inputs': inputs, 'Risk_Settings': settings,
                                                'Risk_Trials': {'B3': code}, 'Asset_Allocation': ALLOCATION},
                             compact=True)
                if altered:
                    replaced = folder / 'incoherent.xlsx'
                    tamper_index(fixture, replaced)
                    fixture = replaced
                return recalculate(fixture, out, folder / (name + '-profile'), str(dated.SOFFICE), 360)

            with ThreadPoolExecutor(max_workers=2) as pool:
                for case, output in zip(cases, pool.map(recalc, cases), strict=True):
                    name, inputs, code, settings, altered = case
                    with self.subTest(name=name), Workbook(output) as book:
                        self.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                        self.assertIs(book['Kansas_Market_Receipt']['B5'].value, not altered)
                        if altered:
                            self.assertIsInstance(book['Trial_Projection']['AT6'].value, (int, float))
                            self.assertEqual(book['Trial_Projection']['H7'].value, 1.5)
                            self.assertIn(book['Trial_Projection']['AT7'].value, ('', None))
                            self.assertIn(book['Trial_Cash_Flow']['N7'].value, ('', None))
                        else:
                            self.check_trial(book, reference, tax, divisors, inputs, code, settings)
                            if name == 'joint-flexible':
                                self.assertGreater(book['Market_Paths']['AE9'].value, 10_000)

    def check_trial(self, book: Workbook, reference: stresses.KansasStressTests, tax: TaxTables, divisors: dict[int, float],
                    inputs: dict, code: int, settings: dict) -> None:
        """Compare yearly CPI, funding, tax and cash to a separate reference path."""
        base = reference.reference(tax, divisors, inputs, 0)
        expected = reference.reference(tax, divisors, inputs, code, base, market_settings=settings)
        self.assertEqual(book['Trial_Inputs']['B70'].value, 1 + len(expected))
        inflation = set()
        for row, statement in enumerate(expected, 6):
            for sheet, column, value, tolerance in statement.cells:
                address = f'{column}{row + (sheet == "Market_Paths")}'
                self.assertAlmostEqual(book[sheet][address].value, value, delta=tolerance,
                                       msg=f'{sheet}!{address}')
                if (sheet, column) == ('Market_Paths', 'F'):
                    inflation.add(value)
        variable = settings['B32'] == 1 and code <= 2000
        self.assertEqual(len(inflation), len(expected) if variable else 1)
