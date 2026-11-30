"""Verify the isolated Oregon runner and receipt-aware macro package."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName

from native_funding_paths import DATA_SHEET
from native_results import ENGINE, _status
from native_risk import MODEL_SHEETS, NATIVE_SHEETS
from oregon_market_runner import (
    BATCH_GATE, CONTEXT_PREFIX, POLICY_VERSION, POLICY_VERSION_CELL, RECEIPT_SHEET, SCHEMA, receipt_freshness,
)
from package_macro import SOURCE, _runner_source, package_macro, verify_project
from state_catalog import OREGON_VERSION_CELL


class OregonMarketRunnerTests(TestCase):
    """Keep the v7 runner on its own policy and workbook format."""

    def fixture(self, path: Path, *, wrong_year_name: bool = False, quoted_sheet: bool = True) -> None:
        """Build a small structural receipt fixture for the macro packager."""
        book = Workbook()
        book.active.title = 'Inputs'
        sheets = {'Projection', 'Tax_Tables', 'Risk_Data', 'Risk_Settings', 'Market_Paths',
                  'Oregon_Dated_Schedule', RECEIPT_SHEET, DATA_SHEET, *MODEL_SHEETS.values(), *NATIVE_SHEETS}
        for name in sorted(sheets):
            book.create_sheet(name)
        book['Risk_Data']['Z2'] = SCHEMA
        book['Risk_Data']['Z4'] = ENGINE
        book['Tax_Tables'][POLICY_VERSION_CELL] = POLICY_VERSION
        book['Market_Paths']['AL3'] = BATCH_GATE
        book['Market_Paths']['BB3'] = f'="{CONTEXT_PREFIX}"&Inputs!B136'

        def put(cell: str, formula: str, _style: str) -> None:
            """Author the fixture with the same result status as the compiler."""
            book['Risk_Data'][cell] = receipt_freshness(formula) if cell == 'Z1' else formula

        _status(put)
        receipt = book[RECEIPT_SHEET]
        owner = f"'{RECEIPT_SHEET}'" if quoted_sheet else RECEIPT_SHEET
        for name, location in (
            ('OregonReceiptCoverage', '$B$2'), ('OregonReceiptMatches', '$B$4'),
            ('OregonTrialPolicyYears', '$B$6' if wrong_year_name else '$B$5'),
            ('OregonLiveReceipt', '$E$6:$M$8'), ('OregonSavedReceipt', '$O$6:$W$8'),
        ):
            receipt.defined_names.add(DefinedName(name, attr_text=f'{owner}!{location}'))
        book.save(path)
        book.close()

    def test_oregon_source_guards_capture_reuse_and_receipt_publication(self) -> None:
        """Bind a stable receipt to each capture and restore it with prior outputs."""
        original = SOURCE.read_text(encoding='ascii')
        self.assertEqual(_runner_source(False, None), original)
        v7 = _runner_source(False, None, oregon_market_preflight=True)
        self.assertEqual(v7.count('RequireOregonReceipt book'), 3)
        self.assertLess(v7.index('BeginOregonReceipt book'), v7.index('    runBegan = True'))
        self.assertLess(v7.index('oldReceipt = savedReceipt.Value2'), v7.index('savedReceipt.Value2 = mOregonReceipt'))
        self.assertLess(v7.index('savedReceipt.Value2 = mOregonReceipt'), v7.index('"OregonReceiptMatches"'))
        self.assertIn('RestoreOregonReceipt(savedReceipt, oldReceipt)', v7)
        self.assertIn('RequireOregonTrialYears book\n        source.Calculate', v7)
        self.assertIn('If Not restoringInspection Then RequireOregonTrialYears book', v7)
        self.assertNotIn('OregonSavedReceipt', _runner_source(False, None, state_catalog_preflight=True))
        with self.assertRaisesRegex(ValueError, 'on its own'):
            _runner_source(False, None, state_catalog_preflight=True, oregon_market_preflight=True)

    def test_package_only_accepts_the_matching_oregon_layout(self) -> None:
        """Reject legacy packaging and a corrupted year-guard name."""
        self.assertNotEqual(POLICY_VERSION_CELL, OREGON_VERSION_CELL)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            source, destination = folder / 'oregon.xlsx', folder / 'oregon.xlsm'
            self.fixture(source)
            with self.assertRaisesRegex(ValueError, 'dedicated preflight'):
                package_macro(source, destination)
            package_macro(source, destination, oregon_market_preflight=True)
            verify_project(destination, oregon_market_preflight=True)
            wrong = folder / 'wrong.xlsx'
            self.fixture(wrong, wrong_year_name=True)
            with self.assertRaisesRegex(ValueError, 'required policy receipt check'):
                package_macro(wrong, folder / 'wrong.xlsm', oregon_market_preflight=True)

    def test_excel_resaved_receipt_names_can_be_unquoted(self) -> None:
        """Accept the equivalent local names emitted by desktop Excel."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'excel.xlsx'
            destination = source.with_suffix('.xlsm')
            self.fixture(source, quoted_sheet=False)
            package_macro(source, destination, oregon_market_preflight=True)
            verify_project(destination, oregon_market_preflight=True)
