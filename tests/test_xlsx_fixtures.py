"""Preserve Excel namespace bindings while preparing disposable test inputs."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from zipfile import ZipFile

from lxml import etree as E
from openpyxl import Workbook as NewWorkbook

import json

from fixtures import COMMON
from fresh_risk_fixture import fresh_risk_workbook
import state_tax_table
import input_order
from state_catalog import NATIVE_SCHEMA as CATALOG_SCHEMA
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_SCHEMA as RETIREMENT_SCHEMA
from xlsx_acceptance import joint_fixture_selection, patch_xml, prepare_xlsx, select_fixture_state, use_editable_scenario
from xlsx_read import Workbook, q, sheet_parts
from xlsx_values import update_sheet, write_values


MC = '{http://schemas.openxmlformats.org/markup-compatibility/2006}'
SHEET = b'''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision"
 xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2"
 mc:Ignorable="xr xr2" xr:uid="fixture">
 <sheetData><row r="1"><c r="A1"><v>2</v></c>
 <c r="B1"><f>A1+1</f><v>3</v></c></row></sheetData></worksheet>'''


def shared_string_fixture(source):
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    r = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with ZipFile(source,'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{r}"><sheets>'
                    '<sheet name="Example" r:id="r1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships><Relationship Id="r1" '
                    'Target="worksheets/sheet1.xml"/></Relationships>')
        cells = ''.join(f'<c r="{col}1" t="s"><v>0</v></c>' for col in 'ABCD')
        z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{ns}"><dimension ref="A1:D1"/>'
                    f'<sheetData><row r="1">{cells}</row></sheetData></worksheet>')
        z.writestr('xl/sharedStrings.xml',f'<sst xmlns="{ns}" count="4" uniqueCount="1">'
                    '<si><t>Example</t></si></sst>')


class FixturePackageTests(unittest.TestCase):
    def test_release_fixtures_select_joint_and_state_on_texas_catalog(self) -> None:
        """Keep legacy CA and FL golden cases on their own profile and state."""
        with TemporaryDirectory() as directory:
            artifact = Path(directory) / 'catalog.xlsx'
            book = NewWorkbook()
            book.active.title = 'Inputs'
            book.active['B4'] = 1
            book.create_sheet('Risk_Data')['Z2'] = CATALOG_SCHEMA
            book.save(artifact)
            book.close()
            self.assertEqual(joint_fixture_selection(artifact), {'D137': 'Joint'})
            overrides = {'Inputs': {'B4': 2}}
            select_fixture_state(artifact, overrides, 'FL')
            self.assertEqual(overrides['Inputs'], {'B4': 2, 'E136': 'FL'})

    def test_six_state_fixture_uses_editable_slot_with_shared_inputs(self) -> None:
        """Preserve the chosen household and shared costs without editing the Missouri presets."""
        with TemporaryDirectory() as directory:
            artifact = Path(directory) / 'retirement-six-state.xlsx'
            book = NewWorkbook()
            book.active.title = 'Inputs'
            book.active['B4'] = 3
            book.create_sheet('Risk_Data')['Z2'] = RETIREMENT_SCHEMA
            book.save(artifact)
            book.close()
            overrides = {'Inputs': {'B4': 2, 'D8': 55, 'E8': 47, 'F8': 43, 'E55': .6, 'B75': 2030}}
            use_editable_scenario(overrides)
            self.assertEqual(overrides['Inputs'], {'B4': 3, 'F8': 47, 'F55': .6, 'B75': 2030,
                                                  'F136': 'CA', 'F137': 'Joint'})
            select_fixture_state(artifact, overrides, 'FL')
            self.assertEqual(overrides['Inputs']['F136'], 'FL')

    def test_writing_an_empty_sheet_with_and_without_dimensions(self):
        for has_dimension in (False, True):
            with self.subTest(has_dimension=has_dimension):
                root = E.Element(q('worksheet'))
                if has_dimension:
                    E.SubElement(root, q('dimension'), ref='A1')
                E.SubElement(root, q('sheetData'))
                self.assertEqual(update_sheet(root, {'C7': None}), 0)
                self.assertEqual(list(root.iter(q('row'))), [])
                dim = root.find(q('dimension'))
                self.assertEqual(dim.get('ref') if dim is not None else None, 'A1:A1' if has_dimension else None)
                update_sheet(root, {'C7': 42})
                self.assertEqual(root.find(f".//{q('c')}[@r='C7']").findtext(q('v')), '42')
                dim = root.find(q('dimension'))
                self.assertEqual(dim.get('ref') if dim is not None else None, 'A1:C7' if has_dimension else None)

    def test_package_reads_use_explicit_xml_limits_for_each_part(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'original.xlsx'
            shared_string_fixture(source)
            for shared_strings in ((), ('New value',)):
                with self.subTest(shared_strings=shared_strings):
                    output = Path(directory) / f'updated-{len(shared_strings)}.xlsx'
                    with patch('xlsx_values.E.XMLParser', wraps=E.XMLParser) as parser:
                        write_values(source, output, {'Example': {'A1': 'New value'}},
                                     shared_strings=shared_strings)
                    calls = [call.kwargs for call in parser.call_args_list]
                    self.assertEqual(len(calls), 4)  # Workbook, relationships, worksheet, strings.
                    self.assertEqual(sum(options['huge_tree'] for options in calls), 1)
                    for options in calls:
                        self.assertIs(options['resolve_entities'], False)
                        self.assertIs(options['load_dtd'], False)
                        self.assertIs(options['no_network'], True)
                    with Workbook(output) as workbook:
                        self.assertEqual(workbook['Example']['A1'].value, 'New value')

    def test_shared_string_count_follows_replacements_without_new_shared_text(self):
        with TemporaryDirectory() as directory:
            source, output = (Path(directory) / name for name in ('source.xlsx','output.xlsx'))
            shared_string_fixture(source)
            write_values(source,output,{'Example':{'A1':None,'B1':42,'C1':'Inline'}})
            with ZipFile(output) as z:
                strings = E.fromstring(z.read('xl/sharedStrings.xml'))
                sheet = E.fromstring(z.read('xl/worksheets/sheet1.xml'))
                shared = [c for c in sheet.iter(q('c')) if c.get('t') == 's']
                self.assertEqual([c.get('r') for c in shared], ['D1'])
                self.assertEqual(strings.get('count'), str(len(shared)))
                self.assertEqual(strings.get('uniqueCount'), '1')

    def test_coordinate_aliases_update_one_cell_and_protect_formulas(self):
        root = E.fromstring(SHEET)
        update_sheet(root, {'a1': 4, '$a$01': 5, 'aB02': 7})
        self.assertEqual([cell.get('r') for cell in root.iter(q('c'))], ['A1', 'B1', 'AB2'])
        self.assertEqual(root.findtext(f".//{q('c')}[@r='A1']/{q('v')}"), '5')
        with self.assertRaisesRegex(ValueError, 'overlaps a calculation formula'):
            update_sheet(root, {'$b$01': 8})
        self.assertEqual(root.findtext(f".//{q('c')}[@r='B1']/{q('f')}"), 'A1+1')

    def test_existing_noncanonical_cell_is_updated_without_a_duplicate(self):
        root = E.fromstring(SHEET)
        root.find(f".//{q('c')}[@r='A1']").set('r', 'a1')
        update_sheet(root, {'A1': 8})
        self.assertEqual([cell.get('r') for cell in root.iter(q('c'))], ['A1', 'B1'])
        self.assertEqual(root.findtext(f".//{q('c')}[@r='A1']/{q('v')}"), '8')

    def test_duplicate_source_coordinates_fail_before_a_value_can_replace_a_formula(self):
        root = E.fromstring(SHEET)
        row = root.find(f".//{q('row')}")
        E.SubElement(row, q('c'), r='b1')
        with self.assertRaisesRegex(ValueError, 'duplicate references to cell B1'):
            update_sheet(root, {'B1': 8})
        self.assertEqual(root.findtext(f".//{q('c')}[@r='B1']/{q('f')}"), 'A1+1')

    def test_boundary_whitespace_survives_inline_and_shared_string_writes(self):
        with TemporaryDirectory() as directory:
            source, output = (Path(directory) / name for name in ('source.xlsx', 'output.xlsx'))
            shared_string_fixture(source)
            values = {'A2': '\tleading', 'B2': 'trailing\n', 'C2': 'inside only',
                      'A3': ' shared ', 'B3': '\t\n', 'C3': 'shared only'}
            shared = {values[a] for a in ('A3', 'B3', 'C3')}
            write_values(source, output, {'Example': values}, shared_strings=shared)
            with Workbook(output) as workbook, ZipFile(output) as archive:
                table = E.fromstring(archive.read('xl/sharedStrings.xml')).findall(q('si'))
                worksheet = E.fromstring(archive.read('xl/worksheets/sheet1.xml'))
                for address, expected in values.items():
                    with self.subTest(address=address):
                        self.assertEqual(workbook['Example'][address].value, expected)
                        cell = worksheet.find(f".//{q('c')}[@r='{address}']")
                        if expected in shared:
                            node = table[int(cell.findtext(q('v')))].find(q('t'))
                        else:
                            node = cell.find(f"{q('is')}/{q('t')}")
                        self.assertEqual(node.text, expected)
                        self.assertEqual(node.get('{http://www.w3.org/XML/1998/namespace}space'),
                                         'preserve' if expected != expected.strip() else None)

    def test_ignored_namespace_and_formula_survive_literal_edit(self):
        original = E.fromstring(SHEET)
        changed = E.fromstring(patch_xml(SHEET, {'A1': 7}))
        self.assertEqual(changed.nsmap, original.nsmap)
        self.assertEqual(changed.get(MC + 'Ignorable'), 'xr xr2')
        self.assertEqual(changed.findtext(f'.//{q("c")}[@r="A1"]/{q("v")}'), '7')
        formula = changed.find(f'.//{q("c")}[@r="B1"]')
        self.assertEqual(formula.findtext(q('f')), 'A1+1')
        self.assertIsNone(formula.find(q('v')))

    def test_formula_override_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'overwrite a formula'):
            patch_xml(SHEET, {'B1': 7})

    def test_release_roundtrip_preserves_namespaces_formulas_and_other_parts(self):
        source = fresh_risk_workbook()
        original_hash = sha256(source.read_bytes()).digest()
        with TemporaryDirectory() as directory:
            destination = Path(directory) / 'case.xlsx'
            prepare_xlsx(source, destination, {'Inputs': {'D53': 100}})
            with ZipFile(source) as before, ZipFile(destination) as after:
                self.assertEqual(before.namelist(), after.namelist())
                parts = sheet_parts(before)
                xml_parts = set(parts.values()) | {'xl/workbook.xml'}
                for part in before.namelist():
                    with self.subTest(part=part):
                        if part not in xml_parts:
                            self.assertEqual(before.read(part), after.read(part))
                            continue
                        original = E.fromstring(before.read(part))
                        changed = E.fromstring(after.read(part))
                        self.assertEqual(changed.nsmap, original.nsmap)
                        for node in changed.iter():
                            for prefix in node.get(MC + 'Ignorable', '').split():
                                self.assertIn(prefix, node.nsmap)
                        self.assertEqual(
                            [(f.text, dict(f.attrib)) for f in original.iter(q('f'))],
                            [(f.text, dict(f.attrib)) for f in changed.iter(q('f'))],
                        )
                        if part in parts.values():
                            self.assertFalse(changed.findall(f'.//{q("c")}[{q("f")}]/'+q('v')))
                sheet, address = input_order.literal_location('D53', ordered=input_order.SHEET in parts)
                inputs = E.fromstring(after.read(parts[sheet]))
                self.assertEqual(inputs.findtext(f'.//{q("c")}[@r="{address}"]/{q("v")}'), '100')
            self.assertEqual(sha256(source.read_bytes()).digest(), original_hash)

    def test_macro_enabled_input_uses_the_xlsx_exported_by_calc(self):
        from workbook_recalc import recalculate
        with TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / 'test.xlsm'
            source.touch()
            output = base / 'result'
            output.mkdir()
            exported = output / 'test.xlsx'
            def run_calc(*args, **kwargs):
                with ZipFile(exported, 'w') as result:
                    result.writestr('[Content_Types].xml', '<Types/>')
                return SimpleNamespace(returncode=0)
            with patch('workbook_recalc.subprocess.run', side_effect=run_calc):
                self.assertEqual(recalculate(source, output, base / 'profile', 'soffice', 30), exported)

    def test_fixture_cannot_replace_its_source(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'case.xlsx'
            source.write_bytes(b'original')
            alias = Path(directory) / 'linked-case.xlsx'
            alias.hardlink_to(source)
            for destination in (source, alias):
                with self.subTest(destination=destination.name), self.assertRaisesRegex(ValueError, 'separate destination'):
                    prepare_xlsx(source, destination, {})
            self.assertEqual(source.read_bytes(), b'original')


class NoStateTaxSetupTests(unittest.TestCase):
    """The synthetic tax setup removes every state's income tax from the shared state table."""

    def test_every_state_rate_in_the_shared_table_is_zero_under_the_setup(self) -> None:
        """Each bracket and surtax rate of each state resolves to 0 after the common overrides."""
        overrides = COMMON['Tax_Tables']
        numbers = state_tax_table.row_numbers()
        rates = [row for row in state_tax_table.rows() if row.name.startswith('Bracket rate') or row.name == 'Surtax rate']
        self.assertEqual(len(rates), 11)
        for row in rates:
            for state, column in state_tax_table.STATE_COLUMNS.items():
                value = row.value(state)
                with self.subTest(row=row.name, state=state):
                    if isinstance(value, str) and value.startswith('='):
                        self.assertEqual(overrides.get(value.removeprefix('=').replace('$', '')), 0)
                    elif value:
                        self.assertEqual(overrides.get(f'{column}{numbers[row.name]}'), 0)

    def test_the_recorded_fixture_files_carry_the_setup(self) -> None:
        """Phase 1, 2 and 3 fixtures apply the same state-table zeros as the generator."""
        root = Path(__file__).resolve().parent
        for phase in (1, 2, 3):
            with self.subTest(phase=phase):
                recorded = json.loads((root / f'phase{phase}-fixtures.json').read_text())['common_overrides']['Tax_Tables']
                for address, value in COMMON['Tax_Tables'].items():
                    if value == 0:
                        self.assertEqual(recorded.get(address), 0, address)


if __name__ == '__main__':
    unittest.main()
