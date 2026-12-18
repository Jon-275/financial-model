"""Hold the record of the engine after stage S3 (one state form), and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean, a folder that is not empty and a
   machine other than the one the market was recorded on.
2. The manifest is pinned here by hash; it names the stage, the engine commit and its
   ``tools`` tree, and lists every file with its hash. The folder holds those files and no other.
3. The stage S2 record with the stage S3 movement applied is this record, by hex: the base
   plans of ``golden/python_s2`` with the S3 shifts and values, and its market with the S3
   market moves (the 2,000 endings and the 33 stress codes number for number; each price
   path's entry from the S2 engine's audited amounts, which the S2 record holds by digest,
   with the S3 moves applied). The release tapes do not move.
4. The engine at stage S3 (``precision_moves.ENGINE``: since P-5 the stage S3 funding search
   and shortfall age put back, ``funding_s3.undone``) gives the record, by hex.
"""

from __future__ import annotations

from collections import Counter
from subprocess import CalledProcessError
from unittest import TestCase

import market_record
import precision_moves as moves
import precision_record
import python_baseline as baseline
import s2_record
import s3_record as record
from test_python_baseline import differences

CENT = 0.005
MANIFEST_SHA256 = '435625630af1c6082dffd0675cf632193041023d0c796f658691fcfb4878da42'
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Print what was compared, so that a figure in a description comes from a run."""
    print(f'\n{record.GOLDEN.name}: the stage S2 record with the S3 movement equals the record in {SEEN["plans"]} '
          f'base plans ({SEEN["numbers"]} numbers), {SEEN["market_numbers"]} market numbers and {SEEN["paths"]} price '
          f'paths by hex; the engine equals it in {SEEN["engine_plans"]} base plans and the whole market part; '
          f'{SEEN["not_compared"]} market entries not compared on this machine; {SEEN["cent"]} endings compared to the '
          f'cent on any machine')


def s2_plan(population: str, name: str) -> moves.Parts:
    """Return one base plan of the stage S2 record."""
    return s2_record.read(population, name)


def with_s3(population: str, name: str, figures: moves.Parts) -> moves.Parts:
    """Apply the stage S3 shifts and values of one base plan."""
    return moves.placed(moves.shifted(figures, moves.stage_file(record.STAGE)[population].get(name, {})),
                        moves.stage_values(record.STAGE).get(population, {}).get(name, {}))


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
    """The record is the named engine's, and it is the stage S2 record moved by the stage S3 section."""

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
        self.assertIn(record.STAGE, moves.STAGES)

    def test_the_s2_base_plans_with_the_s3_movement_are_the_record(self) -> None:
        """All 55 base plans, every number and every value, by hex."""
        for population in moves.RECORDED:
            for name in moves.names(population):
                with self.subTest(population=population, plan=name):
                    expected, found = with_s3(population, name, s2_plan(population, name)), record.read(population, name)
                    self.assertEqual(differences(expected, found)[:12], [])
                    self.assertEqual(expected, found)
                    SEEN['plans'] += 1
                    SEEN['numbers'] += baseline.count_numbers(found['ledger']) + baseline.count_numbers(found['funding'])
        self.assertEqual(SEEN['plans'], 55)

    def test_the_s2_endings_and_stresses_with_the_s3_movement_are_the_record(self) -> None:
        """The 2,000 endings and the 33 stress codes of the S2 record, moved by the S3 section, by hex; the tapes stay."""
        before, after = s2_record.read_market(), record.read_market()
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
        self.assertEqual(len(differences(with_s3(population, name, s2_plan(population, name)), nudged)), 1, place)
        stresses = record.read_market()['stress_codes']
        planted = moves.moved_figures(stresses, {'2011.end': 1})
        self.assertEqual([place for place in stresses if stresses[place] != planted[place]], ['2011.end'])


class MarketTests(TestCase):
    """On the recording machine: the price paths of S2 moved by S3 are the record, and the engine is the record."""

    def setUp(self) -> None:
        """Run only where the market was recorded: its numbers pass through the host's power and exponential."""
        if baseline.machine() != record.manifest()['machine']:
            SEEN['not_compared'] += record.manifest()['counts']['market']['price_paths']
            self.skipTest(f'not compared by hex: the market was recorded on {record.manifest()["machine"]}')

    def test_the_s2_price_paths_with_the_s3_movement_are_the_record(self) -> None:
        """Each of the 312 price paths: the S2 engine's amounts give the S2 entry, and moved by S3 the S3 entry."""
        before, after = s2_record.read_market()['price_paths'], record.read_market()['price_paths']
        for name in moves.market_names('price_paths'):
            with self.subTest(household=name):
                earlier, _ = moves.market_at('S2', 'price_paths', name)
                self.assertEqual(market_record.path_entries(earlier), before[name])
                moved = moves.moved_figures(earlier, moves.stage_file(record.STAGE)['price_paths'].get(name, {}),
                                            moves.stage_values(record.STAGE)['price_paths'].get(name))
                self.assertEqual(market_record.path_entries(moved), after[name])
                SEEN['paths'] += len(after[name])
        self.assertEqual(SEEN['paths'], 312)

    def test_the_engine_is_the_record(self) -> None:
        """The engine at stage S3 gives every base plan and the whole market part by hex."""
        for population in moves.RECORDED:
            for name in moves.names(population):
                with self.subTest(population=population, plan=name), moves.ENGINE[record.STAGE]():
                    self.assertEqual(differences(record.read(population, name), moves.computed(population, name))[:12], [])
                    SEEN['engine_plans'] += 1
        self.assertEqual(market_record.measured(record.STAGE), record.read_market())



class ElsewhereTests(TestCase):
    """On any machine: the engine at stage S3 keeps every outcome of its record, and each ending to the cent."""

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
