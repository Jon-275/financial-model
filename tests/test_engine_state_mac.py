"""Check the Excel for Mac state driver's own parts without Excel.

Excel itself is not started here: the cases run there only when a person runs
``tests/engine_state_mac.py``. These tests hold what can be checked on any machine:

1. Every step of every case has an action the script knows.
2. The driver sends the steps in order to one workbook, keeps a copy at each save, closes
   the workbook and discards the working copy on every exit, and fails a case whose
   settings differ after a run, naming each differing line with its value before and after.
3. A run of every case builds one fixture per variant and carries what each case observed
   into the receipt: a setting that differed is not lost on the way.
4. A receipt passes ``verify`` only for this commit, these module sources, these cases,
   this driver, its script and the fixture builder, every case in order and passed with
   cells compared and no failure listed, settings restored, the protection of every
   fixture sheet compared, no module but the old runner changed by Excel's save, and the
   parity counts of the stub. The receipts these tests check are written out by hand
   here, with hashes and the commit computed here, not by the functions under test.
5. The command exits 0 only when nothing is wrong with the receipt.
"""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from subprocess import check_output
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_state_cases as cases
import engine_state_mac as mac
import package_macro
import vba_modules
from engine_fixture_workbook import build_fixture
from engine_state_cases import CASES, CaseResult

SETTING_LINES = ('calculation=calculation automatic', 'enable events=true', 'screen updating=true',
                 'display status bar=true', 'status bar=false', 'enable cancel key=interrupt')
SHEET_NAMES = ('Engine_Inputs', 'Engine_State', 'Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access', 'Checks',
               'Year_Policy', 'Funding_Detail', 'Conversion Detail', 'Risk_Data', 'Funding_Path_Data', 'Path_Ledger')
# The cases of this commit and the invariant each names, written out: a receipt lists exactly these, in this order.
CASE_LIST = (
    ('base-success', '3'), ('edit-turns-stale', '3'), ('logical-value-replaced-by-its-text-turns-stale', '3'),
    ('market-success', '3 and 4'),
    ('market-needs-current-base', '4'), ('base-rerun-leaves-market-stale', '4'), ('base-stops-before-write', '1'),
    ('market-stops-before-write', '1 and 6'), ('review-from-none', '6'), ('input-changes-during-run', '1 and 3'),
    ('formula-in-a-result-range-is-refused', '1'), ('written-result-must-show-current', '2 and 3'),
    ('write-fails-and-restores', '2'), ('restore-brings-back-blank-cells', '2'), ('restore-fails-too', '2'),
    ('stopped-write-is-not-current', '2'), ('second-request-is-busy', '8'),
    ('view-writes-only-the-path-ledger', '7'),
)
MODULE_FILES = {
    'MarketRiskRunner': 'tools/vba/RunMarketRisk.bas', 'EngineTypes': 'tools/vba/engine/EngineTypes.bas',
    'EngineFactFields': 'tools/vba/engine/EngineFactFields.bas',
    'EngineInputs': 'tools/vba/engine/EngineInputs.bas', 'EnginePlan': 'tools/vba/engine/EnginePlan.bas',
    'EngineFacts': 'tools/vba/engine/EngineFacts.bas', 'EnginePolicy': 'tools/vba/engine/EnginePolicy.bas',
    'EngineKernel': 'tools/vba/engine/EngineKernel.bas',
    'EngineSheetRead': 'tools/vba/engine/EngineSheetRead.bas', 'EngineRunner': 'tools/vba/engine/EngineRunner.bas',
    'EngineWriter': 'tools/vba/engine/EngineWriter.bas', 'ParityCodec': 'tools/vba/harness/ParityCodec.bas',
    'ParityHarness': 'tools/vba/harness/ParityHarness.bas', 'ParityLoader': 'tools/vba/harness/ParityLoader.bas',
    'ParityFacts': 'tools/vba/harness/ParityFacts.bas',
}
SOURCE_FILES = ('tests/engine_state_cases.py', 'tests/engine_state_mac.py', 'tests/engine_state_mac.applescript',
                'tests/engine_fixture_workbook.py')
UNTESTED_NAMES = (
    'cancel-by-a-click', 'excel-stops-mid-write', 'only-the-writer-sets-current', 'fault-only-from-the-test-entry',
    'stub-holds-no-rule', 'a-clear-that-fails', 'a-restore-that-silently-fails',
    'protection-or-settings-not-restored', 'detail-unreadable-in-excel', 'write-to-a-protected-sheet',
    'excel-settings-in-libreoffice', 'path-ledger-has-no-state', 'two-runners-in-one-workbook',
    'numbers-past-fifteen-digits', 'cell-kinds-in-excel', 'negative-zero',
)


def file_hash(relative: str) -> str:
    """The SHA-256 of a file of this checkout, computed here."""
    return sha256((ROOT / relative).read_bytes()).hexdigest()


def by_hand() -> dict[str, object]:
    """A receipt in which every case passed, for this commit, written out field by field."""
    return {
        'commit': check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'excel_build': '16.0.0 fictional', 'macos_build': '15.0 fictional (build)', 'architecture': 'arm64',
        'modules': {name: file_hash(relative) for name, relative in MODULE_FILES.items()},
        'sources': {relative: file_hash(relative) for relative in SOURCE_FILES},
        'fixtures': {'standard': 'a' * 64, 'status-never-current': 'b' * 64, 'formula-in-ledger': 'c' * 64},
        'tests': [{'id': name, 'invariant': invariant, 'result': 'passed', 'cells_compared': 100,
                   'cells_differing': 0, 'failures': []} for name, invariant in CASE_LIST],
        'settings_restored': True,
        'settings_checked': ['calculation', 'enable events', 'screen updating', 'display status bar', 'status bar',
                             'enable cancel key'],
        'sheets_checked': 13,
        'settings_not_checked': {'cursor': mac.NOT_CHECKED['cursor']},
        'settings_differences': [],
        'untested': {name: cases.UNTESTED[name] for name in UNTESTED_NAMES},
        'modules_differing_after_excel_save': ['MarketRiskRunner'],
        'parity': {'paths_run': 0, 'fields_compared': 0, 'fields_differing': 0,
                   'note': 'The kernel is a stub with no financial rule, so there is no parity run yet.'},
    }


class FakeExcel(mac.Excel):
    """Answers every action without Excel and records what was sent."""

    def __init__(self, *, settings_after: int | None = None, fail_at: tuple[str, ...] = ()) -> None:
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
        if action in self.fail_at:
            raise ValueError(f'The fake refused {action}.')
        if action == 'open':
            return 'policy-unchanged|/Applications/Microsoft Excel.app'
        if action == 'settings':
            self.asked += 1
            changed = self.settings_after is not None and self.asked > self.settings_after
            lines = [line.replace('status bar=false', 'status bar=Calculating.') if changed else line
                     for line in SETTING_LINES]
            guards = [f'sheet {name}=true/true/true/{"true" if changed and name == "Engine_State" else "false"}'
                      for name in SHEET_NAMES]
            return '\n'.join([*lines, *guards])
        return {'run': 'done|', 'call': 'done|', 'save': 'saved', 'edit': 'edited', 'text': 'edited',
                'formula': 'edited', 'close': 'closed'}[action]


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
        self.assertEqual(actions, {'run', 'call', 'edit', 'text', 'formula', 'save'})
        for action in (*actions, 'open', 'close', 'settings'):
            self.assertIn(f'if actionName is "{action}" then', script)
        for macro in ('EngineTest_Run', 'EngineRunner_LastOutcome'):
            self.assertIn(f"'!{macro}\")", script)
        called = {str(step[1]) for case in CASES for step in case.steps if step[0] == 'call'}
        self.assertEqual(called, {'CalculatePlan', 'CalculateMarket', 'ViewPath'})
        self.assertTrue(all(f'"{macro}"' in script for macro in called))
        typed = {str(step[3]) for case in CASES for step in case.steps if step[0] == 'formula'}
        self.assertEqual(typed, {'=RAND()'})
        self.assertIn('if (item 6 of argv) is not "=RAND()" then error', script)
        self.assertEqual(mac.arguments(('set', 'Engine_Inputs', 'B3', 51000.5)), ('edit', 'Engine_Inputs', 'B3', '51000.5'))
        # A text is typed with an apostrophe first, or Excel would read TRUE as the logical value again.
        texts = {str(step[3]) for case in CASES for step in case.steps if step[0] == 'text'}
        self.assertEqual(texts, {'TRUE'})
        self.assertIn('if (item 6 of argv) is not "TRUE" then error', script)
        self.assertIn('of book to ("\'" & (item 6 of argv))', script)
        self.assertEqual(mac.arguments(('text', 'Engine_Inputs', 'B8', 'TRUE')), ('text', 'Engine_Inputs', 'B8', 'TRUE'))
        self.assertEqual(mac.arguments(('formula', 'Engine_Inputs', 'B3', '=RAND()')),
                         ('formula', 'Engine_Inputs', 'B3', '=RAND()'))
        with self.assertRaisesRegex(ValueError, 'Unknown step'):
            mac.arguments(('quit',))

    def test_the_steps_go_to_one_workbook_in_order_and_each_save_is_kept(self) -> None:
        excel = FakeExcel()
        result, seen = self.run_case(excel)
        case = CASES[0]
        self.assertEqual([sent[0] for sent in excel.sent],
                         ['open', 'settings', 'save', 'call', 'settings', 'save', 'close'])
        self.assertEqual(excel.sent[3], ('call', f'{case.id}.xlsm', 'CalculatePlan'))
        self.assertEqual({sent[1] for sent in excel.sent}, {f'{case.id}.xlsm'})
        self.assertEqual(sorted(path.name for path in (self.scratch / 'out' / case.id).iterdir()),
                         ['after.xlsm', 'before.xlsm'])
        self.assertEqual(self.discarded, [self.scratch / f'{case.id}.xlsm'])
        self.assertTrue(seen['settings_restored'])
        self.assertEqual((seen['settings_read'], seen['sheets_read']),
                         (['calculation', 'enable events', 'screen updating', 'display status bar', 'status bar',
                           'enable cancel key'], 13))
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
        self.assertEqual(result.result, 'failed')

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

    def test_the_workbook_is_closed_and_the_working_copy_discarded_when_a_step_fails(self) -> None:
        excel = FakeExcel(fail_at=('call',))
        with self.assertRaisesRegex(ValueError, 'refused call'):
            self.run_case(excel)
        self.assertEqual(excel.sent[-1][0], 'close')
        self.assertEqual(self.discarded, [self.scratch / f'{CASES[0].id}.xlsm'])

    def test_the_working_copy_is_discarded_when_the_close_fails_too(self) -> None:
        with self.assertRaisesRegex(ValueError, 'refused close'):
            self.run_case(FakeExcel(fail_at=('close',)))
        self.assertEqual(self.discarded, [self.scratch / f'{CASES[0].id}.xlsm'])

    def test_a_module_excel_changed_on_save_is_named(self) -> None:
        self.assertEqual(mac.recased_modules(self.fixture), [])
        recased = self.scratch / 'recased.bas'
        recased.write_text(package_macro.SOURCE.read_text(encoding='ascii').replace('Option Explicit', 'option explicit'),
                           encoding='ascii')
        with patch.object(package_macro, 'SOURCE', recased):
            self.assertEqual(mac.recased_modules(self.fixture), ['MarketRiskRunner'])
        real = vba_modules.sources

        def other(modules: tuple[vba_modules.VbaModule, ...]) -> dict[str, str]:
            texts = real(modules)
            return {**texts, 'EngineWriter': texts['EngineWriter'].replace('mOpen', 'MOpen')}

        with patch.object(vba_modules, 'sources', other):
            self.assertEqual(mac.recased_modules(self.fixture), ['EngineWriter'])


class EveryCase(TestCase):
    """A run of every case against the fake Excel, and the command's exit codes."""

    def run_all(self, excel: FakeExcel) -> dict[str, object]:
        """Run every case with working copies in a scratch folder and a fictional Excel build."""
        scratch = TemporaryDirectory(prefix='engine-mac-all-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve()

        def run(case: cases.Case, fixture: Path, out: Path, driver: mac.Excel) -> tuple[CaseResult, dict[str, object]]:
            return mac.run_case(case, fixture, out, driver, working_copy=lambda name: folder / name,
                                discard=lambda working: working.unlink())

        with redirect_stdout(StringIO()):
            found = mac.run_all(folder / 'out', excel, build=lambda opened: f'fictional build for {opened}', run=run)
        self.fixtures = {path.parent.name: sha256(path.read_bytes()).hexdigest()
                         for path in (folder / 'out' / 'fixture').glob('*/engine-fixture.xlsm')}
        return found

    def test_the_receipt_carries_what_every_case_observed(self) -> None:
        found = self.run_all(FakeExcel())
        self.assertEqual(set(found), set(by_hand()))
        for name in ('commit', 'modules', 'sources', 'settings_checked', 'sheets_checked', 'settings_not_checked',
                     'settings_differences', 'untested', 'parity', 'settings_restored'):
            self.assertEqual(found[name], by_hand()[name], name)
        self.assertEqual(found['fixtures'], self.fixtures)
        self.assertEqual(sorted(self.fixtures), ['formula-in-ledger', 'standard', 'status-never-current'])
        self.assertEqual(len(set(self.fixtures.values())), 3)
        self.assertEqual(found['excel_build'], 'fictional build for policy-unchanged|/Applications/Microsoft Excel.app')
        self.assertEqual(found['modules_differing_after_excel_save'], [])
        tests = found['tests']
        assert isinstance(tests, list)
        self.assertEqual([(test['id'], test['invariant'], test['result']) for test in tests],
                         [(name, invariant, 'failed') for name, invariant in CASE_LIST])
        self.assertTrue(all(test['failures'] and isinstance(test['failures'], list) for test in tests))
        # The fake ran no macro, so no case passed, and the receipt says so for each.
        self.assertEqual(mac.verify(found), [f'Case {name} did not pass.' for name, _ in CASE_LIST])

    def test_a_setting_that_differed_in_any_case_reaches_the_receipt(self) -> None:
        found = self.run_all(FakeExcel(settings_after=3))
        self.assertIs(found['settings_restored'], False)
        differences = found['settings_differences']
        assert isinstance(differences, list)
        self.assertTrue(differences)
        self.assertTrue(all(line.startswith(tuple(f'{name}: Excel setting or sheet protection differs after step '
                                                  for name, _ in CASE_LIST)) for line in differences))
        self.assertFalse(any(line.startswith('base-success: ') for line in differences))
        self.assertIn("Excel's settings or a sheet's protection were not restored.", mac.verify(found))
        self.assertIn('The receipt lists settings that differed after a run.', mac.verify(found))

    def test_the_command_exits_zero_only_when_nothing_is_wrong(self) -> None:
        scratch = TemporaryDirectory(prefix='engine-mac-exit-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve()
        good, bad = folder / 'good.json', folder / 'bad.json'
        good.write_text(json.dumps(by_hand()), encoding='utf-8')
        bad.write_text(json.dumps({**by_hand(), 'settings_restored': False}), encoding='utf-8')
        shown = StringIO()
        with redirect_stdout(shown):
            self.assertEqual(mac.main(['--verify', str(good)]), 0)
            self.assertEqual(mac.main(['--verify', str(bad)]), 1)
        self.assertIn("Excel's settings or a sheet's protection were not restored.", shown.getvalue())

        def ran(receipt: dict[str, object]) -> int:
            out = folder / f'out-{len(list(folder.iterdir()))}'

            def fake(target: Path, excel: mac.Excel) -> dict[str, object]:
                target.mkdir()
                return receipt

            with patch.object(mac, 'run_all', fake), patch.object(mac.platform, 'system', lambda: 'Darwin'), \
                    redirect_stdout(StringIO()):
                code = mac.main([str(out)])
            self.assertEqual(json.loads((out / 'receipt.json').read_text(encoding='utf-8')), receipt)
            return code

        self.assertEqual(ran(by_hand()), 0)
        self.assertEqual(ran({**by_hand(), 'modules_differing_after_excel_save': ['EngineRunner']}), 1)

        def refuse(target: Path, excel: mac.Excel) -> dict[str, object]:
            raise ValueError('Excel refused.')

        with patch.object(mac, 'run_all', refuse), patch.object(mac.platform, 'system', lambda: 'Darwin'), \
                redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit) as stopped:
            mac.main([str(folder / 'never')])
        self.assertEqual((stopped.exception.code, errors.getvalue()), (1, 'Excel refused.\n'))
        with patch.object(mac.platform, 'system', lambda: 'Linux'), redirect_stderr(StringIO()), \
                self.assertRaises(SystemExit) as stopped:
            mac.main([str(folder / 'never')])
        self.assertEqual(stopped.exception.code, 2)


class Receipt(TestCase):
    """The check of a receipt, on receipts written out by hand."""

    def test_the_cases_and_the_untested_list_are_the_ones_written_out_here(self) -> None:
        self.assertEqual([(case.id, case.invariant) for case in CASES], list(CASE_LIST))
        self.assertEqual(tuple(cases.UNTESTED), UNTESTED_NAMES)
        self.assertEqual(mac.SHEET_TOTAL, len(SHEET_NAMES))
        self.assertEqual(mac.RECASED_ALLOWED, ('MarketRiskRunner',))

    def test_a_receipt_written_by_hand_for_this_commit_passes(self) -> None:
        found = by_hand()
        self.assertEqual(mac.verify(found), [])
        self.assertEqual(mac.verify({**found, 'modules_differing_after_excel_save': []}), [])
        text = mac.table(found)
        self.assertEqual(text.count('| passed |'), len(CASE_LIST))
        self.assertIn('Modules Excel changed on save: 1 (MarketRiskRunner).', text)
        self.assertIn('Parity: 0 paths run, 0 fields compared, 0 differing.', text)
        self.assertIn('Settings compared before and after every run: 6 (calculation, enable events, screen updating, '
                      'display status bar, status bar, enable cancel key), and the protection of 13 sheets. '
                      'Differing: 0. Not checked: 1 (cursor).', text)
        self.assertIn('- Not checked, cursor: ', text)
        self.assertIn(f'No case shows: {len(UNTESTED_NAMES)}.', text)
        for name in UNTESTED_NAMES:
            self.assertIn(f'- {name}: ', text)

    def test_the_table_names_each_changed_module_and_each_failure(self) -> None:
        found = by_hand()
        tests = found['tests']
        assert isinstance(tests, list)
        failed = [{**tests[0], 'result': 'failed', 'failures': ['run 1 ended wrongly']}, *tests[1:]]
        text = mac.table({**found, 'tests': failed,
                          'modules_differing_after_excel_save': ['EngineRunner', 'MarketRiskRunner']})
        self.assertIn('Modules Excel changed on save: 2 (EngineRunner, MarketRiskRunner).', text)
        self.assertIn('- base-success: run 1 ended wrongly', text)
        self.assertIn('Modules Excel changed on save: 0.', mac.table({**found, 'modules_differing_after_excel_save': []}))

    def test_verify_names_each_thing_that_is_wrong_and_nothing_else(self) -> None:
        good = by_hand()
        tests = good['tests']
        modules, sources, parity = good['modules'], good['sources'], good['parity']
        assert isinstance(tests, list) and isinstance(modules, dict) and isinstance(sources, dict)
        assert isinstance(parity, dict)
        did_not_pass = [f'Case {CASE_LIST[0][0]} did not pass.']
        listed = ['The receipt lists 18 cases, not the 18 of this commit in order.']
        changes: list[tuple[str, dict[str, object], list[str]]] = [
            ('another commit', {'commit': '0' * 40}, [f'The receipt is for commit {"0" * 40}, not this one.']),
            ('a module changed', {'modules': {**modules, 'EngineWriter': 'f' * 64}},
             ['A module source differs from the one the receipt was written for.']),
            ('a module missing', {'modules': {name: value for name, value in modules.items() if name != 'ParityCodec'}},
             ['A module source differs from the one the receipt was written for.']),
            *((f'{relative} changed', {'sources': {**sources, relative: 'f' * 64}},
               ['The cases, the driver, its script or the fixture builder differ from the ones the receipt was '
                'written for.']) for relative in SOURCE_FILES),
            ('no sources', {'sources': None},
             ['The cases, the driver, its script or the fixture builder differ from the ones the receipt was '
              'written for.']),
            ('a fixture missing', {'fixtures': {'standard': 'a' * 64, 'formula-in-ledger': 'c' * 64}},
             ['The receipt does not name the 3 fixture workbooks of this commit.']),
            ('a fixture without a hash', {'fixtures': {'standard': '', 'status-never-current': 'b' * 64,
                                                       'formula-in-ledger': 'c' * 64}},
             ['The receipt does not name the 3 fixture workbooks of this commit.']),
            ('a case missing', {'tests': tests[1:]}, ['The receipt lists 17 cases, not the 18 of this commit in order.']),
            ('two cases swapped', {'tests': [tests[1], tests[0], *tests[2:]]}, listed),
            ('a case under another invariant', {'tests': [{**tests[0], 'invariant': '7'}, *tests[1:]]}, listed),
            ('a case failed', {'tests': [{**tests[0], 'result': 'failed'}, *tests[1:]]}, did_not_pass),
            ('cells differing', {'tests': [{**tests[0], 'cells_differing': 3}, *tests[1:]]}, did_not_pass),
            ('no cell compared', {'tests': [{**tests[0], 'cells_compared': 0}, *tests[1:]]}, did_not_pass),
            ('a failure beside a passed result', {'tests': [{**tests[0], 'failures': ['run 1 ended wrongly']}, *tests[1:]]},
             did_not_pass),
            ('no failure list', {'tests': [{key: value for key, value in tests[0].items() if key != 'failures'},
                                           *tests[1:]]}, did_not_pass),
            ('settings not restored', {'settings_restored': False},
             ["Excel's settings or a sheet's protection were not restored."]),
            ('a setting differed', {'settings_differences': ['base-success: status bar']},
             ['The receipt lists settings that differed after a run.']),
            ('no difference list', {'settings_differences': None}, ['The receipt lists settings that differed after a run.']),
            ('a setting not compared', {'settings_checked': ['calculation']},
             ['The receipt does not name the 6 settings this commit compares.']),
            ('the unchecked setting not named', {'settings_not_checked': {}},
             ['The receipt does not name the 1 settings this commit leaves unchecked.']),
            ('the untested list not named', {'untested': {}},
             ['The receipt does not name the 16 things this commit says no case shows.']),
            *((f'{count} sheets checked', {'sheets_checked': count},
               [f'The receipt compared the protection of {count} sheets, not the 13 of the fixture.'])
              for count in (0, 1, 12, 14)),
            ('an engine module changed by the save', {'modules_differing_after_excel_save': ['EngineRunner']},
             ["Excel's save changed 1 modules other than the old runner: EngineRunner."]),
            ('every module changed by the save', {'modules_differing_after_excel_save': sorted(MODULE_FILES)},
             ["Excel's save changed 14 modules other than the old runner: EngineFactFields, EngineFacts, EngineInputs, "
              'EngineKernel, EnginePlan, EnginePolicy, EngineRunner, EngineSheetRead, EngineTypes, EngineWriter, '
              'ParityCodec, ParityFacts, ParityHarness, ParityLoader.']),
            ('no list of changed modules', {'modules_differing_after_excel_save': None},
             ["The receipt does not list the modules Excel's save changed."]),
            *((f'parity {name}', {'parity': {**parity, name: 7}},
               ['The parity counts are not those of the stub kernel: no path run, no field compared, none differing.'])
              for name in ('paths_run', 'fields_compared', 'fields_differing')),
            *((f'no {name}', {name: ''}, [f'The receipt names no {name}.'])
              for name in ('excel_build', 'macos_build', 'architecture')),
        ]
        self.assertEqual(len(changes), 37)
        for label, change, problems in changes:
            with self.subTest(label):
                self.assertEqual(mac.verify({**good, **change}), problems)
        with TemporaryDirectory() as scratch:
            fixture = Path(scratch) / 'fixture.xlsm'
            fixture.write_bytes(b'fictional workbook bytes')
            fixtures = good['fixtures']
            assert isinstance(fixtures, dict)
            named = {**good, 'fixtures': {**fixtures, 'standard': sha256(b'fictional workbook bytes').hexdigest()}}
            self.assertEqual(mac.verify(named, workbook=fixture), [])
            fixture.write_bytes(b'another workbook')
            self.assertEqual(mac.verify(named, workbook=fixture),
                             ['The workbook is not the fixture the receipt was written for.'])


if __name__ == '__main__':
    main()
