"""Check automatic Oregon funding against the actual sampled price path."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from package_macro import package_macro
from risk_engine.oregon_actual_paths import MarketYear
from state_catalog import ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA
from test_risk_oregon_sampled_cpi_comparison import (
    SHEET as PROPOSALS, assert_readable_preview, fixture as comparison_fixture,
)
from test_risk_oregon_live_trial import kansas, oregon
from test_risk_oregon_variable_cpi import OregonVariableCpiTests as _Reference
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-sampled-cpi-automatic'
SHEET = 'Oregon CPI Funding'
CASES = {
    'single': ('single','100.0125',0,(325.79,332.06)),
    'joint': ('joint','250.0375',750,(3862.27,1816.12)),
    'fractional': ('single','277.145',0,(277.145,332.06)),
    'edited': ('single','100.0125',1,(327.08,333.38)),
    'cash-funded': ('single', '100.0125', -1000, (0, 0)),
    'shortfall': ('single', '100.0125', 0, (300.0125, 0)),
}


def fixture(label: str) -> dict:
    """Use the same seeded market control without entering proposed cents."""
    profile, brokerage, spend_delta, _ = CASES[label]
    edits = comparison_fixture(profile)
    edits.pop(PROPOSALS)
    edits['Inputs'].update(E25=float(brokerage),E51=float(brokerage),
                           E37=(19000 if profile=='single' else 30500)+spend_delta)
    if label == 'shortfall':
        edits['Inputs']['E26'] = 200
    return edits


class OregonAutomaticSampledCpiTests(TestCase):
    def test_separate_automatic_option(self) -> None:
        """Keep automatic certification and typed proposal authoring distinct."""
        options=_arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(options.test_ordered_oregon_sampled_cpi_automatic)
        self.assertFalse(options.test_ordered_oregon_sampled_cpi_comparison)

    def reconcile(self, book: Workbook, label: str, *, common: bool = False) -> None:
        """Check the independently selected amount, both credits and actual account carry."""
        profile, brokerage, spend_delta, requests = CASES[label]
        filing='Single' if profile=='single' else 'MFJ'
        ref=_Reference()
        ref.setUpClass()
        plan,_=ref.fixture.plan(filing)
        plan=replace(plan,opening_brokerage=Decimal(brokerage),
                     dated_cash=tuple(replace(row,required_spending=row.required_spending+Decimal(spend_delta))
                                      for row in plan.dated_cash))
        if label == 'shortfall':
            plan = replace(plan, opening_ira=Decimal(200))
        paths=book['Market_Paths']
        market=tuple(MarketYear(year,paths[f'F{row}'].value,
                                tuple(paths[f'{key}{row}'].value for key in ('AA','AB','AC','AD')))
                     for row,year in enumerate((2027,2028),7))
        expected=ref.settle(plan,market)
        self.assertEqual(book[SHEET]['B3'].value,'Ready')
        self.assertIsNone(book[SHEET]['B5'].value)
        self.assertIsNone(book[SHEET]['C5'].value)
        self.assertEqual(book['Risk_Trials']['C7'].value,0)
        self.assertEqual(book['Trial_Inputs']['B70'].value,3 if common else 0)
        if not common:
            self.assertIsNone(book['Trial_Projection']['W7'].value)
        self.assertNotEqual(paths['AL3'].value,'OK')
        for col,result,request in zip('BC',expected,requests,strict=True):
            funding, price = result.funding,result.sampled_cpi
            self.assertEqual(book[SHEET][f'{col}16'].value,request)
            self.assertEqual(funding.requested_draw,request)
            amounts={
                9:price.price_index,10:price.federal_index,11:price.marketplace_guideline,
                17:result.quote.exact_brokerage_draw,18:result.quote.exact_traditional_draw,
                19:price.premium_credit,20:result.retirement_credit.credit,
                22:funding.tax.oregon.income_tax,23:funding.tax.tax_due,
                25:funding.margin,26:result.closing_brokerage,27:result.closing_ira,
                30:result.unpaid_tax,31:result.unpaid_spending,
            }
            for row,amount in amounts.items():
                self.assertAlmostEqual(book[SHEET][f'{col}{row}'].value,float(amount),places=7,
                                       msg=f'{label} {col}{row}')
            prior_margin = book[SHEET][f'{col}24'].value
            status = 'Funded' if funding.funded else 'Unfunded'
            self.assertEqual(book[SHEET][f'{col}39'].value, status)
            if request or not funding.funded:
                self.assertLess(prior_margin, -.00001)
            else:
                self.assertGreater(prior_margin, .00001)
                self.assertEqual(prior_margin, book[SHEET][f'{col}25'].value)
        if label=='fractional':
            self.assertEqual(book[SHEET]['B17'].value,277.145)
            self.assertEqual(book[SHEET]['B18'].value,0)
        if label == 'shortfall':
            for column in 'BC':
                self.assertEqual(book[SHEET][f'{column}27'].value, 0)
            self.assertGreater(expected[0].unpaid_spending, 0)
            self.assertGreater(expected[1].unpaid_spending, expected[0].unpaid_spending)
            self.assertEqual(book[SHEET]['B31'].value, book[SHEET]['C38'].value)

    def withheld(self, book: Workbook) -> None:
        """Keep both results blank when the bounded proof cannot certify them."""
        self.assertNotEqual(book[SHEET]['B3'].value,'Ready')
        self.assertEqual(book['Risk_Trials']['C7'].value,0)
        self.assertTrue(all(book[SHEET][f'{column}{row}'].value is None
                            for row in range(7,34) for column in 'BC'))

    @skipUnless(oregon.SOFFICE,'LibreOffice checks the actual selected Oregon solver')
    def test_live_cases_and_refusals(self) -> None:
        """Recalculate whole workbooks including an edit to a previously verified plan."""
        with TemporaryDirectory(prefix='oregon-automatic-cpi-') as folder:
            root=Path(folder)
            source=oregon.build(root/'build',OPTION)
            assert_readable_preview(self,source,SHEET)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            cases={label:fixture(label) for label in ('single','joint','fractional','cash-funded','shortfall')}
            cases['crossing'] = fixture('single')
            cases['crossing']['Inputs']['E52'] = 20800
            cases['neighbor']=kansas.fixture(kansas.SINGLE)
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks={label:pool.submit(oregon.calculate,source,root,label,changes,compact=False)
                       for label,changes in cases.items()}
                for label,task in tasks.items():
                    with self.subTest(label=label),Workbook(task.result()) as book:
                        scan_errors(book)
                        if label in CASES:
                            self.reconcile(book,label)
                        elif label=='neighbor':
                            tables,_=kansas.references()
                            kansas.check_annual(self,book,tables,kansas.SINGLE,schema=ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA)
                            self.assertIsNone(book[SHEET]['B16'].value)
                        else:
                            self.withheld(book)
            edited=oregon.calculate(tasks['single'].result(),root,'edited',{'Inputs':{'E37':19001}},compact=False)
            with Workbook(edited) as book:
                scan_errors(book)
                self.reconcile(book,'edited')
            stale=oregon.calculate(edited,root,'stale',{'State Details':{'E8':None}},compact=False)
            with Workbook(stale) as book:
                scan_errors(book)
                self.withheld(book)
