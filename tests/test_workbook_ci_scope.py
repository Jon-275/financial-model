"""Protect the full workbook suite when a PR cannot prove a docs-only diff."""

from collections.abc import Mapping
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import which
import sys
from subprocess import CalledProcessError, run
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest import TestCase, skipUnless
from unittest.mock import patch

from test_docs_and_glossary import ALL_DOCS
from workbook_ci_scope import (GUIDES, LAW_CITED_NOTES, NOTE_FOLDERS, full_jobs, markdown_blob_ids,
                               release_candidate, route, verify_migration)


BASE, HEAD, MERGE = '1' * 40, '2' * 40, '3' * 40
TREE = '4' * 40
MERGE_PARENTS = f'{MERGE} {BASE} {HEAD}\n'.encode()
ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = '.github/workflows/workbook-checks.yml'
CLASSIFIER = 'tools/workbook_ci_scope.py'
APPROVAL = 'docs/development/workbook-ci-matrix-tools-design.md'
MATRIX_FILES = {'tests/six_state_release_matrix.py': 'M', 'tests/test_risk_shared_state_matrix_inputs.py': 'M'}
MIGRATION_FILES = {WORKFLOW: 'M', CLASSIFIER: 'M', 'tests/test_workbook_ci_scope.py': 'M'}
# The three files PR #469 changed on integration/1.8.0, with their Git status.
RECORD_PR_FILES = {'changes/engine-architecture-record.added.md': 'A', 'docs/README.md': 'M',
                   'docs/decisions/engine-architecture.md': 'A'}
LAW_FIXTURES = 'tests/reference/law.json'
_CITED_PLACE = re.compile(r'([A-Za-z0-9._/-]+\.md):[0-9]')


def cited_markdown(value: object) -> set[str]:
    """Collect every Markdown file that a law fixture cites by line number."""
    if isinstance(value, str):
        return set(_CITED_PLACE.findall(value))
    if isinstance(value, Mapping):
        value = list(value.values())
    return set().union(*map(cited_markdown, value)) if isinstance(value, list) else set()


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
                self.assertEqual(bool(markdown_blob_ids(record(path.encode()))),
                                 path.encode() not in LAW_CITED_NOTES)
        self.assertEqual(GUIDES - {path.encode() for path in ALL_DOCS}, set())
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
            record(b'changes/nested/example.changed.md'),
            record(b'changes/example.changed.txt'),
            record(b'changes/example.changed.md', b'D', b'100644 000000'),
            record(b'CHANGELOG.md'),
            record(b'docs/releases/v1.6.0.md'),
            record(b'docs/decisions/nested/record.md'),
            record(b'docs/decisions/record.json'),
            record(b'docs/decisions/record.md', b'D', b'100644 000000'),
            record(b'docs/examples/retirement-plan-example.pdf'),
            record(b'docs/examples/notes.md'),
            record(b'docs/images/summary.png'),
            record(b'docs/development/six-state-mac-release-spec.json'),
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

    def test_markdown_outside_the_listed_guides_and_folders_requires_full_coverage(self) -> None:
        """The docs route is a closed list: no other folder, root page or letter case is admitted."""
        for path in (
            'docs/new-guide.md', 'docs/notes.md',
            'site/notes.md', 'tests/oregon-retirement-income-credit-contract.md', 'tools/notes.md',
            'contracts/notes.md', 'workbook/notes.md',
            'notes.md', 'contributing.md', 'readme.md',
            'docs/development/NOTES.md', 'docs/development/Notes.md', 'docs/development/ci-Evidence.md',
            'docs/decisions/Record.md', 'docs/decisions/record.MD', 'changes/Example.changed.md',
            'DOCS/development/notes.md', 'docs/Development/notes.md', 'Changes/example.changed.md',
            'docs/README.MD', 'docs/Glossary.md', 'CONTRIBUTING.md',
        ):
            for status, modes in ((b'M', b'100644 100644'), (b'A', b'000000 100644')):
                with self.subTest(path=path, status=status):
                    change = record(path.encode(), status, modes)
                    self.assertIsNone(markdown_blob_ids(change))
                    self.assertEqual(self.classify(change), 'full')

    def test_every_admitted_docs_folder_is_read_by_the_documentation_tests(self) -> None:
        """A folder on the docs route has every page checked, so the route never skips an unread page."""
        folders = [folder.decode() for folder in NOTE_FOLDERS]
        self.assertEqual(sorted(folders), ['changes', 'docs/decisions', 'docs/development'])
        for folder in folders:
            with self.subTest(folder=folder):
                self.assertTrue(markdown_blob_ids(record(f'{folder}/example.changed.md'.encode())))
        # Changelog fragments are the one exception: `devloop changelog check` validates them.
        for folder in sorted(set(folders) - {'changes'}):
            pages = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / folder).glob('*.md'))
            with self.subTest(folder=folder):
                self.assertTrue(pages)
                self.assertEqual(set(pages) - set(ALL_DOCS), set())

    def test_notes_cited_by_law_fixtures_require_full_coverage(self) -> None:
        """A note that a law fixture cites by line number is checked by test_reference_tables."""
        cited = cited_markdown(json.loads((ROOT / LAW_FIXTURES).read_text(encoding='utf-8')))
        self.assertTrue(cited)
        for path in sorted(cited):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
        self.assertEqual({path.encode() for path in cited}, LAW_CITED_NOTES)
        for path in sorted(LAW_CITED_NOTES):
            for change in (record(path), record(path, b'A', b'000000 100644'),
                           record(b'README.md') + record(path)):
                with self.subTest(path=path, change=change):
                    self.assertIsNone(markdown_blob_ids(change))
                    self.assertEqual(self.classify(change), 'full')

    def test_decision_records_and_changelog_fragments_use_the_light_route(self) -> None:
        """A record with its guide link and fragment, or fragments alone, change no workbook."""
        self.assertEqual(self.classify(reviewed_delta(RECORD_PR_FILES)), 'docs')
        self.assertEqual(self.classify(record(b'changes/example.changed.md', b'A', b'000000 100644')), 'docs')
        self.assertEqual(self.classify(record(b'changes/example.changed.md')), 'docs')
        self.assertEqual(self.classify(record(b'docs/decisions/record.md')), 'docs')
        self.assertEqual(self.classify(reviewed_delta(RECORD_PR_FILES), contents={'b' * 40: b'\0'}), 'full')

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
            ('docs', '', 'skipped', 'pull_request', 8, True),
            ('gate-migration', 'gate-migration', 'skipped', 'pull_request', 8, True),
            ('matrix-tools', 'matrix-tools', 'skipped', 'pull_request', 8, True),
            ('matrix-tools', '', 'skipped', 'pull_request', 8, False),
            ('matrix-tools', 'gate-migration', 'skipped', 'pull_request', 8, False),
            ('matrix-tools', 'matrix-tools', 'skipped', 'pull_request', 7, False),
            ('gate-migration', 'gate-migration', 'failure', 'pull_request', 8, False),
            ('gate-migration', 'gate-migration', 'skipped', 'workflow_dispatch', 8, False),
            ('full', '', 'success', 'workflow_dispatch', 8, True),
            ('full', '', 'success', 'pull_request', 8, True),
            ('full', '', 'failure', 'pull_request', 8, False),
            ('full', '', 'skipped', 'workflow_dispatch', 8, False),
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
        """Integration PRs pass only when the six core jobs pass and the rest skip."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        match = re.search(r'if ! jq -e --arg event "\$GITHUB_EVENT_NAME" \'\n(.*?)\n *\' <<<', workflow, re.S)
        self.assertIsNotNone(match)
        program = match[1]
        aggregate = workflow.partition('\n  workbook:\n')[2].partition('    if:')[0]
        jobs = [name for name in re.findall(r'^      - (\w+)$', aggregate, re.M) if name != 'scope']
        core = {'fresh_workbooks', 'structure_and_reports', 'risk_tests', 'published_workbook_calc',
                'engine_facts_calc', 'release_workbook'}
        self.assertEqual(len(jobs), 8)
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

    def test_the_facts_parity_runs_in_its_own_calc_job(self) -> None:
        """The VBA facts in Calc run in their own job, out of the 90-minute published_workbook_calc.

        The hosted published_workbook_calc took 79.4 minutes (run 49994636277) before the facts
        step, which takes about 21 minutes in Calc on a Mac; together they do not fit its limit.
        """
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')

        def job(name: str) -> str:
            """Return one job's text, up to the next job."""
            body = workflow.partition(f'\n  {name}:\n')[2]
            self.assertTrue(body, name)
            return re.split(r'\n  \w+:\n', body, maxsplit=1)[0]

        facts = job('engine_facts_calc')
        for line in ("timeout-minutes: 60", "run: bash .github/scripts/install-calc.sh",
                     "ENGINE_PARITY_REQUIRE_CALC: '1'",
                     "python -m unittest discover -s tests -p 'test_engine_facts_export.py' -k FactsInLibreOffice",
                     "python -m unittest discover -s tests -p 'test_engine_payroll_facts.py' -k PayrollInLibreOffice",
                     "python -m unittest discover -s tests -p 'test_engine_facts_mac.py' "
                     "-k test_a_household_that_stops"):
            with self.subTest(line=line):
                self.assertIn(line, facts)
        published = job('published_workbook_calc')
        for module in ('test_engine_facts_export', 'test_engine_payroll_facts', 'test_engine_facts_mac'):
            with self.subTest(module=module):
                self.assertNotIn(module, published)
        aggregate = workflow.partition('\n  workbook:\n')[2].partition('    if:')[0]
        self.assertIn('      - engine_facts_calc\n', aggregate)

    def test_the_market_risk_tests_run_once_in_their_own_job(self) -> None:
        """The risk tests run in ``risk_tests`` on the current builds, and nowhere else."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        line = "python -m unittest discover -s tests -p 'test_risk_*.py'"
        self.assertEqual(workflow.count(line), 1)
        job = workflow.partition('\n  risk_tests:\n')[2].partition('\n\n  ')[0]
        self.assertIn(line, job)
        self.assertIn('      - *download_fresh_workbooks\n      - *use_fresh_workbooks\n', job)
        self.assertIn('    name: Market risk tests\n', job)

    def test_the_market_risk_tests_have_time_for_every_precision_stage(self) -> None:
        """Release qualification's all-stages risk run fits its limit with margin; pull requests keep 90."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        all_stages = "RISK_ALL_STAGES: ${{ github.event_name == 'workflow_dispatch' && '1' || '' }}\n"
        self.assertIn(all_stages, workflow)
        job = workflow.partition('\n  risk_tests:\n')[2].partition('\n\n  ')[0]
        limit = re.search(r"\n    timeout-minutes: \$\{\{ github\.event_name == 'workflow_dispatch' "
                          r"&& (\d+) \|\| (\d+) \}\}\n", job)
        self.assertIsNotNone(limit, job)
        assert limit is not None
        dispatch, pull_request = int(limit[1]), int(limit[2])
        self.assertEqual(pull_request, 90)
        # Measured: 48.2 Mac minutes with RISK_ALL_STAGES=1; hosted PR mode ran 1.68x the Mac's estimated 24.2.
        hosted_estimate = 48.2 * 1.68
        self.assertGreaterEqual(dispatch - hosted_estimate, 30, (dispatch, hosted_estimate))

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
                           ('risk_tests', '[scope, fresh_workbooks]'),
                           ('published_workbook_calc', '[scope, fresh_workbooks]'), ('engine_facts_calc', 'scope'),
                           ('release_workbook', 'scope')):
            with self.subTest(job=job):
                self.assertIn(f"  {job}:\n    needs: {needs}\n    if: ${{{{ contains(fromJSON('[\"full\", "
                              f"\"integration\"]'), needs.scope.outputs.route) }}}}", workflow)


@skipUnless(which('git') and which('bash'), 'git and bash are required to run the classify step')
class WorkbookCiClassifyStepTests(TestCase):
    """Run the workflow's own classify step on real Git merges, as a hosted PR run does."""

    GUIDE = 'docs/model-guide.md'
    FRAGMENT = 'changes/example.changed.md'
    FAILING = 'tools/failing_scope.py'

    @classmethod
    def setUpClass(cls) -> None:
        """Commit a small base tree that holds this checkout's classifier."""
        workflow = (ROOT / WORKFLOW).read_text(encoding='utf-8')
        step = re.search(r'\n        id: classify\n.*?\n        run: \|\n(.*?)\n      - name:', workflow, re.S)
        assert step is not None
        cls.script = dedent(step[1])
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.repository = Path(cls.directory.name) / 'repository'
        cls.runner_temp = Path(cls.directory.name) / 'runner'
        cls.repository.mkdir()
        cls.runner_temp.mkdir()
        cls.environment = {
            'PATH': os.pathsep.join((str(Path(sys.executable).parent), os.environ['PATH'])),
            'HOME': cls.directory.name, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.com',
            'GIT_COMMITTER_NAME': 'Test', 'GIT_COMMITTER_EMAIL': 'test@example.com',
        }
        cls.git('init', '--quiet', '--initial-branch=base')
        cls.write({
            CLASSIFIER: (ROOT / CLASSIFIER).read_bytes(), WORKFLOW: b'name: Fictional workflow\n',
            'README.md': b'A fictional guide.\n', cls.GUIDE: b'A fictional guide.\n',
            cls.FAILING: b"print('route=docs')\nraise SystemExit(1)\n",
            **{path.decode(): b'A fictional note.\n' for path in LAW_CITED_NOTES},
            'docs/examples/retirement-plan-example.pdf': b'%PDF fictional\n',
            'tools/build_model.py': b'VALUE = 1\n', 'tests/test_model.py': b'VALUE = 1\n',
        })
        cls.git('add', '--all')
        cls.git('commit', '--quiet', '--message', 'Base')
        cls.base = cls.git('rev-parse', 'HEAD')

    @classmethod
    def git(cls, *args: str) -> str:
        """Run Git in the fictional repository without the caller's configuration."""
        return run(('git', *args), cwd=cls.repository, env=cls.environment, check=True,
                   capture_output=True, text=True).stdout.strip()

    @classmethod
    def write(cls, files: Mapping[str, bytes]) -> None:
        """Write regular files into the fictional repository."""
        for name, content in files.items():
            path = cls.repository / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def selected(self, files: Mapping[str, bytes] | None = None, *, removed: tuple[str, ...] = (),
                 moved: Mapping[str, str] | None = None, base_ref: str = 'integration/1.8.0',
                 base_classifier: str = CLASSIFIER) -> str:
        """Merge a PR head into the base, run the classify step, and return its route."""
        self.git('checkout', '--quiet', '--force', '-B', 'head', self.base)
        self.write(files or {})
        for name in removed:
            self.git('rm', '--quiet', name)
        for source, target in (moved or {}).items():
            self.git('mv', source, target)
        self.git('add', '--all')
        self.git('commit', '--quiet', '--message', 'Head')
        head = self.git('rev-parse', 'HEAD')
        self.git('checkout', '--quiet', '--detach', self.base)
        self.git('merge', '--quiet', '--no-ff', '--message', 'Merge', head)
        merge = self.git('rev-parse', 'HEAD')
        event = self.runner_temp / 'event.json'
        event.write_text(json.dumps({'number': 77, 'pull_request': {
            'base': {'sha': self.base}, 'head': {'sha': head}}}), encoding='utf-8')
        output = self.runner_temp / 'output'
        output.write_bytes(b'')
        script = self.script.replace(f'$PR_BASE_SHA:{CLASSIFIER}', f'$PR_BASE_SHA:{base_classifier}')
        result = run(('bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', script),
                     cwd=self.repository, capture_output=True, text=True, env={
                         **self.environment, 'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_BASE_REF': base_ref,
                         'GITHUB_REF': 'refs/pull/77/merge', 'GITHUB_SHA': merge, 'GITHUB_EVENT_PATH': str(event),
                         'GITHUB_OUTPUT': str(output), 'RUNNER_TEMP': str(self.runner_temp),
                         'PR_BASE_SHA': self.base})
        self.assertEqual(result.returncode, 0, result.stderr)
        routes = re.findall(r'^route=(.*)$', output.read_text(encoding='utf-8'), re.M)
        self.assertEqual(len(routes), 1, routes)
        return routes[0]

    def assert_workbook_jobs_run(self, files: Mapping[str, bytes] | None = None, *, removed: tuple[str, ...] = (),
                                 moved: Mapping[str, str] | None = None) -> None:
        """Require the workbook jobs once the change is added to a fragment that alone takes the docs route."""
        fragment = {self.FRAGMENT: b'A fictional note.\n'}
        for base_ref, workbook_route in (('integration/1.8.0', 'integration'), ('main', 'full')):
            with self.subTest(base_ref=base_ref):
                self.assertEqual(self.selected(fragment, base_ref=base_ref), 'docs')
                self.assertEqual(self.selected({**fragment, **(files or {})}, removed=removed, moved=moved,
                                               base_ref=base_ref), workbook_route)

    def test_decision_record_pr_takes_the_docs_route_on_an_integration_base(self) -> None:
        """PR #469's three files skip the workbook jobs on any base branch."""
        files = {name: b'A fictional record.\n' for name in RECORD_PR_FILES}
        for base_ref in ('integration/1.8.0', 'integration/2.0.0', 'main'):
            with self.subTest(base_ref=base_ref):
                self.assertEqual(self.selected(files, base_ref=base_ref), 'docs')

    def test_changelog_fragments_alone_take_the_docs_route(self) -> None:
        """A PR that only adds changelog fragments skips the workbook jobs."""
        files = {self.FRAGMENT: b'A fictional note.\n', 'changes/second.fixed.md': b'A fictional note.\n'}
        self.assertEqual(self.selected(files), 'docs')
        self.assertEqual(self.selected(files, base_ref='main'), 'docs')

    def test_documentation_mixed_with_code_runs_the_workbook_jobs(self) -> None:
        """A tool or test changed alongside documentation keeps the workbook jobs."""
        self.assert_workbook_jobs_run({'tools/build_model.py': b'VALUE = 2\n'})
        self.assert_workbook_jobs_run({'tests/test_model.py': b'VALUE = 2\n'})

    def test_published_example_runs_the_workbook_jobs(self) -> None:
        """The example PDF is checked against the workbook, so it is not documentation here."""
        self.assert_workbook_jobs_run({'docs/examples/retirement-plan-example.pdf': b'%PDF changed\n'})
        self.assert_workbook_jobs_run({'docs/examples/notes.md': b'A fictional note.\n'})

    def test_workflow_or_classifier_change_runs_the_workbook_jobs(self) -> None:
        """A PR is judged by its base's classifier, so it cannot widen its own route."""
        self.assert_workbook_jobs_run({WORKFLOW: b'name: Changed workflow\n'})
        self.assert_workbook_jobs_run({CLASSIFIER: b"print('route=docs')\n"})

    def test_deleted_or_renamed_guide_runs_the_workbook_jobs(self) -> None:
        """Only additions and edits are documentation changes; other guides may link to a removed page."""
        self.assert_workbook_jobs_run(removed=(self.GUIDE,))
        self.assert_workbook_jobs_run(moved={self.GUIDE: 'docs/model-guide-renamed.md'})

    def test_unreadable_base_classifier_keeps_the_core_jobs(self) -> None:
        """An integration base whose classifier is missing or fails still runs the six core jobs."""
        fragment = {self.FRAGMENT: b'A fictional note.\n'}
        self.assertEqual(self.selected(fragment), 'docs')
        self.assertEqual(self.selected(fragment, base_classifier='tools/missing.py'), 'integration')
        self.assertEqual(self.selected(fragment, base_classifier='README.md'), 'integration')

    def test_base_classifier_that_answers_docs_and_fails_keeps_the_core_jobs(self) -> None:
        """A docs answer counts only when the base classifier also exits successfully."""
        fragment = {self.FRAGMENT: b'A fictional note.\n'}
        self.assertEqual(self.selected(fragment), 'docs')
        self.assertEqual(self.selected(fragment, base_classifier=self.FAILING), 'integration')

    def test_note_cited_by_a_law_fixture_runs_the_workbook_jobs(self) -> None:
        """Editing a note that law fixtures cite by line keeps the jobs that run test_reference_tables."""
        for path in sorted(LAW_CITED_NOTES):
            with self.subTest(path=path):
                self.assert_workbook_jobs_run({path.decode(): b'A fictional note.\nA new line.\n'})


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
