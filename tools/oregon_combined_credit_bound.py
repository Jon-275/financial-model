"""Bind the audited annual cash ledger to a verified ordered workbook copy."""

from argparse import ArgumentParser
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.utils.cell import absolute_coordinate
from openpyxl.workbook.workbook import Workbook

import input_order
import oregon_combined_credit_path as path
import oregon_combined_credit_quote as quote
import oregon_combined_credit_search as search
import oregon_combined_credit_settlement as settlement
import oregon_combined_ordered_intake as intake
import oregon_state_details as details
from risk_engine.scenario import ASSET_ROWS, asset_profile_start
from state_catalog import ORDERED_COMBINED_CREDIT_BOUND_SCHEMA as SCHEMA
from workbook_recalc import clear_formula_results


SHEET = 'Oregon Credit Inputs'
STALE = 'Refresh Oregon credit inputs'
_PLAN_ROWS = (*intake._ZERO_ROWS, 8, 9, 10, 14, 16, 25, 26, 37, 48, 51, 52, 53, 54,
              86, 87, 88, 97, *range(101, 108), *range(112, 116), 118, 119, 120, 136, 137)
_QUOTE_ROWS = (17, 21, 22, *range(26, 31))
_MAPPED = {
    quote.SHEET: tuple(f'B{row}' for row in (*_QUOTE_ROWS, 16, 18, 19, 20)),
    path.QUOTE: tuple(f'B{row}' for row in _QUOTE_ROWS),
    search.SHEET: tuple(f'B{row}' for row in range(14, 22)),
    path.SEARCH: ('B14', 'B15', 'B18', 'B19'),
}
_ASSETS = 'Asset_Allocation'
_FIRST_ROW = 6
_SELECTOR = "'Plan Inputs'!$B$4"
_Value = int | float | str | None


@dataclass(frozen=True, slots=True)
class _Field:
    """Describe a raw cell or an editable column in the selected scenario."""

    sheet: str
    address: str
    selected: bool = False

    def source(self, book: Workbook, column: str) -> _Value:
        """Read the physical literal without evaluating any saved formula."""
        address = column + self.address[1:] if self.selected else self.address
        return book[self.sheet][address].value

    def ref(self) -> str:
        """Address the same physical field at recalculation time."""
        sheet = "'" + self.sheet.replace("'", "''") + "'!"
        if self.selected:
            row = self.address[1:]
            return f'INDEX({sheet}$D${row}:$F${row},1,{_SELECTOR})'
        return sheet + absolute_coordinate(self.address)


_EDITOR_FIELDS = (
    *(_Field(input_order.SHEET, input_order.ENTRIES[f'B{row}']) for row in (130, 131, 132)),
    *(_Field(input_order.SHEET, input_order.ENTRIES[f'D{row}'], True) for row in sorted(_PLAN_ROWS)),
    *(_Field(input_order.SHEET, input_order.ENTRIES[f'{column}{row}'])
      for row in range(75, 83) for column in 'ABC'),
    *(_Field(details.SHEET, f'{column}{entry.visible}')
      for entry in (*details.ENTRIES, *details.IRA_CREDIT_ENTRIES) for column in 'ABC'),
    *(_Field(details.SHEET, f'D{entry.visible}', True) for entry in (*details.ENTRIES, *details.IRA_CREDIT_ENTRIES)),
    *(_Field(details.SHEET, address) for address in ('G17', 'H1')),
    *(_Field(_ASSETS, f'{column}{row}') for column in 'BDE' for row in ASSET_ROWS),
    *(_Field(_ASSETS, f'{column}{row}') for profile in (1, 2, 3) for column in 'BC'
      for row in range(asset_profile_start(profile), asset_profile_start(profile) + len(ASSET_ROWS))),
    *(_Field('Tax_Tables', f'{column}{row}') for column, rows in (
        ('B', (*range(6, 13), 82, 83, 84, *range(144, 151), 215, 219, *range(231, 240))),
        ('E', (*range(6, 13), *range(144, 151))), ('A', (214, 215)), ('C', (215,)),
        *((column, range(221, 227)) for column in 'ABCD'),
    ) for row in rows),
)
_RESULT_FIELDS = tuple(_Field(sheet, address) for sheet, addresses in _MAPPED.items() for address in addresses)


def _tag(value: _Value) -> str:
    """Retain literal type, including the distinction between zero and blank."""
    if value in (None, ''):
        return 'blank'
    if type(value) in (float, int) and isfinite(value):
        return 'number'
    if isinstance(value, str) and not value.startswith('='):
        return 'text'
    raise ValueError('Use only the reviewed literal Oregon assumption fields.')


def _comparison(row: int, ref: str) -> str:
    """Match both value and type, using direct worksheet references."""
    blank = f'OR(ISBLANK({ref}),AND(ISTEXT({ref}),EXACT({ref},"")))'
    cases = (f'IF(B{row}="blank",{blank},IF(B{row}="number",AND(ISNUMBER({ref}),{ref}=C{row}),'
             f'AND(B{row}="text",ISTEXT({ref}),EXACT({ref},C{row}))))')
    return f'=IFERROR(AND(NOT(_xlfn.ISFORMULA({ref})),{cases}),FALSE())'


def configure(model: ModuleType) -> None:
    """Gate both audited cash years on the same typed assumption receipt."""
    model.MODULES.append(SHEET)
    put = model.put
    put(SHEET, 'A1', 'Ordered Oregon assumptions', 'report_title')
    put(SHEET, 'A2', 'Status', 'label')
    put(SHEET, 'A3', 'Verified scenario', 'label')
    put(SHEET, 'B3', 0, 'whole')
    checks = len(_EDITOR_FIELDS) + len(_RESULT_FIELDS)
    last_row = checks + _FIRST_ROW - 1
    put(SHEET, 'B2', f'=IFERROR(IF(AND(ISNUMBER({_SELECTOR}),NOT(_xlfn.ISFORMULA({_SELECTOR})),'
        f'{_SELECTOR}=B3,B3>=1,B3<=3,COUNTIF(D{_FIRST_ROW}:D{last_row},TRUE)={checks}),"Current","{STALE}"),"{STALE}")')
    for column, value in zip('ABCD', ('Assumption', 'Type', 'Verified value', 'Matches'), strict=True):
        put(SHEET, f'{column}5', value, 'header')
    for row, item in enumerate((*_EDITOR_FIELDS, *_RESULT_FIELDS), _FIRST_ROW):
        put(SHEET, f'A{row}', f'{item.sheet}!{item.address}', 'label')
        put(SHEET, f'B{row}', '', 'label')
        put(SHEET, f'C{row}', '', 'label')
        put(SHEET, f'D{row}', _comparison(row, item.ref()))
    fresh = f"EXACT('{SHEET}'!$B$2,\"Current\")"
    for sheet in (quote.SHEET, path.QUOTE, search.SHEET, path.SEARCH, settlement.SHEET, path.SETTLEMENT):
        authored = model.cells[sheet]['B5']
        put(sheet, 'B5', f'=IF({fresh},{authored[1:]},"{STALE}")', 'report_caption')
    put('Risk_Data', 'Z2', SCHEMA, 'note')
    put('README', 'B15', 'Enter facts on Plan Inputs and State Details. Refresh the ordered Oregon inputs before viewing both settlements.',
        'report_caption')
    for sheet in (search.SHEET, path.SEARCH):
        put(sheet, 'A2', 'Edit assumptions on Plan Inputs and State Details. Refresh the ordered Oregon inputs after each change.',
            'report_caption')


def _set_values(root: etree._Element, edits: dict[str, _Value], x: Callable[[str], str]) -> None:
    """Replace only declared literal cells in the isolated output copy."""
    cells = {cell.get('r'): cell for cell in root.iter(x('c')) if cell.get('r') in edits}
    if cells.keys() != edits.keys():
        raise ValueError('The ordered Oregon worksheet layout has changed.')
    for address, value in edits.items():
        cell = cells[address]
        if cell.find(x('f')) is not None:
            raise ValueError('The ordered Oregon destination must retain its reviewed formulas.')
        for child in list(cell):
            cell.remove(child)
        cell.attrib.pop('t', None)
        kind = _tag(value)
        if kind == 'number':
            etree.SubElement(cell, x('v')).text = str(value)
        elif kind == 'text':
            cell.set('t', 'inlineStr')
            etree.SubElement(etree.SubElement(cell, x('is')), x('t')).text = value


def refresh(source: Path, destination: Path) -> None:
    """Validate selected assumptions and write a new cache-free macro-free copy."""
    from package_model import pack, paths, read, x

    if (source.suffix.lower() != '.xlsx' or destination.suffix.lower() != '.xlsx'
            or destination.exists() or source.resolve() == destination.resolve()):
        raise ValueError('Use a new .xlsx destination for the bound Oregon estimate.')
    with TemporaryDirectory(prefix='.oregon-credit-bound-', dir=destination.parent) as folder:
        stage = Path(folder) / 'edited.xlsx'
        ready = Path(folder) / 'ready.xlsx'
        with source.open('rb') as handle, ZipFile(handle) as original:
            if any('vbaproject' in name.lower() for name in original.namelist()):
                raise ValueError('Use the macro-free ordered Oregon workbook.')
            with closing(load_workbook(handle, read_only=True, keep_links=False)) as raw:
                facts = intake.read_ordered_combined(raw, schema=SCHEMA)
                if SHEET not in raw.sheetnames or any(sheet not in raw.sheetnames for sheet in _MAPPED):
                    raise ValueError('Expected the matching bound Oregon ledger.')
                mapped = facts.path_overrides()
                edits = {sheet: mapped[sheet] for sheet in _MAPPED}
                column = 'DEF'[facts.scenario - 1]
                values = [field.source(raw, column) for field in _EDITOR_FIELDS]
                values.extend(edits[field.sheet][field.address] for field in _RESULT_FIELDS)
            receipt: dict[str, _Value] = {'B3': facts.scenario}
            for row, value in enumerate(values, _FIRST_ROW):
                receipt.update({f'B{row}': _tag(value), f'C{row}': value})
            edits[SHEET] = receipt
            sheet_parts = paths(original)
            by_part = {sheet_parts[sheet]: changes for sheet, changes in edits.items()}
            with ZipFile(stage, 'x', ZIP_DEFLATED, compresslevel=5) as output:
                for entry in original.infolist():
                    if entry.filename in by_part:
                        root = read(original, entry.filename)
                        _set_values(root, by_part[entry.filename], x)
                        data = pack(root)
                    else:
                        data = original.read(entry)
                    output.writestr(entry, data)
        clear_formula_results(stage, ready)
        destination.hardlink_to(ready)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    arguments = parser.parse_args()
    refresh(arguments.source, arguments.destination)
