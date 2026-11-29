"""Exercise the independent CA/FL preview admission and saved state assumptions."""

from functools import cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from lxml import etree as E
from openpyxl import Workbook

from risk_engine.annual import AnnualModel
from risk_engine.report import run_analysis
from risk_engine.scenario import (
    ScenarioError, _workbook_state_policy, load_scenario, validate_native_state_policy_format,
)
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY
from xlsx_read import sheet_parts
from xlsx_values import X, update_sheet


_ROOT = Path(__file__).resolve().parents[1]
_V4_RELEASE_COMMIT = 'a09b444cd62cff1906f77b86ec8584b6504ffb18'
_V4_WORKBOOK_SHA256 = 'ea55c1c59b7e5bfb89510078af0802f29838fb4cabf44a03dacb936cc5c0208d'
_STATE_SELECTOR = '=IFERROR(IF(ISBLANK(INDEX($D$136:$F$136,1,$B$4)),"",INDEX($D$136:$F$136,1,$B$4)),"")'
_LOSS_SELECTOR = '=IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)'
_PREVIEW_STATUS = 'Saved market results are disabled in the Florida state pilot.'
_STATE_OUTPUTS = ('AS', 'AT', 'AU', 'BX', 'BY', 'CC', 'CD')
_MARKERS = {
    'A266': 'State tax workbook schema',
    'B266': 'workbook-state-policy-v2',
    'A267': 'California state tax policy version',
    'B267': 'ca-individual-v1',
    'A269': 'Florida state tax policy version',
    'B269': 'fl-individual-v1',
}


def _write_cached_formula(sheet: E._Element, address: str, formula: str, cache: str | int | float) -> None:
    """Create or replace a formula with an explicit independent fixture cache."""
    cell = sheet.find(f'.//{X}c[@r="{address}"]')
    if cell is None:
        update_sheet(sheet, {address: 0})
        cell = sheet.find(f'.//{X}c[@r="{address}"]')
    for part in list(cell):
        cell.remove(part)
    cell.set('t', 'str' if isinstance(cache, str) else 'n')
    E.SubElement(cell, X + 'f').text = formula[1:]
    E.SubElement(cell, X + 'v').text = str(cache)


@cache
def _florida_release_workbook() -> bytes:
    """Keep v4 compatibility tests tied to the workbook shipped with that schema."""
    workbook = check_output(['git', 'show', f'{_V4_RELEASE_COMMIT}:workbook/retirement-model.xlsm'], cwd=_ROOT)
    if sha256(workbook).hexdigest() != _V4_WORKBOOK_SHA256:
        raise AssertionError('The archived Florida workbook does not match its release checksum.')
    return workbook


def _write_preview(path: Path, *, state: str = 'FL', florida_opening_loss: float = 0.0) -> None:
    """Create a reader fixture with edited caches and the tracked workbook's horizon."""
    with ZipFile(BytesIO(_florida_release_workbook())) as original, ZipFile(path, 'x') as output:
        parts = sheet_parts(original)
        edits = {parts[name]: name for name in ('Inputs', 'Tax_Tables', 'Risk_Data', 'Market_Paths', 'Projection')}
        for entry in original.infolist():
            payload = original.read(entry)
            if name := edits.get(entry.filename):
                sheet = E.fromstring(payload)
                if name == 'Inputs':
                    update_sheet(sheet, {'A136': 'State tax jurisdiction', 'D136': state,
                                         'E136': 'CA', 'F136': 'FL', 'D128': 12000})
                    _write_cached_formula(sheet, 'B136', _STATE_SELECTOR, state)
                    _write_cached_formula(sheet, 'B128', _LOSS_SELECTOR, 0 if state == 'FL' else 12000)
                elif name == 'Tax_Tables':
                    update_sheet(sheet, _MARKERS)
                elif name == 'Risk_Data':
                    update_sheet(sheet, {'Z2': 'retirement-risk-native-v4', 'Z6': None, 'Z7': None, 'Z8': None,
                                         'Z9': None, 'Z10': None, 'Z11': None})
                    _write_cached_formula(sheet, 'Z1', '=IF(Market_Paths!AL3<>"OK","invalid","missing")',
                                          'invalid')
                elif name == 'Market_Paths':
                    for address in ('AL3', 'AL4', 'BB3'):
                        cell = sheet.find(f'.//{X}c[@r="{address}"]')
                        if cell is not None:
                            for part in list(cell):
                                cell.remove(part)
                    update_sheet(sheet, {'AL3': _PREVIEW_STATUS, 'BB3': None})
                    _write_cached_formula(sheet, 'AL4', '=Inputs!B129', 'OK')
                else:
                    for prefix in _STATE_OUTPUTS:
                        for row in range(5, 131):
                            value = sheet.find(f'.//{X}c[@r="{prefix}{row}"]/{X}v')
                            if value is None or not value.text:
                                continue
                            if prefix == 'BY' and row == 5:
                                value.text = str(florida_opening_loss if state == 'FL' else 12000)
                            elif state == 'FL':
                                value.text = '0'
                payload = E.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            output.writestr(entry, payload)


class FloridaPreviewReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        """Create minimal paired workbook views for the state admission checks."""
        self.raw, self.saved = Workbook(), Workbook()
        for book in (self.raw, self.saved):
            book.active.title = 'Inputs'
            for sheet in ('Tax_Tables', 'Risk_Data', 'Market_Paths'):
                book.create_sheet(sheet)
            book['Inputs']['B4'] = 1
        for cell, value in _MARKERS.items():
            self.raw['Tax_Tables'][cell] = value
        for cell, value in (
            ('A136', 'State tax jurisdiction'), ('B136', _STATE_SELECTOR), ('D136', 'FL'),
            ('E136', 'CA'), ('F136', 'CA'), ('B128', _LOSS_SELECTOR),
        ):
            self.raw['Inputs'][cell] = value
        self.saved['Inputs']['B136'] = 'FL'
        self.saved['Inputs']['B128'] = 0
        self.raw['Risk_Data']['Z1'] = '=IF(Market_Paths!AL3<>"OK","invalid","missing")'
        self.saved['Risk_Data']['Z1'] = 'invalid'
        self.raw['Risk_Data']['Z2'] = 'retirement-risk-native-v4'
        self.raw['Market_Paths']['AL3'] = self.saved['Market_Paths']['AL3'] = _PREVIEW_STATUS
        self.raw['Market_Paths']['AL4'] = '=Inputs!B129'

    def test_pilot_requires_explicit_opt_in(self) -> None:
        """Normal and prior native loaders cannot admit an unqualified v4 preview."""
        with self.assertRaisesRegex(ScenarioError, 'preview'):
            _workbook_state_policy(self.raw, self.saved, selected=1)
        with self.assertRaises(ScenarioError):
            validate_native_state_policy_format(self.raw, legacy_schema='retirement-risk-native-v1')
        self.assertIs(_workbook_state_policy(self.raw, self.saved, selected=1, allow_state_pilot=True),
                      FLORIDA_POLICY)

    def test_switching_scenarios_uses_the_selected_jurisdiction_cell(self) -> None:
        """An invalid inactive scenario cannot become the active policy or a fallback."""
        self.raw['Inputs']['D136'] = 'CA'
        self.raw['Inputs']['E136'] = 'FL'
        self.raw['Inputs']['F136'] = 'NY'
        for selected, state, policy in ((1, 'CA', CALIFORNIA_POLICY), (2, 'FL', FLORIDA_POLICY)):
            self.raw['Inputs']['B4'] = self.saved['Inputs']['B4'] = selected
            self.saved['Inputs']['B136'] = state
            self.assertIs(_workbook_state_policy(self.raw, self.saved, selected=selected, allow_state_pilot=True),
                          policy)
        self.raw['Inputs']['B4'] = self.saved['Inputs']['B4'] = 3
        with self.assertRaisesRegex(ScenarioError, 'Inputs!F136'):
            _workbook_state_policy(self.raw, self.saved, selected=3, allow_state_pilot=True)

    def test_reject_damaged_or_mismatched_pilot_inputs(self) -> None:
        """Reject altered markers, formulas and active caches with cell locations."""
        for book, sheet, address, replacement in (
            (self.raw, 'Tax_Tables', 'A266', None),
            (self.raw, 'Tax_Tables', 'B266', 'workbook-state-policy-v1'),
            (self.raw, 'Tax_Tables', 'B267', 'fl-individual-v1'),
            (self.raw, 'Tax_Tables', 'B269', 'ca-individual-v1'),
            (self.raw, 'Tax_Tables', 'A269', 'Florida policy'),
            (self.raw, 'Tax_Tables', 'B268', 'workbook-filing-profile-v1'),
            (self.raw, 'Inputs', 'A136', 'Example'),
            (self.raw, 'Inputs', 'B136', '=D136'),
            (self.raw, 'Inputs', 'D136', '="FL"'),
            (self.raw, 'Inputs', 'D136', 'fl'),
            (self.raw, 'Inputs', 'D136', ' FL'),
            (self.raw, 'Inputs', 'D136', 'NY'),
            (self.raw, 'Inputs', 'B128', '=0'),
            (self.saved, 'Inputs', 'B4', 2),
            (self.saved, 'Inputs', 'B136', 'CA'),
            (self.saved, 'Inputs', 'B128', 1e-9),
            (self.raw, 'Risk_Data', 'Z1', 'invalid'),
            (self.saved, 'Risk_Data', 'Z1', 'current'),
            (self.saved, 'Risk_Data', 'Z1', None),
            (self.raw, 'Risk_Data', 'Z2', 'retirement-risk-native-v3'),
            (self.raw, 'Market_Paths', 'AL3', 'OK'),
            (self.raw, 'Market_Paths', 'AL4', None),
            (self.raw, 'Market_Paths', 'BB3', 'native-risk-v4|tFL|'),
            (self.saved, 'Market_Paths', 'BB3', 'native-risk-v4|tCA|'),
        ):
            previous = book[sheet][address].value
            try:
                book[sheet][address] = replacement
                with self.subTest(sheet=sheet, address=address, replacement=replacement):
                    with self.assertRaisesRegex(ScenarioError, rf'{sheet}!{address}'):
                        _workbook_state_policy(self.raw, self.saved, selected=1, allow_state_pilot=True)
            finally:
                book[sheet][address] = previous

    def test_reject_saved_market_metadata_in_any_pilot_cell(self) -> None:
        """Overwriting the preview markers cannot preserve any prior run metadata."""
        values = ('complete', 46500.5, 'native-risk-v1|', 'Updated', 1000, 2026)
        for view in (self.raw, self.saved):
            for row, value in enumerate(values, 6):
                address = f'Z{row}'
                try:
                    view['Risk_Data'][address] = value
                    with self.subTest(view='raw' if view is self.raw else 'saved', address=address):
                        with self.assertRaisesRegex(ScenarioError, rf'Risk_Data!{address}'):
                            _workbook_state_policy(self.raw, self.saved, selected=1, allow_state_pilot=True)
                finally:
                    view['Risk_Data'][address] = None

    def test_load_uses_only_the_active_state_and_california_loss(self) -> None:
        """Route the two preview copies into the annual engine without rewriting their inputs."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            florida, california = root / 'fl.xlsx', root / 'ca.xlsx'
            _write_preview(florida)
            _write_preview(california, state='CA')
            with self.assertRaisesRegex(ScenarioError, 'preview'):
                load_scenario(florida)
            fl = load_scenario(florida, allow_state_pilot=True)
            ca = load_scenario(california, allow_state_pilot=True)
        self.assertIs(AnnualModel(fl).tables.state_policy, FLORIDA_POLICY)
        self.assertIs(ca.state_policy, CALIFORNIA_POLICY)
        self.assertEqual((fl.inputs[128], fl.opening_projection['BY']), (0, 0))
        self.assertEqual((ca.inputs[128], ca.opening_projection['BY']), (12000, 12000))
        self.assertNotEqual(fl.digest, ca.digest)
        for preview in (fl, ca):
            self.assertTrue(preview.state_pilot)
            with self.assertRaisesRegex(ValueError, 'Saved market results are disabled'):
                run_analysis(preview, trials=1, seed=1, volatility=0, source_sha256='fixture',
                             workbook_calculation='fixture')

    def test_reject_florida_ledger_with_nonzero_opening_california_loss(self) -> None:
        """Require an exact zero on the saved opening ledger for Florida."""
        with TemporaryDirectory() as directory:
            stale = Path(directory) / 'stale-florida.xlsx'
            _write_preview(stale, florida_opening_loss=1e-9)
            with self.assertRaisesRegex(ScenarioError, 'Projection!BY5'):
                load_scenario(stale, allow_state_pilot=True)


if __name__ == '__main__':
    unittest.main()
