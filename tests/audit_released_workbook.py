"""Audit a registered six-state workbook without running Excel or changing the file."""

from argparse import ArgumentParser
from dataclasses import asdict, dataclass
from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from check_workbook_commit import audit_retirement_workbook
from native_capture_acceptance import validate_cut_decisions, validate_uncut_pairs
from native_excel_acceptance import check_reuse_note, positions
from release_workbook import APPROVED_WORKBOOKS, ReleaseWorkbookReceipt
from risk_engine.paths import TrialOutcome
from risk_engine.report import _representative_trials
from six_state_release_matrix import CASES, OUTCOMES, PAIRS, SCHEMA, STRESSES
from six_state_workbook_acceptance import verify as verify_release_structure
from xlsx_read import Workbook


EVIDENCE_DIR = Path(__file__).resolve().parents[1] / 'docs' / 'development'
EVIDENCE_REGISTRY = {
    'e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00': (
        'six-state-mac-release-recovery-evidence.json',
        '42689cc12856253227868d0012fb16eadc8624d23f941ed9d75f3f8958f1932f',
    ),
}
IDENTITY = re.compile(r'[a-f0-9]{64}')
COMPARISON_FILES = {'input.xlsm', 'reopened.xlsm', 'before.txt', 'reopened.txt', 'native.json', 'financial-audit.txt'}
INVALID_PACKAGE = (AssertionError, BadZipFile, IndexError, KeyError, OSError, ParseError, ValueError)


class AuditFailure(ValueError):
    """A rejected audit with a stable public status."""

    def __init__(self, message: str, *, status: str = 'failed') -> None:
        """Record a missing prerequisite or verification failure."""
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RecordedCase:
    """The selected fixture and historical comparison recorded at release."""

    case: str
    slot: int
    seed: int
    ranked_ids: tuple[int, ...]
    excel_build: str
    compared_fields: int
    ranked_fields: int
    transcript_sha256: str


@dataclass(frozen=True)
class SavedMarket:
    """The checks reproduced from this workbook's saved data."""

    pairs: int
    stresses: int
    outcomes: int
    ranked_ids: tuple[int, ...]
    first_cut_pairs: int
    no_cut_pairs: int
    reused_pairs: int


@dataclass(frozen=True)
class ReleasedWorkbookAudit:
    """Verified package and saved checks with separate historical evidence."""

    workbook_sha256: str
    source_sha256: str
    saved_risk_sha256: str
    evidence_sha256: str
    case: str
    market: SavedMarket
    archive: RecordedCase

    def as_dict(self) -> dict[str, object]:
        """Report what was verified now and what the release receipt records."""
        return {
            'status': 'passed', 'case': self.case,
            'workbook_sha256': self.workbook_sha256, 'source_sha256': self.source_sha256,
            'evidence_sha256': self.evidence_sha256, 'saved_risk_sha256': self.saved_risk_sha256,
            'saved_market': {'status': 'current', **asdict(self.market)},
            'archived_comparison': {
                'status': 'recorded', 'excel_build': self.archive.excel_build,
                'compared_fields': self.archive.compared_fields, 'ranked_fields': self.archive.ranked_fields,
                'transcript_sha256': self.archive.transcript_sha256,
            },
            'live_recalculation': 'not-run',
        }


def exact_count(value: object, expected: int) -> bool:
    """Require a real integer, with booleans excluded."""
    return type(value) is int and value == expected


def is_digest(value: object) -> bool:
    """Require an exact lowercase SHA-256 digest."""
    return isinstance(value, str) and IDENTITY.fullmatch(value) is not None


def read_case_evidence(evidence: object, workbook_sha256: str, case: str) -> RecordedCase:
    """Check the matrix schema and bind the selected archived fixture."""
    if not isinstance(evidence, dict) or evidence.get('schema') != SCHEMA:
        raise AuditFailure('The release evidence schema is unsupported.')
    if case not in CASES or evidence.get('workbook_sha256') != workbook_sha256 or evidence.get('example') != case:
        raise AuditFailure('The archive describes a different published workbook or fixture.')
    fixtures = evidence.get('cases')
    if (not isinstance(fixtures, list) or not exact_count(evidence.get('reconciled_runs'), len(CASES))
            or len(fixtures) != len(CASES) or any(not isinstance(item, dict) for item in fixtures)
            or sorted(str(item.get('case')) for item in fixtures) != sorted(CASES)):
        raise AuditFailure('The archive must record all twelve qualified cases once.')
    selected = next(item for item in fixtures if item.get('case') == case)
    build = selected.get('excel_build')
    if (not is_digest(evidence.get('candidate_sha256')) or selected.get('candidate_sha256') != evidence['candidate_sha256']
            or not is_digest(selected.get('spec_sha256'))
            or not isinstance(build, str) or not build or build != evidence.get('mac_excel_build')):
        raise AuditFailure('The fixture does not match the reviewed candidate and Excel build.')
    counts = {'pairs': PAIRS, 'stresses': STRESSES, 'outcomes': OUTCOMES}
    if any(not exact_count(selected.get(name), value) for name, value in counts.items()):
        raise AuditFailure('The archived trial counts do not match the release matrix.')
    slot, seed, ranked = (selected.get(name) for name in ('slot', 'seed', 'ranked_ids'))
    if (type(slot) is not int or slot not in (1, 2, 3) or type(seed) is not int or not 0 <= seed < 2**32
            or not isinstance(ranked, list) or len(ranked) != 3
            or any(type(code) is not int or not 1 <= code <= PAIRS for code in ranked) or len(set(ranked)) != 3):
        raise AuditFailure('The archived scenario, seed or ranked trial IDs are invalid.')
    artifacts = selected.get('artifact_sha256')
    if (not isinstance(artifacts, dict) or artifacts.keys() != COMPARISON_FILES
            or any(not is_digest(digest) for digest in artifacts.values())):
        raise AuditFailure('The archive does not identify the required comparison fingerprints.')
    comparison = selected.get('independent')
    if (not isinstance(comparison, dict) or not exact_count(comparison.get('outcomes'), OUTCOMES)
            or not exact_count(comparison.get('ranked_histories'), 3)
            or any(type(comparison.get(key)) is not int or comparison[key] <= 0
                   for key in ('compared_fields', 'ranked_fields'))):
        raise AuditFailure('The archive lacks comparison results for all outcomes and ranked histories.')
    return RecordedCase(case, slot, seed, tuple(ranked), build, comparison['compared_fields'],
                        comparison['ranked_fields'], artifacts['financial-audit.txt'])


def verify_saved_market(path: Path, receipt: ReleaseWorkbookReceipt, case: RecordedCase) -> SavedMarket:
    """Verify the reviewed native package, current capture and saved comparisons."""
    source = receipt.retirement_source_sha256
    if source is None or receipt.retirement_example != case.case:
        raise AuditFailure('The registered source does not admit this fixture.', status='unsupported')
    # The pair check needs a live base plan. Prepared Missouri cases lack one.
    if case.case != 'tx-single':
        raise AuditFailure('This fixture has no supported saved-market comparator.', status='unsupported')
    try:
        verify_release_structure(path, source, case.case)
        if audit_retirement_workbook(path, source, case.case) != receipt.risk_sha256:
            raise AuditFailure('The saved risk fingerprint differs from the release registry.')
        with Workbook(path) as book:
            settings = book['Risk_Settings']
            if (book['Plan Inputs']['B4'].value, settings['B29'].value, settings['B30'].value) != (case.slot, PAIRS, case.seed):
                raise AuditFailure('The saved scenario, pair count or seed diverges from the archived fixture.')
            rows = positions(book)
            trials = book['Risk_Trials']
            fixed = [TrialOutcome(code, trials[f'E{rows[code]}'].value, trials[f'G{rows[code]}'].value,
                                  trials[f'F{rows[code]}'].value) for code in range(1, PAIRS + 1)]
            ranked = tuple(code for _, _, code in _representative_trials(fixed))
            paths = book['Funding_Path_Data']
            if ranked != case.ranked_ids or ranked != tuple(paths[f'A{row}'].value for row in range(8, 11)):
                raise AuditFailure('The saved funding histories do not match the recorded fixed-path ranks.')
            no_cut = validate_uncut_pairs(trials, rows, announce=False)
            first_cut = validate_cut_decisions(book, trials, rows, announce=False)
            reused = check_reuse_note(book['Risk_Data']['Z9'].value, settings['A44'].value, no_cut)
    except AuditFailure:
        raise
    except INVALID_PACKAGE as error:
        raise AuditFailure(f'The saved market verification failed. {error}') from error
    return SavedMarket(PAIRS, STRESSES, len(rows), ranked, first_cut, no_cut, reused)


def audit_released_workbook(path: Path) -> ReleasedWorkbookAudit:
    """Audit only registered immutable bytes using the matching archived evidence."""
    try:
        payload = path.read_bytes()
    except OSError as error:
        raise AuditFailure('Could not read the workbook.') from error
    identity = sha256(payload).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(identity)
    if receipt is None:
        raise AuditFailure('Use an exact registered public workbook.')
    source, case = receipt.retirement_source_sha256, receipt.retirement_example
    if source is None or case is None or identity not in EVIDENCE_REGISTRY:
        raise AuditFailure('This registered workbook is outside the supported six-state audit scope.',
                           status='unsupported')
    relative, fingerprint = EVIDENCE_REGISTRY[identity]
    try:
        evidence = (EVIDENCE_DIR / relative).read_bytes()
    except OSError as error:
        raise AuditFailure('The checked-in release evidence is unavailable.') from error
    if sha256(evidence).hexdigest() != fingerprint:
        raise AuditFailure('The archive fingerprint does not match the release registration.')
    try:
        recorded = read_case_evidence(loads(evidence), identity, case)
    except (JSONDecodeError, UnicodeError) as error:
        raise AuditFailure('The checked-in evidence could not be read.') from error
    # The existing release auditors reopen the path. Keep the checked bytes
    # private and stable for all of those reads.
    try:
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'approved.xlsm'
            snapshot.write_bytes(payload)
            market = verify_saved_market(snapshot, receipt, recorded)
    except OSError as error:
        raise AuditFailure('Could not create a private snapshot for the audit.') from error
    return ReleasedWorkbookAudit(identity, source, receipt.risk_sha256, fingerprint, case, market, recorded)


def main(argv: list[str] | None = None) -> int:
    """Print one JSON result and return a distinct exit code for unsupported cases."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    args = parser.parse_args(argv)
    try:
        result = audit_released_workbook(args.workbook).as_dict()
    except AuditFailure as error:
        print(dumps({'status': error.status, 'message': str(error)}))
        return 2 if error.status == 'unsupported' else 1
    print(dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
