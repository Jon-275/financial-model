"""Typed cell and package operations for the isolated Missouri mount."""

from decimal import Decimal, InvalidOperation
import re
from zipfile import ZipFile

from lxml import etree as E
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

import input_order
from package_model import CT, PKG, R, pack, q, read, x
from workbook_layout import _update_sheet_titles


CASES = tuple(f'Missouri {year}' for year in range(2027, 2032))
CALCULATIONS = ('MO Calculation', *(f'MO {year} Calculation' for year in range(2028, 2032)))
SEARCHES = ('MO Draw Search', *(f'MO {year} Draw Search' for year in range(2028, 2032)))
AGE65_BINDING = 'Missouri Age-65 Binding'
_MO = 'EXACT(Inputs!$B$136,"MO")'


def _cells(sheet: E._Element) -> dict[str, E._Element]:
    """Index the physical worksheet cells by address."""
    return {item.get('r'): item for item in sheet.iter(x('c'))}


def _literal(cell: E._Element | None, strings: list[str]) -> str | Decimal | bool | None:
    """Read the cell's physical type before authenticating any input."""
    if cell is None:
        return None
    error = f'Expected a valid literal at {cell.get("r")}.'
    if cell.find(x('f')) is not None:
        raise ValueError(error)
    kind, stored = cell.get('t'), cell.findtext(x('v'))
    if kind == 'b' and stored in ('0', '1'):
        return stored == '1'
    if kind == 'str':
        return stored
    if kind == 'inlineStr' and (inline := cell.find(x('is'))) is not None:
        return ''.join(inline.itertext())
    if kind == 's' and stored is not None and re.fullmatch(r'[0-9]+', stored):
        index = int(stored)
        if index < len(strings):
            return strings[index]
    if kind in (None, 'n'):
        if stored is None:
            return None
        try:
            value = Decimal(stored)
        except InvalidOperation:
            raise ValueError(error) from None
        if value.is_finite():
            return value
    raise ValueError(error)


def _write(
    sheet: E._Element, address: str, value: str, cells: dict[str, E._Element] | None = None,
) -> None:
    """Set a text or formula cell while preserving its existing style."""
    current = (_cells(sheet) if cells is None else cells).get(address)
    if current is None:
        column, number = coordinate_from_string(address)
        row = sheet.find(f'{x("sheetData")}/{x("row")}[@r="{number}"]')
        if row is None:
            raise ValueError(f'The mount requires the existing worksheet row containing {address}.')
        current = E.SubElement(row, x('c'), r=address)
        if cells is not None:
            cells[address] = current
        row[:] = sorted(row, key=lambda item: column_index_from_string(coordinate_from_string(item.get('r'))[0]))
    else:
        for child in list(current):
            current.remove(child)
    current.attrib.pop('t', None)
    if value.startswith('='):
        E.SubElement(current, x('f')).text = value[1:]
    else:
        current.set('t', 'inlineStr')
        E.SubElement(E.SubElement(current, x('is')), x('t')).text = value


def _no_macros(archive: ZipFile) -> None:
    """Admit only regular spreadsheet packages without active or external parts."""
    content = read(archive, '[Content_Types].xml')
    workbook = content.find(f'{q(CT, "Override")}[@PartName="/xl/workbook.xml"]')
    if (workbook is None or workbook.get('ContentType') !=
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
            or len(archive.namelist()) != len(set(archive.namelist()))
            or any(any(part in name.lower() for part in ('vbaproject', 'externallink', 'activex'))
                   for name in archive.namelist())):
        raise ValueError('Use macro-free worksheets without external links.')


def _prepared_route(scenario: int, filing: str) -> str:
    """Guard the private path with the literal active scenario, state and filing profile."""
    col = 'DEF'[scenario - 1]
    refs = [f"'Plan Inputs'!{input_order.ENTRIES[name]}" for name in ('B4', f'{col}136', f'{col}137')]
    picker, state, profile = refs
    return (f'AND({_MO},ISNUMBER({picker}),{picker}={scenario},EXACT({state},"MO"),EXACT({profile},"{filing}"),'
            f'NOT(OR({",".join(f"_xlfn.ISFORMULA({ref})" for ref in refs)})))')


def _mount_parts(base: ZipFile, sheets: dict[str, E._Element]) -> dict[str, bytes]:
    """Append the dated worksheets without renumbering the existing sheet IDs."""
    book, rel, content = [read(base, file) for file in
                          ('xl/workbook.xml', 'xl/_rels/workbook.xml.rels', '[Content_Types].xml')]
    children = book.find(x('sheets'))
    next_id = max(int(item.get('sheetId')) for item in children) + 1
    next_rel = max(int(item.get('Id')[3:]) for item in rel if re.fullmatch(r'rId\d+', item.get('Id'))) + 1
    # Excel permits custom XML part names. Reserve the entire package roster,
    # including numeric names that are not referenced by a worksheet relation.
    occupied = (re.fullmatch(r'xl/worksheets/sheet(\d+)\.xml', name.casefold()) for name in base.namelist())
    next_part = max((int(match[1]) for match in occupied if match is not None), default=0) + 1
    updated = {}
    for number, (name, sheet) in enumerate(sheets.items()):
        rid, part = f'rId{next_rel + number}', f'worksheets/sheet{next_part + number}.xml'
        child = E.SubElement(children, x('sheet'), name=name, sheetId=str(next_id + number), attrib={q(R, 'id'): rid})
        if name in (*CALCULATIONS, *SEARCHES):
            child.set('state', 'hidden')
        E.SubElement(rel, q(PKG, 'Relationship'), Id=rid, Type=R + '/worksheet', Target=part)
        E.SubElement(content, q(CT, 'Override'), PartName=f'/xl/{part}',
                     ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
        updated[f'xl/{part}'] = pack(sheet)
    app = read(base, 'docProps/app.xml')
    _update_sheet_titles(app, [child.get('name') for child in children])
    calculation = book.find(x('calcPr'))
    calculation.set('calcMode', 'auto')
    calculation.set('fullCalcOnLoad', '1')
    updated.update({'xl/workbook.xml': pack(book), 'xl/_rels/workbook.xml.rels': pack(rel),
                    '[Content_Types].xml': pack(content), 'docProps/app.xml': pack(app)})
    return updated
