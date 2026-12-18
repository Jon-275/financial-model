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
    def test_tape_fingerprints_bind_only_priced_values_and_trial_identity(self) -> None:
        """CPI and investment fingerprints respond separately to typed changes."""
        def record(
            *, code: int = 1, year: int = 2027, cpi: float = 1.02,
            rates: tuple[float, float, float, float] = (.05, .04, .03, 0.0),
        ) -> dict[str, str]:
            receipt = native_bootstrap.MarketTapeReceipt()
            receipt.record(0, code, ((year, cpi),), (rates,))
            return receipt.fingerprints(1)

        baseline = record()
        self.assertEqual(baseline, record(rates=(.05, .04, .03, -0.0)))
        higher_return = record(rates=(.05, .04, .06, 0.0))
        self.assertNotEqual(baseline['return_tape_sha256'], higher_return['return_tape_sha256'])
        self.assertEqual(baseline['inflation_tape_sha256'], higher_return['inflation_tape_sha256'])
        higher_inflation = record(cpi=1.03)
        self.assertEqual(baseline['return_tape_sha256'], higher_inflation['return_tape_sha256'])
        self.assertNotEqual(baseline['inflation_tape_sha256'], higher_inflation['inflation_tape_sha256'])
        for changed_trial in (record(code=1001), record(year=2028)):
            self.assertTrue(all(baseline[field] != changed_trial[field] for field in baseline))
        with self.assertRaisesRegex(ValueError, 'four finite account returns'):
            record(rates=(.05, .04, .03, float('nan')))
        with self.assertRaisesRegex(ValueError, 'positive finite CPI factor'):
            record(cpi=0)

    def test_fingerprints_use_every_saved_position_once_in_saved_order(self) -> None:
        """Interleaved independent pricing matches the saved-order digest."""
        prices, market = ((2027, 1.02),), ((.05, .04, .03, 0.0),)
        saved_order = native_bootstrap.MarketTapeReceipt()
        saved_order.record(0, 1, prices, market)
        saved_order.record(1, 1001, prices, market)
        interleaved = native_bootstrap.MarketTapeReceipt()
        interleaved.record(1, 1001, prices, market)
        with self.assertRaisesRegex(ValueError, 'every saved outcome'):
            interleaved.fingerprints(2)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            interleaved.record(1, 1, prices, market)
        interleaved.record(0, 1, prices, market)
        self.assertEqual(interleaved.fingerprints(2), saved_order.fingerprints(2))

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

    def test_each_base_field_of_the_filing_receipt_is_its_own_reconcile_figure(self) -> None:
        """Ten distinct reconcile figures arrive under their own names; a swapped pair is seen."""
        source = {
            'years': 4, 'values_compared': 96, 'first_yielding_sale_year': 2028, 'known_h2_years': 3,
            'known_h2_values': 288, 'known_h2_values_differing': 55, 'held_to': 'cent requests',
            'known_walk_values': 384, 'known_walk_values_differing': 33, 'known_walk_max_difference': 1.25,
        }
        self.assertEqual(len({repr(value) for value in source.values()}), len(source))
        fields = native_bootstrap.filing_base_fields({**source, 'tolerance_dollars': 0.01})
        self.assertEqual(fields, {
            'base_years': 4, 'base_values_compared': 96, 'base_first_yielding_sale_year': 2028,
            'base_known_h2_years': 3, 'base_known_h2_values': 288, 'base_known_h2_values_differing': 55,
            'base_held_to': 'cent requests', 'base_known_walk_values': 384,
            'base_known_walk_values_differing': 33, 'base_known_walk_max_difference': 1.25,
        })
        self.assertEqual(fields, {f'base_{name}': value for name, value in source.items()})
        with self.assertRaises(KeyError):
            native_bootstrap.filing_base_fields({name: value for name, value in source.items() if name != 'held_to'})

    def test_the_comparator_writes_the_base_fields_of_the_reconciliation_it_ran(self) -> None:
        """The receipt's base fields are those of the comparator's own reconcile receipt, and no other figure's."""
        text = (ROOT / 'tools' / 'native_bootstrap.py').read_text()
        self.assertEqual(text.count('filing_base_fields('), 2)
        self.assertEqual(text.count('**filing_base_fields(baseline_receipt),'), 1)
        self.assertEqual(text.count("'base_"), 11)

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
