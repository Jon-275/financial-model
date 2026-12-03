"""Qualify the separate Kansas variable-inflation batch contract."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from kansas_annual_preview import configure_live_trial
from kansas_native_acceptance import ALLOCATION, CASES, dated
from model_plan import _arguments
from package_macro import _runner_source, package_macro, verify_project
from test_risk_kansas_variable_cpi import SETUP, tamper_formula, tamper_index
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


FLAG = '--test-kansas-native-variable-cpi'
SCHEMA = 'retirement-risk-native-ks-v2'


class KansasVariableNativeTests(unittest.TestCase):
    def test_standalone_native_compiler_emits_the_trial_guards(self) -> None:
        """Keep the standalone native editor wired to its own fields and horizon."""
        cells = {}
        author = SimpleNamespace(put=lambda sheet, address, value, style=None: cells.update({(sheet, address): value}))
        configure_live_trial(author, '="OK"', with_market_receipt=True, standard_codes='OR(B3=0,B3=1)',
                             native=True, variable_cpi=True)
        inspection = cells['Market_Paths', 'AL4']
        for guard in ('$F$3>Inputs!B8', 'Trial_Inputs!$B$149=Inputs!$B$149',
                      'Inputs!B25=Inputs!B51', 'Risk_Settings!$B$32=1'):
            self.assertIn(guard, inspection)
        self.assertNotIn(('Market_Paths', 'AL3'), cells)

    def test_variable_runtime_uses_separate_workbook_and_runner_mode(self) -> None:
        """Guard against pairing the variable candidate with a fixed or preview build."""
        files = ['source.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *files]).test_kansas_native_variable_cpi)
        for mode in ('--test-kansas-native-market', '--test-kansas-variable-cpi'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *files])
        with self.assertRaisesRegex(ValueError, 'Kansas'):
            _runner_source(False, None, kansas_market_preflight=True, kansas_variable_cpi_preflight=True)
        source = _runner_source(False, None, kansas_variable_cpi_preflight=True)
        self.assertIn(f'"{SCHEMA}"', source)
        self.assertIn('"native-risk-ks-v2|"', source)
        self.assertIn('RequireKansasTrialYears book', source)
        self.assertIn('"retirement-risk-native-ks-v1"', _runner_source(False, None, kansas_market_preflight=True))

    @unittest.skipUnless(dated.SOFFICE, 'LibreOffice is required for the Kansas fiscal capture checks')
    def test_versioned_receipt_withholds_capture_when_linked_index_is_wrong(self) -> None:
        """Check actual guarded capture cells in both good and incoherent disposable copies."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            source = dated.ROOT / 'workbook/build-template.xlsx'
            plan, author, draft = (folder / name for name in ('plan.json', 'author.xlsx', 'variable.xlsx'))
            for tool, args in (('model_plan', (FLAG, source, plan)), ('author_model', (plan, author)),
                               ('package_model', (source, plan, author, draft))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ValueError, 'reviewed Kansas workbook'):
                package_macro(draft, folder / 'wrong.xlsm', kansas_market_preflight=True)

            case = folder / 'joint.xlsx'
            inputs, _ = CASES['joint-2']
            prepare_xlsx(draft, case, {'Inputs': inputs, 'Risk_Settings': {**SETUP, 'B29': 5},
                                      'Asset_Allocation': ALLOCATION, 'Risk_Trials': {'B3': 1003}})
            macro = case.with_suffix('.xlsm')
            package_macro(case, macro, kansas_variable_cpi_preflight=True)
            verify_project(macro, kansas_variable_cpi_preflight=True)

            out = folder / 'saved'
            out.mkdir()
            missing_household = folder / 'missing-household-link.xlsx'
            tamper_formula(case, missing_household, 'Kansas_Market_Receipt', 'H122', '0')
            with self.assertRaisesRegex(ValueError, 'altered fiscal receipt at Kansas_Market_Receipt!H122'):
                package_macro(missing_household, folder / 'missing-household-link.xlsm',
                              kansas_variable_cpi_preflight=True)
            corrupted = folder / 'incoherent.xlsx'
            tamper_index(case, corrupted)
            with self.assertRaisesRegex(ValueError, 'altered calendar'):
                package_macro(corrupted, folder / 'corrupt.xlsm', kansas_variable_cpi_preflight=True)
            bypass = folder / 'missing-fiscal-check.xlsx'
            tamper_formula(case, bypass, 'Trial_Funding_Calc', 'BA125', '"Kansas case ready"')
            with self.assertRaisesRegex(ValueError, 'funding check no longer follows trial year 7'):
                package_macro(bypass, folder / 'bypass.xlsm', kansas_variable_cpi_preflight=True)
            for file, valid in ((case, True), (corrupted, False)):
                with self.subTest(file=file.name):
                    saved = recalculate(file, out, folder / (file.stem + '-profile'), str(dated.SOFFICE), 360)
                    with Workbook(saved) as book:
                        receipt = book['Kansas_Market_Receipt']
                        self.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
                        self.assertEqual(receipt['H1'].value, 'kansas-market-receipt-v2')
                        self.assertEqual(tuple(receipt[f'{column}16'].value for column in 'EFGH'),
                                         tuple(SETUP[f'B{row}'] for row in range(33, 37)))
                        self.assertEqual(tuple(receipt[f'{column}122'].value for column in 'EFGH'),
                                         tuple(inputs[f'D{row}'] for row in (9, 52, 87, 88)))
                        self.assertIs(receipt['B5'].value, valid)
                        self.assertEqual(book['Risk_Trials']['C7'].value, int(valid))
                        if valid:
                            self.assertAlmostEqual(book['Market_Paths']['AE9'].value, 10022.523798355, delta=.01)
                        else:
                            self.assertEqual(book['Trial_Projection']['H7'].value, 1.5)
                            self.assertIn(book['Trial_Cash_Flow']['N7'].value, ('', None))
