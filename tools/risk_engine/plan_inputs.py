"""Entered inputs and law literals of one plan, read without any calculated cell.

The loader opens a workbook's formula view once. It reads what a person entered and the law
tables' literal numbers, and never a calculated value, so a workbook that was never
recalculated loads the same as a recalculated one. It reads the layout of the v1.7.0 release
(the ordered or plain native workbook with the state table and the household profile); an
older layout is refused, and the scenario reader keeps handling it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import input_order
import irmaa_history
import state_catalog
import state_filing
from filing_profile import PROFILE_ROW, SINGLE_DORMANT_INPUTS
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from state_policy import CALIFORNIA_POLICIES, StatePolicy

from . import scenario as reader
from .money_cap import InputAboveCap, check_fields, refuse_entries_above_cap
from .scenario import Allocation, Cell, ScenarioError

RISK_RUN_ROWS = range(29, 37)  # pairs, seed, volatility, inflation variation and its four settings


@dataclass(frozen=True, slots=True)
class RiskSettings:
    """Market-test settings entered on ``Risk_Settings``: all literals, none calculated."""

    stress_years: int
    guardrail: tuple[float, float, float]
    return_basis: int
    stress_returns: tuple[float, ...]
    pairs: int
    seed: int
    volatility: float
    vary_inflation: bool
    inflation_sd: float
    persistence: float
    inflation_lower: float
    inflation_upper: float


@dataclass(frozen=True, slots=True)
class Conventions:
    """Workbook conventions the v1.7.0 loader read from labels and headers."""

    real_wage_growth: bool
    benefit_floor: bool
    retained_basis: bool


@dataclass(frozen=True, slots=True)
class PlanInputs:
    """Everything a plan is computed from: entered values and law literals only.

    ``values`` maps a v1.7.0 ``Inputs`` row to the literal of the selected scenario. ``law``
    maps a ``Tax_Tables`` address to its literal; a formula cell never appears in it.
    """

    values: Mapping[int, Cell]
    one_offs: Mapping[int, float]
    allocation: Allocation
    law: Mapping[str, Cell]
    risk: RiskSettings
    state_policy: StatePolicy
    conventions: Conventions
    digest: str

    def __post_init__(self) -> None:
        """Refuse a money input above the cap, or a NaN, for a caller that builds the inputs directly."""
        check_fields(self)


class _Entry:
    """A cell whose entered value replaces the file's own."""

    __slots__ = ('value', 'data_type')

    def __init__(self, value: Cell) -> None:
        """Hold the entered value as a literal cell."""
        self.value = value
        self.data_type = 's' if isinstance(value, str) else 'n'


class _Sheet:
    """A worksheet's formula view with some cells replaced by entered values."""

    def __init__(self, sheet: Any, entries: Mapping[str, Cell]) -> None:
        """Wrap a read-only worksheet."""
        self.sheet, self.title = sheet, sheet.title
        self.entries = {address: _Entry(value) for address, value in entries.items()}

    def __getitem__(self, address: str) -> Any:
        """Return the entered cell at an address, or the file's."""
        return self.entries.get(address) or self.sheet[address]

    def iter_rows(self, *, min_row: int, max_row: int, max_col: int) -> Iterator[tuple[Any, ...]]:
        """Walk rows of the file with the entered cells in place."""
        rows = self.sheet.iter_rows(min_row=min_row, max_row=max_row, max_col=max_col)
        for row, cells in enumerate(rows, min_row):
            yield tuple(self.entries.get(f'{get_column_letter(column)}{row}', cell)
                        for column, cell in enumerate(cells, 1))


class _Book:
    """A workbook's formula view with entered values laid over it."""

    def __init__(self, book: Any, overrides: Mapping[str, Mapping[str, Cell]]) -> None:
        """Wrap a workbook; every sheet named in the overrides must exist."""
        self.sheetnames = book.sheetnames
        for name in overrides:
            if name not in self.sheetnames:
                raise ScenarioError(f'{name}: the workbook has no such sheet to enter values on.')
        self.sheets = {name: _Sheet(book[name], cells) for name, cells in overrides.items()}
        self.book = book

    def __getitem__(self, name: str) -> Any:
        """Return a sheet, with its entered values when it has any."""
        return self.sheets.get(name) or self.book[name]


def _history(sheet: Any, values: dict[int, Cell], column: str, end_age: int) -> None:
    """Read the two dated Medicare returns a plan to ``end_age`` uses; refuse an incomplete one."""
    for entry in irmaa_history.HISTORY:
        rows = (entry.magi, entry.status, entry.year)
        values.update({entry.magi: -1, entry.status: None, entry.year: None})
        coverage = irmaa_history.covered_beneficiaries(values, entry.year_offset + 2, end_age=end_age)
        if not any(coverage):
            continue
        places = tuple(f'Inputs!{column}{row}' for row in rows)
        magi, status, filed = (reader._cell(sheet[f'{column}{row}'], place) for row, place in zip(rows, places, strict=True))
        year = int(reader._number(values[130], 'Inputs!B130')) + entry.year_offset
        reason = irmaa_history.record_error(magi, status, filed, year, sum(coverage))
        if reason:
            index = ('magi', 'status', 'year').index('status' if reason == 'joint' else reason)
            reader._invalid(places[index], irmaa_history.error_message(entry, reason))
        values.update(zip(rows, (magi, status, filed), strict=True))


def _entered(book: Any, *, california_loss_applies: bool) -> dict[int, Cell]:
    """Read the selected scenario's entered values by ``Inputs`` row, as the v1.7.0 loader kept them."""
    sheet = book['Inputs']
    source = list(sheet.iter_rows(min_row=4, max_row=129, max_col=6))
    selected = reader._integer(reader._cell(source[0][1], 'Inputs!B4'), 'Inputs!B4', 1, 3)
    column = get_column_letter(selected + 3)

    def entry(row: int) -> Cell:
        """Return the selected scenario's literal on a row."""
        return reader._cell(source[row - 4][selected + 2], f'Inputs!{column}{row}')

    profile = reader._cell(sheet[f'{column}{PROFILE_ROW}'], f'Inputs!{column}{PROFILE_ROW}')
    if sheet['B133'].data_type != 'f' or not reader._has_irmaa_history(sheet, profile if isinstance(profile, str) else None):
        reader._invalid('Inputs!B133', 'plan inputs need the opening year and the dated Medicare returns')
    detailed = reader._integer(entry(101), 'Inputs!B101', 0, 1)
    values: dict[int, Cell] = {4: selected, PROFILE_ROW: profile}
    opening_age, retirement_age, last_age = (
        reader._integer(entry(row), f'Inputs!{column}{row}', 0, 125) for row in (8, 10, 53))
    unused = {12, 36} if last_age <= opening_age or retirement_age <= opening_age + 1 else set()
    if last_age < max(retirement_age, opening_age + 1):
        unused.add(37)
    for row in reader.SCENARIO_INPUT_ROWS:
        place = f'Inputs!{column}{row}'
        if row in (122, 123):
            continue
        if profile == 'Single' and row in SINGLE_DORMANT_INPUTS:
            values[row] = SINGLE_DORMANT_INPUTS[row]
            continue
        if row == 128 and not california_loss_applies:
            values[row] = 0
            continue
        value = entry(row)
        if row == 7:
            if not isinstance(value, str) or not value.strip():
                reader._invalid(place, 'expected a scenario name')
        elif value is None and (row in unused or not detailed and 102 <= row <= 124
                                or row == input_order.SPOUSE_MARKETPLACE_START_ROW):
            # An unused blank reads as zero through the workbook's selector.
            value = 0
        else:
            reader._number(value, place)
        if row == 55 and not isinstance(value, str) and value is not None:
            if not 0 <= value <= 1:
                reader._invalid(place, 'expected a share from zero to one')
            value *= reader._number(values[44], f'Inputs!{column}44')
        values[row] = value
    values[130] = reader._integer(reader._cell(sheet['B130'], 'Inputs!B130'), 'Inputs!B130', reader._OPENING_YEAR, 9874)
    fee = values[131] = reader._number(reader._cell(sheet['B131'], 'Inputs!B131'), 'Inputs!B131')
    entered_medical = reader._cell(sheet['B132'], 'Inputs!B132')
    values[132] = values[14] if entered_medical in (None, '') else reader._number(entered_medical, 'Inputs!B132')
    if not 0 <= fee < 1 or reader._number(values[132], 'Inputs!B132') <= -1:
        reader._invalid('Inputs!B131:B132', 'fee or healthcare inflation is outside the supported range')
    # The longest market test runs to a later age: its returns must be complete too.
    _history(sheet, dict(values), column, max(last_age, state_filing.MAX_STRESS_END_AGE))
    _history(sheet, values, column, last_age)
    reader._validate_assumptions(values | {70: last_age - opening_age + 1})
    return values


def _law(book: Any) -> dict[str, Cell]:
    """Read every literal of the tax tables; a formula cell is left out, an error cell refused."""
    tables = book['Tax_Tables']
    last = reader.TAX_TABLE_LAST_ROW if tables['A253'].value == 'DIRECT ROTH IRA CONTRIBUTIONS' else 252
    law: dict[str, Cell] = {}
    for row, cells in enumerate(tables.iter_rows(min_row=1, max_row=last, max_col=8), 1):
        for column, cell in enumerate(cells, 1):
            place = f'{get_column_letter(column)}{row}'
            if cell.data_type == 'f':
                continue
            value = reader._cell(cell, f'Tax_Tables!{place}')
            if value not in (None, ''):
                law[place] = value
    return law


def _risk(book: Any) -> RiskSettings:
    """Read the market-test settings, all entered values."""
    sequence, stress_returns, basis = reader._risk_inputs(book)
    sheet = book['Risk_Settings']
    cells = reader._grid(sheet, RISK_RUN_ROWS.start, RISK_RUN_ROWS.stop - 1, 2)
    pairs, seed, volatility, vary, deviation, persistence, lower, upper = (
        reader._number(cells[row]['B'], f'Risk_Settings!B{row}') for row in RISK_RUN_ROWS)
    return RiskSettings(
        int(sequence[5]), (sequence[6], sequence[7], sequence[8]), basis, stress_returns,
        reader._integer(pairs, 'Risk_Settings!B29', 0, 1_000_000), reader._integer(seed, 'Risk_Settings!B30', 0, 2 ** 32 - 1),
        volatility, vary != 0, deviation, persistence, lower, upper)


def read_plan_inputs(book: Any) -> PlanInputs:
    """Read plan inputs from a workbook's open formula view.

    The checks are the v1.7.0 loader's own, less every comparison with a saved cell.
    """
    if 'Risk_Data' not in book.sheetnames or 'Risk_Settings' not in book.sheetnames:
        raise ScenarioError('Plan inputs need the native workbook layout of the release.')
    if input_order.SHEET in book.sheetnames and not isinstance(book, reader.OrderedInputWorkbook):
        book = reader._ordered_workbook(book)
    # A money entry above the cap is refused before anything else is read.
    refuse_entries_above_cap(book['Inputs'])
    for sheet, cell, expected in (('Inputs', 'A129', 'Tax inputs'), ('Tax_Tables', 'A230', 'PUBLISHED TAX-YEAR AMOUNTS'),
                                  ('Projection', 'CG4', 'Social Security price index'),
                                  ('Inputs', 'A13', 'Annual wage growth')):
        if book[sheet][cell].value != expected:
            reader._invalid(f'{sheet}!{cell}', 'workbook layout is incompatible with the plan inputs reader')
    basis_header = book['Projection']['CF4'].value
    if basis_header not in ('Taxable basis added', 'Basis added to retained investments'):
        reader._invalid('Projection!CF4', 'unknown taxable basis treatment')
    catalog = book['Risk_Data']['Z2'].value == state_catalog.NATIVE_SCHEMA
    if (not reader._has_state_runtime_schema(book) or not reader.workbook_has_state_filing(book)
            or reader.workbook_has_state_catalog(book) != catalog or book['Asset_Allocation']['B99'].data_type != 'f'):
        raise ScenarioError('Plan inputs need the native workbook layout of the release.')
    _, policy = reader._state_runtime_layout(book, with_state_filing=True, with_state_catalog=catalog)
    values = _entered(book, california_loss_applies=policy in CALIFORNIA_POLICIES.values())
    one_offs = reader._one_offs(book)
    allocation = reader._allocation(book, values, reconcile_yields=False)
    law, risk = _law(book), _risk(book)
    conventions = Conventions(False, True, basis_header == 'Basis added to retained investments')
    digest = reader._digest(
        values, one_offs, {place: value for place, value in law.items() if type(value) in (int, float)}, allocation,
        {5: risk.stress_years, **dict(zip((6, 7, 8), risk.guardrail))}, risk.stress_returns, risk.return_basis,
        real_wage_growth=conventions.real_wage_growth, benefit_floor=conventions.benefit_floor,
        retained_basis=conventions.retained_basis, explicit_policy=policy, state_runtime=True, with_state_filing=True,
        california=reader._saved_california(book['Tax_Tables']), with_state_catalog=catalog)
    return PlanInputs(MappingProxyType(values), MappingProxyType(one_offs), allocation, MappingProxyType(law), risk,
                      policy, conventions, digest)


def load_plan_inputs(path: str | Path, *,
                     overrides: Mapping[str, Mapping[str, Cell]] | None = None) -> PlanInputs:
    """Read a workbook's entered inputs and law literals from its formula view.

    The file is opened once, with formulas, and no calculated value is read, so a workbook
    that was never recalculated loads the same as a recalculated one. ``overrides`` maps a
    sheet name to cell addresses and entered values that replace the file's own, in the form
    ``shared_state_baseline.Case.overrides()`` returns.
    """
    try:
        book = load_workbook(path, read_only=True, keep_links=False)
        try:
            return read_plan_inputs(_Book(book, overrides) if overrides else book)
        finally:
            book.close()
    except (ScenarioError, InputAboveCap):
        raise
    except (BadZipFile, InvalidFileException, OSError, KeyError, ParseError, ValueError, OverflowError):
        raise ScenarioError('Could not read the plan inputs of this workbook.') from None
