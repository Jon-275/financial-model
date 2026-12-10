"""Reconcile the signed brokerage preview over the standard stress catalog."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from fresh_risk_fixture import fresh_risk_workbook
from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.native_paths import MarketPath, NativeReturnModel
from risk_engine.paths import RiskInputs
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from test_risk_kansas_dated_settlement import ROOT, SOFFICE
from test_risk_kansas_invested_live_trial import JOINT, RISK, SINGLE, LegacyMedicare, reference, stage
from test_risk_kansas_standard_stresses import IDENTITY, MEANS, MIX, STOCK_SHOCKS, STRESS_CODES, VOLATILITIES
from workbook_recalc import recalculate
from xlsx_read import Workbook


FLAG = '--test-kansas-invested-stresses'
SCHEMA = 'workbook-kansas-invested-stresses-v1'
KANSAS_SINGLE = {**SINGLE, 'D8': 95, 'D10': 96, 'D25': 100_000, 'D26': 190_000, 'D37': 66_000,
                 'D51': 114_000, 'D52': 37_000, 'D53': 98, 'D67': 73, 'D87': 96}
KANSAS_JOINT = {**JOINT, **{key: KANSAS_SINGLE[key] for key in ('D8', 'D10', 'D25', 'D37', 'D51', 'D53', 'D67', 'D87')},
                'D9': 93, 'D26': 263_000, 'D52': 42_000}
PROFILES = {'single': KANSAS_SINGLE, 'joint': KANSAS_JOINT}
STRESS_SETTINGS = {**RISK, **{f'B{14+i}': rate for i, rate in enumerate(STOCK_SHOCKS)}}
REPRESENTATIVE = (2001, 2013, 2101, 2113, *range(2201, 2208))


def stressed_market(inputs: dict, code: int, settings: dict) -> MarketPath:
    """Generate the named after-retirement shock or inflation and longevity path."""
    end_age = max(inputs['D53'], {2203: 100, 2204: 105, 2205: 105}.get(code, 0))
    ages = tuple(range(inputs['D8'] + 1, end_age + 1))
    means = (.18, *MEANS[1:])
    model = NativeReturnModel(RiskInputs(means, (.25, *VOLATILITIES[1:]), IDENTITY, MIX, MIX))
    retirement = inputs['D10']
    if 2001 <= code <= 2013 or 2101 <= code <= 2113:
        shock = settings[f'B{14 + (code-1) % 100}']
        returns = model.sequence_path(ages, retirement, settings['B5'], shock, delay_years=max(0, ages[0] - retirement))
    elif code == 2205:
        lower = tuple(max(-1, rate - .02) for rate in means)
        sleeve = tuple(sum(weight * rate for weight, rate in zip(mix, lower, strict=True)) for mix in MIX)
        returns = (sleeve,) * len(ages)
    else:
        returns = model.baseline_path(ages, retirement)
    cpi = {2201: .04, 2202: .05, 2205: .05}.get(code, inputs['D14'])
    return MarketPath(returns, (cpi,) * len(ages))


def stress_references() -> tuple[TaxTables, dict[int, float], LegacyMedicare]:
    """Read the approved federal, Kansas, RMD and legacy Medicare assumptions."""
    taxes, _ = references()
    with Workbook(fresh_risk_workbook()) as workbook:
        cells = workbook['Tax_Tables']
        divisors = {age: cells[f'B{99 + age - 73}'].value for age in range(73, 106)}
        exact = LegacyMedicare(*(tuple(cells[f'{col}{row}'].value for row in range(start, start + 6))
                                for col, start in (('B', 182), ('B', 89), ('E', 89))))
    return taxes, divisors, exact


def check_case(unit: unittest.TestCase, book: Workbook, tables: TaxTables, divisors: dict[int, float],
               inputs: dict, code: int, settings: dict, medicare: LegacyMedicare) -> None:
    """Compare owner RMDs, returns, loss carry, funds and forecast date for each active row."""
    unit.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertEqual(book['Risk_Trials']['B7'].value, 'OK')
    base = reference(tables, inputs, 0, settings, divisors=divisors, medicare=medicare)
    market = stressed_market(inputs, code, settings)
    expected = reference(tables, inputs, code, settings, base, path=market, divisors=divisors, medicare=medicare)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, len(expected) + 1)
    for row, year in enumerate(expected, 6):
        for sheet, values, index in [('Trial_Projection', year.projection, row),
                                     ('Market_Paths', year.market, row + 1),
                                     ('Trial_Healthcare', {'AH': year.medical, 'L': year.surcharge}, row)]:
            for col, value in values.items():
                tolerance = 0 if col in ('A', 'B', 'C', 'D') else 1e-10 if col in ('F', 'G', 'H', 'J', 'AA', 'AB') else .011
                unit.assertAlmostEqual(book[sheet][f'{col}{index}'].value, value, delta=tolerance,
                                       msg=f'{sheet}!{col}{index}')
        projection = book['Trial_Projection']
        unit.assertEqual(projection[f'CM{row}'].value, 2027)
        unit.assertEqual(projection[f'CL{row}'].value, 'Published' if row == 6 else 'Nominal forecast')
    for r, year in enumerate(base, 6):
        for col in ('S', 'AE', 'AT', 'BC', 'BD', 'BW'):
            unit.assertAlmostEqual(book['Projection'][f'{col}{r}'].value, year.projection[col], delta=.011)
    unit.assertIn(book['Trial_Projection'][f'AT{6+len(expected)}'].value, ('', None))
    unit.assertAlmostEqual(book['Risk_Trials']['H7'].value, expected[-1].closing_portfolio, delta=.011)


class KansasInvestedStressTests(unittest.TestCase):
    def test_stress_mode_has_its_own_flag(self) -> None:
        """Keep the earlier live, annual and native modes exclusive."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_invested_stresses)
        for mode in ('--test-kansas-invested-live-trial', '--test-kansas-native-variable-cpi',
                     '--test-kansas-signed-brokerage', '--test-single-native-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *paths])

    def test_emitted_guards_read_the_trial_ledger(self) -> None:
        """Check the authored spending index, fiscal year and loss carry in ordinary and long rows."""
        with TemporaryDirectory() as temporary:
            plan = Path(temporary) / 'plan.json'
            result = run((executable, str(ROOT / 'tools/model_plan.py'), FLAG,
                          str(ROOT / 'workbook/build-template.xlsx'), str(plan)),
                         check=False, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            cells = json.loads(plan.read_text())['cells']
        projection = cells['Trial_Projection']
        self.assertIn('Market_Paths!G7', projection['G6'])
        self.assertIn('Market_Paths!J7', projection['H6'])
        self.assertIn('Trial_Inputs!$B$70', projection['B46'])
        for row, address, loss_row in ((7, 'BA125', 124), (46, 'BA4922', 4921)):
            with self.subTest(row=row):
                guard = cells['Trial_Funding_Calc'][address]
                self.assertIn(f'Trial_Projection!$G${row-1}*(1+Market_Paths!$F${row+1})', guard)
                self.assertIn(f'Market_Paths!$A${row+1}=Trial_Projection!$B${row}', guard)
                self.assertIn(f'Trial_Projection!$BW${row-1}=Trial_Funding_Calc!$AE${loss_row}', guard)

    @unittest.skipUnless(SOFFICE, 'Calc is required for the invested stress matrix')
    def test_invested_stresses(self) -> None:
        """Exercise both owner profiles, every named stress family and invalid market losses."""
        tables, divisors, medicare = stress_references()
        with TemporaryDirectory(dir=os.environ.get('KANSAS_INVESTED_STRESS_SCRATCH')) as temp:
            out = Path(temp)
            source = ROOT / 'workbook/build-template.xlsx'
            plan, author, candidate = (out / name for name in ('plan.json', 'author.xlsx', 'stress.xlsx'))
            for tool, args in (('model_plan', (FLAG, source, plan)), ('author_model', (plan, author)),
                               ('package_model', (source, plan, author, candidate))):
                result = run((executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(candidate)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(candidate, out/'unqualified.xlsm')
            saved = out / 'saved'
            saved.mkdir()
            codes = STRESS_CODES if os.environ.get('KANSAS_INVESTED_STRESS_MATRIX') == 'all' else REPRESENTATIVE
            cases = [(f'{profile}-{code}', inputs, code, STRESS_SETTINGS, False)
                     for profile, inputs in PROFILES.items() for code in codes]
            cases += [
                ('long-single-2204', SINGLE, 2204, STRESS_SETTINGS, False),
                ('worthless-sleeve', KANSAS_SINGLE, 2001, {**STRESS_SETTINGS, 'B14': -1}, True),
                ('wrong-end-age', {**KANSAS_JOINT, 'D9': 96}, 2204, STRESS_SETTINGS, True),
                ('unlisted-stress', KANSAS_SINGLE, 2208, STRESS_SETTINGS, True),
            ]

            def save(case: tuple[str, dict, int, dict, bool]) -> Path:
                """Calculate one fictional case in a separate Calc profile."""
                name, inputs, code, settings, _ = case
                path = out / f'{name}.xlsx'
                stage(candidate, path, inputs, code, settings)
                return recalculate(path, saved, out / f'{name}-profile', str(SOFFICE), 420)

            count = int(os.environ.get('KANSAS_INVESTED_STRESS_WORKERS', '2'))
            examples = {}
            with ThreadPoolExecutor(max_workers=count) as pool:
                for (name, inputs, code, settings, invalid), result in zip(cases, pool.map(save, cases), strict=True):
                    with self.subTest(name=name), Workbook(result) as book:
                        if invalid:
                            self.assertNotEqual(book['Risk_Trials']['B7'].value, 'OK')
                            self.assertIn(book['Risk_Trials']['H7'].value, ('', None))
                            self.assertIn(book['Trial_Projection']['AT6'].value, ('', None))
                        else:
                            check_case(self, book, tables, divisors, inputs, code, settings, medicare)
                            examples[name] = (
                                book['Market_Paths']['AA7'].value, book['Market_Paths']['AE8'].value,
                                book['Trial_Inputs']['B53'].value, book['Trial_Healthcare']['AH6'].value,
                            )
            if len(examples) == 2 * len(codes) + 1:
                self.assertEqual(examples['single-2001'][0], examples['single-2101'][0])
                self.assertEqual(examples['single-2001'][1], 0)
                self.assertGreater(examples['single-2101'][1], 0)
                self.assertEqual(examples['joint-2203'][2], 100)
                self.assertEqual(examples['joint-2205'][2], 105)
                self.assertEqual(examples['joint-2206'][3], 18_000)
                self.assertEqual(examples['joint-2207'][3], 25_000)
                self.assertEqual(examples['long-single-2204'][2], 105)
                with Workbook(saved / 'long-single-2204.xlsx') as long:
                    self.assertEqual(long['Trial_Inputs']['B70'].value, 42)
                    self.assertGreater(long['Trial_Healthcare']['L27'].value, 0)


if __name__ == '__main__':
    unittest.main()
