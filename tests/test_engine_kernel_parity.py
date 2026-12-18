"""Check the typed input loader in LibreOffice, and hold the kernel parity modes that are still red.

The loader mode is green: every input block sent in the exact transport is read into
the typed store of ``EngineInputs`` and written back unchanged.

The modes ``base``, ``audit``, ``paths`` and ``full`` compare the real kernel with Python.
The kernel in this pull request is a stub, so they are expected failures, named and
counted by the test runner, until the kernel unit (K-5) builds them. Each red test
already holds the assertions it must pass, so a harness that only answers ``done`` stays
red. What the harness must write for each mode (provisional until K-5 and the path
export of CP2 fix the files):

- ``base``   ``actual_base.txt``, the base plan's ledger in the ledger transport. It must
             equal ``expected_base.txt`` bit for bit, and the values compared must be the
             years of the plan times the fields of ``parity_fields.FIELDS``.
- ``audit``  invariant 5, in ``audit.txt`` as ``name count`` lines: ``years``,
             ``transactions`` (one per year), ``balances_checked`` (at least one per
             year) and ``balances_open`` (none).
- ``paths``  the kernel part of invariant 6, in ``paths.txt`` as one ``path <n> <outcome>``
             line per path: the path the manifest names as ``cannot_post`` ends
             ``review`` (Needs review) and every other path ends ``posted``.
- ``full``   the nightly batch: ``batch.txt`` says ``pairs 1000``, and ``actual_full.txt``
             equals ``expected_full.txt`` bit for bit, 1,000 pairs times the years times
             the fields.

``test_each_red_mode_fails_only_because_the_kernel_is_not_built`` pins why they fail
today. A red test that starts to pass is an unexpected success and fails the run, so the
marker cannot outlive the stub. A host run that does not finish (a timeout, no
``soffice``) is never the expected failure: the test is then skipped, or with
``ENGINE_PARITY_REQUIRE_CALC=1`` failed, by ``tearDown``, which the marker does not cover.
``RedTests`` shows all of this without LibreOffice.

Without ``soffice`` the class is skipped and each skip names the reason; with
``ENGINE_PARITY_REQUIRE_CALC=1`` a missing ``soffice`` is a failure.
"""

from collections.abc import Callable
import os
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, TestResult, expectedFailure, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
from engine_fixture import Manifest, bits, export_fixture, read_blocks, read_ledger, write_ledger, write_manifest
from parity_fields import FIELDS, fields_digest

WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
RED_MODES = ('base', 'audit', 'paths', 'full')
FULL_PAIRS = 1000
PATHS, CANNOT_POST = 5, 3
BLOCKS = {
    'Mixed': [[62.0, 'Fictional example', None, True, False],
              [0.1, '', 'a b%c/"\'~&<>', -0.0, 5e-324]],
    'One': [[1.5]],
}


class HostDidNotFinish(Exception):
    """A red test's host run timed out or had no ``soffice``. ``tearDown`` fails or skips the test."""


def counts_in(path: Path) -> dict[str, int]:
    """A file of ``name count`` lines; a name written twice is refused."""
    rows = [row.split(' ') for row in path.read_text(encoding='ascii').splitlines()]
    if any(len(row) != 2 for row in rows) or len({row[0] for row in rows}) != len(rows):
        raise ValueError(f'{path.name} is not one "name count" line per name.')
    return {name: int(count) for name, count in rows}


class KernelInLibreOffice(TestCase):
    """The kernel modules beside the harness in headless LibreOffice, one process at a time."""

    created: parity.Outcome
    profile: Path
    folder: Path
    did_not_finish: parity.Outcome | None = None

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-kernel-')
        cls.addClassCleanup(scratch.cleanup)
        cls.profile = Path(scratch.name).resolve() / 'profile'
        cls.folder = Path(scratch.name).resolve() / 'fixture'
        cls.created = parity.create_profile(cls.profile)
        if cls.created.status == 'done':
            parity.install_profile(cls.profile, parity.loader_sources())

    def setUp(self) -> None:
        self.did_not_finish = None
        self.settled(self.created)

    def tearDown(self) -> None:
        # Outside the expected-failure marker: a red test whose host run did not finish is failed or skipped here.
        if self.did_not_finish is not None:
            self.settled(self.did_not_finish)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have been ``done``."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def run_mode(self, mode: str, counts: dict[str, int] | None = None, *, limit: float = 60.0) -> parity.Outcome:
        """Write the manifest for one parity mode and run it on the fixture folder."""
        write_manifest(self.folder, Manifest(mode, fields_digest(FIELDS), counts or {}))
        return parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                done=self.folder / 'done.txt', limit=limit, started=self.folder / 'started.txt')

    def built(self, mode: str, counts: dict[str, int] | None = None, *, limit: float = 60.0) -> None:
        """Run one red mode and require it to finish as built.

        A run that did not finish is handed to ``tearDown``; it is not this test's expected failure.
        """
        outcome = self.run_mode(mode, counts, limit=limit)
        if outcome.status in ('timeout', 'missing'):
            self.did_not_finish = outcome
            raise HostDidNotFinish(f'{outcome.status}: {outcome.detail}')
        self.assertEqual((outcome.status, outcome.detail), ('done', ''))

    def base_fixture(self) -> dict[str, int]:
        """Export the base-plan fixture of the published workbook and return its counts."""
        manifest = export_fixture(WORKBOOK, self.folder, trials=())
        counts = dict(manifest.counts)
        self.assertEqual(counts['expected_base'], counts['years'] * len(FIELDS))
        self.assertGreater(counts['years'], 0)
        return counts

    def test_the_kernel_modules_are_the_four_that_touch_no_sheet(self) -> None:
        self.assertEqual(list(parity.kernel_sources()), ['EngineTypes', 'EngineFactFields', 'EngineInputs', 'EnginePlan',
                                                         'EngineFacts', 'EnginePolicy', 'EngineKernel'])

    def test_every_block_passes_the_typed_store_unchanged(self) -> None:
        values = parity.sample_values(2001)
        blocks = {**BLOCKS, 'Samples': [[value] for value in values]}
        outcome, changed = parity.run_loader(self.profile, self.folder, blocks)
        self.settled(outcome)
        self.assertEqual(changed, 0)
        back = read_blocks(self.folder / 'inputs_echo.txt')
        self.assertEqual(list(back), list(blocks))
        self.assertEqual(back['Mixed'][0], blocks['Mixed'][0])
        self.assertEqual([type(cell) for cell in back['Mixed'][0]], [float, str, type(None), bool, bool])
        self.assertEqual([bits(row[0]) for row in back['Samples']], [bits(value) for value in values])
        print(f'\nloader: {sum(len(row) for rows in blocks.values() for row in rows)} cells in {len(blocks)} blocks '
              f'through EngineInputs in {outcome.seconds:.2f} s, {changed} changed')

    def test_the_loader_entry_runs_the_loader_mode_only(self) -> None:
        for mode, digest, detail in (
                ('base', fields_digest(FIELDS), 'Error 20704: ParityLoader_Run runs the mode loader only, not base.'),
                ('loader', fields_digest(parity.STUB_FIELDS), 'Error 20703: manifest.txt was written for another field '
                 'list: its digest is not the one this harness holds for mode loader.')):
            with self.subTest(mode=mode):
                write_manifest(self.folder, Manifest(mode, digest, {}))
                (self.folder / 'inputs_echo.txt').unlink(missing_ok=True)
                outcome = parity.run_macro(self.profile, parity.LOADER_ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                           done=self.folder / 'done.txt', limit=60.0,
                                           started=self.folder / 'started.txt')
                if outcome.status in ('timeout', 'missing'):
                    self.settled(outcome)
                self.assertEqual((outcome.status, outcome.detail), ('failed', detail))
                self.assertFalse((self.folder / 'inputs_echo.txt').exists())

    def test_a_cell_read_as_another_type_is_an_error_not_a_zero(self) -> None:
        stub = ('Option Explicit\n\' Read a text cell as a number.\nPublic Sub Wrong_Run()\n'
                '    Dim folderName As String\n    Dim f As Integer\n    Dim x As Double\n    Dim k As Long\n'
                '    folderName = Environ("ENGINE_PARITY_DIR")\n    On Error GoTo Failed\n'
                '    EngineInputs_Clear\n    k = EngineInputs_AddBlock("One", 1, 1)\n'
                '    EngineInputs_PutText k, 1, 1, "12"\n    x = EngineInputs_Number(k, 1, 1)\n'
                '    f = FreeFile\n    Open folderName & "/done.txt" For Output As #f\n    Print #f, "done"\n'
                '    Close #f\n    Exit Sub\nFailed:\n    f = FreeFile\n'
                '    Open folderName & "/error.txt" For Output As #f\n    Print #f, Err.Description\n    Close #f\n'
                '    f = FreeFile\n    Open folderName & "/done.txt" For Output As #f\n    Print #f, "failed"\n'
                '    Close #f\nEnd Sub\n')
        parity.install_profile(self.profile, {**parity.loader_sources(), 'Wrong': stub})
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        self.folder.mkdir(exist_ok=True)
        outcome = parity.run_macro(self.profile, 'Standard.Wrong.Wrong_Run', {parity.FOLDER_VARIABLE: str(self.folder)},
                                   done=self.folder / 'done.txt', limit=60.0)
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual((outcome.status, outcome.detail), ('failed', 'An input that must be a number is not one.'))

    def test_each_red_mode_fails_only_because_the_kernel_is_not_built(self) -> None:
        for mode in RED_MODES:
            with self.subTest(mode=mode):
                outcome = self.run_mode(mode)
                if outcome.status in ('timeout', 'missing'):
                    self.settled(outcome)
                self.assertEqual(outcome.status, 'failed')
                self.assertIn(f'Parity mode {mode} is not built yet', outcome.detail)

    @expectedFailure
    def test_red_until_the_kernel_base_plan_equals_python(self) -> None:
        counts = self.base_fixture()
        self.built('base', counts)
        report = parity.compare(self.folder / 'expected_base.txt', self.folder / 'actual_base.txt', FIELDS)
        self.assertTrue(report.exact, report.summary())
        self.assertEqual((report.compared, report.differing), (counts['years'] * len(FIELDS), 0))

    @expectedFailure
    def test_red_until_the_kernel_every_year_posts_one_transaction_and_balances_close(self) -> None:
        counts = self.base_fixture()
        self.built('audit', counts)
        found = counts_in(self.folder / 'audit.txt')
        self.assertEqual(set(found), {'years', 'transactions', 'balances_checked', 'balances_open'})
        self.assertEqual((found['years'], found['transactions'], found['balances_open']),
                         (counts['years'], counts['years'], 0))
        self.assertGreaterEqual(found['balances_checked'], counts['years'])

    @expectedFailure
    def test_red_until_the_kernel_a_path_that_cannot_post_returns_needs_review(self) -> None:
        self.built('paths', {'paths': PATHS, 'cannot_post': CANNOT_POST})
        rows = (self.folder / 'paths.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual(rows, [f'path {path} {"review" if path == CANNOT_POST else "posted"}'
                                for path in range(1, PATHS + 1)])

    @expectedFailure
    def test_red_until_the_kernel_the_full_batch_equals_python(self) -> None:
        counts = self.base_fixture()
        self.built('full', {**counts, 'pairs': FULL_PAIRS}, limit=parity.RUN_LIMIT)
        self.assertEqual(counts_in(self.folder / 'batch.txt'), {'pairs': FULL_PAIRS})
        report = parity.compare(self.folder / 'expected_full.txt', self.folder / 'actual_full.txt', FIELDS)
        self.assertTrue(report.exact, report.summary())
        self.assertEqual((report.compared, report.differing), (FULL_PAIRS * counts['years'] * len(FIELDS), 0))


class RedTests(TestCase):
    """The four red tests against a stand-in for the host: what counts as their expected failure, and what passes."""

    exported: Path
    manifest: Manifest

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-red-export-')
        cls.addClassCleanup(scratch.cleanup)
        cls.exported = Path(scratch.name).resolve() / 'fixture'
        cls.manifest = export_fixture(WORKBOOK, cls.exported, trials=())

    def export_again(self, workbook: Path, out: Path, *, trials: tuple[int, ...]) -> Manifest:
        """The base-plan fixture exported once for this class, copied where a red test asks for it."""
        self.assertEqual((workbook, trials), (WORKBOOK, ()))
        out.mkdir(parents=True, exist_ok=True)
        for name in ('manifest.txt', 'expected_base.txt'):
            copyfile(self.exported / name, out / name)
        return self.manifest

    def result_of(self, test: str, answer: Callable[[Path, str], parity.Outcome], *, required: bool,
                  pairs: int = FULL_PAIRS) -> TestResult:
        """Run one red test with ``run_mode`` replaced, and return what the runner recorded."""
        scratch = TemporaryDirectory(prefix='engine-red-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'

        class StandIn(KernelInLibreOffice):
            """The red tests with no LibreOffice behind them."""

            created = parity.Outcome('done', 0.0)

            def run_mode(self, mode: str, counts: dict[str, int] | None = None, *,
                         limit: float = 60.0) -> parity.Outcome:
                """Answer as the stand-in host does."""
                self.folder.mkdir(parents=True, exist_ok=True)
                return answer(self.folder, mode)

        StandIn.folder = folder
        result = TestResult()
        module = sys.modules[__name__]
        with patch.dict(os.environ, {parity.REQUIRE_CALC: '1' if required else '0'}), \
                patch.object(module, 'export_fixture', self.export_again), patch.object(module, 'FULL_PAIRS', pairs):
            StandIn(test).run(result)
        self.assertEqual(result.testsRun, 1)
        return result

    def tally(self, result: TestResult) -> tuple[int, int, int, int, int]:
        """Failures, errors, skips, expected failures and unexpected successes."""
        return (len(result.failures), len(result.errors), len(result.skipped), len(result.expectedFailures),
                len(result.unexpectedSuccesses))

    def test_a_run_that_does_not_finish_is_never_the_expected_failure(self) -> None:
        for status in ('timeout', 'missing'):
            def unfinished(folder: Path, mode: str, status: str = status) -> parity.Outcome:
                return parity.Outcome(status, 60.0, 'no done-file')

            for test in (name for name in dir(KernelInLibreOffice) if name.startswith('test_red_until')):
                with self.subTest(status=status, test=test):
                    self.assertEqual(self.tally(self.result_of(test, unfinished, required=True)), (1, 0, 0, 0, 0))
                    self.assertEqual(self.tally(self.result_of(test, unfinished, required=False)), (0, 0, 1, 0, 0))

    def test_the_stub_and_a_harness_that_only_answers_done_are_both_red(self) -> None:
        def stub(folder: Path, mode: str) -> parity.Outcome:
            return parity.Outcome('failed', 1.0, f'Parity mode {mode} is not built yet.')

        def hollow(folder: Path, mode: str) -> parity.Outcome:
            return parity.Outcome('done', 1.0)

        tests = [name for name in dir(KernelInLibreOffice) if name.startswith('test_red_until')]
        self.assertEqual(len(tests), len(RED_MODES))
        for test in tests:
            for answer in (stub, hollow):
                with self.subTest(test=test, answer=answer.__name__):
                    self.assertEqual(self.tally(self.result_of(test, answer, required=True)), (0, 0, 0, 1, 0))

    def test_the_base_assertions_pass_only_for_the_exact_ledger(self) -> None:
        test = 'test_red_until_the_kernel_base_plan_equals_python'

        def exact(folder: Path, mode: str) -> parity.Outcome:
            copyfile(folder / 'expected_base.txt', folder / 'actual_base.txt')
            return parity.Outcome('done', 1.0)

        def one_bit(folder: Path, mode: str) -> parity.Outcome:
            rows, _ = read_ledger(folder / 'expected_base.txt', FIELDS)
            first = next(key for key, value in rows.items() if value != 0.0)
            write_ledger(folder / 'actual_base.txt', {**rows, first: float.fromhex(rows[first].hex()) * (1 + 2 ** -52)})
            return parity.Outcome('done', 1.0)

        def one_year_short(folder: Path, mode: str) -> parity.Outcome:
            rows, _ = read_ledger(folder / 'expected_base.txt', FIELDS)
            last = max(key[2] for key in rows)
            write_ledger(folder / 'actual_base.txt', {key: value for key, value in rows.items() if key[2] != last})
            return parity.Outcome('done', 1.0)

        self.assertEqual(self.tally(self.result_of(test, exact, required=True)), (0, 0, 0, 0, 1))
        for answer in (one_bit, one_year_short):
            with self.subTest(answer.__name__):
                self.assertEqual(self.tally(self.result_of(test, answer, required=True)), (0, 0, 0, 1, 0))

    def test_the_audit_assertions_pass_only_for_one_transaction_a_year_and_closed_balances(self) -> None:
        test = 'test_red_until_the_kernel_every_year_posts_one_transaction_and_balances_close'

        def audit(transactions: int, checked: int, left_open: int) -> Callable[[Path, str], parity.Outcome]:
            def answer(folder: Path, mode: str) -> parity.Outcome:
                years = len({key[2] for key in read_ledger(folder / 'expected_base.txt', FIELDS)[0]})
                (folder / 'audit.txt').write_text(
                    f'years {years}\ntransactions {years + transactions}\nbalances_checked {years * checked}\n'
                    f'balances_open {left_open}\n', encoding='ascii')
                return parity.Outcome('done', 1.0)
            return answer

        self.assertEqual(self.tally(self.result_of(test, audit(0, 4, 0), required=True)), (0, 0, 0, 0, 1))
        for label, answer in (('a year posts twice', audit(1, 4, 0)), ('a year posts nothing', audit(-1, 4, 0)),
                              ('no balance checked', audit(0, 0, 0)), ('a balance left open', audit(0, 4, 1))):
            with self.subTest(label):
                self.assertEqual(self.tally(self.result_of(test, answer, required=True)), (0, 0, 0, 1, 0))

    def test_the_path_assertions_pass_only_when_the_one_path_needs_review(self) -> None:
        test = 'test_red_until_the_kernel_a_path_that_cannot_post_returns_needs_review'

        def paths(*review: int, total: int = PATHS) -> Callable[[Path, str], parity.Outcome]:
            def answer(folder: Path, mode: str) -> parity.Outcome:
                (folder / 'paths.txt').write_text(''.join(
                    f'path {path} {"review" if path in review else "posted"}\n' for path in range(1, total + 1)),
                    encoding='ascii')
                return parity.Outcome('done', 1.0)
            return answer

        self.assertEqual(self.tally(self.result_of(test, paths(CANNOT_POST), required=True)), (0, 0, 0, 0, 1))
        for label, answer in (('every path posted', paths()), ('another path needs review', paths(CANNOT_POST + 1)),
                              ('two paths need review', paths(CANNOT_POST, 1)),
                              ('a path dropped from the batch', paths(CANNOT_POST, total=PATHS - 1))):
            with self.subTest(label):
                self.assertEqual(self.tally(self.result_of(test, answer, required=True)), (0, 0, 0, 1, 0))

    def test_the_full_batch_assertions_pass_only_for_every_pair_exact(self) -> None:
        # The nightly batch is 1,000 pairs; the stand-in batch here is three, so the test stays quick.
        test = 'test_red_until_the_kernel_the_full_batch_equals_python'
        self.assertEqual(FULL_PAIRS, 1000)
        small = 3

        def batch(pairs: int, written: int) -> Callable[[Path, str], parity.Outcome]:
            def answer(folder: Path, mode: str) -> parity.Outcome:
                base, _ = read_ledger(folder / 'expected_base.txt', FIELDS)
                rows = {(trial, 0, key[2], key[3]): value for trial in range(1, small + 1)
                        for key, value in base.items()}
                write_ledger(folder / 'expected_full.txt', rows)
                write_ledger(folder / 'actual_full.txt', {key: value for key, value in rows.items() if key[0] <= written})
                (folder / 'batch.txt').write_text(f'pairs {pairs}\n', encoding='ascii')
                return parity.Outcome('done', 1.0)
            return answer

        self.assertEqual(self.tally(self.result_of(test, batch(small, small), required=True, pairs=small)),
                         (0, 0, 0, 0, 1))
        for label, answer in (('a pair short in the count', batch(small - 1, small)),
                              ('a pair short in the ledger', batch(small, small - 1))):
            with self.subTest(label):
                self.assertEqual(self.tally(self.result_of(test, answer, required=True, pairs=small)), (0, 0, 0, 1, 0))
        # The same three pairs against the real batch size are not the full batch.
        self.assertEqual(self.tally(self.result_of(test, batch(small, small), required=True)), (0, 0, 0, 1, 0))


if __name__ == '__main__':
    main()
