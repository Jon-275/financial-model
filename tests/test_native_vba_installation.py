"""Verify exact workbook content and document VBA links after installation."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl import Workbook

from package_macro import package_macro
from package_model import paths
from vba_installation import VBA_RELATIONSHIP, verify_installation_tree


def write_mutation(source: Path, output: Path, part: str, replacement: bytes) -> None:
    """Write a disposable package with one independently changed archive part."""
    with ZipFile(source) as original, ZipFile(output, 'x', ZIP_DEFLATED) as changed:
        for name in original.namelist():
            changed.writestr(name, replacement if name == part else original.read(name))


class NativeVbaInstallationTests(TestCase):
    def test_writer_archive_preserves_contents_and_exact_document_links(self) -> None:
        """Admit a real installation and refuse altered or missing document links and contents."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, packaged = (root / name for name in ('source.xlsx', 'installed.xlsm'))
            workbook = Workbook()
            workbook.active['A1'] = 7
            workbook.active['A2'] = '=A1*2'
            workbook.create_sheet('Other')['B1'] = 'Example'
            workbook.save(source)
            workbook.close()
            package_macro(source, packaged)
            with ZipFile(source) as expected, ZipFile(packaged) as installed:
                verify_installation_tree(expected, installed)
                sheet = paths(expected)['Sheet']
                old_sheet = etree.fromstring(expected.read(sheet))
                new_sheet = etree.fromstring(installed.read(sheet))
                for node in (old_sheet, new_sheet):
                    node.find('.//{*}c[@r="A2"]/{*}f').text = 'A1*3'
                changed_formula = root / 'changed-formula.xlsm'
                write_mutation(packaged, changed_formula, sheet, etree.tostring(new_sheet))
                with ZipFile(changed_formula) as changed:
                    with self.assertRaisesRegex(ValueError, 'changed protected workbook content'):
                        verify_installation_tree(expected, changed)
                    verify_installation_tree(expected, changed, overrides={sheet: etree.tostring(old_sheet)})

                work_part = 'xl/workbook.xml'
                wrong_book = etree.fromstring(installed.read(work_part))
                wrong_book.find('{*}workbookPr').set('codeName', 'OtherWorkbook')
                rel_part = 'xl/_rels/workbook.xml.rels'
                wrong_project = etree.fromstring(installed.read(rel_part))
                project = wrong_project.find(f"{{*}}Relationship[@Type='{VBA_RELATIONSHIP}']")
                project.set('Id', next(entry.get('Id') for entry in wrong_project if entry is not project))
                for name, part, payload, message in (
                    ('sheet-link', sheet, expected.read(sheet), 'Sheet1 document module link'),
                    ('workbook-link', work_part, etree.tostring(wrong_book), 'ThisWorkbook document module link'),
                    ('project-link', rel_part, etree.tostring(wrong_project), 'VBA project link'),
                ):
                    with self.subTest(name=name):
                        invalid = root / f'{name}.xlsm'
                        write_mutation(packaged, invalid, part, payload)
                        with ZipFile(invalid) as changed, self.assertRaisesRegex(ValueError, message):
                            verify_installation_tree(expected, changed)
