"""Check the recorded v1.7.0 audit cases and the runner that replays them.

The first classes need no LibreOffice. ``RecalculatedCases`` recalculates 22 cases in Calc
(about 45 seconds each) and is skipped without it; ``AUDIT_REQUIRE_CALC=1`` makes that a failure.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import SkipTest, TestCase
from unittest.mock import patch

import audit_cases as audit
import input_order
import precision_moves
import python_baseline as baseline
import s2_record
from risk_engine.annual import first_yielding_sale

# The evidence kit's ``cases`` dictionaries, keyed by legacy Inputs row (scenario column D).
JOINT = {8: 65, 9: 65, 10: 65, 53: 70, 14: 0, 25: 0, 26: 760, 27: 0, 30: 0, 31: 0, 51: 0, 44: 0, 42: 0, 43: 0,
         52: 199250, 37: 159600, 136: 'OR', 137: 'Joint', 32: 0, 33: 0, 35: 0}
JOINT63 = {**JOINT, 37: 160063}
SINGLE72 = {**JOINT63, 8: 72, 10: 72, 53: 80, 136: 'TX', 137: 'Single', 26: 1000000, 52: 60000, 37: 42000}
LIQUIDATE = {10: 36, 37: 43000}
BASELINE = '046192e0e7a4588b45033f08ae8094f4ab03b68bd5fdc6f761c8df63b9842495'
DECIDED_ON = '2026-12-15'
# The 16 checks that waited for an owner decision, and what each decision settled: a value, or only the rule (None).
SETTLED: dict[tuple[str, str], audit.Value] = {
    ('age/excess', 'K6'): 4500, ('other/health', 'K6'): 4500,
    ('control/nonqualified', audit.SUMMARY): 'First shortfall at age 36 (2027).',
    ('control/nonqualified', 'P6'): 0, ('control/nonqualified', 'Z6'): 50000,
    ('control/nonqualified', 'Healthcare!Q6'): 0, ('control/medicare', 'AZ6'): 1189.2,
    ('edge/oregon', 'W6'): None, ('edge/oregon', 'AV6'): None, ('other/oregon', 'W6'): None,
    ('other/oregon', 'AV6'): None, ('control/smaller', 'W6'): None, ('control/smaller', 'AV6'): None,
    ('claim/claim45', audit.SUMMARY): None, ('claim/claim45', 'N15'): None, ('claim/employed62', 'N6'): None,
}
KIT: dict[str, dict[int, object]] = {
    'age/base': {}, 'age/45': {10: 45}, 'age/65': {10: 65}, 'age/67': {10: 67}, 'age/all': LIQUIDATE,
    'age/excess': {32: 50000, 34: 15000}, 'age/rmd': {67: 73},
    'age/early': {10: 45, 25: 0, 51: 0, 26: 1000000, 27: 0, 30: 0, 37: 30000}, 'age/cpi': {14: .05},
    'edge/oregon': JOINT, 'edge/pay': {32: 30000},
    'edge/senior': {**JOINT, 136: 'TX', 137: 'Single', 52: 60000, 37: 42000}, 'edge/liquidate': LIQUIDATE,
    'other/oregon': JOINT63,
    'other/large': {10: 36, 14: 0, 37: 1000000, 42: 0, 25: 1000000, 51: 1000000, 26: 0, 27: 0, 30: 0, 44: 0},
    'other/health': {32: 5000, 34: 10000},
    'claim/claim45': {10: 45, 45: 45}, 'claim/employed62': {8: 61, 10: 67, 45: 62, 14: 0, 13: 0},
    'cohort/default75': SINGLE72, 'cohort/cohort73': {**SINGLE72, 67: 73},
    'control/smaller': {**JOINT63, 26: 750},
    'control/nonqualified': {10: 36, 14: 0, 37: 0, 42: 0, 25: 0, 51: 0, 26: 0, 27: 0, 30: 0, 44: 0, 31: 50000,
                             58: 36, 59: 50000, 60: 1, 124: 0},
    'control/medicare': {**JOINT63, 136: 'TX', 137: 'Single', 14: .025, 52: 60000, 37: 42000, 101: 1, 108: 2600,
                         122: 140500, 123: 140500, 138: 'Single', 139: 'Single', 140: 2025, 141: 2026},
}
RECORD = audit.load()


def check(**changes: Any) -> dict[str, Any]:
    """Build a synthetic numeric check: v1.7.0 showed 30,750 and 25,500 is correct."""
    return {'cell': 'Projection!J6', 'v170': 30750, 'status': 'open', 'findings': ['H4'], 'correct': 25500,
            'correct_basis': 'recorded', 'source': 'synthetic', 'decision': None, **changes}


def case(*checks: dict[str, Any], age: int | None = 41) -> dict[str, Any]:
    """Build a synthetic case around the given checks and a reproducing Summary line."""
    line = check(cell=audit.SUMMARY, v170='First shortfall at age 41 (2032).', correct=None, correct_basis='none',
                 findings=[], source=None)
    return {'id': 'edge/pay', 'checks': [*checks, line],
            'engine': {'first_failure_age': age, 'years': 60, 'values_compared': 5760}}


def engine(**changes: Any) -> dict[str, Any]:
    """Build an engine receipt that matches the synthetic case: edge/pay sells with a yield in its first year."""
    found = {'first_failure_age': 41, 'years': 60, 'values_compared': 0, 'max_difference': 1e-8,
             'first_yielding_sale_year': 2027, 'years_reconciled': 0, 'known_h2_years': 60, 'known_h2_values': 5760,
             'h2_undone': {'values': 5760, 'values_differing': 0, 'max_difference': 1e-8},
             'known_walk_values': 5760, 'known_walk_values_differing': 1313, 'known_walk_years_differing': 60,
             'known_walk_max_difference': 2.6549, 'request_rule_ended_year': None, 'request_rule_ended_reason': None,
             'unmeasured_values': 0, **changes}
    # The walk's age is the age under the workbook's cent requests unless a case says otherwise.
    found.setdefault('walk_first_failure_age', found['first_failure_age'])
    return found


def find(record: dict[str, Any], name: str, cell: str) -> dict[str, Any]:
    """Return one case's check of one cell (``cell`` without the Projection sheet name, or Summary!B8)."""
    entry = next(entry for entry in record['cases'] if entry['id'] == name)
    return next(item for item in entry['checks'] if item['cell'] in (cell, f'Projection!{cell}'))


def changed_copy(folder: str) -> Path:
    """Write a workbook that opens like the published one but has another hash."""
    other = Path(folder) / 'later.xlsm'
    other.write_bytes(audit.WORKBOOK.read_bytes() + b'\0')
    return other


def with_a_fixed_check() -> dict[str, Any]:
    """Copy the record and mark the 401(k) check of age/base fixed, with 5,000 as its correct value."""
    record = deepcopy(RECORD)
    find(record, 'age/base', 'J6').update(status='fixed', correct=5000, correct_basis='recorded', source='synthetic')
    return record


def pay_check(record: dict[str, Any]) -> dict[str, Any]:
    """Return the edge/pay check of Projection!J6, the recorded 401(k) excess."""
    return find(record, 'edge/pay', 'J6')


class Record(TestCase):
    """The committed record is complete, valid and tied to the evidence kit."""

    def test_record_is_valid_and_only_listed_checks_are_fixed(self) -> None:
        """The fixed checks are exactly those the expected-moves files name; a later unit adds both together."""
        self.assertEqual(audit.problems(RECORD, audit.listed_fixes()), [])
        checks = [item for entry in RECORD['cases'] for item in entry['checks']]
        counts = Counter(item['correct_basis'] for item in checks)
        print(f'\naudit record: {len(checks)} checks, by basis {dict(sorted(counts.items()))}, '
              f'by status {dict(Counter(item["status"] for item in checks))}')
        fixed = {f'{entry["id"]}:{item["cell"]}' for entry in RECORD['cases'] for item in entry['checks']
                 if item['status'] == 'fixed'}
        self.assertEqual(fixed, set(audit.listed_fixes()))

    def test_the_shape_of_the_record_is_pinned(self) -> None:
        """Deleting a check, or downgrading its basis or status, changes one of these counts."""
        checks = [item for entry in RECORD['cases'] for item in entry['checks']]
        self.assertEqual(len(checks), 190)
        self.assertEqual(RECORD['schema'], 2)
        self.assertEqual(Counter(item['correct_basis'] for item in checks),
                         {'none': 160, 'decided_rule': 9, 'decided': 7, 'recorded': 8, 'derived': 6})
        fixed = len(audit.listed_fixes())
        self.assertEqual(+Counter(item['status'] for item in checks), +Counter(open=190 - fixed, fixed=fixed))
        self.assertEqual({entry['id']: len(entry['checks']) for entry in RECORD['cases']}, {
            'age/base': 5, 'age/45': 5, 'age/65': 5, 'age/67': 5, 'age/all': 5, 'age/excess': 5, 'age/rmd': 6,
            'age/early': 5, 'age/cpi': 5, 'edge/oregon': 9, 'edge/pay': 9, 'edge/senior': 9, 'edge/liquidate': 9,
            'other/oregon': 9, 'other/large': 9, 'other/health': 9, 'claim/claim45': 12, 'claim/employed62': 12,
            'cohort/default75': 13, 'cohort/cohort73': 13, 'control/smaller': 10, 'control/nonqualified': 11,
            'control/medicare': 10})

    def test_every_check_that_waited_for_a_decision_is_settled(self) -> None:
        """A value is recorded only where the decision gives one; the rest say what will compute it."""
        waited = {(entry['id'], item['cell'].removeprefix('Projection!')): item
                  for entry in RECORD['cases'] for item in entry['checks']
                  if item['correct_basis'] in ('needs_decision', 'decided', 'decided_rule')}
        self.assertEqual(set(waited), set(SETTLED))
        for name, value in SETTLED.items():
            with self.subTest(name):
                item = waited[name]
                self.assertEqual((item['correct'], item['correct_basis'], item['status']),
                                 (value, 'decided_rule' if value is None else 'decided', 'open'))
                self.assertEqual(item['decided'], DECIDED_ON)
                self.assertIn('Owner decision', item['decision'])
                self.assertNotIn('open owner decision', item['decision'])
                self.assertEqual('computed_by' in item, value is None)
                if value is None:
                    self.assertTrue(audit.named_units(item['computed_by']), item['computed_by'])
                else:
                    self.assertRegex(item['source'], 'plan D')
        self.assertEqual({unit for item in waited.values() for unit in audit.named_units(item.get('computed_by', ''))},
                         set(audit.PLAN_UNITS))
        self.assertEqual(audit.PLAN_UNITS, ('H1-1', 'H1-4', 'H3-2', 'M1'))
        others = [item for entry in RECORD['cases'] for item in entry['checks']
                  if item['correct_basis'] not in ('decided', 'decided_rule')]
        self.assertEqual(len(others), 174)
        self.assertFalse([item for item in others if 'decided' in item or 'computed_by' in item])

    def test_no_oregon_draw_or_tax_is_recorded_before_the_senior_deduction_fix(self) -> None:
        """The draws of 53 and 722 dollars are on v1.7.0's rules; M1 moves the same cells."""
        for name in ('edge/oregon', 'other/oregon', 'control/smaller'):
            for cell in ('W6', 'AV6'):
                with self.subTest(name, cell=cell):
                    item = find(RECORD, name, cell)
                    self.assertEqual((item['correct'], item['correct_basis']), (None, 'decided_rule'))
                    self.assertIn('whole dollar', item['decision'])
                    self.assertIn('No value after M1 is recorded', item['decision'])
                    self.assertTrue('H3-2' in item['computed_by'] and 'M1' in item['computed_by'], item['computed_by'])

    def test_the_oregon_cases_quote_their_own_smallest_paying_draw(self) -> None:
        """On v1.7.0's rules edge/oregon pays from $53 ($52.71 in cents) and other/oregon from $722 ($721.30)."""
        for name, cents, dollars, absent in (('edge/oregon', '$52.71', '$53 ', '721'),
                                             ('other/oregon', '$721.30', '$722', '52.71')):
            for cell in ('W6', 'AV6'):
                with self.subTest(name, cell=cell):
                    text = find(RECORD, name, cell)['decision']
                    self.assertTrue(cents in text and dollars in text and absent not in text, text)
            unpaid = find(RECORD, name, 'Z6')
            self.assertEqual((unpaid['correct'], unpaid['correct_basis'], unpaid['decision']), (0, 'derived', None))
            self.assertTrue(cents in unpaid['source'] and 'either' in unpaid['source'], unpaid['source'])

    def test_the_senior_deduction_is_named_on_every_cell_it_moves(self) -> None:
        """Both filers are 66 on a joint return inside the phase-out, so M1 moves the draw and the tax."""
        for name in ('edge/oregon', 'other/oregon', 'control/smaller'):
            for cell in ('W6', 'AV6'):
                with self.subTest(name, cell=cell):
                    self.assertEqual(find(RECORD, name, cell)['findings'], ['H3', 'M1'])
        self.assertEqual(find(RECORD, 'control/smaller', audit.SUMMARY)['findings'], ['M1'])
        self.assertIn('before M1', find(RECORD, 'control/smaller', 'W6')['decision'])
        self.assertIn('no fixture', find(RECORD, 'edge/senior', 'AV6')['source'])

    def test_the_cohort_default_is_corrected_to_the_full_precision_cohort_values(self) -> None:
        for cell, cents in (('S6', '37,735.85'), ('S7', '39,951.76'), ('S8', '42,125.84')):
            with self.subTest(cell):
                wrong = find(RECORD, 'cohort/default75', cell)
                self.assertEqual(wrong['correct'], find(RECORD, 'cohort/cohort73', cell)['v170'])
                self.assertIn(cents, wrong['source'])

    def test_a_case_finding_is_named_by_one_of_its_checks(self) -> None:
        named = {entry['id']: entry['finding'] for entry in RECORD['cases']}
        self.assertEqual((named['edge/liquidate'], named['cohort/cohort73']), ('H2', None))
        for entry in RECORD['cases']:
            if entry['finding'] is not None:
                with self.subTest(entry['id']):
                    self.assertIn(entry['finding'], {name for item in entry['checks'] for name in item['findings']})

    def test_there_are_23_unique_cases_with_the_kit_counts_by_log(self) -> None:
        ids = [entry['id'] for entry in RECORD['cases']]
        self.assertEqual(len(ids), 23)
        self.assertEqual(set(ids), set(KIT))
        self.assertEqual(Counter(entry['log'] for entry in RECORD['cases']),
                         {'age': 9, 'edge': 4, 'other': 3, 'claim': 2, 'cohort': 2, 'control': 3})

    def test_inputs_equal_the_kit_and_resolve_through_the_ordered_editor(self) -> None:
        for entry in RECORD['cases']:
            with self.subTest(entry['id']):
                self.assertEqual(entry['inputs'], {f'D{row}': value for row, value in KIT[entry['id']].items()})
                routed = input_order.route_entries({'Inputs': entry['inputs']}, ordered=True)
                self.assertEqual(set(routed) - {input_order.SHEET}, set())
                self.assertEqual(len(routed.get(input_order.SHEET, {})), len(entry['inputs']))
                self.assertEqual(entry['recalculate'], entry['id'] != 'age/base')

    def test_every_finding_has_a_case_and_a_check(self) -> None:
        self.assertEqual({entry['finding'] for entry in RECORD['cases']} - {None}, set(audit.FINDINGS))
        named = {finding for entry in RECORD['cases'] for item in entry['checks'] for finding in item['findings']}
        self.assertEqual(named, set(audit.FINDINGS))

    def test_the_baseline_is_the_published_v170_workbook(self) -> None:
        self.assertEqual((RECORD['tag'], RECORD['workbook_sha256']), ('v1.7.0', BASELINE))
        self.assertEqual(audit.identify(RECORD), ('baseline', BASELINE))


class WorkbookIdentity(TestCase):
    """A run reads the v1.7.0 baseline or a later workbook named as current, and says which."""

    def test_a_workbook_is_the_baseline_or_named_current_or_refused(self) -> None:
        with TemporaryDirectory() as folder:
            other = changed_copy(folder)
            later = sha256(other.read_bytes()).hexdigest()
            self.assertNotEqual(later, BASELINE)
            self.assertEqual(audit.identify(RECORD, other, current=True), ('current', later))
            with self.assertRaisesRegex(ValueError, 'not the recorded v1.7.0 baseline.*--current'):
                audit.identify(RECORD, other)
            with self.assertRaisesRegex(ValueError, 'is the v1.7.0 baseline'):
                audit.identify(RECORD, audit.WORKBOOK, current=True)
            self.assertEqual(audit.describe(RECORD),
                             f'workbook: baseline v1.7.0, retirement-model.xlsm, sha256 {BASELINE}')
            self.assertEqual(audit.describe(RECORD, other, current=True),
                             f'workbook: current, later.xlsm, sha256 {later} (baseline v1.7.0 is sha256 {BASELINE})')

    def test_the_baseline_must_show_v170_even_where_a_check_is_fixed(self) -> None:
        fixed = check(status='fixed')
        self.assertEqual(audit.outcome(fixed, 30750, baseline=True), ('reproduced', ''))
        self.assertEqual(audit.outcome(fixed, 25500, baseline=True)[0], 'moved')
        self.assertEqual(audit.outcome(fixed, 30750)[0], 'not_fixed')
        self.assertEqual(audit.outcome(fixed, 25500), ('fixed', ''))
        self.assertEqual(audit.outcome(check(), 25500, baseline=True)[0], 'moved')
        line = 'First shortfall at age 41 (2032).'
        entry = case(fixed)
        entry['checks'][-1].update(status='fixed', correct='First shortfall at age 36 (2027).',
                                   correct_basis='recorded', source='synthetic')
        cells = {'Projection!J6': 30750, audit.SUMMARY: line}
        self.assertEqual(audit.judge(entry, cells, engine(), baseline=True), audit.Result('edge/pay', 'reproduced'))
        self.assertEqual(audit.judge(entry, cells, engine(first_failure_age=36), baseline=True).outcome, 'failed')
        self.assertEqual(audit.judge(entry, cells, engine()).outcome, 'failed')

    def test_a_fixed_check_is_judged_by_the_workbook_the_run_reads(self) -> None:
        """The same record reproduces on the baseline and fails on a later workbook that did not move the cell."""
        record = with_a_fixed_check()
        with patch.object(audit, 'listed_fixes', return_value={'age/base:Projection!J6'}), \
                TemporaryDirectory() as folder:
            self.assertEqual(audit.run(record, ['age/base'])[0], audit.Result('age/base', 'reproduced'))
            result = audit.run(record, ['age/base'], workbook=changed_copy(folder), current=True)[0]
        self.assertEqual(result.outcome, 'failed')
        self.assertEqual(result.messages, ('Projection!J6 is marked fixed but still shows the v1.7.0 value 5125',))

    def test_a_later_workbook_with_nothing_fixed_must_still_show_v170(self) -> None:
        with TemporaryDirectory() as folder:
            other = changed_copy(folder)
            self.assertEqual(audit.run(RECORD, ['age/base'], workbook=other, current=True)[0],
                             audit.Result('age/base', 'reproduced'))
            with self.assertRaisesRegex(ValueError, 'not the recorded v1.7.0 baseline'):
                audit.run(RECORD, ['age/base'], workbook=other)
            with self.assertRaisesRegex(ValueError, 'is the v1.7.0 baseline'):
                audit.run(RECORD, ['age/base'], current=True)

    def test_a_run_prints_which_workbook_it_read(self) -> None:
        results = [audit.Result(entry['id'], 'reproduced') for entry in RECORD['cases']]
        with TemporaryDirectory() as folder:
            other = changed_copy(folder)
            for arguments, wanted, first in (
                    ([], {'workbook': audit.WORKBOOK, 'current': False},
                     'workbook: baseline v1.7.0, retirement-model.xlsm'),
                    (['--current', str(other), 'age/base'], {'workbook': other, 'current': True},
                     'workbook: current, later.xlsm')):
                with self.subTest(arguments), patch('builtins.print') as printed, \
                        patch.object(audit, 'run', return_value=results) as ran:
                    self.assertEqual(audit.main(arguments), 0)
                    self.assertTrue(printed.call_args_list[0].args[0].startswith(first), printed.call_args_list[0])
                    self.assertEqual({key: ran.call_args.kwargs[key] for key in wanted}, wanted)
                    self.assertEqual(ran.call_args.args[1], arguments[2:] or None)
            # run is patched here too, so a main that stops refusing the file cannot start a Calc replay.
            with patch('builtins.print'), patch.object(audit, 'run', return_value=results) as ran, \
                    patch.object(audit, 'WORKBOOK', other):
                with self.assertRaisesRegex(ValueError, 'not the recorded v1.7.0 baseline'):
                    audit.main([])
                ran.assert_not_called()


class Schema(TestCase):
    """Each rule of the record rejects the mutation it exists for."""

    def broken(self, expected: str, listed: tuple[str, ...] = (), **changes: Any) -> None:
        """Apply changes to the 401(k) check of edge/pay, taken as open, and expect one named problem."""
        record = deepcopy(RECORD)
        pay_check(record).update({'status': 'open', **changes})
        found = audit.problems(record, listed)
        self.assertTrue(any(expected in text for text in found), found)

    def test_case_counts(self) -> None:
        for name, edit in (('23 unique', lambda cases: cases.pop()),
                           ('23 unique', lambda cases: cases[1].update(id=cases[0]['id'])),
                           ('counts by log', lambda cases: cases[0].update(log='edge')),
                           ('finding M1 has no case', lambda cases: cases[11].update(finding=None)),
                           ('not an editable scenario cell', lambda cases: cases[1]['inputs'].update(D999=1)),
                           ('not an editable scenario cell', lambda cases: cases[1]['inputs'].update(B10=1)),
                           ('recalculate must be true', lambda cases: cases[1].update(recalculate=False)),
                           ('finding H4 is on none of its checks', lambda cases: cases[1].update(finding='H4')),
                           ('engine needs', lambda cases: cases[1]['engine'].pop('values_compared')),
                           ('include Summary!B8', lambda cases: cases[1]['checks'].pop(0))):
            with self.subTest(name):
                record = deepcopy(RECORD)
                self.assertEqual(record['cases'][11]['id'], 'edge/senior')
                self.assertEqual(record['cases'][1]['checks'][0]['cell'], audit.SUMMARY)
                edit(record['cases'])
                self.assertTrue(any(name in text for text in audit.problems(record, ())), name)

    def test_check_rules(self) -> None:
        self.broken('must differ from v1.7.0', correct=30750.01, correct_basis='derived')
        self.broken('needs a number and a source', source=None)
        self.broken('correct must be null', correct_basis='none')
        self.broken('needs a recorded, derived or decided', status='fixed', correct=None, correct_basis='none')
        self.broken('decision text belongs', correct=None, correct_basis='needs_decision')
        self.broken('decision text belongs', decision='an owner decision')
        self.broken('findings must come from', findings=['A8'])
        self.broken('status must be open or fixed', status='done')
        self.broken('unknown correct_basis', correct_basis='guess')
        self.broken('must be a number or text', v170=None)

    def test_a_decided_value_needs_its_decision_and_date(self) -> None:
        """A decided check carries the number, its source, the decision and the date it was made."""
        decided = {'correct_basis': 'decided', 'decision': 'Owner decision: synthetic.', 'decided': DECIDED_ON}
        record = deepcopy(RECORD)
        pay_check(record).update(decided)
        self.assertEqual(audit.problems(record, ()), [])
        pay_check(record)['status'] = 'fixed'
        self.assertEqual(audit.problems(record, ('edge/pay:Projection!J6',)), [])
        self.broken('decision text belongs', **{**decided, 'decision': None})
        self.broken('decided must be a date', **{**decided, 'decided': None})
        self.broken('decided must be a date', **{**decided, 'decided': 'December 15'})
        self.broken('decided must be a date', **{**decided, 'decided': '2026-13-15'})
        self.broken('decided must be a date', decided=DECIDED_ON)
        self.broken('needs a number and a source', **decided, correct=None)
        self.broken('needs a number and a source', **decided, source=None)
        self.broken('must differ from v1.7.0', **decided, correct=30750)
        self.broken('computed_by belongs', **decided, computed_by='the Python engine, plan unit H3-2')

    def test_decided_and_computed_by_are_absent_not_null_on_other_bases(self) -> None:
        """A null is not the same as no key: only the bases that use these two fields may carry them."""
        self.assertTrue('decided' not in pay_check(RECORD) and 'computed_by' not in pay_check(RECORD))
        decided = {'correct_basis': 'decided', 'decision': 'Owner decision: synthetic.', 'decided': DECIDED_ON}
        self.broken('decided must be a date', decided=None)
        self.broken('computed_by belongs', computed_by=None)
        self.broken('computed_by belongs', **decided, computed_by=None)
        for basis in ('none', 'needs_decision'):
            changes = {'correct_basis': basis, 'correct': None, 'source': None,
                       'decision': 'An open question.' if basis == 'needs_decision' else None}
            record = deepcopy(RECORD)
            pay_check(record).update(changes)
            self.assertEqual(audit.problems(record, ()), [])
            with self.subTest(basis):
                self.broken('decided must be a date', **changes, decided=None)
                self.broken('computed_by belongs', **changes, computed_by=None)

    def test_computed_by_names_a_known_plan_unit(self) -> None:
        """Free text is not enough: the unit is written as "plan unit <id>" and the id is a pinned one."""
        rule = {'correct_basis': 'decided_rule', 'correct': None, 'source': None, 'decided': DECIDED_ON,
                'decision': 'Owner decision: synthetic.'}
        self.assertEqual(audit.named_units('Plan unit H1-1 first (plan unit M1, CP5), then plan D.7 and H1-3.'),
                         ['H1-1', 'M1'])
        for text in ('Plan unit H1-1 defines it.', 'the funding walk (plan unit H3-2, CP2) after plan unit M1'):
            with self.subTest(text):
                record = deepcopy(RECORD)
                pay_check(record).update(rule, computed_by=text)
                self.assertEqual(audit.problems(record, ()), [])
        for text in ('Plan D', 'the Python engine', 'unit H3-2', 'plan unit H4-2', 'plan unit H3-2 and plan unit Z9',
                     'plan unit H3', 'plan unit h3-2'):
            with self.subTest(text):
                self.broken('computed_by must name a plan unit', **rule, computed_by=text)

    def test_a_decided_rule_has_no_number_and_says_what_will_compute_it(self) -> None:
        """A rule without its number cannot carry a value, and so cannot be fixed."""
        rule = {'correct_basis': 'decided_rule', 'correct': None, 'source': None, 'decided': DECIDED_ON,
                'decision': 'Owner decision: synthetic.', 'computed_by': 'the Python engine, plan unit H3-2'}
        record = deepcopy(RECORD)
        pay_check(record).update(rule)
        self.assertEqual(audit.problems(record, ()), [])
        self.broken('correct must be null', **{**rule, 'correct': 25500})
        self.broken('computed_by belongs', **{**rule, 'computed_by': None})
        self.broken('decision text belongs', **{**rule, 'decision': None})
        self.broken('decided must be a date', **{**rule, 'decided': None})
        self.broken('needs a recorded, derived or decided', listed=('edge/pay:Projection!J6',), **rule, status='fixed')
        record = deepcopy(RECORD)
        record['schema'] = 1
        self.assertIn('header: schema 2 with tag, commit and workbook_sha256 is required', audit.problems(record, ()))

    def test_a_fixed_check_must_be_named_in_an_expected_moves_file(self) -> None:
        self.broken('fixed but not named in an expected-moves file', status='fixed')
        self.broken('named in an expected-moves file but not fixed', listed=('edge/pay:Projection!J6',))
        record = deepcopy(RECORD)
        pay_check(record)['status'] = 'fixed'
        with TemporaryDirectory() as folder:
            self.assertEqual(audit.listed_fixes(Path(folder)), set())
            (Path(folder) / 'h4.json').write_text(json.dumps({'audit_checks': ['edge/pay:Projection!J6']}))
            self.assertEqual(audit.problems(record, audit.listed_fixes(Path(folder))), [])


class Outcome(TestCase):
    """Open, fixed and moved are told apart on synthetic values."""

    def kind(self, actual: audit.Value, **changes: Any) -> str:
        """Return the outcome kind for one observed value."""
        kind, message = audit.outcome(check(**changes), actual)
        self.assertEqual(bool(message), kind not in ('reproduced', 'fixed'))
        self.assertTrue(not message or 'Projection!J6' in message)
        return kind

    def test_open(self) -> None:
        self.assertEqual(self.kind(30750), 'reproduced')
        self.assertEqual(self.kind(30750.0000009), 'reproduced')
        self.assertEqual(self.kind(30750.000002), 'moved')
        self.assertEqual(self.kind(25500), 'moved')
        self.assertEqual(self.kind(None), 'moved')
        self.assertEqual(self.kind('30750'), 'moved')
        self.assertEqual(self.kind(True, v170=1, correct=None, correct_basis='none'), 'moved')

    def test_fixed(self) -> None:
        self.assertEqual(self.kind(25500, status='fixed'), 'fixed')
        self.assertEqual(self.kind(25500.004, status='fixed'), 'fixed')
        self.assertEqual(self.kind(25500.006, status='fixed'), 'moved')
        self.assertEqual(self.kind(30750, status='fixed'), 'not_fixed')
        self.assertEqual(self.kind(27000, status='fixed'), 'moved')

    def test_text_is_compared_exactly(self) -> None:
        text = {'v170': 'First shortfall at age 65 (2056).', 'correct': 'First shortfall at age 36 (2027).'}
        self.assertEqual(self.kind(text['v170'], **text), 'reproduced')
        self.assertEqual(self.kind(text['v170'] + ' ', **text), 'moved')
        self.assertEqual(self.kind(text['correct'], status='fixed', **text), 'fixed')
        self.assertEqual(self.kind('Base plan', status='fixed', **text), 'moved')

    def test_a_case_is_judged_by_its_cells_and_its_engine_receipt(self) -> None:
        line = 'First shortfall at age 41 (2032).'
        for expected, entry, value, receipt in (
                ('reproduced', case(check()), 30750, engine()),
                ('failed', case(check()), 30751, engine()),
                ('fixed', case(check(status='fixed')), 25500, engine()),
                ('failed', case(check(status='fixed')), 30750, engine()),
                ('failed', case(check()), 30750, engine(first_failure_age=None)),
                ('failed', case(check()), 30750, engine(known_h2_values=5759)),
                ('failed', case(check()), 30750, engine(years_reconciled=1, known_h2_years=59)),
                ('failed', case(check()), 30750, engine(first_yielding_sale_year=2028)),
                ('failed', case(check()), 30750, engine(years=59)),
                ('failed', case(check()), 30750, engine(max_difference=0.01)),
                # The walk's own age, what it moves and a request rule that ended are each held to their pins.
                ('failed', case(check()), 30750, engine(walk_first_failure_age=42)),
                ('failed', case(check()), 30750, engine(known_walk_values_differing=1312)),
                ('failed', case(check()), 30750, engine(known_walk_years_differing=59)),
                ('failed', case(check()), 30750, engine(known_walk_max_difference=2.66)),
                ('failed', case(check()), 30750, engine(request_rule_ended_year=2040,
                                                        request_rule_ended_reason='the search ended in Check')),
                ('failed', case(check()), 30750, engine(known_h2_values=5664, unmeasured_values=95)),
                # With H2 undone, every value of every year must agree: one beyond a cent, or a short count, fails.
                ('failed', case(check()), 30750, engine(h2_undone={'values': 5760, 'values_differing': 1,
                                                                   'max_difference': 0.02})),
                ('failed', case(check()), 30750, engine(h2_undone={'values': 5760, 'values_differing': 0,
                                                                   'max_difference': 0.01})),
                ('failed', case(check()), 30750, engine(h2_undone={'values': 5759, 'values_differing': 0,
                                                                   'max_difference': 0.0}))):
            with self.subTest(expected=expected, value=value, receipt=receipt):
                result = audit.judge(entry, {'Projection!J6': value, audit.SUMMARY: line}, receipt)
                self.assertEqual(result.outcome, expected)
                self.assertEqual(bool(result.messages), expected == 'failed')

    def test_the_engine_age_moves_only_with_a_fixed_summary_line(self) -> None:
        new = 'First shortfall at age 36 (2027).'
        entry = case(check())
        entry['checks'][-1].update(status='fixed', correct=new, correct_basis='recorded', source='synthetic')
        result = audit.judge(entry, {'Projection!J6': 30750, audit.SUMMARY: new}, engine(first_failure_age=36))
        self.assertEqual(result.outcome, 'fixed')
        self.assertIn('engine first shortfall age is 36, recorded 41', result.messages[0])
        for age in (37, 41, None):
            with self.subTest(age=age):
                result = audit.judge(entry, {'Projection!J6': 30750, audit.SUMMARY: new}, engine(first_failure_age=age))
                self.assertEqual(result.outcome, 'failed')
                self.assertIn(f'engine first shortfall age is {age}, but the corrected {audit.SUMMARY} says 36',
                              ' '.join(result.messages))
        covers = 'Base plan covers spending and taxes through age 95.'
        entry['checks'][-1]['correct'] = covers
        for age, expected in ((None, 'fixed'), (36, 'failed')):
            with self.subTest(covers=age):
                result = audit.judge(entry, {'Projection!J6': 30750, audit.SUMMARY: covers}, engine(first_failure_age=age))
                self.assertEqual(result.outcome, expected)

    def test_the_four_counts_must_cover_23_cases(self) -> None:
        results = [audit.Result(str(index), audit.OUTCOMES[index % 4]) for index in range(23)]
        self.assertEqual(audit.summary(results), 'reproduced 6 / fixed 6 / failed 6 / skipped 5')
        with self.assertRaisesRegex(ValueError, 'do not cover the 23 cases'):
            audit.summary(results[:22])
        with self.assertRaisesRegex(ValueError, 'do not cover the 23 cases'):
            audit.summary([*results[:22], audit.Result('x', 'moved')])


class EngineLegTests(TestCase):
    """The engine leg compares the years before a case's first yielding sale, read from the workbook (ruling 2026-12-16)."""

    def test_the_pins_are_the_v170_records_own_first_sales(self) -> None:
        """Each case's first yielding sale and its compared and uncompared years, from the v1.7.0 record of its household."""
        found: dict[str, tuple[int | None, int, int]] = {}
        for entry in RECORD['cases']:
            years = baseline.read('audit-' + entry['id'].replace('/', '-'))['ledger']['years']
            rows = [{column: float.fromhex(value) if isinstance(value, str) else value
                     for column, value in year['audit']['Projection'].items()} for year in years]
            first = first_yielding_sale(rows)
            prefix = len(years) if first is None else first
            found[entry['id']] = (None if first is None else years[first]['year'], prefix, len(years) - prefix)
            self.assertEqual(len(years), entry['engine']['years'], entry['id'])
        self.assertEqual(found, audit.H2_PREFIX)
        selling = sorted(name for name, (first, _, _) in found.items() if first is not None)
        self.assertEqual((len(selling), len(found) - len(selling)), (15, 8))
        print(f'\naudit replay: {len(selling)} cases sell with a yield and compare '
              f'{sum(found[name][1] for name in selling)} years, leaving {sum(found[name][2] for name in selling)} '
              f'uncompared; {len(found) - len(selling)} compare all {sum(item[1] for name, item in found.items() if name not in selling)} years')

    def test_the_engine_checks_are_the_six_h2_cells_with_a_correct_value(self) -> None:
        """other/large Z6, AC6, AF6, AV6 and edge/liquidate AC6, AF6: open in the workbook, correct in the engine."""
        found = {(entry['id'], check['cell']): check['correct'] for entry in RECORD['cases']
                 for check in audit.engine_checks(entry)}
        self.assertEqual(found, {('other/large', 'Projection!Z6'): 0, ('other/large', 'Projection!AC6'): 0,
                                 ('other/large', 'Projection!AF6'): 0, ('other/large', 'Projection!AV6'): 0,
                                 ('edge/liquidate', 'Projection!AC6'): 0, ('edge/liquidate', 'Projection!AF6'): 0})
        self.assertTrue(all(check['status'] == 'open' for entry in RECORD['cases'] for check in audit.engine_checks(entry)))
        # The engine at stage S2 shows each correct value in the first plan year (row 6), without Calc.
        for (name, cell), correct in found.items():
            sheet, column = cell.split('!')[0], cell.split('!')[1][:-1]
            shown = s2_record.read('households', 'audit-' + name.replace('/', '-'))['ledger']['years'][0]['audit']
            self.assertEqual(float.fromhex(shown[sheet][column]), correct, (name, cell))

    def test_an_engine_cell_away_from_its_correct_value_fails(self) -> None:
        """The engine must show the correct value at an H2 cell; the workbook leg is not asked for it."""
        entry = case(check(cell='Projection!AC6', v170=19250, correct=0, source='audit §6 H2'))
        cells = {'Projection!AC6': 19250, audit.SUMMARY: 'First shortfall at age 41 (2032).'}
        self.assertEqual(audit.judge(entry, cells, engine(cells={'Projection!AC6': 0.0})).outcome, 'reproduced')
        result = audit.judge(entry, cells, engine(cells={'Projection!AC6': 19250.0}))
        self.assertEqual(result.outcome, 'failed')
        self.assertIn('engine shows 19250.0 at Projection!AC6, not the correct value 0 (H2)', result.messages)

    def test_a_case_whose_first_year_sells_with_a_yield_says_it_compared_no_year(self) -> None:
        """Five cases compare no engine year with the workbook; their line says so, not that it compared some."""
        self.assertEqual(audit.compared_years(engine()),
                         'engine compared no year: its first plan year, 2027, sells from the brokerage account with a '
                         'yield; all 60 years (5760 values) are known H2 differences, not compared; with H2 undone 0 of '
                         "5760 values differ by more than 0.01; held to the engine under the workbook's cent requests; "
                         'whole-dollar requests move 1313 of 5760 values by more than 0.01')
        self.assertEqual(audit.compared_years(engine(first_yielding_sale_year=None, years_reconciled=60, known_h2_years=0)),
                         "engine compared all 60 years: no brokerage sale with a yield; held to the engine under the "
                         "workbook's cent requests; whole-dollar requests move 1313 of 5760 values by more than 0.01")
        self.assertEqual(sorted(name for name, (_, compared, _) in audit.H2_PREFIX.items() if compared == 0),
                         ['age/all', 'age/excess', 'edge/liquidate', 'edge/pay', 'other/large'])

    def test_the_engine_age_h2_moved_is_the_one_the_s2_section_names(self) -> None:
        """other/large: the engine's first shortfall comes at 37, not 36, as stage S2 names it."""
        named = precision_moves.summary()['stages']['S2']['households']['other_values_moved']
        self.assertIn('audit-other-large ledger.first_failure_age: 36 -> 37', named)
        self.assertEqual(audit.H2_ENGINE_AGE, {'other/large': 37})

    def test_the_engine_ages_the_walk_moved_are_the_ones_the_s4_section_names(self) -> None:
        """edge/oregon and other/oregon: the walk's first shortfall age, as stage S4a names it; 21 cases keep theirs."""
        named = precision_moves.summary()['stages']['S4a']['households']['other_values_moved']
        ages = [move for move in named if 'first_failure_age' in move]
        self.assertEqual(ages, ['audit-edge-oregon ledger.first_failure_age: 66 -> None',
                                'audit-other-oregon ledger.first_failure_age: 66 -> 67'])
        self.assertEqual(audit.WALK_ENGINE_AGE, {'edge/oregon': None, 'other/oregon': 67})
        self.assertEqual(audit.WALK_MOVES.keys(), audit.H2_PREFIX.keys())
        self.assertEqual(sum(1 for values, _, _ in audit.WALK_MOVES.values() if values), 15)

    def test_a_walk_age_is_judged_against_its_pin_and_the_summary_against_the_cent_age(self) -> None:
        """The workbook's Summary age is held to the age under cent requests; the walk's age only to its pin."""
        line = 'First shortfall at age 41 (2032).'
        entry = {**case(check()), 'id': 'other/oregon'}
        receipt = {**engine(walk_first_failure_age=67), 'first_yielding_sale_year': None, 'years_reconciled': 5,
                   'known_h2_years': 0, 'known_h2_values': 0, 'values_compared': 5760, 'known_walk_values_differing': 85,
                   'known_walk_years_differing': 5, 'known_walk_max_difference': 2609.4701}
        cells = {entry['checks'][0]['cell']: 30750, audit.SUMMARY: line}
        self.assertEqual(audit.judge(entry, cells, receipt).messages, ())
        moved = audit.judge(entry, cells, {**receipt, 'walk_first_failure_age': 41})
        self.assertEqual(moved.messages, ('engine first shortfall age with whole-dollar requests is 41, pinned 67',))


class EngineReceiptConcurrency(TestCase):
    """Cases run on threads (``AUDIT_CASE_WORKERS``); ``h2_undone.undone`` patches shared engine functions."""

    def test_two_receipts_on_threads_never_interleave(self) -> None:
        """One case's plain run never overlaps another case's run with H2 undone, and the patches end with the call."""
        from contextlib import contextmanager
        from threading import Barrier, Thread
        from time import sleep

        import h2_undone

        events: list[tuple[str, str]] = []
        start = Barrier(2)

        class Model:
            """A stand-in model that records each run and yields the thread to the other case."""

            def __init__(self, name: str) -> None:
                self.name = name
                self.baseline_returns = ()
                self.scenario = type('Scenario', (), {'years': ()})()

            def run(self, returns: object, audit: bool) -> object:
                events.append((self.name, 'run'))
                sleep(0.05)
                return type('Plan', (), {'first_failure_age': None, 'years': ()})()

        @contextmanager
        def undone() -> Any:
            events.append((events[-1][0], 'undone'))
            sleep(0.05)
            yield

        def figures(model: Model, plan: object) -> dict[str, Any]:
            return {'values_compared': 0, 'known_h2_values': 0, 'known_h2_values_differing': 0,
                    'max_difference': 0.0, 'known_h2_max_difference': 0.0}

        def receipt(name: str) -> None:
            start.wait()
            audit.engine_receipt(Path(name))

        with patch.object(audit, 'load_state_runtime_scenario', lambda file: str(file)), \
                patch.object(audit, 'NativeAnnualModel', Model), patch.object(audit, 'reconcile', figures), \
                patch.object(h2_undone, 'undone', undone), patch.object(audit, 'priced_before_or1', lambda file: False):
            threads = [Thread(target=receipt, args=(name,)) for name in ('a', 'b')]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        names = [name for name, _ in events]
        self.assertEqual(len(events), 8, events)
        self.assertEqual(names, sorted(names, key=names.index), f'the two receipts interleaved: {events}')


class BaseCase(TestCase):
    """age/base reads the published workbook as shipped, so it runs without Calc."""

    def test_the_published_example_reproduces_and_the_rest_are_skipped_without_calc(self) -> None:
        with patch.object(audit, 'SOFFICE', None):
            results = audit.run(RECORD)
        self.assertEqual(results[0], audit.Result('age/base', 'reproduced'))
        self.assertEqual(results[0].engine_years,
                         'engine compared 24 years before the first brokerage sale with a yield in 2051; 36 years '
                         '(3456 values) from it are known H2 differences, not compared; with H2 undone 0 of 5760 '
                         "values differ by more than 0.01; held to the engine under the workbook's cent requests; "
                         'whole-dollar requests move 335 of 5760 values by more than 0.01')
        self.assertEqual({result.messages for result in results[1:]}, {('LibreOffice Calc is not installed',)})
        self.assertEqual(audit.summary(results), 'reproduced 1 / fixed 0 / failed 0 / skipped 22')
        for required, code in (('1', 1), ('', 0)):
            with patch.dict(os.environ, {audit.REQUIRE_CALC: required}), patch('builtins.print'), \
                    patch.object(audit, 'run', return_value=results):
                self.assertEqual(audit.main([]), code)
        with self.assertRaisesRegex(ValueError, 'Unknown case'):
            audit.run(RECORD, ['age/none'])

    def test_requiring_calc_fails_only_for_a_selected_case_that_was_skipped(self) -> None:
        with patch.object(audit, 'SOFFICE', None):
            results = audit.run(RECORD, ['age/base', 'age/45'])
        self.assertEqual(audit.summary(results), 'reproduced 1 / fixed 0 / failed 0 / skipped 22')
        for arguments, code in ((['age/base'], 0), (['age/45'], 1), (['age/base', 'age/45'], 1), ([], 1)):
            with self.subTest(arguments), patch.dict(os.environ, {audit.REQUIRE_CALC: '1'}), \
                    patch('builtins.print'), patch.object(audit, 'run', return_value=results):
                self.assertEqual(audit.main(arguments), code)

    def test_files_are_read_as_utf_8_whatever_the_locale(self) -> None:
        with TemporaryDirectory() as folder:
            file = Path(folder) / 'moves.json'
            file.write_text(json.dumps({'cases': [], 'audit_checks': ['edge/pay:Projection!J6'], 'note': '§ é'},
                                       ensure_ascii=False), encoding='utf-8')
            with patch.object(Path, 'read_text', autospec=True, side_effect=lambda path, encoding=None:
                              path.read_bytes().decode(encoding or 'ascii')):
                self.assertEqual(audit.load(file)['note'], '§ é')
                self.assertEqual(audit.listed_fixes(Path(folder)), {'edge/pay:Projection!J6'})

    def test_an_invalid_record_is_refused_before_any_workbook_is_read(self) -> None:
        """run validates first: nothing is hashed, copied or calculated for a record that breaks its schema."""
        record = deepcopy(RECORD)
        find(record, 'edge/oregon', 'W6')['computed_by'] = 'Plan D'
        untouched = AssertionError('the workbook was touched before the record was validated')
        for options in ({}, {'current': True}):
            with self.subTest(options), patch.object(audit, 'identify', side_effect=untouched), \
                    patch.object(audit, 'prepare_trial_copy', side_effect=untouched), \
                    patch.object(audit, 'run_case', side_effect=untouched), \
                    self.assertRaisesRegex(ValueError, 'not valid:\n  edge/oregon:Projection!W6: computed_by must name'):
                audit.run(record, ['age/base'], **options)

    def test_the_command_refuses_an_invalid_record_before_it_reads_a_workbook(self) -> None:
        """main validates first, so a missing workbook cannot mask the record's errors."""
        record = deepcopy(RECORD)
        find(record, 'edge/oregon', 'W6')['computed_by'] = 'Plan D'
        untouched = AssertionError('the workbook was touched before the record was validated')
        for arguments in ([], ['--current', 'missing.xlsm']):
            with self.subTest(arguments), patch.object(audit, 'load', return_value=record), \
                    patch.object(audit, 'identify', side_effect=untouched), patch('builtins.print'), \
                    self.assertRaisesRegex(ValueError, 'not valid:\n  edge/oregon:Projection!W6: computed_by must name'):
                audit.main(arguments)

    def test_a_changed_record_fails_against_the_published_example(self) -> None:
        record = deepcopy(RECORD)
        record['cases'][0]['checks'][-1]['v170'] += 0.01
        record['cases'][0]['engine']['first_failure_age'] = 95
        result = audit.run(record, ['age/base'])[0]
        self.assertEqual((result.outcome, len(result.messages)), ('failed', 2))


def require_calc() -> None:
    """Skip without LibreOffice, or fail when the environment says Calc is required."""
    if audit.SOFFICE is None:
        if os.environ.get(audit.REQUIRE_CALC) == '1':
            raise AssertionError('AUDIT_REQUIRE_CALC=1 but LibreOffice Calc is not installed.')
        raise SkipTest('LibreOffice Calc is required to recalculate 22 audit cases')


class CalcGate(TestCase):
    """Without Calc the 22 cases are skipped, or fail when Calc is required."""

    def test_skip_becomes_failure_when_calc_is_required(self) -> None:
        with patch.object(audit, 'SOFFICE', None):
            with patch.dict(os.environ, {audit.REQUIRE_CALC: '1'}), self.assertRaises(AssertionError):
                require_calc()
            with patch.dict(os.environ, {audit.REQUIRE_CALC: ''}), self.assertRaises(SkipTest):
                require_calc()


class RecalculatedCases(TestCase):
    """The 22 cases that change an input still show their recorded v1.7.0 values."""

    def test_each_recalculated_case(self) -> None:
        require_calc()
        chosen = [entry['id'] for entry in RECORD['cases'] if entry['recalculate']]
        self.assertEqual(len(chosen), 22)
        results = audit.run(RECORD, chosen, workers=int(os.environ.get(audit.WORKERS, '1')))
        print('\n' + audit.describe(RECORD) + '\n' + audit.summary(results))
        for result in results:
            if result.case in chosen:
                with self.subTest(result.case):
                    self.assertIn(result.outcome, ('reproduced', 'fixed'), '\n'.join(result.messages))
