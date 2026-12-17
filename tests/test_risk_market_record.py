"""Hold the market record of the engine after stage S1c, and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean, a folder that is not empty and a
   machine other than the one the market was recorded on.
2. The manifest is pinned here by hash; it names the stage, the engine commit and its
   ``tools`` tree, says the base plans are those of ``golden/python_s1b``, and lists every
   file with its hash. The folder holds those files and no other.
3. The record agrees with the movement file without running the engine: its endings digests
   and failing trials are the stage S1c section's, and its first shortfall ages and cut
   years are the v1.7.0 pins'.
4. The engine at stage S1b (the oracle's old route) with the stage S1c movement applied is
   this record, number for number, by hex: the 2,000 endings, the 33 stress codes and every
   audited amount of the 312 household price paths. Stage S1c moves no base plan, so the S1b
   record with that section applied is the S1b record (``test_risk_precision_record``).
5. The engine at stage S1c (the engine in this checkout with the brokerage rule before H2 put
   back, ``precision_moves.ENGINE``) gives the record, by hex on the recording machine. On any
   other machine first shortfall ages, cut years and counts must match and endings must be
   within half a cent, for the 2,000 endings, the 33 stress codes and the 312 household price
   paths; the numbers not compared by hex are counted.
"""

from __future__ import annotations

from collections import Counter
from subprocess import CalledProcessError
from typing import Any
from unittest import TestCase

import market_record as record
import precision_moves as moves
import price_routes
import python_baseline as baseline
from test_risk_market import RELEASE_RUN_STRESSES, STRESSES

MANIFEST_SHA256 = '4fa444fe6708d2cba6fbf6e65b950cc2fac66bb22cb170250e7931d8588af174'
CENT = 0.005
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Print what was compared, so that a figure in a description comes from a run."""
    print(f'\n{record.GOLDEN.name}: stage S1b with the S1c movement equals the record in {SEEN["moved_numbers"]} market '
          f'numbers and {SEEN["moved_paths"]} price paths by hex; the engine equals it in {SEEN["engine_numbers"]} '
          f'numbers and {SEEN["engine_paths"]} price paths by hex; {SEEN["cent"]} endings compared to the cent on '
          f'any machine; {SEEN["not_compared"]} audited amounts not compared by hex on this machine')


def differing(expected: dict[str, Any], found: dict[str, Any]) -> list[str]:
    """Name each place whose value differs between two sets of market figures, by hex."""
    return [f'{place}: {expected.get(place)!r} != {found.get(place)!r}'
            for place in sorted(expected.keys() | found.keys()) if expected.get(place) != found.get(place)]


class RecorderTests(TestCase):
    """Only a clean checkout of the named ``tools`` tree, on the recording machine, may write the record, and only once."""

    def test_each_wrong_state_is_refused_and_the_right_one_is_not(self) -> None:
        """Another tree, a changed file, a present file and another machine each stop the recorder."""
        tree, other, machine = record.ENGINE_TREE, '0' * 40, baseline.read(baseline.EXAMPLE)['market']['machine']
        self.assertIsNone(record.refusal(tree, tree, '', [], machine))
        for state, said in (((other, tree, '', [], machine), 'tools folder of this checkout'),
                            ((tree, other, '', [], machine), 'tools folder of commit'),
                            ((tree, tree, ' M tools/risk_engine/market.py', [], machine), 'not clean'),
                            ((tree, tree, '?? scratch.txt', [], machine), 'not clean'),
                            ((tree, tree, '', ['MANIFEST.json'], machine), 'never written over'),
                            ((tree, tree, '', [], 'linux-x86_64'), 'recorded on')):
            with self.subTest(state=state):
                self.assertIn(said, record.refusal(*state) or '')

    def test_writing_in_this_checkout_is_refused_and_changes_nothing(self) -> None:
        """``write`` asks ``refusal`` first: here the folder holds the record, so it stops before any file is opened."""
        before = {path.name: record.precision_record.digest(path) for path in sorted(record.GOLDEN.iterdir())}
        try:
            with self.assertRaises(SystemExit) as refused:
                record.write()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertRegex(str(refused.exception.code), 'never written over|not clean|tools folder|recorded on')
        self.assertEqual({path.name: record.precision_record.digest(path) for path in sorted(record.GOLDEN.iterdir())},
                         before)


class RecordTests(TestCase):
    """The record is the named engine's, and it agrees with the movement file and the pins."""

    def test_the_manifest_is_pinned_and_lists_exactly_the_files(self) -> None:
        """The manifest's hash, its names, its counts and each file's hash are the reviewed ones."""
        self.assertEqual(record.precision_record.digest(record.MANIFEST), MANIFEST_SHA256)
        found = record.manifest()
        self.assertEqual((found['schema'], found['stage'], found['engine_commit'], found['engine_tools_tree'],
                          found['base_plans'], found['inputs']),
                         (record.SCHEMA, record.STAGE, record.ENGINE_COMMIT, record.ENGINE_TREE, record.BASE, record.INPUTS))
        self.assertEqual(found['machine'], baseline.read(baseline.EXAMPLE)['market']['machine'])
        self.assertEqual({path.name for path in record.GOLDEN.iterdir()}, {record.MANIFEST.name, *found['files']})
        for name, digest in found['files'].items():
            self.assertEqual(record.precision_record.digest(record.GOLDEN / name), digest, name)
        self.assertEqual(found['counts'], record.counts(record.read()))
        self.assertEqual(found['counts'], {'release_endings': 2000, 'stress_codes': 33, 'households': 52,
                                           'price_paths': 312, 'price_path_amounts': 1260984, 'tape_outcomes': 2033})
        self.assertIn(record.STAGE, moves.STAGES)

    def test_the_record_agrees_with_the_movement_file_and_the_pins(self) -> None:
        """Endings digests and failing trials are the section's; ages and cut years are v1.7.0's; S1c moves no base plan."""
        contents, section = record.read(), moves.summary()['stages'][record.STAGE]
        endings = section[moves.ENDINGS]
        self.assertEqual(contents['release_digests'], {**endings['after'], 'failing_trials': endings['failing_trials']['after']})
        self.assertEqual(endings['failing_trials']['before'], endings['failing_trials']['after'])
        stresses = contents['stress_codes']
        for code, (age, _, cut_years) in {**STRESSES, **RELEASE_RUN_STRESSES}.items():
            self.assertEqual((stresses[f'{code}.first_shortfall_age'], stresses[f'{code}.cut_years']), (age, cut_years), code)
        self.assertEqual(sum(section[population]['moved'] for population in moves.RECORDED), 0)
        self.assertEqual({population: moves.stage_file(record.STAGE)[population] for population in moves.RECORDED},
                         {population: {} for population in moves.RECORDED})

    def test_one_number_one_double_away_is_seen(self) -> None:
        """A record that differs from the movement's result by one representable double fails the comparison."""
        stresses = record.read()['stress_codes']
        place = '2011.end'
        nudged = moves.moved_figures(stresses, {place: 1})
        self.assertEqual(differing(stresses, nudged), [f'{place}: {stresses[place]!r} != {nudged[place]!r}'])


class MovementTests(TestCase):
    """Stage S1b with the stage S1c movement is the record, and the engine is the record."""

    def setUp(self) -> None:
        """Run only where the market was recorded: its numbers pass through the host's power and exponential."""
        if baseline.machine() != record.manifest()['machine']:
            SEEN['not_compared'] += record.manifest()['counts']['price_path_amounts']
            self.skipTest(f'not compared by hex: the market was recorded on {record.manifest()["machine"]}')

    def test_the_s1b_market_with_the_s1c_movement_is_the_record(self) -> None:
        """2,000 endings, 33 stress codes and the 312 household price paths, every number by hex."""
        moves.unless_all_stages(self, 'the S1b market moved by S1c is the S1c record (2,033 outcomes, 312 price paths)')
        contents, shifts = record.read(), moves.stage_file(record.STAGE)
        for population in (moves.ENDINGS, 'stress_codes'):
            with self.subTest(population=population):
                if population == moves.ENDINGS:
                    earlier, _ = moves.ending_figures(moves.endings_at('S1b'))
                else:
                    earlier, _ = moves.market_at('S1b', population, baseline.EXAMPLE)
                moved = moves.moved_figures(earlier, shifts[population].get(baseline.EXAMPLE, {}))
                self.assertEqual(differing(contents[population], moved)[:12], [])
                SEEN['moved_numbers'] += sum(baseline.is_hex(value) for value in moved.values())
        for name in moves.market_names('price_paths'):
            with self.subTest(household=name):
                earlier, _ = moves.market_at('S1b', 'price_paths', name)
                moved = moves.moved_figures(earlier, shifts['price_paths'].get(name, {}))
                self.assertEqual(record.path_entries(moved), contents['price_paths'][name])
                SEEN['moved_paths'] += len(contents['price_paths'][name])

    def test_a_price_path_amount_one_double_away_changes_its_entry(self) -> None:
        """One audited amount of one path moved by one double changes that path's recorded digest and nothing else."""
        figures, _ = moves.market_at(record.STAGE, 'price_paths', baseline.EXAMPLE)
        expected = record.read()['price_paths'][baseline.EXAMPLE]
        self.assertEqual(record.path_entries(figures), expected)
        # The record's form is the price-route record's: the same entry from the audited runs themselves.
        with moves.ENGINE[record.STAGE]():
            self.assertEqual({label: price_routes.entry(path, returns, inflation)
                              for label, path, returns, inflation in moves.household_paths(baseline.EXAMPLE)}, expected)
        place = next(place for place in figures if place.startswith('entered.') and baseline.is_hex(figures[place])
                     and not place.endswith('.end'))
        planted = record.path_entries(moves.moved_figures(figures, {place: 1}))
        self.assertEqual([label for label in expected if planted[label] != expected[label]], ['entered'])
        self.assertNotEqual(planted['entered']['amounts_sha256'], expected['entered']['amounts_sha256'])

    def test_the_engine_is_the_record(self) -> None:
        """The engine at stage S1c gives every recorded number by hex, and the tapes' fingerprints."""
        moves.unless_all_stages(self, 'the engine at S1c is the S1c market record (test_risk_s2_record holds S2)')
        self.assertEqual(record.measured(), record.read())
        contents = record.read()
        SEEN['engine_numbers'] += sum(baseline.is_hex(value) for population in (moves.ENDINGS, 'stress_codes')
                                      for value in contents[population].values())
        SEEN['engine_paths'] += record.counts(contents)['price_paths']


class ElsewhereTests(TestCase):
    """On any machine: whole outcomes exactly and endings to the cent."""

    def test_the_engine_keeps_every_outcome_and_each_ending_to_the_cent(self) -> None:
        """First shortfall ages, cut years and counts of the 2,000 endings and 33 stresses; endings within half a cent."""
        contents = record.read()
        found = moves.ending_figures(moves.endings_at(record.STAGE))[0]
        stresses = moves.market_at(record.STAGE, 'stress_codes', baseline.EXAMPLE)[0]
        for population, figures in ((moves.ENDINGS, found), ('stress_codes', stresses)):
            expected = contents[population]
            self.assertEqual(figures.keys(), expected.keys())
            for place, value in expected.items():
                if baseline.is_hex(value):
                    self.assertLessEqual(abs(float.fromhex(figures[place]) - float.fromhex(value)), CENT, place)
                    SEEN['cent'] += 1
                else:
                    self.assertEqual(figures[place], value, place)

    def test_the_engine_keeps_each_price_path_outcome_and_ending_to_the_cent(self) -> None:
        """Each of the 312 household price paths: its first shortfall age exactly, its ending within half a cent."""
        moves.unless_all_stages(self, 'the 312 price paths at S1c to the cent (test_risk_s2_record holds S2)')
        contents = record.read()['price_paths']
        self.assertEqual(sum(len(paths) for paths in contents.values()), 312)
        for name, paths in contents.items():
            figures = moves.market_at(record.STAGE, 'price_paths', name)[0]
            for label, expected in paths.items():
                with self.subTest(plan=name, path=label):
                    self.assertEqual(figures[f'{label}.first_shortfall_age'], expected['first_shortfall_age'])
                    self.assertLessEqual(abs(float.fromhex(figures[f'{label}.end']) - float.fromhex(expected['end'])),
                                         CENT)
                    SEEN['cent'] += 1
