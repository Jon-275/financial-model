"""Export one verified fictional recovery case without workstation or Git metadata."""

from argparse import ArgumentParser
from errno import EEXIST
from hashlib import file_digest
from gzip import GzipFile
from io import BytesIO
from os import link
from pathlib import Path, PurePosixPath
import re
from subprocess import CalledProcessError
from tarfile import TarInfo, open as open_tar
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from xml.etree import ElementTree as XML
from zipfile import BadZipFile, ZipFile

from replay_six_state_archive import (
    CASES, MANIFEST, Replay, build_replay, delivery_manifest, file_problems, portable_paths, reference_problems,
)
from replay_source_snapshot import SOURCE_PINS, SNAPSHOT_NAME, fingerprint, git_snapshot, source_manifest
from workbook_privacy import DISCARDED_PARTS, _EMAIL, _PRIVATE_TEXT


LOCAL_PATHS = (b'/users/', b'/home/', b'/private/var/folders/', b'\\users\\', b'file://')
SOURCE_WORKSTATION = re.compile(
    rb'/users/[a-z0-9_.-]+/|/home/[a-z0-9_.-]+/|/private/var/folders/[a-z0-9]+/|[a-z]:\\users\\[a-z0-9_.-]+\\',
    re.I,
)
NATIVE_APP = {
    'Application': {'Microsoft Excel', 'Microsoft Macintosh Excel'}, 'DocSecurity': {'0'},
    'ScaleCrop': {'false'}, 'LinksUpToDate': {'false'}, 'SharedDoc': {'false'}, 'HyperlinksChanged': {'false'},
}


class ArchiveFailure(ValueError):
    """A missing input, unexpected archive entry or privacy finding."""


def property_name(node: XML.Element) -> str:
    """Read the local name independently of namespace prefix."""
    return node.tag.rsplit('}', 1)[-1]


def check_properties(archive: ZipFile) -> None:
    """Allow native Excel's basic save markers while excluding personal properties."""
    if 'docProps/core.xml' in archive.namelist():
        for node in XML.fromstring(archive.read('docProps/core.xml')):
            if (property_name(node) != 'modified' or len(node)
                    or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z', node.text or '')):
                raise ArchiveFailure('Workbook contains a personal or unexpected core property.')
    if 'docProps/app.xml' in archive.namelist():
        for node in XML.fromstring(archive.read('docProps/app.xml')):
            name = property_name(node)
            if name in ('HeadingPairs', 'TitlesOfParts'):
                continue
            valid_version = name == 'AppVersion' and re.fullmatch(r'\d{1,3}\.\d{1,8}', node.text or '')
            if len(node) or not (valid_version or node.text in NATIVE_APP.get(name, ())):
                raise ArchiveFailure('Workbook contains a personal or unexpected extended property.')


def audit_archive_workbook(path: Path | BytesIO) -> None:
    """Apply the extra privacy gate to already fingerprinted fictional workbook bytes."""
    with ZipFile(path) as archive:
        names = archive.namelist()
        if 'xl/workbook.xml' not in names or len(names) != len(set(names)):
            raise ArchiveFailure('Expected one Excel package with unique parts.')
        if any(name in (DISCARDED_PARTS - {'xl/calcChain.xml'}) or name.startswith((
                'xl/externalLinks/', 'xl/embeddings/', 'xl/pivotCache/', 'customXml/',
                'xl/persons/', 'xl/threadedComments/', 'xl/comments', 'docMetadata/'))
                or name == 'xl/connections.xml' for name in names):
            raise ArchiveFailure('Workbook contains private metadata or a linked data source.')
        check_properties(archive)
        for name in names:
            if not name.endswith(('.xml', '.rels', '.bin')):
                continue
            data = archive.read(name)
            text = data.lower()
            if name.endswith('.bin'):
                text = text.replace(b'\x00', b'')
            if any(marker in text for marker in LOCAL_PATHS):
                raise ArchiveFailure(f'Workbook contains a local machine path in {name}.')
            if name.endswith(('.xml', '.rels')):
                if any(marker in text for marker in _PRIVATE_TEXT) or (b'@' in data and _EMAIL.search(data)):
                    raise ArchiveFailure(f'Workbook contains private text in {name}.')
                if name.endswith('.rels'):
                    for relationship in XML.fromstring(data):
                        if relationship.get('TargetMode', '').lower() == 'external':
                            target = urlsplit(relationship.get('Target', ''))
                            if target.scheme != 'https' or not target.hostname or target.username is not None:
                                raise ArchiveFailure(f'Workbook contains a private or unexpected link in {name}.')


def check_name(name: str) -> None:
    """Refuse absolute, non-canonical and private names before writing a tar header."""
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or str(path) != name or '\\' in name
            or any(part.startswith('.') for part in path.parts) or path.name == 'spec.json'
            or (name != MANIFEST and path.parts[0] not in ('bundle', 'references'))):
        raise ArchiveFailure(f'Unexpected archive member {name!r}.')


def write_archive(destination: Path, members: dict[str, bytes]) -> None:
    """Atomically produce a deterministic regular-file-only gzip tar."""
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(EEXIST, 'An archive already exists', destination)
    for name in members:
        check_name(name)
    with TemporaryDirectory(dir=destination.parent) as temporary:
        stage = Path(temporary) / 'archive'
        with stage.open('wb') as bytes_out, GzipFile(filename='', fileobj=bytes_out, mode='wb', mtime=0) as compressed:
            with open_tar(fileobj=compressed, mode='w|') as archive:
                for name, content in sorted(members.items()):
                    entry = TarInfo(name)
                    entry.size = len(content)
                    entry.mode = 0o644
                    archive.addfile(entry, BytesIO(content))
        link(stage, destination)


def collect_delivery(plan: Replay, bundle: Path, references: Path) -> dict[str, bytes]:
    """Collect only the verified case payload and checked comparator source trees."""
    issues = file_problems(plan.files) + reference_problems(plan.references)
    if issues:
        raise ArchiveFailure('\n'.join(issues))
    output = {MANIFEST: delivery_manifest(plan, bundle, references)}
    for name, (path, expected) in portable_paths(plan, bundle, references).items():
        payload = path.read_bytes()
        if fingerprint(payload) != expected:
            raise ArchiveFailure(f'Archive input changed during collection: {name}.')
        if path.suffix in ('.xlsm', '.xlsx'):
            audit_archive_workbook(BytesIO(payload))
        elif SOURCE_WORKSTATION.search(payload):
            raise ArchiveFailure(f'The comparator contains a local machine path in {name}.')
        output[name] = payload
    for root, revision in plan.references.items():
        prefix = f'references/{root.name}/'
        files = git_snapshot(root, revision)
        index = source_manifest(revision, files)
        if fingerprint(index) != SOURCE_PINS[root.name]:
            raise ArchiveFailure(f'The Git source snapshot differs from the reviewed index for {root.name}.')
        for name, payload in files.items():
            if SOURCE_WORKSTATION.search(payload):
                raise ArchiveFailure(f'The comparator contains a local machine path in {prefix}{name}.')
            if prefix + name in output and output[prefix + name] != payload:
                raise ArchiveFailure(f'Conflicting bytes for {prefix}{name}.')
            output[prefix + name] = payload
        output[prefix + SNAPSHOT_NAME] = index
    return output


def main() -> None:
    """Export one historical recovery case to a new local archive."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=CASES)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('references', type=Path)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    bundle, references = args.bundle.resolve(), args.references.resolve()
    try:
        plan = build_replay(args.case, bundle, references)
        write_archive(args.archive, collect_delivery(plan, bundle, references))
        with args.archive.open('rb') as stream:
            print(f"{file_digest(stream, 'sha256').hexdigest()}  {args.archive}")
    except (BadZipFile, CalledProcessError, OSError, ValueError, XML.ParseError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
