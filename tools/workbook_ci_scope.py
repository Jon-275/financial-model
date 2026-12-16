"""Identify workbook CI candidates and route changes approved on their base."""

from argparse import ArgumentParser
from collections.abc import Mapping
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from subprocess import PIPE, CalledProcessError, run
from typing import Literal


Route = Literal['docs', 'matrix-tools', 'full']
GUIDES = frozenset({
    b'README.md', b'tests/README.md', b'docs/README.md', b'docs/annual-tax-review.md',
    b'docs/getting-started.md', b'docs/glossary.md', b'docs/input-reference.md',
    b'docs/investing-early.md', b'docs/macro-runner.md', b'docs/model-guide.md',
    b'docs/model-methods.md', b'docs/portfolio-management.md', b'docs/publishing.md',
    b'docs/risk-analysis.md', b'docs/workbook-schedules.md',
})
# Markdown directly inside these folders changes no workbook, test, site or published file:
# development notes, decision records and changelog fragments. Release notes, the example PDF
# in docs/examples/, images, JSON evidence and CHANGELOG.md stay outside the docs route.
# tests/test_docs_and_glossary.py reads every page in the two docs folders; no documentation
# test reads changelog fragments, which `devloop changelog check` validates.
NOTE_FOLDERS = (b'docs/development', b'docs/decisions', b'changes')
_NOTE = re.compile(rb'(?:' + rb'|'.join(map(re.escape, NOTE_FOLDERS)) + rb')/[a-z0-9][a-z0-9._-]*\.md')
# Law fixtures in tests/reference/law.json cite these notes by line number, and
# test_reference_tables reads the cited lines. That test runs in the workbook jobs, so a
# change to either note stays off the docs route. A test checks this list against law.json.
LAW_CITED_NOTES = frozenset({
    b'docs/development/filing-policy-evidence.md',
    b'docs/development/shared-traditional-owner-draws-design.md',
})
_SHA = re.compile('[0-9a-f]{40}')
_DELTA = re.compile(rb':(000000|100644) 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) ([AM])')
_ZERO_SHA = b'0' * 40
_NON_TEXT = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_MAX_DOC_BYTES = 2 * 1024 * 1024
_APPROVAL = 'docs/development/workbook-ci-matrix-tools-design.md'
_WORKFLOW = '.github/workflows/workbook-checks.yml'
_CLASSIFIER = 'tools/workbook_ci_scope.py'
# The one-time approvals for PR #382 also listed the changelog fragments that
# change added; the v1.7.0 release consumed and deleted them, so they are not
# named here. Those approvals are spent: their recorded old hashes no longer
# match main, so neither route can be selected again and the full suite runs.
_MIGRATION_FILES = frozenset({
    _WORKFLOW, _CLASSIFIER, 'tests/test_workbook_ci_scope.py',
})
_MATRIX_FILES = frozenset({
    'tests/six_state_release_matrix.py', 'tests/test_risk_shared_state_matrix_inputs.py',
})
_APPROVAL_BLOCK = re.compile(rb'(?m)^<!-- workbook-gate-approval\n([\s\S]+?)\n-->$')


def git_output(*args: str) -> bytes:
    """Read Git's complete output for the local event checkout."""
    return run(('git', *args), check=True, stdout=PIPE, stderr=PIPE).stdout


def regular_file_changes(output: bytes) -> dict[bytes, tuple[bytes, bytes, bytes]] | None:
    """Parse the complete diff, admitting only distinct regular additions and edits."""
    records = output.split(b'\0')
    if len(records) < 3 or len(records) % 2 != 1 or records[-1]:
        return None

    changes = {}
    for header, path in zip(records[:-1:2], records[1:-1:2], strict=True):
        delta = _DELTA.fullmatch(header)
        if delta is None or path in changes:
            return None
        old_mode, old, new, status = delta.groups()
        if new == _ZERO_SHA or old == new:
            return None
        if status == b'A' and (old_mode != b'000000' or old != _ZERO_SHA):
            return None
        if status == b'M' and (old_mode != b'100644' or old == _ZERO_SHA):
            return None
        changes[path] = old, new, status
    return changes


def markdown_blob_ids(output: bytes) -> tuple[str, ...] | None:
    """Return exact blob IDs from distinct regular Markdown changes."""
    changes = regular_file_changes(output)
    if changes is None or any(path in LAW_CITED_NOTES or path not in GUIDES and not _NOTE.fullmatch(path)
                              for path in changes):
        return None
    return tuple(dict.fromkeys(
        object_id.decode('ascii') for old, new, _ in changes.values()
        for object_id in (old, new) if object_id != _ZERO_SHA
    ))


def utf8_blob(object_id: str) -> bool:
    """Prove that a bounded Git blob is readable text, regardless of its name."""
    size = int(git_output('cat-file', '-s', object_id))
    if not 0 <= size <= _MAX_DOC_BYTES:
        return False
    body = git_output('cat-file', 'blob', object_id)
    if len(body) != size or _NON_TEXT.search(body):
        return False
    body.decode('utf-8')
    return True


def route(environment: Mapping[str, str]) -> Route:
    """Return the full suite unless the event and exact Git diff prove scope."""
    if environment.get('GITHUB_EVENT_NAME') != 'pull_request':
        return 'full'
    try:
        merge, base, _ = pr_checkout(environment)
        delta = pull_request_delta(base, merge)
        ids = markdown_blob_ids(delta)
        if ids and all(utf8_blob(object_id) for object_id in ids):
            return 'docs'
        if approved_files(delta, _MATRIX_FILES, base, 'matrix'):
            return 'matrix-tools'
    except (KeyError, OSError, TypeError, ValueError, CalledProcessError):
        return 'full'
    return 'full'


def pull_request_delta(base: str, merge: str) -> bytes:
    """Return the exact tree diff without rename inference or external helpers."""
    return git_output('diff', '--raw', '-z', '--abbrev=40', '--no-renames', '--no-ext-diff',
                      '--ignore-submodules=none', base, merge, '--')


def approval(base: str) -> dict:
    """Read migration and matrix approvals from the independently protected base."""
    document = git_output('show', f'{base}:{_APPROVAL}')
    blocks = _APPROVAL_BLOCK.findall(document)
    if len(blocks) != 1:
        raise ValueError('Require one reviewed workbook gate approval on the base.')
    result = json.loads(blocks[0])
    if not isinstance(result, dict) or result.keys() != {'old', 'migration', 'matrix'}:
        raise ValueError('The protected workbook gate approval has unexpected fields.')
    return result


def approved_files(delta: bytes, paths: frozenset[str], base: str, section: str) -> bool:
    """Require all and only the registered actions and byte hashes."""
    changes = regular_file_changes(delta)
    if changes is None or changes.keys() != {path.encode('ascii') for path in paths}:
        return False
    expected = approval(base)[section]
    if not isinstance(expected, dict) or expected.keys() != paths:
        return False
    for path, (old, new, status) in changes.items():
        record = expected[path.decode('ascii')]
        object_id = new.decode('ascii')
        old_hash = sha256(git_output('cat-file', 'blob', old.decode('ascii'))).hexdigest() if old != _ZERO_SHA else None
        if (not isinstance(record, dict) or record.keys() != {'status', 'old_sha256', 'sha256'}
                or record['status'] != status.decode('ascii') or not utf8_blob(object_id)
                or record['old_sha256'] != old_hash
                or record['sha256'] != sha256(git_output('cat-file', 'blob', object_id)).hexdigest()):
            return False
    return True


def full_jobs(workflow: bytes) -> bytes:
    """Get the unchanged span between the independent scope and aggregate jobs."""
    _, start, jobs = workflow.partition(b'\n  structure_and_reports:\n')
    definitions, end, _ = jobs.partition(b'\n  workbook:\n')
    if not start or not end:
        raise ValueError('Could not identify the existing full workbook jobs.')
    return definitions


def verify_migration(environment: Mapping[str, str]) -> None:
    """Verify the one-time migration before the hosted check can select it."""
    if environment.get('GITHUB_EVENT_NAME') != 'pull_request':
        raise ValueError('Workbook gate migration requires a verified pull request.')
    merge, base, _ = pr_checkout(environment)
    old = approval(base)['old']
    old_workflow = git_output('show', f'{base}:{_WORKFLOW}')
    old_classifier = git_output('show', f'{base}:{_CLASSIFIER}')
    if old != {_WORKFLOW: sha256(old_workflow).hexdigest(), _CLASSIFIER: sha256(old_classifier).hexdigest()}:
        raise ValueError('The protected workflow gate has moved beyond this migration.')
    if not approved_files(pull_request_delta(base, merge), _MIGRATION_FILES, base, 'migration'):
        raise ValueError('The workbook gate migration differs from the protected approval.')
    new_workflow = git_output('show', f'{merge}:{_WORKFLOW}')
    if full_jobs(old_workflow) != full_jobs(new_workflow):
        raise ValueError('The workbook gate migration changed full-suite jobs.')


def pr_checkout(environment: Mapping[str, str]) -> tuple[str, str, str]:
    """Require the GitHub merge ref and its exact ordered base and head."""
    error = 'The checkout does not match the GitHub pull request test merge.'
    try:
        event = json.loads(Path(environment['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
        number = event['number']
        base = event['pull_request']['base']['sha']
        head = event['pull_request']['head']['sha']
        merge = environment['GITHUB_SHA']
    except (KeyError, OSError, TypeError, ValueError) as invalid:
        raise ValueError(error) from invalid
    if (type(number) is not int or number < 1
            or environment.get('GITHUB_REF') != f'refs/pull/{number}/merge'
            or not all(isinstance(sha, str) and _SHA.fullmatch(sha) for sha in (merge, base, head))):
        raise ValueError(error)
    identities = git_output('show', '-s', '--format=%H %P', 'HEAD').decode('ascii').split()
    if identities != [merge, base, head]:
        raise ValueError(error)
    return merge, base, head


def release_checkout(environment: Mapping[str, str]) -> str:
    """Require a commit on protected main at the time of dispatch."""
    source = environment.get('WORKBOOK_RELEASE_SOURCE', '')
    dispatch = environment.get('GITHUB_SHA', '')
    if (environment.get('GITHUB_REF') != 'refs/heads/main'
            or not _SHA.fullmatch(source) or not _SHA.fullmatch(dispatch)):
        raise ValueError('Dispatch from protected main with a full release source SHA.')
    checked_out = git_output('rev-parse', 'HEAD').decode('ascii').strip()
    if checked_out != dispatch:
        raise ValueError('The checkout does not match the protected main dispatch commit.')
    try:
        resolved = git_output('rev-parse', '--verify', f'{source}^{{commit}}').decode('ascii').strip()
        if resolved != source:
            raise ValueError('The release source must identify a commit.')
        git_output('merge-base', '--is-ancestor', source, dispatch)
    except CalledProcessError as error:
        raise ValueError('The release source must be an ancestor of the dispatch commit.') from error
    return source


def release_candidate(environment: Mapping[str, str]) -> dict[str, str]:
    """Return immutable release checkout evidence or fail before the full jobs."""
    if environment.get('GITHUB_EVENT_NAME') != 'workflow_dispatch':
        raise ValueError('An unsupported workbook event was received for release qualification.')
    tested = release_checkout(environment)
    tree = git_output('show', '-s', '--format=%T', tested).decode('ascii').strip()
    if not _SHA.fullmatch(tree):
        raise ValueError('Could not identify the tested Git tree.')
    return {'tested_sha': tested, 'tree': tree}


def main() -> None:
    """Publish a verified checkout or classify the routes for that event."""
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--release-source', action='store_true')
    mode.add_argument('--verify-migration', action='store_true')
    arguments = parser.parse_args()
    try:
        if arguments.verify_migration:
            verify_migration(os.environ)
            values = {'route': 'gate-migration'}
        else:
            values = release_candidate(os.environ) if arguments.release_source else {'route': route(os.environ)}
        if arguments.release_source:
            # Only the protected release workflow needs the site's artifact inventory.
            from build_site import DOWNLOAD_SOURCES

            values['downloads'] = json.dumps({
                name: sha256(git_output('show', f'{values["tested_sha"]}:{path}')).hexdigest()
                for name, path in DOWNLOAD_SOURCES.items()
            }, separators=(',', ':'))
    except (ValueError, CalledProcessError) as error:
        parser.exit(1, f'{error}\n')
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        for name, value in values.items():
            print(f'{name}={value}', file=output)
            print(f'{name}={value}')


if __name__ == '__main__':
    main()
