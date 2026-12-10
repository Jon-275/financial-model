"""Link solver source values once so trial rows can share local formulas."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
import re

from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils.cell import coordinate_from_string, get_column_letter, range_boundaries


REFERENCE_FUNCTIONS = {
    'AREAS', 'CELL', 'COLUMN', 'COLUMNS', 'COUNTA', 'COUNTBLANK',
    'FORMULATEXT', 'INDIRECT', 'ISBLANK', 'ISFORMULA', 'ISLOGICAL',
    'ISNUMBER', 'ISREF', 'ISTEXT', 'OFFSET', 'ROW', 'ROWS',
}
VALUE_COLUMN = 57
_BANK_REFERENCE = re.compile(r'\$BE\$(\d+)(?::\$[A-Z]{1,3}\$(\d+))?')


def literal_comparisons(reference: str, expected: str | int | Decimal) -> tuple[str, str]:
    """Return Excel type and exact value comparisons for an approved input."""
    if isinstance(expected, str):
        escaped = expected.replace('"', '""')
        return f'ISTEXT({reference})', f'EXACT({reference},"{escaped}")'
    if type(expected) is int and abs(expected) < 10**15:
        return f'ISNUMBER({reference})', f'{reference}={expected}'
    if not isinstance(expected, Decimal) or not expected.is_finite():
        raise ValueError(f'Use an exactly representable Excel input at {reference}.')
    bound = float(expected)
    literal = format(bound, '.15g')
    # OOXML can spell 0.075 as 0.074999999999999997. The formula must
    # use an Excel-readable literal with the same stored binary64 value.
    if not isfinite(bound) or float(literal) != bound or (bound == 0 and expected != 0):
        raise ValueError(f'Use an exactly representable Excel input at {reference}.')
    return f'ISNUMBER({reference})', f'{reference}={literal}'


class LocalSources:
    """Keep array shapes and absolute links stable within each solver sheet.

    A scope is one cash year's block of the sheet. Every scope shares the links the first
    (opening) scope wrote; any other link belongs to the scope that wrote it, so a later
    year never reads a value another later year links, and each year refreshes only the
    opening block and its own.
    """

    def __init__(self, put):
        self.put = put
        self.aliases = defaultdict(dict)
        self.opening = {}
        self.next_row = defaultdict(lambda: 2)

    def _alias(self, sheet, reference, scope=None):
        source, address = reference.rsplit('!', 1)
        source = source.strip("'").replace("''", "'")
        first_col, first_row, last_col, last_row = range_boundaries(address)
        key = source, first_col, first_row, last_col, last_row
        opening = self.opening.setdefault(sheet, scope)
        for owner in (opening, scope):
            if key in self.aliases[sheet, owner]:
                return self.aliases[sheet, owner][key]
        row = self.next_row[sheet]
        height = last_row - first_row + 1
        width = last_col - first_col + 1
        if row == 2:
            self.put(sheet, 'BD1', 'Calculation source', 'header')
            self.put(sheet, 'BE1', 'Linked value', 'header')
        quoted = "'" + source.replace("'", "''") + "'"
        for offset in range(height):
            original_row = first_row + offset
            first = f'{get_column_letter(first_col)}{original_row}'
            self.put(sheet, f'BD{row + offset}', f'{source}!{first}', 'report_caption')
            for column in range(width):
                original = f'${get_column_letter(first_col + column)}${original_row}'
                local = f'{get_column_letter(VALUE_COLUMN + column)}{row + offset}'
                self.put(sheet, local, f'={quoted}!{original}')
        start = f'$BE${row}'
        end = f'${get_column_letter(VALUE_COLUMN + width - 1)}${row + height - 1}'
        alias = start if height == width == 1 else f'{start}:{end}'
        self.aliases[sheet, scope][key] = alias
        self.next_row[sheet] += height
        return alias

    def localize(self, sheet, formula, scope=None):
        """Point each external range at this sheet's linked copy, written once per scope."""
        tokens = Tokenizer(formula)
        functions = []
        for token in tokens.items:
            if token.type == 'FUNC':
                if token.subtype == 'OPEN':
                    functions.append(token.value[:-1].upper())
                else:
                    functions.pop()
            elif token.type == 'OPERAND' and token.subtype == 'RANGE' and '!' in token.value:
                if not any(name in REFERENCE_FUNCTIONS for name in functions):
                    token.value = self._alias(sheet, token.value, scope)
        return tokens.render()


@dataclass(frozen=True)
class SourceBank:
    """Rows of a solver sheet's linked values (column BE) that each cash year reads first.

    The first cash year reads BE2:BE{first_end}. Every later cash year reads its own
    block of ``stride`` rows, starting at ``next_start`` for the second cash year.
    """

    first_end: int
    next_start: int
    stride: int


def source_bank(formulas: Iterable[tuple[str, object]], rows_per_year: int) -> SourceBank:
    """Derive the per-year source blocks from a solver sheet's written cells.

    Each linked value belongs to the first cash year whose withdrawal search reads it.
    The blocks must tile every written linked value: one opening block, then equal
    consecutive blocks, or a fixed refresh schedule cannot follow them.
    """
    written: set[int] = set()
    first_use: dict[int, int] = {}
    for address, formula in formulas:
        column, number = coordinate_from_string(address)
        if column == 'BE':
            if number > 1:
                written.add(number)
            continue
        if not isinstance(formula, str) or number < 2:
            continue
        for match in _BANK_REFERENCE.finditer(formula):
            top = int(match[1])
            for linked in range(top, int(match[2] or top) + 1):
                first_use[linked] = min(first_use.get(linked, number), number)
    blocks: dict[int, list[int]] = defaultdict(list)
    for linked, number in first_use.items():
        blocks[(number - 2) // rows_per_year].append(linked)
    if set(first_use) != written or 0 not in blocks:
        raise ValueError('Every linked solver value must be read by a cash year.')
    first_end = max(blocks[0])
    later = [sorted(blocks[year]) for year in range(1, max(blocks) + 1)]
    next_start = first_end + 1
    stride = len(later[0]) if later else 0
    expected = [list(range(next_start + index * stride, next_start + (index + 1) * stride))
                for index in range(len(later))]
    if sorted(blocks[0]) != list(range(2, first_end + 1)) or later != expected:
        raise ValueError('The linked solver values must form one opening block and equal later blocks.')
    return SourceBank(first_end, next_start, stride)

