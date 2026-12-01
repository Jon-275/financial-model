"""Keep the runnable ordered Oregon package tied to its raw facts."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import load_workbook

import input_order
import oregon_state_details as details
from oregon_market_receipt import _typed
from oregon_market_runner import ORDERED_CONTEXT_PREFIX, ORDERED_ENTRY_CELLS, ORDERED_SCHEMA, ordered_receipt_refs
from package_macro import _runner_source, package_macro, verify_project

from model_plan import _arguments


class OregonOrderedNativeRunnerTests(TestCase):
    def test_excel_save_normalizes_only_observed_member_casing(self) -> None:
        """Accept the Mac save while rejecting changed members, constants and strings."""
        from oregon_native_acceptance import desktop_vba

        expected = 'If receipt.Rows.Count < 2 Then detail = receipt.Address & "Keep .Rows and .Address"'
        saved = 'If receipt.rows.count < 2 Then detail = receipt.address & "Keep .Rows and .Address"'
        self.assertNotEqual(desktop_vba(saved), desktop_vba(expected))
        trusted = desktop_vba(expected, ordered=True)
        self.assertEqual(desktop_vba(saved, ordered=True), trusted)
        for changed in (
            saved.replace('receipt.rows', 'receipt.Columns'),
            saved.replace('receipt.address ', 'receipt.AddressLocal '),
            saved.replace('< 2', '< 3'),
            saved.replace('Keep .Rows', 'Keep .rows'),
        ):
            self.assertNotEqual(desktop_vba(changed, ordered=True), trusted)

    def test_requires_an_explicit_runnable_option(self) -> None:
        """Keep the diagnostic and existing v7 architecture distinct."""
        options = _arguments(('--test-oregon-ordered-native-market', 'source.xlsx', 'plan.json'))
        self.assertTrue(options.test_oregon_ordered_native_market)
        self.assertFalse(options.test_oregon_ordered_market_preflight)
        self.assertFalse(options.test_oregon_native_market)

    def test_ordered_source_admission_precedes_publication_transaction(self) -> None:
        """Validate the editor before storing any result and retain rollback."""
        original = _runner_source(False, None, oregon_market_preflight=True)
        ordered = _runner_source(False, None, oregon_market_preflight=True, ordered=True)
        self.assertNotIn('ReadOrderedOregonFacts', original)
        self.assertLess(ordered.index('rawOregon = ReadOrderedOregonFacts(book)'),
                        ordered.index('SaveExcelState settings'))
        self.assertLess(ordered.index('RequireOrderedOregonRelay book, rawOregon'),
                        ordered.index('BeginOregonReceipt book'))
        self.assertLess(ordered.index('oldReceipt = savedReceipt.Value2'),
                        ordered.index('savedReceipt.Value2 = mOregonReceipt'))
        self.assertIn('RestoreOregonReceipt(savedReceipt, oldReceipt)', ordered)
        self.assertEqual(ordered.count('RequireOregonReceipt book'), 3)
        self.assertIn('RequireOregonTrialYears book\n        source.Calculate', ordered)
        self.assertIn('If Not restoringInspection Then RequireOregonTrialYears book', ordered)
        with self.assertRaisesRegex(ValueError, 'ordered input layout'):
            _runner_source(False, None, ordered=True)

    def test_single_does_not_require_the_dormant_worker_count(self) -> None:
        """Compare worker count and spouse wage share only when the filing uses them."""
        ordered = _runner_source(False, None, oregon_market_preflight=True, ordered=True)
        section = ordered.split('Private Sub RequireOrderedOregonRelay', 1)[1].split('End Sub', 1)[0]
        self.assertIn('index <> 6 Or StrComp(CStr(facts(1)), "Joint", vbBinaryCompare) = 0', section)
        self.assertIn('index <> 7 Or facts(6) = 2#', section)

    def test_pairing_rejects_aliased_editors_and_receipts(self) -> None:
        """Permit only the matching executable layout and raw worker links."""
        from test_native_oregon_market_runner import OregonMarketRunnerTests

        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            old, ordered, output = (folder / name for name in ('old.xlsx', 'ordered.xlsx', 'ordered.xlsm'))
            OregonMarketRunnerTests().fixture(old)
            book = load_workbook(old)
            book.create_sheet(input_order.SHEET)
            editor = book.create_sheet(details.SHEET)
            editor['H1'] = details.NATIVE_VERSION
            inputs = book['Inputs']
            inputs[input_order.MARKER] = details.NATIVE_VERSION
            for key in ORDERED_ENTRY_CELLS:
                inputs[key] = input_order.relay(key)
            for entry in details.WORKER_ENTRIES:
                for col, value in zip('ABC', (entry.year, entry.adult, entry.label), strict=True):
                    editor[f'{col}{entry.visible}'] = value
                inputs[f'B{entry.canonical}'] = details.selector(entry.canonical)
            book['Risk_Data']['Z2'] = ORDERED_SCHEMA
            book['Market_Paths']['BB3'] = f'="{ORDERED_CONTEXT_PREFIX}"&Inputs!B136'
            receipt = book['Oregon_Market_Receipt']
            for column, ref in zip('NOPQR', ordered_receipt_refs(), strict=True):
                receipt[f'{column}6'] = '=' + _typed(ref)
            receipt.defined_names['OregonLiveReceipt'].attr_text = 'Oregon_Market_Receipt!$E$6:$BQ$131'
            receipt.defined_names['OregonSavedReceipt'].attr_text = 'Oregon_Market_Receipt!$BS$6:$EE$131'
            book.save(ordered)
            with self.assertRaisesRegex(ValueError, 'dedicated preflight'):
                package_macro(ordered, output, state_filing_preflight=True)
            package_macro(ordered, output, oregon_market_preflight=True)
            verify_project(output, oregon_market_preflight=True)
            with self.assertRaisesRegex(ValueError, 'dedicated preflight'):
                verify_project(output, state_filing_preflight=True)

            for sheet, address, replacement, message in (
                ('Risk_Data', 'Z2', details.PREFLIGHT_SCHEMA, 'native v7'),
                ('Inputs', 'D10', input_order.relay('D8'), 'relay changed at D10'),
                (details.SHEET, 'B15', 'Primary', 'State Details row 15 changed'),
                (receipt.title, 'R6', '=Q6', 'typed receipt field R6 changed'),
            ):
                with self.subTest(sheet=sheet, address=address):
                    prior = book[sheet][address].value
                    book[sheet][address] = replacement
                    book.save(ordered)
                    with self.assertRaisesRegex(ValueError, message):
                        package_macro(ordered, folder / 'rejected.xlsm', oregon_market_preflight=True)
                    self.assertFalse((folder / 'rejected.xlsm').exists())
                    book[sheet][address] = prior
            receipt.defined_names['OregonLiveReceipt'].attr_text = 'Oregon_Market_Receipt!$E$6:$R$8'
            receipt.defined_names['OregonSavedReceipt'].attr_text = 'Oregon_Market_Receipt!$T$6:$AG$8'
            book.save(ordered)
            with self.assertRaisesRegex(ValueError, 'exact worker and fiscal fields'):
                package_macro(ordered, folder / 'short-receipt.xlsm', oregon_market_preflight=True)
            book.close()
