"""Check the parity runner, its time limits, the fail-not-skip rule and the difference report.

The first classes need no LibreOffice: the runner is driven with a stand-in process.
``HeadlessLibreOffice`` runs the real VBA harness, a stub kernel and four faulty stubs in
headless LibreOffice. Without ``soffice`` those tests are skipped and each skip names the
reason; ``ENGINE_PARITY_REQUIRE_CALC=1`` makes that a failure. All numbers are fictional.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import engine_parity as parity
from engine_fixture import Key, bits, read_ledger, write_ledger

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
EXACT_FIELDS = tuple(name for name in parity.STUB_FIELDS if name not in parity.HOST_MATH_FIELDS)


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


class Report(TestCase):
    """Invariants 4 and 5: the comparison is on bits, and nothing is dropped."""

    FIELDS = ('Stub!a', 'Stub!b', 'Stub!c')

    def test_equal_ledgers_are_exact(self) -> None:
        rows: dict[Key, float] = {(0, 0, 2027, 1): 0.1, (0, 0, 2027, 2): -0.0, (1, 1, 2030, 3): 5e-324}
        report = parity.compare_values(rows, dict(rows), self.FIELDS)
        self.assertTrue(report.exact)
        self.assertEqual(report.summary(), '3 values compared, 0 differing, 0 missing, 0 extra, 0 repeated')
        self.assertEqual(report.compared_by_field, {'Stub!a': 1, 'Stub!b': 1, 'Stub!c': 1})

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
        self.assertEqual(set(saved), {'exact', 'compared', 'differing', 'by_field', 'compared_by_field', 'first',
                                      'missing', 'extra', 'repeated', 'first_missing', 'first_extra'})

    def test_a_saved_difference_names_trial_policy_year_field_and_both_values(self) -> None:
        report = parity.compare_values({(7, 1, 2031, 3): 1.0}, {(7, 1, 2031, 3): 1.5}, self.FIELDS)
        with TemporaryDirectory() as scratch:
            report.write(Path(scratch) / 'report.json')
            saved = json.loads((Path(scratch) / 'report.json').read_text())
        self.assertEqual(saved['first'], [{'trial': 7, 'policy': 1, 'year': 2031, 'field': 'Stub!c',
                                           'expected': '0x1.0000000000000p+0', 'actual': '0x1.8000000000000p+0'}])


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

    def test_the_stub_kernel_equals_python_bit_for_bit(self) -> None:
        self.install()
        values = parity.sample_values(2001)
        outcome, report = parity.run_transform(self.profile, self.folder, values)
        self.settled(outcome)
        assert report is not None
        host = report.differing_in(parity.HOST_MATH_FIELDS)
        print(f'\nstub kernel: {report.summary()}; {host} of the differing values are in the host-math fields '
              f'{", ".join(parity.HOST_MATH_FIELDS)}, which are reported and not gated (parity rule 2)')
        self.assertEqual((report.missing, report.extra, report.repeated), (0, 0, 0))
        self.assertEqual(report.compared, len(parity.transform_expected(values)))
        self.assertEqual({name: report.compared_by_field[name] for name in EXACT_FIELDS},
                         {'Stub!echo': 2001, 'Stub!sqr': 2001, 'Stub!sum': 1})
        self.assertEqual(report.differing_in(EXACT_FIELDS), 0, report.first)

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
        self.assertEqual(report.by_field.get('Stub!echo'), 2)
        self.assertEqual(report.differing_in(EXACT_FIELDS), 2)
        self.assertEqual([(found.year, found.field, found.expected, found.actual) for found in report.first
                          if found.field == 'Stub!echo'],
                         [(zeros[0], 'Stub!echo', '-0x0.0p+0', '0x0.0p+0'),
                          (ones[0], 'Stub!echo', '0x1.0000000000000p+0', '0x1.0000000000001p+0')])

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
        (self.folder / 'manifest.txt').write_text('schema 1\nmode base\n')
        outcome = parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                   done=self.folder / 'done.txt', limit=60.0, started=self.folder / 'started.txt')
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('Parity mode base is not built yet', outcome.detail)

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
