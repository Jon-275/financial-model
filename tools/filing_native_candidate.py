"""Read-only pairing check for a disposable workbook and its v3 test runner."""

from math import isfinite
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from lxml.etree import XMLSyntaxError
from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter, range_boundaries
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from filing_profile import HOUSEHOLD_LABEL, PROFILE_LABEL, PROFILE_ROW
from filing_risk_identity import (
    FILING_NATIVE_SCHEMA, FILING_SELECTOR_FORMULAS, WORKBOOK_FILING_SCHEMA,
    WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL, WORKBOOK_FILING_SCHEMA_LABEL_CELL,
)
from irmaa_history import FILING_STATUSES, HISTORY, HISTORY_CHECK_ROW, HISTORY_LABEL, selector_formula, workbook_status_formula
import native_capture
import native_funding_paths
from native_results import ENGINE, VALID_CAPTURE_COUNT_FORMULA, _status, write_rank_formulas
from native_risk import filing_inspection_formula
from state_policy import (
    CALIFORNIA_POLICY, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_ROW,
    WORKBOOK_STATE_POLICY_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_TABLE_LABELS,
)


CANDIDATE_GATE_FORMULA = '=IF(AL6="OK",AL4,AL6)'
INSPECTION_HISTORY_FORMULA = workbook_status_formula(end_age='$F$3', prefix='Inputs!')
BATCH_HISTORY_FORMULA = workbook_status_formula(end_age='MAX(Inputs!$B$53,105)', prefix='Inputs!')
CAPTURE_VALID_FORMULA = (
    '=IF(Trial_Inputs!$B$70>1,--AND(Market_Paths!$J$3="OK",'
    'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$130,"OK")=Trial_Inputs!$B$70,'
    'COUNTIF(Trial_Healthcare!$T$6:$T$130,"Missing*")+COUNTIF(Trial_Healthcare!$T$6:$T$130,"Confirm*")=0),0)'
)


def _require_literal(sheet: ReadOnlyWorksheet, address: str, expected: str) -> None:
    """Require exact literal workbook metadata."""
    cell = sheet[address]
    if cell.data_type == 'f' or cell.value != expected:
        raise ValueError(f'{sheet.title}!{address} has a missing or incompatible literal.')


def _require_formula(sheet: ReadOnlyWorksheet, address: str, expected: str) -> None:
    """Require the exact authored formula in a source workbook."""
    cell = sheet[address]
    if cell.data_type != 'f' or cell.value != expected:
        raise ValueError(f'{sheet.title}!{address} does not match the candidate formula.')


def _require_formula_block(sheet: ReadOnlyWorksheet, area: str, expected: dict[str, str]) -> None:
    """Check a connected formula block with a single pass over the sheet XML."""
    first_col, first_row, last_col, last_row = range_boundaries(area)
    cols = tuple(get_column_letter(col) for col in range(first_col, last_col + 1))
    rows = sheet.iter_rows(min_row=first_row, max_row=last_row, min_col=first_col, max_col=last_col)
    missing = expected.copy()
    for row, cells in enumerate(rows, first_row):
        for col, cell in zip(cols, cells, strict=True):
            address = f'{col}{row}'
            formula = missing.pop(address, None)
            if formula is not None and (cell.data_type != 'f' or cell.value != formula):
                raise ValueError(f'{sheet.title}!{address} does not match the candidate formula.')
    if missing:
        raise ValueError(f'{sheet.title}!{next(iter(missing))} is missing its candidate formula.')


def _require_context_graph(market: ReadOnlyWorksheet, tables: ReadOnlyWorksheet) -> None:
    """Verify every input, typed value, chunk, and the final joined assumption formula."""
    rows = tables.iter_rows(min_row=1, max_row=native_capture.TAX_TABLE_LAST_ROW, max_col=8, values_only=True)
    tax = {f'{col}{row}': value for row, values in enumerate(rows, 1)
           for col, value in zip('ABCDEFGH', values, strict=True)}
    authored: dict[str, str] = {}
    count = native_capture.write_context(lambda address, value, _: authored.update({address: value}), tax.get,
                                         with_state_policy=True, with_filing_identity=True)
    formulas = {address: value for address, value in authored.items() if value.startswith('=')}
    _require_formula_block(market, f'BB3:BD{count + 4}', formulas)


def _calendar_year(value: object) -> bool:
    """Check whether a raw workbook value is a literal four-digit year."""
    return isinstance(value, (int, float)) and 1900 <= value <= 9999 and value == int(value)


def _validate_active_inputs(inputs: ReadOnlyWorksheet) -> None:
    """Check raw selected facts, leaving history applicability to live Excel."""
    selected = inputs['B4'].value
    if type(selected) not in (int, float) or selected not in (1, 2, 3):
        raise ValueError('Inputs!B4 must be a literal scenario number from 1 to 3.')
    column = 'DEF'[int(selected) - 1]
    if not _calendar_year(inputs['B130'].value):
        raise ValueError('Inputs!B130 must be a literal opening year.')
    _require_literal(inputs, f'A{WORKBOOK_JURISDICTION_ROW}', WORKBOOK_JURISDICTION_LABEL)
    _require_literal(inputs, f'{column}{WORKBOOK_JURISDICTION_ROW}', CALIFORNIA_POLICY.jurisdiction)
    _require_literal(inputs, f'A{PROFILE_ROW}', PROFILE_LABEL)
    _require_literal(inputs, f'A{HISTORY_CHECK_ROW}', HISTORY_LABEL)
    state_selector = selector_formula(WORKBOOK_JURISDICTION_ROW)[1:]
    _require_formula(inputs, f'B{WORKBOOK_JURISDICTION_ROW}', f'=IFERROR({state_selector},"")')
    for entry in HISTORY:
        row = entry.magi
        _require_formula(inputs, f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)')
    for row, formula in FILING_SELECTOR_FORMULAS:
        _require_formula(inputs, f'B{row}', formula)
    if inputs[f'{column}{PROFILE_ROW}'].value not in ('Joint', 'Single'):
        raise ValueError(f'Inputs!{column}{PROFILE_ROW} must be a literal Joint or Single profile.')

    for entry in HISTORY:
        status, year, magi = (f'{column}{row}' for row in (entry.status, entry.year, entry.magi))
        if inputs[status].value not in (None, '', *FILING_STATUSES):
            raise ValueError(f'Inputs!{status} must be a literal MFJ or Single status, or blank.')
        year_value = inputs[year].value
        if year_value not in (None, '') and not _calendar_year(year_value):
            raise ValueError(f'Inputs!{year} must be a literal return year, or blank.')
        income = inputs[magi].value
        if income not in (None, '') and (type(income) not in (int, float)
                                        or not isfinite(income) or (income < 0 and income != -1)):
            raise ValueError(f'Inputs!{magi} must be literal nonnegative Medicare income, −1, or blank.')


def _require_empty_capture(sheet: ReadOnlyWorksheet, first: int, last: int, signature_column: int) -> None:
    """Check every stored ID, payload and signature cell in the output band."""
    for row, values in enumerate(sheet.iter_rows(min_row=first, max_row=last, min_col=1,
                                                  max_col=signature_column, values_only=True), first):
        for column, value in enumerate(values, 1):
            if value not in (None, ''):
                address = f'{get_column_letter(column)}{row}'
                raise ValueError(f'{sheet.title}!{address} already contains captured data.')


def verify_filing_candidate(path: Path | str) -> None:
    """Require the fresh executable v3 layout in either a raw .xlsx or packaged .xlsm.

    Inspect source formulas and literals only. The macro owns recalculation,
    validation of effective values, and admission of the entire batch.
    """
    try:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, OSError, ParseError, ValueError, XMLSyntaxError):
        raise ValueError('Could not read the required v3 candidate workbook.') from None
    try:
        required = ('Inputs', 'Projection', 'Tax_Tables', 'Risk_Data', 'Market_Paths',
                    native_capture.SHEET, native_funding_paths.DATA_SHEET)
        for name in required:
            if name not in book.sheetnames:
                raise ValueError(f'The candidate requires the {name} sheet.')
        inputs, projection, tables, results, market, trials, funding = (book[name] for name in required)
        _require_literal(results, 'Z2', FILING_NATIVE_SCHEMA)
        _require_literal(results, 'Z4', ENGINE)
        for address, value in (
            *WORKBOOK_STATE_POLICY_TABLE_LABELS,
            (WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SCHEMA),
            (WORKBOOK_CA_POLICY_VERSION_CELL, CALIFORNIA_POLICY.version),
            (WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_LABEL),
            (WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA),
        ):
            _require_literal(tables, address, value)
        _require_literal(projection, 'CH4', HOUSEHOLD_LABEL)
        _validate_active_inputs(inputs)

        _require_formula(market, 'AL3', CANDIDATE_GATE_FORMULA)
        _require_formula(market, 'AL4', filing_inspection_formula(with_state_policy=True, with_irmaa_history=True))
        _require_formula(market, 'AL5', INSPECTION_HISTORY_FORMULA)
        _require_formula(market, 'AL6', BATCH_HISTORY_FORMULA)
        _require_context_graph(market, tables)
        _status(lambda address, value, _: _require_formula(results, address, value))
        _require_formula(results, 'AB3', VALID_CAPTURE_COUNT_FORMULA)
        selector = trials['B3'].value
        if type(selector) not in (int, float) or selector != 0:
            raise ValueError('Risk_Trials!B3 must be a literal zero for the fresh candidate.')
        _require_formula(trials, 'C7', CAPTURE_VALID_FORMULA)
        ranks: dict[str, str] = {}
        write_rank_formulas(lambda address, value, _: ranks.update({address: value}))
        rank_formulas = {address: value for address, value in ranks.items() if value.startswith('=')}
        first_rank, last_rank = native_capture.FIRST, native_capture.FIRST + native_capture.CAPACITY - 1
        _require_formula_block(trials, f'{native_capture.RANK}{first_rank}:{native_capture.FAILURE_RANK}{last_rank}',
                               rank_formulas)
        for address in ('Z6', 'Z7', 'Z8'):
            if results[address].value not in (None, ''):
                raise ValueError(f'Risk_Data!{address} already contains captured metadata.')
        _require_empty_capture(trials, native_capture.FIRST, native_capture.LAST, native_capture.SIGNATURE_COLUMN)
        _require_empty_capture(funding, native_funding_paths.FIRST_ROW, native_funding_paths.LAST_ROW,
                               native_funding_paths.SIGNATURE_COLUMN)
    finally:
        book.close()
