"""Exercise the independent CA/FL preview admission and saved state assumptions."""

import unittest

from openpyxl import Workbook

from risk_engine.scenario import ScenarioError, _workbook_state_policy, validate_native_state_policy_format
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY


_STATE_SELECTOR = '=IFERROR(IF(ISBLANK(INDEX($D$136:$F$136,1,$B$4)),"",INDEX($D$136:$F$136,1,$B$4)),"")'
_LOSS_SELECTOR = '=IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)'
_PREVIEW_STATUS = 'Saved market results are disabled in the Florida state pilot.'
_MARKERS = {
    'A266': 'State tax workbook schema',
    'B266': 'workbook-state-policy-v2',
    'A267': 'California state tax policy version',
    'B267': 'ca-individual-v2',
    'A269': 'Florida state tax policy version',
    'B269': 'fl-individual-v1',
}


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
            (self.raw, 'Tax_Tables', 'B269', 'ca-individual-v2'),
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


if __name__ == '__main__':
    unittest.main()
