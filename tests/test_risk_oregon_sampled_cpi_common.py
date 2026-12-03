"""Check certified Oregon CPI funding in the actual common trial ledgers."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from funding_search import ROWS
from model_plan import _arguments
from package_macro import package_macro
import test_risk_oregon_sampled_cpi_automatic as automatic
from test_risk_oregon_sampled_cpi_automatic import SHEET, fixture, kansas, oregon
from test_risk_oregon_sampled_cpi_comparison import assert_readable_preview
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-sampled-cpi-common'


class OregonSampledCpiCommonTests(TestCase):
    def test_separate_common_option(self) -> None:
        """Keep the common ledger preview distinct from standalone automatic cash."""
        args=_arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(args.test_ordered_oregon_sampled_cpi_common)
        self.assertFalse(args.test_ordered_oregon_sampled_cpi_automatic)

    def reconcile(self, book: Workbook, label: str) -> None:
        """Match the real fiscal and payment cells to the independently verified view."""
        automatic.OregonAutomaticSampledCpiTests().reconcile(book,label,common=True)
        self.assertEqual(book['Summary']['K22'].value,'Market risk is unavailable in this preview.')
        self.assertEqual(book['Trial_Inputs']['B137'].value,'Joint' if label=='joint' else 'Single')
        self.assertEqual(book['Trial_Inputs']['B97'].value,2 if label=='joint' else 1)
        for col,row in (('B',6),('C',7)):
            view=book[SHEET]
            fields = {
                'Trial_Projection':{'G':9,'V':17,'W':18,'AT':22,'AV':23,'BC':26,'BD':26,'BE':27},
                'Trial_Cash_Flow': {
                    'H': 28, 'I': 29, 'AB': 12, 'AC': 19, 'N': 33, 'O': 30, 'P': 32, 'Q': 31, 'AX': 20,
                    'F': 37, 'AR': 38,
                },
                'Trial_Healthcare':{'M':13,'N':14,'O':11},
            }
            for name,sequence in fields.items():
                for column,result in sequence.items():
                    self.assertAlmostEqual(book[name][f'{column}{row}'].value,view[f'{col}{result}'].value,
                                           places=7,msg=f'{label} {name}!{column}{row}')
            projection=book['Trial_Projection']
            cash=book['Trial_Cash_Flow']
            self.assertEqual(cash[f'AM{row}'].value,'OK')
            self.assertEqual(cash[f'L{row}'].value, view[f'{col}39'].value)
            self.assertAlmostEqual(cash[f'D{row}'].value, view[f'{col}15'].value + view[f'{col}38'].value, places=7)
            deduction=33200 if label=='joint' else 16600
            self.assertAlmostEqual(projection[f'AL{row}'].value,deduction*view[f'{col}10'].value,places=7)
            self.assertAlmostEqual(projection[f'AK{row}'].value,view[f'{col}12'].value+view[f'{col}18'].value,places=7)
            funding=book['Trial_Funding_Calc']
            final=1+(row-5)*ROWS
            for column,result in {'D':16,'H':17,'I':18,'X':22,'Y':23,'Z':25,'AB':19}.items():
                self.assertAlmostEqual(funding[f'{column}{final}'].value,view[f'{col}{result}'].value,
                                       places=7,msg=f'{label} Trial_Funding_Calc!{column}{final}')

    def withheld(self, book: Workbook) -> None:
        """Drop both ledgers and the selected view without a fresh Oregon scope."""
        automatic.OregonAutomaticSampledCpiTests().withheld(book)
        self.assertEqual(book['Trial_Inputs']['B70'].value,0)
        for row in (6,7):
            for key in ('V','W','AV','BC','BD','BE'):
                self.assertIsNone(book['Trial_Projection'][f'{key}{row}'].value)

    @skipUnless(oregon.SOFFICE,'LibreOffice verifies the live common funding rows')
    def test_live_common_funding_and_refusal(self) -> None:
        """Verify both households, peer-state isolation and active coverage invalidation."""
        with TemporaryDirectory(prefix='oregon-common-cpi-') as directory:
            root=Path(directory)
            source=oregon.build(root/'build',OPTION)
            assert_readable_preview(self, source, SHEET)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            cases={label:fixture(label) for label in ('single','joint','fractional','cash-funded','shortfall')}
            cases['crossing']=fixture('single')
            cases['crossing']['Inputs']['E52']=20800
            cases['neighbor']=kansas.fixture(kansas.SINGLE)
            with ThreadPoolExecutor(max_workers=2) as pool:
                saved={label:pool.submit(oregon.calculate,source,root,label,edits,compact=False)
                       for label,edits in cases.items()}
                for label,task in saved.items():
                    with self.subTest(label=label),Workbook(task.result()) as book:
                        scan_errors(book)
                        if label=='crossing':
                            self.withheld(book)
                        elif label=='neighbor':
                            tables,_=kansas.references()
                            kansas.check_settlement(self,book,tables,kansas.SINGLE)
                            self.assertIsNone(book[SHEET]['B16'].value)
                        else:
                            self.reconcile(book,label)
            stale=oregon.calculate(saved['joint'].result(),root,'stale',{'State Details':{'E8':None}},compact=False)
            with Workbook(stale) as book:
                scan_errors(book)
                self.withheld(book)
