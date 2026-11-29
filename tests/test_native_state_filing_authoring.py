"""Verify the separate combined workbook authoring and trial gates."""

from contextlib import redirect_stderr
from io import StringIO
import unittest

from lxml import etree

import input_validation
import irmaa_history
import model_plan
import native_risk
import state_filing
import tax_policy
from test_native_filing_risk_worksheet import WorksheetPlan


class StateFilingAuthoringTests(unittest.TestCase):
    def test_both_combined_modes_are_explicit_and_exclude_legacy_modes(self) -> None:
        """Select at most one native schema and one set of calculation guards."""
        preview, runtime = '--test-state-filing-preview', '--test-state-filing-runtime'
        arguments = ['baseline.xlsx', 'plan.json']
        options = model_plan._arguments(arguments)
        self.assertFalse(options.test_state_filing_preview or options.test_state_filing_runtime)
        self.assertTrue(model_plan._arguments([*arguments, preview]).test_state_filing_preview)
        self.assertTrue(model_plan._arguments([*arguments, runtime]).test_state_filing_runtime)
        for flags in ((preview, runtime), (preview, '--test-florida-policy'),
                      (runtime, '--test-single-native-candidate')):
            with self.subTest(flags=flags), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                model_plan._arguments([*arguments, *flags])

    def test_combined_preview_keeps_live_trials_but_blocks_saved_market_results(self) -> None:
        """Use a separate state and household gate and the correct history horizon."""
        for preview in (True, False):
            with self.subTest(preview=preview):
                plan = WorksheetPlan()
                native_risk._calendar_and_returns(plan, with_state_policy=True, with_single_native_profile=True,
                                                  with_irmaa_history=True, with_state_filing_preview=preview,
                                                  with_state_filing_runtime=not preview)
                market = plan.cells['Market_Paths']
                self.assertEqual(market['AL3'], state_filing.PREVIEW_MARKET_DISABLED if preview
                                 else state_filing.BATCH_STATUS_FORMULA)
                self.assertIn('AL4', market['J3'])
                for value in ('Inputs!$B$137', 'Trial_Inputs!$B$137', 'Inputs!$B$136', 'Trial_Inputs!$B$136', 'AL5'):
                    self.assertIn(value, market['AL4'])
                self.assertEqual(market['AL5'], irmaa_history.workbook_status_formula(end_age='$F$3', prefix='Inputs!'))
                self.assertEqual(market['AL6'], irmaa_history.workbook_status_formula(
                    end_age='MAX(Inputs!$B$53,105)', prefix='Inputs!'))

    def test_combined_base_tax_gate_requires_the_filing_registry_marker(self) -> None:
        """Keep the v4 state validation and add the literal v5 household marker."""
        plan = WorksheetPlan()
        tax_policy.configure_workbook_state_policy(plan.put, with_single_filing_profile=True,
                                                   with_multi_state_policy=True, with_state_filing=True)
        gate = plan.cells['Inputs']['B129']
        for text in ('Tax_Tables!$B$266', 'Tax_Tables!$B$267', 'Tax_Tables!$B$269',
                     'NOT(_xlfn.ISFORMULA(Tax_Tables!$B$268))', state_filing.FILING_SCHEMA,
                     'EXACT(B137,"Single")'):
            self.assertIn(text, gate)

    def test_combined_profile_has_a_dropdown_with_the_two_supported_values(self) -> None:
        """Show the two supported profiles in v5 and preserve v3 input validation."""
        for combined, kind in ((True, 'list'), (False, 'custom')):
            with self.subTest(combined=combined):
                root = etree.Element(f'{input_validation.X}worksheet')
                input_validation.apply('Inputs', root, with_single_filing_profile=True, with_state_filing=combined)
                controls = root.find(f'{input_validation.X}dataValidations')
                profile = next(control for control in controls if control.get('sqref') == 'D137:F137')
                self.assertEqual(profile.get('type'), kind)
                if combined:
                    self.assertEqual(profile.findtext(f'{input_validation.X}formula1'), '"Joint,Single"')
                    self.assertNotEqual(profile.get('showDropDown'), '1')


if __name__ == '__main__':
    unittest.main()
