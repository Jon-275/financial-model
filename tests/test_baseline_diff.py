"""Check the v1.7.0 baseline receipt, the Texas example record and the rules for listed moves."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import baseline_diff as diff
import shared_state_baseline as baseline
import test_shared_state_baseline as state_tests
from test_shared_state_baseline import MANIFEST


TAG_WORKBOOK = '046192e0e7a4588b45033f08ae8094f4ab03b68bd5fdc6f761c8df63b9842495'
OLD, NEW = 100.0, 250.0


def plan(*amounts: float, first_row: int = 5, shortfall: tuple[float, ...] = ()) -> dict[str, dict[str, str]]:
    """Build a small fictional Projection sheet: one amount per year from 2026, in column C."""
    cells = {'A1': 'Title', 'A4': 'Yr', 'B4': 'Calendar year', 'C4': 'Amount', 'Z4': diff.SHORTFALL_HEADER}
    for index, amount in enumerate(amounts):
        row = first_row + index
        cells |= {f'A{row}': float(index).hex(), f'B{row}': float(2026 + index).hex(), f'C{row}': float(amount).hex()}
        if index < len(shortfall):
            cells[f'Z{row}'] = float(shortfall[index]).hex()
    return {'Projection': cells}


def listed(old: object = OLD, new: object = NEW, *, years: tuple[object, ...] = (2027,), **changes: object) -> dict:
    """Build an expected-moves file that lists one change to the fictional plan's amount."""
    entry = {'case': 'tx-single', 'path': 'base', 'years': list(years), 'field': 'Projection!C',
             'old': [float(old).hex() if isinstance(old, float) else old] * len(years),
             'new': [float(new).hex() if isinstance(new, float) else new] * len(years)}
    record = {'unit': 'X-1', 'base': 'v1.7.0', 'reviewer': 'A fictional reviewer', 'reason': 'Example.',
              'moves': [entry], 'counts': {'tx-single': len(years)}, 'audit_checks': []}
    return {'x-1.json': record | changes}


class ReceiptTests(TestCase):
    """The stored records are the v1.7.0 figures and say so."""

    def test_the_confirmation_names_these_twelve_files_and_their_years(self) -> None:
        """The receipt is for the pinned files, reports no difference and states each case's years."""
        receipt = json.loads(diff.CONFIRMATION.read_text())
        self.assertEqual(receipt['manifest'], MANIFEST)
        self.assertEqual(receipt['manifest'], baseline.manifest())
        self.assertEqual(receipt['tag_commit'], 'daa3c5618e70bf5820f2cc2790839da5d31c2545')
        self.assertEqual(list(receipt['cases']), [case.name for case in baseline.CASES])
        for case in baseline.CASES:
            entry = receipt['cases'][case.name]
            self.assertEqual(entry['differences'], 0, case.name)
            self.assertEqual((entry['first_year'], entry['last_year'], entry['years']),
                             diff.coverage(baseline.read(case)), case.name)
        self.assertEqual([receipt['cases'][name]['years'] for name in ('tx-single', 'ks-single', 'or-joint')],
                         [61, 5, 37])
        self.assertEqual(receipt['compiled_plan_sha256']['tag'], receipt['compiled_plan_sha256']['main'])

    def test_the_baseline_loads_clean_and_nothing_has_moved(self) -> None:
        """There are thirteen stored cases with no error cells, and a snapshot does not move against itself.

        The snapshot is compared with itself, so this proves only that the baseline loads with no
        error cells and that the checker accepts an empty move set. The real comparisons with a
        fresh run are ``state_problems`` (Calc) and ``texas_problems`` (Python), which read the
        move files, so adding a move file does not fail this test.
        """
        stored = diff.load()
        self.assertEqual(len(stored), 13)
        self.assertEqual(diff.check(diff.moves(stored, stored), {}), [])

    def test_a_partial_run_accepts_a_listed_move_and_names_an_unlisted_one(self) -> None:
        """A test that recalculates some cases passes a listed move and fails an unlisted or mislisted one."""
        stored = {'tx-single': baseline.read(baseline.CASES[4])}
        fresh = deepcopy(stored)
        old = baseline._number(stored['tx-single']['Cash_Flow']['B9'])
        fresh['tx-single']['Cash_Flow']['B9'] = (old + 1).hex()
        (move,) = diff.moves(stored, fresh)
        entry = {'case': move.case, 'path': move.path, 'years': [move.year], 'field': move.field,
                 'old': [move.old], 'new': [move.new]}
        self.assertEqual(diff.unlisted(stored, fresh, {'unit.json': {'moves': [entry]}}), [])
        self.assertEqual(len(diff.unlisted(stored, fresh, {})), 1)
        wrong = {**entry, 'new': [(old + 2).hex()]}
        self.assertEqual(len(diff.unlisted(stored, fresh, {'unit.json': {'moves': [wrong]}})), 1)

    def test_a_change_just_above_the_tolerance_in_a_stored_case_is_a_move(self) -> None:
        """One recorded amount nudged past the shared tolerance is found, by year, and fails unlisted."""
        stored = {'tx-single': baseline.read(baseline.CASES[4])}
        old = baseline._number(stored['tx-single']['Cash_Flow']['B9'])
        tolerance = max(baseline.ABSOLUTE, baseline.ULPS * math.ulp(abs(old)))
        for factor, count in ((.5, 0), (1.5, 1)):
            changed = deepcopy(stored)
            changed['tx-single']['Cash_Flow']['B9'] = (old + factor * tolerance).hex()
            found = diff.moves(stored, changed)
            self.assertEqual([move.key for move in found], [('tx-single', 'base', 2030, 'Cash_Flow!B')][:count])
            self.assertEqual(len(diff.check(found, {})), count)

    def test_an_error_or_non_finite_cell_in_the_baseline_stops_the_load(self) -> None:
        """Error text and NaN are counted on load, and one is enough to refuse the baseline."""
        for bad in ('#DIV/0!', 'Err:502', 'nan', '-inf'):
            with patch.object(baseline, 'read', return_value=plan(1, 2) | {'Cash_Flow': {'C9': bad}}):
                with self.assertRaisesRegex(ValueError, '12 error or non-finite'):
                    diff.load()


class MoveTests(TestCase):
    """A move is keyed by case, path, calendar year and field."""

    def found(self, after: dict, before: dict | None = None) -> list[diff.Move]:
        """Compare two fictional plans stored as the Texas single case."""
        return diff.moves({'tx-single': before or plan(50, OLD, 70)}, {'tx-single': after})

    def test_a_changed_amount_is_keyed_by_its_calendar_year(self) -> None:
        """The year comes from the row's year column, so rows that only shift down do not move."""
        (move,) = self.found(plan(50, NEW, 70))
        self.assertEqual((move.key, move.kind), (('tx-single', 'base', 2027, 'Projection!C'), 'changed'))
        self.assertEqual((move.old, move.new), (OLD.hex(), NEW.hex()))
        self.assertEqual(self.found(plan(50, OLD, 70, first_row=6)), [])
        self.assertEqual([move.year for move in self.found(plan(50, NEW, 70, first_row=6))], [2027])

    def test_a_cell_outside_the_year_rows_keeps_its_address(self) -> None:
        """A title or header has no year, so its field is the full address."""
        after = plan(50, OLD, 70)
        after['Projection']['A1'] = 'New title'
        self.assertEqual([move.key for move in self.found(after)], [('tx-single', 'base', None, 'Projection!A1')])

    def test_added_and_removed_fields_and_years_are_moves(self) -> None:
        """A cell on one side only is reported as added or removed."""
        after = plan(50, OLD, 70)
        after['Projection']['D6'] = OLD.hex()
        self.assertEqual([(move.field, move.kind) for move in self.found(after)], [('Projection!D', 'added')])
        self.assertEqual({move.kind for move in self.found(plan(50, OLD))}, {'removed'})
        self.assertEqual({move.year for move in self.found(plan(50, OLD))}, {2028})

    def test_nan_never_equals_anything(self) -> None:
        """The same NaN or error text on both sides is still a move."""
        for bad in ('nan', '#N/A'):
            both = plan(50, OLD, 70)
            both['Projection']['C6'] = bad
            self.assertEqual(len(self.found(deepcopy(both), both)), 1, bad)

    def test_the_case_set_must_match_exactly(self) -> None:
        """A missing or extra case is an error, not a quiet pass."""
        both = {'tx-single': plan(1), 'tx-joint': plan(1)}
        for before, after in ((both, {'tx-single': plan(1)}), ({'tx-single': plan(1)}, both)):
            with self.assertRaisesRegex(ValueError, 'tx-joint'):
                diff.moves(before, after)

    def test_two_rows_for_one_year_are_refused(self) -> None:
        """A repeated calendar year would make two cells share one key."""
        twice = plan(50, OLD)
        twice['Projection']['B6'] = float(2026).hex()
        with self.assertRaisesRegex(ValueError, '2026'):
            self.found(twice)


class ExpectedMoveTests(TestCase):
    """The observed moves and the listed moves must be the same set."""

    def setUp(self) -> None:
        """Observe one fictional move: the 2027 amount goes from 100 to 250."""
        self.found = diff.moves({'tx-single': plan(50, OLD, 70)}, {'tx-single': plan(50, NEW, 70)})

    def test_a_listed_move_with_the_right_figures_passes(self) -> None:
        """The control: every defeat below differs from this file in one respect."""
        self.assertEqual(diff.check(self.found, listed()), [])

    def test_each_defeat_fails(self) -> None:
        """Unlisted, not observed, wrong figures, shifted year, stale, duplicate and malformed files fail."""
        nothing: list[diff.Move] = []
        record = listed()['x-1.json']
        twice = listed(moves=record['moves'] * 2, counts={'tx-single': 2})
        cases = {
            'unlisted move': (self.found, {}, 'no file lists'),
            'listed move that did not happen': (nothing, listed(audit_checks=['edge/pay:Projection!J6']), 'did not happen'),
            'wrong new': (self.found, listed(new=251.0), 'new value'),
            'wrong old': (self.found, listed(old=99.0), 'old value'),
            'nan as new': (self.found, listed(new='nan'), 'new value'),
            'shifted year': (self.found, listed(years=(2028,)), 'did not happen'),
            'stale file': (nothing, listed(), 'matches no observed move'),
            'file listing nothing': (self.found, listed(moves=[], counts={}), 'matches no observed move'),
            'duplicate key': (self.found, twice, 'listed twice'),
            'same key in two files': (self.found, listed() | {'y-2.json': record}, 'listed twice'),
            'year range': (self.found, listed(years=('2027-2028',)), 'whole years'),
            'wildcard year': (self.found, listed(years=('*',)), 'whole years'),
            'wrong count': (self.found, listed(counts={'tx-single': 2}), 'counts'),
            'missing reviewer': (self.found, listed(reviewer=''), 'reviewer'),
            'values not matching years': (self.found, listed(moves=[record['moves'][0] | {'old': []}]), 'one old'),
        }
        for name, (found, files, message) in cases.items():
            with self.subTest(name):
                problems = diff.check(found, files)
                self.assertTrue(any(message in problem for problem in problems), problems)

    def test_a_later_unit_follows_the_earlier_units_file(self) -> None:
        """100 -> 180 in unit X-1, then 180 -> 250 in unit Y-2, which follows it: passes, each file keeping its values.

        Defeats: Y-2 without ``follows`` (listed twice), Y-2's old not X-1's new, Y-2's new not the
        run, X-1's old not the baseline, and a ``follows`` naming no file here.
        """
        first = listed(new=180.0)['x-1.json']
        later = listed(old=180.0)['x-1.json'] | {'unit': 'Y-2', 'follows': 'x-1.json'}
        self.assertEqual(diff.check(self.found, {'y-2.json': later, 'x-1.json': first}), [])
        self.assertEqual(diff.unlisted({'tx-single': plan(50, OLD, 70)}, {'tx-single': plan(50, NEW, 70)},
                                       {'x-1.json': first, 'y-2.json': later}), [])
        cases = {
            'no follows': ({'x-1.json': first, 'y-2.json': {**later, 'follows': None}}, 'listed twice'),
            'a gap in the chain': ({'x-1.json': first, 'y-2.json': listed(old=181.0)['x-1.json'] | {
                'follows': 'x-1.json'}}, 'is not the new value'),
            'wrong run value': ({'x-1.json': first, 'y-2.json': listed(old=180.0, new=251.0)['x-1.json'] | {
                'follows': 'x-1.json'}}, 'new value'),
            'wrong baseline': ({'x-1.json': listed(old=99.0, new=180.0)['x-1.json'], 'y-2.json': later}, 'old value'),
            'follows nothing here': ({'y-2.json': later}, 'not a file here'),
        }
        for name, (files, message) in cases.items():
            with self.subTest(name):
                problems = diff.check(self.found, files)
                self.assertTrue(any(message in problem for problem in problems), problems)

    def test_each_comparison_checks_only_its_own_entries(self) -> None:
        """A state move and a Texas move in one file: each side matches its own entry and ignores the other."""
        texas = diff.Move(diff.TEXAS, 'base', None, 'fixed_successes', 'changed', 996.0.hex(), 995.0.hex())
        record = listed()['x-1.json']
        entry = {'case': diff.TEXAS, 'path': 'base', 'years': [None], 'field': 'fixed_successes',
                 'old': [texas.old], 'new': [texas.new]}
        both = listed(moves=[*record['moves'], entry], counts={'tx-single': 1, diff.TEXAS: 1})
        self.assertEqual(diff.check([*self.found, texas], both), [])
        self.assertEqual(diff.check(self.found, both, texas=False), [])
        self.assertEqual(diff.check([texas], both, texas=True), [])
        self.assertEqual(diff.check([], listed(), texas=True), [])
        self.assertEqual(diff.check(self.found, {'t.json': record | {'moves': [entry], 'counts': {diff.TEXAS: 1}}},
                                    texas=False), [f'{self.found[0].key} moved ({OLD.hex()!r} -> {NEW.hex()!r}) but no file lists it.'])
        for found, scope, message in (([texas], False, 'did not happen'), (self.found, True, 'did not happen'),
                                      ([*self.found, texas], False, None), ([*self.found, texas], True, None)):
            problems = diff.check(found, both, texas=scope)
            self.assertEqual(bool(problems), message is not None, problems)
            self.assertTrue(all(message in problem or 'matches no' in problem for problem in problems), problems)
        misspelt = listed(moves=[record['moves'][0] | {'case': 'tx-singel'}], counts={'tx-singel': 1})
        self.assertEqual(diff.check([], misspelt, texas=True), [])
        self.assertTrue(any('did not happen' in problem for problem in diff.check(self.found, misspelt, texas=False)))

    def test_a_json_file_with_a_repeated_name_is_refused(self) -> None:
        """A second "moves" in one object would silently replace the first."""
        with TemporaryDirectory() as directory:
            Path(directory, 'x-1.json').write_text('{"unit": "X-1", "moves": [], "moves": []}')
            with self.assertRaisesRegex(ValueError, 'moves'):
                diff.load_expected(Path(directory))


class ReportTests(TestCase):
    """The report says where figures moved and what happened to shortfalls and success counts."""

    def test_it_counts_moves_by_year_and_shows_shortfalls_and_flipped_trials(self) -> None:
        """Fields by year, first changed year, first shortfall and Texas trial flips are all stated."""
        texas = json.loads(diff.TEXAS_FILE.read_text())
        after_texas = texas | {'fixed_successes': 995, 'fixed_failed': [7, *texas['fixed_failed'][1:], 1000]}
        before = {'tx-single': plan(50, OLD, 70, shortfall=(0, 0, 0)), diff.TEXAS: texas}
        after = {'tx-single': plan(50, NEW, 80, shortfall=(0, 0, 9)), diff.TEXAS: after_texas}
        text = diff.report(diff.moves(before, after), before, after)
        self.assertIn('tx-single: 3 moved fields, first changed year 2027', text)
        self.assertIn('first shortfall none -> 2028', text)
        self.assertIn('2027: 1', text)
        self.assertIn('2028: 2', text)
        self.assertIn('fixed: 996 -> 995 of 1000', text)
        self.assertIn(f'newly failing [7, 1000], newly passing [{texas["fixed_failed"][0]}]', text)
        self.assertIn('flexible: 999 -> 999 of 1000', text)


class TexasExampleTests(TestCase):
    """The shipped Example plan's market figures are recorded and reproducible without Calc."""

    def test_the_record_holds_the_v170_headline_figures(self) -> None:
        """Real ending balance $1,957,047.44, fixed 996 and flexible 999 of 1,000, on the tag's workbook."""
        record = json.loads(diff.TEXAS_FILE.read_text())
        self.assertEqual(float.fromhex(record['real_end']), 1957047.4434376098)
        self.assertEqual((record['seed'], record['pairs']), (2026, 1000))
        self.assertEqual((record['fixed_successes'], record['flexible_successes']), (996, 999))
        self.assertEqual((len(record['fixed_failed']), len(record['flexible_failed'])), (4, 1))
        self.assertEqual(record['workbook_sha256'], TAG_WORKBOOK)

    def test_the_python_route_reproduces_the_record(self) -> None:
        """Pricing the shipped workbook again gives the stored record, apart from listed Texas moves."""
        problems = diff.texas_problems(diff.texas_record())
        self.assertEqual(problems, [], '\n'.join(problems))

    def test_a_texas_failure_reports_the_fresh_record_and_ignores_state_entries(self) -> None:
        """A lost trial shows as 996 -> 995 from the fresh record; a file listing a state move does not fail it."""
        stored = json.loads(diff.TEXAS_FILE.read_text())
        self.assertEqual(diff.texas_problems(stored, listed()), [])
        fresh = stored | {'fixed_successes': 995, 'fixed_failed': [*stored['fixed_failed'], 1000]}
        problems = diff.texas_problems(fresh, listed())
        self.assertEqual(len(problems), 3, problems)
        self.assertIn('2 problems in all.', problems[-1])
        self.assertIn('fixed: 996 -> 995 of 1000; newly failing [1000]', problems[-1])

    def test_a_listed_texas_value_one_double_off_is_reported(self) -> None:
        """The Python route records exact doubles, so a listed Texas old or new value must match by hex."""
        stored = json.loads(diff.TEXAS_FILE.read_text())
        old = float.fromhex(stored['real_end'])
        new = math.nextafter(old, math.inf) + 1000.0
        fresh = stored | {'real_end': new.hex()}
        for listed_old, listed_new, problem in ((old, new, None),
                                                (old, math.nextafter(new, math.inf), 'new value'),
                                                (math.nextafter(old, 0.0), new, 'old value')):
            entry = {'case': diff.TEXAS, 'path': 'base', 'years': [None], 'field': 'real_end',
                     'old': [listed_old.hex()], 'new': [listed_new.hex()]}
            files = listed(moves=[entry], counts={diff.TEXAS: 1})
            problems = diff.texas_problems(fresh, files)
            self.assertEqual(bool(problems), problem is not None, problems)
            self.assertTrue(problem is None or problem in problems[0], problems)


class StateComparisonTests(TestCase):
    """The Calc comparison of the twelve state cases goes through the listed moves."""

    def setUp(self) -> None:
        """Stand in for a fresh capture: the stored cases with one Texas single amount moved by a dollar."""
        self.captured = {case.name: baseline.read(case) for case in baseline.CASES}
        old = baseline._number(self.captured['tx-single']['Cash_Flow']['B9'])
        self.captured['tx-single']['Cash_Flow']['B9'] = (old + 1).hex()
        entry = {'case': 'tx-single', 'path': 'base', 'years': [2030], 'field': 'Cash_Flow!B',
                 'old': [old.hex()], 'new': [(old + 1).hex()]}
        texas = {'case': diff.TEXAS, 'path': 'base', 'years': [None], 'field': 'seed', 'old': ['x'], 'new': ['y']}
        self.files = listed(moves=[entry, texas], counts={'tx-single': 1, diff.TEXAS: 1})

    def test_a_listed_state_move_passes_and_an_unlisted_one_is_reported(self) -> None:
        """The listed move is accepted, the file's Texas entry is ignored, and with no file the move is named."""
        self.assertEqual(diff.state_problems(self.captured, self.files), [])
        problems = diff.state_problems(self.captured, {})
        self.assertIn("('tx-single', 'base', 2030, 'Cash_Flow!B') moved", problems[0])
        self.assertIn('1 problems in all.\n', problems[-1])
        self.assertIn('tx-single: 1 moved fields, first changed year 2030', problems[-1])

    def test_the_calc_test_accepts_a_listed_move(self) -> None:
        """The recalculation test itself passes on a listed move and fails on the same move unlisted."""
        test = state_tests.RecalculatedBaselineTests('test_this_checkout_reproduces_every_recorded_figure')
        with patch.object(baseline, 'capture_all', return_value=self.captured) as capture:
            with patch.object(diff, 'load_expected', return_value=self.files):
                test.test_this_checkout_reproduces_every_recorded_figure()
            # The stand-in capture is the stored cases, so the real files' moves would not happen in it.
            with patch.object(diff, 'load_expected', return_value={}), \
                    self.assertRaisesRegex(AssertionError, 'no file lists it'):
                test.test_this_checkout_reproduces_every_recorded_figure()
        capture.assert_called_with(baseline.CASES)

    def test_a_move_listed_by_its_ledger_field_name_passes(self) -> None:
        """An entry may name the registered field in place of its v1.7.0 column, in both comparisons."""
        named = deepcopy(self.files)
        named['x-1.json']['moves'][0]['field'] = 'cash_flow.age'
        self.assertEqual(diff.state_problems(self.captured, named), [])
        stored = {'tx-single': baseline.read(next(case for case in baseline.CASES if case.name == 'tx-single'))}
        self.assertEqual(diff.unlisted(stored, {'tx-single': self.captured['tx-single']}, named), [])

    def test_a_field_name_that_is_not_a_v170_ledger_field_is_refused(self) -> None:
        """A misspelt name is a problem that names it, not a silent non-match."""
        named = deepcopy(self.files)
        named['x-1.json']['moves'][0]['field'] = 'cash_flow.no_such_field'
        problems = diff.state_problems(self.captured, named)
        self.assertIn("x-1.json: 'cash_flow.no_such_field' is not a ledger field of v1.7.0", problems[0])
        stored = {'tx-single': baseline.read(next(case for case in baseline.CASES if case.name == 'tx-single'))}
        reported = diff.unlisted(stored, {'tx-single': self.captured['tx-single']}, named)
        self.assertIn("x-1.json: 'cash_flow.no_such_field' is not a ledger field of v1.7.0", reported[0])

    def test_the_registry_is_read_once_per_comparison(self) -> None:
        """Naming fields does not read the ledger registry again for every entry."""
        named = deepcopy(self.files)
        named['x-1.json']['moves'][0]['field'] = 'cash_flow.age'
        real = diff.ledger_fields.load
        with patch.object(diff.ledger_fields, 'load', side_effect=real) as load:
            diff.field_names.cache_clear()
            for _ in range(3):
                self.assertEqual(diff.state_problems(self.captured, named), [])
        self.assertEqual(load.call_count, 1)

    def test_the_expected_moves_files_name_their_annual_fields(self) -> None:
        """Every state entry on a year row names a registered field, never a hand-written column."""
        coordinates = [(name, entry['field']) for name, record in diff.load_expected().items()
                       for entry in record['moves']
                       if entry['case'] != diff.TEXAS and entry['years'] != [None] and '!' in entry['field']]
        self.assertEqual(coordinates, [])
