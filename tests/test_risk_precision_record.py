"""Hold the record of the engine after stage S1b, and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean, and a folder that is not empty.
2. The manifest is pinned here by hash; it names the stage, the engine commit and its
   ``tools`` tree, says the market part is not recorded, and lists every file with its hash.
   The folder holds those files and no other.
3. The v1.7.0 records with the movement sections up to the record's stage applied are this
   record, number for number, by hex. Neither was made from the other: the sections were
   measured before the record was written, and the record is the engine's own output.
4. The engine in this checkout gives the record with the movement sections of every later
   stage applied, by hex: stage S1c moves no base plan, and stage S2 (H2) moves numbers and
   sets the values its section names.
"""

from __future__ import annotations

from subprocess import CalledProcessError
from typing import Any
from unittest import TestCase

import precision_moves as moves
import precision_record as record
import python_baseline as baseline
from test_python_baseline import differences

MANIFEST_SHA256 = '6024027df34d0d416c0286142b659523e35b2b5ad4821a49e51a28b0ebde04d3'
COMPARED = {'plans': 0, 'numbers': 0, 'sections': 0, 'engine_plans': 0, 'engine_numbers': 0}


def tearDownModule() -> None:
    """Print what was compared, so that a figure in a description comes from a run."""
    print(f'\n{record.GOLDEN.name}: the v1.7.0 records with {COMPARED["sections"]} movement sections applied equal '
          f'the record in {COMPARED["plans"]} plans, {COMPARED["numbers"]} numbers by hex; the engine equals it in '
          f'{COMPARED["engine_plans"]} plans, {COMPARED["engine_numbers"]} numbers; market part not recorded')


def numbers(figures: dict[str, Any]) -> int:
    """Count the numbers of one plan's ledger and funding results."""
    return baseline.count_numbers(figures['ledger']) + baseline.count_numbers(figures['funding'])


def moved(expected: dict[str, Any], found: dict[str, Any]) -> list[str]:
    """Name each ledger or funding number of one plan that differs, by hex."""
    return (differences(expected['ledger'], found['ledger'], 'ledger')
            + differences(expected['funding'], found['funding'], 'funding'))


class RecorderTests(TestCase):
    """Only a clean checkout of the named ``tools`` tree may write the record, and only once."""

    def test_each_wrong_state_is_refused_and_the_right_one_is_not(self) -> None:
        """Another tree at HEAD or at the named commit, a changed file and a present file each stop the recorder."""
        tree, other = record.ENGINE_TREE, '0' * 40
        self.assertIsNone(record.refusal(tree, tree, '', []))
        for state, said in (((other, tree, '', []), 'tools folder of this checkout'),
                            ((tree, other, '', []), 'tools folder of commit'),
                            ((tree, tree, ' M tools/risk_engine/facts.py', []), 'not clean'),
                            ((tree, tree, '?? scratch.txt', []), 'not clean'),
                            ((tree, tree, '', ['MANIFEST.json']), 'never written over')):
            with self.subTest(state=state):
                self.assertIn(said, record.refusal(*state) or '')

    def test_the_checkout_state_is_read_from_git(self) -> None:
        """The recorder reads two tree names, the status and the folder; the named commit has the named tree."""
        try:
            head, named, status, present = record.checkout_state()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertEqual((len(head), named), (40, record.ENGINE_TREE))
        self.assertIsInstance(status, str)
        self.assertEqual(present, sorted(present))

    def test_writing_in_this_checkout_is_refused_and_changes_nothing(self) -> None:
        """``write`` asks ``refusal`` first: here the folder holds the record, so it stops before any file is opened."""
        def contents() -> dict[str, str]:
            """Hash every file of the record's folder."""
            return {path.relative_to(record.GOLDEN).as_posix(): record.digest(path)
                    for path in sorted(record.GOLDEN.rglob('*')) if path.is_file()}

        before = contents()
        try:
            with self.assertRaises(SystemExit) as refused:
                record.write()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertRegex(str(refused.exception.code), 'never written over|not clean|tools folder')
        self.assertEqual(contents(), before)


class RecordTests(TestCase):
    """The record is the named engine's, and the v1.7.0 records and the movement sections add up to it."""

    def test_the_manifest_is_pinned_and_lists_exactly_the_files(self) -> None:
        """The manifest's hash, its names and each file's hash are the reviewed ones; the folder holds nothing else."""
        self.assertEqual(record.digest(record.MANIFEST), MANIFEST_SHA256)
        found = record.manifest()
        self.assertEqual((found['schema'], found['stage'], found['engine_commit'], found['engine_tools_tree']),
                         (record.SCHEMA, record.STAGE, record.ENGINE_COMMIT, record.ENGINE_TREE))
        self.assertIn('not recorded', found['market'])
        self.assertIn(record.STAGE, moves.STAGES)
        expected = {f'{population}/{name}.json.gz' for population in moves.RECORDED for name in moves.names(population)}
        self.assertEqual(set(found['files']), expected)
        on_disk = {path.relative_to(record.GOLDEN).as_posix() for path in record.GOLDEN.rglob('*') if path.is_file()}
        self.assertEqual(on_disk, expected | {record.MANIFEST.name})
        for name, digest in found['files'].items():
            self.assertEqual(record.digest(record.GOLDEN / name), digest, name)
        self.assertEqual(found['counts'], {
            'households': {'plans': 52, 'ledger_numbers': 221165, 'funding_numbers': 72547},
            'older_plans': {'plans': 3, 'ledger_numbers': 2635, 'funding_numbers': 858}})

    def test_the_v170_records_with_the_movement_sections_are_the_record(self) -> None:
        """Old record plus every section up to the record's stage equals the new record, by hex, in all 55 plans."""
        COMPARED['sections'] = moves.STAGES.index(record.STAGE) + 1
        for population in moves.RECORDED:
            for name in moves.names(population):
                with self.subTest(population=population, plan=name):
                    expected, found = moves.at_stage(population, name, record.STAGE), record.read(population, name)
                    self.assertEqual(moved(expected, found)[:12], [])
                    self.assertEqual(expected, found)
                    COMPARED['plans'] += 1
                    COMPARED['numbers'] += numbers(found)
        self.assertEqual((COMPARED['plans'], COMPARED['numbers']), (55, 297205))

    def test_the_engine_gives_the_record_with_any_later_sections(self) -> None:
        """The engine's base plans are the record's, moved by each stage after the record's, by hex."""
        later = moves.STAGES[moves.STAGES.index(record.STAGE) + 1:]
        for population in moves.RECORDED:
            for name in moves.names(population):
                with self.subTest(population=population, plan=name):
                    expected = record.read(population, name)
                    for stage in later:
                        expected = moves.placed(moves.shifted(expected, moves.stage_file(stage)[population].get(name, {})),
                                                moves.stage_values(stage).get(population, {}).get(name, {}))
                    self.assertEqual(moved(expected, moves.computed(population, name))[:12], [])
                    COMPARED['engine_plans'] += 1
                    COMPARED['engine_numbers'] += numbers(expected)

    def test_one_number_one_double_away_is_seen(self) -> None:
        """A record that differs from the sections' result by one representable double fails the comparison."""
        population, name = moves.RECORDED[0], baseline.EXAMPLE
        found = record.read(population, name)
        place, value = next((place, value) for place, value in moves.flat(found) if isinstance(value, str)
                            and value.startswith(('0x', '-0x')) and float.fromhex(value) > 1)
        nudged = moves.shifted(found, {place: 1})
        self.assertEqual(len(moved(moves.at_stage(population, name, record.STAGE), nudged)), 1, place)
