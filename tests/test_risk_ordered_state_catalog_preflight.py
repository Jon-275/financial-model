"""Check one ordered workbook against the existing fiscal and trial contracts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

import input_order
from model_plan import _arguments
from oregon_native_market_fixtures import ordered_overrides
from oregon_ordered_reader import read_catalog_oregon_facts
from package_macro import package_macro
from state_catalog import ORDERED_PREVIEW_EDITOR, ORDERED_PREVIEW_MARKET_DISABLED, ORDERED_PREVIEW_SCHEMA
from state_filing_preview_acceptance import BASE_INPUTS
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, col_letter

OPTION = '--test-ordered-state-catalog-preflight'
RECEIPT = 'Oregon_Market_Receipt'
BAD_CALENDAR = {'Oregon_Dated_Schedule': {'A44': 2068}}


def build(directory: Path, option: str) -> Path:
    """Compile and package the matching fictional workbook."""
    directory.mkdir()
    template = ROOT / 'workbook' / 'build-template.xlsx'
    plan, draft, output = (directory / name for name in ('plan.json', 'draft.xlsx', 'ready.xlsx'))
    for tool, arguments in (
        ('model_plan', (option, template, plan)), ('author_model', (plan, draft)),
        ('package_model', (template, plan, draft, output)),
    ):
        run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, arguments)], check=True, capture_output=True, text=True)
    return output


def calculate(workbook: Path, temporary: Path, name: str, overrides: dict[str, dict],
              *, compact: bool = True) -> Path:
    """Apply literals and calculate a disposable copy in its own office profile."""
    output = temporary / name
    output.mkdir()
    fixture = output / 'input.xlsx'
    prepare_xlsx(workbook, fixture, overrides, compact=compact)
    saved = output / 'saved'
    saved.mkdir()
    return recalculate(fixture, saved, output / 'profile', str(SOFFICE), 360)


class OrderedCatalogPreflightTests(TestCase):
    def test_distinct_macro_free_mode(self) -> None:
        """Require an explicit four-state workbook contract."""
        args = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(args.test_ordered_state_catalog_preflight)
        self.assertFalse(args.test_state_catalog_runtime)
        self.assertFalse(args.test_oregon_ordered_native_market)

    def check_package(self, path: Path, temporary: Path) -> None:
        """Keep all saved-risk installation paths unavailable."""
        with ZipFile(path) as archive:
            self.assertNotIn('xl/vbaProject.bin', archive.namelist())
        with Workbook(path) as book:
            self.assertEqual(book['Inputs']['J1'].value, ORDERED_PREVIEW_EDITOR)
            self.assertEqual(book['State Details']['H1'].value, ORDERED_PREVIEW_EDITOR)
            self.assertEqual(book['Risk_Data']['Z2'].value, ORDERED_PREVIEW_SCHEMA)
            self.assertEqual(book[input_order.SHEET]['A118'].value, 'One-time expenses')
        with closing(load_workbook(path, read_only=True)) as book:
            self.assertEqual(book[input_order.SHEET].max_row, 127)
        for flags, message in (
            ({'state_filing_preflight': True}, 'macro-free'),
            ({'oregon_market_preflight': True}, 'native v7'),
        ):
            target = temporary / 'refused.xlsm'
            with self.assertRaisesRegex(ValueError, message):
                package_macro(path, target, **flags)
            self.assertFalse(target.exists())

    def check_no_batch(self, book: Workbook) -> None:
        """The preview can inspect current settings without publishing or importing a batch."""
        self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
        self.assertIn(book['Market_Paths']['BB3'].value, ('', None))
        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
        self.assertEqual(book['Risk_Data']['Z2'].value, ORDERED_PREVIEW_SCHEMA)
        self.assertIn(book['Risk_Trials']['A8'].value, ('', None))

    def check_legacy(self, shared: Path, v6: Path, temporary: Path, state: str, filing: str) -> None:
        """Verify every active annual value and the live path with a damaged dormant calendar."""
        name = f'{state}-{filing}'
        edits = {'Inputs': BASE_INPUTS | {'D136': state, 'D137': filing, 'D11': 2 if filing == 'Joint' else 1,
                                         'D139': 'MFJ' if filing == 'Joint' else 'Single'},
                 'Risk_Trials': {'B3': 1 if filing == 'Joint' else 1001}}
        before = calculate(v6, temporary, name + '-v6', edits)
        after = calculate(shared, temporary, name + '-shared', edits | BAD_CALENDAR)
        with Workbook(before) as expected, Workbook(after) as active:
            self.check_no_batch(active)
            self.assertEqual(active['Inputs']['B136'].value, state)
            self.assertEqual(active['Inputs']['B137'].value, filing)
            self.assertEqual(active['Inputs']['B11'].value, expected['Inputs']['B11'].value)
            self.assertEqual(active['Inputs']['B128'].value, 12_000 if state == 'CA' else 0)
            self.assertEqual(active['Inputs']['B70'].value, expected['Inputs']['B70'].value)
            self.assertGreater(active['Inputs']['B70'].value, 1)
            self.assertEqual(active['Market_Paths']['AL4'].value, 'OK')
            self.assertEqual(active['Risk_Trials']['C7'].value, 1)
            receipt = active[RECEIPT]
            self.assertEqual(tuple(receipt[f'B{r}'].value for r in (2, 3, 4, 5)), (False, 'inactive', False, False))
            for row in range(6, 132):
                for col in range(5, 70):
                    self.assertIn(receipt[f'{col_letter(col)}{row}'].value, ('', None))
            last = 4 + int(active['Inputs']['B70'].value)
            for prefix in ('', 'Trial_'):
                for label, columns in (('Projection', 85), ('Cash_Flow', 49), ('Healthcare', 30), ('Roth_Access', 47)):
                    sheet = prefix + label
                    for row in range(5, last + 1):
                        for column in range(2, columns + 1):
                            address = f'{col_letter(column)}{row}'
                            self.assertEqual(active[sheet][address].value, expected[sheet][address].value,
                                             f'{name} changed {sheet}!{address}')
            for end_field in ('G7', 'H7', 'AD7', 'AE7'):
                self.assertEqual(active['Risk_Trials'][end_field].value, expected['Risk_Trials'][end_field].value,
                                 f'{name} changed live capture {end_field}')
        print(f'PASS {name}: exact annual and live values, Oregon receipt inactive', flush=True)

    def check_oregon(self, shared: Path, temporary: Path, name: str) -> None:
        """Admit the scoped Oregon stress or withhold it with both invalid inputs."""
        single = name == 'oregon-single'
        edits = ordered_overrides('single' if single else 'joint', 5)
        if single:
            edits['Inputs']['E53'] = 63
        edits['Risk_Trials']['B3'] = 2205
        if name == 'missing-hours':
            edits['State Details']['D15'] = None
        if name == 'wrong-year':
            edits.update(BAD_CALENDAR)
        saved = calculate(shared, temporary, name, edits, compact=False)
        with Workbook(saved) as book:
            self.check_no_batch(book)
            valid = name in ('oregon-joint', 'oregon-single')
            self.assertEqual(book['Risk_Trials']['C7'].value, int(valid))
            if not valid:
                self.assertEqual(book['Inputs']['B70'].value, 0)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertEqual(book[RECEIPT]['B3'].value, 'invalid')
                return
            self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
            self.assertEqual(book['Projection']['B6'].value, 2027)
            self.assertEqual(book['Trial_Projection']['B48'].value, 2069)
            self.assertEqual(book[RECEIPT]['B3'].value, 'missing')
            wage_cash = 95958.3375 if single else 312987.4875
            self.assertAlmostEqual(book['Trial_Cash_Flow']['AN7'].value, wage_cash, places=6)
            if single:
                self.assertEqual((book[RECEIPT]['P6'].value, book[RECEIPT]['R6'].value), ('b', 'b'))
        with (closing(load_workbook(saved, read_only=True)) as raw,
              closing(load_workbook(saved, read_only=True, data_only=True)) as cached):
            facts = read_catalog_oregon_facts(raw, cached)
        self.assertEqual((facts.base_through_year, facts.stress_through_year), (2027, 2069))
        hours = ((1920, 0), (1880, 0)) if single else ((1920, 1800), (1880, 1700))
        self.assertEqual(facts.hours, hours)
        print(f'PASS {name}: admitted policy and independent stress payroll', flush=True)

    @skipUnless(SOFFICE, 'LibreOffice is needed for the state catalog calculation')
    def test_catalog_matches_v6_and_guards_oregon(self) -> None:
        """Check six existing state/filing choices and guarded Oregon calculation."""
        with TemporaryDirectory(prefix='state-catalog-preflight-') as directory, ThreadPoolExecutor(max_workers=2) as workers:
            root = Path(directory)
            shared_future = workers.submit(build, root / 'shared', OPTION)
            v6_future = workers.submit(build, root / 'v6', '--test-state-catalog-runtime')
            shared, v6 = shared_future.result(), v6_future.result()
            self.check_package(shared, root)
            cases = [workers.submit(self.check_oregon, shared, root, name)
                     for name in ('oregon-joint', 'oregon-single', 'missing-hours', 'wrong-year')]
            cases += [workers.submit(self.check_legacy, shared, v6, root, state, filing)
                      for state in ('CA', 'FL', 'TX') for filing in ('Single', 'Joint')]
            for job in cases:
                job.result()
