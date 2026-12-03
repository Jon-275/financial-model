"""Verify actual guarded market inspection through the Oregon shared trial ledgers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from oregon_combined_credit_bound import refresh
from oregon_dated_settlement import FORECAST
from oregon_shared_market_trial import DETAIL
from package_macro import package_macro
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs
from test_risk_oregon_combined_ordered_intake import JOINT, SINGLE, SOFFICE, Sample, build, calculate, money, prepare_xlsx
import test_risk_oregon_signed_funding as reference
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-state-catalog-shared-combined-credit-trial'


def _expected(
    sample: Sample, cpi: Decimal, returns: tuple[Decimal, Decimal], *,
    prices_changed: bool = False,
) -> tuple[dict[str, float | str], ...]:
    """Independently price dated cash, then apply returns to the closing IRA."""
    reference.OregonSignedFundingTests.setUpClass()
    joint = sample.filing == 'Joint'
    filing = 'MFJ' if joint else 'Single'
    basis, ira = map(money,(sample.brokerage,sample.ira))
    unpaid_tax = unpaid_cost = Decimal(0)
    rows = []
    for elapsed, (nominal, rate) in enumerate(zip(sample.yearly,returns,strict=True)):
        year = 2027+elapsed
        ages = (sample.ages[0]+elapsed,sample.ages[1]+elapsed if joint else None)
        annual_inflation = float(cpi) if elapsed else 0.
        index = (1+cpi)**(elapsed+1)
        income, expenses, actual, benchmark = map(money,nominal[:4])
        if prices_changed:
            # The Single stress uses equal base medical and general rates.
            # Start with the confirmed raw annual inputs and 2028 repair.
            assert not joint
            income, expenses = 21_000*index,(31_100+30*elapsed)*index
            actual = benchmark = 12_000*index
        coverage = OregonMarketplaceCoverage(year=year,primary_full_year=True,spouse_full_year=bool(nominal[4]))
        fpl = (21_640 if joint else 15_960)*(1+annual_inflation)
        tax = reference.OregonSignedFundingTests.tables.for_year(year,0,1+annual_inflation,filing,ages[0],ages[1] or 0)
        pricer = OregonCandidatePricer(year=year,filing_status=filing,federal_tax=tax,income=TaxInputs(float(income)),
            primary_age=ages[0],spouse_age=ages[1],aca_actual=float(actual),aca_benchmark=float(benchmark),aca_fpl=fpl,
            income_forecast=FORECAST if elapsed else None)
        budget = FundingInputs(cash_income=float(income),required_spending=float(expenses+unpaid_cost),hsa_paid=0,
            opening_tax_payable=float(unpaid_tax),taxable_available=float(basis),traditional_available=float(ira),
            roth_available=0,mandatory=0,headroom=0,opening_traditional=float(ira),basis_ratio=1,
            requested_conversion=0,order=1,conversion_allowed=False,aca_actual=float(actual),
            aca_benchmark=float(benchmark),aca_fpl=fpl)
        owner = OregonIraFundingFacts(traditional_owner=sample.owner,primary_year_end_age=ages[0],
                                     spouse_year_end_age=ages[1],nonpension_household_income=float(income))
        result = solve_oregon_ira_credit_funding(pricer,budget,owner,marketplace_coverage=coverage,
            first_year_inflation=annual_inflation if elapsed else None)
        chosen = result.funding
        market_credit, tax_due = money(chosen.tax.premium_credit), money(chosen.tax.tax_due)
        broker_draw, ira_draw = money(chosen.taxable_draw), money(chosen.traditional_draw)
        available = income+market_credit+broker_draw+ira_draw
        tax_paid = min(unpaid_tax+tax_due,available)
        cash_for_spending = available-tax_paid
        spending_paid = min(unpaid_cost+expenses,cash_for_spending)
        unpaid_tax += tax_due-tax_paid
        unpaid_cost += expenses-spending_paid
        basis += cash_for_spending-spending_paid-broker_draw
        ira = (ira-ira_draw)*(1+rate)
        columns = dict(zip('ABCEFGHIJKLMN',map(float,(
            year,cpi,rate,broker_draw,ira_draw,market_credit,tax_due,tax_paid,spending_paid,
            unpaid_tax,unpaid_cost,basis,ira,
        )),strict=True))
        rows.append({**columns,'D':'Funded' if chosen.funded else 'Unfunded',
                     'O':result.retirement_credit.credit,'P':chosen.tax.oregon.income_tax})
    return tuple(rows)


@skipUnless(SOFFICE,'LibreOffice verifies the actual Oregon trial calculation')
class SharedOregonTrialTests(TestCase):
    def check_trial(self, worked: Workbook, expected: tuple[dict, ...]) -> None:
        """Verify both complete conditional rows and their actual common sources."""
        self.assertEqual(worked['Risk_Trials']['C7'].value,1)
        self.assertEqual(worked[DETAIL]['B3'].value,'Ready')
        for row, results in enumerate(expected,6):
            for column, value in results.items():
                actual = worked[DETAIL][f'{column}{row}'].value
                if isinstance(value,str):
                    self.assertEqual(actual,value)
                else:
                    self.assertAlmostEqual(actual,value,places=6,msg=f'{column}{row}')

    def test_real_zero_shock_and_adverse_paths(self) -> None:
        """Reconcile baseline, inflation, IRA loss and each failed admission."""
        with TemporaryDirectory(prefix='oregon-shared-market-trial-') as directory:
            root = Path(directory)
            source = build(root/'new-mode',OPTION)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            with closing(load_workbook(source,read_only=True)) as packaged:
                self.assertEqual(packaged[DETAIL].sheet_state,'visible')
                for sheet in ('Trial_Projection','Trial_Cash_Flow','Trial_Funding_Calc','Oregon Trial 2027','Funding_Path_Data'):
                    self.assertEqual(packaged[sheet].sheet_state,'hidden')
            seeds = {}
            for name,sample in (('single',SINGLE),('inflation',SINGLE),('joint',JOINT),('wide',SINGLE)):
                entered, confirmed = (root/f'{name}-{part}.xlsx' for part in ('entered','confirmed'))
                edits = sample.source_edits()
                if name == 'inflation':
                    edits['Inputs']['B132'] = .01
                elif name == 'joint':
                    edits['Asset_Allocation'] = edits['Asset_Allocation'] | {f'C{row}':int(row==26) for row in range(26,31)}
                elif name == 'wide':
                    edits['Inputs'].update({'E26':60_000,'E37':75_000})
                prepare_xlsx(source,entered,edits)
                refresh(entered,confirmed)
                seeds[name] = confirmed
            fixed, high, none = Decimal('.01'), Decimal('.04'), Decimal(0)
            loss = Decimal('-.2')
            cases = (
                ('zero','single',1,{},_expected(SINGLE,fixed,(none,none))),
                ('adverse-cpi','inflation',2201,{},_expected(SINGLE,high,(none,none),prices_changed=True)),
                ('adverse-return','joint',2001,{'Risk_Settings':{'B5':1,'B14':-.2}},_expected(JOINT,fixed,(loss,none))),
                ('late','single',2205,{},None),
                ('stale','single',1,{'State Details':{'E8':0}},None),
                ('unproved-cut','wide',1,{},None),
                ('fractional-ira','joint',2001,{'Risk_Settings':{'B5':1,'B14':-.21}},None),
            )

            def verify(case: tuple[str,str,int,dict,tuple | None]) -> None:
                """Recalculate one real path and check both years or no presented result."""
                name, seed, code, extras, expected = case
                edits = extras | {'Risk_Trials':{'B3':code},'Risk_Settings':{'B31':0,'B32':0} | extras.get('Risk_Settings',{})}
                saved = calculate(seeds[seed],root,name,edits,compact=False)
                with Workbook(saved) as actual:
                    scan_errors(actual)
                    if expected is None:
                        self.assertEqual(actual['Risk_Trials']['C7'].value,0,name)
                        self.assertIn(actual['Risk_Trials']['G7'].value,('',None),name)
                        self.assertIn(actual['Funding_Path_Data']['D7'].value,('',None),name)
                        for row in (6,7):
                            self.assertTrue(all(actual[DETAIL][f'{column}{row}'].value in ('',None)
                                                for column in 'ABCDEFGHIJKLMNOP'),name)
                        raw_ready = actual['Market_Paths']['J3'].value == 'OK'
                        self.assertEqual(raw_ready,name in ('unproved-cut','fractional-ira'),name)
                        if name == 'fractional-ira':
                            self.assertIn(actual['Trial_Projection']['BE6'].value,('',None))
                        return
                    self.check_trial(actual,expected)
                    if name == 'zero':
                        for row,amount in enumerate((18.77,30.63),6):
                            self.assertAlmostEqual(actual['Trial_Projection'][f'V{row}'].value,amount,places=7)
                            for sheet,columns in (
                                ('Projection',('V','W','AV','BD','BE')),('Cash_Flow',('N','O','P','Q','AC')),
                            ):
                                for column in columns:
                                    cell = f'{column}{row}'
                                    self.assertAlmostEqual(actual[f'Trial_{sheet}'][cell].value,
                                                           actual[sheet][cell].value,places=7)

            with ThreadPoolExecutor(max_workers=2) as workers:
                tuple(workers.map(verify,cases))
