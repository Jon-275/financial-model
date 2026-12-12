"""Exercise the Kansas policy receipt without enabling native capture."""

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

from author_model import author
from kansas_market_receipt import configure
from model_plan import _arguments
from openpyxl.utils.cell import get_column_letter, range_boundaries
from risk_engine.scenario import ScenarioError, load_scenario
from state_policy import KANSAS_PLANNING_POLICY, KANSAS_RECEIPT_PREVIEW_SCHEMA
import test_risk_kansas_dated_settlement as dated
from test_risk_kansas_full_horizon import SINGLE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, col_letter


FLAG = '--test-kansas-market-receipt'
SHEET = 'Kansas_Market_Receipt'


class Author:
    """Capture the same worksheet additions accepted by the model packager."""

    def __init__(self) -> None:
        """Build a disposable, empty workbook plan."""
        self.MODULES: list[str] = []
        self.cells: dict[str, dict[str, str | int | float]] = {}

    def put(self, sheet: str, address: str, value: str | int | float, _style: str | None = None) -> None:
        """Store the authored cell."""
        self.cells.setdefault(sheet, {})[address] = value

    def row(self, sheet: str, row: int, values: tuple[str | int | float, ...], style: str) -> None:
        """Store a table heading row accepted by the healthcare author."""
        for column, value in enumerate(values, 1):
            self.put(sheet, f'{get_column_letter(column)}{row}', value, style)


def receipt_fields(book: Workbook, names: dict[str, str]) -> dict:
    """Copy the exact typed live values into their matching saved positions."""
    live, saved = (range_boundaries(names[key]) for key in ('KansasLiveReceipt', 'KansasSavedReceipt'))
    return {
        f'{col_letter(saved[0]+col)}{row}': value
        for row in range(live[1], live[3]+1)
        for col in range(live[2]-live[0]+1)
        if (value := book[SHEET][f'{col_letter(live[0]+col)}{row}'].value) not in (None, '')
    }


class KansasMarketReceiptTests(unittest.TestCase):
    def test_receipt_has_its_own_authoring_mode(self) -> None:
        """Keep historical authoring flags and the macro-free receipt separate."""
        paths = ['source.xlsx', 'plan.json']
        self.assertFalse(_arguments(paths).test_kansas_market_receipt)
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_market_receipt)
        for existing in ('--test-kansas-live-trial', '--test-texas-annual-preview', '--test-state-catalog-runtime'):
            with self.subTest(existing=existing), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, existing, *paths])

    @unittest.skipUnless(dated.SOFFICE, 'Calc is required for a Kansas receipt')
    def test_receipt_matches_only_literal_policy_and_active_input_values(self) -> None:
        """Verify forecast coverage, a matching paste, stale facts, and a rejected tax table."""
        with TemporaryDirectory() as directory:
            out = Path(directory)
            model, authored, workbook = (out / file for file in ('plan.json', 'author.xlsx', 'with-receipt.xlsx'))
            template = dated.ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, model)), ('author_model', (model, authored)),
                               ('package_model', (template, model, authored, workbook))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(workbook) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(workbook)
            plan = loads(model.read_text(encoding='utf-8'))
            names = plan['native_names'][SHEET]
            self.assertEqual(set(names), {'KansasPolicyFigures', 'KansasReceiptCoverage', 'KansasTrialPolicyYears',
                                          'KansasReceiptMatches', 'KansasLiveReceipt', 'KansasSavedReceipt'})
            for name in ('Funding_Calc', 'Trial_Funding_Calc'):
                funding = plan['cells'][name]
                tax_sources = [address for address, value in funding.items()
                               if value.startswith(f"='{SHEET}'!$Q$")]
                self.assertEqual(len(tax_sources), 10)
                for calc in ('W2', 'X2'):
                    self.assertTrue(any(f'${address[:2]}${address[2:]}' in funding[calc] for address in tax_sources))

            cases = out / 'calculated'
            cases.mkdir()
            inputs = {**SINGLE, 'D8': 101, 'D10': 102, 'D53': 103, 'D26': 30_000, 'D87': 0}
            starting = {'Inputs': inputs, 'Asset_Allocation': dated.COMMON['Asset_Allocation'], 'Risk_Trials': {'B3': 2204}}

            def calculate(name: str, updates: dict) -> Path:
                """Use a disposable workbook and isolated Calc profile."""
                fixture = out / f'{name}.xlsx'
                prepare_xlsx(workbook, fixture, updates, compact=True)
                return recalculate(fixture, cases, out / f'{name}-profile', str(dated.SOFFICE), 360)

            current = calculate('current', starting)
            with Workbook(current) as baseline:
                self.assertEqual(self.controls(baseline), (True, True, True, 'missing', False))
                self.assertGreater(baseline['Projection']['AT6'].value, 0)
                fields = receipt_fields(baseline, names)
                self.assertEqual(tuple(baseline[SHEET][f'A{row}'].value for row in range(16, 21)),
                                 (2027, 2028, 2029, 2030, None))
                self.assertEqual(baseline[SHEET]['G16'].value, 'tPublished')
                self.assertEqual(baseline[SHEET]['G17'].value, 'tNominal forecast')
                self.assertEqual(baseline[SHEET]['F19'].value, 2027)

            variants = (
                ('matching', starting, fields, (True, True, True, 'matching', True)),
                ('stale-active', {**starting, 'Inputs': {**inputs, 'D149': 9000}}, fields,
                 (True, True, True, 'stale', False)),
                ('dormant-facts', {**starting, 'Inputs': {**inputs, 'E149': 7000}}, fields,
                 (True, True, True, 'matching', True)),
                ('wrong-type', starting, {**fields, 'K10': '2027'}, (True, True, True, 'stale', False)),
                ('policy-changed', starting, {**fields, 'Q9': 999}, (False, False, False, 'invalid', False)),
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(calculate, name, {**data, SHEET: values}) for name, data, values, _ in variants]
                for (name, _, _, expected), task in zip(variants, tasks, strict=True):
                    with self.subTest(name=name), Workbook(task.result()) as changed:
                        self.assertEqual(self.controls(changed), expected)
                        if name == 'policy-changed':
                            self.assertEqual(changed['Inputs']['B70'].value, 0)
                            self.assertIn(changed['Projection']['AT6'].value, (None, ''))

    @unittest.skipUnless(dated.SOFFICE, 'Calc is required for a Kansas receipt')
    def test_receipt_covers_active_spouse_and_the_complete_pension_window(self) -> None:
        """Retain numeric fiscal facts, reject copied stale facts, and ignore dormant spouse age."""
        model = Author()
        model.native_names = {}
        model.cells = {
            'Inputs': {'B4': 1, 'B8': 101, 'B9': 100, 'B52': 37_000.25, 'B53': 103, 'B70': 3,
                       'B87': 101, 'B88': 103, 'B129': 'OK', 'B130': 2026,
                       'B136': 'KS', 'B137': 'Joint', 'B148': 'Yes', 'B149': 1000},
            'Tax_Tables': {'B266': KANSAS_RECEIPT_PREVIEW_SCHEMA, 'B275': KANSAS_PLANNING_POLICY.version},
            'Projection': {'B6': 2027, 'B7': 2028, 'CI6': 'Published', 'CI7': 'Nominal forecast',
                           'CJ6': 2027, 'CJ7': 2027},
            'Trial_Inputs': {'B70': 3, 'B130': 2026},
            'Trial_Projection': {'B6': 2027, 'B7': 2028, 'CL6': 'Published', 'CL7': 'Nominal forecast',
                                 'CM6': 2027, 'CM7': 2027},
            'Risk_Trials': {'B3': 2201},
            'Market_Paths': {'D3': 3, 'A7': 2027, 'A8': 2028},
        }
        configure(model)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            output = folder / 'saved'
            output.mkdir()

            def calculate(name: str, changes: dict, receipt: dict | None = None) -> Path:
                """Recalculate only the receipt compiler and its controlled input sheets."""
                source = folder / f'{name}.xlsx'
                cells = {**model.cells, 'Inputs': model.cells['Inputs'] | changes,
                         SHEET: model.cells[SHEET] | (receipt or {})}
                author({'order': list(cells), 'cells': cells}, source)
                return recalculate(source, output, folder / f'{name}-profile', str(dated.SOFFICE), 60)

            names = model.native_names[SHEET]
            with Workbook(calculate('joint', {})) as book:
                joint = receipt_fields(book, names)
            with Workbook(calculate('single', {'B137': 'Single'})) as book:
                single = receipt_fields(book, names)
            self.assertEqual(names['KansasLiveReceipt'], '$E$9:$H$121')
            self.assertEqual(names['KansasSavedReceipt'], '$J$9:$M$121')
            self.assertEqual(tuple(joint[f'{col}121'] for col in 'JKLM'), (100, 37_000.25, 101, 103))
            self.assertEqual(single['J121'], 'b')
            cases = (
                ('same-household', {}, joint, 'matching'),
                ('spouse-age', {'B9': 99}, joint, 'stale'),
                ('fractional-pension-change', {'B52': 37_000.26}, joint, 'stale'),
                ('pension-start', {'B87': 102}, joint, 'stale'),
                ('pension-end', {'B88': 104}, joint, 'stale'),
                ('shorter-old-copy', {}, {cell: value for cell, value in joint.items() if not cell.endswith('121')}, 'stale'),
                ('saved-pension-as-text', {}, joint | {'K121': '37000.25'}, 'stale'),
                ('invalid-pension-ages', {'B87': 104}, joint, 'invalid'),
                ('invalid-joint-age', {'B9': ''}, joint, 'invalid'),
                ('single-spouse', {'B137': 'Single', 'B9': 99}, single, 'matching'),
                ('blank-single-spouse', {'B137': 'Single', 'B9': ''}, single, 'matching'),
            )
            with ThreadPoolExecutor(max_workers=4) as pool:
                pending = [(name, expected, pool.submit(calculate, name, change, receipt))
                           for name, change, receipt, expected in cases]
                for name, expected, result in pending:
                    with self.subTest(case=name), Workbook(result.result()) as book:
                        self.assertEqual(book[SHEET]['B6'].value, expected)
                        self.assertIs(book[SHEET]['B7'].value, expected == 'matching')

    def controls(self, workbook: Workbook) -> tuple[object, ...]:
        """Check batch output remains unavailable for every receipt value."""
        self.assertEqual(workbook['Risk_Data']['Z1'].value, 'invalid')
        self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
        self.assertIn('unavailable', workbook['Market_Paths']['AL3'].value)
        self.assertIn(workbook['Market_Paths']['BB3'].value, (None, ''))
        return tuple(workbook[SHEET][f'B{row}'].value for row in range(3, 8))

    @unittest.skipUnless(dated.SOFFICE, 'Calc is required for a Kansas receipt')
    def test_base_and_trial_receipts_reject_independent_fiscal_shifts(self) -> None:
        """Reject an out-of-order year even when the stored state basis still matches."""
        model = Author()
        model.native_names = {}
        model.cells = {
            'Inputs': {'B4': 1, 'B8': 101, 'B52': 20_000, 'B53': 103, 'B70': 3, 'B87': 101, 'B88': 103,
                       'B129': 'OK', 'B130': 2026, 'B136': 'KS', 'B137': 'Single', 'B148': 'Yes', 'B149': 1000},
            'Tax_Tables': {'B266': KANSAS_RECEIPT_PREVIEW_SCHEMA, 'B275': KANSAS_PLANNING_POLICY.version},
            'Projection': {'B6': 2027, 'B7': 2028, 'CI6': 'Published', 'CI7': 'Nominal forecast',
                           'CJ6': 2027, 'CJ7': 2027},
            'Trial_Inputs': {'B70': 3, 'B130': 2026},
            'Trial_Projection': {'B6': 2027, 'B7': 2028, 'CL6': 'Published', 'CL7': 'Nominal forecast',
                                 'CM6': 2027, 'CM7': 2027},
            'Risk_Trials': {'B3': 2201},
            'Market_Paths': {'D3': 3, 'A7': 2027, 'A8': 2028},
        }
        configure(model)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            saved = folder / 'saved'
            saved.mkdir()
            for name, sheet, expected in (
                ('aligned', 'Projection', (True, True)), ('base-shifted', 'Projection', (False, False)),
                ('trial-shifted', 'Trial_Projection', (True, False)),
            ):
                with self.subTest(case=name):
                    original = folder / f'{name}.xlsx'
                    keys = {**model.cells, sheet: {**model.cells[sheet], 'B7': 2028 if name == 'aligned' else 2029}}
                    author({'order': list(keys), 'cells': keys}, original)
                    output = recalculate(original, saved, folder / f'{name}-profile', str(dated.SOFFICE), 60)
                    with Workbook(output) as book:
                        self.assertEqual(tuple(book[SHEET][ref].value for ref in ('B4', 'B5')), expected)
