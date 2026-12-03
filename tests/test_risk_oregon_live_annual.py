"""Reconcile the versioned Oregon and Kansas live annual routes in one workbook."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from dataclasses import replace
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from model_plan import _arguments
from oregon_combined_credit_bound import SHEET
from package_macro import package_macro
from state_catalog import ORDERED_SHARED_OR_KS_LIVE_SCHEMA
import test_risk_oregon_combined_ordered_intake as oregon
import test_risk_shared_kansas_invested_annual as kansas
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-kansas-live-annual'


def oregon_case(sample: oregon.Sample, spending: int, *, income: int | None = None) -> tuple[dict, oregon.Sample]:
    """Use relocated state facts and independently priced annual inputs."""
    edits = sample.source_edits()
    ordinary = income if income is not None else 21_000 if sample.filing == 'Single' else 31_000
    edits['Inputs'].update(E37=spending, E52=ordinary, B132=.01, A75=None, B75=None, C75=None)
    details = edits['State Details']
    for row in range(17,21):
        details[f'E{row+5}'] = details.pop(f'E{row}')
    details.update(E17='No', E18=100, E19='No')
    prices = ((ordinary,spending+12_000,10_000,11_400,0),(ordinary,spending+12_000,12_000,13_000,1))
    if sample.filing == 'Single':
        prices = ((ordinary,spending+12_100,12_000,12_000,0),)*2
    years = tuple(tuple(float(Decimal(value)*Decimal('1.01')**offset) for value in year[:4])+(year[4],)
                  for offset,year in enumerate(prices,1))
    return edits,replace(sample,yearly=years)


class OrderedOregonKansasLiveTests(TestCase):
    def test_distinct_workbook_mode(self) -> None:
        """Freeze the workbook's new identity before composing either cash route."""
        options = _arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(options.test_ordered_oregon_kansas_live_annual)
        self.assertFalse(options.test_ordered_state_catalog_shared_combined_credit_trial)
        self.assertFalse(options.test_ordered_state_catalog_shared_combined_credit_upper)
        with redirect_stdout(StringIO()) as output, self.assertRaises(SystemExit) as exit_code:
            _arguments(('--help',))
        self.assertEqual(exit_code.exception.code, 0)
        for term in (OPTION, '133%', '400%'):
            self.assertIn(term, output.getvalue())

    def reconcile(self, book: Workbook, sample: oregon.Sample) -> None:
        """Compare common cash amounts with the independent Oregon tax model."""
        self.assertEqual(book[SHEET]['B2'].value,'Current')
        self.assertEqual(book['Inputs']['B147'].value,'OK')
        self.assertIsNone(book['Inputs']['B159'].value)
        self.assertEqual(book['Trial_Inputs']['B70'].value,0)
        self.assertEqual(book['Risk_Trials']['C7'].value,0)
        oracle = oregon.OregonOrderedCombinedIntakeTests()
        oracle.setUpClass()
        for row, amounts in enumerate(oracle.expected_years(sample),6):
            for sheet, fields in (
                ('Projection', {'V':30,'W':34,'AV':15,'BD':32,'BE':35}),
                ('Cash_Flow', {'AC':13,'AX':14,'N':17,'AS':19,'AT':21,'O':22,'Q':23}),
                ('Healthcare', {'R':13}),
            ):
                for column, index in fields.items():
                    self.assertAlmostEqual(book[sheet][f'{column}{row}'].value,float(amounts[index]),places=6)
            self.assertEqual(book['Cash_Flow'][f'L{row}'].value,amounts[5])
            self.assertEqual(book['Cash_Flow'][f'AM{row}'].value,'OK')

    @skipUnless(oregon.SOFFICE,'LibreOffice verifies both shared cash routes')
    def test_live_entries_and_dormant_banks(self) -> None:
        """Calculate both states from the real editor and refuse bad confirmations."""
        with TemporaryDirectory(prefix='oregon-kansas-live-') as directory:
            root = Path(directory)
            source = oregon.build(root/'mode',OPTION)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'blocked.xlsm',state_filing_preflight=True)
            with closing(load_workbook(source,read_only=True)) as raw:
                self.assertEqual(raw['State Details']['C22'].value,'Qualified IRA')
                self.assertEqual(raw['State Details']['H1'].value,raw['Inputs']['J1'].value)
                self.assertNotIn('Oregon Credit Quote',raw.sheetnames)
                self.assertNotIn('Oregon Annual Settlement',raw.sheetnames)
            with closing(load_workbook(source)) as raw:
                details = raw['State Details']
                self.assertTrue(all(not details[f'E{row}'].protection.locked for row in (17,18,19,22,23,24,25)))
                self.assertTrue(details['E21'].protection.locked)
                self.assertIn('D22:F22', str(details.data_validations))

            single, single_expected = oregon_case(oregon.SINGLE,19_000)
            joint, joint_expected = oregon_case(oregon.JOINT,30_500)
            edited, edited_expected = oregon_case(oregon.SINGLE,20_000)
            upper, upper_expected = oregon_case(replace(oregon.SINGLE,ira=65_000),52_000,income=31_000)
            upper['Risk_Trials'] = {'B3':1}
            missing = joint | {'State Details':joint['State Details'] | {'E24':None,'E19':62}}
            imprecise = single | {'Inputs': single['Inputs'] | {'E52': 21_000.0001}}
            ks = kansas.fixture(kansas.SINGLE)
            ks['State Details'].update(D22=0,D23=100,D24=100,D25=0)
            cases = (
                ('or-single',single,single_expected),
                ('or-joint',joint,joint_expected),
                ('or-spending',edited,edited_expected),
                ('or-upper',upper,upper_expected),
                ('or-age-alias',missing,None),
                ('or-indexed-precision',imprecise,None),
                ('ks-cash',ks,None),
                ('ks-classification',kansas.fixture(kansas.SINGLE,'No'),None),
            )
            tables, _ = kansas.references()
            with ThreadPoolExecutor(max_workers=2) as pool:
                pending = [pool.submit(oregon.calculate,source,root,name,edits,compact=False) for name,edits,_ in cases]
                for (name,_,expected), result in zip(cases,pending,strict=True):
                    with self.subTest(case=name), Workbook(result.result()) as book:
                        scan_errors(book)
                        if expected:
                            self.reconcile(book,expected)
                            if name == 'or-upper':
                                selected = book['Oregon Shared 2027']
                                self.assertEqual(selected['V1'].value,400)
                                self.assertEqual(selected['V3'].value,True)
                                self.assertEqual(selected['B11'].value,0)
                        elif name == 'or-age-alias':
                            self.assertNotEqual(book[SHEET]['B2'].value,'Current')
                            self.assertEqual(book['Report_Data']['Q2'].value,0)
                            self.assertIsNone(book['Projection']['W6'].value)
                        elif name == 'or-indexed-precision':
                            inputs = book[SHEET]
                            self.assertEqual([inputs[f'B{row}'].value for row in range(8, 12)], [True] * 4)
                            self.assertIsNone(inputs['B22'].value)
                            self.assertIsNone(inputs['C22'].value)
                            self.assertEqual(
                                inputs['B2'].value,
                                'Use confirmed prices that are exact to four decimals in both years',
                            )
                            self.assertEqual(book['Report_Data']['Q2'].value, 0)
                            self.assertIsNone(book['Projection']['W6'].value)
                        elif name == 'ks-cash':
                            self.assertEqual(book['Inputs']['B159'].value,'OK')
                            self.assertIsNone(book['Oregon Shared 2027']['B14'].value)
                            kansas.check_annual(self,book,tables,kansas.SINGLE,schema=ORDERED_SHARED_OR_KS_LIVE_SCHEMA)
                        else:
                            self.assertIn('brokerage tax facts',book['Inputs']['B159'].value)
                            self.assertIsNone(book['Oregon Shared 2027']['B14'].value)
                            self.assertEqual(book['Report_Data']['Q2'].value,0)
