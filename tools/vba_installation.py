"""Check that installing VBA preserves the reviewed calculation archive."""

from collections.abc import Mapping
from zipfile import ZipFile

from lxml import etree

from package_model import paths


WORKBOOK_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
MACRO_TYPE = 'application/vnd.ms-excel.sheet.macroEnabled.main+xml'
VBA_PROJECT = 'xl/vbaProject.bin'
VBA_CONTENT_TYPE = 'application/vnd.ms-office.vbaProject'
VBA_RELATIONSHIP = 'http://schemas.microsoft.com/office/2006/relationships/vbaProject'


def _remove_code_name(source: etree._Element, installed: etree._Element, tag: str, expected: str) -> None:
    """Require the exact document module name before comparing other properties."""
    before = source.find(f'{{*}}{tag}')
    matches = installed.findall(f'{{*}}{tag}')
    if len(matches) != 1 or matches[0].get('codeName') != expected:
        raise ValueError(f'The installed workbook lost its {expected} document module link.')
    after = matches[0]
    if before is None:
        if len(after) or after.text or set(after.attrib) != {'codeName'}:
            raise ValueError(f'Unexpected content in the installed {expected} document link.')
        installed.remove(after)
    elif before.get('codeName') is None:
        after.attrib.pop('codeName')


def _remove_macro_content_type(source: etree._Element, installed: etree._Element) -> None:
    """Require the workbook and VBA project content types before comparing declarations."""
    selector = "{*}Override[@PartName='/xl/workbook.xml']"
    before, after = source.find(selector), installed.find(selector)
    projects = installed.findall(f"{{*}}Default[@Extension='bin'][@ContentType='{VBA_CONTENT_TYPE}']")
    if (before is None or before.get('ContentType') != WORKBOOK_TYPE or after is None
            or after.get('ContentType') != MACRO_TYPE or len(projects) != 1
            or len(projects[0]) or projects[0].text or set(projects[0].attrib) != {'Extension', 'ContentType'}):
        raise ValueError('The installed workbook must declare its Excel macro package.')
    installed.remove(projects[0])
    after.set('ContentType', WORKBOOK_TYPE)


def _remove_macro_relationship(installed: etree._Element) -> None:
    """Require one exact workbook relationship to the installed project."""
    projects = installed.findall(f"{{*}}Relationship[@Type='{VBA_RELATIONSHIP}']")
    ids = [entry.get('Id') for entry in installed]
    if (len(projects) != 1 or projects[0].get('Target') != 'vbaProject.bin'
            or len(projects[0]) or projects[0].text or set(projects[0].attrib) != {'Id', 'Type', 'Target'}
            or not all(ids) or len(ids) != len(set(ids))):
        raise ValueError('The installed workbook lost its VBA project link.')
    installed.remove(projects[0])


def verify_installation_tree(source: ZipFile, installed: ZipFile, *, overrides: Mapping[str, bytes] | None = None) -> None:
    """Compare captured source parts plus any reviewed edits to existing parts."""
    original = source.namelist()
    packaged = installed.namelist()
    expected = set(original)
    if (len(original) != len(expected) or VBA_PROJECT in expected or len(packaged) != len(set(packaged))
            or set(packaged) != expected | {VBA_PROJECT}):
        raise ValueError('Installing the writer changed the workbook package tree.')
    tabs = {part: f'Sheet{index}' for index, part in enumerate(paths(source).values(), 1)}
    reviewed = {} if overrides is None else overrides
    if not reviewed.keys() <= expected:
        raise ValueError('Reviewed VBA installation edits must identify existing workbook parts.')
    declarations = {'xl/workbook.xml', '[Content_Types].xml', 'xl/_rels/workbook.xml.rels'}
    for part in original:
        before = reviewed[part] if part in reviewed else source.read(part)
        after = installed.read(part)
        if part not in tabs and part not in declarations:
            if before != after:
                raise ValueError(f'Installing the writer changed protected workbook content at {part}.')
            continue
        left, right = etree.fromstring(before), etree.fromstring(after)
        if part in tabs:
            _remove_code_name(left, right, 'sheetPr', tabs[part])
        elif part == 'xl/workbook.xml':
            _remove_code_name(left, right, 'workbookPr', 'ThisWorkbook')
        elif part == '[Content_Types].xml':
            _remove_macro_content_type(left, right)
        else:
            _remove_macro_relationship(right)
        if etree.tostring(left, method='c14n') != etree.tostring(right, method='c14n'):
            raise ValueError(f'Installing the writer changed protected workbook content at {part}.')
