"""Check the Texas workbook preview admission and authored controls."""

from contextlib import redirect_stderr
from io import StringIO
import unittest

from lxml import etree
from openpyxl import Workbook

import input_validation
import model_plan
import native_risk
import state_tax_table
from package_macro import _require_compatible_layout
from risk_engine.scenario import (
    ScenarioError, _state_pilot_policy, validate_state_filing_layout, workbook_has_state_catalog,
)
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY
import tax_policy
from test_native_filing_risk_worksheet import WorksheetPlan
from test_risk_state_filing_layout import workbook


def preview(state: str, profile: str) -> tuple[Workbook, Workbook]:
    """Make formula and saved-value views for the isolated preview gate."""
    raw = workbook(state, profile)
    saved = workbook(state, profile)
    for book in (raw, saved):
        for address, value in (
            ('B266', 'workbook-state-policy-v3'),
            ('A270', 'State tax policy catalog'), ('B270', 'state-policy-catalog-v1'),
            ('A271', 'State tax policy count'), ('B271', 3),
            ('A272', 'Texas state tax policy version'), ('B272', 'tx-individual-v1'),
        ):
            book['Tax_Tables'][address] = value
        book['Risk_Data']['Z2'] = 'retirement-risk-state-catalog-preview-v1'
        book['Market_Paths']['AL3'] = 'This state preview can inspect trials. It cannot save market results.'
        book['Market_Paths']['BB3'] = None
    raw['Risk_Data']['Z1'] = '="invalid"'
    raw['Market_Paths']['AL4'] = native_risk.filing_inspection_formula(
        with_state_policy=True, with_irmaa_history=True, with_state_filing=True,
        with_state_catalog=True, with_state_table=True,
    )
    saved['Risk_Data']['Z1'] = 'invalid'
    saved['Inputs']['B136'] = state
    saved['Inputs']['B128'] = 123 if state == 'CA' else 0
    return raw, saved


class TexasAnnualPreviewTests(unittest.TestCase):
    def test_preview_mode_is_explicit_and_cannot_enable_a_runner(self) -> None:
        """Keep the preview flag mutually exclusive with shipped build modes."""
        args = ['baseline.xlsx', 'plan.json']
        flag = '--test-texas-annual-preview'
        self.assertFalse(model_plan._arguments(args).test_texas_annual_preview)
        self.assertTrue(model_plan._arguments([*args, flag]).test_texas_annual_preview)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            model_plan._arguments([*args, flag, '--test-state-filing-runtime'])

    def test_selector_and_calculation_require_exact_catalog(self) -> None:
        """Author three state choices, with live trials and a disabled saved run."""
        plan = WorksheetPlan()
        tax_policy.configure_workbook_state_policy(
            plan.put, with_single_filing_profile=True, with_multi_state_policy=True,
            with_state_filing=True, with_state_catalog=True,
        )
        cells = plan.cells
        self.assertEqual(cells['Tax_Tables']['B266'], 'workbook-state-policy-v3')
        self.assertEqual(cells['Tax_Tables']['B271'], 3)
        # The catalog prices every state from the shared table, so it admits the table's states.
        self.assertIn(state_tax_table.admitted('$B$136'), cells['Inputs']['B129'])
        for address in ('B270', 'B271', 'B272'):
            reference = f'Tax_Tables!${address[0]}${address[1:]}'
            self.assertIn(f'NOT(_xlfn.ISFORMULA({reference}))', cells['Inputs']['B129'])
        native_risk._calendar_and_returns(
            plan, with_state_policy=True, with_single_native_profile=True, with_irmaa_history=True,
            with_state_filing_preview=True, with_state_catalog=True,
        )
        market = cells['Market_Paths']
        self.assertIn('AL4', market['J3'])
        self.assertIn(state_tax_table.admitted('Inputs!$B$136'), market['AL4'])
        self.assertIn('EXACT(Inputs!$B$136,Trial_Inputs!$B$136)', market['AL4'])
        self.assertIn('cannot save market results', market['AL3'])
        root = etree.Element(f'{input_validation.X}worksheet')
        input_validation.apply('Inputs', root, with_state_policy=True, with_multi_state_policy=True,
                               with_state_catalog=True)
        rules = root.find(f'{input_validation.X}dataValidations')
        rule = next(control for control in rules if control.get('sqref') == 'D136:F136')
        self.assertEqual(rule.get('type'), 'list')
        self.assertEqual(rule.findtext(f'{input_validation.X}formula1'), state_tax_table.state_codes())

    def test_reader_admits_exact_preview_for_both_household_profiles(self) -> None:
        """Admit only the new preview path, keeping v5 runtime dispatch exact."""
        for policy in (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY):
            for profile in ('Joint', 'Single'):
                with self.subTest(state=policy.jurisdiction, profile=profile):
                    raw, cached = preview(policy.jurisdiction, profile)
                    self.assertIs(_state_pilot_policy(raw, cached, selected=1, with_state_filing=True,
                                                      with_state_catalog=True), policy)
                    with self.assertRaises(ScenarioError):
                        validate_state_filing_layout(raw)

    def test_reader_admits_a_preview_built_before_the_table_gate(self) -> None:
        """A preview whose trial gate names CA, FL and TX still loads; any other gate is refused."""
        older = native_risk.filing_inspection_formula(with_state_policy=True, with_irmaa_history=True,
                                                      with_state_filing=True, with_state_catalog=True)
        for policy in (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY):
            with self.subTest(state=policy.jurisdiction):
                raw, cached = preview(policy.jurisdiction, 'Single')
                raw['Market_Paths']['AL4'] = older
                self.assertIs(_state_pilot_policy(raw, cached, selected=1, with_state_filing=True,
                                                  with_state_catalog=True), policy)
        raw, cached = preview('TX', 'Single')
        raw['Market_Paths']['AL4'] = older.replace('"TX"', '"KS"')
        with self.assertRaisesRegex(ScenarioError, 'Market_Paths!AL4'):
            _state_pilot_policy(raw, cached, selected=1, with_state_filing=True, with_state_catalog=True)

    def test_catalog_detection_recognizes_its_markers_and_keeps_v5(self) -> None:
        """Classify a partial catalog by its identity rather than scratch values."""
        raw = workbook('FL', 'Single')
        raw['Tax_Tables']['A270'] = 'My note'
        raw['Tax_Tables']['B271'] = 3
        self.assertFalse(workbook_has_state_catalog(raw))
        self.assertIs(validate_state_filing_layout(raw), FLORIDA_POLICY)
        raw['Tax_Tables']['A270'] = 'State tax policy catalog'
        self.assertTrue(workbook_has_state_catalog(raw))
        with self.assertRaisesRegex(ScenarioError, 'the state catalog preview'):
            validate_state_filing_layout(raw)
        for preflight in (False, True):
            with self.subTest(preflight=preflight), self.assertRaisesRegex(ValueError, 'catalog preview'):
                _require_compatible_layout(raw, multi_state_preflight=False, state_filing_preflight=preflight)

    def test_rejects_partial_catalog_and_unsupported_or_stale_selection(self) -> None:
        """Fail closed if someone pastes a formula, edits a marker or injects saved risk."""
        for view, sheet, address, value in (
            (0, 'Tax_Tables', 'B266', 'workbook-state-policy-v2'),
            (0, 'Tax_Tables', 'B270', None),
            (0, 'Tax_Tables', 'B271', '3'),
            (0, 'Tax_Tables', 'B272', '="tx-individual-v1"'),
            (1, 'Tax_Tables', 'B272', 'tx-individual-v2'),
            (0, 'Inputs', 'D136', 'tx'),
            (0, 'Inputs', 'D136', 'OR'),
            (0, 'Inputs', 'D136', '="TX"'),
            (1, 'Inputs', 'B128', 123),
            (1, 'Inputs', 'B136', 'FL'),
            (0, 'Market_Paths', 'AL4', '="OK"'),
            (0, 'Market_Paths', 'AL5', '="OK"'),
            (0, 'Market_Paths', 'BB3', 'native-risk-v6|'),
            (0, 'Risk_Data', 'Z2', 'retirement-risk-native-v5'),
            (1, 'Risk_Data', 'Z8', 'old-context'),
        ):
            with self.subTest(view=view, sheet=sheet, cell=address):
                books = preview('TX', 'Single')
                books[view][sheet][address] = value
                with self.assertRaisesRegex(ScenarioError, f'{sheet}!{address}'):
                    _state_pilot_policy(*books, selected=1, with_state_filing=True, with_state_catalog=True)
