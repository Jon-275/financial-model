"""Select documentation checks only for a verified Markdown PR merge tree."""

from collections.abc import Mapping
import json
import os
from pathlib import Path
import re
from subprocess import PIPE, CalledProcessError, run
from typing import Literal


Route = Literal['docs', 'full']
GUIDES = frozenset({
    b'README.md', b'tests/README.md', b'docs/README.md', b'docs/annual-tax-review.md',
    b'docs/getting-started.md', b'docs/glossary.md', b'docs/input-reference.md',
    b'docs/investing-early.md', b'docs/macro-runner.md', b'docs/model-guide.md',
    b'docs/model-methods.md', b'docs/portfolio-management.md', b'docs/publishing.md',
    b'docs/risk-analysis.md', b'docs/workbook-schedules.md',
})
_DEVELOPMENT_NOTE = re.compile(rb'docs/development/[a-z0-9][a-z0-9._-]*\.md')
_SHA = re.compile('[0-9a-f]{40}')
_DELTA = re.compile(rb':(000000|100644) 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) ([AM])')
_ZERO_SHA = b'0' * 40
_NON_TEXT = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_MAX_DOC_BYTES = 2 * 1024 * 1024


def git_output(*args: str) -> bytes:
    """Read Git's complete output for the local event checkout."""
    return run(('git', *args), check=True, stdout=PIPE, stderr=PIPE).stdout


def markdown_blob_ids(output: bytes) -> tuple[str, ...] | None:
    """Return exact blob IDs from distinct regular Markdown changes."""
    records = output.split(b'\0')
    if len(records) < 3 or len(records) % 2 != 1 or records[-1]:
        return None

    seen: set[bytes] = set()
    ids: dict[bytes, None] = {}
    for header, path in zip(records[:-1:2], records[1:-1:2], strict=True):
        delta = _DELTA.fullmatch(header)
        if delta is None or path in seen or (path not in GUIDES and not _DEVELOPMENT_NOTE.fullmatch(path)):
            return None
        old_mode, old, new, status = delta.groups()
        if new == _ZERO_SHA or old == new:
            return None
        if status == b'A' and (old_mode != b'000000' or old != _ZERO_SHA):
            return None
        if status == b'M' and (old_mode != b'100644' or old == _ZERO_SHA):
            return None
        seen.add(path)
        if old != _ZERO_SHA:
            ids[old] = None
        ids[new] = None
    return tuple(object_id.decode('ascii') for object_id in ids)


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
        event = json.loads(Path(environment['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
        number = event['number']
        base = event['pull_request']['base']['sha']
        head = event['pull_request']['head']['sha']
        merge = environment['GITHUB_SHA']
        if (type(number) is not int or number < 1
                or environment.get('GITHUB_REF') != f'refs/pull/{number}/merge'
                or not all(isinstance(sha, str) and _SHA.fullmatch(sha) for sha in (merge, base, head))):
            return 'full'
        identities = git_output('show', '-s', '--format=%H %P', 'HEAD').decode('ascii').split()
        if identities != [merge, base, head]:
            return 'full'
        changes = git_output('diff', '--raw', '-z', '--abbrev=40', '--no-renames',
                             '--no-ext-diff', '--ignore-submodules=none', base, merge, '--')
        ids = markdown_blob_ids(changes)
        return 'docs' if ids and all(utf8_blob(object_id) for object_id in ids) else 'full'
    except (KeyError, OSError, TypeError, ValueError, CalledProcessError):
        return 'full'


def main() -> None:
    """Publish the route as an Actions step output."""
    selected = route(os.environ)
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        output.write(f'route={selected}\n')
    print(f'Workbook check route: {selected}')


if __name__ == '__main__':
    main()
