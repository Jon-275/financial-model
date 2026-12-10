"""Exercise the state selector and market guard before running a desktop fixture."""

from unittest import TestCase
from json import loads
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory

from lxml import etree as ET
from openpyxl import Workbook

import input_validation
import state_tax_table
import state_catalog
import tax_policy
from package_macro import _require_compatible_layout
from risk_engine.scenario import workbook_has_state_catalog
from workbook_protection import _entry_cells


class OregonWorkbookAdmissionTests(TestCase):
    """Only the Oregon preview adds Oregon to the existing state options."""

    def test_dropdown_is_opt_in(self) -> None:
        """Keep the CA/FL and Oregon lists; the table-priced catalog lists the table's states."""
        for texas, oregon, expected in (
            (False, False, '"CA,FL"'),
            (True, False, state_tax_table.state_codes()),
            (True, True, '"CA,FL,TX,OR"'),
        ):
            with self.subTest(options=expected):
                root = ET.Element(input_validation.X + 'worksheet')
                input_validation.apply(
                    'Inputs', root, with_state_policy=True, with_multi_state_policy=True,
                    with_single_filing_profile=True, with_state_filing=True,
                    with_state_catalog=texas, with_oregon_preview=oregon,
                )
                rules = root.find(input_validation.X + 'dataValidations')
                by_address = {rule.get('sqref'): rule for rule in rules}
                states = by_address['D136:F136']
                self.assertEqual(states.get('type'), 'list')
                self.assertEqual(states.get('errorStyle'), 'stop')
                self.assertEqual(states.findtext(input_validation.X + 'formula1'), expected)
                self.assertEqual(by_address['D137:F137'].findtext(input_validation.X + 'formula1'),
                                 '"Joint,Single"')

    def test_selector_uses_oregon_status_before_displaying_a_result(self) -> None:
        """Use the same active state and qualification check for every scenario column."""
        cells = {}

        def put(sheet: str, address: str, value: str, style: str) -> None:
            """Capture the authored cell without formatting."""
            cells[sheet, address] = value

        tax_policy.configure_workbook_state_policy(
            put, with_single_filing_profile=True, with_multi_state_policy=True,
            with_state_filing=True, with_state_catalog=True, with_oregon_preview=True,
        )
        self.assertEqual(cells['Tax_Tables', 'B266'], state_catalog.OREGON_WORKBOOK_SCHEMA)
        self.assertEqual(cells['Tax_Tables', 'B273'], state_catalog.OREGON_POLICY.version)
        self.assertIn('EXACT($B$136,"OR")', cells['Inputs', 'B129'])
        self.assertIn('_xlfn.ISFORMULA($B$147)', cells['Inputs', 'B129'])
        self.assertNotIn('$B$142', cells['Inputs', 'B129'])
        self.assertIn('$D$136:$F$136', cells['Inputs', 'B136'])

    def test_market_packager_identifies_oregon_preview(self) -> None:
        """Recognize the preview even if the risk sheet is unavailable."""
        book = Workbook()
        book.create_sheet('Tax_Tables')['B266'] = state_catalog.OREGON_WORKBOOK_SCHEMA
        self.assertTrue(workbook_has_state_catalog(book))
        book['Tax_Tables']['B266'] = None
        book.create_sheet('Risk_Data')['Z2'] = state_catalog.OREGON_PREVIEW_SCHEMA
        self.assertTrue(workbook_has_state_catalog(book))
        with self.assertRaisesRegex(ValueError, 'legacy market runner'):
            _require_compatible_layout(book, multi_state_preflight=False)
        with self.assertRaisesRegex(ValueError, 'requires the native v6 workbook'):
            _require_compatible_layout(book, multi_state_preflight=False, state_catalog_preflight=True)

    def test_only_preview_exposes_oregon_payroll_inputs(self) -> None:
        """Unlock the per-worker input cells while retaining the calculated status."""
        namespace = input_validation.X
        root = ET.Element(namespace + 'worksheet')
        row = ET.SubElement(ET.SubElement(root, namespace + 'sheetData'), namespace + 'row')
        payroll = {f'{column}{number}' for column in 'DEF' for number in state_catalog.OREGON_PAYROLL_ROWS}
        self.assertFalse(payroll & _entry_cells('Inputs', root))
        status = state_catalog.OREGON_STATUS
        ET.SubElement(ET.SubElement(row, namespace + 'c', r=status), namespace + 'f').text = '"OK"'
        editable = _entry_cells('Inputs', root)
        self.assertLessEqual(payroll, editable)
        self.assertNotIn(status, editable)

    def test_final_household_compilation_keeps_oregon_payroll_in_cash(self) -> None:
        """The final household pass must preserve the wage debit and settlement links."""
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'oregon.json'
            run([executable, str(root / 'tools/model_plan.py'), '--test-oregon-annual-preview',
                 str(root / 'workbook/build-template.xlsx'), str(output)], check=True, capture_output=True)
            cells = loads(output.read_text())['cells']
        wage_cash = cells['Cash_Flow']['AN6']
        self.assertEqual(wage_cash.count('Oregon_Funding!$B$15'), 1)
        self.assertIn('AN6', cells['Cash_Flow']['AB6'])
        self.assertIn('Projection!$AV$6', cells['Cash_Flow']['M6'])
        self.assertIn('M6', cells['Cash_Flow']['N6'])
