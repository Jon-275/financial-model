"""Pair the shared Kansas invested compiler with its reviewed native runner."""

from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

from kansas_market_receipt import SHEET
from model_plan import _arguments
from oregon_native_acceptance import verify_saved_runner
from package_macro import _runner_source, package_macro, verify_project
from risk_engine.scenario import ScenarioError, load_scenario
from test_risk_ordered_state_catalog_preflight import build
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_values import X, sheet_parts, write_values


FLAG = '--test-ordered-five-state-invested-native'
MODE = {'ordered_five_state_invested_preflight': True}


class SharedKansasInvestedPackageTests(TestCase):
    def test_native_mode_is_explicit(self) -> None:
        """Use the explicit private writer and retain the older catalog compiler."""
        args = _arguments((FLAG, 'source.xlsx', 'plan.json'))
        self.assertTrue(args.test_ordered_five_state_invested_native)
        source = _runner_source(False, None, ordered=True, **MODE)
        legacy = _runner_source(False, None, ordered=True, ordered_catalog_marketplace=True)
        self.assertIn('native-risk-v11-ordered-invested-kansas|', source)
        self.assertNotIn('native-risk-v11-ordered-invested-kansas|', legacy)
        with self.assertRaisesRegex(ValueError, 'on its own'):
            _runner_source(False, None, ordered=True, ordered_catalog_marketplace=True, **MODE)

    def test_exact_package_rejects_an_invested_guard_change(self) -> None:
        """Reject altered state calculations or worksheet VBA bindings."""
        with TemporaryDirectory(prefix='shared-invested-kansas-') as directory:
            folder = Path(directory)
            source = build(folder / 'native', FLAG)
            package = folder / 'candidate.xlsm'
            with self.assertRaisesRegex(ScenarioError, 'ordered|catalog'):
                load_scenario(source)
            with self.assertRaisesRegex(ValueError, 'ordered input layout'):
                package_macro(source, folder / 'ordinary.xlsm')
            self.assertFalse((folder / 'ordinary.xlsm').exists())
            package_macro(source, package, **MODE)
            verify_project(package, **MODE)
            verify_saved_runner(package.read_bytes(), invested_kansas=True)
            swapped = folder / 'swapped-document-modules.xlsm'
            with ZipFile(package) as original, ZipFile(swapped, 'x', ZIP_DEFLATED) as changed:
                first, second = islice(sheet_parts(original).values(), 2)
                replacements = {first: 'Sheet2', second: 'Sheet1'}
                for part in original.namelist():
                    data = original.read(part)
                    if part in replacements:
                        sheet = etree.fromstring(data)
                        sheet.find(X + 'sheetPr').set('codeName', replacements[part])
                        data = etree.tostring(sheet)
                    changed.writestr(part, data)
            with self.subTest(verifier='packaged'), self.assertRaisesRegex(ValueError, 'VBA document link'):
                verify_project(swapped, **MODE)
            with self.subTest(verifier='saved'), self.assertRaisesRegex(ValueError, 'VBA document link'):
                verify_saved_runner(swapped.read_bytes(), invested_kansas=True)
            saved = folder / 'saved-results-copy.xlsm'
            write_values(package, saved, {SHEET: {'J9': 2027, 'S9': 1}})
            verify_saved_runner(saved.read_bytes(), invested_kansas=True)
            with self.assertRaisesRegex(ValueError, 'Kansas_Market_Receipt!J9'):
                verify_project(saved, **MODE)
            changed_save = folder / 'changed-save.xlsm'
            edit_state_cell(saved, changed_save, 'CP6', formula='TRUE()', sheet='Trial_Projection')
            with self.assertRaisesRegex(ValueError, 'Trial_Projection!CP6'):
                verify_saved_runner(changed_save.read_bytes(), invested_kansas=True)
            changed_receipt = folder / 'changed-receipt.xlsm'
            edit_state_cell(package, changed_receipt, 'B4', formula='TRUE()', sheet='Kansas_Market_Receipt')
            with self.assertRaisesRegex(ValueError, 'Kansas_Market_Receipt!B4'):
                verify_saved_runner(changed_receipt.read_bytes(), invested_kansas=True)
            with self.assertRaisesRegex(ValueError, 'matching private shared native'):
                verify_project(package, ordered_catalog_marketplace=True)
            changed, refused = (folder / name for name in ('changed.xlsx', 'refused.xlsm'))
            edit_state_cell(source, changed, 'CP6', formula='TRUE()', sheet='Trial_Projection')
            with self.assertRaisesRegex(ValueError, 'Trial_Projection!CP6'):
                package_macro(changed, refused, **MODE)
            self.assertFalse(refused.exists())
