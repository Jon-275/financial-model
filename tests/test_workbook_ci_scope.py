"""Protect the full workbook suite when a PR cannot prove a docs-only diff."""

from collections.abc import Mapping
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import which
from subprocess import CalledProcessError, run
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from test_docs_and_glossary import ALL_DOCS
from workbook_ci_scope import full_jobs, markdown_blob_ids, release_candidate, route, verify_migration


BASE, HEAD, MERGE = '1' * 40, '2' * 40, '3' * 40
TREE = '4' * 40
MERGE_PARENTS = f'{MERGE} {BASE} {HEAD}\n'.encode()
ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = '.github/workflows/workbook-checks.yml'
CLASSIFIER = 'tools/workbook_ci_scope.py'
APPROVAL = 'docs/development/workbook-ci-matrix-tools-design.md'
MATRIX_FILES = {'tests/six_state_release_matrix.py': 'M', 'tests/test_risk_shared_state_matrix_inputs.py': 'M',
                'changes/shared-state-mac-frozen-inputs.added.md': 'A'}
MIGRATION_FILES = {WORKFLOW: 'M', CLASSIFIER: 'M', 'tests/test_workbook_ci_scope.py': 'M',
                   'changes/workbook-matrix-tools-gate.changed.md': 'A'}


def record(path: bytes, status: bytes = b'M', modes: bytes = b'100644 100644') -> bytes:
    """Represent a tracked change exactly as Git writes its NUL records."""
    former = b'0' if status == b'A' else b'a'
    after = b'0' if status == b'D' else b'b'
    return b':' + b' '.join((modes, former * 40, after * 40, status)) + b'\0' + path + b'\0'


def reviewed_delta(files: Mapping[str, str]) -> bytes:
    """Match each protected path with its reviewed addition or edit."""
    return b''.join(record(path.encode(), status.encode(), b'000000 100644' if status == 'A' else b'100644 100644')
                    for path, status in files.items())


def reviewed_files(files: Mapping[str, str], content: bytes) -> dict[str, dict[str, str | None]]:
    """Build a data-only approval for the supplied mock blobs."""
    digest = sha256(content).hexdigest()
    return {path: {'status': status, 'old_sha256': digest if status == 'M' else None, 'sha256': digest}
            for path, status in files.items()}


def approval_document(*, old: dict, migration: dict, matrix: dict) -> bytes:
    """Match the fenced data format committed on protected main."""
    content = json.dumps({'old': old, 'migration': migration, 'matrix': matrix}).encode()
    return b'<!-- workbook-gate-approval\n' + content + b'\n-->\n'


class WorkbookCiScopeTests(TestCase):
    def classify(self, changes: bytes, *, overrides: Mapping[str, str] | None = None,
                 parents: bytes = MERGE_PARENTS, event: object | None = None,
                 contents: Mapping[str, bytes] | None = None, approval: bytes | None = None) -> str:
        """Set up the event snapshot and return the route chosen by the CLI logic."""
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'event.json'
            if event is None:
                event = {'number': 77, 'pull_request': {'base': {'sha': BASE}, 'head': {'sha': HEAD}}}
            snapshot.write_text(json.dumps(event), encoding='utf-8')
            environment = {'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_REF': 'refs/pull/77/merge',
                           'GITHUB_SHA': MERGE, 'GITHUB_EVENT_PATH': str(snapshot), **(overrides or {})}
            def output(*args: str) -> bytes:
                if args == ('show', f'{BASE}:{APPROVAL}'):
                    if approval is None:
                        raise CalledProcessError(1, 'git')
                    return approval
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

    def test_matrix_route_requires_the_exact_protected_approval(self) -> None:
        """Reject partial, widened, unapproved, or altered qualification tooling."""
        delta = reviewed_delta(MATRIX_FILES)
        policy = approval_document(old={}, migration={}, matrix=reviewed_files(MATRIX_FILES, b'Approved\n'))
        contents = {'a' * 40: b'Approved\n', 'b' * 40: b'Approved\n'}
        self.assertEqual(self.classify(delta, approval=policy, contents=contents), 'matrix-tools')
        for changed, manifest, blobs in (
            (delta, None, contents),
            (delta, policy + policy, contents),
            (delta, policy, {**contents, 'a' * 40: b'Changed on the base\n'}),
            (delta, policy, {**contents, 'b' * 40: b'Unapproved\n'}),
            (delta + record(b'README.md'), policy, contents),
            (delta + record(WORKFLOW.encode()), policy, contents),
            (reviewed_delta(dict(list(MATRIX_FILES.items())[:-1])), policy, contents),
            (delta.replace(b'100644 100644', b'100644 120000', 1), policy, contents),
        ):
            with self.subTest(changed=changed, manifest=manifest):
                self.assertEqual(self.classify(changed, approval=manifest, contents=blobs), 'full')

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


class WorkbookCiMigrationTests(TestCase):
    def test_migration_proves_scope_expiry_and_preserves_full_jobs(self) -> None:
        """A separate full-suite definition or a stale approval cannot pass."""
        old_flow = (ROOT / WORKFLOW).read_bytes()
        old_scope = b'protected classifier\n'
        expected = {_file: sha256(data).hexdigest()
                    for _file, data in ((WORKFLOW, old_flow), (CLASSIFIER, old_scope))}
        new_blob = b'reviewed\n'
        delta = reviewed_delta(MIGRATION_FILES)
        policy = approval_document(old=expected, migration=reviewed_files(MIGRATION_FILES, new_blob), matrix={})
        self.assertIn(b'published_workbook_calc:', full_jobs(old_flow))
        with TemporaryDirectory() as directory:
            event_file = Path(directory) / 'event.json'
            event_file.write_text(json.dumps({
                'number': 77, 'pull_request': {'base': {'sha': BASE}, 'head': {'sha': HEAD}},
            }), encoding='utf-8')
            environment = {'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_REF': 'refs/pull/77/merge',
                           'GITHUB_SHA': MERGE, 'GITHUB_EVENT_PATH': str(event_file)}
            original = {
                ('show', f'{BASE}:{WORKFLOW}'): old_flow,
                ('show', f'{BASE}:{CLASSIFIER}'): old_scope,
                ('show', f'{BASE}:{APPROVAL}'): policy,
                ('show', f'{MERGE}:{WORKFLOW}'): old_flow,
                ('show', '-s', '--format=%H %P', 'HEAD'): MERGE_PARENTS,
            }

            def verify(*, documents: Mapping | None = None, changes: bytes = delta,
                       blob: bytes = new_blob, overrides: Mapping[str, str] | None = None) -> None:
                """Mock only Git and run the complete proposed migration guard."""
                sources = {**original, **(documents or {})}

                def output(*args: str) -> bytes:
                    """Return the exact ordered parents, diff and requested blobs."""
                    if args[0] == 'show':
                        return sources[args]
                    if args[0] == 'diff':
                        return changes
                    return str(len(blob)).encode() if args[1] == '-s' else blob

                with patch('workbook_ci_scope.git_output', side_effect=output):
                    verify_migration({**environment, **(overrides or {})})

            verify()
            with self.assertRaisesRegex(ValueError, 'moved beyond'):
                verify(documents={('show', f'{BASE}:{CLASSIFIER}'): b'new protected classifier'})
            with self.assertRaisesRegex(ValueError, 'differs from the protected approval'):
                verify(changes=delta + record(b'README.md'))
            with self.assertRaisesRegex(ValueError, 'differs from the protected approval'):
                verify(blob=b'wrong')
            with self.assertRaisesRegex(ValueError, 'changed full-suite jobs'):
                changed = old_flow.replace(b'name: Workbook structure and reports', b'name: Skip', 1)
                verify(documents={('show', f'{MERGE}:{WORKFLOW}'): changed})
            with self.assertRaisesRegex(ValueError, 'requires a verified pull request'):
                verify(overrides={'GITHUB_EVENT_NAME': 'workflow_dispatch'})
            with self.assertRaisesRegex(ValueError, 'does not match'):
                verify(overrides={'GITHUB_SHA': HEAD})

    @skipUnless(which('jq'), 'jq is required to verify the hosted aggregate')
    def test_hosted_aggregate_requires_the_right_job_evidence(self) -> None:
        """Test the workflow's actual jq filter against each route and failure case."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        match = re.search(r'if ! jq -e --arg event "\$GITHUB_EVENT_NAME" \'\n(.*?)\n *\' <<<', workflow, re.S)
        self.assertIsNotNone(match)
        program = match[1]
        for route_name, focus, job_status, event, count, passed in (
            ('docs', '', 'skipped', 'pull_request', 13, True),
            ('gate-migration', 'gate-migration', 'skipped', 'pull_request', 13, True),
            ('matrix-tools', 'matrix-tools', 'skipped', 'pull_request', 13, True),
            ('matrix-tools', '', 'skipped', 'pull_request', 13, False),
            ('matrix-tools', 'gate-migration', 'skipped', 'pull_request', 13, False),
            ('matrix-tools', 'matrix-tools', 'skipped', 'pull_request', 12, False),
            ('gate-migration', 'gate-migration', 'failure', 'pull_request', 13, False),
            ('gate-migration', 'gate-migration', 'skipped', 'workflow_dispatch', 13, False),
            ('full', '', 'success', 'workflow_dispatch', 13, True),
            ('full', '', 'success', 'pull_request', 13, True),
            ('full', '', 'failure', 'pull_request', 13, False),
            ('full', '', 'skipped', 'workflow_dispatch', 13, False),
        ):
            with self.subTest(route=route_name, focus=focus, result=job_status, event=event, count=count):
                needs = {str(index): {'result': job_status} for index in range(count)}
                needs['scope'] = {'result': 'success', 'outputs': {
                    'route': route_name, 'focused_check': focus, 'tested_sha': MERGE,
                    'tree': TREE, 'base_sha': BASE, 'head_sha': HEAD,
                }}
                result = run(('jq', '-e', '--arg', 'event', event, program),
                             input=json.dumps(needs), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0 if passed else 1, result.stderr)

    @skipUnless(which('jq'), 'jq is required to verify the hosted aggregate')
    def test_integration_route_requires_exactly_the_core_jobs(self) -> None:
        """Integration PRs pass only when the four core jobs pass and the rest skip."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        match = re.search(r'if ! jq -e --arg event "\$GITHUB_EVENT_NAME" \'\n(.*?)\n *\' <<<', workflow, re.S)
        self.assertIsNotNone(match)
        program = match[1]
        aggregate = workflow.partition('\n  workbook:\n')[2].partition('    if:')[0]
        jobs = [name for name in re.findall(r'^      - (\w+)$', aggregate, re.M) if name != 'scope']
        core = {'fresh_workbooks', 'structure_and_reports', 'published_workbook_calc', 'release_workbook'}
        self.assertEqual(len(jobs), 13)
        self.assertLessEqual(core, set(jobs))

        def passes(results: Mapping[str, str], *, event: str = 'pull_request', focus: str = '',
                   route_name: str = 'integration') -> bool:
            """Run the hosted filter on named job results."""
            needs: dict[str, object] = {name: {'result': results[name]} for name in jobs}
            needs['scope'] = {'result': 'success', 'outputs': {
                'route': route_name, 'focused_check': focus, 'tested_sha': MERGE,
                'tree': TREE, 'base_sha': BASE, 'head_sha': HEAD,
            }}
            result = run(('jq', '-e', '--arg', 'event', event, program),
                         input=json.dumps(needs), text=True, capture_output=True)
            return result.returncode == 0

        expected = {name: 'success' if name in core else 'skipped' for name in jobs}
        self.assertTrue(passes(expected))
        other = next(name for name in jobs if name not in core)
        for label, results in {
            'core job failed': {**expected, 'published_workbook_calc': 'failure'},
            'core job skipped': {**expected, 'structure_and_reports': 'skipped'},
            'extra job ran': {**expected, other: 'success'},
            'extra job failed': {**expected, other: 'failure'},
        }.items():
            with self.subTest(case=label):
                self.assertFalse(passes(results))
        with self.subTest(case='dispatch'):
            self.assertFalse(passes(expected, event='workflow_dispatch'))
        with self.subTest(case='focused evidence'):
            self.assertFalse(passes(expected, focus='matrix-tools'))
        with self.subTest(case='core jobs alone do not pass the full route'):
            self.assertFalse(passes(expected, route_name='full'))

    def test_integration_route_is_selected_by_the_base_branch(self) -> None:
        """Integration PRs take their own route and check name, so a retargeted PR never passes main."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        self.assertIn("branches: [main, 'integration/**']", workflow)
        integration = workflow.index('elif [[ "$GITHUB_BASE_REF" == integration/* ]]; then')
        dispatch = workflow.index("printf '%s\\n' 'route=full' >> \"$GITHUB_OUTPUT\"")
        self.assertLess(dispatch, integration)
        self.assertIn("|| (startsWith(github.base_ref, 'integration/') && 'Integration workbook checks' "
                      "|| 'Workbook checks') }}", workflow)
        for job, needs in (('fresh_workbooks', 'scope'), ('structure_and_reports', '[scope, fresh_workbooks]'),
                           ('published_workbook_calc', '[scope, fresh_workbooks]'), ('release_workbook', 'scope')):
            with self.subTest(job=job):
                self.assertIn(f"  {job}:\n    needs: {needs}\n    if: ${{{{ contains(fromJSON('[\"full\", "
                              f"\"integration\"]'), needs.scope.outputs.route) }}}}", workflow)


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
