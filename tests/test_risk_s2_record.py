"""Hold the record of the engine after stage S2 (the brokerage income rule, H2), and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean, a folder that is not empty and a
   machine other than the one the market was recorded on.
2. The manifest is pinned here by hash; it names the stage, the engine commit and its
   ``tools`` tree, and lists every file with its hash. The folder holds those files and no other.
3. The stage S1c record with the stage S2 movement applied is this record, by hex: the base
   plans of ``golden/python_s1b`` (stage S1c moves none) with the S2 shifts and values, and
   the market of ``golden/python_s1c`` with the S2 market moves (the 2,000 endings and the
   33 stress codes number for number; each price path's entry from the S1c engine's audited
   amounts, which the S1c record holds by digest, with the S2 moves applied). The release
   tapes do not move.
4. The engine in this checkout at stage S2, with the plain state classes put back
   (``precision_moves.ENGINE``), gives the record, by hex.
5. The cap on money inputs (owner ruling of 2026-12-16, round 3) refuses nothing in any
   population: the base plans (the audit cases among them), the 2,000 release endings, the 33
   stress codes and the 312 price paths each run once, the refusals are counted per
   population and must be 0, and those runs (at stage S2) are the ones held to the record by hex.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from functools import cache
from subprocess import CalledProcessError
from typing import Any
from unittest import TestCase

import market_record
import precision_moves as moves
import precision_record
import python_baseline as baseline
import s2_record as record
import saved_ledger
from risk_engine import money_cap as cap
from test_python_baseline import differences

CENT = 0.005
MANIFEST_SHA256 = '5356a982e6dda6f5785d6b6ceeab38c57c48d997eeae71b8395c387518f11c06'
SEEN: Counter[str] = Counter()
# Money values the cap checks per population when every run is made here, not read from a kept run.
CHECKED = {'audit_cases': 3749, 'other_households': 4731, moves.RECORDED[1]: 492, moves.ENDINGS: 82,
           'stress_codes': 656, 'price_paths': 25596}


def tearDownModule() -> None:
    """Print what was compared, so that a figure in a description comes from a run."""
    print(f'\n{record.GOLDEN.name}: the stage S1c record with the S2 movement equals the record in {SEEN["plans"]} '
          f'base plans ({SEEN["numbers"]} numbers), {SEEN["market_numbers"]} market numbers and {SEEN["paths"]} price '
          f'paths by hex; the engine equals it in {SEEN["engine_plans"]} base plans and the whole market part; '
          f'{SEEN["not_compared"]} market entries not compared on this machine; {SEEN["cent"]} endings compared to the '
          f'cent on any machine')
    if engine_runs.cache_info().currsize:
        print('money cap, refusals per population: ' + '; '.join(
            f'{population} {outputs} ({checked} money values checked, {refused} refused)'
            for population, (outputs, checked, refused) in engine_runs()['cap'].items()))


def checked_some(population: str, checked: int) -> None:
    """Stop when a population's runs showed the cap no money value: its runs were kept from before, not made here."""
    if checked <= 0:
        raise AssertionError(f'{population}: 0 money values checked; its runs were not made by the money cap count')


def s1c_plan(population: str, name: str) -> moves.Parts:
    """Return one base plan of the stage S1c record: the S1b record, which stage S1c does not move."""
    return precision_record.read(population, name)


def with_s2(population: str, name: str, figures: moves.Parts) -> moves.Parts:
    """Apply the stage S2 shifts and values of one base plan."""
    return moves.placed(moves.shifted(figures, moves.stage_file(record.STAGE)[population].get(name, {})),
                        moves.stage_values(record.STAGE).get(population, {}).get(name, {}))


@cache
def engine_runs() -> dict[str, Any]:
    """Run every population once on the engine at stage S2 (plain state classes put back), counting per population what the money cap checked and refused.

    The market runs are kept by ``precision_moves``, so the tests below compare these same runs
    with the record. A refusal is counted and the run left out, never raised past the count.
    Every run and input kept before (by another module in the same process) is forgotten first,
    so the cap sees each population whole and the counts do not depend on test order; a
    population with no money value checked stops the runs.
    """
    saved_ledger.forget_inputs()
    moves.endings_at.cache_clear()
    moves.market_at.cache_clear()
    plans: dict[tuple[str, str], moves.Parts] = {}
    counts: dict[str, tuple[int, int, int]] = {}

    def counted(population: str, runs: dict[str, Callable[[], Any]], outputs: int | None = None,
                recorded: str | None = None) -> None:
        """Run each of a population's runs, keep a base plan's figures under its recorded population, and count."""
        before, refused = cap.SEEN.copy(), 0
        for name, run in runs.items():
            try:
                found = run()
            except cap.InputAboveCap:
                refused += 1
                continue
            if recorded:
                plans[(recorded, name)] = found
        checked = cap.SEEN['checked'] - before['checked']
        checked_some(population, checked)
        counts[population] = (outputs or len(runs), checked, refused)

    def plan(population: str, name: str) -> Callable[[], moves.Parts]:
        """Return the run of one base plan at stage S2 (the plain state classes put back)."""
        def run() -> moves.Parts:
            """Run the plan inside the stage S2 engine."""
            with moves.ENGINE[record.STAGE]():
                return moves.computed(population, name)
        return run

    households = moves.names(moves.RECORDED[0])
    for population, audit in (('audit_cases', True), ('other_households', False)):
        counted(population, {name: plan(moves.RECORDED[0], name) for name in households
                             if name.startswith('audit-') == audit}, recorded=moves.RECORDED[0])
    counted(moves.RECORDED[1], {name: plan(moves.RECORDED[1], name) for name in moves.names(moves.RECORDED[1])},
            recorded=moves.RECORDED[1])
    market = record.manifest()['counts']['market']
    counted(moves.ENDINGS, {baseline.EXAMPLE: lambda: moves.endings_at(record.STAGE)}, market[moves.ENDINGS])
    counted('stress_codes', {baseline.EXAMPLE: lambda: moves.market_at(record.STAGE, 'stress_codes', baseline.EXAMPLE)},
            market['stress_codes'])
    counted('price_paths', {name: (lambda name=name: moves.market_at(record.STAGE, 'price_paths', name))
                            for name in moves.market_names('price_paths')}, market['price_paths'])
    return {'plans': plans, 'cap': counts}


class CapTests(TestCase):
    """On any machine: the cap on money inputs refuses nothing in any population."""

    def test_no_population_has_a_refusal(self) -> None:
        """Every run of every population passes the cap; the base plans and audit cases number 55."""
        counts = engine_runs()['cap']
        self.assertEqual({population: refused for population, (_, _, refused) in counts.items()},
                         dict.fromkeys(counts, 0))
        self.assertEqual({population: outputs for population, (outputs, _, _) in counts.items()},
                         {'audit_cases': 23, 'other_households': 29, moves.RECORDED[1]: 3, moves.ENDINGS: 2000,
                          'stress_codes': 33, 'price_paths': 312})
        self.assertEqual(len(engine_runs()['plans']), 55)
        self.assertEqual({population: checked for population, (_, checked, _) in counts.items()}, CHECKED)

    def test_runs_another_module_kept_are_run_and_counted_again(self) -> None:
        """Market runs kept before this module (``test_risk_s3_record`` keeps the S2 price paths) are counted in full.

        Run after another module in one process, the cap counted 0 money values for the price
        paths, because their runs were already kept and the cap never saw them.
        """
        moves.endings_at(record.STAGE)
        moves.market_at(record.STAGE, 'stress_codes', baseline.EXAMPLE)
        for name in moves.market_names('price_paths'):
            moves.market_at(record.STAGE, 'price_paths', name)
        engine_runs.cache_clear()
        self.addCleanup(engine_runs.cache_clear)
        counts = engine_runs()['cap']
        self.assertEqual({population: checked for population, (_, checked, _) in counts.items()}, CHECKED)

    def test_a_population_with_no_value_checked_stops_the_runs(self) -> None:
        """A population whose runs show the cap no money value is an error, never a pass with 0 checked."""
        with self.assertRaisesRegex(AssertionError, 'price_paths: 0 money values checked'):
            checked_some('price_paths', 0)
        checked_some('price_paths', 1)


class RecorderTests(TestCase):
    """Only a clean checkout of the named ``tools`` tree, on the recording machine, may write the record, and only once."""

    def test_each_wrong_state_is_refused_and_the_right_one_is_not(self) -> None:
        """Another tree, a changed file, a present file and another machine each stop the recorder."""
        tree, other, machine = record.ENGINE_TREE, '0' * 40, baseline.read(baseline.EXAMPLE)['market']['machine']
        self.assertIsNone(record.refusal(tree, tree, '', [], machine))
        for state, said in (((other, tree, '', [], machine), 'tools folder of this checkout'),
                            ((tree, other, '', [], machine), 'tools folder of commit'),
                            ((tree, tree, ' M tools/risk_engine/quote.py', [], machine), 'not clean'),
                            ((tree, tree, '?? scratch.txt', [], machine), 'not clean'),
                            ((tree, tree, '', ['MANIFEST.json'], machine), 'never written over'),
                            ((tree, tree, '', [], 'linux-x86_64'), 'recorded on')):
            with self.subTest(state=state):
                self.assertIn(said, record.refusal(*state) or '')

    def test_writing_in_this_checkout_is_refused_and_changes_nothing(self) -> None:
        """``write`` asks ``refusal`` first: here the folder holds the record, so it stops before any file is opened."""
        before = {str(path): precision_record.digest(path) for path in sorted(record.GOLDEN.rglob('*')) if path.is_file()}
        try:
            with self.assertRaises(SystemExit) as refused:
                record.write()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertRegex(str(refused.exception.code), 'never written over|not clean|tools folder|recorded on')
        self.assertEqual({str(path): precision_record.digest(path) for path in sorted(record.GOLDEN.rglob('*'))
                          if path.is_file()}, before)


class RecordTests(TestCase):
    """The record is the named engine's, and it is the stage S1c record moved by the stage S2 section."""

    def test_the_manifest_is_pinned_and_lists_exactly_the_files(self) -> None:
        """The manifest's hash, its names, its counts and each file's hash are the reviewed ones."""
        self.assertEqual(precision_record.digest(record.MANIFEST), MANIFEST_SHA256)
        found = record.manifest()
        self.assertEqual((found['schema'], found['stage'], found['engine_commit'], found['engine_tools_tree'],
                          found['inputs']), (record.SCHEMA, record.STAGE, record.ENGINE_COMMIT, record.ENGINE_TREE,
                                             record.INPUTS))
        self.assertEqual(found['machine'], baseline.read(baseline.EXAMPLE)['market']['machine'])
        on_disk = {str(path.relative_to(record.GOLDEN)) for path in record.GOLDEN.rglob('*') if path.is_file()}
        self.assertEqual(on_disk, {record.MANIFEST.name, *found['files']})
        for name, digest in found['files'].items():
            self.assertEqual(precision_record.digest(record.GOLDEN / name), digest, name)
        self.assertEqual(found['counts']['market'], market_record.counts(record.read_market()))
        self.assertEqual(found['counts']['households']['plans'] + found['counts']['older_plans']['plans'], 55)
        self.assertEqual(moves.previous('S3'), record.STAGE)

    def test_the_s1c_base_plans_with_the_s2_movement_are_the_record(self) -> None:
        """All 55 base plans, every number and every value, by hex; stage S1c moves none of them."""
        for population in moves.RECORDED:
            self.assertEqual(moves.stage_file('S1c')[population], {})
            for name in moves.names(population):
                with self.subTest(population=population, plan=name):
                    expected, found = with_s2(population, name, s1c_plan(population, name)), record.read(population, name)
                    self.assertEqual(differences(expected, found)[:12], [])
                    self.assertEqual(expected, found)
                    SEEN['plans'] += 1
                    SEEN['numbers'] += baseline.count_numbers(found['ledger']) + baseline.count_numbers(found['funding'])
        self.assertEqual(SEEN['plans'], 55)

    def test_the_s1c_endings_and_stresses_with_the_s2_movement_are_the_record(self) -> None:
        """The 2,000 endings and the 33 stress codes of the S1c record, moved by the S2 section, by hex; the tapes stay."""
        before, after = market_record.read(), record.read_market()
        section = moves.summary()['stages'][record.STAGE][moves.ENDINGS]
        for population in (moves.ENDINGS, 'stress_codes'):
            with self.subTest(population=population):
                moved = moves.moved_figures(before[population],
                                            moves.stage_file(record.STAGE)[population].get(baseline.EXAMPLE, {}),
                                            moves.stage_values(record.STAGE).get(population, {}).get(baseline.EXAMPLE))
                self.assertEqual(moved, after[population])
                SEEN['market_numbers'] += sum(baseline.is_hex(value) for value in moved.values())
        self.assertEqual(before['release_digests'], {**section['before'], 'failing_trials': section['failing_trials']['before']})
        self.assertEqual(after['release_digests'], {**section['after'], 'failing_trials': section['failing_trials']['after']})
        self.assertEqual(after['tapes'], before['tapes'])

    def test_one_number_one_double_away_is_seen(self) -> None:
        """A record that differs from the movement's result by one representable double fails each comparison."""
        population, name = moves.RECORDED[0], baseline.EXAMPLE
        found = record.read(population, name)
        place = next(place for place, value in moves.flat(found) if baseline.is_hex(value) and float.fromhex(value) > 1)
        nudged = moves.shifted(found, {place: 1})
        self.assertEqual(len(differences(with_s2(population, name, s1c_plan(population, name)), nudged)), 1, place)
        stresses = record.read_market()['stress_codes']
        planted = moves.moved_figures(stresses, {'2011.end': 1})
        self.assertEqual([place for place in stresses if stresses[place] != planted[place]], ['2011.end'])


class MarketTests(TestCase):
    """On the recording machine: the price paths of S1c moved by S2 are the record, and the engine is the record."""

    def setUp(self) -> None:
        """Run only where the market was recorded: its numbers pass through the host's power and exponential."""
        if baseline.machine() != record.manifest()['machine']:
            SEEN['not_compared'] += record.manifest()['counts']['market']['price_paths']
            self.skipTest(f'not compared by hex: the market was recorded on {record.manifest()["machine"]}')

    def test_the_s1c_price_paths_with_the_s2_movement_are_the_record(self) -> None:
        """Each of the 312 price paths: the S1c engine's amounts give the S1c entry, and moved by S2 the S2 entry."""
        moves.unless_all_stages(self, 'the 312 S1c price paths moved by S2 are the S2 record')
        before, after = market_record.read()['price_paths'], record.read_market()['price_paths']
        for name in moves.market_names('price_paths'):
            with self.subTest(household=name):
                earlier, _ = moves.market_at('S1c', 'price_paths', name)
                self.assertEqual(market_record.path_entries(earlier), before[name])
                moved = moves.moved_figures(earlier, moves.stage_file(record.STAGE)['price_paths'].get(name, {}),
                                            moves.stage_values(record.STAGE)['price_paths'].get(name))
                self.assertEqual(market_record.path_entries(moved), after[name])
                SEEN['paths'] += len(after[name])
        self.assertEqual(SEEN['paths'], 312)

    def test_the_engine_is_the_record(self) -> None:
        """The engine at stage S2 (the plain state classes put back) gives every base plan and the whole market part by hex."""
        for population in moves.RECORDED:
            for name in moves.names(population):
                with self.subTest(population=population, plan=name):
                    found = engine_runs()['plans'][(population, name)]
                    self.assertEqual(differences(record.read(population, name), found)[:12], [])
                    self.assertEqual(record.read(population, name), found)
                    SEEN['engine_plans'] += 1
        self.assertEqual(market_record.measured(record.STAGE), record.read_market())



class ElsewhereTests(TestCase):
    """On any machine: the engine keeps every outcome of the stage S2 record, and each ending to the cent."""

    def test_the_engine_keeps_every_outcome_and_each_ending_to_the_cent(self) -> None:
        """The 2,000 endings and 33 stress codes, and the 312 price paths: ages and cut years exactly, endings within half a cent."""
        contents = record.read_market()
        found = {moves.ENDINGS: moves.ending_figures(moves.endings_at(record.STAGE))[0],
                 'stress_codes': moves.market_at(record.STAGE, 'stress_codes', baseline.EXAMPLE)[0]}
        for population, figures in found.items():
            expected = contents[population]
            self.assertEqual(figures.keys(), expected.keys())
            for place, value in expected.items():
                if baseline.is_hex(value):
                    self.assertLessEqual(abs(float.fromhex(figures[place]) - float.fromhex(value)), CENT, place)
                    SEEN['cent'] += 1
                else:
                    self.assertEqual(figures[place], value, place)
        for name, paths in contents['price_paths'].items():
            figures = moves.market_at(record.STAGE, 'price_paths', name)[0]
            for label, entry in paths.items():
                self.assertEqual(figures[f'{label}.first_shortfall_age'], entry['first_shortfall_age'], (name, label))
                self.assertLessEqual(abs(float.fromhex(figures[f'{label}.end']) - float.fromhex(entry['end'])), CENT)
                SEEN['cent'] += 1
        self.assertEqual(SEEN['cent'], 2000 + 33 + 312)
