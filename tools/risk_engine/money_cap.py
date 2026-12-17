"""Refuse a money input above one trillion dollars, or one that is not a number, with one named status.

Owner ruling of 2026-12-16 (round 3, item 2): both engines refuse any money input above
``MONEY_CAP`` with the one status ``InputAboveCap``. A value ``x`` is admitted only when
``abs(x) <= MONEY_CAP``, and every value that is not admitted is refused, so a NaN, which
compares false with every number, is refused by the same test. Exactly ``MONEY_CAP`` is
admitted.

The cap bounds inputs only: amounts the engine grows from them are not checked here. A
refusal changes no output of an admitted plan, so a plan is either refused before any
year is priced or runs exactly as before.

A one-time expense is checked cell by cell, ``Inputs!C75:C82``. The constructors hold the
amounts added up by year, so they check each yearly total against ``EXPENSE_TOTAL_CAP``, the
most the eight cells can add to; a total the reader admitted is never refused there.

``FIELDS`` classifies every field of the two input shapes, ``PlanInputs`` and ``Scenario``,
as money or not, with the reason. ``check_fields`` checks the money fields of one of them;
``tests/test_risk_input_cap.py`` reads the fields from the type annotations and fails when
one is not classified here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any, Protocol, TypeGuard

MONEY_CAP = 1e12
STATUS = 'InputAboveCap'
# Counted by every check, so that a population run can say how many values passed and how many were refused.
SEEN: Counter[str] = Counter()

# The ``Inputs`` rows a person types a dollar amount into, for the selected scenario: the rows
# shown in dollars, the healthcare premiums and costs, the Marketplace benchmarks, the two
# dated Medicare incomes and the two loss carryforwards. Every other scenario row is an age,
# a year, a rate, a share or a choice.
MONEY_ROWS = (12, 25, 26, 27, 30, 31, 32, 33, 34, 35, 36, 37, 38, 42, 43, 44, 46, 47, 49, 51, 52, 59, 62,
              *range(106, 116), 118, 119, 120, 122, 123, 127, 128)
# The one-time expense amounts, ``Inputs!C75:C82``.
EXPENSE_ROWS = range(75, 83)
# The most the expense cells of one year can add to.
EXPENSE_TOTAL_CAP = len(EXPENSE_ROWS) * MONEY_CAP
# The survivor's Social Security: the reader stores the share in ``D55`` times the benefit in row 44,
# a dollar amount, so the constructors check it; the cell itself holds a share and is not read here.
SURVIVOR_BENEFIT_ROW = 55


class InputAboveCap(ValueError):
    """A money input above the cap, or one that is not a number. The text names the field, the value and the cap."""

    def __init__(self, field: str, value: object, limit: float = MONEY_CAP,
                 subject: str = 'A money input') -> None:
        """Name the refused field, its value and the bound it broke."""
        self.field, self.value = field, value
        super().__init__(f'{STATUS}: {field} is {_shown(value)}. {subject} must be a number from '
                         f'-{limit:,.0f} to {limit:,.0f} dollars.')


@dataclass(frozen=True, slots=True)
class Money:
    """A field that holds money: every number in it, or only the given ``Inputs`` rows of a mapping.

    ``limit`` and ``subject`` replace the cap and its wording for a field that holds totals.
    """

    rows: tuple[int, ...] | None = None
    limit: float = MONEY_CAP
    subject: str = 'A money input'


@dataclass(frozen=True, slots=True)
class NotMoney:
    """A field that holds no money input, and why."""

    reason: str


_LAW = NotMoney('published law amounts and rates, not a household entry; an unused state floor is 1E+15 by design')
_CALCULATED = NotMoney('cells the workbook calculated, not entries; the bound on grown amounts is K-4 invariant I5')
_RATES = NotMoney('rates, volatilities and correlations')
_TEXT = NotMoney('text, a flag or a policy record')
_ROWS = Money((*MONEY_ROWS, SURVIVOR_BENEFIT_ROW))
_EXPENSES = Money(limit=EXPENSE_TOTAL_CAP, subject="A year's one-time expenses")
FIELDS: dict[str, dict[str, Money | NotMoney]] = {
    'PlanInputs': {
        'values': _ROWS, 'one_offs': _EXPENSES, 'allocation': _RATES, 'law': _LAW,
        'risk': NotMoney('market settings: counts, a seed, rates and ages'), 'state_policy': _TEXT,
        'conventions': _TEXT, 'digest': _TEXT,
    },
    'Scenario': {
        'selected': NotMoney('the scenario number'), 'inputs': _ROWS, 'tax': _LAW, 'allocation': _RATES,
        'sequence': NotMoney('stress years and guardrail shares'), 'stress_returns': _RATES,
        'return_basis': NotMoney('a return convention code'), 'opening_projection': _CALCULATED,
        'opening_cash': _CALCULATED, 'opening_health': _CALCULATED, 'opening_roth': _CALCULATED, 'years': _CALCULATED,
        'digest': _TEXT, 'workbook_sha256': _TEXT, 'retained_investment_basis': _TEXT, 'state_policy': _TEXT,
        'state_pilot': _TEXT, 'state_filing': _TEXT, 'brokerage_ownership': Money(), 'missouri_at_par': Money(),
        'one_offs': _EXPENSES, 'real_wage_growth': _TEXT, 'benefit_floor': _TEXT,
    },
}


def _shown(value: object) -> str:
    """Write a refused value with thousands separators; NaN and infinity as Python writes them."""
    try:
        return f'{value:,}'
    except (TypeError, ValueError):
        return repr(value)


class Rows(Protocol):
    """A worksheet view that walks its rows, as openpyxl's read-only sheets and the ordered view do."""

    def iter_rows(self, *, min_row: int, max_row: int, max_col: int) -> Iterator[tuple[Any, ...]]:
        """Walk rows from ``min_row`` to ``max_row``, each ``max_col`` cells wide."""


def is_number(value: object) -> TypeGuard[int | float | Decimal | Fraction]:
    """Say whether a value is a number the cap applies to: not a truth value, text or a blank."""
    return isinstance(value, (int, float, Decimal, Fraction)) and not isinstance(value, bool)


def check_money(field: str, value: object, sort: Money = Money()) -> None:
    """Refuse a number above the cap in size, or a NaN, as ``InputAboveCap``; anything that is not a number passes."""
    if not is_number(value):
        return
    SEEN['checked'] += 1
    if isinstance(value, Decimal):
        admitted = not value.is_nan() and abs(value) <= Decimal(int(sort.limit))
    else:
        admitted = abs(value) <= sort.limit
    if not admitted:
        SEEN['refused'] += 1
        raise InputAboveCap(field, value, sort.limit, sort.subject)


def check_cell(field: str, cell: object) -> None:
    """Check an entered cell of a workbook's formula view; a formula or an error cell holds no entry."""
    if getattr(cell, 'data_type', None) not in ('e', 'f'):
        check_money(field, getattr(cell, 'value', None))


def _walk(field: str, value: object, sort: Money, top: bool = True) -> None:
    """Check every number held in a value: a mapping's chosen keys, a sequence's items, a record's fields."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not top or sort.rows is None or key in sort.rows:
                _walk(f'{field}[{key!r}]', item, sort, False)
    elif isinstance(value, (tuple, list)):
        for position, item in enumerate(value):
            _walk(f'{field}[{position}]', item, sort, False)
    elif is_dataclass(value) and not isinstance(value, type):
        for part in fields(value):
            _walk(f'{field}.{part.name}', getattr(value, part.name), sort, False)
    else:
        check_money(field, value, sort)


def check_fields(record: object) -> None:
    """Check every money field of a ``PlanInputs`` or ``Scenario``, as ``FIELDS`` classifies them."""
    kind = type(record).__name__
    for name, sort in FIELDS[kind].items():
        if isinstance(sort, Money):
            _walk(f'{kind}.{name}', getattr(record, name), sort)


def refuse_entries_above_cap(inputs: Rows) -> None:
    """Check a workbook's money entries for the selected scenario, before anything else is read.

    ``inputs`` is the ``Inputs`` sheet of a formula view (in an ordered workbook, the view that
    puts the editor's entries at their ``Inputs`` addresses). It reads the selected column of
    ``MONEY_ROWS`` and the one-time expense amounts, and names each cell by its address. A
    scenario choice in ``B4`` other than 1, 2 or 3 is left to the reader, which refuses it.
    """
    rows = list(inputs.iter_rows(min_row=1, max_row=max(MONEY_ROWS), max_col=6))

    def cell(row: int, column: int) -> object:
        """Return a cell by row and zero-based column; a read-only sheet that ends early holds none, read as blank."""
        cells = rows[row - 1] if row <= len(rows) else ()
        return cells[column] if column < len(cells) else None

    selected = getattr(cell(4, 1), 'value', None)
    if not is_number(selected) or selected not in (1, 2, 3):
        return
    column = 'DEF'[int(selected) - 1]
    for row in MONEY_ROWS:
        check_cell(f'Inputs!{column}{row}', cell(row, int(selected) + 2))
    for row in EXPENSE_ROWS:
        check_cell(f'Inputs!C{row}', cell(row, 2))
