"""Report GitHub runner usage and verify a release qualification receipt."""

from argparse import ArgumentParser
from collections.abc import Iterable, Mapping
from datetime import datetime
import json
from pathlib import Path
import re
from subprocess import CalledProcessError, check_output
from tempfile import TemporaryDirectory
from typing import Any

from build_site import DOWNLOAD_SOURCES, ROOT, read_manifest, verify_digest


REPOSITORY = 'Jon-275/financial-model'
WORKFLOW = '.github/workflows/workbook-checks.yml'
API_PATH = f'repos/{REPOSITORY}/actions/runs'


def elapsed_seconds(jobs: Iterable[Mapping[str, Any]], attempt: int) -> float:
    """Sum actual runner time for jobs belonging to a single attempt."""
    seconds = 0.0
    seen: set[int] = set()
    for job in jobs:
        if (job['run_attempt'] != attempt or job['id'] in seen
                or job['status'] != 'completed' or job['conclusion'] == 'skipped'
                or not job.get('runner_id')
                or not job['started_at'] or not job['completed_at']):
            continue
        seen.add(job['id'])
        start = datetime.fromisoformat(job['started_at'])
        end = datetime.fromisoformat(job['completed_at'])
        seconds += (end - start).total_seconds()
    return seconds


def release_run_identity(run: Mapping[str, Any]) -> dict[str, Any]:
    """Return the expected receipt metadata for a successful protected release run."""
    if (run.get('path') != WORKFLOW or run.get('event') != 'workflow_dispatch'
            or run.get('head_branch') != 'main' or run.get('status') != 'completed'
            or run.get('conclusion') != 'success'):
        raise ValueError('The selected run did not complete release qualification on main.')
    return {
        'run': run['id'], 'attempt': run['run_attempt'], 'event': 'workflow_dispatch', 'route': 'full',
        'ref': 'refs/heads/main', 'workflow_commit': run['head_sha'],
    }


def verify_receipt(
    run: Mapping[str, Any], receipt: Mapping[str, Any], source: str, tree: str, downloads: Mapping[str, str],
) -> None:
    """Require the successful protected run for the exact reviewed source and files."""
    expected = {**release_run_identity(run), 'tested_sha': source, 'tree': tree, 'downloads': downloads}
    for name, value in expected.items():
        if receipt.get(name) != value:
            raise ValueError(f'Release qualification does not match the reviewed {name}.')


def github_json(path: str, *options: str) -> Any:
    """Read GitHub's response through the authenticated GitHub CLI."""
    return json.loads(check_output(('gh', 'api', path, *options)))


def require_workflow_provenance(sha: str) -> None:
    """Verify the dispatch workflow commit is reachable from GitHub's protected main."""
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('GitHub did not report an exact release workflow commit.')
    base = f'repos/{REPOSITORY}'
    main_sha = github_json(f'{base}/git/ref/heads/main')['object']['sha']
    comparison = github_json(f'{base}/compare/{sha}...{main_sha}')
    if comparison['status'] not in ('ahead', 'identical') or comparison['merge_base_commit']['sha'] != sha:
        raise ValueError('The release workflow commit is outside protected main.')


def report_timing(run_id: int, attempts: int) -> None:
    """Report runner time separately for each attempt, including failed attempts."""
    total = 0.0
    for attempt in range(1, attempts + 1):
        pages = github_json(f'{API_PATH}/{run_id}/attempts/{attempt}/jobs?per_page=100', '--paginate', '--slurp')
        seconds = elapsed_seconds((job for page in pages for job in page['jobs']), attempt)
        print(f'Attempt {attempt} used {seconds / 60:.2f} runner-minutes')
        total += seconds
    print(f'Total runner-minutes across {attempts} attempt(s): {total / 60:.2f}')


def check_release(run: Mapping[str, Any], manifest_path: Path) -> None:
    """Check that GitHub qualified the source and downloads in the local release manifest."""
    identity = release_run_identity(run)
    require_workflow_provenance(identity['workflow_commit'])
    jobs = github_json(f'{API_PATH}/{identity["run"]}/attempts/{identity["attempt"]}/jobs?per_page=100')['jobs']
    if not any(job['name'] == 'Release workbook qualification' and job['conclusion'] == 'success'
               and job['run_attempt'] == identity['attempt'] for job in jobs):
        raise ValueError('The release qualification job did not pass on the selected attempt.')
    manifest = manifest_path.read_bytes()
    version, _, downloads, _ = read_manifest(manifest)
    source = json.loads(manifest)['source_commit']
    tree = check_output(('git', 'rev-parse', f'{source}^{{tree}}'), cwd=ROOT, text=True).strip()
    for name, digest in downloads.items():
        verify_digest(ROOT / DOWNLOAD_SOURCES[name], digest)
    with TemporaryDirectory() as directory:
        name = f'workbook-release-qualification-{identity["attempt"]}'
        check_output(('gh', 'run', 'download', str(run['id']), '--repo', REPOSITORY,
                      '--name', name, '--dir', directory))
        receipt = json.loads((Path(directory) / 'qualification.json').read_bytes())
    if not isinstance(receipt, dict):
        raise ValueError('The selected run did not produce a release receipt object.')
    verify_receipt(run, receipt, source, tree, downloads)
    print(f'{version} matches qualified commit {source} and tree {tree}')


def main() -> None:
    """Report an Actions run or verify it against a reviewed release."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('run', type=int, help='GitHub Actions run ID')
    parser.add_argument('--release', action='store_true', help='verify the release match before printing timing')
    parser.add_argument('--manifest', type=Path, default=ROOT / 'site/release-manifest.json')
    arguments = parser.parse_args()
    try:
        run = github_json(f'{API_PATH}/{arguments.run}')
        if arguments.release:
            check_release(run, arguments.manifest)
        elif run['status'] != 'completed':
            raise ValueError('Wait for the Actions run to complete before recording runner time.')
        report_timing(arguments.run, run['run_attempt'])
    except (CalledProcessError, OSError, ValueError, KeyError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
