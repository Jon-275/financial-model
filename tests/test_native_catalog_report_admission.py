"""Keep the Texas report proof separate from all existing release formats."""

from pathlib import Path
import unittest
from unittest.mock import patch

from prepare_report_print import verify_report_source


class CatalogReportAdmissionTests(unittest.TestCase):
    def test_catalog_proof_uses_the_supplied_desktop_capture(self) -> None:
        """Use the dedicated report preflight for the matched Texas proof."""
        workbook = Path('candidate.xlsm')
        desktop = Path('desktop.xlsm')
        with patch('prepare_report_print.verify_catalog_report', return_value='Texas scope') as verify:
            self.assertEqual(verify_report_source(workbook, state_catalog_desktop=desktop), 'Texas scope')
        verify.assert_called_once_with(workbook, desktop)

    def test_catalog_proof_cannot_use_an_earlier_report_mode(self) -> None:
        """Reject mixed release selectors before opening workbook files."""
        for other in ({'california_candidate': True}, {'florida_candidate': True},
                      {'state_filing_candidate': True}, {'single_reference': Path('reference.json')}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, 'one report candidate'):
                verify_report_source(Path('candidate.xlsm'), state_catalog_desktop=Path('desktop.xlsm'), **other)
