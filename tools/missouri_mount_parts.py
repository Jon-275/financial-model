"""Workbook package assembly for the selected Missouri retirement worksheets."""

import re
from zipfile import ZipFile

from lxml import etree as E

from package_model import CT, PKG, R, pack, q, read, x
from workbook_layout import _update_sheet_titles


CALCULATIONS = ('MO Calculation', *(f'MO {year} Calculation' for year in range(2028, 2032)))
SEARCHES = ('MO Draw Search', *(f'MO {year} Draw Search' for year in range(2028, 2032)))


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
