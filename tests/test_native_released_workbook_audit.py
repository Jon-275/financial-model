"""Prove that the read-only verifier checks the published six-state capture."""
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from io import StringIO
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from audit_released_workbook import (
    AuditFailure, RecordedCase, ReleasedWorkbookAudit, SavedMarket, audit_released_workbook, main,
    read_case_evidence, verify_saved_market,
)
from release_workbook import APPROVED_WORKBOOKS, ReleaseWorkbookReceipt, approved_workbook_receipt
from risk_engine.scenario import ScenarioError, load_state_runtime_scenario
from xlsx_values import write_values


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / 'workbook/retirement-model.xlsm'
REGISTRATION = 'e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00'
EVIDENCE = ROOT / 'docs/development/six-state-mac-release-recovery-evidence.json'
RELEASE_CASE = 'tx-single'
requires_v160 = skipUnless(
    RELEASE.is_file() and sha256(RELEASE.read_bytes()).hexdigest() == REGISTRATION,
    'Run v1.6.0 fixture tests in its release checkout when another workbook is active.',
)


def release_case(evidence: dict) -> dict:
    """Find the recorded public example without relying on matrix ordering."""
    return next(item for item in evidence['cases'] if item.get('case') == RELEASE_CASE)


class ReleasedWorkbookAuditTests(TestCase):
    """Verify the exact public artifact and stable failure boundaries."""

    @requires_v160
    def test_tracked_release_has_reproducible_saved_market_checks(self) -> None:
        """Verify the official saved case without modifying it or replaying Excel."""
        result = audit_released_workbook(RELEASE)
        self.assertIsInstance(result, ReleasedWorkbookAudit)
        self.assertEqual(result.workbook_sha256, REGISTRATION)
        self.assertEqual(result.case, RELEASE_CASE)
        self.assertEqual(result.market.first_cut_pairs, 1013)
        self.assertEqual(result.market.no_cut_pairs, 515)
        self.assertEqual(result.market.reused_pairs, 515)
        self.assertEqual(result.market.ranked_ids, (478, 682, 603))
        self.assertEqual(result.market.outcomes, 2033)
        self.assertEqual(result.archive.compared_fields, 276576)
        self.assertEqual(result.archive.ranked_fields, 6966)
        self.assertEqual(result.as_dict()['archived_comparison']['status'], 'recorded')
        self.assertEqual(result.as_dict()['live_recalculation'], 'not-run')
        self.assertEqual(sha256(RELEASE.read_bytes()).hexdigest(), REGISTRATION)

    def test_unregistered_file_is_rejected_before_calling_a_comparator(self) -> None:
        """A similar file or an approved workbook name cannot assert provenance."""
        with TemporaryDirectory() as directory, patch('audit_released_workbook.verify_saved_market') as verify:
            unknown = Path(directory) / RELEASE.name
            unknown.write_bytes(b'an unregistered workbook')
            with self.assertRaisesRegex(AuditFailure, 'registered public workbook'):
                audit_released_workbook(unknown)
            verify.assert_not_called()

    @requires_v160
    def test_snapshot_keeps_stable_bytes_if_the_source_changes(self) -> None:
        """Every comparator receives the reviewed bytes even if the original path is replaced."""
        with TemporaryDirectory() as directory:
            candidate = Path(directory) / 'approved.xlsm'
            candidate.write_bytes(RELEASE.read_bytes())

            def replace_source(path: Path, receipt: ReleaseWorkbookReceipt, case: RecordedCase) -> SavedMarket:
                """Change the caller's file after admission and check the verified snapshot."""
                candidate.write_bytes(b'replaced workbook')
                self.assertNotEqual(path, candidate)
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), REGISTRATION)
                return verify_saved_market(path, receipt, case)

            with patch('audit_released_workbook.verify_saved_market', side_effect=replace_source):
                self.assertEqual(audit_released_workbook(candidate).workbook_sha256, REGISTRATION)
            self.assertEqual(candidate.read_bytes(), b'replaced workbook')

    def test_older_registry_without_six_state_fixture_is_unsupported(self) -> None:
        """Older approved releases need their own compatible audit."""
        old_receipt = next(receipt for receipt in APPROVED_WORKBOOKS.values() if receipt.retirement_example is None)
        with TemporaryDirectory() as directory:
            candidate = Path(directory) / 'registered.xlsm'
            candidate.write_bytes(b'an older registered fixture')
            with patch.dict(APPROVED_WORKBOOKS, {sha256(candidate.read_bytes()).hexdigest(): old_receipt}):
                with self.assertRaises(AuditFailure) as rejected:
                    audit_released_workbook(candidate)
        self.assertEqual(rejected.exception.status, 'unsupported')

    @requires_v160
    def test_saved_risk_fingerprint_must_match_the_registry(self) -> None:
        """The current report status alone cannot certify saved trial values."""
        receipt = replace(approved_workbook_receipt(RELEASE), risk_sha256='0' * 64)
        with self.assertRaisesRegex(AuditFailure, 'saved risk fingerprint'):
            verify_saved_market(RELEASE, receipt, read_case_evidence(loads(EVIDENCE.read_bytes()), REGISTRATION, RELEASE_CASE))

    @requires_v160
    def test_changed_marked_stale_batch_cannot_pass_the_saved_checks(self) -> None:
        """The saved-result verifier itself fails closed if its result is stale."""
        receipt = approved_workbook_receipt(RELEASE)
        case = read_case_evidence(loads(EVIDENCE.read_bytes()), REGISTRATION, RELEASE_CASE)
        for address, value, message in (
            ('Z10', 999, 'Risk_Data!Z10'),
            ('Z8', 'Changed scenario assumptions', 'match the live assumptions'),
        ):
            with self.subTest(address=address), TemporaryDirectory() as directory:
                stale = Path(directory) / 'stale.xlsm'
                write_values(RELEASE, stale, {'Risk_Data': {address: value}})
                with self.assertRaisesRegex(AuditFailure, message):
                    verify_saved_market(stale, receipt, case)

    @requires_v160
    def test_ranked_ids_must_match_the_independent_saved_ranking(self) -> None:
        """Matching identities and an approved risk digest cannot hide a bad ranking claim."""
        receipt = approved_workbook_receipt(RELEASE)
        case = read_case_evidence(loads(EVIDENCE.read_bytes()), REGISTRATION, RELEASE_CASE)
        incorrect = replace(case, ranked_ids=(1, 2, 3))
        with self.assertRaisesRegex(AuditFailure, 'recorded fixed-path ranks'):
            verify_saved_market(RELEASE, receipt, incorrect)

    def test_archive_rejects_wrong_schema_wrong_case_and_incomplete_counts(self) -> None:
        """Historical claims must refer to the entire recorded qualified matrix."""
        original = loads(EVIDENCE.read_bytes())
        for change, message in (
            (lambda data: data.update(schema='unknown'), 'evidence schema'),
            (lambda data: data.update(workbook_sha256='0' * 64), 'published workbook'),
            (lambda data: data['cases'].pop(), 'twelve qualified cases'),
            (lambda data: release_case(data).update(outcomes=1), 'trial counts'),
            (lambda data: release_case(data)['artifact_sha256'].pop('financial-audit.txt'), 'comparison fingerprints'),
        ):
            with self.subTest(message=message):
                evidence = deepcopy(original)
                change(evidence)
                with self.assertRaisesRegex(AuditFailure, message):
                    read_case_evidence(evidence, REGISTRATION, RELEASE_CASE)

    @requires_v160
    def test_unreviewed_archive_receipt_cannot_reach_the_comparators(self) -> None:
        """A different receipt cannot vouch for a registered workbook."""
        with TemporaryDirectory() as directory, patch('audit_released_workbook.verify_saved_market') as verify:
            modified = Path(directory) / EVIDENCE.name
            modified.write_bytes(EVIDENCE.read_bytes() + b' ')
            with patch('audit_released_workbook.EVIDENCE_DIR', Path(directory)):
                with self.assertRaisesRegex(AuditFailure, 'archive fingerprint'):
                    audit_released_workbook(RELEASE)
            verify.assert_not_called()

    @requires_v160
    def test_json_command_does_not_claim_a_live_replay(self) -> None:
        """Use one machine-readable object and distinguish recorded evidence."""
        out = StringIO()
        with redirect_stdout(out):
            exit_code = main([str(RELEASE)])
        payload = loads(out.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload['status'], 'passed')
        self.assertEqual(payload['archived_comparison']['status'], 'recorded')
        self.assertEqual(payload['live_recalculation'], 'not-run')

    @requires_v160
    def test_generic_runtime_still_refuses_the_packaged_workbook(self) -> None:
        """The audit does not expand the separate live Python runtime scope."""
        with self.assertRaisesRegex(ScenarioError, 'desktop Excel'):
            load_state_runtime_scenario(RELEASE)
