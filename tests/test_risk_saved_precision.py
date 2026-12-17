"""Prove the test-side oracle ``saved_precision`` on the frozen v1.7.0 record: it gives the cell the workbook saved."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from unittest import TestCase

import python_baseline as baseline
from v170_precision import saved_precision

# Reviewed counts over the whole record. A new record changes them in the same change.
PAIRS = 13387
PLAIN_FORMAT_MISSES = 206
CELLS = 14140


def plain(value: float) -> float:
    """Round by formatting the exact binary value to 15 digits: the rule that is not enough."""
    return float(format(value, '.15g'))


def pairs() -> Iterator[tuple[str, str, float, float]]:
    """Yield each value the v1.7.0 loader recomputed with last bits unlike its saved cell."""
    for household in baseline.households():
        for location, value, saved in baseline.read(household.name)['recomputed']['different']:
            yield household.name, location, float.fromhex(value), float.fromhex(saved)


def calculated_cells() -> Iterator[tuple[str, str, baseline.Encoded]]:
    """Yield every calculated number in the record: annual facts, calculated inputs and tax formulas."""
    for household in baseline.households():
        record = baseline.read(household.name)
        stored, facts = record['scenario'], record['facts']
        for sheet, cells in facts['opening'].items():
            for column, value in cells.items():
                yield household.name, f'{sheet}!{column} opening', value
        for sheet, columns in facts['years'].items():
            for column, values in columns.items():
                for row, value in zip(facts['rows'], values):
                    yield household.name, f'{sheet}!{column}{row}', value
        for row in stored['calculated_input_rows']:
            yield household.name, f'input {row}', stored['inputs'][str(row)]
        for address in stored['tax_formula_cells']:
            yield household.name, f'Tax_Tables!{address}', stored['tax'][address]


class SavedPrecisionTests(TestCase):
    """The one rounding function reproduces what the workbook saved, where plain formatting does not."""

    def test_each_recomputed_value_rounds_to_its_saved_cell(self) -> None:
        """Every unrounded value in the record rounds to exactly the cell v1.7.0 read."""
        missed: list[str] = []
        counts: Counter[str] = Counter()
        for household, location, value, saved in pairs():
            counts['pairs'] += 1
            counts['plain_misses'] += plain(value) != saved
            if saved_precision(value) != saved:
                missed.append(f'{household} {location}: {value!r} gives {saved_precision(value)!r}, saved {saved!r}')
        print(f'\nsaved_precision: {counts["pairs"] - len(missed)} of {counts["pairs"]} recomputed values match their '
              f"saved cell; plain '%.15g' matches {counts['pairs'] - counts['plain_misses']}")
        self.assertEqual(missed[:10], [], f'{len(missed)} values do not round to their saved cell')
        self.assertEqual((counts['pairs'], counts['plain_misses']), (PAIRS, PLAIN_FORMAT_MISSES))

    def test_every_recorded_calculated_cell_is_already_at_saved_precision(self) -> None:
        """A saved cell is a fixed point: rounding it again changes nothing."""
        count, moved = 0, []
        for household, location, value in calculated_cells():
            if not baseline.is_hex(value):
                continue
            count += 1
            saved = baseline.unnumber(value)
            if saved_precision(saved).hex() != value:
                moved.append(f'{household} {location}: {saved!r}')
        print(f'\nsaved_precision: {count - len(moved)} of {count} recorded calculated cells are unchanged by it')
        self.assertEqual(moved[:10], [])
        self.assertEqual(count, CELLS)

    def test_a_decimal_tie_rounds_half_away_from_zero_on_the_shortest_text(self) -> None:
        """The shortest text of 0.1234567890123445 ends in a 5; it rounds up, and its negative down."""
        value = 0.1234567890123445
        self.assertEqual(repr(value), '0.1234567890123445')
        self.assertEqual(saved_precision(value), 0.123456789012345)
        self.assertEqual(saved_precision(-value), -0.123456789012345)
        # The exact binary value is just below the tie, so formatting it rounds down.
        self.assertEqual(plain(value), 0.123456789012344)

    def test_values_with_15_digits_or_fewer_and_special_values_pass_through(self) -> None:
        """Short decimals, whole numbers, zero of either sign and non-finite values are returned as given."""
        for value in (0.0, 1.0, -2.5, 0.025, 123456789012345.0, 1e300, 5e-324, 19500.0):
            self.assertEqual(saved_precision(value).hex(), value.hex())
        self.assertEqual(saved_precision(-0.0).hex(), (-0.0).hex())
        self.assertEqual(saved_precision(float('inf')), float('inf'))
        self.assertNotEqual(saved_precision(float('nan')), saved_precision(float('nan')))
        self.assertEqual(saved_precision(1.0000000000000002), 1.0)
        self.assertEqual(saved_precision(123456789012345678.0), 123456789012346000.0)
