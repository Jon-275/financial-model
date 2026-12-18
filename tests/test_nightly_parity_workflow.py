"""Check the nightly parity runner, its receipts and verdict, its summary and its workflow file.

The states, identities and invariants are in ``tests/nightly_parity.py``. Every test but one
runs on stand-in suites and needs no LibreOffice. ``PlantedChange`` runs the codec suite in
headless LibreOffice with a stub that is wrong by one unit in the last place: without
``soffice`` it is skipped by name, and ``NIGHTLY_REQUIRE=1`` makes that a failure.
All numbers are fictional.
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
import nightly_parity as nightly
from nightly_parity import Measured, Receipt, Suite

WORKFLOW = ROOT / '.github' / 'workflows' / 'nightly-parity.yml'
PULL_REQUESTS = ROOT / '.github' / 'workflows' / 'workbook-checks.yml'
TASKS = ROOT / '.devloop' / 'tasks.json'
NAMED = {'commit': 'c' * 40, 'tree': 'd' * 40, 'clean': True}
ON = {'libreoffice': 'LibreOffice stand-in', 'os': 'stand-in', 'arch': 'none', 'python': 'none', 'image': 'none'}
BUILT = ('codec', 'facts', 'run-states', 'kernel-red')
KEY = 'path 7 year 31 pass 2 request 5'


def values(shard: int, of: int, limit: float) -> Measured:
    """A stand-in suite of six values in two fields; each shard compares every ``of``-th one."""
    count = len(nightly.block(range(6), shard, of))
    return Measured(compared=count, counts={'compared': count}, compared_by_field={'Stub!echo': count},
                    near_zero_vba=[KEY] * (shard == 1), near_zero_python=[KEY] * (shard == 1),
                    refused_vba={'InputAboveCap': 1}, refused_python={'InputAboveCap': 1}, between_dollars={'OR': 3})


def sheet(shard: int, of: int, limit: float) -> Measured:
    """A stand-in suite that reads through the sheet and has two pinned known failures."""
    return Measured(compared=4, counts={'compared': 4, 'cases': 2}, compared_by_field={'cells': 4},
                    changed_on_read=['-0 -> 0'], failures=['one|field|path', 'two|field|path'])


REGISTRY = (
    Suite('alpha', 'ops-nightly-parity', 'stand-in values', 'transport', run=values, shards=2, pins={'compared': 6},
          limit_s=60.0, needs_calc=False, measures=frozenset(nightly.MEASURES)),
    Suite('beta', 'ops-nightly-parity', 'stand-in sheet', 'sheet', run=sheet, pins={'compared': 4, 'cases': 2},
          known_failures=('one|field|path', 'two|field|path'), read_changes=('-0 -> 0',), limit_s=60.0,
          needs_calc=False),
    Suite('gamma', 'cp3-k4', 'a stand-in that is not built', 'transport', shards=3),
)


def receipts(folder: Path) -> list[Receipt]:
    """Run every built stand-in shard into a folder and load the receipts."""
    for suite in REGISTRY:
        for shard in range(1, suite.shards + 1 if suite.built else 1):
            nightly.run_shard(suite, shard, folder, registry=REGISTRY, named=NAMED, on=ON)
    return nightly.load(folder)


def verdict(found: list[Receipt]) -> nightly.Run:
    """The verdict on stand-in receipts against the stand-in target."""
    return nightly.verify(found, REGISTRY, commit=NAMED['commit'], tree=NAMED['tree'])


def differ(receipt: Receipt, name: str = 'Stub!echo', expected: float = 1.0, actual: float = 2.0) -> None:
    """Plant one difference in a receipt, counted as the runner counts it."""
    impact = nightly.impact_class(name, expected.hex(), actual.hex())
    receipt['differing'] += 1
    receipt['by_field'][name] = receipt['by_field'].get(name, 0) + 1
    receipt['by_impact'][impact] = receipt['by_impact'].get(impact, 0) + 1
    receipt['first'].append({'path': 'household path 1', 'year': '3', 'field': name, 'impact': impact,
                             'expected': expected.hex(), 'actual': actual.hex()})


def short(receipt: Receipt) -> None:
    """One value fewer was compared, and it is not counted as missing."""
    receipt['compared'] -= 1
    receipt['counts']['compared'] -= 1
    receipt['compared_by_field']['Stub!echo'] -= 1


def empty(receipt: Receipt) -> None:
    """Nothing was compared."""
    receipt.update(compared=0, counts={'compared': 0, 'cases': 2}, compared_by_field={})


# Test 1: one change to a green set of receipts, the suite it is made in, the run's state and a word of the reason.
CHANGES: dict[str, tuple[str, Callable[[Receipt], object], str, str]] = {
    'one value differs': ('alpha', differ, 'red', 'values differing'),
    'one count is short by one': ('alpha', short, 'red', 'pinned 6'),
    'one extra value': ('alpha', lambda r: r.update(extra=1), 'red', 'values extra'),
    'one repeated value': ('alpha', lambda r: r.update(repeated=1), 'red', 'values repeated'),
    'one missing value': ('alpha', lambda r: r.update(missing=1), 'red', 'values missing'),
    'a difference with no field': ('alpha', lambda r: r.update(differing=1), 'red', 'do not add up'),
    'refusal counts differ for one code': ('alpha', lambda r: r['refused_vba'].update(InputAboveCap=2), 'red',
                                           'InputAboveCap'),
    'near-zero counts differ': ('alpha', lambda r: r['near_zero_vba'].append('path 8 year 2 pass 1 request 1'), 'red',
                                'path 8 year 2'),
    'near-zero counts equal but the year keys differ': ('alpha', lambda r: r.update(near_zero_vba=['path 9 year 1']),
                                                        'red', 'path 9 year 1'),
    'a near-zero key repeated in one engine': ('alpha', lambda r: r['near_zero_vba'].append(KEY), 'red', 'a repeated key'),
    'a refusal code in Python only': ('alpha', lambda r: r['refused_python'].update(MoneyAboveCap=1), 'red',
                                      'MoneyAboveCap'),
    'one known failure replaced by another': ('beta', lambda r: r['failures'].__setitem__(0, 'three|field|path'),
                                              'red', 'not pinned: three'),
    'one known failure passes': ('beta', lambda r: r['failures'].pop(), 'red', 'did not fail: two'),
    'an unnamed input changed on read': ('beta', lambda r: r['changed_on_read'].append('1.5 -> 1'), 'red',
                                         'beta: read-changed'),
    'a pinned change on read did not happen': ('beta', lambda r: r['changed_on_read'].clear(), 'red', 'did not happen'),
    'a field left out of the gate': ('alpha', lambda r: r.update(not_gated_fields=['Stub!log']), 'red', 'Stub!log'),
    'one timeout': ('alpha', lambda r: r.update(state='timeout'), 'red', 'alpha: timeout'),
    'one missing host': ('beta', lambda r: r.update(state='missing-host'), 'red', 'beta: missing-host'),
    'one error': ('beta', lambda r: r.update(state='error'), 'red', 'beta: error'),
    'a state nobody defined': ('beta', lambda r: r.update(state='fine'), 'red', 'beta: error'),
    'an empty comparison': ('beta', empty, 'red', 'beta: differ'),
    'one receipt names another tree': ('alpha', lambda r: r.update(tree='e' * 40), 'incomplete', 'tree is eeee'),
    'one receipt names another commit': ('alpha', lambda r: r.update(commit='f' * 40), 'incomplete', 'commit is ffff'),
    'one receipt names another registry': ('alpha', lambda r: r.update(registry='0'), 'incomplete', 'registry is 0'),
    'one receipt from a tree with uncommitted changes': ('alpha', lambda r: r.update(clean=False), 'incomplete',
                                                         'clean is False'),
    'one receipt names another schema version': ('alpha', lambda r: r.update(schema=2), 'incomplete', 'schema is 2'),
    'one shard of another split': ('alpha', lambda r: r.update(of=3), 'incomplete', 'alpha: shards'),
    'one suite not in the registry': ('beta', lambda r: r.update(suite='delta'), 'incomplete', 'delta: a receipt'),
    'a receipt for a suite that is not built': ('beta', lambda r: r.update(suite='gamma'), 'incomplete', 'gamma: a'),
}


class Verdict(TestCase):
    """N1 and N2: green is earned, and each way to lose it ends in its named state with its reason."""

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='nightly-verdict-')
        cls.addClassCleanup(scratch.cleanup)
        cls.green = receipts(Path(scratch.name))

    def test_a_run_is_green_only_when_every_built_shard_passes_with_its_pinned_count(self) -> None:
        run = verdict(self.green)
        self.assertEqual((run.state, run.reasons), ('green', []))
        self.assertEqual(run.suites, {'alpha': ('pass', []), 'beta': ('pass', [])})
        self.assertEqual([receipt['state'] for receipt in self.green], ['pass'] * 3)
        for name, (suite, change, state, reason) in CHANGES.items():
            with self.subTest(name):
                changed = copy.deepcopy(self.green)
                change(next(receipt for receipt in changed if receipt['suite'] == suite))
                run = verdict(changed)
                told = '\n'.join([*run.reasons, *(text for _, reasons in run.suites.values() for text in reasons)])
                self.assertEqual(run.state, state, told)
                self.assertIn(reason, told)
        for name, kept in (('one shard is missing', self.green[1:]), ('one shard twice', [*self.green, self.green[0]]),
                           ('no receipt at all', [])):
            with self.subTest(name):
                run = verdict(copy.deepcopy(kept))
                self.assertEqual(run.state, 'incomplete', run.reasons)
                self.assertEqual(run.suites['alpha'][0], 'absent')

    def test_a_red_shard_beside_an_absent_one_is_red_not_incomplete(self) -> None:
        changed = copy.deepcopy(self.green[1:])
        changed[0].update(state='timeout')
        self.assertEqual((verdict(changed).state, verdict(changed).suites['alpha'][0]), ('red', 'timeout'))

    def test_the_state_a_shard_records_is_judged_again_from_its_counts(self) -> None:
        changed = copy.deepcopy(self.green)
        differ(changed[2])
        self.assertEqual(changed[2]['state'], 'pass')
        self.assertEqual(verdict(changed).suites['beta'][0], 'differ')

    def test_the_local_run_and_the_merged_shards_give_the_same_receipt(self) -> None:
        """N6: ``--all`` writes what the shards write one by one, in any order, under the command's own identity."""
        with TemporaryDirectory(prefix='nightly-all-') as scratch, patch.object(nightly, 'REGISTRY', REGISTRY), \
                patch.object(nightly, 'identity', return_value=NAMED), patch.object(nightly, 'host', return_value=ON), \
                redirect_stdout(io.StringIO()) as printed:
            one, other = Path(scratch) / 'all', Path(scratch) / 'shards'
            self.assertEqual(nightly.main(['--all', '--out', str(one)]), 0)
            for shard in ('beta/1/1', 'alpha/2/2', 'alpha/1/2'):
                self.assertEqual(nightly.main(['--shard', shard, '--out', str(other / shard.replace('/', '-'))]), 0)
            self.assertEqual(nightly.main(['--verify', str(other)]), 0)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                nightly.main(['--all', '--out', str(one)])     # a folder that holds receipts is never run into again
            timed = [{**receipt, 'seconds': 0} for receipt in nightly.load(one)]
            self.assertEqual(timed, [{**receipt, 'seconds': 0} for receipt in nightly.load(other)])
            self.assertEqual(len(timed), 3)
            self.assertEqual((one / 'summary.md').read_text().count('# Nightly parity: green with 2 known differences'), 1)
            self.assertEqual(nightly.main(['--all', '--suite', 'beta', '--out', str(Path(scratch) / 'part')]), 1)
        self.assertIn('alpha: shards none of 2 arrived', printed.getvalue())


class NoSilentSkip(TestCase):
    """N2: a host that does not answer, or is not there, fails the shard and is never a skip that passes."""

    def test_a_timeout_or_missing_libreoffice_fails_and_is_never_a_skip(self) -> None:
        with TemporaryDirectory(prefix='nightly-skip-') as scratch:
            base = Path(scratch).resolve()
            sleeper = base / 'soffice'
            sleeper.write_text('#!/bin/sh\nsleep 30\n', encoding='ascii')
            sleeper.chmod(0o755)

            def asleep(shard: int, of: int, limit: float) -> Measured:
                """A suite whose host never writes its done-file."""
                return nightly.from_outcome(parity.run_macro(base / 'profile', 'Standard.None.Run', {},
                                                             done=base / 'done.txt', limit=1.0, soffice=str(sleeper)))

            slow = replace(REGISTRY[1], run=asleep)
            with patch.object(parity, 'SOFFICE', str(sleeper)):
                receipt = nightly.run_shard(slow, 1, base / 'out', registry=REGISTRY, named=NAMED, on=ON)
            self.assertEqual(receipt['state'], 'timeout')
            self.assertIn('No done-file after 1 s', receipt['detail'])
            self.assertEqual(parity.holders(base / 'profile'), [])
            raising = replace(REGISTRY[1], run=lambda shard, of, limit: 1 // 0)
            raised = nightly.run_shard(raising, 1, base / 'out', registry=REGISTRY, named=NAMED, on=ON)
            self.assertEqual((raised['state'], raised['detail'][:19]), ('error', 'ZeroDivisionError: '))
            late = replace(REGISTRY[1], limit_s=-1.0)
            self.assertEqual(nightly.run_shard(late, 1, base / 'out', registry=REGISTRY, named=NAMED, on=ON)['state'],
                             'timeout')
            needs_calc = (REGISTRY[0], replace(REGISTRY[1], needs_calc=True), REGISTRY[2])
            for setting, code in (('1', 1), ('0', 0)):
                with self.subTest(required=setting), patch.object(parity, 'SOFFICE', None), \
                        patch.object(nightly, 'REGISTRY', needs_calc), patch.object(nightly, 'identity', return_value=NAMED), \
                        patch.object(nightly, 'host', return_value=ON), patch.dict(os.environ, {nightly.REQUIRE: setting}), \
                        redirect_stdout(io.StringIO()) as printed:
                    folder = base / f'missing-{setting}'
                    self.assertEqual(nightly.main(['--shard', 'beta/1/1', '--out', str(folder)]), code)
                    self.assertEqual(nightly.load(folder)[0]['state'], 'missing-host')
                    self.assertEqual('skipped (soffice was not found' in printed.getvalue(), setting == '0')
                    self.assertEqual(nightly.main(['--verify', str(folder)]), 1)
                    self.assertIn('# Nightly parity: red', printed.getvalue())

    def test_a_suite_that_is_not_built_cannot_be_run(self) -> None:
        with self.assertRaisesRegex(ValueError, 'gamma is not built: unit cp3-k4'), TemporaryDirectory() as scratch:
            nightly.run_shard(REGISTRY[2], 1, Path(scratch))


class Target(TestCase):
    """N10: the branch tested is the highest integration version, and its runner must write this schema version."""

    def test_the_target_is_the_highest_integration_version_and_has_a_matching_runner(self) -> None:
        heads = {'main': 'a', 'integration/1.9.0': 'b', 'integration/1.10.0': 'c', 'integration/foo': 'd',
                 'feat/integration/2.0.0': 'e'}
        listing = ''.join(f'{sha * 40}\trefs/heads/{name}\n' for name, sha in heads.items())
        self.assertEqual(nightly.resolve_target(listing), ('integration/1.10.0', 'c' * 40, ['integration/foo']))
        self.assertEqual(nightly.resolve_target(listing, 'main'), ('main', 'a' * 40, []))
        self.assertEqual(nightly.resolve_target(listing, 'gone'), ('', '', ['gone']))
        self.assertEqual(nightly.resolve_target('a\trefs/heads/main\nb\trefs/heads/integration/foo\n'),
                         ('', '', ['integration/foo']))
        with patch.object(sys, 'stdin', io.StringIO(listing)), redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(nightly.main(['--resolve-target']), 0)
        self.assertEqual(printed.getvalue(), f'state=run\nbranch=integration/1.10.0\nsha={"c" * 40}\n'
                         'reason=ignored: integration/foo\n')
        with patch.object(sys, 'stdin', io.StringIO('')), redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(nightly.main(['--resolve-target']), 0)
        self.assertEqual(printed.getvalue(), f'state=no-target\nbranch=\nsha=\nreason={nightly.NO_TARGET}\n')
        self.assertEqual(nightly.check_runner(ROOT), '')
        self.assertIn('schema version 1, and the workflow expects 2', nightly.check_runner(ROOT, 2))
        with TemporaryDirectory() as scratch:
            self.assertEqual(nightly.check_runner(Path(scratch)), 'the target has no tests/nightly_parity.py')
            with redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(nightly.main(['--check-runner', scratch]), 0)
        self.assertEqual(printed.getvalue(), 'state=incomplete\nreason=the target has no tests/nightly_parity.py\n')


class Workflow(TestCase):
    """N5 and N9: the workflow reads the repository, runs on a schedule or by hand, and passes receipts only."""

    text = WORKFLOW.read_text(encoding='utf-8')

    def job(self, name: str) -> str:
        """The text of one job."""
        found = re.search(rf'^  {name}:\n(.*?)(?=^  \w+:\n|\Z)', self.text, re.MULTILINE | re.DOTALL)
        assert found is not None, name
        return found.group(1)

    def test_the_workflow_targets_the_integration_branch_read_only(self) -> None:
        triggers = re.search(r'^on:\n(.*?)^(?=\S)', self.text, re.MULTILINE | re.DOTALL)
        assert triggers is not None
        self.assertEqual(re.findall(r'^  (\w+):', triggers.group(1), re.MULTILINE), ['schedule', 'workflow_dispatch'])
        self.assertEqual(re.findall(r'^      (\w+):', triggers.group(1), re.MULTILINE), ['branch'])
        self.assertRegex(triggers.group(1), r"- cron: '41 9 \* \* \*'")
        self.assertEqual(re.findall(r'^permissions:\n((?:  .*\n)+)', self.text, re.MULTILINE), ['  contents: read\n'])
        self.assertEqual(self.text.count('permissions:'), 1)
        uses = re.findall(r'uses: (\S+)', self.text)
        self.assertEqual(len(uses), 9)
        for action in uses:
            self.assertRegex(action, r'^actions/[\w-]+@[0-9a-f]{40}$')
        # Each pinned action is one the pull-request workflow already pins, at the same commit.
        self.assertLessEqual(set(uses), set(re.findall(r'uses: (\S+)', PULL_REQUESTS.read_text(encoding='utf-8'))))
        for word in ('actions/cache', 'pull_request', 'push:', 'secrets.', 'continue-on-error', 'contents: write'):
            self.assertNotIn(word, self.text)
        self.assertEqual(re.findall(r'pip install.*', self.text),
                         ['pip install --require-hashes -r tools/requirements-test.txt'])
        self.assertEqual(set(re.findall(r'runs-on: (\S+)', self.text)), {'ubuntu-24.04'})
        self.assertRegex(self.text, r"concurrency:\n  group: nightly-parity\n  cancel-in-progress: false\n")
        for setting in ("ENGINE_PARITY_REQUIRE_CALC: '1'", "NIGHTLY_REQUIRE: '1'",
                        f"NIGHTLY_SCHEMA: '{nightly.SCHEMA_VERSION}'"):
            self.assertRegex(self.text, rf'(?m)^env:\n(  .*\n)*  {setting}\n')
        shards = self.job('shards')
        self.assertIn('      fail-fast: false\n      max-parallel: 10\n'
                      '      matrix: ${{ fromJSON(needs.target.outputs.matrix) }}\n', shards)
        self.assertIn('timeout-minutes: ${{ matrix.timeout }}\n', shards)
        self.assertIn('python target/tests/nightly_parity.py --list-shards', self.job('target'))
        self.assertIn("if: always() && needs.target.result != 'skipped'\n", self.job('verify'))
        # A run with no runner at the target, another schema version or a failed target job is a failed run.
        first = self.job('verify').split('      - ')[1]
        for row in ("if: needs.target.outputs.state != 'run'\n", "STATE: ${{ needs.target.outputs.state || 'incomplete' }}\n"):
            self.assertIn(row, first)
        self.assertTrue(first.endswith('\n          [ "$STATE" = no-target ]\n'), first)
        self.assertIn('retention-days: 14', shards)

    def test_each_job_may_run_for_its_shard_limit_and_the_setup(self) -> None:
        matrix = nightly.list_shards()['include']
        self.assertEqual([entry['suite'] for entry in matrix], list(BUILT))
        for entry, suite in zip(matrix, nightly.REGISTRY):
            self.assertEqual(entry, {'suite': suite.id, 'shard': f'{suite.id}/1/1', 'name': f'{suite.id}-1-1',
                                     'needs_calc': True, 'timeout': entry['timeout']})
            self.assertGreaterEqual(entry['timeout'] * 60, suite.limit_s + nightly.SETUP_MINUTES * 60)
            self.assertLessEqual(suite.limit_s, 5400)
        # Set from the emulated container run, an upper bound: the codec passed 600 s there and the facts took 1,340 s.
        self.assertEqual([suite.limit_s for suite in nightly.REGISTRY[:4]], [3600, 3600, 1800, 900])
        self.assertEqual([entry['shard'] for entry in nightly.list_shards(REGISTRY)['include']],
                         ['alpha/1/2', 'alpha/2/2', 'beta/1/1'])
        with redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(nightly.main(['--list-shards']), 0)
        self.assertEqual(json.loads(printed.getvalue()), nightly.list_shards())

    def test_expected_and_actual_values_are_made_in_the_same_job(self) -> None:
        """N3 and N11: only receipts and difference lists leave a job, and nothing is handed to a suite."""
        shards, verify = self.job('shards'), self.job('verify')
        self.assertEqual(re.findall(r'^            receipts/(\S+)$', shards, re.MULTILINE),
                         ['receipt-*.json', 'differences-*.txt'])
        self.assertEqual(self.text.count('upload-artifact@'), 1)
        self.assertNotIn('download-artifact', shards + self.job('target'))
        self.assertEqual(re.findall(r'pattern: (\S+)', verify), ['receipt-*'])
        self.assertIn('python tests/nightly_parity.py --shard "$SHARD" --out receipts', shards)
        # A suite's function takes the shard, the split and the limit: no file of expected values can be passed in.
        for suite in nightly.REGISTRY:
            if suite.run is not None:
                self.assertEqual(suite.run.__code__.co_varnames[:suite.run.__code__.co_argcount], ('shard', 'of', 'limit'))
        self.assertEqual(sorted(path.name for path in (ROOT / 'tests').rglob('expected*.txt')), [])
        routes = {suite.id: suite.input_route for suite in nightly.REGISTRY}
        self.assertEqual({name: routes[name] for name in ('quote', 'kernel', 'seeded-vba', 'conversion', 'full')},
                         dict.fromkeys(('quote', 'kernel', 'seeded-vba', 'conversion', 'full'), 'transport'))
        self.assertEqual({route for route in routes.values()}, {'transport', 'sheet', 'python'})
        sheet_suites = [suite for suite in nightly.REGISTRY if suite.input_route == 'sheet']
        self.assertEqual([(suite.id, len(suite.read_changes)) for suite in sheet_suites], [('run-states', 2)])

    def test_the_pull_request_workflow_runs_this_module_once(self) -> None:
        self.assertEqual(PULL_REQUESTS.read_text(encoding='utf-8').count(
            "python -m unittest discover -s tests -p 'test_nightly_parity_workflow.py'\n"), 1)
        self.assertIn("python -m unittest discover -s tests -p 'test_nightly_parity_workflow.py'", self.job('shards'))


class Registry(TestCase):
    """The suites: which are built, what each pins, and that one not built is named and counted."""

    def test_the_built_suites_hold_the_pins_their_tests_hold(self) -> None:
        import engine_state_calc as calc
        import test_engine_facts_export as facts
        import test_engine_kernel_parity as kernel
        from engine_fixture_workbook import SAMPLE_ROWS
        from engine_state_cases import CASES

        suites = {suite.id: suite for suite in nightly.REGISTRY}
        self.assertEqual(len(suites), len(nightly.REGISTRY))
        self.assertEqual(tuple(name for name, suite in suites.items() if suite.built), BUILT)
        self.assertEqual(suites['codec'].pins['doubles'], nightly.CODEC_DOUBLES)
        self.assertEqual(suites['codec'].pins['compared'],
                         len(parity.transform_expected(parity.sample_values(nightly.CODEC_DOUBLES))))
        self.assertEqual(dict(suites['facts'].pins), {'compared': facts.VALUES, 'households': facts.HOUSEHOLDS,
                                                      'refusal_cases': facts.REFUSALS})
        self.assertEqual({suite.id: sorted(suite.measures) for suite in nightly.REGISTRY if suite.built},
                         dict.fromkeys(BUILT, []))
        self.assertEqual((suites['run-states'].pins['cases'], suites['run-states'].pins['read']),
                         (len(CASES), SAMPLE_ROWS))
        self.assertEqual(suites['run-states'].read_changes, tuple(' -> '.join(pair) for pair in calc.VALUE2_CHANGES))
        red = sorted(name for name in dir(kernel.KernelInLibreOffice) if name.startswith('test_red_until_'))
        self.assertEqual([name.split('|')[0] for name in suites['kernel-red'].known_failures], red)
        self.assertEqual(sorted(name.rsplit(' ', 5)[1] for name in suites['kernel-red'].known_failures),
                         sorted(kernel.RED_MODES))
        self.assertEqual(suites['kernel-red'].pins, {'compared': len(red)})
        self.assertNotEqual(nightly.registry_digest(), nightly.registry_digest(REGISTRY))
        self.assertNotEqual(nightly.registry_digest(), nightly.registry_digest(
            [replace(suites['codec'], pins={**suites['codec'].pins, 'compared': 362_744}), *nightly.REGISTRY[1:]]))

    def test_every_suite_not_built_is_named_with_its_unit(self) -> None:
        later = [suite for suite in nightly.REGISTRY if not suite.built]
        self.assertEqual([(suite.id, suite.unit, suite.shards) for suite in later], [
            ('quote', 'cp3-k4', 2), ('seeded-python', 'cp2-h3-2', 4), ('kernel', 'cp3-k5', 1), ('seeded-vba', 'cp3-k5', 4),
            ('words', 'cp3-k7', 1), ('full', 'cp3-k7', 13), ('conversion', 'cp3-k8', 1)])
        with TemporaryDirectory() as scratch:
            found = receipts(Path(scratch))
        text = nightly.summary_markdown(verdict(found), found, nightly.REGISTRY)
        self.assertIn('## Not built: 7 suites, 26 planned shards\n', text)
        for suite in later:
            self.assertIn(f'- {suite.id} (unit {suite.unit}, {suite.shards} shards): {suite.what}\n', text)

    def test_every_unit_is_a_task_of_the_plan(self) -> None:
        if not TASKS.is_file():
            self.skipTest(f'{TASKS.relative_to(ROOT)} is not on this branch: it arrives with the integration branch')
        tasks = {task['id'] for task in json.loads(TASKS.read_text(encoding='utf-8'))['tasks']}
        self.assertEqual(sorted({suite.unit for suite in nightly.REGISTRY} - tasks), [])

    def test_the_commands_that_need_no_calc_start_without_the_engine_modules(self) -> None:
        self.assertNotRegex(Path(nightly.__file__).read_text(encoding='utf-8'), r'(?m)^(import|from) (engine|test)_')


class Summary(TestCase):
    """N7: every count is printed, each from the receipt, and a difference is labelled by what a household sees."""

    def test_a_difference_is_classed_by_what_a_household_would_see(self) -> None:
        cases = (('Year!status', 1.0, 2.0, 0), ('Funding!request', 1.0, 1.0000000000000002, 0),
                 ('Year!shortfall_age', 70.0, 71.0, 1), ('Trial!failing', 0.0, 1.0, 1),
                 ('Year!wages', 100.49, 100.5, 3), ('Year!wages', 100.5, 100.50999, 4), ('Year!wages', 100.004, 100.005, 4),
                 ('Year!wages', -0.0, 0.0, 5), ('Year!wages', 1.0, 1.0000000000000002, 5), ('Year!wages', 2.5, 3.5, 3),
                 ('Year!wages', -0.5, -0.49999, 3), ('Year!wages', 1e300, float('inf'), 3), ('Year!wages', 0.125, 0.135, 4),
                 # A rate, an index, a divisor, an age, a share or a law cell feeds every later figure, whatever its size.
                 ('Year!cpi', 1.03, 1.0301, 2), ('Policy!niit_rate', 0.038, 0.0381, 2),
                 ('Assume!returns_retired_taxable', 0.05, 0.054, 2), ('Year!rmd_divisor', 26.5, 26.500000000000004, 2),
                 ('Year!age', 64.0, 65.0, 2), ('Policy!aca_band_1_low', 0.021, 0.0211, 2), ('Law!D144', 0.1, 0.11, 2),
                 # A field the registry holds no unit for is not taken to be a dollar amount.
                 ('Kernel!unknown', 1.0, 1.0000000000000002, 2),
                 # A whole number of cents shows another cent, or another dollar.
                 ('Pay!fixed_employer_cents_by_owner_primary', 12348.0, 12349.0, 4),
                 ('Pay!fixed_employer_cents_by_owner_primary', 12349.0, 12351.0, 3),
                 # The stub kernel echoes doubles; each is read as a dollar amount, by face value.
                 ('Stub!echo', 1.0, 1.0000000000000002, 5))
        for name, expected, actual, index in cases:
            with self.subTest(name, expected=expected, actual=actual):
                self.assertEqual(nightly.impact_class(name, expected.hex(), actual.hex()), nightly.IMPACTS[index])
        # Every facts field has the unit the facts contract gives it: 83 of the 198 are money.
        units = Counter(nightly.field_unit(name) for name in parity.FACT_FIELDS)
        self.assertEqual(units, Counter({'usd_nominal': 81, 'rate': 64, 'share': 25, 'flag': 8, 'count': 5, 'year': 4,
                                         'age': 3, 'index': 3, 'code': 2, 'usd_cents': 2, 'years': 1}))
        self.assertEqual(sum(units[unit] for unit in nightly.MONEY), 83)
        self.assertEqual((nightly.shown(2.5, 0), nightly.shown(-2.5, 0), nightly.shown(-0.001, 2), nightly.shown(1.005, 2)),
                         ('3', '-3', '0.00', '1.01'))

    def test_the_differences_kept_are_the_highest_classes_first(self) -> None:
        found = Measured()
        for year in range(25):
            found.differ('household a', year, 'Year!wages', (1.0).hex(), (1.0000000000000002).hex())
        found.differ('household a', 30, 'Run!status', (1.0).hex(), (2.0).hex())
        found.differ('household a', 31, 'Year!cpi', (1.0).hex(), (1.0000000000000002).hex())
        self.assertEqual(found.by_impact, {'less than a cent': 25, 'status or request': 1, nightly.IMPACTS[2]: 1})
        self.assertEqual(len(found.first), nightly.FIRST)
        self.assertEqual([(one['field'], one['year']) for one in found.first[:3]],
                         [('Run!status', '30'), ('Year!cpi', '31'), ('Year!wages', '0')])
        self.assertEqual(found.first[-1]['year'], str(nightly.FIRST - 3))

    def test_a_measure_a_suite_does_not_fill_is_named_not_shown_as_zero(self) -> None:
        with TemporaryDirectory() as scratch:
            found = receipts(Path(scratch))
        text = nightly.summary_markdown(verdict(found), found, REGISTRY)
        beta = text.split('## beta: pass\n')[1].split('\n## ')[0]
        for row in ('- near-zero years: not measured by this suite', '- refusals: not measured by this suite',
                    '- years between two dollars, by state: not measured by this suite'):
            self.assertIn(row + '\n', beta)
        self.assertNotIn('not measured', text.split('## alpha: pass\n')[1].split('\n## ')[0])
        self.assertIn('- impact classes: money fields by the displayed dollar and cent;', text)

    def test_the_summary_prints_every_count(self) -> None:
        with TemporaryDirectory() as scratch:
            found = receipts(Path(scratch))
        planted = (('Year!status', 1.0, 2.0), ('Year!shortfall_age', 70.0, 71.0), ('Year!wages', 100.49, 100.5),
                   ('Year!wages', 100.004, 100.005), ('Year!wages', 1.0, 1.0000000000000002))
        for name, expected, actual in planted:
            differ(found[2], name, expected, actual)
        found[2]['seconds'] = 55.5
        run = verdict(found)
        text = nightly.summary_markdown(run, found, REGISTRY)
        self.assertTrue(text.startswith('# Nightly parity: red\n'))
        self.assertEqual(text.count(nightly.LIBREOFFICE_ONLY), 1)
        beta = text.split('## beta: differ\n')[1].split('\n## ')[0]
        for row in ('- values: compared 4, differing 5, missing 0, extra 0, repeated 0',
                    '- pinned counts: compared 4, cases 2',
                    '- differing by field: Year!status 1, Year!shortfall_age 1, Year!wages 3',
                    f'- differing by impact: status or request 1, shortfall age or failing trial 1, {nightly.IMPACTS[2]} 0, '
                    'a displayed dollar 1, a displayed cent 1, less than a cent 1',
                    '- changed on read: 1; -0 -> 0', '- known failures: 2; one|field|path; two|field|path',
                    '- seconds: 55.5 against a limit of 60 a shard, 1 shards', '- reason: shard 1: 5 values differing',
                    '    - household path 1 year 3 Year!wages (less than a cent): expected 0x1.0000000000000p+0, '
                    'got 0x1.0000000000001p+0'):
            self.assertIn(row + '\n', beta)
        alpha = text.split('## alpha: pass\n')[1].split('\n## ')[0]
        for row in ('- values: compared 6, differing 0', '- near-zero years: 1 in VBA, 1 in Python',
                    '- refusals in VBA: InputAboveCap 2; in Python: InputAboveCap 2',
                    '- years between two dollars, by state: OR 6', '- seconds: 0.0 against a limit of 60 a shard, 2 shards'):
            self.assertIn(row, alpha)
        self.assertIn('## Near limit: beta\n', text)
        self.assertIn('## Not built: 1 suites, 3 planned shards\n\n- gamma (unit cp3-k4, 3 shards)', text)
        # Every figure a suite's rows print is a figure of its receipt (or a sum over its shards); none is made up.
        held = {str(number) for number in re.findall(r'\d+(?:\.\d+)?', json.dumps(found[2]))} | {'60'}
        rows = [row for row in beta.splitlines() if not row.startswith(('    - ', '- stand-in'))]
        self.assertEqual(sorted(set(re.findall(r'\d+(?:\.\d+)?', ' '.join(rows))) - held), [])
        self.assertEqual(sum(found[2]['by_impact'].values()), 5)
        calm = [*found[:2], dict(found[2], seconds=1.0)]
        self.assertIn('## Near limit: none\n', nightly.summary_markdown(verdict(calm), calm, REGISTRY))


class Adapters(TestCase):
    """Each built suite's function carries what the engines' comparison found into its receipt (stand-ins, no Calc)."""

    def reasons(self, run: Callable[..., Measured], **pins: int) -> list[str]:
        """Why one shard of a suite with this function and these pins ends ``differ``."""
        suite = Suite('delta', 'ops-nightly-parity', 'a stand-in', 'transport', run=run, pins=pins, needs_calc=False)
        with TemporaryDirectory() as scratch:
            receipt = nightly.run_shard(suite, 1, Path(scratch), named=NAMED, on=ON)
        self.assertEqual((receipt['state'], receipt['detail']), ('differ', ''))
        return receipt['reasons']

    def test_each_suite_carries_what_the_engines_found_into_the_receipt(self) -> None:
        import engine_fixture as fixture
        import engine_fixture_workbook as workbook
        import engine_state_calc as calc
        import engine_state_cases as cases

        def report(**counts: object) -> parity.ParityReport:
            """A stand-in comparison of one value, with the counts given."""
            return parity.ParityReport(**{'compared': 1, 'compared_by_field': {'Stub!echo': 1}, **counts})

        for name in ('missing', 'extra', 'repeated'):
            one = partial(lambda *_, name: nightly.from_reports({'part': report(**{name: 1})}), name=name)
            self.assertEqual(self.reasons(one, compared=1), [f'shard 1: 1 values {name}'])
        self.assertIn('without a decision: Stub!log', self.reasons(
            lambda *_: nightly.from_reports({'part': report(not_gated_fields=('Stub!log',))}), compared=1)[0])
        done = parity.Outcome('done', 0.0)
        found = SimpleNamespace(households={'a': report(), 'b': report(missing=1)}, unlisted=['stray'], absent=['b'],
                                refusal_cases=29, refusals=['case 7: VBA accepted, Python refused'])
        with patch.multiple(parity, create_profile=lambda *_: done, install_profile=lambda *_: None,
                            run_facts=lambda *_, **__: (done, found), run_codec=lambda *_, **__: (done, 1),
                            run_transform=lambda *_, **__: (done, report())), \
                patch.multiple(fixture, fixture_households=dict, export_facts=lambda *_: None), \
                patch.object(workbook, 'build_fixture'), patch.object(calc, 'install'), \
                patch.object(calc, 'run_case', return_value=(None, object())), \
                patch.object(cases, 'judge', return_value=SimpleNamespace(cells_compared=1, failures=('B2',), result='no')):
            self.assertEqual(self.reasons(nightly.facts, compared=2, households=2, refusal_cases=28), [
                'shard 1: 1 values missing', 'shard 1: 1 values extra', 'count households is 1, pinned 2',
                'count refusal_cases is 29, pinned 28',
                'a failure that is not pinned: refusal case 7: VBA accepted, Python refused'])
            self.assertEqual(self.reasons(partial(nightly.codec, count=3), compared=1, doubles=3, doubles_changed=0),
                             ['count doubles_changed is 1, pinned 0'])
            self.assertEqual(self.reasons(lambda *_: nightly.run_states(2, 2, 60.0), compared=9, cases=9),
                             ['shard 1: 9 values differing'])


class Identity(TestCase):
    """A receipt names the checkout's commit and tree, and a tree with an untracked file is not clean."""

    def test_an_untracked_or_changed_file_makes_the_checkout_not_clean(self) -> None:
        with TemporaryDirectory(prefix='nightly-identity-') as scratch:
            root = Path(scratch)

            def git(*arguments: str) -> str:
                """Run git in the scratch repository with a fictional identity."""
                return subprocess.run(['git', '-C', str(root), '-c', 'user.name=Pat Example', '-c',
                                       'user.email=pat@example.com', *arguments], capture_output=True, text=True,
                                      check=True).stdout.strip()

            git('init', '-q')
            (root / 'plan.txt').write_text('one\n', encoding='ascii')
            git('add', 'plan.txt')
            git('commit', '-q', '-m', 'one')
            named = nightly.identity(root)
            self.assertEqual(named, {'commit': git('rev-parse', 'HEAD'), 'tree': git('rev-parse', 'HEAD^{tree}'),
                                     'clean': True})
            for change in (lambda: (root / 'stray.txt').write_text('two\n', encoding='ascii'),
                           lambda: ((root / 'stray.txt').unlink(), (root / 'plan.txt').write_text('two\n'))):
                change()
                self.assertFalse(nightly.identity(root)['clean'])
                with TemporaryDirectory() as out:
                    for suite in REGISTRY[:2]:
                        for shard in range(1, suite.shards + 1):
                            nightly.run_shard(suite, shard, Path(out), registry=REGISTRY,
                                              named=nightly.identity(root), on=ON)
                    run = nightly.verify(nightly.load(Path(out)), REGISTRY, commit=named['commit'], tree=named['tree'])
                self.assertEqual(run.state, 'incomplete')
                self.assertIn('clean is False, not True', '\n'.join(run.reasons))


class PlantedChange(TestCase):
    """The codec suite in headless LibreOffice with a stub wrong by one unit in the last place (needs Calc)."""

    def test_a_planted_one_ulp_change_fails_by_field(self) -> None:
        from test_engine_parity import STUB_ENTRY, WRONG_BODY, stub

        count = 2001
        wrong = replace(nightly.REGISTRY[0], limit_s=300.0, pins={
            'compared': len(parity.transform_expected(parity.sample_values(count))), 'doubles': count, 'doubles_changed': 0},
            run=partial(nightly.codec, count=count, extra={'ParityStub': stub(WRONG_BODY)}, entry=STUB_ENTRY))
        with TemporaryDirectory(prefix='nightly-planted-') as scratch:
            receipt = nightly.run_shard(wrong, 1, Path(scratch), named=NAMED, on=ON)
            listed = (Path(scratch) / 'differences-codec-1-1.txt').read_text(encoding='ascii')
        if receipt['state'] in ('missing-host', 'timeout'):
            if nightly.required():
                self.fail(f'{nightly.REQUIRE}=1 and the planted change did not run: {receipt["detail"]}')
            self.skipTest(f'planted change skipped ({receipt["detail"]}); {nightly.REQUIRE}=1 makes this a failure')
        self.assertEqual((receipt['state'], receipt['detail']), ('differ', ''))
        self.assertEqual((receipt['by_field'], receipt['by_impact']), ({'Stub!echo': 2}, {'less than a cent': 2}))
        self.assertEqual(receipt['reasons'], ['shard 1: 2 values differing'])
        run = nightly.verify([receipt], [wrong], commit=NAMED['commit'], tree=NAMED['tree'])
        text = nightly.summary_markdown(run, [receipt], [wrong])
        self.assertEqual(run.state, 'red')
        for row in (' Stub!echo (less than a cent): expected -0x0.0p+0, got 0x0.0p+0',
                    ' Stub!echo (less than a cent): expected 0x1.0000000000000p+0, got 0x1.0000000000001p+0'):
            self.assertIn(row, text)
            self.assertIn(row, listed)
        print(f'\nplanted change in LibreOffice: {receipt["compared"]} values compared, {receipt["differing"]} differing, '
              f'both in Stub!echo and less than a cent, in {receipt["seconds"]} s')


if __name__ == '__main__':
    main()
