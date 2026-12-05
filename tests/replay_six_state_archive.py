"""Check and replay one v1.6.0 native comparison from a relocated fictional archive."""

from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from json import dumps, loads
import os
from pathlib import Path
import re
from shutil import copyfile, which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory

from audit_released_workbook import EVIDENCE_DIR, EVIDENCE_REGISTRY
from desktop_benchmark import digest
from replay_source_snapshot import SOURCE_PINS, canonical, snapshot_problems
from six_state_release_matrix import CASES, OUTCOMES, PAIRS, case_route, independent_result


DELIVERY_SCHEMA = 'SixStateReplayDelivery/v1'
MANIFEST = 'manifest.json'
PUBLISHED = 'e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00'
REVISIONS = {
    'audit': '18063ee469d69490b32113a25d4f85221ae42e4e',
    'kansas-writer': '5eefabdf47d7014990cac5390a81878aef94f432',
    'kansas-oracle': 'a42d0ff546a4b1fda33c62c33f8cf3b4589993a7',
    'oregon': 'fdca318c40a203efe759b52d83ab7bf698203946',
}
KANSAS_OVERLAY = 'kansas-overlay/shared_kansas_invested_acceptance.py'
REFERENCE_FILES = {
    'neighbors/compare_neighbors.py': 'aa11d627835d2f434fbc20dc547255fdd880f9befbef8f34dfeebb09459f0527',
    'neighbors/ready.xlsx': '7e6b145a6eafd35f8b3d9df4cef870da8029f658cf53a12f531808828c4f9c76',
    KANSAS_OVERLAY: '7f3b57ca2971ed968c64cea243bb268e58ca2ef4aa4e813c982ad42e2dd67463',
    'kansas-oracle/tests/shared_kansas_invested_acceptance.py': 'c0daab5154871cfd76905ae35a9b36b0f468134db37b71e98aae98eda46a0260',
    'kansas-oracle/workbook/retirement-model.xlsm': 'c0100be51634584e5a0709da123d432b65784a54c40a528eae096840af0eded2',
    'audit/tests/oregon_combined_batch_acceptance.py': '72c6b3d72d4c37f39ff7719fb16dafa2ac7f18a1e18663a77a7984b9e2ab67ba',
    'audit/workbook/build-template.xlsx': 'fdf966bd8556733b946ce6c1ee36b812c8a1b1abe901c17fc94bb76b90e45221',
    'missouri/verify-native.py': '9bdfcf1e6dd5159a9abe6421516f07bfef1bd44b6aa6bf8c942e4806f96c3170',
    'missouri/single-source.xlsx': '3f3a8638540b7eb386cccb678609662da1e10aabe3ade4298532b5f039139d48',
    'missouri/single-aged.xlsx': '98f86283a723ff1e5bb18fb543381879e8cfbb8737633c3d98168c8c5ce7adec',
    'missouri/zero-source.xlsx': '752ad6f8cd6c2bf1496b21da7fe63b4b28c7215a37c8a634273eea22083955c3',
    'missouri/zero-aged.xlsx': '43deb30043f5dfa70eca110e83bf465f1bf0e6b32dc1fb101366f52506621451',
}
TOOLS = {
    'ca': ('audit',), 'fl': ('audit',), 'tx': ('audit',),
    'ks': ('kansas-writer', 'kansas-oracle'), 'or': ('audit', 'oregon'), 'mo': ('audit',),
}
NEIGHBOR_COUNTS = re.compile(r'Checked (\d+) outcome fields and (\d+) ranked funding fields\.')
KANSAS_COUNTS = re.compile(r'2033 independently settled captures, (\d+) compared fields, (\d+) ranked tax years\.')


class ReplayFailure(ValueError):
    """A failed prerequisite or historical comparison."""


@dataclass(frozen=True)
class Replay:
    """One fixed fixture and the checked sources used by its archived comparator."""

    case: str
    state: str
    filing: str
    slot: int
    saved: Path
    root: Path
    files: dict[Path, str]
    references: dict[Path, str]
    expected: dict[str, object]
    original_spec_sha256: str
    delivery: bool = False

    @property
    def checkout(self) -> Path:
        """Return the historical source tree for Python imports."""
        return self.root / TOOLS[self.state][0]

    @property
    def entrypoint(self) -> Path:
        """Resolve the known comparator script without consulting the archive spec."""
        if self.state in ('ca', 'fl', 'tx'):
            return self.root / 'neighbors' / 'compare_neighbors.py'
        if self.state == 'ks':
            return Path(__file__).with_name('replay_kansas_case.py')
        if self.state == 'or':
            if self.delivery:
                return Path(__file__).with_name('replay_oregon_snapshot.py')
            return self.checkout / 'tests' / 'oregon_combined_batch_acceptance.py'
        return self.root / 'missouri' / 'verify-native.py'

    def recipe(self, output: Path, *, snapshot: Path | None = None, script: Path | None = None) -> list[str]:
        """Build only the reviewed comparison commands from relocated paths."""
        python = [executable, '-P', '-s', '-B', '-u', str(script or self.entrypoint)]
        saved = str(snapshot or self.saved)
        if self.state in ('ca', 'fl', 'tx'):
            return python + [saved, str(output / 'reference'), '--source', str(self.root / 'neighbors' / 'ready.xlsx')]
        if self.state == 'ks':
            return python + [self.filing, saved, '--slot', str(self.slot), '--overlay', str(self.root / KANSAS_OVERLAY),
                             '--overlay-sha256', REFERENCE_FILES[KANSAS_OVERLAY],
                             '--oracle', str(self.root / 'kansas-oracle' / 'tests')]
        if self.state == 'or':
            if self.delivery:
                return python + [saved, str(self.checkout), str(self.root / 'oregon')]
            return python + [saved, '--reference-root', str(self.root / 'oregon')]
        return python + [saved, self.filing, '--sources', str(self.root / 'missouri')]


def required_reference_files(state: str, filing: str) -> tuple[str, ...]:
    """List the immutable non-Git inputs used on the selected route."""
    if state in ('ca', 'fl', 'tx'):
        return ('neighbors/compare_neighbors.py', 'neighbors/ready.xlsx')
    if state == 'ks':
        return (KANSAS_OVERLAY, 'kansas-oracle/tests/shared_kansas_invested_acceptance.py',
                'kansas-oracle/workbook/retirement-model.xlsm')
    if state == 'or':
        return ('audit/tests/oregon_combined_batch_acceptance.py',)
    profile = 'single' if filing == 'single' else 'zero'
    return ('missouri/verify-native.py', f'missouri/{profile}-source.xlsx', f'missouri/{profile}-aged.xlsx',
            'audit/workbook/build-template.xlsx')


def build_replay(case: str, bundle: Path, references: Path, *, delivery: bool = False) -> Replay:
    """Bind the relocated files to the original published recovery evidence."""
    if case not in CASES:
        raise ReplayFailure('Choose one of the twelve documented recovery cases.')
    source_file, source_sha256 = EVIDENCE_REGISTRY[PUBLISHED]
    payload = (EVIDENCE_DIR / source_file).read_bytes()
    if sha256(payload).hexdigest() != source_sha256:
        raise ReplayFailure('The checked-in recovery evidence differs from its registered fingerprint.')
    evidence = loads(payload)
    archive = next(item for item in evidence['cases'] if item['case'] == case)
    fixture = bundle / case
    files = {bundle / 'candidate.xlsm': evidence['candidate_sha256']}
    original_spec = bundle / 'spec.json'
    if not delivery and original_spec.exists():
        files[original_spec] = archive['spec_sha256']
    files.update({fixture / name: fingerprint for name, fingerprint in archive['artifact_sha256'].items()
                  if not delivery or name in ('input.xlsm', 'reopened.xlsm')})
    state, filing = (part.lower() for part in case_route(case))
    files.update({references / name: REFERENCE_FILES[name] for name in required_reference_files(state, filing)})
    revisions = {references / ref: REVISIONS[ref] for ref in TOOLS[state]}
    return Replay(case, state, filing, archive['slot'], fixture / 'reopened.xlsm', references,
                  files, revisions, archive['independent'], archive['spec_sha256'], delivery)


def portable_paths(plan: Replay, bundle: Path, references: Path) -> dict[str, tuple[Path, str]]:
    """Map only workbook inputs, native saved results and required comparator files."""
    paths = {}
    for path, expected in plan.files.items():
        if path.is_relative_to(bundle) and path.suffix in ('.xlsx', '.xlsm'):
            paths['bundle/' + path.relative_to(bundle).as_posix()] = (path, expected)
        elif path.is_relative_to(references):
            paths['references/' + path.relative_to(references).as_posix()] = (path, expected)
    return paths


def delivery_manifest(plan: Replay, bundle: Path, references: Path) -> bytes:
    """Separate official file hashes, original recipe lineage and portable source snapshots."""
    return canonical({
        'schema': DELIVERY_SCHEMA, 'case': plan.case,
        'published_workbook_sha256': PUBLISHED,
        'release_evidence_sha256': EVIDENCE_REGISTRY[PUBLISHED][1],
        'original_spec_sha256': plan.original_spec_sha256,
        'required_files': {name: expected for name, (_, expected) in portable_paths(plan, bundle, references).items()},
        'sources': {root.name: {'revision': rev, 'index_sha256': SOURCE_PINS[root.name]}
                    for root, rev in plan.references.items()},
    })


def check_delivery(plan: Replay, bundle: Path, references: Path) -> list[str]:
    """Verify a sealed case manifest and its Git-free source snapshots."""
    if bundle.name != 'bundle' or references != bundle.parent / 'references':
        return ['Use the extracted delivery bundle and references directories.']
    manifest = bundle.parent / MANIFEST
    if not manifest.is_file() or manifest.read_bytes() != delivery_manifest(plan, bundle, references):
        return ['The delivery manifest does not match the published fixture and comparator fingerprints.']
    issues = []
    for root, revision in plan.references.items():
        fixtures = frozenset(path.relative_to(root).as_posix() for path in plan.files
                             if path.is_relative_to(root) and path.suffix in ('.xlsm', '.xlsx'))
        issues.extend(snapshot_problems(root, revision, SOURCE_PINS[root.name], fixtures=fixtures))
    return issues


def file_problems(files: dict[Path, str]) -> list[str]:
    """Report missing, unreadable or modified archived files."""
    issues = []
    for path, expected in files.items():
        if not path.is_file():
            issues.append(f'Missing file {path}.')
            continue
        try:
            matches = digest(path) == expected
        except OSError:
            issues.append(f'Could not read {path}.')
        else:
            if not matches:
                issues.append(f'SHA-256 mismatch for {path}.')
    return issues


def reference_problems(references: dict[Path, str]) -> list[str]:
    """Require the recorded Git roots with unmodified Python source directories."""
    issues = []
    for root, expected in references.items():
        git = ['git', '--no-optional-locks', '-C', str(root)]
        try:
            worktree = run(git + ['rev-parse', '--show-toplevel'], text=True, capture_output=True, check=False)
            if worktree.returncode != 0 or Path(worktree.stdout.strip()) != root.resolve():
                issues.append(f'Missing Git checkout at {root}.')
                continue
            revision = run(git + ['rev-parse', 'HEAD'], text=True, capture_output=True, check=False)
            if revision.returncode != 0 or revision.stdout.strip() != expected:
                issues.append(f'Expected revision {expected} at {root}.')
                continue
            status = run(git + ['status', '--porcelain', '--untracked-files=all', '--', 'tools', 'tests'],
                         text=True, capture_output=True, check=False)
            if status.returncode != 0 or status.stdout.strip():
                issues.append(f'The reference tools or tests are modified at {root}.')
                continue
            extras = run(git + ['ls-files', '--others', '-z', '--', 'tools', 'tests'],
                         text=True, capture_output=True, check=False)
        except OSError:
            issues.append('Git is required to verify the reference revision.')
            break
        if extras.returncode != 0:
            issues.append(f'Could not list all reference sources at {root}.')
        else:
            for name in filter(None, extras.stdout.split('\0')):
                path = Path(name)
                if path.parent.name != '__pycache__' or path.suffix != '.pyc':
                    issues.append(f'Unexpected reference file at {root / path}.')
    return issues


def compare_result(replay: Replay, output: str) -> dict[str, object]:
    """Match recomputed comparison output to the original recovery receipt."""
    if replay.state in ('or', 'mo'):
        try:
            result = independent_result(output)
        except ValueError as error:
            raise ReplayFailure(str(error)) from error
    else:
        kansas = replay.state == 'ks'
        match = (KANSAS_COUNTS if kansas else NEIGHBOR_COUNTS).search(output)
        if match is None:
            raise ReplayFailure('The comparator did not report the recorded comparison.')
        result = {'outcomes': OUTCOMES, 'ranked_histories': 3, 'compared_fields': int(match[1]),
                  'ranked_tax_years' if kansas else 'ranked_fields': int(match[2])}
    if result != replay.expected:
        raise ReplayFailure('The financial fields differ from the recorded comparison.')
    return result


def run_replay(replay: Replay) -> dict[str, object]:
    """Execute a known comparator after preflight without changing the archive."""
    import_dirs = tuple(str(replay.checkout / name) for name in ('tools', 'tests'))
    if any(os.pathsep in name for name in import_dirs):
        raise ReplayFailure('A reference import directory contains the Python path separator.')
    with TemporaryDirectory(prefix='six-state-replay-') as directory:
        workspace = Path(directory)
        env = {name: value for name, value in os.environ.items() if not name.startswith('PYTHON')} | {
            'PYTHONPATH': os.pathsep.join(import_dirs),
            'PYTHONSAFEPATH': '1',
            'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONNOUSERSITE': '1',
            'PYTHONPYCACHEPREFIX': str(workspace / 'bytecode'),
        }
        snapshot = workspace / 'reopened.xlsm'
        copyfile(replay.saved, snapshot)
        if digest(snapshot) != replay.files[replay.saved]:
            raise ReplayFailure('The reopened workbook changed after preflight.')
        entrypoint = replay.entrypoint
        if entrypoint in replay.files:
            script = workspace / entrypoint.name
            copyfile(entrypoint, script)
            if digest(script) != replay.files[entrypoint]:
                raise ReplayFailure('The comparator script changed after preflight.')
        else:
            script = entrypoint
        output = run(replay.recipe(workspace, snapshot=snapshot, script=script), cwd=workspace, env=env, text=True,
                     capture_output=True, check=False)
    if output.returncode != 0:
        raise ReplayFailure(f'{replay.case} comparison exited {output.returncode}.\n{output.stderr or output.stdout}')
    return compare_result(replay, output.stdout)


def main(argv: list[str] | None = None) -> int:
    """Verify a relocated archive and optionally repeat its selected comparison."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=CASES)
    parser.add_argument('bundle', type=Path, help='Relocated v1.6.0 recovery evidence bundle.')
    parser.add_argument('references', type=Path, help='Directory of reviewed comparator inputs and source checkouts.')
    parser.add_argument('--delivery', action='store_true', help='Use an extracted archive with sealed source snapshots.')
    parser.add_argument('--compare', action='store_true', help='Repeat the selected independent financial comparison.')
    args = parser.parse_args(argv)
    try:
        bundle, references = args.bundle.resolve(), args.references.resolve()
        replay = build_replay(args.case, bundle, references, delivery=args.delivery)
        origin = check_delivery(replay, bundle, references) if args.delivery else reference_problems(replay.references)
        issues = file_problems(replay.files) + origin
        if replay.state in ('ca', 'fl', 'tx') and not which(os.environ.get('SOFFICE_BIN') or 'soffice'):
            issues.append('LibreOffice Calc is required for the independent CA, FL and TX replay.')
        if issues:
            print(dumps({'status': 'prerequisites-failed', 'case': args.case, 'issues': issues}, indent=2))
            return 1
        result = run_replay(replay) if args.compare else None
    except (ReplayFailure, OSError) as error:
        print(dumps({'status': 'failed', 'case': args.case, 'message': str(error)}))
        return 1
    print(dumps({'status': 'compared' if args.compare else 'prerequisites-verified', 'case': args.case,
                 'original_spec_sha256': replay.original_spec_sha256, 'independent': result}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
