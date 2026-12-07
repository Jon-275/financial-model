"""Check release identity and attempt-aware runner timing."""

from unittest import TestCase
from unittest.mock import patch

from workbook_ci_receipt import elapsed_seconds, require_workflow_provenance, verify_receipt


COMMIT, TREE, WORKFLOW = 'a' * 40, 'b' * 40, 'c' * 40
DOWNLOADS = {'retirement-model.xlsm': '1' * 64, 'retirement-plan-example.pdf': '2' * 64, 'LICENSE.txt': '3' * 64}


class WorkbookCiReceiptTests(TestCase):
    def test_workflow_commit_must_be_on_protected_main(self) -> None:
        """Verify the trusted workflow revision independently of the run's branch name."""
        for status in ('ahead', 'identical'):
            with self.subTest(status=status), patch('workbook_ci_receipt.github_json', side_effect=(
                {'object': {'sha': WORKFLOW}},
                {'status': status, 'merge_base_commit': {'sha': WORKFLOW}},
            )):
                require_workflow_provenance(WORKFLOW)
        with patch('workbook_ci_receipt.github_json', side_effect=(
            {'object': {'sha': COMMIT}}, {'status': 'diverged', 'merge_base_commit': {'sha': COMMIT}},
        )):
            with self.assertRaisesRegex(ValueError, 'outside protected main'):
                require_workflow_provenance(WORKFLOW)

    def test_receipt_must_match_the_dispatch_and_reviewed_artifacts(self) -> None:
        """Refuse stale attempts, different source trees and mismatched artifact bytes."""
        run = {
            'id': 102, 'run_attempt': 2, 'path': '.github/workflows/workbook-checks.yml',
            'event': 'workflow_dispatch', 'head_branch': 'main', 'head_sha': WORKFLOW,
            'status': 'completed', 'conclusion': 'success',
        }
        receipt = {
            'run': 102, 'attempt': 2, 'event': 'workflow_dispatch', 'route': 'full',
            'ref': 'refs/heads/main', 'workflow_commit': WORKFLOW,
            'tested_sha': COMMIT, 'tree': TREE, 'downloads': DOWNLOADS,
        }
        verify_receipt(run, receipt, COMMIT, TREE, DOWNLOADS)
        for key, value in (
            ('attempt', 1), ('route', 'docs'), ('tested_sha', WORKFLOW), ('tree', COMMIT),
            ('ref', 'refs/heads/topic'), ('downloads', {**DOWNLOADS, 'retirement-model.xlsm': '4' * 64}),
        ):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    verify_receipt(run, {**receipt, key: value}, COMMIT, TREE, DOWNLOADS)
        for key, value in (('path', 'main-workbook-smoke.yml'), ('head_branch', 'topic'), ('conclusion', 'failure')):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    verify_receipt({**run, key: value}, receipt, COMMIT, TREE, DOWNLOADS)

    def test_timing_counts_completed_and_failed_work_once(self) -> None:
        """Exclude queue time and reused, skipped and still-running jobs."""
        job = {
            'id': 1, 'run_attempt': 1, 'runner_id': 10, 'status': 'completed', 'conclusion': 'success',
            'started_at': '2026-01-01T01:10:00Z', 'completed_at': '2026-01-01T01:11:30Z',
            'created_at': '2026-01-01T01:00:00Z',
        }
        self.assertEqual(elapsed_seconds([job, {**job, 'id': 2, 'conclusion': 'failure'}], 1), 180)
        self.assertEqual(elapsed_seconds([
            job,
            {**job, 'id': 3, 'run_attempt': 2},
            {**job, 'id': 4, 'run_attempt': 2, 'conclusion': 'skipped'},
            {**job, 'id': 5, 'run_attempt': 2, 'status': 'in_progress'},
            {**job, 'id': 6, 'run_attempt': 2, 'conclusion': 'cancelled', 'started_at': None},
            {**job, 'id': 7, 'run_attempt': 2, 'conclusion': 'cancelled', 'runner_id': 0},
            {**job, 'id': 3, 'run_attempt': 2},
        ], 2), 90)
