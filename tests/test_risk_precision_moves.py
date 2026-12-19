"""Hold each precision stage to its counted moves: the files to their summary, and the engine to the files.

``precision_moves.py`` says what a stage is and what its file holds. Invariants:

1. The summary is the reviewed one: its hash is pinned here, and it names each stage file's hash.
2. Every count of a base plan in the summary is recounted from the stage files and the
   v1.7.0 records alone; every count of a market population is measured again.
3. No precision stage (S1a to S1c) moves a text value, a status, a first shortfall age, a
   failing trial or the cent-level outcome digest, and every move is within the bound. Stage
   S1c, a change of the market route alone, moves no base plan.
3a. Stage S2, the brokerage income rule (H2), is a declared rule change: it may move those,
   and each one that moves is named here with both values. It moves nothing in any year
   before a plan's or path's first brokerage sale with a yield, nothing in a plan or path
   with none, and no first shortfall comes earlier. A long named list is held by its count,
   recounted from the files.
4. The engine at each stage gives the v1.7.0 record with the moves of the stages so far
   applied, by hex, for every household and older-layout plan. The last stage is the engine
   as it is; an earlier stage is the engine with the later changes put back.
5. With the v1.7.0 arithmetic put back the engine gives the v1.7.0 record itself, by hex.
6. Nothing under ``tools/`` imports the oracle or the v1.7.0 price route, rounds as a saved
   cell did, or defines ``price_path``.
7. At every stage each market population is counted and filed: the 2,000 endings, the 312
   household price paths and the 33 stress codes. Its file moves the earlier stage's figures
   to the stage's, by hex. The parts of a market section that are counts of the file are
   recounted from the file on any machine. A moved return digest of a price path is counted
   and named apart from the outcomes.

The market passes through the host's power function and exponential, so it is measured on
the recording machine only; elsewhere those tests skip and say how much they did not compare.

A pull request measures the engine at the last stage and the one before it only (invariants 4
and 7 for stage S2); the earlier stages' files and records are held by their pinned hashes,
and invariant 2's file recounts run for every stage. ``RISK_ALL_STAGES=1`` (release
qualification) measures every stage again on the engine. Each check a run leaves to it is
counted and named in the module's closing line.
"""

from __future__ import annotations

import ast
import json
import os
from collections import Counter
from math import floor, inf, nextafter, ulp
from pathlib import Path
from unittest import SkipTest, TestCase
from unittest.mock import patch

import precision_moves as moves
import python_baseline as baseline
import saved_ledger
import v170_precision
from risk_engine import facts, market, native_annual
from test_python_baseline import differences

# Pinned so that any change to a counted move shows in review.
# OR-1 added the OR1 stage; before it the summary was 74b479ae1afa9109cb7ae7cdf49c655087dffd24ab32f3b917e59a2221b3b738.
# The OR1 sections then said 'not applied' of the bound in place of a share of 0.0; before that the summary was
# bf924821398674f877f9457c9c6a474901c0b717651b93c5a7f344ec891578de.
# OR-2 added the OR2 stage; before it the summary was e69d3cbcfbd48d7376fffc0bed0a78d39d211a2c3ea70d4c88e173d0be9f76b8.
SUMMARY_SHA256 = '27a0adbf69d28a1c383f37c415bea6343c7755994d1b0daf1edbd7bd26f55f95'
TOOLS = Path(__file__).resolve().parents[1] / 'tools'
# The scans of tools/ below must read at least this many files: there are 44 risk engine modules alone.
SCANNED_AT_LEAST = 44
# Price-path endings at the cent that OR-2 moves, named by test_the_oregon_price_path_outcomes_that_moved_are_named.
OR2_ENDINGS_MOVED = 5
SEEN: Counter[str] = Counter()
# What this run left to the all-stages run, by name.
LEFT: set[str] = set()


def engine_stages_and_left(first: str) -> list[str]:
    """Return the stages to run the engine at, from ``first``; on a pull request the last two alone."""
    stages = [first, *moves.STAGES]
    return stages if moves.all_stages() else stages[-2:]


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print(f'\nprecision moves: {SEEN["sections"]} sections recounted from the files; {SEEN["plans"]} plan runs and '
          f'{SEEN["numbers"]} numbers compared by hex with the record and its moves, {SEEN["differences"]} differ; '
          f'{SEEN["endings"]} market endings measured ({SEEN["endings_skipped"]} not measured on this machine); '
          f'{SEEN["market_numbers"]} market numbers of {SEEN["market_sections"]} filed market sections moved by their '
          f'files to the engine\'s by hex ({SEEN["market_skipped"]} sections not measured on this machine); '
          f'{SEEN["market_recounted"]} market sections recounted from their files; left to the all-stages run '
          f'({moves.ALL_STAGES}=1): {SEEN["stages_left"]} base-plan stages, {SEEN["endings_left"]} endings stages, '
          f'{SEEN["sections_left"]} market sections ({", ".join(sorted(LEFT)) or "none"})')


class FileTests(TestCase):
    """The stage files and the summary say the same thing, and it is the reviewed one."""

    maxDiff = None

    def test_the_summary_is_pinned_and_names_each_stage_file(self) -> None:
        """The summary's hash is the reviewed one; it holds each stage in order and each file's hash."""
        self.assertEqual(moves.file_digest(moves.SUMMARY), SUMMARY_SHA256)
        summary = moves.summary()
        self.assertEqual((summary['schema'], summary['bound']), (moves.SCHEMA, repr(moves.BOUND)))
        self.assertEqual(tuple(summary['stages']), moves.STAGES)
        early = moves.STAGES[:moves.STAGES.index(moves.FILED_FROM)]
        self.assertEqual({path.name for path in moves.FOLDER.iterdir()},
                         {moves.SUMMARY.name, *(moves.stage_path(stage).name for stage in moves.STAGES),
                          *(moves.market_path(stage).name for stage in early)})
        for stage, section in summary['stages'].items():
            self.assertEqual(section['file_sha256'], moves.file_digest(moves.stage_path(stage)), stage)
            self.assertEqual((section['what'], section['against']), (moves.WHAT[stage], moves.previous(stage)))
            self.assertEqual(set(moves.stage_file(stage)), set(moves.filed(stage)))
            self.assertEqual(set(moves.market_file(stage)), set(moves.MARKET))
            files = {'what', 'against', 'file', 'file_sha256'}
            if stage in early:
                self.assertEqual((section['market_file'], section['market_file_sha256']),
                                 (moves.market_path(stage).name, moves.file_digest(moves.market_path(stage))), stage)
                files |= {'market_file', 'market_file_sha256'}
            self.assertEqual(set(section) - files, set(moves.RECORDED) | set(moves.MARKET))
            self.assertEqual(moves.stage_values(stage) != {}, stage in moves.VALUE_STAGES, stage)

    def test_every_count_is_recounted_from_the_files(self) -> None:
        """Each stage's section, but for the market endings, follows from the records and the stage files."""
        for stage, section in moves.summary()['stages'].items():
            with self.subTest(stage=stage):
                recounted = moves.section(stage)
                self.assertEqual({name: found for name, found in section.items() if name not in moves.MARKET}, recounted)
                SEEN['sections'] += len(moves.RECORDED)
                for population in moves.RECORDED:
                    counts = section[population]
                    self.assertEqual(counts['plans'], len(moves.names(population)))
                    self.assertEqual(sum(counts['moved_by_plan'].values()), counts['moved'])
                    self.assertEqual(len(counts['moved_by_plan']), counts['plans_with_a_move'])
                    for name in moves.NAMED:
                        listed = counts[name].get('each')
                        self.assertEqual(listed is None, stage in moves.VALUE_STAGES and counts[name]['count'] > moves.LISTED)
                        if listed is not None:
                            self.assertEqual(counts[name]['count'], len(listed), name)
                if stage in moves.VALUE_STAGES:
                    # A list kept by its count is that many entries in the full recount.
                    full = moves.section(stage, full=True)
                    for population in moves.RECORDED:
                        for name in moves.NAMED:
                            self.assertEqual(len(full[population][name]['each']), section[population][name]['count'])

    def test_each_market_section_counts_its_file(self) -> None:
        """On any machine: a market section's moved numbers, plans and named moves are those of its file."""
        for stage, section in moves.summary()['stages'].items():
            file = moves.market_file(stage)
            for population in moves.MARKET:
                counts, shifts = section[population], file[population]
                with self.subTest(stage=stage, population=population):
                    self.assertEqual(counts['moved'], sum(len(found) for found in shifts.values()))
                    self.assertEqual(counts['moved_by_plan'], {name: len(found) for name, found in shifts.items()})
                    self.assertEqual(counts['plans_with_a_move'], len(shifts))
                    self.assertEqual(counts['plans'], len(moves.market_names(population)))
                    for name in moves.NAMED:
                        if 'each' in counts[name]:
                            self.assertEqual(counts[name]['count'], len(counts[name]['each']), name)
                    if stage in moves.VALUE_STAGES:
                        values = moves.stage_values(stage)[population]
                        self.assertEqual(counts['values_by_plan'], {name: len(found) for name, found in values.items()})
                    returns = counts.get('path_returns_moved')
                    self.assertEqual(returns is not None, population == 'price_paths')
                    if returns is not None:
                        self.assertEqual(returns['count'], len(returns['each']))
                    SEEN['market_recounted'] += 1

    def test_no_stage_moves_what_precision_may_not(self) -> None:
        """No status, first shortfall age, text value, failing trial or outcome digest moves, and no move is outside the bound."""
        for stage, section in moves.summary()['stages'].items():
            if stage in moves.VALUE_STAGES:
                continue
            for population in (*moves.RECORDED, *(name for name in moves.MARKET if name in section)):
                counts = section[population]
                with self.subTest(stage=stage, population=population):
                    self.assertEqual((counts['statuses_moved'], counts['first_shortfall_ages_moved'],
                                      counts['other_values_moved'], counts['moves_outside_the_bound']), (0, 0, [], 0))
                    self.assertLessEqual(float(counts['worst_share_of_the_bound']), 1)
                    self.assertEqual(moves.market_defects(counts) if population in moves.MARKET else [], [])
                    if stage == 'S1c' and population in moves.RECORDED:
                        self.assertEqual(counts['moved'], 0)
                    else:
                        self.assertGreater(counts['moved'], 0)
            endings = section[moves.ENDINGS]
            self.assertEqual((endings['failing_trials_moved'], endings['outcome_digest_moved']), (0, False), stage)
            self.assertEqual(endings['before']['outcomes_sha256'], endings['after']['outcomes_sha256'], stage)
            self.assertEqual((endings['amounts'], endings['machine']),
                             (2000, baseline.read(baseline.EXAMPLE)['market']['machine']), stage)

    def test_the_rule_stage_moves_nothing_before_the_first_sale_and_names_every_outcome(self) -> None:
        """S2: no move before a first sale with a yield, no earlier shortfall; each status, age and digest that moved is named."""
        section = moves.summary()['stages']['S2']
        for population in (*moves.RECORDED, *moves.MARKET):
            counts = section[population]
            with self.subTest(population=population):
                self.assertEqual((counts['moved_before_first_sale']['count'], counts['earlier_shortfalls']['count']), (0, 0))
                self.assertEqual(moves.market_defects(counts) if population in moves.MARKET else [], [])
                self.assertEqual((counts['moves_outside_the_bound'], float(counts['worst_share_of_the_bound'])), (0, 0.0))
                prefix = counts.get('sale_prefix')
                if prefix is not None:
                    self.assertEqual(prefix['moved_before_first_sale'], {'count': 0, 'each': []})
                    self.assertEqual(prefix['paths_with_a_yielding_sale'], prefix['paths'])
        households = section['households']
        self.assertEqual(households['other_values_moved'], [
            "audit-other-large funding[0].status: 'Unfunded' -> 'Funded'",
            'audit-other-large ledger.first_failure_age: 36 -> 37',
            "x-ca-single-high-conv funding[21].status: 'Unfunded' -> 'Funded'",
            'x-ca-single-high-conv ledger.first_failure_age: 84 -> 85'])
        self.assertEqual((households['statuses_moved'], households['first_shortfall_ages_moved'],
                          households['plans_with_a_yielding_sale'], households['places_added'],
                          households['fields_added']),
                         (2, 2, 41, 6507, ['funding[].brokerage_basis_sold', 'funding[].dividends', 'funding[].interest']))
        older = section['older_plans']
        self.assertEqual((older['moved'], older['plans_with_a_yielding_sale'], older['places_added']), (0, 0, 78))
        tax = households['plan_tax']
        # Totals and years are counted as moved at half a cent or more; smaller moves are float dust, named apart.
        self.assertEqual(tax['counts'], {'lower': 31, 'same': 18, 'higher': 3})
        self.assertEqual(tax['same_by_less_than_half_a_cent'], ['audit-claim-claim45', 'x-or-single-loss-late-open'])
        self.assertEqual((tax['contrary_tax_years'], tax['tax_rises_below_half_a_cent']['count']), (434, 59))
        self.assertEqual(tax['higher_explained']['x-tx-single-aca']['contrary_years'], {'2053': '+648.94'})
        self.assertEqual(set(tax['higher']), set(moves.CAUSES))
        self.assertEqual({name: (item['tax_lower_in_years'], item['tax_higher_in_years'], item['last_brokerage_year'],
                                 item['last_traditional_year'], item['cause']) for name, item in tax['higher_explained'].items()},
                         {'audit-age-excess': ('-37.14', '37.58', [2086, 2086], [2086, 2086], moves.CAUSES['audit-age-excess']),
                          'x-tx-single-aca': ('-291.19', '648.94', [2030, 2030], [2053, 2054], moves.CAUSES['x-tx-single-aca']),
                          'x-fl-joint-sepp-spouse-owner': ('-935.23', '3864.08', [2081, 2081], [2081, 2081],
                                                           moves.CAUSES['x-fl-joint-sepp-spouse-owner'])})
        self.assertEqual(tax['shortfall_age'], {'later': 2, 'none': 33, 'same': 17})
        self.assertEqual(section['price_paths']['other_values_moved'], [
            'audit-other-large entered.first_shortfall_age: 36 -> 37', 'x-or-joint-o2-conv drawn.first_shortfall_age: 84 -> 85',
            'x-or-single-o2-conv reserve 25,000.first_shortfall_age: 73 -> 74',
            'x-ca-single-high-conv entered.first_shortfall_age: 84 -> 85', 'x-tx-single-aca 4%.first_shortfall_age: 84 -> 85',
            'x-fl-joint-sepp-spouse-owner 4%.first_shortfall_age: 97 -> 98'])
        endings = section[moves.ENDINGS]
        self.assertEqual((endings['failing_trials_moved'], endings['failing_trials']['before'], endings['failing_trials_changed']),
                         (0, endings['failing_trials']['after'], {'now_failing': [], 'no_longer_failing': []}))
        self.assertEqual(endings['failing_trials']['after'], {'fixed': [154, 403, 734, 849], 'flexible': [403]})
        self.assertEqual(section['stress_codes']['other_values_moved'], [])
        for population in moves.MARKET:
            self.assertTrue(section[population]['outcome_digest_moved'], population)

    def test_the_state_stage_moves_no_untaxed_plan_and_names_every_flip(self) -> None:
        """S3: nothing moves in Texas or Florida; each flip and moved request is named; U3 holds.

        No status, first shortfall age, failing trial, outcome digest, displayed cent or dollar
        moves. Each funding request that moved is named with its size; none moved by half a cent, so no
        move is exempt from U3 as a selection flip's effect, and every move is within the U3 bound.
        """
        section = moves.summary()['stages']['S3']
        expected = {  # moved, plans with a move, selection flips, requests moved by less, held to U3, after a flip
            'households': (132, 6, 0, 0, 132, 0), 'older_plans': (0, 0, 0, 0, 0, 0),
            'price_paths': (824, 8, 0, 16, 824, 0), 'stress_codes': (0, 0, 0, 0, 0, 0),
            moves.ENDINGS: (0, 0, 0, 0, 0, 0)}
        worst = {'households': 0.0625, 'older_plans': 0.0, 'price_paths': 0.2, 'stress_codes': 0.0, moves.ENDINGS: 0.0}
        for population, counts in section.items():
            if not isinstance(counts, dict) or 'moved' not in counts:
                continue
            with self.subTest(population=population):
                self.assertEqual((counts['moved_without_state_tax']['count'], counts['statuses_moved'],
                                  counts['first_shortfall_ages_moved'], counts['other_values_moved'],
                                  counts['cent_flips']['count'], counts['dollar_flips']['count'],
                                  counts['zero_to_nonzero']['count'], counts['nonzero_to_zero']['count'],
                                  counts['sign_changes']['count'], counts['moves_of_half_a_cent_or_more'],
                                  counts['moves_outside_the_bound']),
                                 (0, 0, 0, [], 0, 0, 0, 0, 0, 0, 0))
                self.assertEqual((counts['moved'], counts['plans_with_a_move'], counts['selection_flips']['count'],
                                  counts['requests_moved']['count'], counts['moves_held_to_u3'],
                                  counts['moves_after_a_selection_flip']),
                                 expected[population])
                self.assertEqual(counts['moves_held_to_u3'] + counts['moves_after_a_selection_flip'], counts['moved'])
                self.assertLessEqual(float(counts['worst_share_of_the_bound']), worst[population],
                                     f'{population}: the worst share of the U3 bound may only fall')
                self.assertFalse(set(counts['moved_by_plan']) & set(moves.untaxed_plans()))
                self.assertFalse(counts.get('outcome_digest_moved', False))
                self.assertEqual(counts['values_by_plan'], {})
        # The or-joint 2027 half-cent tie (1,049.125) no longer moves: its chart reads each band from its floor.
        self.assertNotIn('or-joint', section['households']['moved_by_plan'])
        self.assertEqual(len(section['price_paths']['requests_moved']['each']), 16)
        self.assertLess(max(abs(float(item.rsplit('(', 1)[1].rstrip(')'))) for item in
                            section['price_paths']['requests_moved']['each']), 1e-8)
        self.assertEqual(section[moves.ENDINGS]['failing_trials_changed'], {'now_failing': [], 'no_longer_failing': []})
        self.assertEqual(section[moves.ENDINGS]['before']['outcomes_sha256'], section[moves.ENDINGS]['after']['outcomes_sha256'])
        self.assertEqual(len(moves.untaxed_plans()), 31)

    def test_a_move_in_an_untaxed_plan_a_moved_request_or_a_move_above_u3_is_named(self) -> None:
        """A planted move in a Texas plan refuses S3; a request moved by half a cent is a selection flip, by less is held to U3."""
        name = moves.untaxed_plans()[0]
        old = moves.at_stage('households', name, 'S3')
        place = next(place for place, value in moves.flat(old) if baseline.is_hex(value) and float.fromhex(value) > 1)
        counts = moves.counts_for('S3')
        moves.compare(name, old, moves.shifted(old, {place: 1}), counts)
        self.assertEqual((counts.defects(), counts.moved_without_state_tax[0].split(':')[0]), (1, f'{name} {place}'))
        taxed = 'or-joint'
        old = moves.at_stage('households', taxed, 'S3')
        draw = float.fromhex(old['funding'][3]['requested_draw'])
        for moved, flips, dust in ((draw + 0.01, 1, 0), (nextafter(draw, inf), 0, 1)):
            new = moves.placed(old, {'funding[3].requested_draw': moved.hex()})
            counts = moves.counts_for('S3')
            moves.compare(taxed, old, new, counts)
            self.assertEqual((counts.defects(), len(counts.selection_flips), len(counts.requests_moved),
                              counts.moves_after_a_selection_flip, counts.moves_held_to_u3),
                             (0, flips, dust, flips, dust), moved)
        # A request moved by less than half a cent is held to U3 like any other move: far enough, it refuses S3.
        new = moves.placed(old, {'funding[3].requested_draw': (draw + 0.004).hex()})
        counts = moves.counts_for('S3')
        moves.compare(taxed, old, new, counts)
        self.assertEqual((counts.defects(), len(counts.requests_moved), counts.moves_outside_the_bound), (1, 1, 1))
        # U3: year 1's state tax, a year after a first move in year 0, may move 4 x ulp(G) x 2 and no more.
        largest = moves.largest_to_date(old['ledger'])
        tax = float.fromhex(old['funding'][1]['tax']['state_income_tax'])
        first = moves.shifted(old, {'funding[0].tax.state_income_tax': 1})
        for over, refused in ((0, 0), (1, 1)):
            steps = floor(moves.u3_bound(largest[1], 1) / ulp(tax)) + over
            planted = moves.shifted(first, {'funding[1].tax.state_income_tax': steps})
            counts = moves.counts_for('S3')
            moves.compare(taxed, old, planted, counts)
            self.assertEqual((counts.defects(), counts.moves_outside_the_bound), (refused, refused), over)
            self.assertEqual(counts.moves_held_to_u3, 2)
        # After a selection flip in year 1, the same move is a compounded effect and is not bounded.
        draw = float.fromhex(old['funding'][1]['requested_draw'])
        flipped = moves.placed(planted, {'funding[1].requested_draw': (draw + 1).hex()})
        counts = moves.counts_for('S3')
        moves.compare(taxed, old, flipped, counts)
        self.assertEqual((counts.defects(), counts.moves_after_a_selection_flip), (0, 2))

    def test_each_s4_checker_fires_on_a_planted_move(self) -> None:
        """One planted change per S4 checker: each is counted and named, and the two defects refuse their section.

        A one-ulp request move at S4c (``moved_in_the_walk``); a first move of -$0.01 at S4b
        with no named cause, and the same move with one; a Funded margin of -5e-10
        (``inside_the_allowance``); a conversion that falls to zero (``conversions_dropped``).
        A market population, whose figures hold no margin, says the allowance was not measured.
        """
        name = 'or-joint'
        old = moves.at_stage('households', name, 'S4c')
        position = next(position for position, year in enumerate(old['funding'])
                        if float.fromhex(year['requested_draw']) > 1)
        draw = float.fromhex(old['funding'][position]['requested_draw'])
        place = f'funding[{position}].requested_draw'
        counts = moves.counts_for('S4c')
        moves.compare(name, old, moves.placed(old, {place: nextafter(draw, inf).hex()}), counts)
        self.assertEqual((counts.defects(), len(counts.moved_in_the_walk)), (1, 1))
        self.assertTrue(counts.moved_in_the_walk[0].startswith(f'{name} {place}'))
        lower = moves.placed(old, {place: (draw - 0.01).hex()})
        counts = moves.counts_for('S4b')
        moves.compare(name, old, lower, counts)
        self.assertEqual((counts.defects(), len(counts.first_moves_outside_a_dollar)), (1, 1))
        self.assertIn('no cause named', counts.first_moves_outside_a_dollar[0])
        explained = moves.FundingCounts(stage='S4b', causes={f'{name} {place}': 'a planted cause'})
        moves.compare(name, old, lower, explained)
        self.assertEqual((explained.defects(), explained.first_moves_outside_a_dollar[0].split('; cause: ')[1]),
                         (0, 'a planted cause'))
        funded = next(position for position, year in enumerate(old['funding']) if year['status'] == 'Funded')
        inside = moves.placed(old, {f'funding[{funded}].margin': (-5e-10).hex()})
        counts = moves.counts_for('S4b')
        moves.compare(name, old, inside, counts)
        self.assertEqual(counts.inside_the_allowance, [f'{name} funding[{funded}].margin: -5e-10'])
        self.assertEqual(counts.stored()['inside_the_allowance']['count'], 1)
        converting = next(((position, year) for position, year in enumerate(old['funding'])
                           if float.fromhex(year['conversion']) > 0), None)
        if converting is None:
            converted = moves.placed(old, {f'funding[{position}].conversion': (1234.5).hex()})
            dropped, at = old, position
            old_with = converted
        else:
            at, _ = converting
            old_with, dropped = old, moves.placed(old, {f'funding[{at}].conversion': (0.0).hex()})
        counts = moves.counts_for('S4b')
        moves.compare(name, old_with, dropped, counts)
        self.assertEqual(len(counts.conversions_dropped), 1)
        self.assertTrue(counts.conversions_dropped[0].startswith(f'{name} funding[{at}].conversion'))
        market = moves.FundingCounts(plans=1, stage='S4b')
        self.assertEqual(market.stored()['inside_the_allowance'],
                         {'count': None, 'each': [], 'not_measured': moves.ALLOWANCE_NOT_MEASURED})

    def test_a_move_outside_oregon_refuses_the_oregon_stage(self) -> None:
        """OR1: a moved number in the Texas Example is a defect, named; the same move in or-joint is not.

        The OR1 file names moves in the nine Oregon households alone (OR-1's measured result).
        """
        self.assertEqual(moves.oregon_plans(), (
            'audit-control-smaller', 'audit-edge-oregon', 'audit-other-oregon', 'or-joint', 'or-single',
            'x-or-joint-o2-conv', 'x-or-joint-retry', 'x-or-single-loss-late-open', 'x-or-single-o2-conv'))
        for population in ('households', 'price_paths'):
            self.assertLessEqual(set(moves.stage_file('OR1')[population]), set(moves.oregon_plans()), population)
        for name, refused in ((baseline.EXAMPLE, 1), ('or-joint', 0)):
            with self.subTest(name=name):
                old = moves.at_stage('households', name, 'OR1')
                place, value = next((place, value) for place, value in moves.flat(old)
                                    if baseline.is_hex(value) and float.fromhex(value) > 1)
                counts = moves.counts_for('OR1')
                moves.compare(name, old, moves.placed(old, {place: nextafter(float.fromhex(value), inf).hex()}), counts)
                self.assertEqual((counts.defects(), len(counts.moved_outside_oregon)), (refused, refused))
                if refused:
                    self.assertTrue(counts.moved_outside_oregon[0].startswith(f'{name} {place}'))

    def test_a_move_before_the_first_sale_or_an_earlier_shortfall_refuses_the_rule_stage(self) -> None:
        """A planted move in a year before the first sale with a yield, or an earlier first shortfall, is a defect of S2."""
        def first_of(name: str) -> int | None:
            """Return a household's first year with a sale and a yield, at stage S1c."""
            return moves.first_sale([year['audit'] for year in moves.at_stage('households', name, 'S1c')['ledger']['years']])
        name = next(name for name in moves.names('households') if (first_of(name) or 0) > 1)
        old, new = moves.at_stage('households', name, 'S1c'), moves.at_stage('households', name, 'S2')
        first = first_of(name)
        assert first is not None
        honest = moves.RuleCounts()
        moves.compare(name, old, new, honest)
        self.assertEqual(honest.defects(), 0)
        place = f'ledger.years[{first - 1}].audit.Projection.V'
        planted, counts = moves.shifted(new, {place: 1}), moves.RuleCounts()
        moves.compare(name, old, planted, counts)
        self.assertEqual((counts.defects(), len(counts.moved_before_first_sale)), (1, 1))
        self.assertTrue(counts.moved_before_first_sale[0].startswith(f'{name} {place}'))
        sooner, counts = moves.placed(new, {'ledger.first_failure_age': 60}), moves.RuleCounts()
        moves.compare(name, old, sooner, counts)
        age = old['ledger']['first_failure_age']
        self.assertTrue(age is None or age > 60)
        self.assertEqual(counts.earlier_shortfalls, [f'{name} ledger.first_failure_age: {age!r} -> 60'])
        self.assertGreaterEqual(counts.defects(), 1)

    def test_a_stage_file_is_never_written_over(self) -> None:
        """Measuring an earlier stage, or a stage whose file exists, is refused before the engine runs or a file opens."""
        before = {path.name: moves.file_digest(path) for path in moves.FOLDER.iterdir()}
        for stage in moves.STAGES:
            said = 'exists' if stage == moves.STAGES[-1] or stage in moves.FUNDING_STAGES else 'Only the last stage'
            if said == 'exists':
                # Never let this test measure: a missing stage file fails here instead.
                self.assertTrue(moves.stage_path(stage).exists(), stage)
            with self.subTest(stage=stage), self.assertRaises(SystemExit) as refused:
                moves.write(stage)
            self.assertIn(said, str(refused.exception.code))
        for stage, said in zip(moves.STAGES, ('exists', 'exists', *(['Only a stage before'] * (len(moves.STAGES) - 2))),
                               strict=True):
            if said == 'exists':
                # Never let this test measure: a missing market file fails here instead.
                self.assertTrue(moves.market_path(stage).exists(), stage)
            with self.subTest(market=stage), self.assertRaises(SystemExit) as refused:
                moves.write_market(stage)
            self.assertIn(said, str(refused.exception.code))
        self.assertEqual({path.name: moves.file_digest(path) for path in moves.FOLDER.iterdir()}, before)

    def test_a_shift_of_one_double_is_seen(self) -> None:
        """One number moved by a single representable double changes the stage's figures and its counts."""
        population = moves.RECORDED[0]
        stage = next(stage for stage in reversed(moves.STAGES) if moves.stage_file(stage)[population])
        name, shifts = next(iter(moves.stage_file(stage)[population].items()))
        place = sorted(shifts)[0]
        earlier = moves.at_stage(population, name, moves.previous(stage))
        values = moves.stage_values(stage).get(population, {}).get(name, {})
        planted = moves.placed(moves.shifted(earlier, {**shifts, place: shifts[place] + 1}), values)
        found = differences(moves.at_stage(population, name, stage), planted)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith(place + ':'), found)
        honest, changed = moves.counts_for(stage), moves.counts_for(stage)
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

    def test_a_moved_market_age_cut_year_or_move_outside_the_bound_is_a_defect(self) -> None:
        """In a market plan a moved first shortfall age, a moved count of cut years and a move outside the bound are each named."""
        old = {'a.first_shortfall_age': None, 'a.end': (1000.0).hex(), 'a.cut_years': 0, 'a.path_sha256': 'x',
               'b.first_shortfall_age': 88, 'b.end': (0.0).hex(), 'b.cut_years': 3}
        bounds = {'a.end': 1e-9, 'b.end': 1e-9}
        same, returns = moves.Counts(), []
        self.assertEqual(moves.market_compare('plan', old, dict(old), bounds, same, returns), {})
        self.assertEqual((same.defects(), returns), (0, []))
        new = {**old, 'a.first_shortfall_age': 88, 'a.end': (1000.0 + 1e-6).hex(), 'b.cut_years': 4,
               'a.path_sha256': 'y'}
        counts, returns = moves.Counts(), []
        shifts = moves.market_compare('plan', old, new, bounds, counts, returns)
        self.assertEqual(list(shifts), ['a.end'])
        self.assertEqual((counts.first_shortfall_ages_moved, counts.moves_outside_the_bound, counts.moved),
                         (1, 1, 1))
        self.assertEqual(counts.other_values_moved, ['plan a.first_shortfall_age: None -> 88', 'plan b.cut_years: 3 -> 4'])
        self.assertEqual(returns, ['plan a.path_sha256: x -> y'])
        section = {**counts.stored(), 'outcome_digest_moved': moves.outcomes_digest({'plan': moves.outcomes_of(old)})
                   != moves.outcomes_digest({'plan': moves.outcomes_of(new)})}
        self.assertTrue(section['outcome_digest_moved'])
        self.assertEqual(moves.market_defects(section), [
            'first_shortfall_ages_moved 1', 'moves_outside_the_bound 1', 'plan a.first_shortfall_age: None -> 88',
            'plan b.cut_years: 3 -> 4', 'the outcome digest'])
        # A return digest alone is an input that moved: named, never a defect, and no outcome.
        inputs = {**old, 'a.path_sha256': 'y'}
        counts, returns = moves.Counts(), []
        moves.market_compare('plan', old, inputs, bounds, counts, returns)
        self.assertEqual((counts.defects(), len(returns)), (0, 1))
        self.assertEqual(moves.outcomes_digest({'plan': moves.outcomes_of(old)}),
                         moves.outcomes_digest({'plan': moves.outcomes_of(inputs)}))
        # A digest that appears or goes is not a moved input.
        counts = moves.Counts()
        moves.market_compare('plan', old, {key: value for key, value in old.items() if key != 'a.path_sha256'},
                             bounds, counts, [])
        self.assertEqual(len(counts.other_values_moved), 1)

    def test_a_moved_failing_trial_or_outcome_is_counted(self) -> None:
        """An ending that starts or stops failing, or moves a displayed cent, moves the counts the test holds at zero."""
        old = (moves.Ending('fixed', 1, None, 1000.0, 30, 2e6), moves.Ending('flexible', 1, 88, 0.0, 30, 2e6))
        same = moves.endings_counted(old, old)
        self.assertEqual((same['failing_trials_moved'], same['first_shortfall_ages_moved'], same['outcome_digest_moved'],
                          same['moved']), (0, 0, False, 0))
        fails = moves.endings_counted(old, (moves.Ending('fixed', 1, 90, 1000.0, 30, 2e6), old[1]))
        self.assertEqual((fails['failing_trials_moved'], fails['first_shortfall_ages_moved'],
                          fails['outcome_digest_moved']), (1, 1, True))
        later = moves.endings_counted(old, (old[0], moves.Ending('flexible', 1, 89, 0.0, 30, 2e6)))
        self.assertEqual((later['failing_trials_moved'], later['first_shortfall_ages_moved'],
                          later['outcome_digest_moved']), (0, 1, True))
        cent = moves.endings_counted(old, (moves.Ending('fixed', 1, None, 1000.01, 30, 2e6), old[1]))
        self.assertEqual((cent['outcome_digest_moved'], cent['moves_outside_the_bound'], cent['cent_flips']['count']),
                         (True, 1, 1))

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
        """Every ledger and funding number of every plan, at every stage, S0 included, by hex.

        On a pull request: stages S1c and S2. ``test_python_baseline`` holds S0 and the last stage as well.
        """
        stages = engine_stages_and_left('S0')
        SEEN['stages_left'] += 1 + len(moves.STAGES) - len(stages)
        LEFT.update(f'base plans at {stage}' for stage in ('S0', *moves.STAGES) if stage not in stages)
        for stage in stages:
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
        stages = engine_stages_and_left('S0')
        SEEN['endings_left'] += 1 + len(moves.STAGES) - len(stages)
        LEFT.update(f'endings at {stage}' for stage in ('S0', *moves.STAGES) if stage not in stages)
        earlier = moves.endings_at(stages[0])
        SEEN['endings'] += len(earlier)
        if stages[0] == 'S0':
            digests = moves.endings_digests(earlier)
            self.assertEqual({name: digests[name] for name in ('endings_sha256', 'fixed_failed', 'flexible_failed')},
                             {name: recorded[name] for name in ('endings_sha256', 'fixed_failed', 'flexible_failed')})
        for stage in stages[1:]:
            section = moves.summary()['stages'][stage]
            with self.subTest(stage=stage):
                later = moves.endings_at(stage)
                SEEN['endings'] += len(later)
                extra = ('moved_by_plan', 'failing_trials', 'failing_trials_changed', 'sale_prefix', 'values_by_plan')
                counted = {name: found for name, found in section[moves.ENDINGS].items() if name not in extra}
                found = moves.endings_counted(earlier, later, stage in moves.RULE_STAGES, stage)
                if stage in moves.VALUE_STAGES:
                    found = moves.strip_named({moves.ENDINGS: found})[moves.ENDINGS]
                if stage in moves.RULE_STAGES:
                    for name in ('plans_with_a_yielding_sale', 'years_before_the_first_sale'):
                        del found[name]
                self.assertEqual(json.loads(json.dumps(found)), counted)
                earlier = later

    def test_each_filed_market_population_moves_as_its_file_says(self) -> None:
        """At every stage: each market population measured again gives its section, and its file moves the earlier figures to the stage's."""
        filed = list(moves.engine_stages())
        recorded_on = baseline.read(baseline.EXAMPLE)['market']['machine']
        if baseline.machine() != recorded_on:
            SEEN['market_skipped'] += len(filed) * len(moves.MARKET)
            self.skipTest(f'{len(filed) * len(moves.MARKET)} market sections not measured: they were recorded on '
                          f'{recorded_on} and depend on the host power function and exponential.')
        everything = moves.all_stages()
        left = [f'{population} at {stage}' for stage in moves.STAGES if stage not in filed for population in moves.MARKET]
        if not everything:
            # It needs the stage before's runs again: 4,000 audited endings. The 312 price paths at the last stage
            # are measured (about 20 s): their outcome digest moved at OR1 (test_the_oregon_price_path_outcomes_...).
            left += [f'{moves.ENDINGS} sale_prefix at {filed[-1]}']
        SEEN['sections_left'] += len(left)
        LEFT.update(left)
        for stage in filed:
            section, file = moves.summary()['stages'][stage], moves.market_file(stage)
            for population in moves.MARKET:
                if f'{population} at {stage}' in left:
                    continue
                with self.subTest(stage=stage, population=population):
                    measured, shifts = moves.market_measured(stage, population, prefix=everything)
                    expected = dict(section[population])
                    if not everything and population == moves.ENDINGS and stage in moves.RULE_STAGES:
                        del expected['sale_prefix']
                    if stage in moves.VALUE_STAGES:
                        measured = moves.strip_named({population: measured})[population]
                        self.assertEqual(shifts.pop('values'), moves.stage_values(stage)[population])
                    self.assertEqual(json.loads(json.dumps(measured)), expected)
                    self.assertEqual(shifts, file[population])
                    SEEN['market_sections'] += 1
            # The file moves the earlier stage's figures to the engine's, number by number.
            for population in ('stress_codes', moves.ENDINGS):
                old, _ = moves.market_at(moves.previous(stage), population, baseline.EXAMPLE)
                new, _ = moves.market_at(stage, population, baseline.EXAMPLE)
                # The Example is a Texas plan: one state form and the Oregon basis (OR1) move none of it; the walk
                # (S4c) moves nothing anywhere.
                if stage in moves.STATE_STAGES + moves.OREGON_STAGES or stage == moves.FUNDING_STAGES[-1]:
                    self.assertEqual(old, new)
                else:
                    self.assertNotEqual(old, new)
                self.assertEqual(moves.moved_figures(old, {}), old)
                values = moves.stage_values(stage).get(population, {}).get(baseline.EXAMPLE)
                self.assertEqual(moves.moved_figures(old, file[population].get(baseline.EXAMPLE, {}), values), new, population)
                SEEN['market_numbers'] += sum(baseline.is_hex(value) for value in new.values())


    def test_the_oregon_price_path_outcomes_that_moved_are_named(self) -> None:
        """OR1 and OR2 each move the price-path outcome digest: endings at the cent, no first shortfall age, no cut year.

        OR1 moves 8 of 312 endings at the cent, OR2 (whole-dollar chart bases) 5: or-single (both), or-joint (entered)
        and x-or-single-loss-late-open (both), each by under 5 dollars.
        """
        recorded_on = baseline.read(baseline.EXAMPLE)['market']['machine']
        if baseline.machine() != recorded_on:
            self.skipTest(f'the Oregon price paths were recorded on {recorded_on}, not measured on {baseline.machine()}')
        for stage, endings in (('OR1', 8), ('OR2', OR2_ENDINGS_MOVED)):
            with self.subTest(stage=stage):
                self.oregon_outcomes(stage, endings)

    def oregon_outcomes(self, stage: str, endings: int) -> None:
        """Hold one Oregon stage's price-path outcomes against the stage before it."""
        section = moves.summary()['stages'][stage]['price_paths']
        moved: Counter[str] = Counter()
        endings_moved = []
        for name in moves.market_names('price_paths'):
            old = moves.outcomes_of(moves.market_at(moves.previous(stage), 'price_paths', name)[0])
            new = moves.outcomes_of(moves.market_at(stage, 'price_paths', name)[0])
            for place, was in old.items():
                kind = place.rsplit('.', 1)[1]
                moved[f'{kind} compared'] += 1
                now = new[place]
                if kind == 'end' and f'{float.fromhex(was):.2f}' != f'{float.fromhex(now):.2f}':
                    endings_moved.append(f'{name} {place}: {float.fromhex(was):.2f} -> {float.fromhex(now):.2f}')
                elif kind != 'end' and was != now:
                    moved[kind] += 1
        print(f'\n{stage} price paths: outcome digest {section["outcomes_before_sha256"][:8]} -> '
              f'{section["outcomes_after_sha256"][:8]}; {len(endings_moved)} of {moved["end compared"]} endings moved '
              f'at the cent; first shortfall ages moved {moved["first_shortfall_age"]}; cut years moved '
              f'{moved["cut_years"]}\n' + '\n'.join(f'  {entry}' for entry in endings_moved))
        self.assertTrue(section['outcome_digest_moved'])
        self.assertEqual((len(endings_moved), moved['end compared'], moved['first_shortfall_age'], moved['cut_years']),
                         (endings, 312, 0, 0))
        self.assertEqual((section['statuses_moved'], section['first_shortfall_ages_moved']), (0, 0))


class RunTests(TestCase):
    """A stage's engine runs once a test run, and a pull request measures the last stage alone."""

    def test_a_pull_request_measures_the_last_stage_and_release_every_stage(self) -> None:
        """Without ``RISK_ALL_STAGES=1`` only the last stage is measured again; with it, every stage."""
        with patch.dict(os.environ, {moves.ALL_STAGES: ''}):
            self.assertEqual((moves.all_stages(), moves.engine_stages()), (False, moves.STAGES[-1:]))
            self.assertEqual(engine_stages_and_left('S0'), list(moves.STAGES[-2:]))
            with self.assertRaises(SkipTest) as left:
                moves.unless_all_stages(self, 'a named check')
            self.assertIn(f'{moves.ALL_STAGES}=1): a named check', str(left.exception))
        with patch.dict(os.environ, {moves.ALL_STAGES: '1'}):
            self.assertEqual((moves.all_stages(), moves.engine_stages()), (True, moves.STAGES))
            self.assertEqual(engine_stages_and_left('S0'), ['S0', *moves.STAGES])
            moves.unless_all_stages(self, 'a named check')
        workflow = (TOOLS.parent / '.github' / 'workflows' / 'workbook-checks.yml').read_text()
        self.assertIn(f"{moves.ALL_STAGES}: ${{{{ github.event_name == 'workflow_dispatch' && '1' || '' }}}}", workflow)

    def test_the_endings_and_market_runs_of_a_stage_are_kept(self) -> None:
        """Asked twice, a stage's endings and a market plan's figures are the same objects: the engine ran once."""
        ran: Counter[str] = Counter()
        figures = moves.market_figures

        def counted(population: str, name: str) -> tuple[moves.Figures, moves.Bounds]:
            """Count a run, then run."""
            ran[population] += 1
            return figures(population, name)

        moves.market_at.cache_clear()
        with patch.object(moves, 'market_figures', counted):
            first = moves.market_at('S2', 'stress_codes', baseline.EXAMPLE)
            self.assertIs(moves.market_at('S2', 'stress_codes', baseline.EXAMPLE), first)
        self.assertEqual(ran, Counter({'stress_codes': 1}))
        self.assertGreaterEqual(moves.market_at.cache_info().maxsize, 2 * len(moves.market_names('price_paths')))
        self.assertTrue(callable(getattr(moves.endings_at, 'cache_clear', None)))
        moves.forget_runs()
        self.assertEqual((moves.endings_at.cache_info().currsize, moves.market_at.cache_info().currsize), (0, 0))


class OracleTests(TestCase):
    """The saved rounding lives only in the test-side oracle."""

    def test_nothing_under_tools_rounds_as_a_saved_cell_or_imports_the_oracle(self) -> None:
        """No tool names the saved rounding or the oracle module."""
        scanned = sorted(TOOLS.rglob('*.py'))
        self.assertGreaterEqual(len(scanned), SCANNED_AT_LEAST)
        self.assertIn(TOOLS / 'risk_engine' / 'facts.py', scanned)
        named = [str(path.relative_to(TOOLS)) for path in scanned
                 if any(word in path.read_text() for word in ('saved_precision', 'v170_precision', 'as_saved'))]
        self.assertEqual(named, [])
        self.assertFalse((TOOLS / 'risk_engine' / 'saved_precision.py').exists())

    def test_nothing_under_tools_imports_or_defines_the_v170_price_route(self) -> None:
        """The test-side copy of ``price_path`` is imported by no tool, and no tool defines or calls ``price_path``."""
        imports, defines, scanned = [], [], sorted(TOOLS.rglob('*.py'))
        self.assertGreaterEqual(len(scanned), SCANNED_AT_LEAST)
        self.assertIn(TOOLS / 'risk_engine' / 'market.py', scanned)
        for path in scanned:
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                # A module named by text, as importlib.import_module or __import__ would take it.
                if isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', '')) in (
                        'import_module', '__import__') and any(
                        isinstance(argument, ast.Constant) and 'v170' in str(argument.value) for argument in node.args):
                    imports.append(f'{path.relative_to(TOOLS)}:{node.lineno}')
                modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                           else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
                if any(module.split('.')[-1] == 'v170_price_path' for module in modules):
                    imports.append(str(path.relative_to(TOOLS)))
                if (isinstance(node, (ast.FunctionDef, ast.Name)) and getattr(node, 'name', getattr(node, 'id', ''))
                        == 'price_path') or (isinstance(node, ast.Attribute) and node.attr == 'price_path'):
                    defines.append(f'{path.relative_to(TOOLS)}:{node.lineno}')
        self.assertEqual((imports, defines), ([], []))
        self.assertFalse(hasattr(market, 'price_path') or hasattr(native_annual, 'price_path'))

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


class RuleTests(TestCase):
    """One rule for each operation of the facts: no host power, exact fraction or compensated sum."""

    def test_compound_multiplies_n_times_from_one(self) -> None:
        """``compound`` is the running product, by hex; nothing times is exactly one; a negative count is refused."""
        for base in (1.025, 1.0, 0.98, 1.0312345678901234, 1 + 1e-9):
            product = 1.0
            for count in range(0, 121):
                self.assertEqual(facts.compound(base, count).hex(), product.hex())
                product *= base
        self.assertEqual(facts.compound(7.5, 0).hex(), (1.0).hex())
        with self.assertRaises(ValueError):
            facts.compound(1.025, -1)

    def test_compound_is_not_the_correctly_rounded_power(self) -> None:
        """The rule differs from the exact power somewhere, so the stage that brought it in is a real movement."""
        differ = sum(facts.compound(1.025, count) != v170_precision.exact_power(1.025, count) for count in range(121))
        self.assertEqual(differ, 97)
        print(f'\nprecision moves: compound(1.025, n) differs from the exact power for {differ} of 121 counts')

    def test_a_total_is_added_left_to_right_from_zero(self) -> None:
        """``_total`` keeps the order of its amounts; Python's compensated ``sum`` gives another double here."""
        amounts = (1e16, 1.0, 1.0, -1e16)
        self.assertEqual(facts._total(amounts), ((0.0 + 1e16 + 1.0) + 1.0) + -1e16)
        self.assertEqual(facts._total(amounts), 0.0)
        self.assertEqual(sum(amounts), 2.0)
        self.assertEqual((facts._total(()), type(facts._total((1, 2)))), (0.0, float))

    def test_the_facts_use_no_other_power_or_sum(self) -> None:
        """``facts.py`` has no ``**``, ``pow``, ``Fraction``, ``exp``, ``log``, ``fsum`` or built-in ``sum``."""
        tree = ast.parse((TOOLS / 'risk_engine' / 'facts.py').read_text())
        powers = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Pow)]
        named = sorted({node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
                       & {'pow', 'sum', 'Fraction', 'exp', 'log', 'fsum', 'math', 'Decimal', 'prod'})
        self.assertEqual((powers, named), ([], []))
