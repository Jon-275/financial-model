"""Verify the combined retirement compiler and its closed attachment boundary."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import input_order
from native_funding_paths import SIGNATURE as FUNDING_SIGNATURE
from package_macro import package_macro
from package_model import paths, read, x
from shared_cash_native_source import RETIREMENT_SOURCE_ONLY, require_retirement_source_bytes
from test_risk_ordered_state_catalog_preflight import build
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_read import Workbook


OPTION = '--test-ordered-six-state-retirement-native-source'


class SixStateRetirementSourceTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Compile the same source that the release operator mounts."""
        temp = TemporaryDirectory(prefix='six-state-retirement-source-')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.source = build(cls.root/'build', OPTION)

    def test_authoring_keeps_general_and_prepared_routes_distinct(self) -> None:
        """Verify the physical scenario slots, dropdowns and closed native controls."""
        require_retirement_source_bytes(self.source.read_bytes())
        with Workbook(self.source) as workbook:
            self.assertEqual(workbook[input_order.SHEET]['B4'].value, 3)
            self.assertEqual(workbook['Market_Paths']['AL3'].value, RETIREMENT_SOURCE_ONLY)

            self.assertIn('Inputs!$B$70>=3',workbook[input_order.SHEET]['A3'].formula)
            for address in ('H49','H50'):
                self.assertIn('>=4',workbook['Oregon CPI Funding'][address].formula)
            for address, value in {
                'D7': 'Missouri Single', 'D136': 'MO', 'D137': 'Single',
                'E7': 'Missouri Joint', 'E136': 'MO', 'E137': 'Joint',
                'F7': 'Texas Single example', 'F136': 'TX', 'F137': 'Single',
                'F9': None, 'F11': 1,
            }.items():
                self.assertEqual(workbook[input_order.SHEET][input_order.ENTRIES[address]].value, value)
            spouse_age = input_order.ROWS[9]
            active_spouse = workbook[input_order.SHEET][f'B{spouse_age}'].formula
            self.assertTrue(active_spouse.startswith('IF(EXACT(Inputs!$B$137,"Joint"),'))
            self.assertIn('Inputs!B9', active_spouse)
            self.assertTrue(active_spouse.endswith(',"")'))
        with ZipFile(self.source) as archive:
            tabs = paths(archive)
            self.assertNotIn('Oregon Trial Detail',tabs)
            validations = {
                rule.get('sqref'): rule.findtext(x('formula1'))
                for rule in read(archive,tabs[input_order.SHEET]).iter(x('dataValidation'))
            }
            expected = {'D136':'"MO"', 'E136':'"MO"', 'D137':'"Single"', 'E137':'"Joint"',
                        'F136':'"CA,FL,TX,OR,KS"', 'F137':'"Joint,Single"'}
            for cell, literal in expected.items():
                self.assertEqual(validations[input_order.ENTRIES[cell]], literal)
            kansas = read(archive,tabs['State Details'])
            brokerage = [rule.findtext(x('formula1')) for rule in kansas.iter(x('dataValidation'))
                         if rule.get('sqref') == 'D19:F19']
            self.assertEqual(brokerage, ['"Yes,No"'])
        unapproved = self.root/'unexpected.xlsm'
        with self.assertRaises(ValueError):
            package_macro(self.source, unapproved)
        self.assertFalse(unapproved.exists())

    def test_assembler_rejects_replaced_receipts_or_missing_mount(self) -> None:
        """Require native selectors and qualification even with plausible cached data."""
        with self.assertRaisesRegex(ValueError,'required unmounted or assembled'):
            require_retirement_source_bytes(self.source.read_bytes(),mounted=True)
        for address, sheet, formula in (
            ('C7','Risk_Trials','1'), ('H7','Risk_Trials','100'),
            ('D7','Funding_Path_Data','2027'), (f'{FUNDING_SIGNATURE}7','Funding_Path_Data','"other plan"'),
            ('BB3','Market_Paths','"same results"'),
            ('H49','Oregon CPI Funding','TRUE()'),
        ):
            with self.subTest(sheet=sheet,address=address):
                edited = self.root/f'changed-{sheet}-{address}.xlsx'
                edit_state_cell(self.source,edited,address,formula=formula,sheet=sheet)
                with self.assertRaisesRegex(ValueError,f'{sheet}!{address}'):
                    require_retirement_source_bytes(edited.read_bytes())
