"""Checks for the facts and timing of a detailed Medicare return lookback."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

from irmaa_history import HISTORY, covered_beneficiaries, projected_return_status, record_error


class IrmaaReturnHistoryTest(unittest.TestCase):
    def test_historical_rows_and_projected_status_have_two_year_lag(self) -> None:
        """The first two premium years use the prior and opening tax years respectively."""
        self.assertEqual([(entry.magi, entry.status, entry.year, entry.year_offset) for entry in HISTORY],
                         [(122, 138, 140, -1), (123, 139, 141, 0)])
        inputs = {8: 62, 54: 63, 137: 'Joint', 138: 'MFJ', 139: 'Single'}
        self.assertEqual([projected_return_status(inputs, step) for step in range(1, 6)],
                         ['MFJ', 'Single', 'MFJ', 'Single', 'Single'])

    def test_applicability_uses_each_retired_beneficiary_and_stop_age(self) -> None:
        """A spouse needs a separate observation only if still covered."""
        inputs = {8: 62, 9: 65, 10: 63, 53: 63, 54: 63, 101: 1, 104: 64, 105: 65, 137: 'Joint'}
        self.assertEqual(covered_beneficiaries(inputs, 1, end_age=63), (0, 1))
        self.assertEqual(covered_beneficiaries(inputs, 2, end_age=63), (0, 0))
        self.assertEqual(covered_beneficiaries(inputs, 2, end_age=100), (1, 0))
        self.assertEqual(covered_beneficiaries({**inputs, 101: 0}, 1, end_age=100), (0, 0))
        self.assertEqual(covered_beneficiaries({**inputs, 137: 'Single'}, 1, end_age=100), (0, 0))

    def test_single_income_needs_one_beneficiary_and_matching_year(self) -> None:
        """Do not share a separate observation or remap a return to another year."""
        self.assertIsNone(record_error(150_000, 'MFJ', 2025, 2025, 2))
        self.assertIsNone(record_error(150_000, 'Single', 2025, 2025, 1))
        self.assertEqual(record_error(150_000, 'Single', 2025, 2025, 2), 'joint')
        self.assertEqual(record_error(150_000, 'MFS', 2025, 2025, 1), 'status')
        self.assertEqual(record_error(-1, 'Single', 2025, 2025, 1), 'magi')
        self.assertEqual(record_error(150_000, 'Single', '2025', 2025, 1), 'year')
        self.assertEqual(record_error(150_000, 'Single', 2025, 2026, 1), 'year')
        self.assertIsNone(record_error(None, None, None, 2025, 0))


if __name__ == '__main__':
    unittest.main()
