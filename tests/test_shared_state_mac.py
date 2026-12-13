"""Exercise the shared Excel session harness with disposable test files."""

from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import mac_funding_proof_driver as mac_driver
import shared_state_mac as mac
from desktop_benchmark import digest, read_json
from six_state_release_matrix import SHARED_FIXTURE_MODE


class SharedStateMacTests(TestCase):
    def setUp(self) -> None:
        """Provide one exact staged input and a configurable Excel stand-in."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bundle = Path(directory.name)
        excel_documents = TemporaryDirectory()
        self.addCleanup(excel_documents.cleanup)
        self.excel_documents = Path(excel_documents.name).resolve()
        self.enterContext(patch.object(mac_driver, 'EXCEL_DOCUMENTS', self.excel_documents))
        self.fixture = self.bundle / 'input.xlsm'
        self.fixture.write_text('exact staged input')
        self.spec = {
            'fixture_mode': SHARED_FIXTURE_MODE, 'seed': 2026,
            'cases': {'or-joint': {'slot': 2, 'overrides': {}}},
        }
        self.recorded = '\n'.join(('2', 'OR', 'Joint', '1000', '2026', 'current', 'complete',
                                   '2033', '12', '300', '827', 'First shortfall at age 92',
                                   'Risk results are current.'))
        self.inspect_count = 0
        self.saves = 0
        self.edits: list[tuple[str, ...]] = []
        self.restored_status = 'stale'
        self.change_reopened = False
        self.change_summary = False
        self.reject_run = False
        self.reject_close = False
        self.excel = Mock(spec=mac.SharedMacExcel)
        self.excel.pid.return_value = '314'
        self.excel.call.side_effect = self.dispatch
        self.excel.environment.return_value = {'excel_build': '16.102.0'}
        fixture = patch.object(mac, 'verified_fixture', return_value=(self.fixture, self.spec))
        verified = patch.object(mac, 'verify_batch', return_value=(12, 300, 827))
        self.addCleanup(fixture.stop)
        self.addCleanup(verified.stop)
        fixture.start()
        self.verify_batch = verified.start()
        self.enterContext(patch.object(mac, 'stale_edit', return_value=('F32', 54000)))
        self.transition = self.enterContext(patch.object(mac, 'verify_stale_transition'))

    def dispatch(self, action: str, working: Path, *arguments: str) -> str:
        """Verify requested file hashes and simulate the native save."""
        match action:
            case 'open':
                self.assertEqual(arguments, (digest(working),))
                return 'policy-unchanged|/Applications/Microsoft Excel.app'
            case 'run':
                if self.reject_run:
                    raise ValueError('The prior market batch was not replaced.')
                return 'returned'
            case 'inspect':
                self.inspect_count += 1
                if self.change_reopened and self.inspect_count == 2:
                    return self.recorded.replace('300', '301')
                if self.change_summary and self.inspect_count == 2:
                    return self.recorded.replace('age 92', 'age 93')
                return self.recorded
            case 'edit':
                self.edits.append(arguments)
                return 'edited|' + ('stale' if len(self.edits) == 1 else self.restored_status)
            case 'save':
                self.saves += 1
                working.write_text(f'workbook save {self.saves}')
                return 'saved'
            case 'close':
                if self.reject_close:
                    raise ValueError('Excel did not close the disposable workbook.')
                return 'closed'
            case _:
                self.fail(f'Unexpected Excel operation {action}.')

    def test_records_exact_save_and_reopened_route(self) -> None:
        """Record the receipt after a timed run, save, reopen and verification."""
        receipt = mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertEqual([call.args[0] for call in self.excel.call.call_args_list],
                         ['open', 'edit', 'run', 'save', 'edit', 'save', 'run', 'inspect', 'save', 'close',
                          'open', 'inspect', 'close'])
        self.assertEqual(self.edits, [('F32', '55000'), ('F32', '54000')])
        self.assertEqual(receipt['excel_build'], '16.102.0')
        self.assertEqual(receipt['input_sha256'], digest(self.fixture))
        saves = {name: self.bundle / f'{name}.xlsm' for name in ('first', 'stale', 'reopened')}
        self.assertEqual([path.read_text() for path in saves.values()],
                         ['workbook save 1', 'workbook save 2', 'workbook save 3'])
        self.assertEqual((receipt['first_sha256'], receipt['stale_sha256'], receipt['saved_sha256']),
                         tuple(digest(path) for path in saves.values()))
        self.transition.assert_called_once_with(self.fixture, 2, *saves.values())
        self.assertEqual(list((self.excel_documents / mac_driver.RUNS).iterdir()), [])
        self.assertEqual(receipt, read_json(self.bundle / 'native.json'))
        self.assertEqual((self.bundle / 'before.txt').read_text(), (self.bundle / 'reopened.txt').read_text())
        self.assertGreater(receipt['seconds'], 0)
        self.verify_batch.assert_called_once()

    def test_a_restore_that_does_not_withhold_the_result_stops_the_case(self) -> None:
        """Excel must report the completed result stale once the edited input is restored."""
        self.restored_status = 'current'
        with self.assertRaisesRegex(ValueError, 'did not withhold the completed result'):
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertTrue((self.bundle / 'first.xlsm').is_file())
        self.assertFalse((self.bundle / 'stale.xlsm').exists())
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_a_failed_stale_transition_withholds_the_receipt(self) -> None:
        """The saved stale evidence is checked before the case is recorded."""
        self.transition.side_effect = ValueError('The rerun does not belong to the restored inputs.')
        with self.assertRaisesRegex(ValueError, 'restored inputs'):
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_live_observation_checks_route_seed_and_outcome_count(self) -> None:
        """Keep real native controls in the matrix format and reject altered receipts."""
        requested = ['2', 'OR', 'Joint', '1.000E+3', '4.294967295E+9', 'current', 'complete',
                     '2.033E+3', '5', '6', '7', 'Visible base result', 'Risk results are current.']
        matrix, summary = mac.live_observation('\n'.join(requested), 'Joint', 2**32 - 1, state='OR', slot=2)
        self.assertEqual(matrix.splitlines(), ['2', 'OR', 'Joint', '1000', '4294967295',
                                               'current', 'complete', '2033', '5', '6', '7'])
        self.assertEqual(summary.splitlines(), requested[-2:])
        for index, value in ((1, 'FL'), (3, 'NaN'), (4, '4294967294'), (7, '2032'), (9, '1.2'), (12, 'Stale')):
            with self.subTest(index=index), self.assertRaises(ValueError):
                changed = requested.copy()
                changed[index] = value
                mac.live_observation('\n'.join(changed), 'Joint', 2**32 - 1, state='OR', slot=2)

    def test_keeps_failed_reopen_available_without_a_completed_receipt(self) -> None:
        """Changing a rank on reopen withholds the final receipt."""
        self.change_reopened = True
        with self.assertRaisesRegex(ValueError, 'reopen observation differs'):
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertTrue((self.bundle / 'reopened.xlsm').is_file())
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_a_late_check_failure_keeps_the_working_copy(self) -> None:
        """A failed batch check after the save leaves the Excel working copy for inspection."""
        self.verify_batch.side_effect = ValueError('Ranks differ from the Python batch.')
        with self.assertRaisesRegex(ValueError, 'Ranks differ'):
            mac.run_case(self.bundle, 'or-joint', self.excel)
        kept = list((self.excel_documents / mac_driver.RUNS).iterdir())
        self.assertEqual(len(kept), 1)
        self.assertTrue(any(kept[0].iterdir()))
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_cleanup_preserves_the_first_failure(self) -> None:
        """A close failure remains visible alongside the original runner error."""
        self.reject_run = self.reject_close = True
        with self.assertRaisesRegex(ValueError, 'prior market batch') as stopped:
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertIn('Excel did not close the disposable workbook', stopped.exception.__notes__[0])
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_cleanup_pid_timeout_preserves_the_first_failure(self) -> None:
        """A timed-out process lookup during cleanup cannot replace the runner error."""
        self.reject_run = True
        self.excel.pid.side_effect = [*['314'] * 5, TimeoutExpired('pgrep', 5)]
        with self.assertRaisesRegex(ValueError, 'prior market batch') as stopped:
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertIn('timed out', stopped.exception.__notes__[0])
        self.assertFalse((self.bundle / 'native.json').exists())

    def test_reopen_must_preserve_the_visible_summary(self) -> None:
        """Identical ranks cannot pass with a changed base projection caption."""
        self.change_summary = True
        with self.assertRaisesRegex(ValueError, 'changed the Summary captions'):
            mac.run_case(self.bundle, 'or-joint', self.excel)
        self.assertFalse((self.bundle / 'native.json').exists())
