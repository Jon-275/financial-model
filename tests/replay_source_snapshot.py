"""Make and verify a source-only snapshot of a known historical comparator."""

from hashlib import sha256
from io import BytesIO
from json import dumps, loads
from pathlib import Path, PurePosixPath
from subprocess import check_output
from tarfile import open as open_tar


SNAPSHOT_NAME = 'replay-source.json'
SCHEMA = 'ReplaySource/v1'
SOURCE_PINS = {
    'audit': '2255e951aea0347edbbcdc110aeda204c03c9f8945880ca5d76bb5bed9f658fd',
    'kansas-writer': '82c4325545b2f0727c49ddbf087d5fd0c40620ce7587ab5119b9e482edd0e89d',
    'kansas-oracle': '8d283a3e10ec1994f8321acf2109d0fe08a2c693207fb6fb58a8bff420d9d9fe',
    'oregon': 'd7a7d5e88985bb365a05fd23689170a42b493961ba1e0047705c6f607e28c9e8',
}


def canonical(data: object) -> bytes:
    """Encode a stable manifest without timestamps, locale or local paths."""
    return (dumps(data, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


def fingerprint(data: bytes) -> str:
    """Hash an exact archive member."""
    return sha256(data).hexdigest()


def source_name(name: str) -> bool:
    """Admit only the checked-in code and runtime resources of the replay."""
    path = PurePosixPath(name)
    return (str(path) == name and len(path.parts) >= 2 and path.parts[0] in ('tools', 'tests')
            and not any(part.startswith('.') for part in path.parts) and '\\' not in name
            and (path.suffix == '.py' or name == 'tools/requirements.txt'
                 or (name.startswith('tools/vba/') and path.suffix in ('.bas', '.fragment'))))


def source_manifest(revision: str, files: dict[str, bytes]) -> bytes:
    """Record the selected Git revision and the exact bytes made portable."""
    return canonical({'schema': SCHEMA, 'revision': revision,
                      'files': {name: fingerprint(data) for name, data in files.items()}})


def git_snapshot(root: Path, revision: str) -> dict[str, bytes]:
    """Extract only approved tracked runtime source, without Git metadata or local changes."""
    tar = check_output(['git', '-C', str(root), 'archive', '--format=tar', revision, 'tools', 'tests'])
    members = {}
    with open_tar(fileobj=BytesIO(tar), mode='r:') as archive:
        for entry in archive:
            if not source_name(entry.name):
                continue
            if not entry.isfile() or entry.name in members:
                raise ValueError(f'Unexpected source entry {entry.name}.')
            stream = archive.extractfile(entry)
            if stream is None:
                raise ValueError(f'The source entry {entry.name} could not be read.')
            with stream:
                members[entry.name] = stream.read()
    return members


def snapshot_problems(root: Path, revision: str, expected_digest: str,
                      *, fixtures: frozenset[str] = frozenset()) -> list[str]:
    """Verify an unpacked source tree from a trusted manifest fingerprint."""
    try:
        manifest = (root / SNAPSHOT_NAME).read_bytes()
        if fingerprint(manifest) != expected_digest:
            return [f'Comparator snapshot fingerprint mismatch at {root}.']
        index = loads(manifest)
        if index['schema'] != SCHEMA or index['revision'] != revision:
            return [f'Comparator snapshot revision mismatch at {root}.']
        files = index['files']
        actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() or p.is_symlink()}
        if actual != {*files, SNAPSHOT_NAME, *fixtures} or any(not source_name(name) for name in files):
            return [f'Comparator snapshot roster mismatch at {root}.']
        for name, expected in files.items():
            path = root / name
            if path.is_symlink() or fingerprint(path.read_bytes()) != expected:
                return [f'Comparator source SHA-256 mismatch for {path}.']
    except (OSError, KeyError, TypeError, ValueError):
        return [f'Missing or invalid comparator snapshot at {root}.']
    return []
