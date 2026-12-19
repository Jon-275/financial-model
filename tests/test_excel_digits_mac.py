"""Check the two hosts of the 17-digit measurement: Excel for Mac behind a fake launcher, and LibreOffice.

Excel is never started here. ``FakeExcel`` stands where ``osascript`` is: it records every
action the Excel host sends and does in Python what the macros and the saves do
(``test_excel_digits.StandIn``). The tests hold D6 and the ``timed-out`` state:

1. The steps, in order, each under its limit; ``open`` carries the file's SHA-256; the
   first save is copied before the second ``open``; the workbook is closed after a failure;
   a change of Excel process, an open workbook, a stale session and an evidence folder that
   exists or lies in the repository are refused (``ExcelSteps``).
2. A timeout in any phase writes ``timeout.json``, sends nothing more, removes nothing and
   makes the next run refuse until ``--clear-stale`` (``Timeouts``).
3. The module passes the port-rule lint, and the launcher script never quits Excel and
   closes only the named workbook (``Sources``).
4. The whole route in headless LibreOffice on the 2,001 doubles parity rule 8 measured
   (``RouteInLibreOffice``). Opt-in: it runs only with ``EXCEL_DIGITS_CALC=1`` and is
   skipped by name otherwise, so it adds no time to a pull request's Calc job.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
import excel_digits as digits
import excel_digits_mac as mac
import vba_lint
from engine_state_mac import digest
from test_excel_digits import SMALL, StandIn, totals
from vba_modules import VbaModule

STEPS = ['open', 'close', 'open', 'measure', 'save', 'close', 'open', 'readback', 'save', 'close']
PHASE_NAMES = ['probe', 'open-1', 'measure', 'save-1', 'close-1', 'open-2', 'readback', 'save-2', 'close-2']
CALC = 'EXCEL_DIGITS_CALC'
# LibreOffice's Range.Value2 returns these two of the 2,001 changed (engine_state_calc.VALUE2_CHANGES).
CALC_VALUE2 = {'2 -0.0': 'moved to 0.0', '28 1.0000000000000002': 'moved to 1.0'}
# What LibreOffice's save leaves of the 2,001, in each column and as reopened.
CALC_SAVED = {'exact': 706, 'moved': 1_295, 'refused': 0, 'cent_flips': 220, 'dollar_flips': 218}
CALC_DIGITS = {'1': 12, '6': 8, '7': 43, '8': 209, '9': 237, '11': 1, '13': 14, '14': 137, '15': 1_334, '16': 4,
               '17': 2}
CALC_PINNED = '26.8.3'


class FakeExcel:
    """What stands where ``osascript`` is: every action is recorded and done by the stand-in."""

    def __init__(self, out: Path | None = None, *, fail: str = '', late: str = '', error: str = '') -> None:
        self.out, self.fail, self.late, self.error = out, fail, late, error
        self.calls: list[tuple[str, ...]] = []
        self.stand = StandIn()
        self.checked: list[bool] = []
        self.process: str | None = None

    def pid(self) -> str | None:
        """One Excel process once the first event has started Excel."""
        return self.process

    def send(self, arguments: Sequence[str], limit: float) -> str:
        """Record one action; do it, fail it or time it out as the test asked."""
        action, name, path, seconds, *rest = arguments
        self.calls.append((action, name, seconds, str(limit), *rest))
        self.process = self.process or '41'
        place = f'{action}#{sum(call[0] == action for call in self.calls)}'
        if place == self.late:
            raise TimeoutExpired('osascript', limit)
        if place == self.fail:
            raise CalledProcessError(1, 'osascript', stderr=self.error or 'execution error: Excel got an error (-50)')
        workbook = Path(path)
        if action == 'open':
            self.checked.append(rest == [digest(workbook)])
            if self.out is not None and place == 'open#3':
                self.checked.append(digest(self.out / digits.SAVE1) == rest[0])
            return 'policy-unchanged|/Applications/Microsoft Excel.app/'
        if action == 'measure':
            self.stand.measure(workbook, Path(rest[0]))
        if action == 'readback':
            self.stand.readback(workbook, Path(rest[0]))
        return action

    def host(self, runs: Path) -> mac.ExcelHost:
        """The Excel host over this fake."""
        return mac.ExcelHost(send=self.send, pid=self.pid, runs=runs, build=lambda opened: '16.test (fake)')


class ExcelSteps(TestCase):
    """D6: what the Excel host sends, and what it refuses."""

    def setUp(self) -> None:
        scratch = TemporaryDirectory(prefix='excel-digits-mac-')
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()
        self.runs, self.out = self.scratch / 'runs', self.scratch / 'out'

    def test_excel_steps(self) -> None:
        fake = FakeExcel(self.out)
        host = fake.host(self.runs)
        found = digits.run_route(self.out, host, classes=SMALL)
        self.assertEqual([call[0] for call in fake.calls], STEPS)
        self.assertEqual([call[1] for call in fake.calls], [digits.PROBE] * 2 + [digits.WORKBOOK] * 8)
        self.assertEqual(fake.checked, [True] * 4)
        self.assertEqual([(call[2], call[3]) for call in fake.calls],
                         [(str(mac.TIMEOUTS[step]), str(mac.TIMEOUTS[step] + mac.GRACE)) for step in STEPS])
        self.assertEqual([phase['name'] for phase in found['phases']], [*PHASE_NAMES, 'scoring', 'whole'])
        self.assertEqual([phase['budget'] for phase in found['phases']],
                         [30.0, 30.0, 60.0, 30.0, 30.0, 30.0, 30.0, 30.0, 30.0, 30.0, 300.0])
        self.assertEqual((found['host'], found['host_build'], found['same_process'], found['outcome']),
                         (digits.EXCEL, '16.test (fake)', True, 'done'))
        self.assertEqual(sorted(found['sources']), ['tests/ExcelDigits.bas', 'tests/excel_digits.py',
                                                    'tests/excel_digits_mac.applescript', 'tests/excel_digits_mac.py'])
        self.assertEqual(sorted(found['shown']), ['tools/vba/harness/ParityCodec.bas', 'tools/xlsx_values.py'])
        self.assertEqual(list(self.runs.iterdir()), [])
        self.assertEqual(digits.verify(found, self.out, classes=SMALL, sources=mac.ExcelHost.sources), [])
        folders = {call[4] for call in fake.calls if call[0] in ('measure', 'readback')}
        self.assertEqual(len(folders), 1)
        self.assertEqual(Path(folders.pop()).parent, self.runs)

    def test_a_run_with_excel_already_open_asks_whether_a_workbook_is_open_first(self) -> None:
        fake = FakeExcel()
        fake.process = '41'
        found = digits.run_route(self.out, fake.host(self.runs), classes=SMALL)
        self.assertEqual([call[0] for call in fake.calls], ['ready', *STEPS])
        # The question is asked before the run begins: it is no phase of the run, and the receipt verifies.
        self.assertEqual([phase['name'] for phase in found['phases']], [*PHASE_NAMES, 'scoring', 'whole'])
        self.assertEqual(digits.verify(found, self.out, classes=SMALL, sources=mac.ExcelHost.sources), [])
        refused = FakeExcel(fail='ready#1', error='execution error: refused: Use an empty Excel session. (-2700)')
        refused.process = '41'
        with self.assertRaisesRegex(mac.ScriptError, 'Use an empty Excel session'):
            digits.run_route(self.scratch / 'other', refused.host(self.runs), classes=SMALL)
        self.assertFalse((self.scratch / 'other').exists())
        self.assertEqual(list(self.runs.iterdir()), [])

    def test_more_than_one_excel_process_is_refused_before_anything_is_written(self) -> None:
        def two() -> str | None:
            raise ValueError('Expected at most one Microsoft Excel process.')

        fake = FakeExcel()
        host = mac.ExcelHost(send=fake.send, pid=two, runs=self.runs)
        with self.assertRaisesRegex(ValueError, 'at most one Microsoft Excel process'):
            digits.run_route(self.out, host, classes=SMALL)
        self.assertEqual((fake.calls, self.out.exists(), self.runs.exists()), ([], False, False))

    def test_an_evidence_folder_that_exists_or_lies_in_the_repository_is_refused_first(self) -> None:
        fake = FakeExcel()
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            digits.run_route(self.out, fake.host(self.runs), classes=SMALL)
        with self.assertRaisesRegex(ValueError, 'never written into the repository'):
            digits.run_route(ROOT / 'scratch-excel-digits', fake.host(self.runs), classes=SMALL)
        self.assertEqual((fake.calls, self.runs.exists(), (ROOT / 'scratch-excel-digits').exists()), ([], False, False))

    def test_a_failure_closes_the_workbook_and_a_changed_process_is_refused(self) -> None:
        fake = FakeExcel(fail='measure#1')
        found = digits.run_route(self.out, fake.host(self.runs), classes=SMALL)
        self.assertEqual([call[0] for call in fake.calls], ['open', 'close', 'open', 'measure', 'close'])
        self.assertEqual((found['outcome'], found['step'], found['detail']),
                         ('failed', 'measure', 'ScriptError: execution error: Excel got an error (-50)'))
        self.assertEqual(list(self.runs.iterdir()), [])
        self.assertIn('The run did not finish done: failed at measure: ScriptError: execution error: Excel got an '
                      'error (-50)', digits.verify(found, self.out, classes=SMALL, sources=mac.ExcelHost.sources))
        moved = FakeExcel()
        pids = iter(['41', '41', '41', '41', '42'])
        host = mac.ExcelHost(send=moved.send, pid=lambda: next(pids, '42'), runs=self.runs, build=lambda opened: 'x')
        host.process = '41'
        found = digits.run_route(self.scratch / 'moved', host, classes=SMALL)
        self.assertEqual((found['outcome'], found['detail'], found['same_process']),
                         ('failed', 'ValueError: The run changed Excel processes.', False))

    def test_a_process_that_changes_at_the_last_close_fails_the_run(self) -> None:
        fake = FakeExcel()
        def pid() -> str | None:
            return None if not fake.calls else '41' if len(fake.calls) < len(STEPS) else '42'

        host = mac.ExcelHost(send=fake.send, pid=pid, runs=self.runs, build=lambda opened: 'x')
        found = digits.run_route(self.out, host, classes=SMALL)
        self.assertEqual([call[0] for call in fake.calls], STEPS)
        self.assertEqual((found['outcome'], found['step'], found['detail'], found['same_process']),
                         ('failed', 'readback', 'ValueError: The run changed Excel processes.', False))
        self.assertIn('The run did not stay in one host process.',
                      digits.verify(found, self.out, classes=SMALL, sources=mac.ExcelHost.sources))

    def test_a_file_excel_refuses_to_open_is_a_refused_probe_and_a_script_refusal_is_a_failed_run(self) -> None:
        fake = FakeExcel(fail='open#1', error='execution error: Microsoft Excel got an error: file format (-50)')
        found = digits.run_route(self.out, fake.host(self.runs), classes=SMALL)
        self.assertEqual([call[0] for call in fake.calls], ['open', *STEPS[2:]])
        self.assertEqual((found['probe'], found['left_out'], found['outcome']),
                         ('refused: execution error: Microsoft Excel got an error: file format (-50)', 29, 'done'))
        self.assertEqual(found['channels']['M3']['classes']['edge']['refused'], 29)
        ours = FakeExcel(fail='open#1', error='execution error: refused: Use an empty Excel session. (-2700)')
        found = digits.run_route(self.scratch / 'ours', ours.host(self.runs), classes=SMALL)
        self.assertEqual((found['outcome'], found['step'], [call[0] for call in ours.calls]),
                         ('failed', 'probe', ['open']))


class Timeouts(TestCase):
    """The ``timed-out`` state."""

    def test_a_timeout_keeps_the_session_and_says_so(self) -> None:
        places = ['open#1', 'close#1', 'open#2', 'measure#1', 'save#1', 'close#2', 'open#3', 'readback#1', 'save#2',
                  'close#3']
        phases = ['probe', 'probe', *PHASE_NAMES[1:]]
        for number, (place, phase) in enumerate(zip(places, phases, strict=True)):
            with self.subTest(place), TemporaryDirectory() as scratch:
                runs, out = Path(scratch).resolve() / 'runs', Path(scratch).resolve() / 'out'
                fake = FakeExcel(late=place) if number % 2 else FakeExcel(
                    fail=place, error='execution error: Microsoft Excel got an error: AppleEvent timed out. (-1712)')
                with self.assertRaises(digits.TimedOut):
                    digits.run_route(out, fake.host(runs), classes=SMALL)
                self.assertEqual([call[0] for call in fake.calls], STEPS[:number + 1])
                late = json.loads((out / 'timeout.json').read_text(encoding='utf-8'))
                session = Path(late['session'])
                self.assertEqual((late['phase'], late['pid'], session.parent, session.is_dir()),
                                 (phase, None if number == 0 else '41', runs, True))
                self.assertFalse((out / 'receipt.json').exists() or (out / digits.SESSION).exists())
                again = FakeExcel()
                with self.assertRaisesRegex(ValueError, f'An earlier run left 1 session folders: {session}'):
                    digits.run_route(Path(scratch) / 'again', again.host(runs), classes=SMALL)
                self.assertEqual((again.calls, (Path(scratch) / 'again').exists()), ([], False))
                if number:
                    with self.assertRaisesRegex(ValueError, 'Excel process 41 is still running. Quit Excel first.'):
                        mac.clear_stale(out, fake.host(runs))
                gone = FakeExcel()
                gone.process = '57' if number else None
                self.assertIn('and removed it', mac.clear_stale(out, gone.host(runs)))
                self.assertEqual((list(runs.iterdir()), (out / digits.SESSION / 'values.txt').is_file()), ([], True))
                with self.assertRaisesRegex(ValueError, 'already removed'):
                    mac.clear_stale(out, gone.host(runs))

    def test_a_session_of_another_harness_does_not_block_a_run(self) -> None:
        with TemporaryDirectory() as scratch:
            runs = Path(scratch).resolve() / 'runs'
            (runs / 'session-other').mkdir(parents=True)
            (runs / 'session-other' / 'base-success.xlsm').write_bytes(b'')
            found = digits.run_route(Path(scratch) / 'out', FakeExcel().host(runs), classes=SMALL)
            self.assertEqual((found['outcome'], [path.name for path in runs.iterdir()]), ('done', ['session-other']))
            with self.assertRaisesRegex(ValueError, "Only a harness session folder in Excel's container"):
                FakeExcel().host(runs).discard(Path(scratch).resolve())

    def test_the_command_exits_2_after_a_timeout_and_0_for_a_receipt_that_verifies(self) -> None:
        with TemporaryDirectory() as scratch:
            runs, out = Path(scratch).resolve() / 'runs', Path(scratch).resolve() / 'out'
            printed = StringIO()
            late = FakeExcel(late='save#1').host(runs)
            with patch.object(mac, 'ExcelHost', lambda: late), redirect_stdout(printed):
                self.assertEqual(mac.main([str(out)]), 2)
            self.assertIn('timed-out: save-1 did not answer within its limit', printed.getvalue())
            fake = FakeExcel()
            clean = runs.with_name('clean')
            with patch.object(mac, 'excel_pid', fake.pid), patch.object(mac, 'excel_runs', lambda: clean), \
                    patch.object(mac, 'osascript', fake.send), patch.object(mac, 'excel_build', lambda opened: 'x'), \
                    redirect_stdout(printed):
                done = Path(scratch) / 'done'
                self.assertEqual(mac.main([str(done)]), 0)
                self.assertEqual(mac.main(['--verify', str(done / 'receipt.json')]), 0)
                shown = StringIO()
                with redirect_stdout(shown):
                    self.assertEqual(mac.main(['--summary', str(done / 'receipt.json')]), 0)
                self.assertEqual(digits.verify_summary(json.loads(shown.getvalue())), [])
                (done / digits.SESSION / 'topword.txt').write_text('', encoding='ascii')
                with redirect_stdout(shown), redirect_stderr(shown):
                    self.assertEqual(mac.main(['--summary', str(done / 'receipt.json')]), 1)
                    self.assertEqual(mac.main(['--calc', '--verify', str(done / 'receipt.json')]), 1)

    def test_the_phase_timeouts(self) -> None:
        self.assertEqual(mac.TIMEOUTS, {'ready': 60, 'open': 60, 'close': 60, 'save': 60, 'measure': 120,
                                        'readback': 60})
        self.assertEqual(digits.EXCEL_BUDGETS, {'probe': 30.0, 'open': 30.0, 'measure': 60.0, 'save': 30.0,
                                                'close': 30.0, 'readback': 30.0})
        self.assertEqual(list(digits.EXCEL_TIMED), [*PHASE_NAMES, 'scoring', 'whole'])
        self.assertEqual(mac.CALC_TIMED, {'probe': 120.0, 'measure': 120.0, 'readback': 120.0, 'scoring': 30.0,
                                          'whole': 300.0})
        script = mac.SCRIPT.read_text(encoding='ascii')
        self.assertEqual(re.findall(r'with timeout of (.+) seconds', script), ['limitSeconds'])
        self.assertIn('set limitSeconds to (item 4 of argv) as integer', script)


class Sources(TestCase):
    """The module and the launcher script as text."""

    def test_the_module_passes_vba_lint(self) -> None:
        source = digits.MODULE.read_text(encoding='ascii')
        module = VbaModule('ExcelDigits', digits.MODULE, 'harness')
        self.assertEqual(vba_lint.lint_module(module, source), [])
        both = digits.module_texts()
        self.assertEqual(vba_lint.lint_project(both), [])
        # The lint knows no host name: the five it reports are Excel's own, and nothing else is undeclared.
        self.assertEqual(sorted({finding.message.split(' ')[0] for finding in vba_lint.undeclared_names(both)}),
                         ['ThisWorkbook', 'Val', 'VarType', 'Variant', 'Worksheet'])
        self.assertEqual(re.findall(r'^Public (?:Sub|Function) (\w+)', source, re.MULTILINE),
                         ['ExcelDigits_Measure', 'ExcelDigits_ReadBack'])
        self.assertNotIn(digits.MODULE.resolve(), [module.path.resolve() for module in vba_lint.HARNESS])

    def test_the_script_never_quits_excel_and_closes_only_the_named_workbook(self) -> None:
        script = mac.SCRIPT.read_text(encoding='ascii')
        code = '\n'.join(line for line in script.splitlines() if not line.strip().startswith('--'))
        self.assertNotIn('quit', code.lower())
        self.assertEqual(re.findall(r'^\s*close (.+)$', code, re.MULTILINE), ['book saving no'])
        self.assertEqual(len(re.findall(r'close book saving no', code)), 2)
        self.assertEqual(code.count('(count workbooks) is not 0 then error "refused: Use an empty Excel session.'), 2)
        self.assertIn('add to mru false', code)
        self.assertEqual(sorted(set(re.findall(r'actionName is "(\w+)"', code))),
                         ['close', 'measure', 'open', 'readback', 'ready', 'save'])
        self.assertTrue(str(mac.excel_runs()).endswith(
            'Library/Containers/com.microsoft.Excel/Data/Documents/financial-model-runs'))


class CalcSteps(TestCase):
    """What the LibreOffice host does to a copy LibreOffice saved, checked without LibreOffice."""

    def test_the_code_name_libreoffice_drops_is_written_back_and_no_cell_changes(self) -> None:
        rows = digits.chosen(SMALL)
        with TemporaryDirectory() as scratch:
            book = digits.package(Path(scratch), rows)
            self.assertFalse(mac.restore_code_name(book))
            with ZipFile(book) as archive:
                parts = {name: archive.read(name) for name in archive.namelist()}
            self.assertEqual(parts['xl/workbook.xml'].count(b' codeName="ThisWorkbook"'), 1)
            parts['xl/workbook.xml'] = parts['xl/workbook.xml'].replace(b' codeName="ThisWorkbook"', b'')
            book.unlink()
            with ZipFile(book, 'x') as output:
                for name, content in parts.items():
                    output.writestr(name, content)
            self.assertTrue(mac.restore_code_name(book))
            with ZipFile(book) as archive:
                after = {name: archive.read(name) for name in archive.namelist()}
            self.assertEqual(list(after), list(parts))
            self.assertEqual([name for name in parts if after[name] != parts[name]], ['xl/workbook.xml'])
            self.assertIn(b'codeName="ThisWorkbook"', after['xl/workbook.xml'])
            self.assertEqual(digits.check_packaged(book, rows), [])
            self.assertFalse(mac.restore_code_name(book))


class RouteInLibreOffice(TestCase):
    """The whole route with LibreOffice in Excel's place, on the 2,001 doubles of parity rule 8. Opt-in.

    This is the one place the workbook's own ``ExcelDigits`` module runs outside Excel. The
    figures pinned for LibreOffice 26.8.3 were observed there on 2026-12-17.
    """

    def setUp(self) -> None:
        if os.environ.get(CALC) != '1':
            self.skipTest(f'the LibreOffice route of the 17-digit measurement is opt-in: set {CALC}=1')
        if parity.SOFFICE is None:
            self.fail(f'{CALC}=1 and soffice was not found (set SOFFICE_BIN).')

    def test_the_route_sees_the_movement_libreoffice_is_known_to_make(self) -> None:
        with TemporaryDirectory(prefix='excel-digits-calc-') as scratch:
            out = Path(scratch).resolve() / 'out'
            found: dict[str, Any] = digits.run_route(out, mac.CalcHost(), classes=SMALL)
            print('\n' + digits.table(found), end='')
            self.assertEqual(digits.verify(found, out, host=mac.LIBREOFFICE, classes=SMALL,
                                           sources=mac.CalcHost.sources, budgets=mac.CALC_TIMED), [])
        channels = found['channels']
        for name in ('M1', 'M7', 'M10', 'M11'):
            self.assertEqual(totals(channels[name])['exact'], 2_001, name)
        self.assertTrue(channels['M6']['exact'])
        self.assertEqual([found['macros'][f'{phase}_start'] for phase in digits.PHASES], [digits.FULL_PRECISION] * 2)
        saved = channels['M4-written']
        self.assertGreater(totals(saved)['moved'], 0)
        if CALC_PINNED not in found['host_build']:
            print(f'Another LibreOffice than {CALC_PINNED}: the counts above are printed, not pinned.')
            return
        # Writing a cell moves two edges; reading the exact text of the file moves none.
        self.assertEqual({edge: state for edge, state in channels['M2']['edges'].items() if state != 'exact'},
                         CALC_VALUE2)
        self.assertEqual((totals(channels['M2'])['moved'], totals(channels['M3'])['exact']), (2, 2_001))
        # The save keeps 15 digits: both columns alike, and the reopened cells are the saved text.
        for name in ('M4-written', 'M4-scratch', 'M5-written', 'M5-scratch'):
            self.assertEqual(totals(channels[name]), CALC_SAVED, name)
        self.assertEqual(saved['digits'], CALC_DIGITS)
        self.assertEqual((saved['shortest'], saved['edges']['2 -0.0']), (706, 'moved to 0.0'))
        self.assertEqual(channels['M5-written']['own_text'], {'cells': 2_001, 'read_as_float_of_text': 2_001})
        # Line Input ends a line at LF too, unlike the model of Excel for Mac; Print # ends its line with LF.
        lines = channels['M6']
        self.assertEqual(([name for name, entry in lines['files'].items() if not entry['pieces_as_expected']],
                          lines['print_end']), (['lf', 'mixed'], 'LF'))
        self.assertEqual(found['fallbacks'], [])

    def test_the_macro_refuses_a_workbook_that_rounds_to_what_it_displays(self) -> None:
        rows = digits.chosen(('edge',))
        host = mac.CalcHost()
        with TemporaryDirectory(prefix='excel-digits-calc-') as scratch:
            folder = Path(scratch).resolve()
            digits.write_session(folder, rows)
            book = digits.package(folder, rows)
            with ZipFile(book) as archive:
                parts = {name: archive.read(name) for name in archive.namelist()}
            self.assertEqual(parts['xl/workbook.xml'].count(b'<calcPr '), 1)
            parts['xl/workbook.xml'] = parts['xl/workbook.xml'].replace(b'<calcPr ', b'<calcPr fullPrecision="0" ')
            book.unlink()
            with ZipFile(book, 'x') as output:
                for name, content in parts.items():
                    output.writestr(name, content)
            try:
                host.measure(book, folder)
            finally:
                if host.scratch is not None:
                    host.scratch.cleanup()
            state = digits.phase_state(folder)
            self.assertEqual((state['measure_start'], state['measure'], state['measure_error']),
                             ('PrecisionAsDisplayed 1', 'failed', 'Error 20720: Set precision as displayed is on.'))
            self.assertFalse((folder / 'back_transport.txt').exists())


if __name__ == '__main__':
    main()
