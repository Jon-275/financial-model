"""Require an exact combined policy layout before reading a native workbook."""

import unittest

from openpyxl import Workbook

import state_filing
from filing_profile import HOUSEHOLD_LABEL, PROFILE_ROW
from filing_risk_identity import FILING_SELECTOR_FORMULAS, WORKBOOK_FILING_SCHEMA_LABEL
import irmaa_history
from native_risk import BATCH_HISTORY_HORIZON, filing_inspection_formula
from risk_engine.scenario import ScenarioError, validate_state_filing_layout, validate_state_runtime_layout
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, WORKBOOK_FLORIDA_POLICY_VERSION_LABEL, WORKBOOK_JURISDICTION_LABEL,
    WORKBOOK_STATE_POLICY_SELECTOR_FORMULA, WORKBOOK_STATE_POLICY_TABLE_LABELS,
)


def workbook(state: str, profile: str) -> Workbook:
    """Author only the layout that the read-only guard needs."""
    raw = Workbook()
    inputs = raw.active
    inputs.title = 'Inputs'
    tax = raw.create_sheet('Tax_Tables')
    market = raw.create_sheet('Market_Paths')
    raw.create_sheet('Risk_Data')['Z2'] = state_filing.NATIVE_SCHEMA
    raw.create_sheet('Projection')['CH4'] = HOUSEHOLD_LABEL
    inputs['B4'] = 1
    inputs['A136'] = WORKBOOK_JURISDICTION_LABEL
    inputs['B136'] = '=' + WORKBOOK_STATE_POLICY_SELECTOR_FORMULA
    inputs['D136'] = state
    inputs['B128'] = '=IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)'
    inputs[f'A{PROFILE_ROW}'] = state_filing.PROFILE_LABEL
    inputs[f'D{PROFILE_ROW}'] = profile
    for row, formula in FILING_SELECTOR_FORMULAS:
        inputs[f'B{row}'] = formula
    inputs['A142'] = irmaa_history.HISTORY_LABEL
    inputs['B142'] = irmaa_history.workbook_status_formula(end_age='$B$53')
    for address, value in (
        *WORKBOOK_STATE_POLICY_TABLE_LABELS, ('B266', 'workbook-state-policy-v2'),
        ('B267', CALIFORNIA_POLICY.version),
        ('A268', WORKBOOK_FILING_SCHEMA_LABEL), ('B268', state_filing.FILING_SCHEMA),
        ('A269', WORKBOOK_FLORIDA_POLICY_VERSION_LABEL), ('B269', FLORIDA_POLICY.version),
    ):
        tax[address] = value
    market['AL3'] = state_filing.BATCH_STATUS_FORMULA
    market['AL4'] = filing_inspection_formula(with_state_policy=True, with_irmaa_history=True, with_state_filing=True)
    market['AL5'] = irmaa_history.workbook_status_formula(end_age='$F$3', prefix='Inputs!')
    market['AL6'] = irmaa_history.workbook_status_formula(end_age=BATCH_HISTORY_HORIZON, prefix='Inputs!')
    market['BB3'] = f'="{state_filing.NATIVE_CONTEXT}"&BD5&BD6'
    return raw


class StateFilingLayoutTests(unittest.TestCase):
    def test_all_four_combinations_use_the_combined_admission(self) -> None:
        """Leave the earlier v4 parser unable to open combined books."""
        for jurisdiction, policy in (('CA', CALIFORNIA_POLICY), ('FL', FLORIDA_POLICY)):
            for profile in ('Joint', 'Single'):
                with self.subTest(state=jurisdiction, profile=profile):
                    raw = workbook(jurisdiction, profile)
                    self.assertIs(validate_state_filing_layout(raw), policy)
                    with self.assertRaises(ScenarioError):
                        validate_state_runtime_layout(raw)

    def test_rejects_removed_policy_and_substituted_selectors(self) -> None:
        """Reject stale contracts before trusting an Excel calculation."""
        for sheet, address, value in (
            ('Tax_Tables', 'B268', 'workbook-filing-profile-v1'),
            ('Tax_Tables', 'B269', None),
            ('Inputs', 'D136', 'fl'),
            ('Inputs', 'D137', '="Single"'),
            ('Inputs', 'B139', '="Single"'),
            ('Market_Paths', 'AL3', '="OK"'),
            ('Market_Paths', 'AL6', '="OK"'),
            ('Market_Paths', 'BB3', '="native-risk-v4|"&BD5&BD6'),
        ):
            with self.subTest(sheet=sheet, cell=address):
                raw = workbook('FL', 'Single')
                raw[sheet][address] = value
                with self.assertRaisesRegex(ScenarioError, f'{sheet}!{address}'):
                    validate_state_filing_layout(raw)
