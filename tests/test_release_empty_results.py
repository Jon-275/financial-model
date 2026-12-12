"""Check the release audit for stored market paths across every captured column."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl.utils import get_column_letter

import native_capture as trial
import native_funding_paths as funding_paths
from native_bootstrap import verify_empty_results

RELEASE = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RELS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def _sheet_part(archive: ZipFile, sheet: str) -> str:
    """Return the package part that holds one named worksheet."""
    book = etree.fromstring(archive.read('xl/workbook.xml'))
    rid = next(node.get(f'{{{RELS}}}id') for node in book.iter(f'{{{MAIN}}}sheet') if node.get('name') == sheet)
    rels = etree.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
    target = next(node.get('Target') for node in rels if node.get('Id') == rid)
    return target.lstrip('/') if target.startswith('/') else f'xl/{target}'


def _store_value(source: Path, copy: Path, sheet: str, row: int, column: int) -> None:
    """Copy the package with one stored number added, keeping every cached value."""
    with ZipFile(source) as archive:
        part = _sheet_part(archive, sheet)
        root = etree.fromstring(archive.read(part))
        data = root.find(f'{{{MAIN}}}sheetData')
        line = next((node for node in data if node.get('r') == str(row)), None)
        if line is None:
            line = etree.SubElement(data, f'{{{MAIN}}}row', r=str(row))
        cell = etree.SubElement(line, f'{{{MAIN}}}c', r=f'{get_column_letter(column)}{row}')
        etree.SubElement(cell, f'{{{MAIN}}}v').text = '1'
        with ZipFile(copy, 'w', ZIP_DEFLATED) as target:
            for item in archive.infolist():
                body = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True) \
                    if item.filename == part else archive.read(item.filename)
                target.writestr(item, body)


class EmptyResultsWidthTests(unittest.TestCase):
    """A stored value anywhere in a captured row must be refused."""

    def test_release_ships_empty(self) -> None:
        """The tracked release passes the empty-results audit."""
        verify_empty_results(RELEASE)

    def test_a_value_past_column_c_is_a_stored_path(self) -> None:
        """A value in the last captured column of either path sheet fails the audit."""
        for sheet, row, column in ((trial.SHEET, trial.FIRST, trial.SIGNATURE_COLUMN),
                                   (funding_paths.DATA_SHEET, funding_paths.FIRST_ROW,
                                    funding_paths.SIGNATURE_COLUMN)):
            with self.subTest(sheet=sheet), TemporaryDirectory() as folder:
                copy = Path(folder) / 'release.xlsm'
                _store_value(RELEASE, copy, sheet, row, column)
                with self.assertRaisesRegex(ValueError, 'stored path'):
                    verify_empty_results(copy)


if __name__ == '__main__':
    unittest.main()
