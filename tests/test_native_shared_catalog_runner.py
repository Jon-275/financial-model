"""Check the private shared catalog identity and full-calculation runner."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from model_plan import _arguments
from oregon_native_acceptance import desktop_vba
from package_macro import _runner_source, package_macro, verify_project
from test_risk_ordered_state_catalog_preflight import build
from test_risk_oregon_ordered_marketplace import edit_state_cell


class SharedCatalogRunnerTests(TestCase):
    def test_excel_saved_shared_vba_normalizes_observed_right_builtin(self) -> None:
        """Accept Excel's built-in casing while retaining literal and operation checks."""
        reviewed = 'RequireText Right$(context, Len(tail)), "Right$(expected)"'
        observed = reviewed.replace('Right$(context', 'right$(context')
        expected = desktop_vba(reviewed, ordered=True, shared=True)
        self.assertEqual(desktop_vba(observed, ordered=True, shared=True), expected)
        self.assertNotEqual(desktop_vba(observed, ordered=True), desktop_vba(reviewed, ordered=True))
        self.assertNotEqual(desktop_vba(observed.replace('Right$(expected)', 'right$(expected)'),
                                        ordered=True, shared=True), expected)
        self.assertNotEqual(desktop_vba(observed.replace('Len(tail)', 'Len(other)'),
                                        ordered=True, shared=True), expected)

    def test_candidate_has_its_own_option(self) -> None:
        """Keep the shared native and diagnostic package contracts distinct."""
        options = _arguments(('--test-ordered-state-catalog-native', 'source.xlsx', 'plan.json'))
        self.assertTrue(options.test_ordered_state_catalog_native)
        self.assertFalse(options.test_ordered_state_catalog_preflight)

    def test_every_state_uses_full_calculation_and_only_oregon_transacts_a_receipt(self) -> None:
        """Reject partial v6 recovery and unauthorized receipt publication."""
        source = _runner_source(False, None, ordered_catalog_preflight=True, ordered=True)
        self.assertNotIn('firstSourceRow', source)
        self.assertNotIn('UpdateInactiveFunding', source)
        capture = source[source.index('Private Function CaptureTrial'):source.index('Private Sub ValidateCaptureRecord')]
        restore = source[source.index('Private Sub RestoreInspection'):source.index('Private Function ReadWorkbookStatePolicy')]
        self.assertLess(capture.index('For attempt = 1 To 2'), capture.index('FinishTrialCalculation'))
        self.assertLess(capture.index('FinishTrialCalculation'), capture.index('values = source.Value2'))
        self.assertLess(restore.index('selector.Value2 = savedValue'), restore.index('FinishTrialCalculation'))
        self.assertLess(restore.index('FinishTrialCalculation'), restore.index('values = current.Value2'))
        self.assertIn('If useOregon Then oldReceipt = savedReceipt.Value2', source)
        self.assertIn('If useOregon Then savedReceipt.Value2 = mOregonReceipt', source)
        self.assertIn('If useOregon Then AddNote cleanupText, RestoreOregonReceipt(savedReceipt, oldReceipt)', source)
        self.assertLess(source.index('filingIdentity = ReadWorkbookFilingIdentity(book, False)'),
                        source.index('SaveExcelState settings'))
        self.assertLess(source.index('BeginOregonReceipt book, savedReceipt, context'),
                        source.index('    runBegan = True'))
        self.assertLess(source.index('If useOregon Then oldReceipt = savedReceipt.Value2'),
                        source.index('If useOregon Then savedReceipt.Value2 = mOregonReceipt'))
        self.assertLess(source.index('If useOregon Then savedReceipt.Value2 = mOregonReceipt'),
                        source.index('results.Range("Z6:Z11").Value2 = metadata'))
        self.assertLess(source.index('"The shared batch does not match the Oregon policy receipt."'),
                        source.index('    completed = True'))
        self.assertIn('If SameStateText(mSharedState, "OR") Then RequireOregonTrialYears book', source)
        self.assertEqual(source.count('RequireSharedCaptureIdentity book, context'), 3)

    def test_authored_package_rejects_legacy_and_aliased_gates(self) -> None:
        """Verify actual compiled and embedded source and reject outside pairing."""
        with TemporaryDirectory(prefix='shared-catalog-native-') as temporary:
            folder = Path(temporary)
            source = build(folder / 'native', '--test-ordered-state-catalog-native')
            package = folder / 'candidate.xlsm'
            package_macro(source, package, ordered_catalog_preflight=True)
            verify_project(package, ordered_catalog_preflight=True)
            for flags in ({}, {'state_filing_preflight': True}, {'oregon_market_preflight': True}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    verify_project(package, **flags)
            for sheet, address, replacement in (
                ('Market_Paths', 'AL3', 'IF(AL6="OK",AL4,AL6)'),
                ('Market_Paths', 'BB3', '"other assumptions"'),
                ('Oregon_Market_Receipt', 'B5', 'TRUE()'),
                ('Oregon_Dated_Schedule', 'A44', '2068'),
            ):
                with self.subTest(sheet=sheet, address=address):
                    changed = folder / f'{sheet}-{address}.xlsx'
                    edit_state_cell(source, changed, address, formula=replacement, sheet=sheet)
                    refused = folder / 'refused.xlsm'
                    with self.assertRaisesRegex(ValueError, f'{sheet}!{address}'):
                        package_macro(changed, refused, ordered_catalog_preflight=True)
                    self.assertFalse(refused.exists())
