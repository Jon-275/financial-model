"""Exercise workbook provenance and fail-closed cache checks without editing the source."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from lxml import etree

import state_catalog
from risk_engine.scenario import ScenarioError, load_scenario, load_state_runtime_scenario
from state_filing import NATIVE_SCHEMA as STATE_FILING_NATIVE_SCHEMA
from state_policy import CALIFORNIA_POLICY, MULTI_STATE_NATIVE_SCHEMA
from workbook_recalc import RecalculationError, clear_formula_results
import input_order
from xlsx_read import Workbook, q, sheet_parts
from xlsx_values import X, update_sheet, write_values


_WORKBOOK = Path(os.environ.get('RISK_TEST_WORKBOOK',
                                Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'))
_LEGACY_RELEASES = {
    '37e2c8d564b5512a1bad26e402c2cad18393fe3a439652ba1dd1c8bc79940ef3',  # v0.1.0
    'f5faea8318773c911800462d43488c5063dc20b9363f1121151454d5e8007af4',  # v1.0.0
}


def _replace_saved_number(source: Path, destination: Path, sheet: str, coordinate: str, value: float) -> None:
    with ZipFile(source) as original, ZipFile(destination, 'x') as modified:
        parts = sheet_parts(original)
        if sheet == 'Inputs' and not coordinate.startswith('B'):
            sheet, coordinate = input_order.literal_location(coordinate, ordered=input_order.SHEET in parts)
        part = parts[sheet]
        for entry in original.infolist():
            payload = original.read(entry)
            if entry.filename == part:
                tree = ElementTree.fromstring(payload)
                cell = next(cell for cell in tree.iter(q('c')) if cell.get('r') == coordinate)
                cell.find(q('v')).text = str(value)
                payload = ElementTree.tostring(tree, encoding='UTF-8', xml_declaration=True)
            modified.writestr(entry, payload)


def _write_explicit_policy_fixture(source: Path, destination: Path) -> None:
    """Write the future schema and active state formula cache into a fictional copy."""
    with ZipFile(source) as original, ZipFile(destination, 'x') as modified:
        parts = sheet_parts(original)
        for entry in original.infolist():
            payload = original.read(entry)
            if entry.filename == parts['Inputs']:
                sheet = etree.fromstring(payload)
                selected = sheet.find(f'.//{X}c[@r="B4"]/{X}v').text
                scenario_cell = f'{"DEF"[int(selected) - 1]}136'
                update_sheet(sheet, {'A136': 'State tax jurisdiction', 'B136': 'CA', scenario_cell: 'CA'})
                active = sheet.find(f'.//{X}c[@r="B136"]')
                active.remove(active.find(X + 'is'))
                active.set('t', 'str')
                etree.SubElement(active, X + 'f').text = 'INDEX(D136:F136,1,B4)'
                etree.SubElement(active, X + 'v').text = 'CA'
                payload = etree.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            elif entry.filename == parts['Tax_Tables']:
                sheet = etree.fromstring(payload)
                update_sheet(sheet, {'B266': 'workbook-state-policy-v1', 'B267': 'ca-individual-v1'})
                payload = etree.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            modified.writestr(entry, payload)


def _write_legacy_policy_fixture(source: Path, destination: Path) -> None:
    """Keep saved financial values and omit the explicit policy inputs from a test copy."""
    with ZipFile(source) as original, ZipFile(destination, 'x') as modified:
        parts = sheet_parts(original)
        updates = {
            parts['Inputs']: {**{f'{col}136': None for col in 'ABDEFG'}, 'B129': 'OK'},
            parts['Tax_Tables']: dict.fromkeys(('A266', 'B266', 'A267', 'B267')),
        }
        if 'Risk_Data' in parts:
            updates[parts['Risk_Data']] = {'Z2': 'retirement-risk-native-v1'}
        for entry in original.infolist():
            payload = original.read(entry)
            if entry.filename in updates:
                sheet = etree.fromstring(payload)
                if entry.filename == parts['Inputs']:
                    for address in ('B129', 'B136'):
                        formula = sheet.find(f'.//{X}c[@r="{address}"]/{X}f')
                        if formula is not None:
                            formula.getparent().remove(formula)
                update_sheet(sheet, updates[entry.filename])
                payload = etree.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            modified.writestr(entry, payload)


class ScenarioWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenario = load_scenario(_WORKBOOK)
        with Workbook(_WORKBOOK) as saved:
            schema = saved['Risk_Data']['Z2'].value if 'Risk_Data' in saved.parts else None
            cls.state_catalog = schema == state_catalog.NATIVE_SCHEMA
            cls.state_filing = schema == STATE_FILING_NATIVE_SCHEMA
            cls.multi_state = cls.state_catalog or schema in (MULTI_STATE_NATIVE_SCHEMA, STATE_FILING_NATIVE_SCHEMA)
            cls.ordered = input_order.SHEET in saved.parts
            cls.saved_jurisdiction = saved['Inputs']['B136'].value if cls.multi_state else 'CA'

    def test_opening_and_projection_horizon(self):
        s = self.scenario
        self.assertEqual(s.opening_projection['C'], s.inputs[8])
        self.assertEqual(len(s.years), s.inputs[53] - s.inputs[8])
        self.assertEqual(s.years[-1].projection['C'], s.inputs[53])
        self.assertEqual(s.workbook_sha256, hashlib.sha256(_WORKBOOK.read_bytes()).hexdigest())
        self.assertAlmostEqual(sum(s.allocation.working[0]), 1.0)

    def test_released_workbook_preserves_its_state_identity(self) -> None:
        """Read the released state selection and preserve the known legacy digest."""
        self.assertEqual(self.scenario.state_policy.jurisdiction, self.saved_jurisdiction)
        if not self.multi_state:
            self.assertIs(self.scenario.state_policy, CALIFORNIA_POLICY)
        if self.scenario.workbook_sha256 in _LEGACY_RELEASES:
            self.assertEqual(
                self.scenario.digest, '5a5388fd511c3da3fa227945e9cfa531ad04e0a310d334c1cc35b13a0d9cee5a'
            )

    def test_workbook_without_required_state_evidence_fails_closed(self) -> None:
        """Missing version markers or legacy headings cannot silently select California."""
        with TemporaryDirectory() as folder:
            changed = Path(folder) / 'unidentified-tax-layout.xlsx'
            if self.multi_state:
                downgraded = Path(folder) / 'downgraded-native-schema.xlsx'
                write_values(_WORKBOOK, downgraded, {'Risk_Data': {'Z2': 'retirement-risk-native-v1'}})
                if self.ordered:
                    schema_error = 'Plan Inputs: use the native market route for this ordered workbook'
                elif self.state_catalog:
                    schema_error = 'Risk_Data!Z2: the state catalog preview cannot produce a market run'
                elif self.state_filing:
                    schema_error = 'Risk_Data!Z2: the combined preview cannot produce a market run'
                else:
                    schema_error = 'Tax_Tables!B266: use an explicit multi-state'
                with self.assertRaisesRegex(ScenarioError, schema_error):
                    load_scenario(downgraded)
                write_values(_WORKBOOK, changed, {'Tax_Tables': {'B266': None}})
                error = 'Tax_Tables!B266: missing or unsupported multi-state policy marker'
            else:
                legacy = Path(folder) / 'legacy-california.xlsx'
                _write_legacy_policy_fixture(_WORKBOOK, legacy)
                write_values(legacy, changed, {'Projection': {'BY4': None}})
                error = 'Projection!BY4: cannot identify the legacy California tax layout'
            with self.assertRaisesRegex(ScenarioError, error):
                load_scenario(changed)
            if self.state_catalog:
                missing_version = Path(folder) / 'missing-catalog-version.xlsx'
                write_values(_WORKBOOK, missing_version, {'Tax_Tables': {state_catalog.TEXAS_VERSION_CELL: None}})
                with self.assertRaisesRegex(ScenarioError, 'Tax_Tables!B272: missing or unsupported multi-state'):
                    load_scenario(missing_version)

    def test_explicit_state_policy_preserves_its_versioned_digest(self) -> None:
        """Keep the distinct v2 digest and use the same native digest through both entry points."""
        if self.multi_state:
            self.assertEqual(load_state_runtime_scenario(_WORKBOOK).digest, self.scenario.digest)
            return
        with TemporaryDirectory() as folder:
            legacy_path = Path(folder) / 'legacy-california.xlsx'
            _write_legacy_policy_fixture(_WORKBOOK, legacy_path)
            explicit = Path(folder) / 'explicit-california.xlsx'
            _write_explicit_policy_fixture(legacy_path, explicit)
            legacy = load_scenario(legacy_path)
            candidate = load_scenario(explicit)
        self.assertIs(candidate.state_policy, CALIFORNIA_POLICY)
        self.assertIs(legacy.state_policy, CALIFORNIA_POLICY)
        self.assertNotEqual(candidate.digest, legacy.digest)
        self.assertEqual(candidate.inputs, legacy.inputs)
        self.assertEqual(candidate.years, legacy.years)

    def test_changed_active_scenario_literal_invalidates_its_cache(self):
        s = self.scenario
        active = 'DEF'[s.selected - 1]
        with TemporaryDirectory() as folder:
            changed = Path(folder) / 'active-input.xlsx'
            _replace_saved_number(_WORKBOOK, changed, 'Inputs', f'{active}12', float(s.inputs[12]) + 1)
            with self.assertRaisesRegex(ScenarioError, 'Inputs!B12: saved calculation differs'):
                load_scenario(changed)

    def test_changed_unselected_literal_does_not_change_scenario_digest(self):
        s = self.scenario
        inactive = 'DEF'[s.selected % 3]
        with TemporaryDirectory() as folder:
            changed = Path(folder) / 'inactive-input.xlsx'
            _replace_saved_number(_WORKBOOK, changed, 'Inputs', f'{inactive}12', float(s.inputs[12]) + 1)
            candidate = load_scenario(changed)
        self.assertEqual(candidate.digest, s.digest)
        self.assertNotEqual(candidate.workbook_sha256, s.workbook_sha256)

    def test_changed_projection_cache_is_rejected_at_source(self):
        s = self.scenario
        with TemporaryDirectory() as folder:
            changed = Path(folder) / 'projection-cache.xlsx'
            _replace_saved_number(_WORKBOOK, changed, 'Projection', 'I6', float(s.years[0].projection['I']) + 1)
            with self.assertRaisesRegex(ScenarioError, 'Projection!I6: saved calculation differs'):
                load_scenario(changed)

    def test_editing_return_basis_updates_report_inputs_without_a_recalculation(self):
        s = self.scenario
        with ZipFile(_WORKBOOK) as original:
            modern = 'Risk_Settings' in sheet_parts(original)
        sheet, address = ('Risk_Settings', 'B9') if modern else ('Monte_Carlo', 'B8')
        with TemporaryDirectory() as folder:
            changed = Path(folder) / 'report-settings.xlsx'
            _replace_saved_number(_WORKBOOK, changed, sheet, address, 3 - s.return_basis)
            candidate = load_scenario(changed)
            self.assertEqual(candidate.return_basis, 3 - s.return_basis)
            self.assertEqual(candidate.years, s.years)
            self.assertNotEqual(candidate.digest, s.digest)

    def test_disposable_copy_clears_dependent_formula_caches(self):
        with TemporaryDirectory() as folder:
            clean = Path(folder) / 'no-caches.xlsx'
            clear_formula_results(_WORKBOOK, clean)
            with ZipFile(_WORKBOOK) as source, ZipFile(clean) as prepared:
                part = sheet_parts(source)['Projection']
                for archive, expect_saved in ((source, True), (prepared, False)):
                    projection = ElementTree.fromstring(archive.read(part))
                    headroom = next(c for c in projection.iter(q('c')) if c.get('r') == 'U6')
                    self.assertIsNotNone(headroom.find(q('f')))
                    self.assertEqual(headroom.find(q('v')) is not None, expect_saved)
                self.assertEqual(set(source.namelist()), set(prepared.namelist()))
                self.assertEqual(source.read('xl/drawings/drawing1.xml'), prepared.read('xl/drawings/drawing1.xml'))
            self.assertEqual(hashlib.sha256(_WORKBOOK.read_bytes()).hexdigest(), self.scenario.workbook_sha256)
            with self.assertRaisesRegex(RecalculationError, 'Use a new destination'):
                clear_formula_results(_WORKBOOK, clean)


if __name__ == '__main__':
    unittest.main()
