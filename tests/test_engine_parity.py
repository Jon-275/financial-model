"""Check the parity runner, its time limits, the fail-not-skip rule and the difference report.

The first classes need no LibreOffice: the runner is driven with a stand-in process.
``HeadlessLibreOffice`` runs the real VBA harness, a stub kernel, faulty stubs and faulty
fixture files in headless LibreOffice. Without ``soffice`` those tests are skipped and each
skip names the reason; ``ENGINE_PARITY_REQUIRE_CALC=1`` makes that a failure. All numbers
are fictional.
"""

from __future__ import annotations

import json
import math
import os
import re
import signal
import sys
import time
import warnings
from collections.abc import Callable
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import quote

import engine_parity as parity
import parity_fields
from vba_lint import undeclared_names
from engine_fixture import Key, Manifest, bits, ledger_line, read_ledger, write_ledger, write_manifest, write_values

STAND_IN = '''#!{python}
"""A stand-in for soffice: it acts as the FAKE_MODE variable says."""
import os, subprocess, sys, time
from pathlib import Path
folder, mode = Path(os.environ['ENGINE_PARITY_DIR']), os.environ['FAKE_MODE']
def write(name, text):
    (folder / name).write_text(text + '\\n')
def child():
    held = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)', sys.argv[1]],
                            start_new_session=True)
    inside = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])
    write('pids.txt', f'{{os.getpid()}} {{held.pid}} {{inside.pid}}')
if mode == 'done':
    write('started.txt', 'started'), write('done.txt', 'done')
elif mode == 'failed':
    write('started.txt', 'started'), write('error.txt', 'Error 11: Division by zero'), write('done.txt', 'failed')
elif mode == 'silent':
    write('started.txt', 'started')
elif mode == 'crash':
    sys.exit(3)
elif mode == 'loop':
    write('started.txt', 'started'), child(), time.sleep(600)
elif mode == 'never_started':
    child(), time.sleep(600)
elif mode == 'orphans':
    write('started.txt', 'started'), child()
elif mode == 'orphans_after_done':
    write('started.txt', 'started'), write('done.txt', 'done'), child()
elif mode == 'orphans_after_crash':
    write('started.txt', 'started'), child(), os.kill(os.getpid(), 9)
elif mode == 'linger':
    write('started.txt', 'started'), write('done.txt', 'done'), child(), time.sleep(20)
'''

STUB_HEAD = '''Option Explicit

' A test stub with the harness's error handling around a body the test supplies.

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' The body under test.
Private Sub Body(ByVal folderName As String)
'''

STUB_TAIL = '''End Sub

' Entry point: always leaves done.txt; error.txt names a failure.
Public Sub Stub_Run()
    Dim folderName As String
    Dim message As String
    folderName = Environ("ENGINE_PARITY_DIR")
    On Error GoTo Failed
    WriteText folderName & "/started.txt", "started"
    Body folderName
    WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    WriteText folderName & "/error.txt", message
    WriteText folderName & "/done.txt", "failed"
End Sub
'''

# The stub kernel with two faults: adding zero drops the sign of negative zero, and the
# value 1 comes back one unit in the last place too large.
WRONG_BODY = '''    Dim v() As Double
    Dim n As Long
    Dim k As Long
    Dim f As Integer
    Dim a As Double
    Dim x As Double
    Dim total As Double
    Dim sumLimit As Double
    Dim ulp As Double
    ParityCodec_Begin folderName
    n = ParityCodec_ReadValues(folderName & "/values.txt", v)
    sumLimit = 1
    For k = 1 To 40
        sumLimit = sumLimit * 2
    Next k
    ulp = 1
    For k = 1 To 52
        ulp = ulp / 2
    Next k
    f = FreeFile
    Open folderName & "/actual.txt" For Output As #f
    For k = 1 To n
        a = Abs(v(k))
        x = v(k) + 0
        If x = 1 Then x = x + ulp
        Print #f, ParityCodec_LedgerLine(0, 0, k, 1, x)
        Print #f, ParityCodec_LedgerLine(0, 0, k, 2, Sqr(a))
        If a > 0 Then Print #f, ParityCodec_LedgerLine(0, 0, k, 3, Log(a))
        If a <= 700 Then Print #f, ParityCodec_LedgerLine(0, 0, k, 4, Exp(v(k)))
        If a < sumLimit Then total = total + v(k)
    Next k
    Print #f, ParityCodec_LedgerLine(0, 0, 0, 5, total)
    Close #f
    ParityCodec_End
'''
RUNTIME_ERROR_BODY = '    Dim zero As Double\n    zero = 1 / zero\n'
ENDLESS_BODY = '    Do\n    Loop\n'
COMPILE_ERROR_MODULE = "Option Explicit\n\n' A module that does not compile.\nPublic Sub Broken()\n    If Then\nEnd Sub\n"
STUB_ENTRY = 'Standard.ParityStub.Stub_Run'

# Each file the line reader is given, with the lines it must return.
LINE_CASES: dict[str, tuple[bytes, list[str]]] = {
    'lf': (b'mode codec\nfields_digest ab\n', ['mode codec', 'fields_digest ab']),
    'crlf': (b'mode codec\r\nfields_digest ab\r\n', ['mode codec', 'fields_digest ab']),
    'open': (b'a\r\nb', ['a', 'b']),
    'blank': (b'a\n\nb\n', ['a', '', 'b']),
    'tail': (b'a\r\n\r\n', ['a', '']),
    'single': (b'\n', ['']),
    'empty': (b'', []),
}
# In Excel for Mac 16.118 Line Input ends a piece at LF and keeps a CR before it, and a CR alone
# ends no piece (docs/development/excel-digits.md). Each piece here is a return the reader may get,
# with the lines it must make of it; the cases are given to ParityCodec_PieceLines directly.
PIECE_CASES: tuple[tuple[str, list[str]], ...] = (
    ('mode codec\nfields_digest ab\n', ['mode codec', 'fields_digest ab']),
    ('a\n\nb', ['a', '', 'b']),
    ('a\r\nb\r\n', ['a', 'b']),
    ('\n', ['']),
    ('', ['']),
    ('a', ['a']),
)


def vba_text(text: str) -> str:
    """A VBA expression for text that may hold CR and LF."""
    parts = [f'"{part}"' for part in re.split('[\r\n]', text)]
    ends = ['Chr(13)' if one == '\r' else 'Chr(10)' for one in re.findall('[\r\n]', text)]
    return ' & '.join(item for pair in zip(parts, [*ends, '']) for item in pair if item)


LINES_BODY = (
    '    Dim names() As String\n    Dim lines() As String\n    Dim n As Long\n    Dim j As Long\n'
    '    Dim k As Long\n    Dim f As Integer\n'
    f'    names = Split("{" ".join(LINE_CASES)}", " ")\n'
    '    f = FreeFile\n    Open folderName & "/lines.txt" For Output As #f\n'
    '    For j = 0 To UBound(names)\n'
    '        n = ParityCodec_ReadLines(folderName & "/" & names(j) & ".txt", lines)\n'
    '        Print #f, names(j) & " " & CStr(n)\n'
    '        For k = 1 To n\n            Print #f, "[" & ParityCodec_Quote(lines(k)) & "]"\n        Next k\n'
    '    Next j\n'
    + ''.join(f'    n = ParityCodec_PieceLines({vba_text(piece)}, lines)\n'
              f'    Print #f, "piece{number} " & CStr(n)\n'
              '    For k = 1 To n\n        Print #f, "[" & ParityCodec_Quote(lines(k)) & "]"\n    Next k\n'
              for number, (piece, _) in enumerate(PIECE_CASES))
    + '    Close #f\n')

# Infinity and NaN cannot be written in source or sent through the transport, so this module
# builds them from their bits, with the same Put and Get the codec reads them by.
SPECIAL_MODULE = '''Option Explicit

' A test module: it builds numbers from their top 32 bits and asks the codec for their text.

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' The codec's text for the double with these top 32 bits and a zero low half, or its error.
Private Function Tried(ByVal folderName As String, ByVal topBits As Long) As String
    Dim f As Integer
    Dim lowBits As Long
    Dim x As Double
    On Error GoTo Refused
    f = FreeFile
    Open folderName & "/special.bin" For Binary As #f
    Put #f, 1, lowBits
    Put #f, 5, topBits
    Get #f, 1, x
    Close #f
    Tried = ParityCodec_Encode(x)
    Exit Function
Refused:
    Tried = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Finished
Finished:
End Function

' Entry point: always leaves done.txt; error.txt names a failure.
Public Sub Special_Run()
    Dim folderName As String
    Dim message As String
    Dim f As Integer
    Dim k As Long
    Dim found(1 To 6) As String
    folderName = Environ("ENGINE_PARITY_DIR")
    On Error GoTo Failed
    WriteText folderName & "/started.txt", "started"
    ParityCodec_Begin folderName
    found(1) = Tried(folderName, 2146435072)
    found(2) = Tried(folderName, -1048576)
    found(3) = Tried(folderName, 2146959360)
    found(4) = Tried(folderName, -524288)
    found(5) = Tried(folderName, 2146435071)
    found(6) = Tried(folderName, 1072693248)
    ParityCodec_End
    f = FreeFile
    Open folderName & "/special.txt" For Output As #f
    For k = 1 To 6
        Print #f, found(k)
    Next k
    Close #f
    WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    WriteText folderName & "/error.txt", message
    WriteText folderName & "/done.txt", "failed"
End Sub
'''


def stub(body: str) -> str:
    """A stub module around one body."""
    return STUB_HEAD + body + STUB_TAIL


def alive(pid: int) -> bool:
    """True while a process exists and is not a finished child waiting to be collected."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    listed = os.popen(f'ps -o stat= -p {pid}').read().strip()
    return bool(listed) and not listed.startswith('Z')


def gone(pids: list[int], within: float = 5.0) -> bool:
    """True once none of the processes is alive."""
    deadline = time.monotonic() + within
    while any(alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not any(alive(pid) for pid in pids)


class Settle(TestCase):
    """Invariant 3: a run that could not finish fails when Calc is required, and is a named skip otherwise."""

    def test_each_outcome_under_each_setting(self) -> None:
        cases = (
            ('done', False, 'run'), ('done', True, 'run'), ('failed', False, 'fail'), ('failed', True, 'fail'),
            ('timeout', False, 'skip'), ('timeout', True, 'fail'), ('missing', False, 'skip'),
            ('missing', True, 'fail'),
        )
        for status, required, verdict in cases:
            with self.subTest(status=status, required=required):
                got, reason = parity.settle(parity.Outcome(status, 1.0, 'why it ended'), required=required)
                self.assertEqual(got, verdict)
                if verdict != 'run':
                    self.assertIn(status, reason)
                    self.assertIn('why it ended', reason)
                if verdict == 'skip':
                    self.assertIn('ENGINE_PARITY_REQUIRE_CALC=1', reason)

    def test_only_the_value_one_requires_calc(self) -> None:
        for value, required in (('1', True), ('0', False), ('', False), ('true', False)):
            with self.subTest(value), patch.dict(os.environ, {parity.REQUIRE_CALC: value}):
                self.assertEqual(parity.calc_required(), required)
        with patch.dict(os.environ):
            os.environ.pop(parity.REQUIRE_CALC, None)
            self.assertFalse(parity.calc_required())


class Runner(TestCase):
    """Invariants 1 and 2, with a stand-in process instead of LibreOffice."""

    def setUp(self) -> None:
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name).resolve() / 'fixture'
        self.profile = Path(scratch.name).resolve() / 'profile'
        self.folder.mkdir()
        self.stand_in = Path(scratch.name) / 'stand-in'
        self.stand_in.write_text(STAND_IN.format(python=sys.executable))
        self.stand_in.chmod(0o755)
        self.addCleanup(self.stop_stand_ins)

    def stop_stand_ins(self) -> None:
        """Kill the processes a stand-in listed, so a failed test leaves none of them sleeping."""
        listed = self.folder / 'pids.txt'
        for pid in (int(text) for text in listed.read_text().split()) if listed.exists() else ():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def run_as(self, mode: str, *, limit: float = 20.0, start_limit: float = 20.0,
               started: bool = True) -> parity.Outcome:
        """Run the stand-in in one mode."""
        return parity.run_macro(
            self.profile, 'Standard.Any.Entry', {'ENGINE_PARITY_DIR': str(self.folder), 'FAKE_MODE': mode},
            done=self.folder / 'done.txt', limit=limit, start_limit=start_limit, soffice=str(self.stand_in),
            started=self.folder / 'started.txt' if started else None)

    def pids(self) -> list[int]:
        """The stand-in, its detached child that names the profile, and its child in the same group."""
        return [int(pid) for pid in (self.folder / 'pids.txt').read_text().split()]

    def test_a_run_that_writes_done_is_done(self) -> None:
        outcome = self.run_as('done')
        self.assertEqual((outcome.status, outcome.detail), ('done', ''))
        self.assertLess(outcome.seconds, 20)

    def test_a_run_that_writes_failed_is_failed_with_its_error_text(self) -> None:
        outcome = self.run_as('failed')
        self.assertEqual((outcome.status, outcome.detail), ('failed', 'Error 11: Division by zero'))

    def test_a_process_that_ends_without_a_done_file_is_failed(self) -> None:
        for mode, code in (('silent', 0), ('crash', 3)):
            with self.subTest(mode):
                outcome = self.run_as(mode)
                self.assertEqual(outcome.status, 'failed')
                self.assertIn(f'exit {code}', outcome.detail)

    def test_files_left_by_an_earlier_run_never_count(self) -> None:
        for name, text in (('done.txt', 'done'), ('error.txt', 'old error'), ('started.txt', 'started')):
            (self.folder / name).write_text(text)
        outcome = self.run_as('crash')
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('without a done-file', outcome.detail)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), [])
        (self.folder / 'started.txt').write_text('started')
        self.assertEqual(self.run_as('never_started', limit=30.0, start_limit=1.0).status, 'failed')
        self.assertTrue(gone(self.pids()))

    def test_no_done_file_by_the_limit_is_a_timeout_and_leaves_no_process(self) -> None:
        outcome = self.run_as('loop', limit=1.5)
        self.assertEqual(outcome.status, 'timeout')
        self.assertIn('1 other processes holding the profile', outcome.detail)
        self.assertTrue(1.5 <= outcome.seconds < 6, outcome.seconds)
        self.assertEqual(len(self.pids()), 3)
        self.assertTrue(gone(self.pids()), 'a process of the run is still alive')
        self.assertEqual(parity.holders(self.profile), [])

    def test_a_macro_that_never_starts_is_failed_at_the_start_limit_not_the_run_limit(self) -> None:
        outcome = self.run_as('never_started', limit=60.0, start_limit=1.0)
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('did not start within 1 s', outcome.detail)
        self.assertLess(outcome.seconds, 10)
        self.assertTrue(gone(self.pids()))
        self.assertEqual(parity.holders(self.profile), [])

    def test_without_a_started_file_to_watch_the_same_run_is_a_timeout(self) -> None:
        outcome = self.run_as('never_started', limit=1.5, start_limit=0.5, started=False)
        self.assertEqual(outcome.status, 'timeout')
        self.assertTrue(gone(self.pids()))

    def test_a_process_that_stays_after_its_done_file_is_stopped_and_still_done(self) -> None:
        began = time.monotonic()
        with patch.object(parity, 'EXIT_GRACE', 0.5):
            outcome = self.run_as('linger')
        self.assertEqual(outcome.status, 'done')
        self.assertLess(time.monotonic() - began, 10)
        self.assertTrue(gone(self.pids()))

    def test_a_process_that_ends_or_crashes_before_its_children_leaves_none_of_them(self) -> None:
        for mode, status in (('orphans', 'failed'), ('orphans_after_done', 'done'), ('orphans_after_crash', 'failed')):
            with self.subTest(mode=mode):
                self.stop_stand_ins()  # those of the mode before, when its check failed
                (self.folder / 'pids.txt').unlink(missing_ok=True)
                outcome = self.run_as(mode)
                self.assertEqual(outcome.status, status, outcome.detail)
                self.assertEqual(len(self.pids()), 3)
                self.assertTrue(gone(self.pids()), 'a child of the ended process is still alive')
                self.assertEqual(parity.holders(self.profile), [])

    def test_an_interrupted_run_leaves_no_process(self) -> None:
        wait, interrupted = time.sleep, []

        def interrupt(seconds: float) -> None:
            """Stand in for the wait between two looks at the run: interrupt once, when the stand-in has children."""
            if not interrupted and (self.folder / 'pids.txt').exists():
                interrupted.append(seconds)
                raise KeyboardInterrupt
            wait(seconds)

        with patch.object(parity.time, 'sleep', interrupt), self.assertRaises(KeyboardInterrupt):
            self.run_as('loop', limit=30.0)
        self.assertEqual(len(self.pids()), 3)
        self.assertTrue(gone(self.pids()), 'a process of the interrupted run is still alive')
        self.assertEqual(parity.holders(self.profile), [])

    def test_no_soffice_is_missing(self) -> None:
        for soffice in (None, str(self.folder / 'no-such-soffice')):
            with self.subTest(soffice):
                outcome = parity.run_macro(self.profile, 'Standard.Any.Entry', {}, done=self.folder / 'done.txt',
                                           limit=5.0, soffice=soffice)
                self.assertEqual(outcome.status, 'missing')
                self.assertEqual(parity.settle(outcome, required=True)[0], 'fail')
                self.assertEqual(parity.settle(outcome, required=False)[0], 'skip')
        self.assertEqual(parity.create_profile(self.profile, soffice=None).status, 'missing')
        self.assertEqual(parity.soffice_version(None), 'missing')


class Profile(TestCase):
    """The profile library the runner installs."""

    def test_the_library_holds_each_module_with_vba_support_added(self) -> None:
        with TemporaryDirectory() as scratch:
            profile = Path(scratch) / 'profile'
            with self.assertRaisesRegex(ValueError, 'create_profile first'):
                parity.install_profile(profile, {'One': 'Option Explicit\n'})
            library = profile / 'user' / 'basic' / 'Standard'
            library.mkdir(parents=True)
            (library / 'Module1.xba').write_text('left by LibreOffice')
            parity.install_profile(profile, {
                'One': 'Attribute VB_Name = "One"\nOption Explicit\nPublic Sub A()\n    If 1 < 2 And 3 > 2 Then Beep\n'
                       'End Sub\n',
                'Two': 'Option Explicit\n'})
            self.assertEqual(sorted(path.name for path in library.iterdir()), ['One.xba', 'Two.xba', 'script.xlb'])
            one = (library / 'One.xba').read_text()
            self.assertIn('script:name="One"', one)
            self.assertIn('>Option VBASupport 1\nOption Explicit\nPublic Sub A()\n', one)
            self.assertIn('If 1 &lt; 2 And 3 &gt; 2 Then Beep', one)
            self.assertNotIn('Attribute', one)
            index = (library / 'script.xlb').read_text()
            self.assertLess(index.index('library:name="One"'), index.index('library:name="Two"'))

    def test_the_harness_sources_follow_the_port_rules_this_unit_can_check(self) -> None:
        sources = parity.harness_sources()
        self.assertEqual(list(sources), ['ParityCodec', 'ParityHarness'])
        procedure = re.compile(r'^(Public |Private )?(Sub|Function) \w+')
        for name, source in sources.items():
            rows = source.splitlines()
            code = '\n'.join(row.split("'")[0] for row in rows)
            with self.subTest(name):
                self.assertEqual(rows[0], 'Option Explicit')
                for word in ('VBASupport', 'MsgBox', 'InputBox', 'Option Base', '&H', '^', 'IIf', 'Variant'):
                    self.assertNotIn(word, code)
                self.assertFalse(re.findall(r'\d{16,}', code), 'a literal over 15 digits')
                for number, row in enumerate(rows):
                    if procedure.match(row):
                        self.assertTrue(rows[number - 1].startswith("'"), f'{row} has no header comment')
        for entry in ('Parity_Run', 'Parity_RunIn'):
            self.assertRegex(sources['ParityHarness'], rf'(?m)^Public Sub {entry}\(')

    def test_no_harness_module_reads_a_file_by_line_input(self) -> None:
        # In Excel for Mac 16.118 Line Input ends a piece at LF and keeps a CR before it, so every file is read
        # by ParityCodec_ReadLines, which splits each piece again at LF and drops that CR (ParityCodec_PieceLines).
        from vba_modules import HARNESS, sources

        for name, source in sources(HARNESS).items():
            code = '\n'.join(row.split("'")[0] for row in source.splitlines())
            reader = code[code.index('Function ParityCodec_ReadLines('):] if name == 'ParityCodec' else ''
            reader = reader[:reader.index('End Function')] if reader else ''
            with self.subTest(name):
                self.assertEqual(code.count('Line Input'), reader.count('Line Input'))
                self.assertEqual(code.count('For Input As'), reader.count('For Input As'))
                self.assertIn('= ParityCodec_PieceLines(piece, parts)', reader or '= ParityCodec_PieceLines(piece, parts)')

    def test_every_name_the_harness_uses_is_declared_in_the_modules_installed_with_it(self) -> None:
        # A strict host refuses to compile a module that names a constant or a procedure of a module that is
        # not installed, and then no mode can start. The codec and transform modes are installed without the
        # engine's modules, so the modules they run on may name none of them.
        sources = parity.harness_sources()
        self.assertEqual(list(sources), ['ParityCodec', 'ParityHarness'])
        self.assertEqual([str(finding) for finding in undeclared_names(sources)], [])
        added = ("\n' The token of one cell.\nPrivate Function StoreToken(ByVal r As Long) As String\n"
                 '    If EngineInputs_Kind(1, r, 1) = ENGINE_CELL_BLANK Then StoreToken = "b"\nEnd Function\n')
        self.assertEqual([(finding.module, finding.rule, finding.message.split()[0])
                          for finding in undeclared_names({**sources, 'ParityHarness': sources['ParityHarness'] + added})],
                         [('ParityHarness', 'undeclared', 'ENGINE_CELL_BLANK'),
                          ('ParityHarness', 'undeclared', 'EngineInputs_Kind')])

    def test_every_name_the_loader_uses_is_declared_in_the_modules_installed_with_it(self) -> None:
        # The loader is installed beside the kernel modules, so the check is given their sources.
        sources = parity.loader_sources()
        self.assertEqual(list(sources), ['EngineTypes', 'EngineFactFields', 'EngineInputs', 'EnginePlan', 'EngineFacts',
                                         'EnginePolicy', 'EngineKernel', 'ParityCodec', 'ParityHarness', 'ParityLoader',
                                         'ParityFacts'])
        self.assertEqual([str(finding) for finding in undeclared_names(sources)], [])
        for entry in ('ParityLoader_Run', 'ParityLoader_RunIn'):
            self.assertRegex(sources['ParityLoader'], rf'(?m)^Public Sub {entry}\(')
        self.assertEqual(parity.LOADER_ENTRY, 'Standard.ParityLoader.ParityLoader_Run')
        # Without the engine the loader could not compile: that is why it is a module of its own.
        alone = {name: source for name, source in sources.items() if not name.startswith('Engine')}
        missing = {finding.message.split()[0] for finding in undeclared_names(alone)}
        self.assertEqual({finding.module for finding in undeclared_names(alone)}, {'ParityLoader', 'ParityFacts'})
        self.assertLessEqual({'EngineInputs_Clear', 'EngineInputs_Kind', 'ENGINE_CELL_BLANK'}, missing)
        # A name that no installed module declares is still found with the engine's sources there.
        for old, new, name in (('ENGINE_CELL_BLANK', 'ENGINE_CELL_EMPTY', 'ENGINE_CELL_EMPTY'),
                               ('    EngineInputs_Clear\n', '    EngineInputs_Reset\n', 'EngineInputs_Reset'),
                               ('Parity_ReadMode(folderName)', 'ReadMode(folderName)', 'ReadMode')):
            with self.subTest(name=name):
                self.assertEqual(sources['ParityLoader'].count(old), 1)
                changed = {**sources, 'ParityLoader': sources['ParityLoader'].replace(old, new)}
                self.assertEqual([(finding.module, finding.rule, finding.message)
                                  for finding in undeclared_names(changed)],
                                 [('ParityLoader', 'undeclared', f'{name} is declared in no module of this set.')])

    def test_the_harness_holds_the_digests_of_todays_field_lists(self) -> None:
        rows = parity.harness_sources()['ParityHarness'].splitlines()
        self.assertEqual([row for row in rows if '_DIGEST As String' in row], parity_fields.harness_constants())
        self.assertEqual(parity_fields.harness_constants(), [
            f'Private Const FIELDS_DIGEST As String = "{parity_fields.fields_digest(parity_fields.FIELDS)}"',
            f'Private Const STUB_FIELDS_DIGEST As String = "{parity_fields.fields_digest(parity.STUB_FIELDS)}"',
            f'Private Const FACT_FIELDS_DIGEST As String = "{parity_fields.fields_digest(parity_fields.FACT_FIELDS)}"'])
        self.assertEqual(parity.STUB_FIELDS, ('Stub!echo', 'Stub!sqr', 'Stub!log', 'Stub!exp', 'Stub!sum'))
        self.assertEqual([parity_fields.mode_fields(mode) is parity.STUB_FIELDS
                          for mode in ('codec', 'transform', 'loader', 'base', 'audit', 'paths', 'full')],
                         [True, True, False, False, False, False, False])
        self.assertIs(parity_fields.mode_fields('facts'), parity_fields.FACT_FIELDS)
        # A changed list changes the lines, so a harness that still holds the old ones fails this test.
        held = [row for row in rows if '_DIGEST As String' in row]
        with patch.object(parity_fields, 'FIELDS', (*parity_fields.FIELDS[1:], parity_fields.FIELDS[0])):
            self.assertEqual([one == other for one, other in zip(parity_fields.harness_constants(), held)], [False, True, True])
        with patch.object(parity_fields, 'STUB_FIELDS', (*parity.STUB_FIELDS, 'Stub!new')):
            self.assertEqual([one == other for one, other in zip(parity_fields.harness_constants(), held)], [True, False, True])
        with patch.object(parity_fields, 'FACT_FIELDS', (*parity_fields.FACT_FIELDS[1:], parity_fields.FACT_FIELDS[0])):
            self.assertEqual([one == other for one, other in zip(parity_fields.harness_constants(), held)], [True, True, False])


class Report(TestCase):
    """Invariants 4 and 5: the comparison is on bits, and nothing is dropped."""

    FIELDS = ('Stub!a', 'Stub!b', 'Stub!c')

    def test_equal_ledgers_are_exact(self) -> None:
        # The smallest normal double: a subnormal value fails a comparison (test_cell_numbers).
        rows: dict[Key, float] = {(0, 0, 2027, 1): 0.1, (0, 0, 2027, 2): -0.0,
                                  (1, 1, 2030, 3): 2.2250738585072014e-308}
        report = parity.compare_values(rows, dict(rows), self.FIELDS)
        self.assertTrue(report.exact)
        self.assertTrue(report.passes)
        self.assertEqual(report.summary(), '3 values compared, 0 differing, 0 missing, 0 extra, 0 repeated')
        self.assertEqual(report.compared_by_field, {'Stub!a': 1, 'Stub!b': 1, 'Stub!c': 1})

    def test_a_comparison_of_no_values_is_never_exact(self) -> None:
        report = parity.compare_values({}, {}, self.FIELDS)
        self.assertEqual(report.summary(), '0 values compared, 0 differing, 0 missing, 0 extra, 0 repeated')
        self.assertFalse(report.exact)
        self.assertFalse(report.passes)
        with TemporaryDirectory() as scratch:
            expected, actual = Path(scratch) / 'expected.txt', Path(scratch) / 'actual.txt'
            write_ledger(expected, {})
            write_ledger(actual, {})
            report = parity.compare(expected, actual, self.FIELDS)
            self.assertEqual((report.compared, report.exact, report.passes), (0, False, False))
            report.write(Path(scratch) / 'report.json')
            saved = json.loads((Path(scratch) / 'report.json').read_text())
        self.assertEqual((saved['exact'], saved['passes'], saved['compared']), (False, False, 0))

    def test_a_value_written_twice_is_not_exact_even_when_every_value_is_equal(self) -> None:
        rows: dict[Key, float] = {(0, 0, 2027, 1): 1.0, (0, 0, 2028, 1): 2.0}
        with TemporaryDirectory() as scratch:
            expected, actual = Path(scratch) / 'expected.txt', Path(scratch) / 'actual.txt'
            write_ledger(expected, rows)
            write_ledger(actual, rows)
            self.assertTrue(parity.compare(expected, actual, self.FIELDS).exact)
            actual.write_text(actual.read_text() + actual.read_text().splitlines()[0] + '\n')
            report = parity.compare(expected, actual, self.FIELDS)
        self.assertEqual((report.compared, report.differing, report.missing, report.extra, report.repeated),
                         (2, 0, 0, 0, 1))
        self.assertFalse(report.exact)
        self.assertFalse(report.passes)

    def test_every_field_gates_unless_a_decision_names_it(self) -> None:
        self.assertEqual(parity.NOT_GATED_FIELDS, ())
        expected: dict[Key, float] = {(0, 0, 2027, 1): 1.0, (0, 0, 2027, 2): 2.0, (0, 0, 2027, 3): 3.0,
                                      (0, 0, 2028, 3): 4.0}
        actual = {**expected, (0, 0, 2027, 3): 3.5}
        report = parity.compare_values(expected, actual, self.FIELDS)
        self.assertEqual((report.gated_fields, report.not_gated_fields), (self.FIELDS, ()))
        self.assertFalse(report.passes)
        self.assertEqual(report.gate_line(), 'gated: 1 of 4 values differ in 3 fields (Stub!a, Stub!b, Stub!c); '
                         'not gated: 0 of 0 values differ in 0 fields (none)')
        exempt = parity.compare_values(expected, actual, self.FIELDS, not_gated=('Stub!c',))
        self.assertEqual((exempt.gated_fields, exempt.not_gated_fields), (('Stub!a', 'Stub!b'), ('Stub!c',)))
        self.assertEqual((exempt.exact, exempt.passes), (False, True))
        self.assertEqual(exempt.gate_line(), 'gated: 0 of 2 values differ in 2 fields (Stub!a, Stub!b); '
                         'not gated: 1 of 2 values differ in 1 fields (Stub!c)')
        other = parity.compare_values(expected, {**expected, (0, 0, 2027, 1): 1.5}, self.FIELDS, not_gated=('Stub!c',))
        self.assertFalse(other.passes)
        absent = parity.compare_values(expected, {(0, 0, 2027, 1): 1.0}, self.FIELDS, not_gated=('Stub!c',))
        self.assertEqual((absent.missing, absent.passes), (3, False))
        with self.assertRaisesRegex(ValueError, '1 not-gated fields are not in the field list: Stub!z'):
            parity.compare_values(expected, actual, self.FIELDS, not_gated=('Stub!z',))
        with TemporaryDirectory() as scratch:
            for name, one in (('all', report), ('exempt', exempt)):
                one.write(Path(scratch) / f'{name}.json')
            saved = {name: json.loads((Path(scratch) / f'{name}.json').read_text()) for name in ('all', 'exempt')}
        gate = ('exact', 'passes', 'gated_fields', 'gated_compared', 'gated_differing', 'not_gated_fields',
                'not_gated_compared', 'not_gated_differing')
        self.assertEqual({key: saved['all'][key] for key in gate},
                         {'exact': False, 'passes': False, 'gated_fields': list(self.FIELDS), 'gated_compared': 4,
                          'gated_differing': 1, 'not_gated_fields': [], 'not_gated_compared': 0,
                          'not_gated_differing': 0})
        self.assertEqual({key: saved['exempt'][key] for key in gate},
                         {'exact': False, 'passes': True, 'gated_fields': ['Stub!a', 'Stub!b'], 'gated_compared': 2,
                          'gated_differing': 0, 'not_gated_fields': ['Stub!c'], 'not_gated_compared': 2,
                          'not_gated_differing': 1})

    def test_a_number_or_a_line_that_came_back_changed_missing_or_extra_is_counted(self) -> None:
        self.assertEqual(parity.changed_values([0.0, 1.0, 0.1], [0.0, 1.0, 0.1]), 0)
        self.assertEqual(parity.changed_values([0.0, 1.0], [-0.0, 1.0]), 1)
        self.assertEqual(parity.changed_values([0.1], [math.nextafter(0.1, 1.0)]), 1)
        self.assertEqual(parity.changed_values([1.0, 2.0, 3.0], [1.0]), 2)
        self.assertEqual(parity.changed_values([1.0], [1.0, 2.0]), 1)
        self.assertEqual(parity.changed_lines(['block a 1 1', 'b'], ['block a 1 1', 'b']), 0)
        self.assertEqual(parity.changed_lines(['block a 1 1', 'b'], ['block a 1 1', 'l 1']), 1)
        self.assertEqual(parity.changed_lines(['block a 1 1', 'b'], ['block a 1 1']), 1)
        self.assertEqual(parity.changed_lines(['block a 1 1'], ['block a 1 1', 'b', 'b']), 2)

    def test_one_unit_in_the_last_place_and_the_sign_of_zero_are_differences(self) -> None:
        expected: dict[Key, float] = {(0, 0, 2027, 1): 0.1, (0, 0, 2027, 2): 0.0, (0, 0, 2028, 1): 100.0}
        actual = {(0, 0, 2027, 1): math.nextafter(0.1, 1.0), (0, 0, 2027, 2): -0.0, (0, 0, 2028, 1): 100.0}
        self.assertEqual(expected[(0, 0, 2027, 2)], actual[(0, 0, 2027, 2)])
        self.assertLess(abs(expected[(0, 0, 2027, 1)] - actual[(0, 0, 2027, 1)]), 2e-17)
        report = parity.compare_values(expected, actual, self.FIELDS)
        self.assertFalse(report.exact)
        self.assertEqual((report.compared, report.differing), (3, 2))
        self.assertEqual(report.by_field, {'Stub!a': 1, 'Stub!b': 1})
        self.assertEqual(report.first, [
            parity.Difference(0, 0, 2027, 'Stub!a', '0x1.999999999999ap-4', '0x1.999999999999bp-4'),
            parity.Difference(0, 0, 2027, 'Stub!b', '0x0.0p+0', '-0x0.0p+0')])
        self.assertEqual((report.differing_in(('Stub!a',)), report.differing_in(('Stub!c',))), (1, 0))

    def test_the_report_counts_every_difference_and_lists_the_first_twenty(self) -> None:
        expected: dict[Key, float] = {(trial, 0, 2027, 1 + trial % 2): float(trial) for trial in range(1, 31)}
        actual = {key: value + 0.5 for key, value in expected.items()}
        report = parity.compare_values(expected, actual, self.FIELDS)
        self.assertEqual((report.compared, report.differing), (30, 30))
        self.assertEqual(report.by_field, {'Stub!a': 15, 'Stub!b': 15})
        self.assertEqual(len(report.first), 20)
        self.assertEqual([difference.trial for difference in report.first], list(range(1, 21)))

    def test_missing_extra_and_repeated_values_are_counted_and_named(self) -> None:
        with TemporaryDirectory() as scratch:
            expected, actual = Path(scratch) / 'expected.txt', Path(scratch) / 'actual.txt'
            write_ledger(expected, {(0, 0, 2027, 1): 1.0, (0, 0, 2028, 1): 2.0, (0, 0, 2029, 2): 3.0})
            write_ledger(actual, {(0, 0, 2027, 1): 1.0, (0, 0, 2030, 3): 4.0})
            actual.write_text(actual.read_text() + '0 0 2027 1 0 67108864 0 -51\n')
            report = parity.compare(expected, actual, self.FIELDS)
            self.assertEqual(read_ledger(actual, self.FIELDS)[1], [(0, 0, 2027, 1)])
            self.assertFalse(report.exact)
            self.assertEqual((report.compared, report.differing, report.missing, report.extra, report.repeated),
                             (1, 0, 2, 1, 1))
            self.assertEqual(report.first_missing, ['trial 0 policy 0 year 2028 Stub!a',
                                                    'trial 0 policy 0 year 2029 Stub!b'])
            self.assertEqual(report.first_extra, ['trial 0 policy 0 year 2030 Stub!c'])
            path = Path(scratch) / 'parity-report.json'
            report.write(path)
            saved = json.loads(path.read_text())
        self.assertEqual({key: saved[key] for key in ('exact', 'compared', 'differing', 'missing', 'extra',
                                                       'repeated')},
                         {'exact': False, 'compared': 1, 'differing': 0, 'missing': 2, 'extra': 1, 'repeated': 1})
        self.assertEqual(set(saved), {'exact', 'passes', 'fields', 'gated_fields', 'gated_compared', 'gated_differing',
                                      'not_gated_fields', 'not_gated_compared', 'not_gated_differing', 'compared',
                                      'differing', 'by_field', 'compared_by_field', 'first', 'missing', 'extra',
                                      'repeated', 'first_missing', 'first_extra', 'subnormal', 'subnormal_allowed',
                                      'first_subnormal'})
        self.assertEqual(saved['fields'], list(self.FIELDS))

    def test_a_saved_difference_names_trial_policy_year_field_and_both_values(self) -> None:
        report = parity.compare_values({(7, 1, 2031, 3): 1.0}, {(7, 1, 2031, 3): 1.5}, self.FIELDS)
        with TemporaryDirectory() as scratch:
            report.write(Path(scratch) / 'report.json')
            saved = json.loads((Path(scratch) / 'report.json').read_text())
        self.assertEqual(saved['first'], [{'trial': 7, 'policy': 1, 'year': 2031, 'field': 'Stub!c',
                                           'expected': '0x1.0000000000000p+0', 'actual': '0x1.8000000000000p+0'}])


class Facts(TestCase):
    """Invariants 10 to 13: the facts comparison against a stand-in for the VBA output, written by Python."""

    exported: Path
    total: int
    names: tuple[str, ...]

    @classmethod
    def setUpClass(cls) -> None:
        import python_baseline as baseline
        from engine_fixture import export_facts
        from risk_engine.plan_inputs import load_plan_inputs

        scratch = TemporaryDirectory(prefix='engine-facts-')
        cls.addClassCleanup(scratch.cleanup)
        cls.exported = Path(scratch.name).resolve() / 'fixture'
        cls.names = ('texas-example', 'x-tx-single-aca')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)   # openpyxl names a print area it does not read
            households = {name: load_plan_inputs(baseline.WORKBOOK, overrides=baseline.read(name)['entered']['overrides'])
                          for name in cls.names}
        cls.total = export_facts(cls.exported, households).counts['values']

    def stand_in(self, change: Callable[[dict[Key, float]], dict[Key, float] | str] | None = None, *,
                 household: str = 'x-tx-single-aca') -> Path:
        """A copy of the fixture with the VBA output written by Python: the expected values, one household changed."""
        scratch = TemporaryDirectory(prefix='engine-facts-run-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'
        copytree(self.exported, folder)
        for name in self.names:
            copyfile(folder / name / 'expected_facts.txt', folder / name / 'actual_facts.txt')
        if change is not None:
            rows, _ = read_ledger(folder / household / 'expected_facts.txt', parity_fields.FACT_FIELDS)
            changed = change(dict(rows))
            if isinstance(changed, str):
                (folder / household / 'actual_facts.txt').write_text(changed, encoding='ascii')
            else:
                write_ledger(folder / household / 'actual_facts.txt', changed)
        return folder

    def key(self, rows: dict[Key, float], field: str, *, nonzero: bool = False) -> Key:
        """The first key of a field on the varying path, optionally one that holds no zero."""
        index = parity_fields.FACT_FIELDS.index(field) + 1
        return next(key for key, value in rows.items() if key[3] == index and key[0] == 1 and (value or not nonzero))

    def test_the_exact_output_passes_with_the_pinned_total(self) -> None:
        self.assertEqual(self.total, 2 * (60 * 105 + 79) + 2 * (39 * 105 + 79))
        report = parity.compare_facts(self.stand_in(), total=self.total)
        self.assertTrue(report.passes, report.lines())
        self.assertEqual(report.summary(), f'2 households, {self.total} of {self.total} values compared, 0 differing, '
                         '0 missing, 0 extra, 0 repeated, 0 households without a file, 0 folders not listed, '
                         '0 subnormal values (0 allowed in the constructed edge household, 0 refused)')
        self.assertEqual((list(report.households), report.lines()[1:]), (list(self.names), []))
        # The same exact output does not pass against another pinned total: a fixture that lost values fails.
        for other in (self.total + 1, self.total - 1, 0):
            self.assertFalse(parity.compare_facts(self.stand_in(), total=other).passes)

    def test_one_unit_in_the_last_place_fails_by_household_path_year_and_field(self) -> None:
        def one_unit(rows: dict[Key, float]) -> dict[Key, float]:
            key = self.key(rows, 'Year!medical_index', nonzero=True)
            return {**rows, key: math.nextafter(rows[key], math.inf)}

        report = parity.compare_facts(self.stand_in(one_unit), total=self.total)
        self.assertFalse(report.passes)
        self.assertEqual((report.count('compared'), report.count('differing')), (self.total, 1))
        self.assertRegex(report.differences()[0], r'^x-tx-single-aca path 1 year 2027 Year!medical_index: expected '
                         r'0x1\.[0-9a-f]+p\+0, got 0x1\.[0-9a-f]+p\+0$')
        self.assertEqual(report.households['x-tx-single-aca'].by_field, {'Year!medical_index': 1})
        self.assertTrue(report.households['texas-example'].exact)

    def test_the_sign_of_a_zero_fails_by_field_and_year(self) -> None:
        def negative_zero(rows: dict[Key, float]) -> dict[Key, float]:
            key = next(key for key, value in rows.items() if key[3] == parity_fields.FACT_FIELDS.index('Year!wages') + 1
                       and bits(value) == 0)
            return {**rows, key: -0.0}

        report = parity.compare_facts(self.stand_in(negative_zero), total=self.total)
        self.assertFalse(report.passes)
        self.assertEqual(report.differences(),
                         ['x-tx-single-aca path 0 year 2027 Year!wages: expected 0x0.0p+0, got -0x0.0p+0'])

    def test_a_missing_an_extra_and_a_repeated_value_each_fail_by_name(self) -> None:
        def missing(rows: dict[Key, float]) -> dict[Key, float]:
            del rows[self.key(rows, 'Policy!federal_deduction')]
            return rows

        def extra(rows: dict[Key, float]) -> dict[Key, float]:
            key = self.key(rows, 'Opening!taxable')
            return {**rows, (key[0], key[1], 1999, key[3]): rows[key]}

        def repeated(rows: dict[Key, float]) -> str:
            key = self.key(rows, 'Law!D6')
            return ''.join(ledger_line(one, value) for one, value in rows.items()) + ledger_line(key, rows[key])

        for change, counts, named in (
                (missing, (self.total - 1, 0, 1, 0, 0), 'x-tx-single-aca missing: path 1 year 2027 Policy!federal_deduction'),
                (extra, (self.total, 0, 0, 1, 0), 'x-tx-single-aca extra: path 1 year 1999 Opening!taxable'),
                (repeated, (self.total, 0, 0, 0, 1), 'x-tx-single-aca repeated: path 1 year 0 Law!D6')):
            with self.subTest(change.__name__):
                report = parity.compare_facts(self.stand_in(change), total=self.total)
                self.assertFalse(report.passes)
                self.assertEqual(tuple(report.count(what) for what in ('compared', 'differing', 'missing', 'extra',
                                                                       'repeated')), counts)
                self.assertEqual(report.named, [named])
                self.assertIn(named, report.lines())

    def test_a_household_without_its_file_and_a_folder_that_is_not_listed_both_fail(self) -> None:
        folder = self.stand_in()
        (folder / 'texas-example' / 'actual_facts.txt').unlink()
        report = parity.compare_facts(folder, total=self.total)
        self.assertFalse(report.passes)
        self.assertEqual((report.absent, report.count('missing')), (['texas-example'], 2 * (60 * 105 + 79)))
        self.assertIn('texas-example: no actual_facts.txt', report.lines())
        folder = self.stand_in()
        (folder / 'another').mkdir()
        copyfile(folder / 'texas-example' / 'actual_facts.txt', folder / 'another' / 'actual_facts.txt')
        report = parity.compare_facts(folder, total=self.total)
        self.assertEqual((report.passes, report.unlisted, report.count('differing')), (False, ['another'], 0))
        # A household dropped from the list leaves fewer values than the pinned total, and its folder is not listed.
        folder = self.stand_in()
        (folder / 'households.txt').write_text('texas-example\n', encoding='ascii')
        report = parity.compare_facts(folder, total=self.total)
        self.assertEqual((report.passes, report.unlisted, report.count('compared')),
                         (False, ['x-tx-single-aca'], 2 * (60 * 105 + 79)))

    def test_a_fixture_for_another_field_list_or_mode_is_refused(self) -> None:
        folder = self.stand_in()
        manifest = (folder / 'manifest.txt').read_text(encoding='ascii')
        (folder / 'manifest.txt').write_text(manifest.replace('mode facts', 'mode loader'), encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'for mode loader, not facts'):
            parity.compare_facts(folder, total=self.total)
        digest = parity_fields.fields_digest(parity_fields.FACT_FIELDS)
        (folder / 'manifest.txt').write_text(manifest.replace(digest, parity_fields.fields_digest(parity_fields.FIELDS)),
                                             encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'another field list'):
            parity.compare_facts(folder, total=self.total)
        index = len(parity_fields.FACT_FIELDS) + 1
        (folder / 'manifest.txt').write_text(manifest, encoding='ascii')
        with (folder / 'texas-example' / 'actual_facts.txt').open('a', encoding='ascii') as stream:
            stream.write(ledger_line((0, 0, 2027, index), 1.0))
        with self.assertRaisesRegex(ValueError, f'field {index} is not in the list of {index - 1}'):
            parity.compare_facts(folder, total=self.total)

    def test_no_process_starts_until_the_facts_modules_are_listed(self) -> None:
        self.assertEqual(parity.FACTS_MODULES, ('EnginePlan', 'EngineFacts', 'EnginePolicy', 'ParityFacts'))
        # Today all four are listed.
        self.assertEqual(parity.missing_facts_modules(), [])
        from vba_modules import ENGINE, HARNESS, VbaModule
        engine = tuple(module for module in ENGINE if module.name not in parity.FACTS_MODULES)
        harness = tuple(module for module in HARNESS if module.name not in parity.FACTS_MODULES)
        folder = self.stand_in()
        with patch('vba_modules.ENGINE', engine), patch('vba_modules.HARNESS', harness):
            self.assertEqual(parity.missing_facts_modules(), list(parity.FACTS_MODULES))
            with patch.object(parity, 'run_macro', side_effect=AssertionError('a process was started')):
                outcome, report = parity.run_facts(folder / 'profile', folder, total=self.total)
        self.assertEqual((outcome, report), (parity.Outcome(
            'failed', 0.0, 'the facts modules are not written: EnginePlan, EngineFacts, EnginePolicy, ParityFacts'), None))
        self.assertEqual(parity.settle(outcome, required=False)[0], 'fail')
        # One module listed and three not: still no run. A module listed as not written yet does not count.
        listed = (*harness, VbaModule('ParityFacts', Path('ParityFacts.bas'), 'harness', needs_engine=True),
                  VbaModule('EnginePlan', Path('EnginePlan.bas'), 'harness', pending=True))
        with patch('vba_modules.ENGINE', engine), patch('vba_modules.HARNESS', listed):
            self.assertEqual(parity.missing_facts_modules(), ['EnginePlan', 'EngineFacts', 'EnginePolicy'])

    def test_with_the_modules_listed_the_run_starts_the_facts_entry_and_compares_its_output(self) -> None:
        folder = self.stand_in()
        stale = folder / 'texas-example' / 'actual_facts.txt'
        seen: list[tuple[str, bool]] = []

        def host(profile: Path, entry: str, env: dict[str, str], *, done: Path, limit: float,
                 started: Path) -> parity.Outcome:
            """The stand-in host: it finds no output of an earlier run, then writes the exact one."""
            seen.append((entry, stale.exists()))
            self.assertEqual((env, done, started, limit), ({parity.FOLDER_VARIABLE: str(folder)}, folder / 'done.txt',
                                                          folder / 'started.txt', parity.FACTS_LIMIT))
            for name in self.names:
                copyfile(folder / name / 'expected_facts.txt', folder / name / 'actual_facts.txt')
            return parity.Outcome('done', 1.0)

        with patch.object(parity, 'missing_facts_modules', return_value=[]), patch.object(parity, 'run_macro', host):
            outcome, report = parity.run_facts(folder / 'profile', folder, total=self.total)
            self.assertEqual(seen, [('Standard.ParityFacts.ParityFacts_Run', False)])
            self.assertTrue(outcome.status == 'done' and report is not None and report.passes)
            with patch.object(parity, 'run_macro', return_value=parity.Outcome('timeout', 300.0, 'no done-file')):
                self.assertEqual(parity.run_facts(folder / 'profile', folder, total=self.total),
                                 (parity.Outcome('timeout', 300.0, 'no done-file'), None))


class Command(TestCase):
    """The exit code of ``python tests/engine_parity.py`` follows the gate. No LibreOffice: the runs are stand-ins."""

    FIELDS = parity.STUB_FIELDS
    ROWS: dict[Key, float] = {(0, 0, 1, 1): 1.0, (0, 0, 1, 2): 1.0, (0, 0, 1, 3): 0.5, (0, 0, 1, 4): 2.5, (0, 0, 0, 5): 1.0}

    def run_main(self, actual: dict[Key, float], *, changed: int = 0, repeated: int = 0,
                 created: str = 'done', required: bool = False,
                 arguments: tuple[str, ...] = ()) -> tuple[int, str, dict[str, object]]:
        """Run the command with stand-in runs; return its exit code, what it printed and its saved report."""
        report = parity.compare_values(self.ROWS, actual, self.FIELDS, repeated=repeated)
        done = parity.Outcome('done', 1.0)
        output = StringIO()
        with (TemporaryDirectory() as scratch, redirect_stdout(output),
              patch.dict(os.environ, {parity.REQUIRE_CALC: '1' if required else '0'}),
              patch.object(parity, 'soffice_version', lambda: 'a stand-in'),
              patch.object(parity, 'create_profile', lambda profile: parity.Outcome(created, 1.0, 'no soffice here')),
              patch.object(parity, 'install_profile', lambda profile, sources: None),
              patch.object(parity, 'harness_sources', lambda: {}),
              patch.object(parity, 'run_codec', lambda profile, folder, values: (done, changed if values else 0)),
              patch.object(parity, 'run_transform', lambda profile, folder, values: (done, report))):
            saved = Path(scratch) / 'parity-report.json'
            code = parity.main(['--count', '5', '--report', str(saved), *arguments])
            return code, output.getvalue(), json.loads(saved.read_text()) if saved.exists() else {}

    def test_an_exact_run_exits_zero_and_saves_a_passing_report(self) -> None:
        code, text, saved = self.run_main(dict(self.ROWS))
        self.assertEqual(code, 0)
        self.assertIn('5 values compared, 0 differing, 0 missing, 0 extra, 0 repeated', text)
        self.assertIn('gated: 0 of 5 values differ in 5 fields (Stub!echo, Stub!sqr, Stub!log, Stub!exp, Stub!sum); '
                      'not gated: 0 of 0 values differ in 0 fields (none)', text)
        self.assertIn('The run passes its gate.', text)
        self.assertEqual((saved['exact'], saved['passes'], saved['gated_fields'], saved['not_gated_fields']),
                         (True, True, list(self.FIELDS), []))

    def test_any_difference_fails_the_command(self) -> None:
        one_ulp = math.nextafter(0.5, 1.0)
        same = dict(self.ROWS)
        # name, the stub kernel's values, values written twice, numbers the codec changed
        cases: tuple[tuple[str, dict[Key, float], int, int], ...] = (
            ('a logarithm one unit in the last place off', {**self.ROWS, (0, 0, 1, 3): one_ulp}, 0, 0),
            ('an exponential off', {**self.ROWS, (0, 0, 1, 4): 2.75}, 0, 0),
            ('an echo off', {**self.ROWS, (0, 0, 1, 1): -1.0}, 0, 0),
            ('a value missing', {key: value for key, value in self.ROWS.items() if key[3] != 5}, 0, 0),
            ('a value extra', {**self.ROWS, (0, 0, 2, 1): 1.0}, 0, 0),
            ('a value written twice', same, 1, 0),
            ('a number changed by the codec', same, 0, 1),
            ('nothing compared', {}, 0, 0),
        )
        for name, actual, repeated, changed in cases:
            with self.subTest(name):
                code, text, saved = self.run_main(actual, repeated=repeated, changed=changed)
                self.assertEqual(code, 1)
                self.assertIn('The run fails its gate.', text)
                self.assertEqual(saved['passes'], name == 'a number changed by the codec')
        code, text, saved = self.run_main({**self.ROWS, (0, 0, 1, 3): one_ulp})
        self.assertIn('gated: 1 of 5 values differ', text)
        self.assertIn('Stub!log: 1 of 1 differ', text)
        self.assertEqual((saved['gated_differing'], saved['not_gated_differing']), (1, 0))

    def test_a_run_that_could_not_start_fails_only_when_calc_is_required(self) -> None:
        code, text, saved = self.run_main(dict(self.ROWS), created='missing')
        self.assertEqual((code, saved), (0, {}))
        self.assertIn('parity run skipped (missing: no soffice here)', text)
        code, text, saved = self.run_main(dict(self.ROWS), created='missing', required=True)
        self.assertEqual((code, saved), (1, {}))
        code, text, saved = self.run_main(dict(self.ROWS), arguments=('--full',))
        self.assertEqual((code, saved), (2, {}))
        self.assertIn('not built yet', text)


class StubInPython(TestCase):
    """The Python side of the stub kernel, and the numbers both sides are given."""

    def test_the_sample_covers_the_edges_of_the_format(self) -> None:
        values = parity.sample_values(2001)
        self.assertEqual(len(values), 2001)
        self.assertEqual(values, parity.sample_values(2001))
        self.assertTrue(all(math.isfinite(value) for value in values))
        patterns = {bits(value) for value in values}
        for edge in (0.0, -0.0, 5e-324, -5e-324, 2.2250738585072014e-308, 2.225073858507201e-308,
                     1.7976931348623157e308, -1.7976931348623157e308, 2.0 ** 53, 2.0 ** 53 - 1, 2.0 ** 53 + 2):
            self.assertIn(bits(edge), patterns, edge.hex())
        self.assertGreater(len(patterns), 1990)
        self.assertGreater(sum(abs(value) > 1e200 for value in values), 80)
        self.assertGreater(sum(0 < abs(value) < 1e-200 for value in values), 80)
        self.assertGreater(sum(0 < abs(value) < 2.2250738585072014e-308 for value in values), 400)

    def test_the_transform_is_each_value_its_functions_and_one_ordered_sum(self) -> None:
        rows = parity.transform_expected([4.0, -0.0, 1e300, 1e-320, 0.1, 0.2, 0.3, -9.0])
        self.assertEqual(rows[(0, 0, 1, 2)], 2.0)
        self.assertEqual(bits(rows[(0, 0, 2, 1)]), bits(-0.0))
        self.assertNotIn((0, 0, 2, 3), rows)
        self.assertNotIn((0, 0, 3, 4), rows)
        self.assertEqual(rows[(0, 0, 8, 2)], 3.0)
        self.assertEqual(rows[(0, 0, 0, 5)], ((((4.0 + 1e-320) + 0.1) + 0.2) + 0.3) - 9.0)
        self.assertEqual(len(rows), 8 * 4 - 1 - 1 + 1)


class HeadlessLibreOffice(TestCase):
    """The VBA harness and the stubs in headless LibreOffice, one process at a time."""

    created: parity.Outcome
    scratch: TemporaryDirectory[str]
    profile: Path
    folder: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.scratch = TemporaryDirectory(prefix='engine-parity-')
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.profile = Path(cls.scratch.name).resolve() / 'profile'
        cls.folder = Path(cls.scratch.name).resolve() / 'fixture'
        cls.created = parity.create_profile(cls.profile)

    def setUp(self) -> None:
        self.settled(self.created)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have been ``done``."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def install(self, **extra: str) -> None:
        """Install the harness modules and any test modules."""
        parity.install_profile(self.profile, {**parity.harness_sources(), **extra})

    def run_stub(self, limit: float = 60.0, start_limit: float = 30.0) -> parity.Outcome:
        """Run the test stub's entry point on the fixture folder."""
        return parity.run_macro(self.profile, STUB_ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                done=self.folder / 'done.txt', limit=limit, start_limit=start_limit,
                                started=self.folder / 'started.txt')

    def test_ten_thousand_doubles_pass_the_vba_reader_and_writer_unchanged(self) -> None:
        self.install()
        values = parity.sample_values(10_000)
        outcome, changed = parity.run_codec(self.profile, self.folder, values)
        self.settled(outcome)
        self.assertEqual(changed, 0)
        self.assertEqual((self.folder / 'echo.txt').read_text().splitlines(),
                         (self.folder / 'values.txt').read_text().splitlines())
        self.assertFalse((self.folder / 'parity-scratch.bin').exists())

    def test_the_line_reader_reads_lf_and_crlf_files_alike(self) -> None:
        self.install(ParityStub=stub(LINES_BODY))
        self.folder.mkdir(exist_ok=True)
        for name, (content, _) in LINE_CASES.items():
            (self.folder / f'{name}.txt').write_bytes(content)
        outcome = self.run_stub()
        self.settled(outcome)
        cases = [*((name, lines) for name, (_, lines) in LINE_CASES.items()),
                 *((f'piece{number}', lines) for number, (_, lines) in enumerate(PIECE_CASES))]
        expected = [row for name, lines in cases
                    for row in (f'{name} {len(lines)}', *(f'[{quote(line, safe="")}]' for line in lines))]
        self.assertEqual((self.folder / 'lines.txt').read_text().splitlines(), expected)

    def test_a_manifest_and_values_file_with_crlf_line_ends_pass_unchanged(self) -> None:
        self.install()
        values = parity.sample_values(101)
        parity.export_values(self.folder, values, mode='codec', fields=parity.STUB_FIELDS)
        for name in ('manifest.txt', 'values.txt'):
            path = self.folder / name
            path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
        (self.folder / 'echo.txt').unlink(missing_ok=True)
        self.addCleanup((self.folder / 'echo.txt').unlink, missing_ok=True)
        outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                   done=self.folder / 'done.txt', limit=60.0, started=self.folder / 'started.txt')
        self.settled(outcome)
        self.assertEqual(parity.changed_values(values, parity.read_values(self.folder / 'echo.txt')), 0)

    def test_the_stub_kernel_equals_python_bit_for_bit(self) -> None:
        self.install()
        values = parity.sample_values(2001)
        outcome, report = parity.run_transform(self.profile, self.folder, values)
        self.settled(outcome)
        assert report is not None
        # Parity rule 1: on one host every field is equal, the logarithm and the exponential included.
        self.assertEqual((report.missing, report.extra, report.repeated), (0, 0, 0))
        self.assertEqual(report.compared, len(parity.transform_expected(values)))
        self.assertEqual((report.gated_fields, report.not_gated_fields), (parity.STUB_FIELDS, ()))
        self.assertEqual({name: report.compared_by_field[name] for name in ('Stub!echo', 'Stub!sqr', 'Stub!sum')},
                         {'Stub!echo': 2001, 'Stub!sqr': 2001, 'Stub!sum': 1})
        self.assertGreater(report.compared_by_field['Stub!log'], 1900)
        self.assertGreater(report.compared_by_field['Stub!exp'], 900)
        self.assertEqual(report.by_field, {}, report.first)
        self.assertTrue(report.exact, report.summary())
        self.assertTrue(report.passes)

    def test_a_wrong_stub_is_caught_to_the_last_bit(self) -> None:
        self.install(ParityStub=stub(WRONG_BODY))
        values = parity.sample_values(2001)
        zeros = [year for year, value in enumerate(values, start=1) if bits(value) == bits(-0.0)]
        ones = [year for year, value in enumerate(values, start=1) if value == 1.0]
        self.assertEqual((len(zeros), len(ones)), (1, 1))
        outcome, report = parity.run_transform(self.profile, self.folder, values, entry=STUB_ENTRY)
        self.settled(outcome)
        assert report is not None
        self.assertFalse(report.exact)
        self.assertFalse(report.passes)
        self.assertEqual(report.by_field, {'Stub!echo': 2})
        self.assertEqual([(found.year, found.field, found.expected, found.actual) for found in report.first
                          if found.field == 'Stub!echo'],
                         [(zeros[0], 'Stub!echo', '-0x0.0p+0', '0x0.0p+0'),
                          (ones[0], 'Stub!echo', '0x1.0000000000000p+0', '0x1.0000000000001p+0')])

    def test_a_manifest_for_another_field_list_is_refused_by_the_harness(self) -> None:
        self.install()
        swapped = (parity.STUB_FIELDS[1], parity.STUB_FIELDS[0], *parity.STUB_FIELDS[2:])
        cases = (('transform', parity_fields.fields_digest(swapped)),       # the same fields in another order
                 ('codec', parity_fields.fields_digest(parity_fields.FIELDS)),  # the list of another mode
                 ('loader', parity_fields.fields_digest(parity.STUB_FIELDS)),
                 ('transform', ''))
        for mode, digest in cases:
            with self.subTest(mode=mode, digest=digest[:8]):
                write_manifest(self.folder, Manifest(mode, digest, {'values': 1}))
                if not digest:
                    (self.folder / 'manifest.txt').write_text(f'schema 1\nmode {mode}\ncount_values 1\n')
                write_values(self.folder / 'values.txt', [1.0])
                (self.folder / 'actual.txt').unlink(missing_ok=True)
                outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                           done=self.folder / 'done.txt', limit=60.0,
                                           started=self.folder / 'started.txt')
                if outcome.status in ('timeout', 'missing'):
                    self.settled(outcome)
                self.assertEqual(outcome.status, 'failed')
                self.assertEqual(outcome.detail, 'Error 20703: manifest.txt was written for another field list: its '
                                 f'digest is not the one this harness holds for mode {mode}.')
                self.assertFalse((self.folder / 'actual.txt').exists())
                self.assertFalse((self.folder / 'echo.txt').exists())

    def test_infinity_and_nan_are_refused_by_their_exponent_bits(self) -> None:
        self.install(ParitySpecial=SPECIAL_MODULE)
        self.folder.mkdir(exist_ok=True)
        outcome = parity.run_macro(self.profile, 'Standard.ParitySpecial.Special_Run',
                                   {parity.FOLDER_VARIABLE: str(self.folder)}, done=self.folder / 'done.txt',
                                   limit=60.0, start_limit=30.0, started=self.folder / 'started.txt')
        self.settled(outcome)
        refused = 'Error 20701: The exact transport does not carry infinity or NaN.'
        # Plus and minus infinity, a NaN of each sign, then the largest exponent of a finite number and 1.
        self.assertEqual((self.folder / 'special.txt').read_text().splitlines(),
                         [refused, refused, refused, refused, '0 134217664 0 971', '0 67108864 0 -52'])
        self.assertFalse((self.folder / 'parity-scratch.bin').exists())

    def test_a_values_file_with_a_negative_count_is_refused(self) -> None:
        self.install()
        parity.export_values(self.folder, [], mode='codec', fields=parity.STUB_FIELDS)
        for head, reason in (('count -1', 'Error 20701: The values file has a negative count.'),
                             ('count 0', '')):
            with self.subTest(head):
                (self.folder / 'values.txt').write_text(f'{head}\n')
                (self.folder / 'echo.txt').unlink(missing_ok=True)
                outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                           done=self.folder / 'done.txt', limit=60.0,
                                           started=self.folder / 'started.txt')
                if outcome.status in ('timeout', 'missing'):
                    self.settled(outcome)
                self.assertEqual((outcome.status, outcome.detail), ('failed' if reason else 'done', reason))
                self.assertEqual((self.folder / 'echo.txt').exists(), not reason)

    def test_a_run_time_error_is_failed_with_its_text(self) -> None:
        self.install(ParityStub=stub(RUNTIME_ERROR_BODY))
        self.folder.mkdir(exist_ok=True)
        outcome = self.run_stub()
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual(outcome.status, 'failed')
        self.assertRegex(outcome.detail, r'^Error 11: ')

    def test_a_mode_that_is_not_built_is_failed_not_passed(self) -> None:
        self.install()
        self.folder.mkdir(exist_ok=True)
        write_manifest(self.folder, Manifest('base', parity_fields.fields_digest()))
        outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                   done=self.folder / 'done.txt', limit=60.0, started=self.folder / 'started.txt')
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('Parity mode base is not built yet', outcome.detail)

    def test_the_loader_mode_is_refused_where_the_engine_is_not_installed(self) -> None:
        # This profile holds the two harness modules and no engine module. The loader mode is named, not run.
        self.install()
        self.folder.mkdir(exist_ok=True)
        write_manifest(self.folder, Manifest('loader', parity_fields.fields_digest()))
        outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                   done=self.folder / 'done.txt', limit=60.0, started=self.folder / 'started.txt')
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual((outcome.status, outcome.detail),
                         ('failed', 'Error 20702: Parity mode loader starts at ParityLoader_Run, not here.'))
        self.assertFalse((self.folder / 'inputs_echo.txt').exists())

    def test_a_compile_error_in_any_module_is_failed_and_leaves_no_process(self) -> None:
        self.install(ParityBroken=COMPILE_ERROR_MODULE)
        outcome, report = parity.run_transform(self.profile, self.folder, parity.sample_values(50), limit=60.0,
                                               start_limit=10.0)
        if outcome.status == 'missing':
            self.settled(outcome)
        self.assertEqual(outcome.status, 'failed')
        self.assertIsNone(report)
        self.assertIn('did not start within 10 s', outcome.detail)
        self.assertLess(outcome.seconds, 20)
        self.assertEqual(parity.settle(outcome, required=False)[0], 'fail')
        self.assertEqual(parity.holders(self.profile), [])

    def test_an_endless_loop_is_a_timeout_and_leaves_no_process(self) -> None:
        self.install(ParityStub=stub(ENDLESS_BODY))
        self.folder.mkdir(exist_ok=True)
        outcome = self.run_stub(limit=8.0)
        if outcome.status == 'missing':
            self.settled(outcome)
        self.assertEqual(outcome.status, 'timeout')
        self.assertTrue((self.folder / 'started.txt').exists())
        self.assertTrue(8 <= outcome.seconds < 20, outcome.seconds)
        self.assertEqual(parity.holders(self.profile), [])
        self.assertEqual(parity.settle(outcome, required=True)[0], 'fail')
        self.assertEqual(parity.settle(outcome, required=False)[0], 'skip')
