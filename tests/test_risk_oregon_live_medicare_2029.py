"""Reconcile the exact cash handoff from Oregon Marketplace to Medicare."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from package_macro import package_macro
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.tax import TaxInputs
from state_catalog import ORDERED_SHARED_OR_KS_MEDICARE_SCHEMA
from test_risk_oregon_live_annual import SHEET, kansas, oregon, oregon_case
import test_risk_oregon_live_annual as shared
import test_risk_oregon_signed_funding as reference
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-kansas-live-medicare'
INDEX = Decimal('1.01')**3


def medicare_case(spending: int, ira: int, *, income: int = 21_000) -> tuple[dict, oregon.Sample]:
    """Use an age-62 opening, two pre-Medicare years, and full Medicare at 65."""
    edits, sample = oregon_case(replace(oregon.SINGLE,ira=ira),spending,income=income)
    edits['Inputs'].update(E53=65,E108=1800,E110=300)
    edits['State Details']['E27'] = 1
    edits['Risk_Trials'] = {'B3':1}
    return edits,sample


def expected_2029(sample: oregon.Sample, spending: int) -> dict[tuple[str,str], float | str]:
    """Independently settle the Medicare year from the prior cash return."""
    oracle = oregon.OregonOrderedCombinedIntakeTests()
    oracle.setUpClass()
    closing = list(oracle.expected_years(sample))[-1]
    brokerage, ira, unpaid_tax, unpaid_cost = (Decimal(str(closing[r])) for r in (32,35,22,23))
    year_tax = reference.OregonSignedFundingTests.tables.for_year(2029,.01,float(INDEX),'Single',65,0)
    forecast = OregonIndexedIncomeForecast(year=2029,observed_through_year=2026,cpi_u_average=Decimal('336.60'))
    pricer = OregonCandidatePricer(year=2029,filing_status='Single',federal_tax=year_tax,
        income=TaxInputs(0),primary_age=65,spouse_age=None,income_forecast=forecast,aca_actual=0,aca_benchmark=0,aca_fpl=0)
    expenses = (Decimal(spending)+2200)*INDEX
    cash = FundingInputs(cash_income=0,required_spending=float(expenses+unpaid_cost),hsa_paid=0,
        opening_tax_payable=float(unpaid_tax),taxable_available=float(brokerage),traditional_available=float(ira),
        roth_available=0,mandatory=0,headroom=0,opening_traditional=float(ira),basis_ratio=1,requested_conversion=0,
        order=1,conversion_allowed=False)
    facts = OregonIraFundingFacts(traditional_owner=1,primary_year_end_age=65,spouse_year_end_age=None,
                                 nonpension_household_income=0)
    selected = solve_oregon_ira_credit_funding(pricer,cash,facts)
    draw = selected.funding
    drawn_brokerage, drawn_ira, current_tax = map(oregon.money,(draw.taxable_draw,draw.traditional_draw,draw.tax.tax_due))
    available = drawn_brokerage+drawn_ira
    tax_paid = min(available,current_tax+unpaid_tax)
    expenses_paid = min(available-tax_paid,expenses+unpaid_cost)
    self_financed = available-tax_paid-expenses_paid
    return {
        ('Projection','V8'):float(drawn_brokerage),('Projection','W8'):float(drawn_ira),
        ('Projection','AT8'):draw.tax.oregon.income_tax,('Projection','AV8'):draw.tax.tax_due,
        ('Projection','BD8'):float(brokerage+self_financed-drawn_brokerage),('Projection','BE8'):float(ira-drawn_ira),
        ('Cash_Flow','L8'):'Funded' if draw.funded else 'Unfunded',('Cash_Flow','AM8'):'OK',
        ('Cash_Flow','N8'):float(tax_paid),('Cash_Flow','O8'):float(unpaid_tax+current_tax-tax_paid),
        ('Cash_Flow','Q8'):float(unpaid_cost+expenses-expenses_paid),('Cash_Flow','AX8'):selected.retirement_credit.credit,
        ('Cash_Flow','F8'):float(unpaid_tax),('Cash_Flow','AR8'):float(unpaid_cost),
        ('Healthcare','D8'):'Medicare',('Healthcare','F8'):float(2100*INDEX),
        ('Healthcare','L8'):0.,('Healthcare','R8'):0.,('Healthcare','P8'):float(2200*INDEX),
    }


class OregonMedicareContinuationTests(TestCase):
    def test_distinct_annual_identity(self) -> None:
        """Require a separate compiler identity for the extra year."""
        options = _arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(options.test_ordered_oregon_kansas_live_medicare)
        self.assertFalse(options.test_ordered_oregon_kansas_live_annual)

    @skipUnless(oregon.SOFFICE,'LibreOffice verifies the complete Oregon continuation workbook')
    def test_medicare_handoff_and_refusals(self) -> None:
        """Price age 65 from the actual prior cash ledgers and withhold invalid routes."""
        with TemporaryDirectory(prefix='oregon-medicare-2029-') as directory:
            root = Path(directory)
            source = oregon.build(root/'build',OPTION)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            funded, funded_reference = medicare_case(18_000,35_000)
            short, short_reference = medicare_case(19_000,15_000)
            fractional, fractional_reference = medicare_case(21_000,35_000)
            arrears, arrears_reference = medicare_case(21_000,6_000)
            missing = funded | {'Inputs':funded['Inputs'] | {'E108':None}}
            part_year = funded | {'State Details':funded['State Details'] | {'E27':0}}
            late = medicare_case(19_000,65_000)[0]
            late['Inputs']['E88'] = 63
            surcharge = medicare_case(18_000,35_000,income=170_000)[0]
            ks = kansas.fixture(kansas.SINGLE)
            cases = {
                'funded':funded,'shortfall':short,'fractional':fractional,'arrears':arrears,
                'missing':missing,'part-year':part_year,
                'late':late,'surcharge':surcharge,'ks':ks,
            }
            golden = {
                'funded':(funded_reference,18_000),'shortfall':(short_reference,19_000),
                'fractional':(fractional_reference,21_000),'arrears':(arrears_reference,21_000),
            }
            with ThreadPoolExecutor(max_workers=2) as pool:
                outputs = {case:pool.submit(oregon.calculate,source,root,case,edits,compact=False)
                           for case,edits in cases.items()}
                for case,result in outputs.items():
                    with self.subTest(case=case), Workbook(result.result()) as book:
                        scan_errors(book)
                        if case in golden:
                            sample, spending = golden[case]
                            shared.OrderedOregonKansasLiveTests().reconcile(book,sample)
                            for (sheet,cell),value in expected_2029(sample,spending).items():
                                actual = book[sheet][cell].value
                                if isinstance(value,str):
                                    self.assertEqual(actual,value,f'{sheet}!{cell}')
                                else:
                                    self.assertAlmostEqual(actual,value,places=6,msg=f'{sheet}!{cell}')
                            self.assertEqual(book['Report_Data']['Q2'].value,4)
                            if case == 'fractional':
                                first_cash = book['Projection']['BD7'].value
                                self.assertGreater(abs(first_cash-round(first_cash,4)),0.000001)
                                self.assertEqual(book['Projection']['V8'].value,first_cash)
                            elif case == 'arrears':
                                self.assertGreater(book['Cash_Flow']['AR8'].value,0)
                                self.assertEqual(book['Cash_Flow']['AR8'].value,book['Cash_Flow']['Q7'].value)
                            else:
                                self.assertGreater(book['Cash_Flow']['AX8'].value,0)
                        elif case=='ks':
                            tables, _ = kansas.references()
                            kansas.check_annual(self,book,tables,kansas.SINGLE,schema=ORDERED_SHARED_OR_KS_MEDICARE_SCHEMA)
                            self.assertIsNone(book['Oregon Shared 2027']['B7'].value)
                        else:
                            self.assertEqual(book['Report_Data']['Q2'].value,0)
                            self.assertEqual(book['Risk_Trials']['C7'].value,0)
                            self.assertIsNone(book['Projection']['W8'].value)
                            self.assertIsNone(book['Cash_Flow']['AX8'].value)
                            if case in ('missing','part-year'):
                                self.assertIn('Medicare',book['Inputs']['B147'].value)
                            elif case=='late':
                                self.assertEqual(book[SHEET]['B2'].value,'Current')
                                self.assertEqual(book['Oregon Shared 2027']['B6'].value,'Funded')
                                self.assertIsNone(book['Oregon Shared 2028']['B7'].value)
                            else:
                                self.assertGreater(book['Healthcare']['L8'].value,0)
                                self.assertIn('surcharge',book[SHEET]['B3'].value)
