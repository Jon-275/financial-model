"""Check the sampled Oregon worksheet against actual price and funding observations."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from xml.etree import ElementTree
from zipfile import ZipFile

from model_plan import _arguments
from package_macro import package_macro
from risk_engine.oregon_actual_paths import MarketYear
from state_catalog import ORDERED_OREGON_SAMPLED_CPI_SCHEMA
from test_risk_oregon_live_trial import entered, kansas, oregon
from test_risk_oregon_variable_cpi import OregonVariableCpiTests as _Reference
from xlsx_read import Workbook, q, scan_errors, sheet_parts


OPTION = '--test-ordered-oregon-sampled-cpi-comparison'
SHEET = 'Oregon CPI Comparison'
CASES = {'single': ('Single',19000,(32579,33206)), 'joint': ('MFJ',31250,(386227,181612))}


def assert_readable_preview(
    unit: TestCase, source: Path, sheet: str, widths: tuple[str, ...] = ('40', '24', '24'),
) -> None:
    """Reserve space for the result labels and the figures they describe."""
    with ZipFile(source) as archive:
        worksheet = ElementTree.fromstring(archive.read(sheet_parts(archive)[sheet]))
    columns = {node.get('min'): node.get('width') for node in worksheet.iter(q('col'))}
    unit.assertEqual(tuple(columns.get(str(column)) for column in range(1, len(widths) + 1)), widths)


def fixture(label: str) -> dict:
    """Use a real fixed-policy seeded inspection and typed proposed cents."""
    filing, living, requests = CASES[label]
    inputs,_ = entered(oregon.SINGLE if filing=='Single' else oregon.JOINT,living,4)
    inputs['Risk_Settings'].update(B29=4,B30=2026,B31=0,B32=1,B33=.015,B34=.5,B35=-.02,B36=.10)
    inputs[SHEET] = dict(zip(('B5','C5'),requests,strict=True))
    return inputs


class OregonSampledCpiComparisonTests(TestCase):
    def test_distinct_workbook_option(self) -> None:
        """Keep the fixed CPI and Medicare identities separately reproducible."""
        args = _arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(args.test_ordered_oregon_sampled_cpi_comparison)
        self.assertFalse(args.test_ordered_oregon_kansas_live_trial)
        self.assertFalse(args.test_ordered_oregon_kansas_live_medicare)

    def reconcile(self, book: Workbook, label: str) -> None:
        """Price each actual observed year and verify distinct price operands."""
        filing,living,requests=CASES[label]
        oracle=_Reference()
        oracle.setUpClass()
        plan,_=oracle.fixture.plan(filing)
        if filing=='MFJ':
            plan=replace(plan,dated_cash=tuple(replace(step,required_spending=step.required_spending+Decimal(750))
                                               for step in plan.dated_cash))
        rates=book['Market_Paths']
        market=tuple(MarketYear(year,rates[f'F{row}'].value,tuple(rates[f'{key}{row}'].value for key in ('AA','AB','AC','AD')))
                     for row,year in ((7,2027),(8,2028)))
        wanted=oracle.observe(plan,3)
        for actual,expected in zip(market,wanted,strict=True):
            self.assertAlmostEqual(actual.inflation,expected.inflation,places=13)
            self.assertEqual(actual.returns,(0,0,0,0))
        self.assertNotEqual(market[0].inflation,market[1].inflation)
        expected=oracle.settle(plan,market)
        sheet=book[SHEET]
        self.assertEqual(sheet['B3'].value,'Ready')
        self.assertEqual(book['Risk_Trials']['C7'].value,0)
        self.assertNotEqual(rates['AL3'].value,'OK')
        self.assertEqual(book['Trial_Inputs']['B70'].value,0)
        self.assertIsNone(book['Trial_Projection']['W7'].value)
        brokerage,ira=plan.opening_brokerage,plan.opening_ira
        for col,rank,row,obs,facts in zip('BC',requests,expected,market,plan.dated_cash,strict=True):
            funding=row.funding
            price=row.sampled_cpi
            self.assertIsNotNone(price)
            amounts={
                7:row.year,8:obs.inflation,9:price.price_index,10:price.federal_index,11:price.marketplace_guideline,
                12:facts.ordinary*Decimal(float(price.price_index)),13:facts.actual_covered_premium*Decimal(float(price.price_index)),
                14:facts.benchmark_premium*Decimal(float(price.price_index)),15:facts.required_spending*Decimal(float(price.price_index)),
                16:rank/100,17:row.quote.exact_brokerage_draw,18:row.quote.exact_traditional_draw,19:price.premium_credit,
                20:row.retirement_credit.credit,21:funding.tax.tax_due-funding.tax.oregon.income_tax,
                22:funding.tax.oregon.income_tax,23:funding.tax.tax_due,25:funding.margin,
                26:row.closing_brokerage,27:row.closing_ira,28:brokerage,29:ira,30:row.unpaid_tax,31:row.unpaid_spending,
                32:facts.required_spending*Decimal(float(price.price_index)),33:funding.tax.tax_due,
            }
            for index,value in amounts.items():
                self.assertAlmostEqual(sheet[f'{col}{index}'].value,float(value),places=7,msg=f'{label} {col}{index}')
            self.assertLess(sheet[f'{col}24'].value,-.00001)
            self.assertGreater(sheet[f'{col}25'].value,.00001)
            self.assertGreater(sheet[f'{col}20'].value,0)
            self.assertGreater(sheet[f'{col}21'].value,0)
            brokerage,ira=row.closing_brokerage,row.closing_ira

    def withheld(self, book: Workbook) -> None:
        """Keep the live comparison blank when either mathematical proof fails."""
        self.assertNotEqual(book[SHEET]['B3'].value,'Ready')
        self.assertEqual(book['Risk_Trials']['C7'].value,0)
        self.assertTrue(all(book[SHEET][f'{col}{row}'].value is None for col in 'BC' for row in range(7,34)))

    @skipUnless(oregon.SOFFICE,'LibreOffice verifies the real sampled Oregon workbook')
    def test_actual_observations_and_changed_proposal(self) -> None:
        """Reconcile both households, adjacent requests and a live coverage edit."""
        with TemporaryDirectory(prefix='oregon-sampled-cpi-') as directory:
            root=Path(directory)
            source=oregon.build(root/'build',OPTION)
            assert_readable_preview(self,source,SHEET)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            samples={label:fixture(label) for label in CASES}
            samples.update(
                early=samples['single'] | {SHEET:{'B5':32579,'C5':33205}},
                late=samples['joint'] | {SHEET:{'B5':386228,'C5':181612}},
                neighbor=kansas.fixture(kansas.SINGLE),
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks={case:pool.submit(oregon.calculate,source,root,case,edits,compact=False)
                       for case,edits in samples.items()}
                for label,task in tasks.items():
                    with self.subTest(label=label),Workbook(task.result()) as book:
                        scan_errors(book)
                        if label in CASES:
                            self.reconcile(book,label)
                        elif label=='neighbor':
                            tables,_=kansas.references()
                            kansas.check_annual(self,book,tables,kansas.SINGLE,schema=ORDERED_OREGON_SAMPLED_CPI_SCHEMA)
                            self.assertIsNone(book[SHEET]['B7'].value)
                        else:
                            self.withheld(book)
            stale=oregon.calculate(tasks['single'].result(),root,'stale',{'State Details':{'E8':None}},compact=False)
            with Workbook(stale) as book:
                scan_errors(book)
                self.withheld(book)
