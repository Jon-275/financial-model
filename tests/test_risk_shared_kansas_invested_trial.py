"""Independently reconcile the private shared seeded Kansas inspection."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from xml.etree.ElementTree import iterparse
from zipfile import ZipFile

from funding_search import ROWS
from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.native_paths import MarketPath, NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from state_catalog import ORDERED_PREVIEW_MARKET_DISABLED
from state_filing_preview_acceptance import BASE_INPUTS
from test_risk_kansas_standard_stresses import IDENTITY, MEANS, MIX, SETTINGS, VOLATILITIES
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
import test_risk_shared_kansas_catalog as neighbors_oracle
import test_risk_shared_kansas_invested_annual as annual
import test_risk_shared_oregon_marketplace as oregon
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, sheet_parts


FLAG = '--test-ordered-five-state-invested-trial'
SCHEMA = 'retirement-risk-ordered-kansas-invested-trial-preview-v1'
SETUP = {**SETTINGS, 'B29': 5, 'B32': 1, 'B33': .015, 'B34': .5, 'B35': -.02, 'B36': .10}
CASES = {
    'single': (annual.SINGLE, 2, SETUP, True),
    'joint': ({**annual.JOINT, 'D52': 23_000}, 1002, SETUP, True),
    'flexible': (annual.JOINT, 1004, SETUP, False),
    'fixed-cpi': (annual.SINGLE, 2, {**SETUP, 'B32': 0}, False),
}


def fixture(inputs: dict, code: int, settings: dict) -> dict:
    """Stage a scoped fictional household and a reproducible seeded market."""
    edits = annual.fixture(inputs)
    edits['Risk_Trials']['B3'] = code
    edits['Risk_Settings'] = settings.copy()
    edits['Asset_Allocation'] = {**edits['Asset_Allocation'], 'C6': .25}
    return edits


def seeded_path(inputs: dict, code: int, settings: dict) -> MarketPath:
    """Independently reconstruct the seeded market for either spending policy."""
    markets = NativeReturnModel(RiskInputs((.18, *MEANS[1:]), (.25, *VOLATILITIES[1:]), IDENTITY, MIX, MIX))
    return markets.market_path(tuple(range(inputs['D8'] + 1, inputs['D53'] + 1)), inputs['D10'],
                               settings['B30'], (code - 1) % 1000, settings['B31'], settings['B9'],
                               inflation=inputs['D14'], vary_inflation=settings['B32'] == 1,
                               inflation_sd=settings['B33'], persistence=settings['B34'],
                               lower=settings['B35'], upper=settings['B36'])


def check_inspection(unit: TestCase, book: Workbook, tables: TaxTables, inputs: dict, code: int,
                     settings: dict, threshold: bool) -> None:
    """Compare every fiscal year and the inspected closing portfolio."""
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertIsNone(book['Risk_Data']['BB3'].value)
    unit.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 5)
    unit.assertEqual(book['Market_Paths']['J3'].value, 'OK')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 1)
    unit.assertEqual(book['Risk_Trials']['B7'].value, 'OK')
    unit.assertIsNone(book['Risk_Trials']['A8'].value)
    unit.assertIs(book['Kansas_Market_Receipt']['B5'].value, True)
    unit.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
    path = seeded_path(inputs, code, settings)
    baseline = annual.check_settlement(unit, book, tables, inputs, threshold_witness=False)
    guardrail = Guardrail(settings['B6'], settings['B7'], settings['B8']) if code > 1000 else None
    settled = annual.check_settlement(unit, book, tables, inputs, path=path, policy=guardrail, baseline=baseline,
                                      threshold_witness=threshold)
    unit.assertAlmostEqual(book['Risk_Trials']['H7'].value, settled[-1], delta=.011)
    if code == 1004:
        unit.assertGreater(book['Market_Paths']['AE10'].value, 0)
    for row in range(6, 10):
        unit.assertIs(book['Trial_Projection'][f'CN{row}'].value, True)


def check_withheld(unit: TestCase, book: Workbook, reason: str, row: int, *, scan: bool = False) -> None:
    """Keep a rejected trial out of the selected results while preserving the base plan."""
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertIsInstance(book['Projection']['AT8'].value, (int, float))
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertIn(reason, book['Risk_Trials']['B7'].value)
    unit.assertIsNone(book['Risk_Trials']['H7'].value)
    through = max(10, 5 + book['Trial_Inputs']['B70'].value)
    for affected in range(row, through):
        unit.assertIsNone(book['Trial_Projection'][f'AT{affected}'].value)
    if scan:
        for sheet in ('Trial_Projection', 'Trial_Cash_Flow', 'Trial_Checks', 'Trial_Roth_Access',
                      'Trial_Healthcare', 'Trial_Funding_Calc', 'Market_Paths'):
            broken = [(cell.coordinate, cell.value) for group in book[sheet].iter_rows()
                      for cell in group if cell.data_type == 'e']
            unit.assertEqual(broken, [], sheet)


class SharedKansasInvestedTrialTests(TestCase):
    def test_separate_private_mode(self) -> None:
        """Select one macro-free mode without enabling an existing writer."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_ordered_five_state_invested_trial)
        for mode in ('--test-ordered-state-catalog-marketplace-native', '--test-ordered-five-state-invested-annual',
                     '--test-ordered-five-state-receipt-preflight', '--test-single-native-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *paths])

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for shared Kansas inspection verification')
    def test_seeded_trial_and_other_states(self) -> None:
        """Reprice signed carry and benefits, then reject corrupt and unsupported paths."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            candidate = build(root/'invested-trial', FLAG)
            previous = build(root/'invested-annual', annual.FLAG)
            with ZipFile(candidate) as package:
                self.assertNotIn('xl/vbaProject.bin', package.namelist())
                funding_part = sheet_parts(package)['Trial_Funding_Calc']
                local_shared_group = False
                for name in package.namelist():
                    if name.startswith('xl/worksheets/sheet') and name.endswith('.xml'):
                        with package.open(name) as worksheet:
                            for _, item in iterparse(worksheet, events=('end',)):
                                if item.tag.endswith('}f'):
                                    self.assertLessEqual(len(item.text or ''), 8192, name)
                                    if name == funding_part and item.get('ref') == f'H2:H{ROWS + 1}':
                                        local_shared_group = item.get('t') == 'shared'
                                item.clear()
                self.assertTrue(local_shared_group)
            with self.assertRaisesRegex(ScenarioError, 'ordered|catalog'):
                load_scenario(candidate)
            for options, expected in (({}, 'ordered input layout'),
                                      ({'state_catalog_preflight': True}, 'macro-free'),
                                      ({'ordered_catalog_marketplace': True}, 'matching private shared native')):
                with self.assertRaisesRegex(ValueError, expected):
                    package_macro(candidate, root/'refused.xlsm', **options)
            self.assertFalse((root/'refused.xlsm').exists())
            receipt_ranges = {'KansasLiveReceipt': '$E$9:$H$122', 'KansasSavedReceipt': '$J$9:$M$122'}
            for path in (candidate, previous):
                names = loads(path.with_name('plan.json').read_text())['native_names']['Kansas_Market_Receipt']
                for name, expected in receipt_ranges.items():
                    self.assertEqual(names[name], expected)
            settings = SETUP
            unsupported = {'stress': (2201, 'Choose a seeded Kansas pair'),
                           'out-of-pair': (6, 'Enter a listed trial number')}
            inactive = {state: {'Inputs': {**BASE_INPUTS, 'D136': state, 'D137': 'Single', 'D11': 1},
                                'Risk_Trials': {'B3': 1}} for state in ('CA', 'FL', 'TX')}
            inactive['OR'] = oregon.fixture('Single')
            tables, _ = references()
            raw = root/'intact.xlsx'
            prepare_xlsx(candidate, raw, fixture(annual.SINGLE, 2, settings), compact=False)
            altered = {'bad-year': ('Market_Paths', 'A8', '2037', 7),
                       'bad-return': ('Market_Paths', 'AA8', '-1', 7),
                       'bad-index': ('Market_Paths', 'J8', '1.5', 7),
                       'bad-carry': ('Trial_Projection', 'BW7', '100000', 8),
                       'bad-basis': ('Trial_Projection', 'BD7', '100000', 8),
                       'bad-benefit': ('Trial_Projection', 'N8', '1', 8)}

            def recalc_corrupt(name: str, sheet: str, address: str, value: str) -> Path:
                """Open a separate workbook with one deliberately changed trial fact."""
                changed, saved = root/f'{name}.xlsx', root/f'{name}-saved'
                saved.mkdir()
                tamper_formula(raw, changed, sheet, address, value)
                return recalculate(changed, saved, root/f'{name}-profile', str(SOFFICE), 360)

            with ThreadPoolExecutor(max_workers=2) as pool:
                valid = {name: pool.submit(calculate, candidate, root, name, fixture(inputs, code, mode), compact=False)
                         for name, (inputs, code, mode, _) in CASES.items()}
                denied = {name: pool.submit(calculate, candidate, root, name,
                                           fixture(annual.SINGLE, code, settings), compact=False)
                          for name, (code, _) in unsupported.items()}
                corrupt = {name: pool.submit(recalc_corrupt, name, sheet, address, formula)
                           for name, (sheet, address, formula, _) in altered.items()}
                neighbors = {
                    state: (
                        pool.submit(calculate, previous, root, state+'-before', edits, compact=False),
                        pool.submit(calculate, candidate, root, state+'-after',
                                    edits | {'State Details': edits.get('State Details', {}) | {'D19': 'No'}},
                                    compact=False),
                    )
                    for state, edits in inactive.items()
                }
                for name, pending in valid.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        check_inspection(self, book, tables, *CASES[name])
                for name, pending in denied.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        check_withheld(self, book, unsupported[name][1], 6)
                for name, pending in corrupt.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        check_withheld(self, book, 'Check the trial return', altered[name][3], scan=True)
                for state, (before, after) in neighbors.items():
                    with self.subTest(state=state):
                        neighbors_oracle.SharedKansasCatalogTests.check_neighbor(self, before.result(), after.result())


def main() -> None:
    """Stage a fictional seeded workbook or compare an independently saved copy."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=(*CASES, 'bad-carry'))
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = parser.parse_args()
    damaged = args.case == 'bad-carry'
    inputs, code, settings, witness = CASES['single' if damaged else args.case]
    if args.stage is not None:
        if damaged:
            with TemporaryDirectory() as directory:
                intact = Path(directory)/'intact.xlsx'
                prepare_xlsx(args.stage, intact, fixture(inputs, code, settings), compact=False)
                tamper_formula(intact, args.workbook, 'Trial_Projection', 'BW7', '100000')
        else:
            prepare_xlsx(args.stage, args.workbook, fixture(inputs, code, settings), compact=False)
    else:
        with Workbook(args.workbook) as book:
            if damaged:
                check_withheld(TestCase(), book, 'Check the trial return', 8, scan=True)
            else:
                tables, _ = references()
                check_inspection(TestCase(), book, tables, inputs, code, settings, witness)
        print(f'Shared invested Kansas selected-trial checks passed for {args.case}.')


if __name__ == '__main__':
    main()
