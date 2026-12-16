"""Hold each precision stage to its counted moves: the files to their summary, and the engine to the files.

``precision_moves.py`` says what a stage is and what its file holds. Invariants:

1. The summary is the reviewed one: its hash is pinned here, and it names each stage file's hash.
2. Every count in the summary is recounted from the stage files and the v1.7.0 records alone.
3. No stage moves a text value, a status, a first shortfall age, a failing trial or the
   cent-level outcome digest, and every move is within the bound.
4. The engine at each stage gives the v1.7.0 record with the moves of the stages so far
   applied, by hex, for every household and older-layout plan. The last stage is the engine
   as it is; an earlier stage is the engine with the later changes put back.
5. With the v1.7.0 arithmetic put back the engine gives the v1.7.0 record itself, by hex.
6. Nothing under ``tools/`` imports the oracle or rounds as a saved cell did.

The 2,000 market endings pass through the host's power function and exponential, so they
are measured on the recording machine only; elsewhere that test skips and says how many
endings it did not compare.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from unittest import TestCase

import precision_moves as moves
import python_baseline as baseline
import saved_ledger
import v170_precision
from risk_engine import facts
from test_python_baseline import differences

# Pinned so that any change to a counted move shows in review.
SUMMARY_SHA256 = '4029582882d64c607c49d54bd9356c77a30254eca14ac802aa84b183612f2977'
TOOLS = Path(__file__).resolve().parents[1] / 'tools'
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print(f'\nprecision moves: {SEEN["sections"]} sections recounted from the files; {SEEN["plans"]} plan runs and '
          f'{SEEN["numbers"]} numbers compared by hex with the record and its moves, {SEEN["differences"]} differ; '
          f'{SEEN["endings"]} market endings measured ({SEEN["endings_skipped"]} not measured on this machine)')


class FileTests(TestCase):
    """The stage files and the summary say the same thing, and it is the reviewed one."""

    maxDiff = None

    def test_the_summary_is_pinned_and_names_each_stage_file(self) -> None:
        """The summary's hash is the reviewed one; it holds each stage in order and each file's hash."""
        self.assertEqual(moves.file_digest(moves.SUMMARY), SUMMARY_SHA256)
        summary = moves.summary()
        self.assertEqual((summary['schema'], summary['bound']), (moves.SCHEMA, repr(moves.BOUND)))
        self.assertEqual(tuple(summary['stages']), moves.STAGES)
        self.assertEqual({path.name for path in moves.FOLDER.iterdir()},
                         {moves.SUMMARY.name, *(moves.stage_path(stage).name for stage in moves.STAGES)})
        for stage, section in summary['stages'].items():
            self.assertEqual(section['file_sha256'], moves.file_digest(moves.stage_path(stage)), stage)
            self.assertEqual((section['what'], section['against']), (moves.WHAT[stage], moves.previous(stage)))
            self.assertEqual(set(moves.stage_file(stage)), set(moves.RECORDED))

    def test_every_count_is_recounted_from_the_files(self) -> None:
        """Each stage's section, but for the market endings, follows from the records and the stage files."""
        for stage, section in moves.summary()['stages'].items():
            with self.subTest(stage=stage):
                recounted = moves.section(stage)
                self.assertEqual({name: found for name, found in section.items() if name != moves.ENDINGS}, recounted)
                SEEN['sections'] += len(moves.RECORDED)
                for population in moves.RECORDED:
                    counts = section[population]
                    self.assertEqual(counts['plans'], len(moves.names(population)))
                    self.assertEqual(sum(counts['moved_by_plan'].values()), counts['moved'])
                    self.assertEqual(len(counts['moved_by_plan']), counts['plans_with_a_move'])
                    for name in moves.NAMED:
                        self.assertEqual(counts[name]['count'], len(counts[name]['each']), name)

    def test_no_stage_moves_what_precision_may_not(self) -> None:
        """No status, first shortfall age, text value, failing trial or outcome digest moves, and no move is outside the bound."""
        for stage, section in moves.summary()['stages'].items():
            for population in (*moves.RECORDED, moves.ENDINGS):
                counts = section[population]
                with self.subTest(stage=stage, population=population):
                    self.assertEqual((counts['statuses_moved'], counts['first_shortfall_ages_moved'],
                                      counts['other_values_moved'], counts['moves_outside_the_bound']), (0, 0, [], 0))
                    self.assertLessEqual(float(counts['worst_share_of_the_bound']), 1)
                    self.assertGreater(counts['moved'], 0)
            endings = section[moves.ENDINGS]
            self.assertEqual((endings['failing_trials_moved'], endings['outcome_digest_moved']), (0, False), stage)
            self.assertEqual(endings['before']['outcomes_sha256'], endings['after']['outcomes_sha256'], stage)
            self.assertEqual((endings['amounts'], endings['machine']),
                             (2000, baseline.read(baseline.EXAMPLE)['market']['machine']), stage)

    def test_a_shift_of_one_double_is_seen(self) -> None:
        """One number moved by a single representable double changes the stage's figures and its counts."""
        stage, population = moves.STAGES[-1], moves.RECORDED[0]
        name, shifts = next(iter(moves.stage_file(stage)[population].items()))
        place = sorted(shifts)[0]
        earlier = moves.at_stage(population, name, moves.previous(stage))
        planted = moves.shifted(earlier, {**shifts, place: shifts[place] + 1})
        found = differences(moves.at_stage(population, name, stage), planted)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith(place + ':'), found)
        honest, changed = moves.Counts(), moves.Counts()
        self.assertEqual(moves.compare(name, earlier, moves.at_stage(population, name, stage), honest), shifts)
        self.assertNotEqual(moves.compare(name, earlier, planted, changed), shifts)
        self.assertEqual(changed.moved, honest.moved)

    def test_a_moved_status_or_age_is_a_defect(self) -> None:
        """A changed status, first shortfall age or other text is counted and never taken for a moved number."""
        name = baseline.EXAMPLE
        old = moves.recorded('households', name)
        funding = [dict(old['funding'][0], status='Unfunded'), *old['funding'][1:]]
        new = {'ledger': dict(old['ledger'], first_failure_age=70), 'funding': funding}
        counts = moves.Counts()
        self.assertEqual(moves.compare(name, old, new, counts), {})
        self.assertEqual((counts.statuses_moved, counts.first_shortfall_ages_moved, len(counts.other_values_moved),
                          counts.defects()), (1, 1, 2, 4))

    def test_ordinals_number_the_doubles_in_order(self) -> None:
        """Neighbouring doubles are one apart, zero and minus zero are distinct, and every ordinal reads back."""
        values = (-1.5, -5e-324, -0.0, 0.0, 5e-324, 1.0, 1.0000000000000002, 1e300)
        self.assertEqual([moves.ordinal(value) for value in values[2:5]], [-1, 0, 1])
        self.assertEqual(moves.ordinal(1.0000000000000002) - moves.ordinal(1.0), 1)
        ordinals = [moves.ordinal(value) for value in values]
        self.assertEqual(ordinals, sorted(ordinals))
        for value in values:
            self.assertEqual(moves.from_ordinal(moves.ordinal(value)).hex(), value.hex())

    def test_a_displayed_value_rounds_half_away_from_zero(self) -> None:
        """A tie on the shortest decimal text rounds away from zero, as a spreadsheet shows it."""
        self.assertEqual([str(moves.displayed(value, 2)) for value in (0.125, -0.125, 2.675, 1.005)],
                         ['0.13', '-0.13', '2.68', '1.01'])
        self.assertEqual([str(moves.displayed(value, 0)) for value in (0.5, 1.5, -2.5)], ['1', '2', '-3'])

    def test_the_bound_counts_a_move_outside_it(self) -> None:
        """A move larger than five parts in 10**15 of the largest amount, a year, is outside the bound."""
        counts = moves.Counts()
        counts.move('inside', 100.0, 100.0 + 2e-13, moves.BOUND * 1 * 100.0)
        self.assertEqual((counts.moves_outside_the_bound, counts.worst_share_of_the_bound_at), (0, 'inside'))
        counts.move('outside', 100.0, 100.0 + 1e-12, moves.BOUND * 1 * 100.0)
        self.assertEqual((counts.moves_outside_the_bound, counts.worst_share_of_the_bound_at), (1, 'outside'))


class EngineTests(TestCase):
    """The engine gives each stage's figures: the record with that stage's moves, and the record itself with the oracle."""

    def test_the_engine_at_each_stage_is_the_record_with_the_moves_so_far(self) -> None:
        """Every ledger and funding number of every plan, at every stage, S0 included, by hex."""
        for stage in ('S0', *moves.STAGES):
            with moves.ENGINE[stage]():
                for population in moves.RECORDED:
                    for name in moves.names(population):
                        with self.subTest(stage=stage, plan=name):
                            expected = moves.at_stage(population, name, stage)
                            found = differences(expected, moves.computed(population, name))
                            SEEN.update(plans=1, differences=len(found),
                                        numbers=baseline.count_numbers(expected['ledger']) + baseline.count_numbers(expected['funding']))
                            self.assertEqual(found[:12], [], f'{len(found)} figures differ in {name} at {stage}')

    def test_the_release_endings_move_as_counted(self) -> None:
        """The Example's 2,000 endings: S0 is the recorded digest, and each stage moves what its section counts."""
        recorded = baseline.read(baseline.EXAMPLE)['market']
        if baseline.machine() != recorded['machine']:
            SEEN['endings_skipped'] += recorded['endings'] * (1 + len(moves.STAGES))
            self.skipTest(f'{recorded["endings"]} market endings at each of {1 + len(moves.STAGES)} stages not measured: '
                          f'they were recorded on {recorded["machine"]} and depend on the host power function and '
                          f'exponential. test_baseline_diff compares the endings to the cent.')
        earlier = moves.endings_at('S0')
        SEEN['endings'] += len(earlier)
        digests = moves.endings_digests(earlier)
        self.assertEqual({name: digests[name] for name in ('endings_sha256', 'fixed_failed', 'flexible_failed')},
                         {name: recorded[name] for name in ('endings_sha256', 'fixed_failed', 'flexible_failed')})
        for stage, section in moves.summary()['stages'].items():
            with self.subTest(stage=stage):
                later = moves.endings_at(stage)
                SEEN['endings'] += len(later)
                self.assertEqual(json.loads(json.dumps(moves.endings_counted(earlier, later))), section[moves.ENDINGS])
                earlier = later


class OracleTests(TestCase):
    """The saved rounding lives only in the test-side oracle."""

    def test_nothing_under_tools_rounds_as_a_saved_cell_or_imports_the_oracle(self) -> None:
        """No tool names the saved rounding or the oracle module."""
        named = [str(path.relative_to(TOOLS)) for path in sorted(TOOLS.rglob('*.py'))
                 if any(word in path.read_text() for word in ('saved_precision', 'v170_precision', 'as_saved'))]
        self.assertEqual(named, [])
        self.assertFalse((TOOLS / 'risk_engine' / 'saved_precision.py').exists())

    def test_the_base_account_returns_of_a_plan_are_not_the_saved_ones(self) -> None:
        """A run's return paths start from the plan's account returns, a fact: its return tape is not v1.7.0's."""
        moved = 0
        for name in moves.names('households'):
            inputs = saved_ledger.plan_inputs(baseline.read(name))
            with v170_precision.reapplied():
                saved = facts.assumptions(inputs)
            moved += saved != facts.assumptions(inputs)
        self.assertEqual(moved, 50)
        print(f'\nprecision moves: the base account returns differ from the saved ones in {moved} of 52 households, '
              f'so a market run draws its returns from a path that differs in the last digits')
