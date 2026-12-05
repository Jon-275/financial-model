"""Check editable state controls before qualifying a shared workbook in Excel."""

from argparse import ArgumentParser
from collections.abc import Iterator
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree
from openpyxl.utils.cell import absolute_coordinate
from openpyxl.worksheet.cell_range import MultiCellRange

import input_order
from six_state_release_matrix import FILINGS, STATES
from six_state_workbook_acceptance import blank_safe
from xlsx_read import Workbook, q, sheet_parts


_PREPARED_TAB = re.compile(r'M[JS] [0-9]{3}', re.IGNORECASE)


def _dropdown_findings(archive: ZipFile, part: str) -> Iterator[str]:
    """Require the same state and filing lists in all three physical slots."""
    editor = etree.fromstring(archive.read(part))
    rules = [(MultiCellRange(rule.get('sqref')), rule) for rule in editor.iter(q('dataValidation'))]
    for column in 'DEF':
        for row, wanted in ((136, STATES), (137, FILINGS)):
            address = input_order.ENTRIES[f'{column}{row}']
            candidates = [rule for cells, rule in rules if address in cells]
            if len(candidates) == 1:
                rule = candidates[0]
                literal = rule.findtext(q('formula1'), '')
                choices = literal[1:-1].split(',') if literal.startswith('"') and literal.endswith('"') else []
                if (rule.get('type') == 'list' and rule.get('showDropDown') not in ('true', '1')
                        and len(choices) == len(wanted) and set(choices) == set(wanted)):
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
        required = {'Plan Inputs', 'Inputs', 'Trial_Inputs'}
        if missing := required - parts.keys():
            raise ValueError(f'Missing shared editor sheets: {", ".join(sorted(missing))}.')
        findings = list(_dropdown_findings(archive, parts['Plan Inputs']))
        count = sum(bool(_PREPARED_TAB.fullmatch(name)) for name in parts)
        if count:
            findings.append(f'Workbook contains a prepared Missouri worksheet bank ({count} tabs).')
    with Workbook(path) as book:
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
