"""Check editable state controls before qualifying a shared workbook in Excel."""

from argparse import ArgumentParser
from collections.abc import Iterator
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree
from openpyxl.utils.cell import absolute_coordinate
from openpyxl.worksheet.cell_range import CellRange, MultiCellRange

import input_order
from six_state_release_matrix import FILINGS, STATES
from state_policy import STATE_TABLE_COLUMNS, STATE_TABLE_HEADER_ROW
from xlsx_read import Workbook, address_parts, q, sheet_parts


_PREPARED_TAB = re.compile(r'M[JS] [0-9]{3}', re.IGNORECASE)
_CHOICE_ROWS = ((136, STATES), (137, FILINGS))
_SELECTOR = input_order.ENTRIES['B4']
# The state dropdowns list the shared state table's header, one column per state (CA to MO).
_STATE_HEADER = tuple(f'{STATE_TABLE_COLUMNS[state]}{STATE_TABLE_HEADER_ROW}' for state in STATES)
_STATE_LIST = f'Tax_Tables!${_STATE_HEADER[0][0]}${STATE_TABLE_HEADER_ROW}:${_STATE_HEADER[-1][0]}${STATE_TABLE_HEADER_ROW}'
_CONTROL_CELLS = (_SELECTOR, *(input_order.ENTRIES[f'{column}{row}']
                              for column in 'DEF' for row, _ in _CHOICE_ROWS))


def blank_safe(ref: str) -> str:
    """Keep the distinction between a missing entry and numeric zero."""
    return f'IF(ISBLANK({ref}),"",{ref})'


def _control_findings(archive: ZipFile, editor: etree._Element) -> Iterator[str]:
    """Check that users can see and edit each of the actual controls."""
    hidden_rows = {int(row.get('r')) for row in editor.iter(q('row')) if row.get('hidden') in ('true', '1')}
    hidden_columns = [(int(col.get('min')), int(col.get('max'))) for col in editor.iter(q('col'))
                      if col.get('hidden') in ('true', '1')]
    merged = [CellRange(merge.get('ref')) for merge in editor.iter(q('mergeCell'))]
    protection = editor.find(q('sheetProtection'))
    editable = set(_CONTROL_CELLS)
    if protection is not None and protection.get('sheet') in ('true', '1'):
        formats = etree.fromstring(archive.read('xl/styles.xml')).find(q('cellXfs'))
        if formats is None:
            raise ValueError('Plan Inputs is missing its cell formats.')
        unlocked = {str(index) for index, style in enumerate(formats)
                    if style.get('applyProtection') in ('true', '1')
                    and (entry := style.find(q('protection'))) is not None
                    and entry.get('locked') in ('false', '0')}
        editable = ({cell.get('r') for cell in editor.iter(q('c')) if cell.get('s', '0') in unlocked}
                    if protection.get('selectUnlockedCells') not in ('true', '1') else set())
    for address in _CONTROL_CELLS:
        row, column = address_parts(address)
        if (row in hidden_rows or any(first <= column <= last for first, last in hidden_columns)
                or any(address in area and (row, column) != (area.min_row, area.min_col) for area in merged)):
            yield f'Plan Inputs!{address} must be visible and available as a separate control.'
        if address not in editable:
            yield f'Plan Inputs!{address} must be editable on the protected sheet.'


def _offers(rule: etree._Element, row: int, wanted: tuple[str, ...]) -> bool:
    """Accept the state table's header for states and the typed filing list for filings."""
    if rule.get('type') != 'list' or rule.get('showDropDown') in ('true', '1'):
        return False
    source = rule.findtext(q('formula1'), '')
    if row == 136:
        return source == _STATE_LIST
    choices = source[1:-1].split(',') if source.startswith('"') and source.endswith('"') else []
    return len(choices) == len(wanted) and set(choices) == set(wanted)


def _state_table_findings(book: Workbook) -> Iterator[str]:
    """Require the state table's header to name exactly the six states, in order, as literals."""
    tables = book['Tax_Tables']
    for address, state in zip(_STATE_HEADER, STATES, strict=True):
        cell = tables[address]
        if cell.formula is not None or cell.value != state:
            yield f'Tax_Tables!{address} must hold {state} for the state dropdowns.'


def _dropdown_findings(archive: ZipFile, part: str) -> Iterator[str]:
    """Require the same state and filing lists in all three physical slots."""
    editor = etree.fromstring(archive.read(part))
    rules = [(MultiCellRange(rule.get('sqref')), rule) for rule in editor.iter(q('dataValidation'))]
    yield from _control_findings(archive, editor)
    selector = [rule for cells, rule in rules if _SELECTOR in cells]
    if len(selector) != 1 or not (selector[0].get('type') == 'whole'
                                  and selector[0].get('operator', 'between') == 'between'
                                  and selector[0].findtext(q('formula1')) == '1'
                                  and selector[0].findtext(q('formula2')) == '3'):
        yield f'Plan Inputs!{_SELECTOR} must accept scenarios 1, 2 and 3.'
    for column in 'DEF':
        for row, wanted in _CHOICE_ROWS:
            address = input_order.ENTRIES[f'{column}{row}']
            candidates = [rule for cells, rule in rules if address in cells]
            if len(candidates) == 1 and _offers(candidates[0], row, wanted):
                continue
            yield f'Plan Inputs!{address} must offer all choices: {", ".join(wanted)}.'


def _route_findings(book: Workbook) -> Iterator[str]:
    """Trace edits into the one active selection the annual and trial paths use."""
    inputs = {logical: blank_safe(f"'Plan Inputs'!{absolute_coordinate(input_order.ENTRIES[logical])}")
              for logical in ('B4', *(f'{column}{row}' for column in 'DEF' for row in (136, 137)))}
    active_state = blank_safe('INDEX($D$136:$F$136,1,$B$4)')
    inputs.update(B136=f'IFERROR({active_state},"")', B137='INDEX($D$137:$F$137,1,$B$4)')
    trial = {address: blank_safe(f'Inputs!{address}') for address in ('B4', 'B136', 'B137')}
    for sheet, expected in (('Inputs', inputs), ('Trial_Inputs', trial)):
        cells = book[sheet]
        for address, formula in expected.items():
            if cells[address].formula != formula:
                yield f'{sheet}!{address} must read the shared active scenario.'


def verify_layout(path: Path) -> None:
    """Reject fixed Missouri slots, legacy sheet banks and divergent input relays."""
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        required = {'Plan Inputs', 'Inputs', 'Trial_Inputs', 'Tax_Tables'}
        if missing := required - parts.keys():
            raise ValueError(f'Missing shared editor sheets: {", ".join(sorted(missing))}.')
        findings = list(_dropdown_findings(archive, parts['Plan Inputs']))
        layout = etree.fromstring(archive.read('xl/workbook.xml'))
        editor = next(node for node in layout.iter(q('sheet')) if node.get('name') == 'Plan Inputs')
        if editor.get('state', 'visible') != 'visible':
            findings.append('Plan Inputs must be visible.')
        count = sum(bool(_PREPARED_TAB.fullmatch(name)) for name in parts)
        if count:
            findings.append(f'Workbook contains a prepared Missouri worksheet bank ({count} tabs).')
    with Workbook(path) as book:
        findings.extend(_state_table_findings(book))
        findings.extend(_route_findings(book))
    if findings:
        raise ValueError('\n'.join(findings))


def main() -> None:
    """Verify a workbook's editor and route links without changing the file."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    try:
        verify_layout(args.candidate)
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    print('All three scenarios offer the same state and filing choices and share the input relays.')


if __name__ == '__main__':
    main()
