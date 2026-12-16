"""Check the typed input loader in LibreOffice, and hold the kernel parity modes that are still red.

The loader mode is green: every input block sent in the exact transport is read into
the typed store of ``EngineInputs`` and written back unchanged.

The modes ``base``, ``audit``, ``paths`` and ``full`` compare the real kernel with Python.
The kernel in this pull request is a stub, so they are expected failures, named and
counted by the test runner, until the kernel unit (K-5) builds them:

- ``base``   the base plan's ledger, field by field;
- ``audit``  invariant 5: every year posts one transaction and the balances close;
- ``paths``  the kernel part of invariant 6: a path that cannot post returns ``Needs review``;
- ``full``   the nightly batch of 1,000 pairs.

A red test that starts to pass is an unexpected success and fails the run, so the marker
cannot outlive the stub. Without ``soffice`` the class is skipped and each skip names the
reason; with ``ENGINE_PARITY_REQUIRE_CALC=1`` a missing ``soffice`` is a failure.
"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, expectedFailure, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
from engine_fixture import Manifest, bits, read_blocks, write_manifest
from parity_fields import FIELDS, fields_digest

RED_MODES = ('base', 'audit', 'paths', 'full')
BLOCKS = {
    'Mixed': [[62.0, 'Fictional example', None, True, False],
              [0.1, '', 'a b%c/"\'~&<>', -0.0, 5e-324]],
    'One': [[1.5]],
}


class KernelInLibreOffice(TestCase):
    """The kernel modules beside the harness in headless LibreOffice, one process at a time."""

    created: parity.Outcome
    profile: Path
    folder: Path

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-kernel-')
        cls.addClassCleanup(scratch.cleanup)
        cls.profile = Path(scratch.name).resolve() / 'profile'
        cls.folder = Path(scratch.name).resolve() / 'fixture'
        cls.created = parity.create_profile(cls.profile)
        if cls.created.status == 'done':
            parity.install_profile(cls.profile, {**parity.kernel_sources(), **parity.harness_sources()})

    def setUp(self) -> None:
        self.settled(self.created)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have been ``done``."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def run_mode(self, mode: str) -> parity.Outcome:
        """Run one parity mode on an otherwise empty fixture folder."""
        write_manifest(self.folder, Manifest(mode, fields_digest(FIELDS)))
        return parity.run_macro(self.profile, parity.ENTRY, {parity.FOLDER_VARIABLE: str(self.folder)},
                                done=self.folder / 'done.txt', limit=60.0, started=self.folder / 'started.txt')

    def test_the_kernel_modules_are_the_three_that_touch_no_sheet(self) -> None:
        self.assertEqual(list(parity.kernel_sources()), ['EngineTypes', 'EngineInputs', 'EngineKernel'])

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
        parity.install_profile(self.profile, {**parity.kernel_sources(), **parity.harness_sources(), 'Wrong': stub})
        self.addCleanup(parity.install_profile, self.profile, {**parity.kernel_sources(), **parity.harness_sources()})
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
        self.assertEqual(self.run_mode('base').status, 'done')

    @expectedFailure
    def test_red_until_the_kernel_every_year_posts_one_transaction_and_balances_close(self) -> None:
        self.assertEqual(self.run_mode('audit').status, 'done')

    @expectedFailure
    def test_red_until_the_kernel_a_path_that_cannot_post_returns_needs_review(self) -> None:
        self.assertEqual(self.run_mode('paths').status, 'done')

    @expectedFailure
    def test_red_until_the_kernel_the_full_batch_equals_python(self) -> None:
        self.assertEqual(self.run_mode('full').status, 'done')


if __name__ == '__main__':
    main()
