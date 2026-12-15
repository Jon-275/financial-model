"""Check the recorded v1.7.0 audit cases and the runner that replays them.

The first classes need no LibreOffice. ``RecalculatedCases`` recalculates 22 cases in Calc
(about 45 seconds each) and is skipped without it; ``AUDIT_REQUIRE_CALC=1`` makes that a failure.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import SkipTest, TestCase
from unittest.mock import patch

import audit_cases as audit
import input_order

# The evidence kit's ``cases`` dictionaries, keyed by legacy Inputs row (scenario column D).
JOINT = {8: 65, 9: 65, 10: 65, 53: 70, 14: 0, 25: 0, 26: 760, 27: 0, 30: 0, 31: 0, 51: 0, 44: 0, 42: 0, 43: 0,
         52: 199250, 37: 159600, 136: 'OR', 137: 'Joint', 32: 0, 33: 0, 35: 0}
JOINT63 = {**JOINT, 37: 160063}
SINGLE72 = {**JOINT63, 8: 72, 10: 72, 53: 80, 136: 'TX', 137: 'Single', 26: 1000000, 52: 60000, 37: 42000}
LIQUIDATE = {10: 36, 37: 43000}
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
    """Build an engine receipt that matches the synthetic case."""
    return {'first_failure_age': 41, 'years': 60, 'values_compared': 5760, 'max_difference': 1e-8, **changes}


def find(record: dict[str, Any], name: str, cell: str) -> dict[str, Any]:
    """Return one case's check of one cell (``cell`` without the Projection sheet name, or Summary!B8)."""
    entry = next(entry for entry in record['cases'] if entry['id'] == name)
    return next(item for item in entry['checks'] if item['cell'] in (cell, f'Projection!{cell}'))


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
        self.assertEqual(Counter(item['correct_basis'] for item in checks),
                         {'none': 160, 'needs_decision': 16, 'recorded': 8, 'derived': 6})
        fixed = len(audit.listed_fixes())
        self.assertEqual(+Counter(item['status'] for item in checks), +Counter(open=190 - fixed, fixed=fixed))
        self.assertEqual({entry['id']: len(entry['checks']) for entry in RECORD['cases']}, {
            'age/base': 5, 'age/45': 5, 'age/65': 5, 'age/67': 5, 'age/all': 5, 'age/excess': 5, 'age/rmd': 6,
            'age/early': 5, 'age/cpi': 5, 'edge/oregon': 9, 'edge/pay': 9, 'edge/senior': 9, 'edge/liquidate': 9,
            'other/oregon': 9, 'other/large': 9, 'other/health': 9, 'claim/claim45': 12, 'claim/employed62': 12,
            'cohort/default75': 13, 'cohort/cohort73': 13, 'control/smaller': 10, 'control/nonqualified': 11,
            'control/medicare': 10})

    def test_the_oregon_cases_quote_their_own_smallest_paying_draw(self) -> None:
        """edge/oregon spends 159,600, so it pays from $52.71 or $53; other/oregon needs $721.30 or $722."""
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

    def test_the_workbook_is_the_recorded_one(self) -> None:
        self.assertEqual(RECORD['workbook_sha256'], '046192e0e7a4588b45033f08ae8094f4ab03b68bd5fdc6f761c8df63b9842495')
        audit.assert_workbook(RECORD)
        with TemporaryDirectory() as folder:
            other = Path(folder) / 'other.xlsm'
            other.write_bytes(audit.WORKBOOK.read_bytes() + b'\0')
            with self.assertRaisesRegex(ValueError, 'not the recorded'):
                audit.assert_workbook(RECORD, other)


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
        self.broken('needs a recorded or derived', status='fixed', correct=None, correct_basis='none')
        self.broken('decision text belongs', correct=None, correct_basis='needs_decision')
        self.broken('decision text belongs', decision='an owner decision')
        self.broken('findings must come from', findings=['A8'])
        self.broken('status must be open or fixed', status='done')
        self.broken('unknown correct_basis', correct_basis='guess')
        self.broken('must be a number or text', v170=None)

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
                ('failed', case(check()), 30750, engine(values_compared=5759)),
                ('failed', case(check()), 30750, engine(years=59)),
                ('failed', case(check()), 30750, engine(max_difference=0.01))):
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


class BaseCase(TestCase):
    """age/base reads the published workbook as shipped, so it runs without Calc."""

    def test_the_published_example_reproduces_and_the_rest_are_skipped_without_calc(self) -> None:
        with patch.object(audit, 'SOFFICE', None):
            results = audit.run(RECORD)
        self.assertEqual(results[0], audit.Result('age/base', 'reproduced'))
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
        print('\n' + audit.summary(results))
        for result in results:
            if result.case in chosen:
                with self.subTest(result.case):
                    self.assertIn(result.outcome, ('reproduced', 'fixed'), '\n'.join(result.messages))
