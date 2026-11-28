"""Admission and output boundaries for the disposable native filing comparator."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import native_bootstrap


class FilingBootstrapTest(unittest.TestCase):
    def test_literal_and_cached_run_controls_must_match(self) -> None:
        """A stale or nonliteral run setting cannot certify the 100-pair configuration."""
        raw, cached = Workbook(), Workbook()
        for book in (raw, cached):
            book.active.title = 'Risk_Settings'
            for row, value in enumerate((100, 2026, 1, 0, .015, .5, -.02, .10), 29):
                book.active[f'B{row}'] = value
        self.assertEqual(native_bootstrap._filing_run_settings(raw, cached, .02).count, 100)
        for book in (raw, cached):
            book.active['B29'] = 1000
        self.assertEqual(native_bootstrap._filing_run_settings(raw, cached, .02).count, 1000)
        for book in (raw, cached):
            book.active['B29'] = 101
        with self.assertRaisesRegex(ValueError, '100 or 1,000'):
            native_bootstrap._filing_run_settings(raw, cached, .02)
        for book in (raw, cached):
            book.active['B29'] = 100
        cached.active['B30'] = 2027
        with self.assertRaisesRegex(ValueError, 'matching literal and saved'):
            native_bootstrap._filing_run_settings(raw, cached, .02)
        cached.active['B30'] = 2026
        raw.active['B29'] = '=100'
        with self.assertRaisesRegex(ValueError, 'matching literal and saved'):
            native_bootstrap._filing_run_settings(raw, cached, .02)

    def test_comparator_requires_a_new_json_output_and_never_opens_excel(self) -> None:
        """The comparator cannot overwrite a workbook or export a market-ready package."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'draft.xlsx'
            source.touch()
            with patch.object(native_bootstrap, '_calculate') as calculate:
                with self.assertRaisesRegex(ValueError, 'new .json'):
                    native_bootstrap.compare_filing_candidate(source, root / 'output.xlsx', 'soffice', 10)
                existing = root / 'existing.json'
                existing.write_text('prior')
                with self.assertRaisesRegex(ValueError, 'new .json'):
                    native_bootstrap.compare_filing_candidate(source, existing, 'soffice', 10)
                self.assertEqual(existing.read_text(), 'prior')
                calculate.assert_not_called()

    def test_default_command_remains_on_the_release_bootstrap(self) -> None:
        """The comparator needs its own explicit CLI flag and separate writer."""
        with patch.object(native_bootstrap, 'bootstrap') as release, patch.object(
            native_bootstrap, 'compare_filing_candidate',
        ) as comparator:
            native_bootstrap.main(['draft.xlsx', 'release.xlsx'])
            release.assert_called_once()
            comparator.assert_not_called()
            release.reset_mock()
            native_bootstrap.main(['draft.xlsx', 'expected.json', '--test-filing-candidate'])
            comparator.assert_called_once()
            release.assert_not_called()


if __name__ == '__main__':
    unittest.main()
