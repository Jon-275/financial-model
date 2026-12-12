"""Unit checks for the Excel-saved Kansas verifier's VBA comparison."""

from unittest import TestCase

from kansas_native_acceptance import desktop_vba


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

