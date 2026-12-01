"""Bind the audited annual cash ledger to a verified ordered workbook copy."""

from argparse import ArgumentParser
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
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
from state_catalog import (
    ORDERED_COMBINED_CREDIT_BOUND_SCHEMA as SCHEMA,
    ORDERED_COMBINED_CREDIT_LIVE_SPENDING_SCHEMA as LIVE_SCHEMA,
    ORDERED_SHARED_COMBINED_CREDIT_SCHEMA as SHARED_SCHEMA,
    ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA as CUTOFF_SCHEMA,
    ORDERED_SHARED_CREDIT_TRIAL_SCHEMA as TRIAL_SCHEMA,
    ORDERED_SHARED_CREDIT_UPPER_SCHEMA as UPPER_SCHEMA,
)
from workbook_recalc import clear_formula_results


SHEET = 'Oregon Credit Inputs'
STALE = 'Refresh Oregon credit inputs'
INVALID_SPENDING = 'Check live retirement spending'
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
_SPENDING = _Field(input_order.SHEET, input_order.ENTRIES['D37'], True)
_EXPENSES = {search.SHEET: 'F7', path.SEARCH: 'F9'}
_MAX_UNITS = quote.MAX_AMOUNT * quote.SCALE


def _receipt_fields(live_spending: bool) -> tuple[tuple[_Field, ...], tuple[_Field, ...]]:
    """Release only selected recurring spending and its two exact derived outputs."""
    if not live_spending:
        return _EDITOR_FIELDS, _RESULT_FIELDS
    return (tuple(field for field in _EDITOR_FIELDS if field != _SPENDING),
            tuple(field for field in _RESULT_FIELDS if not (field.address == 'B15' and field.sheet in _EXPENSES)))


def _configure_live_spending(model: ModuleType) -> str:
    """Reprice whole-dollar spending in $0.0001 units without a rounding cut."""
    put = model.put
    raw = _SPENDING.ref()
    for row, label in (
        (2, 'Current retirement spending'), (3, 'Verified opening retirement spending'),
        (4, 'Verified 2027 expenses in units'), (5, 'Verified 2028 expenses in units'),
        (6, 'Change in opening dollars'), (7, 'Current 2027 expense units'),
        (8, '2028 fractional units numerator'), (9, 'Current 2028 expense units'),
    ):
        put(SHEET, f'E{row}', label, 'label')
    put(SHEET, 'F2', f'=IFERROR(IF(AND(NOT(ISBLANK({raw})),'
        f'{quote._whole(raw, 0, quote.MAX_AMOUNT)}),{raw},""),"")', 'whole')
    for row in (3, 4, 5):
        put(SHEET, f'F{row}', '', 'whole')
    put(SHEET, 'F6', '=IF(AND(ISNUMBER(F2),ISNUMBER(F3)),F2-F3,"")', 'whole')
    scale = quote.SCALE
    factor = f"({scale}+'{path.QUOTE}'!$B$17)"
    square = f'({factor}*{factor})'
    put(SHEET, 'F7', f'=IF(ISNUMBER(F6),F4+F6*{factor},"")', 'whole')
    # The remainder numerator is below 10^11 even at the maximum accepted
    # expense. Splitting it off avoids a large product near Excel's precision.
    put(SHEET, 'F8', f'=IF(ISNUMBER(F6),F6*MOD({square},{scale}),"")', 'whole')
    put(SHEET, 'F9', f'=IF(ISNUMBER(F8),IF(MOD(F8,{scale})=0,'
        f'F5+F6*INT({square}/{scale})+F8/{scale},""),"")', 'whole')
    checks = [quote._whole(f"'{path.QUOTE}'!$B$17", 0, scale),
              quote._whole('F3', 0, quote.MAX_AMOUNT),
              *(quote._whole(address, 0, _MAX_UNITS) for address in ('F4', 'F5')),
              *(quote._whole(address, 0, _MAX_UNITS, linked=True) for address in _EXPENSES.values())]
    for sheet, address in _EXPENSES.items():
        derived = f"'{SHEET}'!${address[0]}${address[1:]}"
        put(sheet, 'B15', f'=IF(ISNUMBER({derived}),{derived}/{scale},"")', 'quote_amount')
        amount = f"'{sheet}'!$B$15"
        checks.append(f'AND({quote._literal(amount, linked=True)},{amount}={address}/{scale})')
    return f'IF(IFERROR(AND({",".join(checks)}),FALSE()),"Current","{INVALID_SPENDING}")'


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


def configure(model: ModuleType, *, live_spending: bool = False) -> None:
    """Gate both audited cash years on the same typed assumption receipt."""
    model.MODULES.append(SHEET)
    put = model.put
    put(SHEET, 'A1', 'Ordered Oregon assumptions', 'report_title')
    put(SHEET, 'A2', 'Status', 'label')
    put(SHEET, 'A3', 'Verified scenario', 'label')
    put(SHEET, 'B3', 0, 'whole')
    editor_fields, result_fields = _receipt_fields(live_spending)
    checks = len(editor_fields) + len(result_fields)
    last_row = checks + _FIRST_ROW - 1
    current = _configure_live_spending(model) if live_spending else '"Current"'
    put(SHEET, 'B2', f'=IFERROR(IF(AND(ISNUMBER({_SELECTOR}),NOT(_xlfn.ISFORMULA({_SELECTOR})),'
        f'{_SELECTOR}=B3,B3>=1,B3<=3,COUNTIF(D{_FIRST_ROW}:D{last_row},TRUE)={checks}),{current},"{STALE}"),"{STALE}")')
    for column, value in zip('ABCD', ('Assumption', 'Type', 'Verified value', 'Matches'), strict=True):
        put(SHEET, f'{column}5', value, 'header')
    for row, item in enumerate((*editor_fields, *result_fields), _FIRST_ROW):
        put(SHEET, f'A{row}', f'{item.sheet}!{item.address}', 'label')
        put(SHEET, f'B{row}', '', 'label')
        put(SHEET, f'C{row}', '', 'label')
        put(SHEET, f'D{row}', _comparison(row, item.ref()))
    fresh = f"EXACT('{SHEET}'!$B$2,\"Current\")"
    refusal = f"'{SHEET}'!$B$2" if live_spending else f'"{STALE}"'
    for sheet in (quote.SHEET, path.QUOTE, search.SHEET, path.SEARCH, settlement.SHEET, path.SETTLEMENT):
        authored = model.cells[sheet]['B5']
        put(sheet, 'B5', f'=IF({fresh},{authored[1:]},{refusal})', 'report_caption')
    put('Risk_Data', 'Z2', LIVE_SCHEMA if live_spending else SCHEMA, 'note')
    put('README', 'B15', 'Enter facts on Plan Inputs and State Details. Refresh the ordered Oregon inputs before viewing both settlements.',
        'report_caption')
    for sheet in (search.SHEET, path.SEARCH):
        note = ('Edit whole-dollar retirement spending on Plan Inputs. Refresh after changing other assumptions.'
                if live_spending else
                'Edit assumptions on Plan Inputs and State Details. Refresh the ordered Oregon inputs after each change.')
        put(sheet, 'A2', note, 'report_caption')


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
                schema = raw['Risk_Data']['Z2'].value if 'Risk_Data' in raw.sheetnames else None
                live_spending = schema in (LIVE_SCHEMA, SHARED_SCHEMA, CUTOFF_SCHEMA, TRIAL_SCHEMA, UPPER_SCHEMA)
                facts = intake.read_ordered_combined(raw, schema=schema if live_spending else SCHEMA)
                if SHEET not in raw.sheetnames or any(sheet not in raw.sheetnames for sheet in _MAPPED):
                    raise ValueError('Expected the matching bound Oregon ledger.')
                mapped = facts.path_overrides()
                edits = {sheet: mapped[sheet] for sheet in _MAPPED}
                column = 'DEF'[facts.scenario - 1]
                editor_fields, result_fields = _receipt_fields(live_spending)
                values = [field.source(raw, column) for field in editor_fields]
                values.extend(edits[field.sheet][field.address] for field in result_fields)
                spending = _SPENDING.source(raw, column) if live_spending else None
            receipt: dict[str, _Value] = {'B3': facts.scenario}
            if live_spending:
                if type(spending) not in (int, float) or spending != int(spending):
                    raise ValueError('Start with whole-dollar retirement spending for the live Oregon mode.')
                receipt.update({'F3': int(spending),
                                'F4': int(facts.years[0].expenses * Decimal(quote.SCALE)),
                                'F5': int(facts.years[1].expenses * Decimal(quote.SCALE))})
                for sheet in _EXPENSES:
                    del edits[sheet]['B15']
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
