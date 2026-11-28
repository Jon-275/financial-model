"""Check the opt-in Single workbook schema without recalculating the risk grid."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import input_validation
import workbook_protection


class SingleProfileWorkbookAuthoring(unittest.TestCase):
    @classmethod
    def compile_plan(cls, *, diagnostic):
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'plan.json'
            command = [
                sys.executable, str(ROOT / 'tools/model_plan.py'),
                str(ROOT / 'workbook/build-template.xlsx'), str(output),
            ]
            if diagnostic:
                command.append('--test-single-filing-profile')
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise AssertionError(result.stderr)
            return json.loads(output.read_text())['cells']

    @classmethod
    def setUpClass(cls):
        cls.legacy = cls.compile_plan(diagnostic=False)
        cls.diagnostic = cls.compile_plan(diagnostic=True)

    def test_single_diagnostic_is_absent_from_default_build(self):
        self.assertNotIn('B137', self.legacy['Inputs'])
        self.assertNotIn('CH5', self.legacy['Projection'])
        self.assertIn('Review risk assumptions', self.legacy['Market_Paths']['AL3'])

    def test_household_and_tax_filing_use_separate_annual_cells(self):
        inputs = self.diagnostic['Inputs']
        self.assertEqual([inputs[f'{column}137'] for column in 'DEF'], ['Joint'] * 3)
        self.assertEqual(inputs['B137'], '=INDEX($D$137:$F$137,1,$B$4)')
        self.assertIn('EXACT(B137,"Joint")', inputs['B71'])
        self.assertIn('EXACT(B137,"Single")', inputs['B71'])
        self.assertIn('ISFORMULA(D137)', inputs['B71'])
        self.assertIn('B97<>1', inputs['B71'])
        self.assertIn('B121<>1', inputs['B71'])
        annual = self.diagnostic['Projection']
        self.assertIn('"Single","Joint"', annual['CH5'])
        self.assertIn('"Survivor","Joint"', annual['CH6'])
        self.assertIn('IF(CH5="Joint","MFJ","Single")', annual['F5'])
        self.assertIn('IF(CH6="Single",0,D5+1)', annual['D6'])
        self.assertIn('CH6="Survivor",Inputs!$B$55,Inputs!$B$44', annual['N6'])
        self.assertIn('CH6="Survivor",Inputs!$B$56,1', annual['AW6'])

    def test_solo_account_and_healthcare_behavior(self):
        roth = self.diagnostic['Roth_Access']
        self.assertIn('IF(Projection!$CH$5="Single",1,Inputs!$B$90)', roth['D5'])
        self.assertIn('IF(Projection!$CH$5="Single",0,Inputs!$B$92)', roth['O5'])
        self.assertIn('IF(Projection!$CH$6<>"Joint",1,Inputs!$B$91)', roth['Y6'])
        health = self.diagnostic['Healthcare']
        self.assertIn('Projection!$CH$6<>"Joint","Not covered"', health['E6'])
        self.assertIn('Projection!$CH$6="Survivor"', health['P6'])
        self.assertIn('Projection!$CH$6<>"Joint",Tax_Tables!$B$214', health['O6'])
        self.assertIn('Projection!$CH$6="Single","Single"', health['Z6'])
        self.assertIn('Projection!$F$6', health['Z8'])

    def test_diagnostic_cannot_run_the_legacy_native_trial(self):
        self.assertIn('disabled', self.diagnostic['Market_Paths']['AL3'])
        self.assertEqual(self.diagnostic['Trial_Inputs']['B70'], '=0')
        self.assertEqual(self.diagnostic['Trial_Projection']['CH4'], 'Living costs before temporary cuts')
        self.assertEqual(self.diagnostic['Trial_Projection']['CH6'], self.legacy['Trial_Projection']['CH6'])

    def test_input_profile_validation_and_protection_are_opt_in(self):
        namespace = workbook_protection.X
        root = etree.Element(namespace + 'worksheet')
        data = etree.SubElement(root, namespace + 'sheetData')
        row = etree.SubElement(data, namespace + 'row', r='137')
        cell = etree.SubElement(row, namespace + 'c', r='B137')
        etree.SubElement(cell, namespace + 'f').text = 'INDEX($D$137:$F$137,1,$B$4)'
        self.assertTrue({'D137', 'E137', 'F137'} <= workbook_protection._entry_cells('Inputs', root))
        self.assertNotIn('B137', workbook_protection._entry_cells('Inputs', root))
        input_validation.apply('Inputs', root, with_single_filing_profile=True)
        rule = root.find(f'.//{namespace}dataValidation[@sqref="D137:F137"]')
        self.assertIsNotNone(rule)
        self.assertEqual(rule.get('errorStyle'), 'stop')
        self.assertIn('ISFORMULA(D137)', rule.findtext(namespace + 'formula1'))


if __name__ == '__main__':
    unittest.main()
