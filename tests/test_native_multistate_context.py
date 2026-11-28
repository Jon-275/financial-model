"""Verify the typed v4 capture format and its compatibility with v2 results."""

import unittest

import native_capture
import native_results
from test_native_filing_risk_worksheet import WorksheetPlan, context_drivers, fixture_baseline


class MultiStateContextTests(unittest.TestCase):
    def setUp(self) -> None:
        """Keep the same tax and input references in both authoring modes."""
        self.baseline = fixture_baseline()
        self.addCleanup(self.baseline.close)

    def test_v4_binds_the_active_state_and_both_policy_versions(self) -> None:
        """Bind effective California loss and append both registry versions in order."""
        california, multi_state = WorksheetPlan(), WorksheetPlan()
        native_capture.configure(california, self.baseline, with_state_policy=True)
        native_capture.configure(multi_state, self.baseline, with_state_policy=True, with_multi_state_runtime=True)
        old = california.cells['Market_Paths']
        current = multi_state.cells['Market_Paths']
        old_drivers, drivers = context_drivers(old), context_drivers(current)
        tail = (
            ('State tax jurisdiction', 'Inputs!$B$136'),
            ('State tax workbook schema', 'Tax_Tables!$B$266'),
            ('State tax policy version', 'Tax_Tables!$B$267'),
            ('Florida state tax policy version', 'Tax_Tables!$B$269'),
        )
        self.assertEqual(drivers, old_drivers + [tail[-1][0]])
        self.assertTrue(str(current['BB3']).startswith('="native-risk-v4|"&'))
        self.assertEqual(current['BB5'], '=IF(ISBLANK(Inputs!B4),"",Inputs!B4)')
        self.assertEqual(drivers[-4:], [label for label, _ in tail])
        first_tail_row = len(drivers) + 1
        chunks = str(current['BB3']).split('&')[1:]
        typed_cells = [cell for chunk in chunks for cell in str(current[chunk])[1:].split('&')]
        self.assertEqual(typed_cells[-4:], [f'BC{row}' for row in range(first_tail_row, first_tail_row + 4)])
        for row, (_, ref) in enumerate(tail, first_tail_row):
            self.assertEqual(current[f'BB{row}'], f'=IF(ISBLANK({ref}),"",{ref})')
            self.assertEqual(
                current[f'BC{row}'],
                f'=IF(ISNUMBER(BB{row}),"n"&TEXT(BB{row},"0.00000000000000E+00"),'
                f'IF(BB{row}="","b","t"&BB{row}))&"|"',
            )
        loss = 5 + drivers.index('Selected input 128')
        self.assertIn('Inputs!D128:F128', old[f'BB{loss}'])
        self.assertEqual(current[f'BB{loss}'], '=IF(ISBLANK(Inputs!$B$128),"",Inputs!$B$128)')
        self.assertEqual(california.cells['Risk_Trials'], multi_state.cells['Risk_Trials'])
        self.assertEqual(california.native_names, multi_state.native_names)

    def test_v4_keeps_the_existing_capture_and_freshness_checks(self) -> None:
        """Change only the result schema and start with an empty result identity."""
        california, multi_state = WorksheetPlan(), WorksheetPlan()
        native_results.configure(california, with_state_policy=True)
        native_results.configure(multi_state, with_state_policy=True, with_multi_state_runtime=True)
        results = multi_state.cells['Risk_Data']
        self.assertEqual(results, {**california.cells['Risk_Data'], 'Z2': 'retirement-risk-native-v4'})
        self.assertTrue(all(results[f'Z{row}'] == '' for row in range(6, 12)))
        self.assertEqual(california.cells['Risk_Trials'], multi_state.cells['Risk_Trials'])

    def test_v4_rejects_other_modes_before_writing_cells(self) -> None:
        """Require an explicit state policy and disallow the separate filing identity mode."""
        for state, filing in ((False, False), (True, True)):
            with self.subTest(state=state, filing=filing):
                plan = WorksheetPlan()
                options = {'with_state_policy': state, 'with_filing_identity': filing,
                           'with_multi_state_runtime': True}
                with self.assertRaises(ValueError):
                    native_capture.configure(plan, self.baseline, **options)
                with self.assertRaises(ValueError):
                    native_results.configure(plan, **options)
                self.assertFalse(plan.cells)


if __name__ == '__main__':
    unittest.main()
