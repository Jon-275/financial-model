"""Compare the cloned Kansas trial and base plans to independent dated settlement."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from json import loads
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from model_plan import _arguments
from openpyxl.utils.cell import absolute_coordinate
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from state_policy import KANSAS_PLANNING_POLICY
import test_risk_kansas_dated_settlement as dated
from test_risk_kansas_full_horizon import SINGLE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


OPTION = '--test-kansas-live-trial'


class KansasLiveTrialTests(unittest.TestCase):
    def test_live_preview_is_explicit(self) -> None:
        """Keep other preview and native authoring contracts mutually exclusive."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([OPTION, *paths]).test_kansas_live_trial)
        for other in ('--test-kansas-full-horizon', '--test-state-catalog-runtime', '--test-single-filing-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([OPTION, other, *paths])

    @unittest.skipUnless(dated.SOFFICE, 'LibreOffice is required for Kansas live trial parity')
    def test_supported_live_trials_settle_and_market_capture_remains_disabled(self) -> None:
        """Match expected returns, fixed inflation, and age-105 longevity in the same quote flow."""
        with (TemporaryDirectory() as directory,
              Workbook(fresh_risk_workbook()) as approved):
            cells = {cell.coordinate: cell.value for row in approved['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
            taxes = TaxTables.from_cells(cells, state_policy=KANSAS_PLANNING_POLICY)
            divisors = {72: 27.4, **{age: cells[f'B{99 + age - 73}'] for age in range(73, 106)}}
            out = Path(directory)
            plan, author, preview = (out / name for name in ('plan.json', 'authored.xlsx', 'trial-preview.xlsx'))
            template = dated.ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (('model_plan', (OPTION, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, preview))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(preview) as packaged:
                self.assertNotIn('xl/vbaProject.bin', packaged.namelist())
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(preview)
            formulas = loads(plan.read_text(encoding='utf-8'))['cells']
            funding = formulas['Trial_Funding_Calc']
            trial_projection = formulas['Trial_Projection']
            self.assertEqual(trial_projection['CL4'], 'Kansas tax basis')
            self.assertEqual(trial_projection['CM4'], 'Kansas tax source year')
            self.assertEqual(trial_projection['CJ4'], 'Unpaid balance, today’s dollars')
            self.assertIn('Trial_Projection!$B$7=2028', funding['BA125'])
            source, = (address for address, value in funding.items() if value == '=Trial_Inputs!$B$149')
            self.assertIn(absolute_coordinate(source), funding['W125'])

            def calculate(name: str, inputs: dict, trial: int, variation: int = 0,
                          assets: dict | None = None) -> Path:
                """Recalculate a separate candidate with only declared literal edits."""
                source = out / f'{name}.xlsx'
                prepare_xlsx(preview, source, {
                    'Inputs': inputs, 'Risk_Settings': {'B31': variation, 'B32': 0}, 'Risk_Trials': {'B3': trial},
                    'Asset_Allocation': {**dated.COMMON['Asset_Allocation'], **(assets or {})},
                }, compact=True)
                return recalculate(source, saved, out / f'{name}-profile', str(dated.SOFFICE), 360)

            saved = out / 'saved'
            saved.mkdir()
            expected = {**SINGLE, 'D53': 73}
            cases = (
                ('expected', expected, 1, 0, None, expected, ''),
                ('inflation', dated.JOINT, 2201, 0, None, {**dated.JOINT, 'D14': .04}, ''),
                ('longevity', {**SINGLE, 'D53': 95}, 2204, 0, None, SINGLE, ''),
                ('unknown-trial', expected, 2, 0, None, None, 'Choose trial 1'),
                ('market-variation', expected, 1, 1, None, None, 'zero market variation'),
                ('retirement-cash', {**SINGLE, 'D10': 70, 'D53': 65, 'D149': 0}, 2204, 0,
                 {'B6': .10, 'B26': 0, 'B27': 0, 'B28': 0, 'B29': 0, 'B30': 1}, None, 'brokerage'),
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(calculate, *case[:5]) for case in cases]
                for case, job in zip(cases, jobs, strict=True):
                    name, inputs, _, _, _, trial_inputs, refusal = case
                    with self.subTest(name=name), Workbook(job.result()) as book:
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertIn(book['Market_Paths']['BB3'].value, (None, ''))
                        self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                        if refusal:
                            self.assertGreater(book['Inputs']['B70'].value, 0)
                            self.assertIn(refusal, book['Market_Paths']['AL4'].value)
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                            self.assertIn(book['Trial_Projection']['AT6'].value, (None, ''))
                            continue
                        self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                        verifier = dated.KansasDatedSettlementTests()
                        verifier.check_settlement(book, taxes, inputs, divisors=divisors)
                        self.assertIsNotNone(trial_inputs)
                        verifier.check_settlement(book, taxes, trial_inputs, divisors=divisors, trial=True)
