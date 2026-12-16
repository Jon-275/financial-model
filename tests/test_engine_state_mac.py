"""Check the Excel for Mac state driver's own parts without Excel.

Excel itself is not started here: the cases run there only when a person runs
``tests/engine_state_mac.py``. These tests hold what can be checked on any machine:

1. Every step of every case has an action the script knows.
2. The driver sends the steps in order to one workbook, keeps a copy at each save, closes
   the workbook on every exit, and fails a case whose settings differ after a run, naming
   each differing line with its value before and after.
3. A receipt passes ``verify`` only for this commit, these module sources, every case in
   order, every case passed with cells compared, settings restored, the settings this
   commit compares, and the ones it names as not checked.
"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_state_mac as mac
from engine_fixture_workbook import build_fixture
from engine_state_cases import CASES, CaseResult


class FakeExcel(mac.Excel):
    """Answers every action without Excel and records what was sent."""

    def __init__(self, *, settings_after: int | None = None, fail_at: str | None = None) -> None:
        self.sent: list[tuple[str, ...]] = []
        self.settings_after = settings_after
        self.fail_at = fail_at
        self.asked = 0

    def pid(self) -> str | None:
        """One unchanging process."""
        return '4242'

    def call(self, action: str, workbook: Path, *arguments: str) -> str:
        """Record the action and answer as the script would."""
        self.sent.append((action, workbook.name, *arguments))
        if action == self.fail_at:
            raise ValueError('The fake refused this action.')
        if action == 'open':
            return 'policy-unchanged|/Applications/Microsoft Excel.app'
        if action == 'settings':
            self.asked += 1
            changed = self.settings_after is not None and self.asked > self.settings_after
            return '\n'.join(['calculation=calculation automatic', f'status bar={"Calculating." if changed else "false"}',
                              f'sheet Engine_State=true/true/true/{"true" if changed else "false"}'])
        return {'run': 'done|', 'call': 'done|', 'save': 'saved', 'edit': 'edited', 'close': 'closed'}[action]


class Driver(TestCase):
    """The driver against a fake Excel and a real fixture workbook."""

    def setUp(self) -> None:
        scratch = TemporaryDirectory(prefix='engine-mac-')
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()
        self.fixture = build_fixture(self.scratch / 'build')
        self.discarded: list[Path] = []

    def run_case(self, excel: FakeExcel, number: int = 0) -> tuple[CaseResult, dict[str, object]]:
        """Run one case with working copies kept in the scratch folder."""
        return mac.run_case(CASES[number], self.fixture, self.scratch / 'out', excel,
                            working_copy=lambda name: self.scratch / name, discard=self.discarded.append)

    def test_every_step_of_every_case_is_an_action_of_the_script(self) -> None:
        script = mac.SCRIPT.read_text(encoding='ascii')
        actions = {mac.arguments(step)[0] for case in CASES for step in case.steps}
        self.assertEqual(actions, {'run', 'call', 'edit', 'save'})
        for action in (*actions, 'open', 'close', 'settings'):
            self.assertIn(f'if actionName is "{action}" then', script)
        for macro in ('EngineTest_Run', 'EngineRunner_LastOutcome'):
            self.assertIn(f"'!{macro}\")", script)
        called = {str(step[1]) for case in CASES for step in case.steps if step[0] == 'call'}
        self.assertTrue(all(f'"{macro}"' in script for macro in called))
        self.assertEqual(mac.arguments(('set', 'Engine_Inputs', 'B3', 51000.5)), ('edit', 'Engine_Inputs', 'B3', '51000.5'))
        with self.assertRaisesRegex(ValueError, 'Unknown step'):
            mac.arguments(('quit',))

    def test_the_steps_go_to_one_workbook_in_order_and_each_save_is_kept(self) -> None:
        excel = FakeExcel()
        result, seen = self.run_case(excel)
        case = CASES[0]
        self.assertEqual([sent[0] for sent in excel.sent],
                         ['open', 'settings', 'save', 'run', 'settings', 'save', 'close'])
        self.assertEqual({sent[1] for sent in excel.sent}, {f'{case.id}.xlsm'})
        self.assertEqual(sorted(path.name for path in (self.scratch / 'out' / case.id).iterdir()),
                         ['after.xlsm', 'before.xlsm'])
        self.assertEqual(self.discarded, [self.scratch / f'{case.id}.xlsm'])
        self.assertTrue(seen['settings_restored'])
        # The fake ran no macro, so the saved copies are the untouched fixture and the case must fail.
        self.assertEqual((result.id, result.invariant, result.result), (case.id, case.invariant, 'failed'))
        self.assertGreater(result.cells_differing, 0)

    def test_settings_that_differ_after_a_run_fail_the_case(self) -> None:
        result, seen = self.run_case(FakeExcel(settings_after=1))
        self.assertFalse(seen['settings_restored'])
        self.assertEqual(seen['settings_differences'], [
            "Excel setting or sheet protection differs after step 2: status bar: 'false' before, 'Calculating.' after",
            'Excel setting or sheet protection differs after step 2: sheet Engine_State: '
            "'true/true/true/false' before, 'true/true/true/true' after"])
        self.assertLessEqual(set(seen['settings_differences']), set(result.failures))
        self.assertEqual((seen['settings_read'], seen['sheets_read']), (['calculation', 'status bar'], 1))

    def test_a_snapshot_line_that_appears_or_goes_is_a_difference(self) -> None:
        self.assertEqual(mac.changed_lines('a=1\nsheet S=x', 'a=1\nsheet S=x'), [])
        self.assertEqual(mac.changed_lines('a=1\nsheet S=x', 'a=1\nsheet T=x'),
                         ["sheet S: 'x' before, 'absent' after", "sheet T: 'absent' before, 'x' after"])

    def test_the_script_reads_the_settings_the_receipt_names(self) -> None:
        script = mac.SCRIPT.read_text(encoding='ascii')
        line = next(text for text in script.splitlines() if 'set observed to' in text)
        self.assertEqual([text[:-1] for text in line.split('"') if text.endswith('=')], list(mac.SETTINGS))
        self.assertNotIn('cursor as text', line)
        self.assertEqual(set(mac.NOT_CHECKED), {'cursor'})

    def test_the_workbook_is_closed_when_a_step_fails(self) -> None:
        excel = FakeExcel(fail_at='run')
        with self.assertRaisesRegex(ValueError, 'refused'):
            self.run_case(excel)
        self.assertEqual(excel.sent[-1][0], 'close')


class Receipt(TestCase):
    """The receipt and its check."""

    def passed(self) -> dict[str, object]:
        """A receipt in which every case passed, for this commit."""
        with TemporaryDirectory() as scratch:
            fixture = Path(scratch) / 'fixture.xlsm'
            fixture.write_bytes(b'fictional workbook bytes')
            results = [CaseResult(case.id, case.invariant, 'passed', 100, 0, ()) for case in CASES]
            return mac.receipt(fixture, results, excel_build='16.0.0 fictional', recased=[], settings_restored=True,
                               sheets_checked=12)

    def test_a_receipt_names_the_commit_the_hosts_the_hashes_and_every_case(self) -> None:
        found = self.passed()
        self.assertEqual(set(found), {'commit', 'excel_build', 'macos_build', 'architecture', 'modules',
                                      'fixture_sha256', 'tests', 'settings_restored', 'settings_checked',
                                      'sheets_checked', 'settings_not_checked', 'settings_differences',
                                      'modules_differing_after_excel_save', 'parity'})
        modules = found['modules']
        assert isinstance(modules, dict)
        self.assertEqual(set(modules),
                         {'MarketRiskRunner', 'EngineTypes', 'EngineInputs', 'EngineKernel', 'EngineSheetRead',
                          'EngineRunner', 'EngineWriter', 'ParityCodec', 'ParityHarness'})
        self.assertEqual(mac.verify(found), [])
        text = mac.table(found)
        self.assertEqual(text.count('| passed |'), len(CASES))
        self.assertIn('Parity: 0 paths run, 0 fields compared, 0 differing.', text)
        self.assertIn('Settings compared before and after every run: 6 (calculation, enable events, screen updating, '
                      'display status bar, status bar, enable cancel key), and the protection of 12 sheets. '
                      'Differing: 0. Not checked: 1 (cursor).', text)
        self.assertIn('- Not checked, cursor: ', text)

    def test_verify_names_each_thing_that_is_wrong(self) -> None:
        changes = {
            'commit': ('0' * 40, 'not this one'),
            'modules': ({'EngineRunner': 'other'}, 'A module source differs'),
            'settings_restored': (False, 'were not restored'),
            'excel_build': ('', 'names no excel_build'),
            'settings_differences': (['base-success: status bar'], 'settings that differed'),
            'settings_checked': (['calculation'], 'does not name the 6 settings'),
            'settings_not_checked': ({}, 'does not name the 1 settings'),
            'sheets_checked': (0, "no sheet's protection"),
        }
        for key, (value, problem) in changes.items():
            with self.subTest(key):
                found = {**self.passed(), key: value}
                self.assertTrue(any(problem in text for text in mac.verify(found)), mac.verify(found))
        found = self.passed()
        tests = found['tests']
        assert isinstance(tests, list)
        self.assertTrue(any('lists' in text for text in mac.verify({**found, 'tests': tests[1:]})))
        for change in ({'result': 'failed'}, {'cells_differing': 3}, {'cells_compared': 0}):
            edited = [{**tests[0], **change}, *tests[1:]]
            self.assertEqual(mac.verify({**found, 'tests': edited}), [f'Case {CASES[0].id} did not pass.'])
        with TemporaryDirectory() as scratch:
            other = Path(scratch) / 'other.xlsm'
            other.write_bytes(b'another workbook')
            self.assertEqual(mac.verify(found, workbook=other),
                             ['The workbook is not the fixture the receipt was written for.'])


if __name__ == '__main__':
    main()
