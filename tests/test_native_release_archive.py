"""Check deterministic delivery, exact bytes and privacy refusal."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
from tarfile import open as open_tar

from export_release_archive import ArchiveFailure, audit_archive_workbook, write_archive
from replay_six_state_archive import MANIFEST, build_replay, check_delivery, delivery_manifest
from replay_source_snapshot import SNAPSHOT_NAME, canonical, fingerprint, snapshot_problems


class ReleaseArchiveTests(TestCase):
    """Keep personal data, local commands and ambiguous snapshots out of delivery."""

    def test_deterministic_archive_keeps_only_declared_relative_files(self) -> None:
        """Ignore input timestamps and store no local names, UID or Git metadata."""
        with TemporaryDirectory(prefix='working folder ') as folder:
            root = Path(folder)
            first, second = root / 'first.tar.gz', root / 'second.tar.gz'
            members = {'manifest.json': b'{}\n', 'bundle/tx-single/input.xlsm': b'fictional fixture'}
            write_archive(first, members)
            write_archive(second, dict(reversed(tuple(members.items()))))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with open_tar(first) as archive:
                self.assertEqual(archive.getnames(), sorted(members))
                self.assertTrue(all(member.uid == member.gid == member.mtime == 0 for member in archive))
            with self.assertRaises(FileExistsError):
                write_archive(first, members)
            for unsafe in ('/outside', '../traversal.py', 'references/audit/.git/config',
                           'bundle/spec.json', 'bundle/Windows\\bad.bin'):
                with self.subTest(unsafe=unsafe), self.assertRaisesRegex(ArchiveFailure, 'archive member'):
                    write_archive(root / 'bad.tar.gz', {unsafe: b'excluded'})
            self.assertFalse((root / 'bad.tar.gz').exists())

    def test_snapshot_refuses_mutation_extra_code_and_wrong_pin(self) -> None:
        """Accept only the complete, trusted source index and exact local files."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'tools' / 'fixture.py'
            source.parent.mkdir()
            payload = b'answer = 42\n'
            source.write_bytes(payload)
            manifest = canonical({'schema': 'ReplaySource/v1', 'revision': 'a' * 40,
                                  'files': {'tools/fixture.py': fingerprint(payload)}})
            (root / SNAPSHOT_NAME).write_bytes(manifest)
            expected = fingerprint(manifest)
            self.assertEqual(snapshot_problems(root, 'a' * 40, expected), [])
            self.assertRegex(snapshot_problems(root, 'a' * 40, '0' * 64)[0], 'fingerprint')
            (root / 'tools' / 'untracked.py').write_bytes(b'other = 1')
            self.assertRegex(snapshot_problems(root, 'a' * 40, expected)[0], 'roster')
            (root / 'tools' / 'untracked.py').unlink()
            (root / 'workbook').mkdir()
            required = root / 'workbook' / 'fictional.xlsx'
            required.write_bytes(b'fixture pinned independently of the source index')
            self.assertRegex(snapshot_problems(root, 'a' * 40, expected)[0], 'roster')
            self.assertEqual(snapshot_problems(root, 'a' * 40, expected,
                                               fixtures=frozenset({'workbook/fictional.xlsx'})), [])
            required.unlink()
            source.write_bytes(b'answer = 10\n')
            self.assertRegex(snapshot_problems(root, 'a' * 40, expected)[0], 'SHA-256')

    def test_delivery_manifest_is_portable_and_uses_only_required_workbooks(self) -> None:
        """Keep the original receipt digest without distributing its local commands or transcripts."""
        case = 'or-joint'
        first = Path('/relocated one/')
        second = Path('/relocated two/')
        a = build_replay(case, first / 'bundle', first / 'references')
        b = build_replay(case, second / 'bundle', second / 'references', delivery=True)
        original = delivery_manifest(a, first / 'bundle', first / 'references')
        self.assertEqual(original, delivery_manifest(b, second / 'bundle', second / 'references'))
        self.assertIn(b'bundle/or-joint/input.xlsm', original)
        self.assertIn(b'bundle/or-joint/reopened.xlsm', original)
        for forbidden in (b'financial-audit.txt', b'before.txt', b'native.json', b'relocated'):
            self.assertNotIn(forbidden, original)
        self.assertIn('replay_oregon_snapshot.py', ' '.join(b.recipe(second)))
        for case, fixture in (('ks-joint', b'kansas-oracle/workbook/retirement-model.xlsm'),
                              ('mo-single', b'audit/workbook/build-template.xlsx')):
            scenario = build_replay(case, second / 'bundle', second / 'references', delivery=True)
            self.assertIn(fixture, delivery_manifest(scenario, second / 'bundle', second / 'references'))

    def test_delivery_manifest_is_checked_against_the_registered_route(self) -> None:
        """An edited manifest cannot change expected fixture data or source identity."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            bundle, references = root / 'bundle', root / 'references'
            plan = build_replay('tx-single', bundle, references, delivery=True)
            index = root / MANIFEST
            index.write_bytes(delivery_manifest(plan, bundle, references).replace(b'tx-single', b'tx-joint'))
            self.assertRegex(check_delivery(plan, bundle, references)[0], 'manifest')
            index.write_bytes(delivery_manifest(plan, bundle, references))
            self.assertRegex(check_delivery(plan, bundle, references)[0], 'comparator snapshot')

    def test_archive_privacy_allows_native_markers_but_blocks_personal_data(self) -> None:
        """Accept ordinary Excel save fields and detect identity, links and private strings."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            p = root / 'fictional.xlsm'
            for layer, invalid in (
                ('', False),
                ('<dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">Example Name</dc:creator>', True),
            ):
                with ZipFile(p, 'w') as book:
                    book.writestr('xl/workbook.xml', '<workbook/>')
                    book.writestr('docProps/core.xml', '<core xmlns:d="http://purl.org/dc/terms/">'
                                  f'<d:modified>2026-12-03T18:00:00Z</d:modified>{layer}</core>')
                    book.writestr('docProps/app.xml', '<Properties><Application>Microsoft Excel</Application>'
                                  '<AppVersion>16.0300</AppVersion></Properties>')
                if invalid:
                    with self.assertRaises(ArchiveFailure):
                        audit_archive_workbook(p)
                else:
                    audit_archive_workbook(p)
            for member, content in (
                ('xl/externalLinks/externalLink1.xml', '<externalLink/>'),
                ('xl/worksheets/sheet1.xml', '<text>/Users/example/Documents/private.xlsm</text>'),
                ('xl/_rels/workbook.xml.rels', '<Relationships><Relationship TargetMode="External" '
                                             'Target="file:///private/personal.xlsx"/></Relationships>'),
            ):
                with self.subTest(member=member), ZipFile(p, 'w') as book:
                    book.writestr('xl/workbook.xml', '<workbook/>')
                    book.writestr(member, content)
                with self.assertRaises(ArchiveFailure):
                    audit_archive_workbook(p)
