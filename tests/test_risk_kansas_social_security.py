"""Reconcile the annual and paired Kansas treatment of new Social Security income."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.tax import TaxTables
import test_risk_kansas_standard_stresses as stresses
from test_risk_kansas_variable_cpi import SETUP
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


FLAG = '--test-kansas-social-security'
SCHEMA = 'workbook-kansas-social-security-preview-v1'
SINGLE = {**stresses.INPUTS, 'D8': 64, 'D9': 0, 'D10': 65, 'D44': 24_000, 'D45': 67, 'D53': 68,
          'D25': 10_000, 'D26': 350_000, 'D37': 55_000, 'D51': 10_000,
          'D52': 15_000, 'D87': 65, 'D88': 125, 'D149': 5_000}
JOINT = {**SINGLE, 'D137': 'Joint', 'D9': 62, 'D44': 36_000, 'D37': 90_000, 'D52': 27_000, 'D149': 7_000,
         'D97': 2}
LOW = {**SINGLE, 'D44': 15_000, 'D52': 12_000, 'D37': 20_000, 'D25': 100_000, 'D51': 100_000}


def published_inclusion(benefits: float, ordinary_income: float, *, single: bool) -> float:
    """Compute IRS Publication 915 Worksheet 1 for the witness's income categories."""
    low, high = (25_000, 34_000) if single else (32_000, 44_000)
    after_base = max(0, ordinary_income + benefits / 2 - low)
    half = min(benefits / 2, .5 * min(after_base, high - low))
    return min(.85 * benefits, half + .85 * max(0, after_base - (high - low)))


class KansasSocialSecurityTests(unittest.TestCase):
    def test_federal_worksheet_example(self) -> None:
        """Check the independently coded inclusion against Publication 915 Example 1."""
        self.assertEqual(published_inclusion(5980, 28_990, single=True), 2990)
        self.assertEqual(published_inclusion(24_000, 100_000, single=True), 20_400)
        self.assertEqual(published_inclusion(20_000, 22_000, single=False), 0)

    def test_new_scope_is_explicit(self) -> None:
        """Keep the existing annual and native authoring modes separate."""
        files = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *files]).test_kansas_social_security)
        self.assertFalse(_arguments(files).test_kansas_social_security)
        for mode in ('--test-kansas-native-market', '--test-kansas-native-variable-cpi',
                     '--test-kansas-variable-cpi', '--test-single-native-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *files])

    @unittest.skipUnless(stresses.dated.SOFFICE, 'Calc is required for Kansas Social Security parity')
    def test_federal_inclusion_and_kansas_subtraction(self) -> None:
        """Check base and trial cash, federal inclusion and the separate state taxable base."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            source = stresses.dated.ROOT / 'workbook/build-template.xlsx'
            plan, author, workbook = (folder / name for name in ('plan.json', 'author.xlsx', 'social.xlsx'))
            for tool, args in (('model_plan', (FLAG, source, plan)), ('author_model', (plan, author)),
                               ('package_model', (source, plan, author, workbook))):
                result = run((executable, str(stresses.dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, folder / 'unsupported.xlsm')
            out = folder / 'saved'
            out.mkdir()
            types = (
                ('single-variable', SINGLE, 2, SETUP, True),
                ('joint-flexible', JOINT, 1003, SETUP, True),
                ('single-untaxed', LOW, 2, stresses.SETTINGS, False),
            )
            rejected = (
                ('before-retirement', {**SINGLE, 'D45': 65}, 2, SETUP, False),
                ('joint-under-age', {**JOINT, 'D9': 58}, 1003, SETUP, False),
                ('fractional-age', {**SINGLE, 'D45': 67.5}, 2, SETUP, False),
            )

            def solve_case(case: tuple[str, dict, int, dict, bool]) -> Path:
                """Recalculate one disposable workbook with the real selected trial."""
                name, inputs, code, settings, _ = case
                draft = folder / f'{name}.xlsx'
                prepare_xlsx(workbook, draft, {'Inputs': inputs, 'Risk_Settings': settings,
                                             'Asset_Allocation': stresses.ALLOCATION, 'Risk_Trials': {'B3': code}},
                             compact=True)
                return recalculate(draft, out, folder / (name + '-profile'), str(stresses.dated.SOFFICE), 360)

            tax, divisors = references()
            cases = types + rejected
            with ThreadPoolExecutor(max_workers=2) as pool:
                for case, saved in zip(cases, pool.map(solve_case, cases), strict=True):
                    name, inputs, code, settings, taxable = case
                    with self.subTest(name=name), Workbook(saved) as book:
                        self.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        if case in rejected:
                            self.assertIn('retirement benefit', book['Inputs']['B129'].value)
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                            self.assertIn(book['Projection']['N6'].value, ('', None))
                            self.assertIn(book['Trial_Projection']['AT6'].value, ('', None))
                        else:
                            receipt = book['Kansas_Market_Receipt']
                            self.assertIs(receipt['B5'].value, True)
                            self.assertEqual((receipt['E16'].value, receipt['F16'].value), (inputs['D44'], inputs['D45']))
                            self.check_case(book, tax, divisors, inputs, code, settings, taxable)

    def check_case(self, book: Workbook, tax: TaxTables, divisors: dict[int, float], inputs: dict,
                   code: int, settings: dict, taxable: bool) -> None:
        """Compare both settlements and test the formula that removes the federal inclusion."""
        model = stresses.KansasStressTests()
        base = model.reference(tax, divisors, inputs, 0)
        trial = model.reference(tax, divisors, inputs, code, base, market_settings=settings)
        for prefix, years in (('', base), ('Trial_', trial)):
            for row, year in enumerate(years, 6):
                for sheet, column, value, tolerance in year.cells:
                    if not prefix and sheet in ('Market_Paths', 'Trial_Healthcare'):
                        continue
                    name = sheet if prefix else sheet.removeprefix('Trial_')
                    observed_column = 'CJ' if not prefix and sheet == 'Trial_Projection' and column == 'CM' else column
                    address = f'{observed_column}{row + (sheet == "Market_Paths")}'
                    actual = book[name][address].value
                    self.assertIsInstance(actual, (int, float), f'{name}!{address} should contain a numeric settlement.')
                    self.assertAlmostEqual(actual, value, delta=tolerance, msg=f'{name}!{address}')
                ledger = book[prefix + 'Projection']
                social, pension, draw, inclusion, agi, state_base = (
                    ledger[f'{column}{row}'].value for column in ('N', 'O', 'W', 'AI', 'AK', 'AS'))
                single = inputs['D137'] == 'Single'
                self.assertAlmostEqual(inclusion, published_inclusion(social, pension + draw, single=single), delta=.011)
                self.assertAlmostEqual(agi, pension + draw + inclusion, delta=.011)
                age = ledger[f'C{row}'].value
                spouse = ledger[f'D{row}'].value
                deduction = 3605 + 850 * (age >= 65) if single else 8240 + 700 * ((age >= 65) + (spouse >= 65))
                exempt = inputs['D149'] * ledger[f'G{row}'].value
                expected = max(0, pension + draw - exempt - deduction - (9160 if single else 18320))
                self.assertAlmostEqual(state_base, expected, delta=.011)
                first_band = 23_000 if single else 46_000
                state_tax = .052 * min(expected, first_band) + .0558 * max(0, expected - first_band)
                self.assertAlmostEqual(ledger[f'AT{row}'].value, state_tax, delta=.011)
                if age < inputs['D45']:
                    self.assertEqual((social, inclusion), (0, 0))
                else:
                    self.assertGreater(social, 0)
                    self.assertEqual(inclusion > 0, taxable)
                    if taxable and age == inputs['D45']:
                        self.assertGreater(draw, 0)
                        self.assertGreater(inclusion, published_inclusion(social, pension, single=single))
                        self.assertGreater(state_base, 0)
