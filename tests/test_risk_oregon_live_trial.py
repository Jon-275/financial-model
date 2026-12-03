"""Check direct ordered Oregon trial prices and dormant neighbor paths."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from package_macro import package_macro
from state_catalog import ORDERED_SHARED_OR_KS_TRIAL_SCHEMA
from test_risk_oregon_live_annual import SHEET, kansas, oregon, oregon_case
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-kansas-live-trial'
DETAIL = 'Oregon Trial Detail'
BASE_RATE = Decimal('.01')


def entered(sample: oregon.Sample, spending: int, code: int, *, income: int | None = None) -> tuple[dict, oregon.Sample]:
    """Populate the current editor with no staged or archived worksheets."""
    edits, sample = oregon_case(sample,spending,income=income)
    edits['Risk_Trials'] = {'B3':code}
    edits['Risk_Settings'] = {'B31':0,'B32':0}
    if code == 2001:
        edits['Risk_Settings'].update(B5=1,B14=-.2)
        for column, held in (('B',29),('C',26)):
            edits['Asset_Allocation'].update({f'{column}{row}':int(row==held) for row in range(26,31)})
    return edits,sample


class SharedOregonLiveTrialTests(TestCase):
    def test_distinct_trial_identity(self) -> None:
        """Keep the annual-only and selected trial modes separately callable."""
        options = _arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(options.test_ordered_oregon_kansas_live_trial)
        self.assertFalse(options.test_ordered_oregon_kansas_live_annual)

    def reconcile(self, book: Workbook, sample: oregon.Sample, code: int) -> None:
        """Price the cash independently, then apply the first-year IRA return."""
        rate = Decimal('.04') if code == 2201 else BASE_RATE
        annual_return = (Decimal('-.2'),Decimal(0)) if code == 2001 else (Decimal(0),Decimal(0))
        nominal = tuple(tuple(float(Decimal(str(v))*((1+rate)/(1+BASE_RATE))**year) for v in year_values[:4])
                        +(year_values[4],) for year,year_values in enumerate(sample.yearly,1))
        priced = replace(sample,yearly=nominal)
        oracle = oregon.OregonOrderedCombinedIntakeTests()
        oracle.setUpClass()
        self.assertEqual(book['Risk_Trials']['C7'].value,1)
        self.assertEqual(book['Funding_Path_Data']['C7'].value,1)
        self.assertEqual(book['Funding_Path_Data']['D7'].value,2026)
        self.assertEqual(book[DETAIL]['B3'].value,'Ready')
        self.assertEqual(book[SHEET]['B2'].value,'Current')
        self.assertEqual(book['Trial_Inputs']['B70'].value,3)
        for row, numbers in enumerate(oracle.expected_years(priced,first_year_inflation=float(rate),
                                                           ira_returns=annual_return),6):
            detail = book[DETAIL]
            rates = {'B':float(rate),'C':float(annual_return[row-6])}
            fields = {'A':6,'D':5,'E':30,'F':34,'G':13,'H':15,'I':17,'K':22,'L':23,'M':32,'N':35,'O':14,'P':36}
            for column, value in ({col:numbers[index] for col,index in fields.items()} | rates
                                  | {'J':float(numbers[19])+float(numbers[21])}).items():
                actual = detail[f'{column}{row}'].value
                if isinstance(value,str):
                    self.assertEqual(actual,value,f'{column}{row}')
                else:
                    self.assertAlmostEqual(actual,value,places=6,msg=f'{column}{row}')
            self.assertEqual(book['Trial_Cash_Flow'][f'AM{row}'].value,'OK')
            self.assertEqual(book['Trial_Projection'][f'BE{row}'].value,detail[f'N{row}'].value)
            if code == 1:
                for sheet, fields in (('Projection','V W AT AV BD BE'),('Cash_Flow','AC M N O P Q')):
                    for field in fields.split():
                        self.assertAlmostEqual(book[sheet][f'{field}{row}'].value,
                            book[f'Trial_{sheet}'][f'{field}{row}'].value,places=6,msg=f'{sheet}!{field}{row}')

    @skipUnless(oregon.SOFFICE,'LibreOffice verifies ordered Oregon live trial calculation')
    def test_actual_trial_cash_and_fail_closed_paths(self) -> None:
        """Reconcile real trial input overrides and scan full saved workbooks."""
        with TemporaryDirectory(prefix='oregon-kansas-live-trial-') as directory:
            root = Path(directory)
            source = oregon.build(root/'mode',OPTION)
            with Workbook(source) as authored:
                for cell in ('AH8','AI8'):
                    formula = authored['Market_Paths'][cell].formula or ''
                    self.assertTrue(formula.startswith('IF(IF(EXACT(Inputs!$B$136,"OR"),'),cell)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            single, first = entered(oregon.SINGLE,19_000,1)
            joint, second = entered(oregon.JOINT,30_500,1)
            upper, upper_reference = entered(replace(oregon.SINGLE,ira=65_000),52_000,2201,income=31_000)
            loss, loss_reference = entered(oregon.JOINT,30_500,2001)
            partial = loss | {'Inputs':loss['Inputs'] | {'E26':20_000.0126}}
            missing = joint | {'State Details':joint['State Details'] | {'E9':None}}
            unsupported = single | {'Risk_Trials':{'B3':2205}}
            late = entered(replace(oregon.SINGLE,ira=65_000),19_000,1)[0]
            late['Inputs']['E88'] = 63
            held_assets = joint | {
                'Inputs': joint['Inputs'] | {'E15': 3, 'E16': 3},
                'Asset_Allocation': kansas.ASSETS | {'B9': 0} | {
                    f'{sleeve}{row}': int(row == 47) for sleeve in 'BC' for row in range(44,49)
                },
            }
            active_return = held_assets | {'Asset_Allocation': held_assets['Asset_Allocation'] | {'B9': .01}}
            texas = kansas.fixture(kansas.SINGLE) | {'Inputs': kansas.SINGLE | {'D136': 'TX'}}
            cases = (
                ('single',single,first,1),('joint',joint,second,1),('price',upper,upper_reference,2201),
                ('loss',loss,loss_reference,2001),('partial-carry',partial,None,2001),
                ('missing',missing,None,1),('unsupported',unsupported,None,2205),
                ('late',late,None,1),('held-assets',held_assets,second,1),('active-return',active_return,None,1),
                ('kansas',kansas.fixture(kansas.SINGLE),None,1),('texas',texas,None,1),
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                files = [pool.submit(oregon.calculate,source,root,label,edits,compact=False)
                         for label,edits,_,_ in cases]
                for (label,_,sample,code), pending in zip(cases,files,strict=True):
                    with self.subTest(case=label), Workbook(pending.result()) as book:
                        scan_errors(book)
                        self.assertNotIn('Oregon Credit Quote',book.parts)
                        self.assertNotIn('Oregon Annual Settlement',book.parts)
                        if sample is not None:
                            self.reconcile(book,sample,code)
                            if label == 'price':
                                self.assertEqual(book['Oregon Trial 2027']['V1'].value,400)
                                self.assertEqual(book['Oregon Trial 2027']['V3'].value,True)
                                self.assertGreater(book['Oregon Trial 2027']['B7'].value,book['Oregon Shared 2027']['B7'].value)
                        elif label == 'texas':
                            self.assertEqual(book['Market_Paths']['J3'].value,'OK')
                            self.assertEqual(book['Risk_Trials']['C7'].value,1)
                            self.assertEqual(book['Funding_Path_Data']['C7'].value,1)
                            self.assertIsNone(book['Oregon Trial 2027']['B14'].value)
                            self.assertIsInstance(book['Market_Paths']['AH8'].value,(int,float))
                            threshold = book['Risk_Settings']['B6'].value * book['Projection']['BH6'].value
                            self.assertGreater(threshold,0)
                            self.assertAlmostEqual(book['Market_Paths']['AI8'].value,threshold,places=6)
                        else:
                            self.assertEqual(book['Risk_Trials']['C7'].value,0)
                            self.assertEqual(book['Funding_Path_Data']['C7'].value,0)
                            self.assertIsNone(book['Funding_Path_Data']['D7'].value)
                            for row in (6,7):
                                self.assertTrue(all(book[DETAIL][f'{column}{row}'].value is None
                                                    for column in 'ABCDEFGHIJKLMNOP'))
                            if label == 'kansas':
                                tables,_ = kansas.references()
                                kansas.check_annual(self,book,tables,kansas.SINGLE,schema=ORDERED_SHARED_OR_KS_TRIAL_SCHEMA)
                                self.assertIsNone(book['Oregon Trial 2027']['B7'].value)
                            elif label == 'partial-carry':
                                self.assertEqual(book['Market_Paths']['J3'].value,'OK')
                                self.assertEqual(book['Oregon Trial 2027']['B6'].value,'Funded')
                                self.assertIsNone(book['Trial_Projection']['BE6'].value)
                                for cell in ('AH8','AI8'):
                                    self.assertIsNone(book['Market_Paths'][cell].value)
                                self.assertIsNone(book['Trial_Projection']['BH6'].value)
                                self.assertEqual(book['Trial_Cash_Flow']['AM6'].value,'Review')
                                self.assertIsNone(book['Oregon Trial 2028']['B7'].value)
