"""Prove independent v11 save evidence rejects a changed signed audit vector."""

from unittest import TestCase

from shared_kansas_invested_acceptance import (
    AUDIT_FIELDS, CASES, SETTINGS, SHEET, compare_audit, compare_blank_tail, oracle, seeded_path, settlement_years,
)
from xlsx_read import Cell, Sheet, col_letter


class SharedKansasInvestedAcceptanceTests(TestCase):
    def test_signed_ranked_vector_and_empty_repeated_slots(self) -> None:
        """Compare a signed year exactly enough to catch substitution or stale results."""
        tables, costs = oracle()
        inputs = CASES['single']
        annual = settlement_years(tables, inputs, path=seeded_path(inputs, 1, SETTINGS), stress=costs)
        sheet = Sheet(SHEET)
        for row, year in enumerate(annual, 9):
            values = (1, year.projection['B'], *(getattr(year, group)[key] for group, key in AUDIT_FIELDS))
            sheet.rows[row] = {col: Cell(f'{col_letter(col)}{row}', value, 'n')
                               for col, value in enumerate(values, 19)}
        self.assertLess(sheet['Y9'].value, 0)
        self.assertEqual(compare_audit(sheet, (1, 1, 1), {1: annual}), len(annual))
        original = sheet['Y9']
        sheet.rows[9][25] = Cell('Y9', -original.value, 'n')
        with self.assertRaisesRegex(ValueError, 'Y9 differs'):
            compare_audit(sheet, (1, 1, 1), {1: annual})
        sheet.rows[9][25] = original
        sheet.rows[114] = {19: Cell('S114', 1, 'n')}
        with self.assertRaisesRegex(ValueError, 'S114 differs'):
            compare_audit(sheet, (1, 1, 1), {1: annual})

    def test_tail_refuses_far_late_values_and_blank_formulas(self) -> None:
        """A result outside the active horizon must be a physically empty literal."""
        sheet = Sheet('Risk_Trials', {8: {50: Cell('AX8', 5, 'n')}})
        with self.assertRaisesRegex(ValueError, 'AX8 differs'):
            compare_blank_tail(sheet, 8, 45, 60)
        sheet.rows[8][50] = Cell('AX8', None, 'str', '=""')
        with self.assertRaisesRegex(ValueError, 'AX8 differs'):
            compare_blank_tail(sheet, 8, 45, 60)
