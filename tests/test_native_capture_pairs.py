"""Regression for a flexible trial containing the preceding trial's last years."""
from math import inf, nan, nextafter
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import native_capture as trial
from xlsx_read import Cell, Sheet, address_parts, col_letter
from native_capture_acceptance import (
    EngineRows, compare_h2_rows, compare_rows, expected_cut, funding_year, trial_year, validate_cut_decisions,
    validate_uncut_pairs,
)
from native_capture_layout import (
    ANNUAL_CAPACITY, FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH, TRIAL_ANNUAL_FIRST,
    TRIAL_RECORD_COLUMN,
)
from native_excel_acceptance import check_reuse_note


class CaptureDateTests(unittest.TestCase):
    def test_refresh_dates_can_differ_but_both_must_be_valid(self):
        live, stored = Sheet('Live'), Sheet('Saved')

        def compare(current_date, previous_date):
            live.rows[7] = {28: Cell('AB7', current_date, 'n')}
            stored.rows[8] = {28: Cell('AB8', previous_date, 'n')}
            return compare_rows(live, stored, 7, 8, 28, 1, first=28, refresh_date=True)

        self.assertEqual(compare(45001, 45000.0), 1)
        for bad in (None, '', '45000', '#VALUE!', True, 0, -1, 45000.5, nan, inf, -inf):
            for current, previous, address in ((bad, 45000, 'Live!AB7'), (45001, bad, 'Saved!AB8')):
                with self.subTest(value=bad, address=address), self.assertRaisesRegex(AssertionError, address):
                    compare(current, previous)


class UncutPairTests(unittest.TestCase):
    def setUp(self):
        self.data = Sheet('Risk_Trials')
        self.positions = {59: 66, 1059: 166}
        for row in (66, 166):
            for col, value in [('B', 'test context'), (col_letter(trial.SIGNATURE_COLUMN), 'test context'),
                               ('I', 0), ('J', 0), ('CO', 5329330), ('CP', 5615108), ('G', 5615108), ('AB', row + 40000)]:
                self.write(f'{col}{row}', value)

    def write(self, address, value):
        row, col = address_parts(address)
        self.data.rows.setdefault(row, {})[col] = Cell(address, value, 'n')

    def test_no_cut_pair_matches_even_across_a_refresh_date_change(self):
        validate_uncut_pairs(self.data, self.positions)

    def test_previous_paths_balance_is_rejected_even_if_the_ending_amount_matches(self):
        self.write('CO166', 3618645)
        with self.assertRaisesRegex(AssertionError, '1059 differs from fixed trial 59 in CO166'):
            validate_uncut_pairs(self.data, self.positions)

    def test_actual_spending_cuts_allow_a_different_balance(self):
        self.write('I166', 2)
        self.write('J166', 300)
        self.write('G166', 5500000)
        validate_uncut_pairs(self.data, self.positions)

    def test_missing_cut_metadata_cannot_classify_a_path_as_cut_or_uncut(self):
        for column, value in (('I', None), ('I', '0'), ('I', False), ('I', 0.1), ('J', nan), ('J', 1)):
            with self.subTest(column=column, value=value):
                self.setUp()
                self.write(f'{column}166', value)
                with self.assertRaises(AssertionError):
                    validate_uncut_pairs(self.data, self.positions)

    def test_uncut_and_cut_pairs_require_current_opening_and_closing_context(self):
        for count in (0, 1):
            for col, row in (('B',66), ('B',166), (col_letter(trial.SIGNATURE_COLUMN),66),
                             (col_letter(trial.SIGNATURE_COLUMN),166)):
                with self.subTest(count=count, col=col, row=row):
                    self.setUp()
                    self.write('I166', count)
                    self.write('J166', 100 * count)
                    self.write(f'{col}{row}', 'stale')
                    with self.assertRaisesRegex(AssertionError, 'assumption record'):
                        validate_uncut_pairs(self.data, self.positions)


class FlexibleDecisionTests(unittest.TestCase):
    def test_retirement_opens_below_but_never_at_threshold(self):
        years = [(100, False), (100, True), (0, True)]
        for fixed, expected in ((nextafter(80, -inf), True), (80, False), (nextafter(80, inf), False)):
            with self.subTest(fixed=fixed):
                self.assertEqual(expected_cut([0, fixed, 0], years, .8, .15, .3), expected)

    def test_policy_off_and_ineligible_working_or_mortgage_years(self):
        for settings in ((0, .15, .3), (.8, 0, .3), (.8, .15, 0)):
            self.assertFalse(expected_cut([0], [(100, True)], *settings))
        self.assertFalse(expected_cut([0, 0], [(100, False), (100, False)], .8, .15, .3))
        self.assertTrue(expected_cut([0], [(100, True)], .8, .15, .3))

    def test_unknown_amounts_do_not_support_any_equivalence_claim(self):
        for bad in (True, '', '80', None, '#VALUE!', -1, inf, nan):
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                expected_cut([50, bad], [(100, True), (100, True)], .8, .15, .3)
        with self.assertRaises(ValueError):
            expected_cut([50], [(100, True), (100, True)], .8, .15, .3)

    def test_native_run_note_matches_visible_status_and_cannot_exceed_uncut_pairs(self):
        prefix = 'Updated 1,000 paired paths and 33 stress cases. '
        for value, expected in (('0', 0), ('515', 515), ('1,013', 1013), ('1\u202f013', 1013)):
            text = prefix + value + ' flexible paths used their verified fixed results.'
            self.assertEqual(check_reuse_note(text, text, expected), expected)
        for paired in ('1 paired path', '10 paired paths'):
            singular = f'Updated {paired} and 33 stress cases. 1 flexible path used its verified fixed result.'
            self.assertEqual(check_reuse_note(singular, singular, 1, expected=1), 1)
        malformed = prefix + '1 flexible path used their verified fixed results.'
        with self.assertRaises(AssertionError):
            check_reuse_note(malformed, malformed, 1)
        text = prefix + '516 flexible paths used their verified fixed results.'
        for visible, ceiling in ((text, 515), ('stale message', 1013)):
            with self.assertRaises(AssertionError):
                check_reuse_note(text, visible, ceiling)
        with self.assertRaisesRegex(AssertionError, 'Expected 515'):
            check_reuse_note(prefix + '0 flexible paths used their verified fixed results.',
                             prefix + '0 flexible paths used their verified fixed results.', 515, expected=515)

    def test_first_opening_last_opening_and_excluded_final_balance(self):
        def write(sheet, column, row, value):
            coord = f'{column}{row}'
            number = address_parts(coord)[1]
            sheet.rows.setdefault(row, {})[number] = Cell(coord, value, 'n')
        book = {name: Sheet(name) for name in ('Inputs','Projection','Risk_Settings')}
        inputs, projection, settings = book.values()
        for row, number in ((70,4), (37,300), (38,100), (56,.7)):
            write(inputs,'B',row,number)
        for row, number in ((6,.8), (7,.15), (8,.3)):
            write(settings,'B',row,number)
        for row in range(5,9):
            write(projection,'BH',row,100)
            write(projection,'E',row,'Medicare')
            write(projection,'F',row,'MFJ')
        data = Sheet('Risk_Trials')
        fixed_row, flexible_row = 10, 20
        for pair, paths, expected_count in [
                ((1,1001), [79,100,100,100], 1), ((1000,2000), [100,100,79,100], 1),
                ((2001,2101), [100,100,100,79], 0), ((2013,2113), [80,80,80,80], 0)]:
            with self.subTest(pair=pair):
                positions = dict(zip(pair,(fixed_row,flexible_row)))
                for offset, value in enumerate(paths):
                    write(data,col_letter(trial.ANNUAL_FIRST + trial.ANNUAL_CAPACITY + offset),fixed_row,value)
                write(data,'I',flexible_row,expected_count)
                validate_cut_decisions(book,data,positions)
                write(data,'I',flexible_row,1 - expected_count)
                with self.assertRaisesRegex(AssertionError, 'disagrees'):
                    validate_cut_decisions(book,data,positions)


class H2CaptureTests(unittest.TestCase):
    """A captured row comes from the engine with H2; the worksheet trial formulas keep the rule before H2.

    Owner ruling A (2026-12-16): the captured row must equal the engine's own run, the worksheet
    must equal the engine run with H2 undone in every cell, and the cells H2 moves are reported
    by name and count. A cell of a year before the first yielding sale may not move, so there the
    captured row equals the worksheet. A trial with no yielding sale still matches the worksheet directly.
    """

    def setUp(self) -> None:
        """A five-cell stand-in trial: A and B summarize the path, C to E are years 0 to 2; H2 moves C."""
        self.live, self.saved = Sheet('Risk_Trials'), Sheet('Risk_Trials')
        self.h2 = (1, 10, 20.5, 30, None)
        self.undone = (1, 10, 21.0, 30, None)
        self.fill(self.saved, 8, self.h2)
        self.fill(self.live, 7, self.undone)

    @staticmethod
    def fill(sheet: Sheet, row: int, values: tuple[object, ...]) -> None:
        """Write one stand-in row from column A."""
        sheet.rows[row] = {column: Cell(f'{col_letter(column)}{row}', value, 'n')
                           for column, value in enumerate(values, 1) if value is not None}

    def compare(self, first_sale: int | None = 0,
                cents: tuple[object, ...] | None = None) -> tuple[int, list[str]] | tuple[int, list[str], list[str]]:
        """Compare the stand-in rows as the release check does, with the first yielding sale in year ``first_sale``.

        ``cents`` is the run with only the walk undone; without it the engine's own run stands
        for it (no walk cell), and the count and the H2 cells are returned as before.
        """
        rows = EngineRows(self.h2, self.undone, first_sale, lambda column: column - 3 if column >= 3 else None, cents)
        count, moved, walked = compare_h2_rows(self.live, self.saved, 7, 8, 5, 1, rows)
        return (count, moved) if cents is None else (count, moved, walked)

    def test_a_cell_whole_dollar_requests_move_is_named_apart_from_the_h2_cells(self) -> None:
        """The walk moves D in year 1 before the first sale in year 2: named as a walk cell, never refused as H2."""
        self.h2, self.undone = (1, 10, 21.0, 30.4, 40.9), (1, 10, 21.0, 30.0, 41.5)
        cents = (1, 10, 21.0, 30.0, 40.5)
        self.fill(self.saved, 8, self.h2)
        self.fill(self.live, 7, self.undone)
        self.assertEqual(self.compare(first_sale=2, cents=cents), (5, ['E8'], ['D8', 'E8']))
        # The same row judged without the cent run is the defect this fixes: the walk's move is refused as H2's.
        with self.assertRaisesRegex(AssertionError, 'Risk_Trials!D8 moves under H2 in year 1'):
            self.compare(first_sale=2)
        # H2 itself may still not move a year before the sale.
        with self.assertRaisesRegex(AssertionError, 'Risk_Trials!E8 moves under H2 in year 2'):
            self.compare(first_sale=3, cents=cents)

    def test_a_path_with_no_yielding_sale_may_still_move_by_the_walk(self) -> None:
        """No sale: H2 moves nothing; the walk's cells are named and the captured row is not held to the worksheet there."""
        self.h2, self.undone = (1, 10, 21.0, 30.4, None), (1, 10, 21.0, 30.0, None)
        self.fill(self.saved, 8, self.h2)
        self.fill(self.live, 7, self.undone)
        self.assertEqual(self.compare(first_sale=None, cents=self.undone), (5, [], ['D8']))

    def test_old_direct_comparison_refuses_an_h2_trial(self) -> None:
        """The CI failure: the direct comparison names the cell H2 moved."""
        with self.assertRaisesRegex(AssertionError, 'Trial 1, Risk_Trials!C8 differs from its worksheet result'):
            compare_rows(self.live, self.saved, 7, 8, 5, 1)

    def test_h2_trial_is_backed_by_the_undone_run_and_names_the_moved_cells(self) -> None:
        """Every cell is compared; the one H2 moves is named and counted."""
        self.assertEqual(self.compare(), (5, ['C8']))

    def test_captured_row_must_equal_the_engine_run(self) -> None:
        """A captured cell that is not the engine's own result is refused."""
        self.fill(self.saved, 8, (1, 10, 20.6, 30, None))
        with self.assertRaisesRegex(AssertionError, r'Trial 1, Risk_Trials!C8 differs from the engine.s own run'):
            self.compare()

    def test_worksheet_must_equal_the_run_with_h2_undone(self) -> None:
        """A worksheet cell that differs from the H2-undone run is refused, even one H2 does not move."""
        for values, label in (((1, 10, 21.0, 31, None), 'D8'), ((1, 10, 22.0, 30, None), 'C8'),
                              ((1, 10, 21.0, 30, 5), 'E8')):
            with self.subTest(label=label):
                self.fill(self.live, 7, values)
                with self.assertRaisesRegex(AssertionError, f'Trial 1, Risk_Trials!{label} differs from the engine run '
                                            'with H2 undone'):
                    self.compare()

    def test_trial_with_no_yielding_sale_matches_the_worksheet_directly(self) -> None:
        """Without a yielding sale H2 may move nothing, and the captured row is the worksheet's."""
        with self.assertRaisesRegex(AssertionError, 'Trial 1 has no brokerage sale with a yield, but H2 moves C8'):
            self.compare(first_sale=None)
        self.h2 = self.undone
        self.fill(self.saved, 8, self.h2)
        self.assertEqual(self.compare(first_sale=None), (5, []))

    def test_a_year_before_the_first_yielding_sale_may_not_move(self) -> None:
        """The review's plant P4: an H2-path fault in a year before the sale, captured by the same engine."""
        with self.assertRaisesRegex(AssertionError, 'Trial 1, Risk_Trials!C8 moves under H2 in year 0, before the '
                                    'first brokerage sale with a yield in year 1'):
            self.compare(first_sale=1)
        self.assertEqual(self.compare(first_sale=0), (5, ['C8']))

    def test_summary_cells_may_move_before_the_first_yielding_sale(self) -> None:
        """A path-summary cell has no year: it is reported, not refused."""
        self.h2, self.undone = (1, 11, 21.0, 30, None), (1, 10, 21.0, 30, None)
        self.fill(self.saved, 8, self.h2)
        self.fill(self.live, 7, self.undone)
        self.assertEqual(self.compare(first_sale=2), (5, ['B8']))

    def test_layout_years(self) -> None:
        """Each per-year column of the trial and funding layouts names its year; the opening year is -1."""
        for block in (0, ANNUAL_CAPACITY):
            self.assertEqual(trial_year(TRIAL_ANNUAL_FIRST + block), -1)
            self.assertEqual(trial_year(TRIAL_ANNUAL_FIRST + block + 1), 0)
            self.assertEqual(trial_year(TRIAL_ANNUAL_FIRST + block + ANNUAL_CAPACITY - 1), ANNUAL_CAPACITY - 2)
        for column in (1, TRIAL_ANNUAL_FIRST - 1, TRIAL_RECORD_COLUMN):
            self.assertIsNone(trial_year(column))
        self.assertEqual(funding_year(FUNDING_ANNUAL_FIRST), -1)
        self.assertEqual(funding_year(FUNDING_ANNUAL_FIRST + FUNDING_YEAR_WIDTH - 1), -1)
        self.assertEqual(funding_year(FUNDING_ANNUAL_FIRST + FUNDING_YEAR_WIDTH), 0)
        self.assertEqual(funding_year(FUNDING_RECORD_COLUMN - 1), ANNUAL_CAPACITY - 2)
        for column in (1, FUNDING_ANNUAL_FIRST - 1, FUNDING_RECORD_COLUMN):
            self.assertIsNone(funding_year(column))


if __name__ == '__main__':
    unittest.main()
