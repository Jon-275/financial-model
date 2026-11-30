"""Unit checks for the Excel-saved Oregon verifier's VBA comparison."""

from types import SimpleNamespace
from unittest import TestCase

from oregon_native_acceptance import desktop_vba, retained_after_edit


class ExcelSavedVbaTests(TestCase):
    """Accept observed Excel casing without changing text or VBA logic."""

    def test_normalizes_only_the_observed_excel_spellings(self) -> None:
        authored = 'If value.Areas.Count = 1 Then title = Left$(value.Name, value.Column)\n'
        saved = 'If value.areas.count = 1 Then title = left$(value.name, value.column)\r\n'
        self.assertEqual(desktop_vba(authored), desktop_vba(saved))
        self.assertEqual(desktop_vba('If item.HasFormula Then'), desktop_vba('If item.hasFormula Then'))

    def test_does_not_normalize_other_members_or_structure(self) -> None:
        original = 'RunResult = record.Value2\nEnd Sub'
        self.assertNotEqual(desktop_vba(original), desktop_vba('RunResult = record.value2\nEnd Sub'))
        self.assertNotEqual(desktop_vba(original), desktop_vba('RunResult = record.Value2: End Sub'))

    def test_does_not_normalize_identifiers_inside_string_literals(self) -> None:
        original = 'RequireText record.Name, "Keep ""A.Count"" unchanged."'
        saved = 'RequireText record.name, "Keep ""A.count"" unchanged."'
        self.assertNotEqual(desktop_vba(original), desktop_vba(saved))


class RetainedOregonResultsTests(TestCase):
    """Require stale reports to hide figures as well as replacing status text."""

    def test_changed_status_cannot_leave_the_prior_summary_figure(self) -> None:
        """Reject a visible prior result before checking the retained data bank."""
        before = {
            'Risk_Data': {'Z1': SimpleNamespace(value='current')},
            'Summary': {'F12': SimpleNamespace(value=.8), 'F13': SimpleNamespace(value='Current')},
        }
        edited = {
            'Risk_Data': {'Z1': SimpleNamespace(value='stale')},
            'Summary': {'F12': SimpleNamespace(value=.8), 'F13': SimpleNamespace(value='Refresh market risk')},
        }
        with self.assertRaisesRegex(AssertionError, 'Summary!F12 did not hide the prior captured result'):
            retained_after_edit(before, edited, b'')
