"""Check relocated release archives without a desktop workbook or historical assets."""
from contextlib import redirect_stdout
from dataclasses import replace
from hashlib import sha256
from io import StringIO
from json import loads
from pathlib import Path
from subprocess import CompletedProcess
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from replay_six_state_archive import (
    CASES, REVISIONS, ReplayFailure, build_replay, compare_result, file_problems, main, reference_problems,
    run_replay,
)


class ReplayPrerequisiteTests(TestCase):
    """Require exact fixture and source identities before running known recipes."""

    def test_exact_bytes_mismatch_and_missing_paths_are_distinct(self) -> None:
        """Verify nonempty files without relying on their name or absolute directory."""
        with TemporaryDirectory(prefix='relocated archive ') as folder:
            root = Path(folder)
            artifact = root / 'fixture.xlsm'
            artifact.write_bytes(b'approved fixture')
            fingerprint = sha256(artifact.read_bytes()).hexdigest()
            self.assertEqual(file_problems({artifact: fingerprint}), [])
            artifact.write_bytes(b'changed fixture')
            self.assertEqual(file_problems({artifact: fingerprint}), [f'SHA-256 mismatch for {artifact}.'])
            artifact.unlink()
            self.assertEqual(file_problems({artifact: fingerprint}), [f'Missing file {artifact}.'])

    def test_case_plans_use_pinned_scope_and_only_relocated_paths(self) -> None:
        """List every required file and build recipes without reading the archived commands."""
        with TemporaryDirectory(prefix='fixture bundle ') as folder:
            root = Path(folder)
            checkout = root / 'replacement'
            for case in CASES:
                with self.subTest(case=case):
                    plan = build_replay(case, root / 'bundle', checkout)
                    self.assertIn(root / 'bundle' / case / 'reopened.xlsm', plan.files)
                    self.assertNotIn(root / 'bundle' / 'spec.json', plan.files)
                    self.assertEqual(plan.original_spec_sha256,
                                     'bbce1df19f052d80eec260886a0b5588b90f3cef31f12dd1b607f0cf7eae48b6')
                    recipe = plan.recipe(root / 'output')
                    self.assertEqual(recipe[0], executable)
                    self.assertIn(str(plan.saved), recipe)
                    self.assertNotIn('{saved}', recipe)
                    for arg in recipe[2:]:
                        if arg.startswith('/') and Path(arg).name != 'replay_kansas_case.py':
                            self.assertTrue(Path(arg).is_relative_to(root), arg)
                    state = case[:2]
                    if state == 'ks':
                        self.assertIn(checkout / 'kansas-overlay' / 'shared_kansas_invested_acceptance.py', plan.files)
                        self.assertEqual(plan.references[checkout / 'kansas-oracle'], REVISIONS['kansas-oracle'])
                    elif state == 'or':
                        self.assertEqual(plan.references[checkout / 'oregon'], REVISIONS['oregon'])
                    elif state == 'mo':
                        profile = 'single' if case.endswith('single') else 'zero'
                        self.assertIn(checkout / 'missouri' / f'{profile}-aged.xlsx', plan.files)

    def test_optional_workstation_spec_is_checked_but_not_used_as_a_recipe(self) -> None:
        """A portable archive may omit the original machine-specific command file."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / 'spec.json'
            original.write_text('not the original recipe')
            plan = build_replay('tx-single', root, root)
            self.assertEqual(plan.files[original], plan.original_spec_sha256)
            self.assertEqual(file_problems({original: plan.files[original]}), [f'SHA-256 mismatch for {original}.'])

    def test_reference_requires_a_clean_checkout_at_the_pinned_revision(self) -> None:
        """Reject a wrong revision, dirty libraries and missing Git worktrees."""
        root = Path('/relocated/audit')
        rev = REVISIONS['audit']
        commands = lambda *answers: [CompletedProcess([], 0, stdout=answer) for answer in answers]
        with patch('replay_six_state_archive.run', side_effect=commands(str(root) + '\n', rev + '\n', '')):
            self.assertEqual(reference_problems({root: rev}), [])
        with patch('replay_six_state_archive.run', side_effect=commands(str(root) + '\n', '0' * 40)):
            self.assertRegex(reference_problems({root: rev})[0], 'revision')
        with patch('replay_six_state_archive.run', side_effect=commands(str(root) + '\n', rev, ' M tools/oracle.py')):
            self.assertRegex(reference_problems({root: rev})[0], 'modified')
        with patch('replay_six_state_archive.run', return_value=CompletedProcess([], 128, stdout='')):
            self.assertRegex(reference_problems({root: rev})[0], 'checkout')

    def test_incomplete_archive_fails_before_invoking_a_comparator(self) -> None:
        """A clean checkout identifies missing audited evidence rather than reporting parity."""
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()) as output:
            with patch('replay_six_state_archive.run_replay') as compare:
                exit_code = main(['tx-single', folder, folder, '--compare'])
                self.assertEqual(exit_code, 1)
                result = loads(output.getvalue())
                self.assertEqual(result['status'], 'prerequisites-failed')
                self.assertTrue(any('Missing file' in issue and 'reopened.xlsm' in issue for issue in result['issues']))
                compare.assert_not_called()

    def test_comparisons_must_report_the_exact_historical_results(self) -> None:
        """Keep the original financial field counts and reject a partial comparator."""
        with TemporaryDirectory() as folder:
            base = Path(folder)
            tx = build_replay('tx-single', base, base)
            values = compare_result(tx, 'Checked 276576 outcome fields and 6966 ranked funding fields.')
            self.assertEqual(values, tx.expected)
            with self.assertRaisesRegex(ReplayFailure, 'recorded comparison'):
                compare_result(tx, 'Checked 276575 outcome fields and 6966 ranked funding fields.')
            ks = build_replay('ks-single', base, base)
            self.assertEqual(compare_result(ks, 'Kansas single: 2033 independently settled captures, 87739 compared fields, '
                                                '12 ranked tax years.'), ks.expected)
            mo = build_replay('mo-joint', base, base)
            with self.assertRaises(ReplayFailure):
                compare_result(mo, '{"outcomes":2033,"ranked_histories":3,"compared_fields":1}')

    def test_changed_save_between_preflight_and_replay_is_refused(self) -> None:
        """Only pass the verified bytes to the independent comparator."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / 'reopened.xlsm'
            archive.write_bytes(b'changed after preflight')
            original = build_replay('tx-single', root, root)
            replay = replace(original, saved=archive, files={archive: sha256(b'approved save').hexdigest()})
            with patch('replay_six_state_archive.run') as comparator:
                with self.assertRaisesRegex(ReplayFailure, 'changed after preflight'):
                    run_replay(replay)
                comparator.assert_not_called()
