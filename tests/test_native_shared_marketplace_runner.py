"""Keep native Marketplace results behind the exact coverage-aware writer."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from model_plan import _arguments
from oregon_dated_settlement import DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS
from package_macro import _runner_source, package_macro, verify_project
from test_risk_ordered_state_catalog_preflight import build
from test_risk_oregon_ordered_marketplace import edit_state_cell


OPTION = '--test-ordered-state-catalog-marketplace-native'


class SharedMarketplaceRunnerTests(TestCase):
    def test_explicit_marketplace_native_requires_its_own_editor(self) -> None:
        """Require the new native authoring option separately from v8 and the preview."""
        options = _arguments((OPTION, 'template.xlsx', 'draft.json'))
        self.assertTrue(options.test_ordered_state_catalog_marketplace_native)
        self.assertFalse(options.test_ordered_state_catalog_native)
        self.assertFalse(options.test_ordered_state_catalog_marketplace_preflight)

    def test_only_marketplace_runner_snapshots_typed_coverage(self) -> None:
        """Require raw admission before settings mutation and again before publishing."""
        prior = _runner_source(False, None, ordered_catalog_preflight=True, ordered=True)
        source = _runner_source(False, None, ordered_catalog_marketplace=True, ordered=True)
        self.assertNotIn('ReadOrderedMarketplaceCoverage', prior)
        self.assertIn('retirement-risk-native-v9-ordered-catalog-marketplace', source)
        self.assertLess(source.index('rawCoverage = ReadOrderedMarketplaceCoverage(book)'),
                        source.index('SaveExcelState settings'))
        self.assertLess(source.index('RequireOrderedMarketplaceRelay book, rawCoverage'),
                        source.index('BeginOregonReceipt book, savedReceipt, context'))
        self.assertLess(source.index('RequireOrderedMarketplaceUnchanged book, rawCoverage'),
                        source.index('savedReceipt.Value2 = mOregonReceipt'))
        self.assertEqual(source.count('RequireSharedCaptureIdentity book, context'),
                         prior.count('RequireSharedCaptureIdentity book, context'))

    def test_compiled_package_rejects_other_editors_and_tampered_coverage(self) -> None:
        """Pair the authored policy, literal fields and embedded native project."""
        with TemporaryDirectory(prefix='marketplace-native-') as folder:
            root = Path(folder)
            source = build(root/'v9', OPTION)
            ready = root/'candidate.xlsm'
            package_macro(source, ready, ordered_catalog_marketplace=True)
            verify_project(ready, ordered_catalog_marketplace=True)
            for options in ({}, {'ordered_catalog_preflight': True}, {'oregon_market_preflight': True}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    verify_project(ready, **options)
            wrong = root/'wrong-source.xlsm'
            with self.assertRaises(ValueError):
                package_macro(source, wrong, ordered_catalog_preflight=True)
            self.assertFalse(wrong.exists())
            for sheet, address, formula, error in (
                ('Inputs', 'B163', "'State Details'!D7", 'State Details row 9'),
                ('Oregon_Market_Receipt', 'U6', 'S6', 'typed receipt field U6'),
                ('Oregon_Market_Receipt', 'W6', 'V6', 'typed receipt field W6'),
                (DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS, '"Unreviewed forecast"', MARKETPLACE_BASIS_ADDRESS),
                ('Tax_Tables', 'C226', '.12', 'Marketplace policy at Tax_Tables!C226'),
            ):
                with self.subTest(sheet=sheet, address=address):
                    changed = root/f'{sheet}-{address}.xlsx'
                    edit_state_cell(source, changed, address, sheet=sheet, formula=formula)
                    with self.assertRaisesRegex(ValueError, error):
                        package_macro(changed, wrong, ordered_catalog_marketplace=True)
                    self.assertFalse(wrong.exists())
