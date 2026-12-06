"""Protect the full workbook suite when a PR cannot prove a docs-only diff."""

from collections.abc import Mapping
import json
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_docs_and_glossary import ALL_DOCS
from workbook_ci_scope import markdown_blob_ids, release_candidate, route


BASE, HEAD, MERGE = '1' * 40, '2' * 40, '3' * 40
TREE = '4' * 40
MERGE_PARENTS = f'{MERGE} {BASE} {HEAD}\n'.encode()


def record(path: bytes, status: bytes = b'M', modes: bytes = b'100644 100644') -> bytes:
    """Represent a tracked change exactly as Git writes its NUL records."""
    former = b'0' if status == b'A' else b'a'
    after = b'0' if status == b'D' else b'b'
    return b':' + b' '.join((modes, former * 40, after * 40, status)) + b'\0' + path + b'\0'


class WorkbookCiScopeTests(TestCase):
    def classify(self, changes: bytes, *, overrides: Mapping[str, str] | None = None,
                 parents: bytes = MERGE_PARENTS, event: object | None = None,
                 contents: Mapping[str, bytes] | None = None) -> str:
        """Set up the event snapshot and return the route chosen by the CLI logic."""
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'event.json'
            if event is None:
                event = {'number': 77, 'pull_request': {'base': {'sha': BASE}, 'head': {'sha': HEAD}}}
            snapshot.write_text(json.dumps(event), encoding='utf-8')
            environment = {'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_REF': 'refs/pull/77/merge',
                           'GITHUB_SHA': MERGE, 'GITHUB_EVENT_PATH': str(snapshot), **(overrides or {})}
            def output(*args: str) -> bytes:
                if args[0] == 'show':
                    return parents
                if args[0] == 'diff':
                    return changes
                body = (contents or {}).get(args[-1], b'An ordinary guide.\n')
                return str(len(body)).encode() if args[1] == '-s' else body

            with patch('workbook_ci_scope.git_output', side_effect=output) as git:
                result = route(environment)
                if result == 'docs':
                    self.assertEqual(git.call_args_list[1].args[-3:], (BASE, MERGE, '--'))
                    self.assertGreaterEqual(git.call_count, 4)
                return result

    def test_guides_and_top_level_notes_use_the_light_route(self) -> None:
        """Keep the allowlist tied to the existing documentation checks."""
        for path in ALL_DOCS:
            with self.subTest(path=path):
                self.assertTrue(markdown_blob_ids(record(path.encode())))
        self.assertEqual(self.classify(record(b'README.md') + record(
            b'docs/development/ci-evidence.md', b'A', b'000000 100644')), 'docs')

    def test_mixed_changes_and_non_regular_docs_require_full_coverage(self) -> None:
        """Refuse files or changes outside the narrow documented boundary."""
        docs = record(b'README.md')
        changes = (
            record(b'tools/risk_engine/annual.py'),
            record(b'tests/test_docs_and_glossary.py'),
            record(b'.github/workflows/workbook-checks.yml'),
            record(b'site/release.json'),
            record(b'changes/example.changed.md'),
            record(b'docs/releases/v1.6.0.md'),
            record(b'docs/development/folder/readme.md'),
            record(b'docs/development/ci-evidence.json'),
            record(b'AGENTS.md'),
            record(b'docs/model-guide.md', b'D', b'100644 000000'),
            record(b'docs/model-guide.md', b'A', b'000000 120000'),
            record(b'docs/model-guide.md', b'T', b'100644 120000'),
            record(b'docs/model-guide.md', b'M', b'100644 100755'),
            record(b'docs/model-guide.md', b'R100') + b'docs/model-methods.md\0',
            record(b'README.md'),
        )
        for diff in changes:
            with self.subTest(diff=diff):
                self.assertEqual(self.classify(docs + diff), 'full')
        for invalid in (b'', b'\0', docs[:-1], docs + b'extra\0', docs.replace(b'a' * 40, b'0' * 40)):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.classify(invalid), 'full')

    def test_missing_or_inconsistent_snapshot_uses_full_coverage(self) -> None:
        """An event name, checkout ref and both ordered parents are required."""
        docs = record(b'README.md')
        for field, value in (('GITHUB_EVENT_NAME', 'push'), ('GITHUB_EVENT_NAME', 'workflow_dispatch'),
                             ('GITHUB_REF', 'refs/pull/77/head'), ('GITHUB_REF', 'refs/pull/78/merge'),
                             ('GITHUB_SHA', HEAD), ('GITHUB_EVENT_PATH', '')):
            with self.subTest(field=field, value=value):
                self.assertEqual(self.classify(docs, overrides={field: value}), 'full')
        for parents in (f'{MERGE} {BASE}\n', f'{MERGE} {HEAD} {BASE}\n',
                        f'{MERGE} {BASE} {HEAD} {BASE}\n', f'{HEAD} {BASE} {HEAD}\n'):
            with self.subTest(parents=parents):
                self.assertEqual(self.classify(docs, parents=parents.encode()), 'full')
        self.assertEqual(self.classify(docs, event={'number': 77}), 'full')

    def test_git_comparison_failure_uses_full_coverage(self) -> None:
        """Git cannot turn a failed comparison into an empty docs diff."""
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'event.json'
            snapshot.write_text(json.dumps({
                'number': 77, 'pull_request': {'base': {'sha': BASE}, 'head': {'sha': HEAD}},
            }), encoding='utf-8')
            environment = {'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_REF': 'refs/pull/77/merge',
                           'GITHUB_SHA': MERGE, 'GITHUB_EVENT_PATH': str(snapshot)}
            with patch('workbook_ci_scope.git_output', side_effect=(MERGE_PARENTS, CalledProcessError(1, 'git'))):
                self.assertEqual(route(environment), 'full')

    def test_binary_blobs_cannot_pass_with_a_markdown_filename(self) -> None:
        """Inspect the exact Git content, including bytes beyond the first block."""
        diff = record(b'docs/development/evidence.md')
        for blob in (b'a' * 9000 + b'\0', b'\xff', b'ordinary-looking\x01payload'):
            for object_id in ('a' * 40, 'b' * 40):
                with self.subTest(blob=blob[-24:], object_id=object_id):
                    self.assertEqual(self.classify(diff, contents={object_id: blob}), 'full')
        self.assertEqual(self.classify(diff, contents={'b' * 40: 'One–two.\n'.encode()}), 'docs')


class WorkbookCiCandidateTests(TestCase):
    def test_release_records_the_requested_commit_under_main(self) -> None:
        """Use the older reviewed source's tree when main has advanced."""
        environment = {
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_SHA': MERGE, 'WORKBOOK_RELEASE_SOURCE': BASE,
        }
        with patch('workbook_ci_scope.git_output', side_effect=(
            MERGE.encode(), BASE.encode(), b'', TREE.encode(),
        )) as git:
            self.assertEqual(release_candidate(environment), {'tested_sha': BASE, 'tree': TREE})
            self.assertEqual(git.call_args_list[2].args, ('merge-base', '--is-ancestor', BASE, MERGE))
            git.assert_called_with('show', '-s', '--format=%T', BASE)
        for overrides in (
            {'GITHUB_REF': 'refs/heads/release-candidate'},
            {'WORKBOOK_RELEASE_SOURCE': 'main'},
            {'WORKBOOK_RELEASE_SOURCE': ''},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaisesRegex(ValueError, 'protected main'):
                    release_candidate({**environment, **overrides})
        with patch('workbook_ci_scope.git_output', return_value=HEAD.encode()):
            with self.assertRaisesRegex(ValueError, 'dispatch commit'):
                release_candidate(environment)
        with patch('workbook_ci_scope.git_output', side_effect=(
            MERGE.encode(), BASE.encode(), CalledProcessError(1, 'git'),
        )):
            with self.assertRaisesRegex(ValueError, 'ancestor'):
                release_candidate(environment)

    def test_other_events_have_no_full_candidate(self) -> None:
        """Never allow a main push or unsupported event into the full workflow."""
        with self.assertRaisesRegex(ValueError, 'unsupported workbook event'):
            release_candidate({'GITHUB_EVENT_NAME': 'push'})
