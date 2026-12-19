"""Keep the Texas report proof separate from all existing release formats."""

from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import input_order
from native_excel_acceptance import Compared
from prepare_report_print import TEXAS_REPORT_TAX_SCOPE, verify_catalog_report, verify_report_source
from filing_profile import PROFILE_ROW
from state_policy import TEXAS_POLICY


class CatalogReportAdmissionTests(unittest.TestCase):
    def catalog_report(self, *, runners: tuple[str, str] = ('texas', 'texas'),
                       pairs: int = 1000, seed: int = 2026, ordered: bool = False) -> str:
        """Isolate file I/O while exercising the real report and batch admission."""
        inputs = {address: SimpleNamespace(value=value, formula=None)
                  for address, value in {'B4': 1, 'B136': 'TX', 'B137': 'Single',
                                         'D136': 'TX', 'D137': 'Single'}.items()}
        inputs.update({f'{column}{row}': SimpleNamespace(value=None, formula=None)
                       for column in 'DEF' for row in range(138, 142)})
        sheets = {'Inputs': inputs}
        if ordered:
            entries = {address: cell for address, cell in inputs.items() if address in input_order.ENTRIES}
            sheets[input_order.SHEET] = input_order.fixture_entries(entries)
            for address, cell in entries.items():
                inputs[address] = SimpleNamespace(value=cell.value, formula=input_order.relay(address)[1:])
        scenario = SimpleNamespace(state_policy=TEXAS_POLICY, selected=1, inputs={PROFILE_ROW: 'Single'})
        batch = SimpleNamespace(count=pairs, seed=seed)
        with TemporaryDirectory() as directory, ExitStack() as mocks:
            source, desktop = (Path(directory) / name for name in ('reference.xlsm', 'desktop.xlsm'))
            source.touch()
            desktop.touch()
            book = mocks.enter_context(patch('prepare_report_print.Workbook'))
            opened = book.return_value.__enter__.return_value
            opened.parts = sheets
            opened.__getitem__.side_effect = sheets.__getitem__
            mocks.enter_context(patch('desktop_evidence.vba_identity', side_effect=runners))
            for dependency in ('check_workbook_commit.check_native_package', 'model_acceptance.check_release_package',
                               'package_macro.verify_project', 'workbook_privacy.audit_package',
                               'workbook_privacy.audit_fixture', 'multi_state_native_acceptance.verify_pairing'):
                mocks.enter_context(patch(dependency))
            for dependency, result in (
                ('load_state_runtime_scenario', scenario), ('_completed_batch', batch),
                ('reconcile', {'years': 1, 'values_compared': 1, 'known_walk_values': 1, 'known_walk_values_differing': 0}),
                ('compared_fields', Compared(1, Counter(trial=1))),
            ):
                mocks.enter_context(patch(f'multi_state_native_acceptance.{dependency}', return_value=result))
            model = mocks.enter_context(patch('multi_state_native_acceptance.NativeAnnualModel'))
            model.return_value.baseline_returns = ()
            return verify_catalog_report(source, desktop)

    def test_catalog_report_admits_the_matched_texas_proof(self) -> None:
        """Accept the matched runner, release-size batch and fixture seed."""
        self.assertEqual(self.catalog_report(), TEXAS_REPORT_TAX_SCOPE)

    def test_catalog_report_reads_the_actual_ordered_inputs(self) -> None:
        """Accept cached control formulas only when the editor holds the known literals."""
        self.assertEqual(self.catalog_report(ordered=True), TEXAS_REPORT_TAX_SCOPE)

    def test_catalog_report_rejects_mismatched_runner(self) -> None:
        """A report requires the same VBA source and libraries as the desktop capture."""
        with self.assertRaisesRegex(ValueError, 'same Texas runner'):
            self.catalog_report(runners=('references', 'different'))

    def test_catalog_report_rejects_a_short_batch(self) -> None:
        """Treat a reconciled small batch as insufficient for the report."""
        with self.assertRaisesRegex(AssertionError, 'different pair count'):
            self.catalog_report(pairs=100)

    def test_catalog_report_rejects_a_different_seed(self) -> None:
        """Require the fictional market seed even when both captures agree."""
        with self.assertRaisesRegex(ValueError, 'matched fictional Texas market seed'):
            self.catalog_report(seed=2025)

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
