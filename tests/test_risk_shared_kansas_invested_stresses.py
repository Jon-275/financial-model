"""Independently reconcile the common Kansas invested standard stress catalog."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from fresh_risk_fixture import fresh_risk_workbook
from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.native_paths import MarketPath, NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from state_catalog import ORDERED_PREVIEW_MARKET_DISABLED
from state_filing_preview_acceptance import BASE_INPUTS
from test_risk_kansas_standard_stresses import IDENTITY, MEANS, MIX, STOCK_SHOCKS, STRESS_CODES, VOLATILITIES
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
import test_risk_shared_kansas_catalog as neighbors_oracle
import test_risk_shared_kansas_invested_annual as annual
import test_risk_shared_kansas_invested_trial as trial
import test_risk_shared_oregon_marketplace as oregon
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


FLAG = '--test-ordered-five-state-invested-stresses'
SCHEMA = 'retirement-risk-ordered-kansas-invested-stress-preview-v1'
SETTINGS = trial.SETUP | {f'B{14+index}': rate for index, rate in enumerate(STOCK_SHOCKS)}
SINGLE = annual.SINGLE | {'D88': 101}
JOINT = annual.JOINT | {'D52': 23_000, 'D88': 101}
LONG_SINGLE = SINGLE | {'D26': 340_000, 'D37': 135_000, 'D52': 99_000, 'D88': 105}
LONG_JOINT = JOINT | {'D26': 600_000, 'D37': 222_000, 'D52': 175_000, 'D88': 105}
STANDARD = {f'{profile}-{code}': (inputs, code)
            for profile, inputs in (('single', SINGLE), ('joint', JOINT)) for code in STRESS_CODES}
LONG = {'long-single-2204': (LONG_SINGLE, 2204), 'long-joint-2205': (LONG_JOINT, 2205)}
CASES = STANDARD | LONG
REPRESENTATIVE = (2001, 2013, 2101, 2113, *range(2201, 2208))


class Refused(NamedTuple):
    """A deliberately changed opening, fiscal input, or standard path."""

    inputs: dict
    code: int
    reason: str
    first_row: int
    settings: dict = SETTINGS


REFUSED = {
    'unlisted': Refused(SINGLE, 2208, 'Enter a listed trial number', 6),
    'spouse-over-stress-age': Refused(JOINT | {'D9': 65}, 2204, 'Check ages and survivor settings', 6),
    'worthless-sleeve': Refused(SINGLE, 2001, 'Check the trial return', 6, SETTINGS | {'B14': -1}),
    'wrong-stress-carry': Refused(LONG_SINGLE, 2204, 'Check the trial return', 8),
}


def stress_cases(profile: str | None, *, full: bool = False) -> tuple[str, ...]:
    """Select one complete CI filing profile or the existing local workload."""
    if profile not in (None, 'single', 'joint'):
        raise ValueError('Choose a single or joint Kansas stress profile.')
    filing = profile.title() if profile is not None else None
    accepted = (
        name for name, (inputs, code) in (*LONG.items(), *STANDARD.items())
        if (filing is None or inputs['D137'] == filing)
        and (full or filing is not None or name in LONG or code in REPRESENTATIVE)
    )
    refused = (name for name, case in REFUSED.items() if filing is None or case.inputs['D137'] == filing)
    return (*accepted, *refused)


def stress_path(inputs: dict, code: int, settings: dict) -> MarketPath:
    """Reproduce the named early loss, inflation or longevity shock from #226."""
    end = max(inputs['D53'], {2203: 100, 2204: 105, 2205: 105}.get(code, 0))
    ages = tuple(range(inputs['D8'] + 1, end + 1))
    means = (.18, *MEANS[1:])
    model = NativeReturnModel(RiskInputs(means, (.25, *VOLATILITIES[1:]), IDENTITY, MIX, MIX))
    retirement = inputs['D10']
    if 2001 <= code <= 2013 or 2101 <= code <= 2113:
        shock = settings[f'B{14 + (code-1) % 100}']
        returns = model.sequence_path(ages, retirement, settings['B5'], shock)
    elif code == 2205:
        lower = tuple(max(-1, rate - .02) for rate in means)
        returns = (tuple(sum(weight * rate for weight, rate in zip(mix, lower, strict=True)) for mix in MIX),) * len(ages)
    else:
        returns = model.baseline_path(ages, retirement)
    price_change = {2201: .04, 2202: .05, 2205: .05}.get(code, inputs['D14'])
    return MarketPath(returns, (price_change,) * len(ages))


def oracle() -> tuple[TaxTables, annual.StressCosts]:
    """Use the approved fiscal tables for RMDs and legacy Medicare thresholds."""
    taxes, _ = references()
    with Workbook(fresh_risk_workbook()) as workbook:
        cells = workbook['Tax_Tables']
        divisors = {age: cells[f'B{99 + age - 73}'].value for age in range(73, 106)}
        medicare = tuple(tuple(cells[f'{col}{row}'].value for row in range(start, start + 6))
                         for col, start in (('B', 182), ('B', 89), ('E', 89)))
    return taxes, annual.StressCosts(0, divisors, *medicare)


def check_stress(unit: TestCase, book: Workbook, name: str, tables: TaxTables, costs: annual.StressCosts) -> int:
    """Reconcile each cash year and confirm the selected path remains macro-free."""
    inputs, code = CASES[name]
    path = stress_path(inputs, code, SETTINGS)
    horizon = len(path.inflation)
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertIsNone(book['Risk_Data']['BB3'].value)
    unit.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual(book['Trial_Inputs']['B70'].value, horizon + 1)
    unit.assertEqual(book['Risk_Trials']['B3'].value, code)
    unit.assertEqual(book['Risk_Trials']['B7'].value, 'OK')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 1)
    unit.assertIsNone(book['Risk_Trials']['A8'].value)
    unit.assertIs(book['Kansas_Market_Receipt']['B5'].value, True)
    unit.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
    baseline = annual.check_settlement(unit, book, tables, inputs, threshold_witness=False, stress=costs)
    guardrail = Guardrail(SETTINGS['B6'], SETTINGS['B7'], SETTINGS['B8']) if 2101 <= code <= 2113 else None
    settled = annual.check_settlement(unit, book, tables, inputs, path=path, policy=guardrail, baseline=baseline,
                                      threshold_witness=code == 2201, stress=costs._replace(code=code))
    unit.assertAlmostEqual(book['Risk_Trials']['H7'].value, settled[-1], delta=.011)
    projection = book['Trial_Projection']
    for row in range(6, 6 + horizon):
        unit.assertIs(projection[f'CO{row}'].value, True)
        unit.assertEqual(projection[f'CM{row}'].value, 2027)
        unit.assertEqual(projection[f'CL{row}'].value, 'Published' if row == 6 else 'Nominal forecast')
    unit.assertIsNone(projection[f'AT{6 + horizon}'].value)
    if name in LONG:
        unit.assertEqual(projection[f'C{5 + horizon}'].value, 105)
        first_rmd = next(projection[f'C{row}'].value for row in range(6, 6 + horizon) if projection[f'S{row}'].value > 0)
        first_charge = next(projection[f'C{row}'].value for row in range(6, 6 + horizon)
                            if book['Trial_Healthcare'][f'L{row}'].value > 0)
        unit.assertEqual((first_rmd, first_charge), (73, 69) if name == 'long-single-2204' else (75, 71))
    return horizon


def stage(workbook: Path, target: Path, name: str) -> None:
    """Copy the exact shared authoring file and enter the fixture's literal facts."""
    if name not in REFUSED:
        inputs, code = CASES[name]
        prepare_xlsx(workbook, target, trial.fixture(inputs, code, SETTINGS), compact=False)
        return
    case = REFUSED[name]
    if name == 'wrong-stress-carry':
        with TemporaryDirectory() as folder:
            raw = Path(folder) / 'raw.xlsx'
            prepare_xlsx(workbook, raw, trial.fixture(case.inputs, case.code, case.settings), compact=False)
            tamper_formula(raw, target, 'Trial_Projection', 'BW7', '100000')
    else:
        prepare_xlsx(workbook, target, trial.fixture(case.inputs, case.code, case.settings), compact=False)


class SharedKansasInvestedStressTests(TestCase):
    def test_separate_private_mode(self) -> None:
        """Keep the selected-stress preview out of the prior compiler and native modes."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_ordered_five_state_invested_stresses)
        for other in ('--test-ordered-five-state-invested-trial', '--test-ordered-five-state-invested-annual',
                      '--test-ordered-state-catalog-marketplace-native', '--test-ordered-five-state-receipt-preflight'):
            with self.subTest(mode=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, other, *paths])

    def test_stress_worksets_cover_every_selector(self) -> None:
        """Partition all standard, extended and refused cases between the two CI jobs."""
        codes = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
        single = ('long-single-2204', *(f'single-{code}' for code in codes),
                  'unlisted', 'worthless-sleeve', 'wrong-stress-carry')
        joint = ('long-joint-2205', *(f'joint-{code}' for code in codes), 'spouse-over-stress-age')
        self.assertEqual(stress_cases('single'), single)
        self.assertEqual(stress_cases('joint'), joint)
        self.assertCountEqual(stress_cases(None, full=True), (*single, *joint))
        self.assertEqual(stress_cases(None), (*LONG, *(name for name, (_, code) in STANDARD.items()
                                                      if code in REPRESENTATIVE), *REFUSED))
        with self.assertRaisesRegex(ValueError, 'Kansas stress profile'):
            stress_cases('singl')

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for the common Kansas stress catalog')
    def test_shared_standard_stresses(self) -> None:
        """Exercise the requested profiles, closed inputs and neighboring-state guard."""
        profile = environ.get('SHARED_KANSAS_STRESS_PROFILE')
        all_cases = stress_cases(profile, full=environ.get('SHARED_KANSAS_STRESS_MATRIX') == 'all')
        tables, costs = oracle()
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            candidate = build(folder / 'candidate', FLAG)
            earlier = build(folder / 'seeded', trial.FLAG) if profile != 'single' else None
            with ZipFile(candidate) as package:
                self.assertNotIn('xl/vbaProject.bin', package.namelist())
            with self.assertRaisesRegex(ScenarioError, 'ordered|catalog'):
                load_scenario(candidate)
            for options, expected in (({}, 'ordered input layout'),
                                      ({'state_catalog_preflight': True}, 'macro-free'),
                                      ({'ordered_catalog_marketplace': True}, 'matching private shared native')):
                with self.assertRaisesRegex(ValueError, expected):
                    package_macro(candidate, folder/'rejected.xlsm', **options)
            self.assertFalse((folder/'rejected.xlsm').exists())

            def recalc(name: str) -> Path:
                """Use a fresh profile and avoid sharing the writable starting file."""
                out = folder / name
                out.mkdir()
                draft, saved = out / 'input.xlsx', out / 'saved'
                saved.mkdir()
                stage(candidate, draft, name)
                return recalculate(draft, saved, out/'profile', str(SOFFICE), 360)

            inactive = {state: {'Inputs': {**BASE_INPUTS, 'D136': state, 'D137': 'Single', 'D11': 1},
                                'Risk_Trials': {'B3': 1}} for state in ('CA', 'FL', 'TX')}
            inactive['OR'] = oregon.fixture('Single')
            workers = int(environ.get('SHARED_KANSAS_STRESS_WORKERS', '2'))
            with ThreadPoolExecutor(workers) as pool:
                active = {name: pool.submit(recalc, name) for name in all_cases}
                neighbors = {
                    state: (pool.submit(calculate, earlier, folder, f'{state}-before', edits, compact=False),
                            pool.submit(calculate, candidate, folder, f'{state}-after', edits, compact=False))
                    for state, edits in inactive.items()
                } if earlier is not None else {}
                years = 0
                for name, pending in active.items():
                    with self.subTest(name=name), Workbook(pending.result()) as book:
                        if name in REFUSED:
                            case = REFUSED[name]
                            trial.check_withheld(self, book, case.reason, case.first_row, scan=True)
                        else:
                            years += check_stress(self, book, name, tables, costs)
                for state, (before, after) in neighbors.items():
                    with self.subTest(state=state):
                        neighbors_oracle.SharedKansasCatalogTests.check_neighbor(self, before.result(), after.result())
            self.assertGreater(years, 82)
            accepted_count = sum(name not in REFUSED for name in all_cases)
            print(f'Reconciled {accepted_count} Kansas stress cases across {years} fiscal years.',
                  flush=True)


def main() -> None:
    """Stage or verify the selected fictional desktop stress."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=(*CASES, *REFUSED))
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = parser.parse_args()
    if args.stage:
        stage(args.stage, args.workbook, args.case)
        return
    with Workbook(args.workbook) as book:
        if args.case in REFUSED:
            case = REFUSED[args.case]
            trial.check_withheld(TestCase(), book, case.reason, case.first_row, scan=True)
        else:
            years = check_stress(TestCase(), book, args.case, *oracle())
            print(f'Passed {years} Kansas stress years for {args.case}.')


if __name__ == '__main__':
    main()
