"""Check the Excel for Mac facts route up to Excel itself.

Excel is not started here: the route runs there only when a person runs
``tests/engine_facts_mac.py``. These tests hold everything else:

1. The packaged workbook holds every engine and harness module with its reviewed text
   (``test_the_workbook_holds_every_module_as_written``).
2. The fixture is every household with the pinned counts, and its digest changes with any
   file that decides what is compared (``test_the_fixture_is_pinned_and_its_digest_sees_one_byte``).
3. A run whose output equals the expected files gives a receipt that passes ``--verify``;
   the comparison counts a value with one bit changed as differing and a dropped line as
   missing (``Synthetic``, on a stand-in host that writes the expected values).
4. ``--verify`` refuses a receipt from another host, of another commit, with a value
   differing, a count short, a module changed since, a household that stopped with an
   error, or a refusal case answered differently from Python or not at all, and names each
   (``Synthetic``). It also recomputes the receipt from the files
   saved beside it, and refuses an edited saved value, edited counts or outcome, and a
   saved workbook or fixture that is not the one named (``Evidence``). The host's name is
   the run's own statement: no saved file shows it.
5. The Excel host opens the exact file, runs the facts mode on the folder and always
   closes the workbook; a change of Excel process is refused (``ExcelSteps``).
6. The whole route runs in headless LibreOffice from the packaged workbook's own module
   text: every value equal, and a household that stops with an error is named in the
   receipt while the others still compare (``RouteInLibreOffice``). Skipped without
   LibreOffice unless ``ENGINE_PARITY_REQUIRE_CALC=1``.
"""

from __future__ import annotations

import json
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_facts_mac as mac
import engine_fixture as fixture
import engine_parity as parity
import test_engine_facts_export as facts_export
from parity_fields import FACT_FIELDS
from vba_modules import ENGINE, HARNESS


class StandIn:
    """A host that writes each household's expected values as its actual values: an exact run."""

    name = mac.EXCEL

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def session(self, out: Path) -> Path:
        """A folder in the output folder."""
        folder = out / 'session'
        folder.mkdir()
        return folder

    def run(self, workbook: Path, folder: Path) -> str:
        """Write the expected values and refusal answers as the actual ones, an empty errors.txt and done.txt."""
        self.calls.append((workbook.name, folder.name))
        for name in (folder / 'households.txt').read_text(encoding='ascii').splitlines():
            (folder / name / 'actual_facts.txt').write_bytes((folder / name / 'expected_facts.txt').read_bytes())
        refusals = folder / fixture.REFUSALS
        (refusals / 'actual.txt').write_bytes((refusals / 'expected.txt').read_bytes())
        (folder / 'errors.txt').write_text('', encoding='ascii')
        (folder / 'done.txt').write_text('done\n', encoding='ascii')
        return 'stand-in'

    def discard(self, session: Path) -> None:
        """Remove the session folder."""
        from shutil import rmtree

        rmtree(session)


class Run:
    """One stand-in run of the whole fixture, shared by the tests of this module."""

    scratch: TemporaryDirectory[str]
    out: Path
    found: dict[str, Any]
    host: StandIn


def setUpModule() -> None:
    """Run the route once on the stand-in host."""
    Run.scratch = TemporaryDirectory(prefix='engine-facts-mac-')
    Run.out = Path(Run.scratch.name).resolve() / 'run'
    Run.host = StandIn()
    Run.found = mac.run_route(Run.out, Run.host)


def tearDownModule() -> None:
    """Remove the run."""
    Run.scratch.cleanup()


def exported() -> str:
    """The digest of the fixture the stand-in run kept."""
    return mac.fixture_digest(Run.out / mac.FIXTURE)


def compared(folder: Path) -> dict[str, Any]:
    """A receipt of the stand-in run, recounted over a changed copy of its fixture."""
    report = parity.compare_facts(folder, total=mac.VALUES)
    manifest = fixture.read_manifest(folder, FACT_FIELDS)
    return mac.receipt(mac.EXCEL, 'stand-in', Run.out / mac.WORKBOOK, folder, manifest, report, status='done',
                       detail='', errors=[], seconds=1.0)


class Packaging(TestCase):
    """The workbook and the fixture the route sends to Excel."""

    def test_the_workbook_holds_every_module_as_written(self) -> None:
        packaged = mac.packaged_sources(Run.out / mac.WORKBOOK)
        names = [module.name for module in (*ENGINE, *HARNESS)]
        self.assertEqual({name: packaged[name] for name in names}, mac.expected_sources())
        self.assertEqual(sorted(name for name in packaged if not name.startswith(('Sheet', 'ThisWorkbook'))),
                         sorted([*names, 'MarketRiskRunner']))
        self.assertEqual(Run.host.calls, [(mac.WORKBOOK, mac.FIXTURE)])
        self.assertFalse((Run.out / 'session').exists())

    def test_the_fixture_is_pinned_and_its_digest_sees_one_byte(self) -> None:
        self.assertEqual((mac.HOUSEHOLDS, mac.VALUES), (facts_export.HOUSEHOLDS, facts_export.VALUES))
        self.assertEqual((Run.found['households'], Run.found['values']['expected']), (mac.HOUSEHOLDS, mac.VALUES))
        files = mac.fixture_files(Run.out / mac.FIXTURE)
        self.assertEqual(len(files), 2 + 3 * mac.HOUSEHOLDS + len(fixture.REFUSAL_FILES))
        self.assertEqual((mac.REFUSALS, Run.found['refusals']), (facts_export.REFUSALS, {'cases': mac.REFUSALS, 'differing': []}))
        self.assertEqual(Run.found['fixture'], exported())
        self.assertEqual(Run.found['fixture_bytes'], sum((Run.out / mac.FIXTURE / one).stat().st_size for one in files))
        with TemporaryDirectory() as scratch:
            for relative in ('manifest.txt', f'{fixture.SIGNED_ZERO}/inputs.txt', 'texas-example/expected_facts.txt',
                             f'{fixture.REFUSALS}/cases.txt', f'{fixture.REFUSALS}/blank_law.txt',
                             f'{fixture.REFUSALS}/expected.txt'):
                copy = Path(scratch) / relative.replace('/', '-')
                copytree(Run.out / mac.FIXTURE, copy)
                text = (copy / relative).read_bytes()
                (copy / relative).write_bytes(text[:-2] + bytes([text[-2] ^ 1]) + text[-1:])
                self.assertNotEqual(mac.fixture_digest(copy), Run.found['fixture'], relative)


class Synthetic(TestCase):
    """The comparison and ``--verify`` on the stand-in run and on changed copies of it."""

    def problems(self, found: dict[str, Any]) -> list[str]:
        """``verify`` against the fixture the stand-in run kept."""
        return mac.verify(found, fixture=exported)

    def stand_in(self) -> dict[str, Any]:
        """The stand-in run's receipt, as Excel would write it."""
        return json.loads(json.dumps(Run.found))

    def test_an_exact_run_passes(self) -> None:
        found = self.stand_in()
        self.assertEqual(self.problems(found), [])
        self.assertEqual(found['values'], {'expected': mac.VALUES, 'compared': mac.VALUES, 'differing': 0,
                                           'missing': 0, 'extra': 0, 'repeated': 0})
        self.assertEqual((found['outcome'], found['detail'], found['household_errors']), ('done', '', []))

    def test_a_value_one_bit_off_is_counted_named_and_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            folder = Path(scratch) / 'fixture'
            copytree(Run.out / mac.FIXTURE, folder)
            actual = folder / 'texas-example' / 'actual_facts.txt'
            lines = actual.read_text(encoding='ascii').splitlines()
            place = next(k for k, line in enumerate(lines) if line.split()[4:5] == ['0'] and line.split()[5] != '0')
            fields = lines[place].split()
            lines[place] = ' '.join([*fields[:4], '1', *fields[5:]])
            actual.write_text('\n'.join(lines) + '\n', encoding='ascii')
            found = compared(folder)
        self.assertEqual((found['values']['compared'], found['values']['differing']), (mac.VALUES, 1))
        self.assertEqual(len(found['differences']), 1)
        self.assertTrue(found['differences'][0].startswith('texas-example path 0 year '))
        self.assertEqual(self.problems(found), ['1 values differing.'])

    def test_a_count_short_is_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            folder = Path(scratch) / 'fixture'
            copytree(Run.out / mac.FIXTURE, folder)
            actual = folder / 'ca-joint' / 'actual_facts.txt'
            actual.write_text(''.join(actual.read_text(encoding='ascii').splitlines(keepends=True)[:-1]),
                              encoding='ascii')
            found = compared(folder)
        self.assertEqual(self.problems(found), [f'The receipt compared {mac.VALUES - 1} of {mac.VALUES} values, not the '
                                                f'pinned {mac.VALUES}.', '1 values missing.'])

    def test_another_host_commit_module_or_household_error_is_refused(self) -> None:
        cases: dict[str, tuple[dict[str, Any], str]] = {
            'host': ({'host': 'LibreOffice'}, 'The receipt is from LibreOffice, not Excel for Mac.'),
            'commit': ({'commit': '0' * 40}, f'The receipt is for commit {"0" * 40}, not this one.'),
            'error': ({'household_errors': ['ca-joint path 1: Error 6: Overflow'], 'outcome': 'failed',
                       'detail': 'Error 20705: 1 households stopped with an error; errors.txt names each.'},
                      '1 households stopped with an error.'),
        }
        for label, (change, problem) in cases.items():
            with self.subTest(label):
                self.assertIn(problem, self.problems({**self.stand_in(), **change}))
        changed = {**mac.module_hashes(), 'EngineFacts': '0' * 64}
        with patch.object(mac, 'module_hashes', return_value=changed):
            self.assertEqual(self.problems(self.stand_in()),
                             ['A module source differs from the one the receipt was written for.'])
        self.assertEqual(mac.verify(self.stand_in(), fixture=lambda: '0' * 64),
                         ['The fixture files differ from the ones this commit exports.'])

    def test_a_refusal_answered_differently_or_not_at_all_is_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            folder = Path(scratch) / 'fixture'
            copytree(Run.out / mac.FIXTURE, folder)
            actual = folder / fixture.REFUSALS / 'actual.txt'
            lines = actual.read_text(encoding='ascii').splitlines()
            self.assertEqual(lines[16], 'owner-0: Error 20810: The account owner must be the primary or the spouse.')
            actual.write_text(''.join(f'{line}\n' for line in [*lines[:16], 'owner-0: none', *lines[17:]]), encoding='ascii')
            found = compared(folder)
            self.assertEqual(found['refusals'], {'cases': mac.REFUSALS, 'differing': [
                f"expected {lines[16]!r}, got 'owner-0: none'"]})
            self.assertEqual(self.problems(found), [f'The receipt holds {mac.REFUSALS} refusal cases with 1 answered '
                                                    f'differently, not the pinned {mac.REFUSALS} with none.'])
            self.assertIn(f"- refusal case: expected {lines[16]!r}, got 'owner-0: none'", mac.table(found))
            actual.unlink()
            self.assertEqual(len(compared(folder)['refusals']['differing']), mac.REFUSALS)
        # A receipt written before the refusal cases were compared holds none, and is refused.
        old = {key: value for key, value in self.stand_in().items() if key != 'refusals'}
        self.assertEqual(self.problems(old), [f'The receipt holds None refusal cases with 0 answered differently, not '
                                              f'the pinned {mac.REFUSALS} with none.'])

    def test_verify_exports_the_fixture_when_it_runs(self) -> None:
        """A fresh export is the fixture the run kept, and ``verify`` looks up the export when it is called."""
        self.assertEqual(mac.current_fixture_digest(), exported())
        with patch.object(mac, 'current_fixture_digest', lambda: '0' * 64):
            self.assertEqual(mac.verify(self.stand_in()),
                             ['The fixture files differ from the ones this commit exports.'])

    def test_the_command_exits_by_the_receipt(self) -> None:
        with TemporaryDirectory() as scratch, patch.object(mac, 'current_fixture_digest', exported):
            out = Path(scratch) / 'run'
            copytree(Run.out, out)
            for label, change, code in (('exact', {}, 0), ('short', {'households': mac.HOUSEHOLDS - 1}, 1)):
                path = out / f'{label}.json'
                path.write_text(json.dumps({**self.stand_in(), **change}), encoding='utf-8')
                with redirect_stdout(StringIO()) as said:
                    self.assertEqual(mac.main(['--verify', str(path)]), code, label)
                self.assertIn(f'{mac.HOUSEHOLDS - code} households', said.getvalue())
                self.assertIn(f'Refusals: {mac.REFUSALS} cases, 0 answered differently from Python.', said.getvalue())


class Evidence(TestCase):
    """``--verify`` recomputes the receipt from the files the run saved beside it."""

    def verify_copy(self, change: Any = None, receipt: dict[str, Any] | None = None) -> tuple[int, str]:
        """Copy the stand-in run, let ``change`` edit the copy, write the receipt into it and run ``--verify``."""
        with TemporaryDirectory() as scratch, patch.object(mac, 'current_fixture_digest', exported):
            out = Path(scratch) / 'run'
            copytree(Run.out, out)
            if change is not None:
                change(out)
            path = out / 'receipt.json'
            path.write_text(json.dumps(Run.found if receipt is None else receipt), encoding='utf-8')
            with redirect_stdout(StringIO()) as said:
                code = mac.main(['--verify', str(path)])
        return code, said.getvalue()

    def test_the_saved_run_gives_its_receipt_again(self) -> None:
        self.assertEqual(mac.check_evidence(Run.out, Run.found), [])
        self.assertEqual(self.verify_copy()[0], 0)

    def test_an_edited_saved_value_is_refused(self) -> None:
        def flip(out: Path) -> None:
            actual = out / mac.FIXTURE / 'texas-example' / 'actual_facts.txt'
            lines = actual.read_text(encoding='ascii').splitlines()
            place = next(k for k, line in enumerate(lines) if line.split()[4:5] == ['0'] and line.split()[5] != '0')
            fields = lines[place].split()
            lines[place] = ' '.join([*fields[:4], '1', *fields[5:]])
            actual.write_text('\n'.join(lines) + '\n', encoding='ascii')

        code, said = self.verify_copy(flip)
        self.assertEqual(code, 1)
        self.assertIn(f'The saved actual values give other counts than the receipt: {mac.VALUES} compared, '
                      '1 differing, 0 missing, 0 extra, 0 repeated.', said)
        self.assertIn('The saved actual values name other differences than the receipt.', said)

    def test_an_edited_saved_refusal_answer_is_refused(self) -> None:
        def unrefused(out: Path) -> None:
            actual = out / mac.FIXTURE / fixture.REFUSALS / 'actual.txt'
            lines = actual.read_text(encoding='ascii').splitlines()
            actual.write_text(''.join(f'{line}\n' for line in ['rate-plus-infinity: none', *lines[1:]]), encoding='ascii')

        code, said = self.verify_copy(unrefused)
        self.assertEqual(code, 1)
        self.assertIn(f'The saved refusal answers give {mac.REFUSALS} refusal cases, 1 answered differently, not what '
                      'the receipt says.', said)

    def test_edited_counts_or_outcome_in_the_receipt_are_refused(self) -> None:
        def failed(out: Path) -> None:
            (out / mac.FIXTURE / 'done.txt').write_text('failed\n', encoding='ascii')

        code, said = self.verify_copy(failed)
        self.assertEqual(code, 1)
        self.assertIn('The saved run files say failed with 0 household errors, not what the receipt says.', said)
        values = {**Run.found['values'], 'compared': mac.VALUES - 1, 'missing': 1}
        code, said = self.verify_copy(receipt={**Run.found, 'values': values})
        self.assertEqual(code, 1)
        self.assertIn('The saved actual values give other counts than the receipt', said)

    def test_a_missing_or_other_saved_workbook_or_fixture_is_refused(self) -> None:
        def other_workbook(out: Path) -> None:
            (out / mac.WORKBOOK).write_bytes((out / mac.WORKBOOK).read_bytes() + b'\0')

        def edited_input(out: Path) -> None:
            inputs = out / mac.FIXTURE / 'texas-example' / 'inputs.txt'
            inputs.write_bytes(inputs.read_bytes() + b'\n')

        code, said = self.verify_copy(other_workbook)
        self.assertEqual(code, 1)
        self.assertIn('The saved workbook is not the one the receipt names.', said)
        code, said = self.verify_copy(edited_input)
        self.assertEqual(code, 1)
        self.assertIn('The saved fixture is not the one the receipt names.', said)
        code, said = self.verify_copy(lambda out: (out / mac.WORKBOOK).unlink())
        self.assertEqual(code, 1)
        self.assertIn(f'The evidence folder holds no {mac.WORKBOOK} beside the receipt.', said)


class FakeExcel:
    """Excel's launcher, recorded: each call and the process id it reports."""

    def __init__(self, fail: str = '', pids: tuple[str, ...] = ('101', '101')) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.fail = fail
        self.pids = list(pids)

    def pid(self) -> str | None:
        """The next process id."""
        return self.pids.pop(0)

    def call(self, action: str, workbook: Path, *arguments: str) -> str:
        """Record one call; fail on the named action."""
        self.calls.append((action, workbook.name, *arguments))
        if action == self.fail:
            raise ValueError(f'{action} failed')
        return 'policy-unchanged|/Applications/Microsoft Excel.app/' if action == 'open' else 'ok'


class ExcelSteps(TestCase):
    """The Excel host's calls, with the launcher recorded instead of run."""

    def run_with(self, excel: FakeExcel) -> str:
        """Run the Excel host on the stand-in run's workbook with a recorded launcher."""
        with patch('engine_state_mac.Excel', return_value=excel), \
                patch('engine_state_mac.excel_build', return_value='16.0 (test)'):
            return mac.ExcelHost().run(Run.out / mac.WORKBOOK, Path('/container/fixture'))

    def test_the_exact_file_is_opened_run_and_closed(self) -> None:
        excel = FakeExcel()
        self.assertEqual(self.run_with(excel), '16.0 (test)')
        self.assertEqual(excel.calls, [('open', mac.WORKBOOK, mac.digest(Run.out / mac.WORKBOOK)),
                                       ('facts', mac.WORKBOOK, '/container/fixture'), ('close', mac.WORKBOOK)])

    def test_the_workbook_is_closed_when_the_run_fails_or_excel_changes(self) -> None:
        for excel, message in ((FakeExcel(fail='facts'), 'facts failed'),
                               (FakeExcel(pids=('101', '202')), 'The run changed Excel processes.')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.run_with(excel)
            self.assertEqual(excel.calls[-1], ('close', mac.WORKBOOK))

    def test_the_launcher_knows_the_facts_action(self) -> None:
        script = mac.engine_state_mac.SCRIPT.read_text(encoding='utf-8')
        self.assertIn('if actionName is "facts" then', script)
        self.assertIn('''run VB macro ("'" & expectedName & "'!ParityFacts_RunIn") arg1 (item 4 of argv)''', script)


class RouteInLibreOffice(TestCase):
    """The whole route with headless LibreOffice in Excel's place."""

    def setUp(self) -> None:
        """Settle a missing ``soffice`` by the fail-not-skip rule before a test builds, packages or exports.

        LibreOffice could not start after that work either, so the outcome is the same.
        """
        if parity.SOFFICE is None:
            missing = parity.Outcome('missing', 0.0, 'soffice was not found (set SOFFICE_BIN).')
            verdict, reason = parity.settle(missing, required=parity.calc_required())
            if verdict == 'fail':
                self.fail(reason)
            self.skipTest(reason)

    def route(self, out: Path, **options: Any) -> dict[str, Any]:
        """Run the route on LibreOffice; a run that cannot start or finish is settled by the fail-not-skip rule."""
        try:
            return mac.run_route(out, mac.CalcHost(), **options)
        except mac.HostDidNotFinish as stopped:
            verdict, reason = parity.settle(stopped.outcome, required=parity.calc_required())
            if verdict == 'fail':
                self.fail(reason)
            self.skipTest(reason)

    def test_every_value_is_equal_and_only_the_host_is_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            found = self.route(Path(scratch).resolve() / 'run')
        self.assertEqual((found['outcome'], found['detail'], found['household_errors']), ('done', '', []))
        self.assertEqual(found['values'], {'expected': mac.VALUES, 'compared': mac.VALUES, 'differing': 0,
                                           'missing': 0, 'extra': 0, 'repeated': 0})
        self.assertEqual(found['refusals'], {'cases': mac.REFUSALS, 'differing': []})
        self.assertEqual(mac.verify(found, fixture=exported), ['The receipt is from LibreOffice, not Excel for Mac.'])
        print(f'\nfacts route in LibreOffice: {found["households"]} households, {found["values"]["compared"]} values, '
              f'0 differing, {found["refusals"]["cases"]} refusal cases answered as Python answers them, in '
              f'{found["seconds"]} s')

    def test_a_household_that_stops_is_named_and_the_others_compare(self) -> None:
        households = fixture.fixture_households()
        name = 'x-mo-joint-o2-conv-aca'
        chosen = {'texas-example': households['texas-example'], name: households[name]}
        stopped = fixture.changed_plan(households[name], name, {102: -1})
        real_export = mac.export

        def export_then_change(folder: Path, given: Any = None) -> fixture.Manifest:
            """Export both plans, then give the second the coverage choice -1, which both engines refuse."""
            manifest = real_export(folder, given)
            fixture.write_blocks(folder / name / 'inputs.txt',
                                 fixture.plan_blocks(stopped, fixture.price_path(name, stopped)))
            return manifest

        with TemporaryDirectory() as scratch, patch.object(mac, 'export', export_then_change):
            found = self.route(Path(scratch).resolve() / 'run', households=chosen, total=mac.VALUES)
        self.assertEqual((found['outcome'], found['detail']),
                         ('failed', 'Error 20705: 1 households stopped with an error; errors.txt names each.'))
        self.assertEqual(found['household_errors'], [f'{name} path 0: Error 20810: An entered coverage choice must '
                                                     'be a whole number from 0 to 4.'])
        self.assertEqual(found['households_without_values'], [name])
        values = found['values']
        self.assertEqual((values['differing'], values['extra'], values['repeated']), (0, 0, 0))
        texas = households['texas-example']
        counts = fixture.value_counts(texas, fixture.price_path('texas-example', texas))
        self.assertEqual(values['compared'], counts['fact_values'] + counts['policy_values'])
        self.assertEqual(values['compared'] + values['missing'], values['expected'])
        self.assertGreater(values['missing'], 0)
        # The refusal cases are answered after the households, whatever stopped among them.
        self.assertEqual(found['refusals'], {'cases': mac.REFUSALS, 'differing': []})
        self.assertIn('1 households stopped with an error.', mac.verify(found, fixture=lambda: found['fixture']))
        with self.assertRaisesRegex(ValueError, 'coverage choice'):
            facts_export.facts.plan_facts(stopped)

if __name__ == '__main__':
    main()
