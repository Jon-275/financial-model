"""Admit runnable v4 and reject previews and stale state identity."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from lxml import etree as E
from openpyxl import Workbook, load_workbook

from native_risk import _validation
from risk_engine.report import run_analysis
from risk_engine.scenario import (
    ScenarioError, load_scenario, load_state_runtime_scenario, read_state_runtime_scenario,
    validate_state_runtime_layout, workbook_has_multi_state_policy,
)
from state_policy import FLORIDA_POLICY
import test_risk_florida_preview_reader as preview
from xlsx_read import sheet_parts


_FORMULA = '="native-risk-v4|"&BD5&BD6'
_CONTEXT = 'native-risk-v4|n1.00000000000000E+00|b|tFL|tworkbook-state-policy-v2|tca-individual-v1|tfl-individual-v1|'


def _duplicate_with_runtime_gate(source: Path, target: Path, *, status: str = 'OK',
                                 context: str = _CONTEXT) -> None:
    """Switch a disposable annual preview to the runtime admission test graph."""
    with ZipFile(source) as original, ZipFile(target, 'x') as output:
        market = sheet_parts(original)['Market_Paths']
        for entry in original.infolist():
            payload = original.read(entry)
            if entry.filename == market:
                sheet = E.fromstring(payload)
                preview._write_cached_formula(sheet, 'AL3', _validation(with_state_policy=True), status)
                preview._write_cached_formula(sheet, 'BB3', _FORMULA, context)
                payload = E.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            output.writestr(entry, payload)


class StateRuntimeScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Create paired fictional files sharing the annual calculation."""
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.preview = cls.root / 'preview.xlsx'
        cls.runtime = cls.root / 'runtime.xlsx'
        preview._write_preview(cls.preview)
        _duplicate_with_runtime_gate(cls.preview, cls.runtime)

    def test_public_runtime_admission_preserves_preview_boundary(self) -> None:
        """Use the same runtime validation for public analysis and explicit qualification."""
        scenario = load_state_runtime_scenario(self.runtime)
        self.assertEqual(load_scenario(self.runtime), scenario)
        pilot = load_scenario(self.preview, allow_state_pilot=True)
        self.assertIs(scenario.state_policy, FLORIDA_POLICY)
        self.assertEqual((scenario.inputs[128], scenario.opening_projection['BY']), (0, 0))
        self.assertFalse(scenario.state_pilot)
        self.assertTrue(pilot.state_pilot)
        self.assertNotEqual(scenario.digest, pilot.digest)
        with self.assertRaisesRegex(ScenarioError, 'preview'):
            load_scenario(self.preview)
        with self.assertRaisesRegex(ScenarioError, 'Risk_Data!Z1|Market_Paths!AL3'):
            load_scenario(self.runtime, allow_state_pilot=True)
        with self.assertRaisesRegex(ScenarioError, 'preview'):
            load_scenario(self.runtime, allow_household_diagnostic=True)
        with self.assertRaisesRegex(ScenarioError, 'Market_Paths!AL3'):
            load_state_runtime_scenario(self.preview)
        with self.assertRaisesRegex(ValueError, 'Trial count'):
            run_analysis(scenario, trials=0, seed=1, volatility=0, source_sha256='fixture',
                         workbook_calculation='fixture')

    def test_reject_uncalculated_or_mismatched_runtime_context(self) -> None:
        """Check the saved runtime version, scenario number and all policy tokens."""
        for index, context in enumerate((
            _CONTEXT.replace('native-risk-v4', 'native-risk-v2'),
            _CONTEXT.replace('n1.0', 'n2.0'),
            _CONTEXT.replace('tFL|', 'tCA|'),
            _CONTEXT.replace('tworkbook-state-policy-v2|', 'tworkbook-state-policy-v1|'),
            _CONTEXT.replace('tca-individual-v1|', 'tca-individual-v2|'),
            _CONTEXT.replace('b|tFL|', 'btFL|'),
            _CONTEXT.rstrip('|'),
        )):
            target = self.root / f'wrong-{index}.xlsx'
            _duplicate_with_runtime_gate(self.preview, target, context=context)
            for reader in (load_state_runtime_scenario, load_scenario):
                with self.subTest(reader=reader.__name__, index=index):
                    with self.assertRaisesRegex(ScenarioError, 'Market_Paths!BB3'):
                        reader(target)

    def test_public_projection_does_not_require_longer_native_horizon(self) -> None:
        """Keep the native gate on dedicated native runs and read the valid base independently."""
        target = self.root / 'native-stress-needs-later-budget.xlsx'
        _duplicate_with_runtime_gate(
            self.preview, target, status='Enter retirement spending on Inputs for the longer market tests.')
        self.assertEqual(load_scenario(target).digest, load_scenario(self.runtime).digest)
        with self.assertRaisesRegex(ScenarioError, 'Market_Paths!AL3'):
            load_state_runtime_scenario(target)

    def test_bootstrap_reader_accepts_matching_views(self) -> None:
        """Admit the raw and cached views of the same workbook through the bootstrap API."""
        expected = load_state_runtime_scenario(self.runtime)
        raw = load_workbook(self.runtime, read_only=True)
        cached = load_workbook(self.runtime, read_only=True, data_only=True)
        try:
            actual = read_state_runtime_scenario(raw, cached, expected.workbook_sha256)
        finally:
            cached.close()
            raw.close()
        self.assertEqual(actual, expected)

    def test_detects_partial_runtime_formula_for_older_package_routes(self) -> None:
        """A remaining v4 market formula still prevents an older package overlay."""
        raw = Workbook()
        market = raw.create_sheet('Market_Paths')
        self.assertFalse(workbook_has_multi_state_policy(raw))
        market['BB3'] = _FORMULA
        self.assertTrue(workbook_has_multi_state_policy(raw))
        market['BB3'] = _FORMULA.replace('native-risk-v4', 'native-risk-v2')
        self.assertFalse(workbook_has_multi_state_policy(raw))

    def test_raw_layout_rejects_literal_and_substitute_formulas(self) -> None:
        """A valid-looking cache cannot stand in for the authored runtime structure."""
        fixture = preview.FloridaPreviewReaderTests()
        fixture.setUp()
        raw = fixture.raw
        market = raw['Market_Paths']
        market['AL3'] = _validation(with_state_policy=True)
        market['BB3'] = _FORMULA
        self.assertIs(validate_state_runtime_layout(raw), FLORIDA_POLICY)
        for sheet, address, replacement in (
            ('Market_Paths', 'AL3', 'OK'),
            ('Market_Paths', 'AL3', '="OK"'),
            ('Market_Paths', 'AL3', _validation()),
            ('Market_Paths', 'BB3', _CONTEXT),
            ('Market_Paths', 'BB3', f'="{_CONTEXT}"'),
            ('Market_Paths', 'BB3', '="native-risk-v4|"&BD5&BD7'),
            ('Tax_Tables', 'B267', '="ca-individual-v1"'),
            ('Tax_Tables', 'B269', 'fl-individual-v2'),
            ('Inputs', 'B136', '="FL"'),
            ('Inputs', 'D136', '="FL"'),
            ('Risk_Data', 'Z2', 'retirement-risk-native-v3'),
        ):
            last = raw[sheet][address].value
            try:
                raw[sheet][address] = replacement
                with self.subTest(sheet=sheet, address=address):
                    with self.assertRaisesRegex(ScenarioError, rf'{sheet}!{address}'):
                        validate_state_runtime_layout(raw)
            finally:
                raw[sheet][address] = last


if __name__ == '__main__':
    unittest.main()
