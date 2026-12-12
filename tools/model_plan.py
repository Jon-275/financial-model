"""Compile the annual funding and Roth worksheet formulas from the horizon baseline."""
import argparse
from dataclasses import replace
from decimal import Decimal
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
import sys
from workbook_plan import plan_digest, write_plan
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import get_column_letter as L, coordinate_from_string, column_index_from_string
import dashboard
import filing_profile
import state_catalog
import state_filing
from state_policy import KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL
from filing_risk_identity import (
    WORKBOOK_FILING_SCHEMA, WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL,
    WORKBOOK_FILING_SCHEMA_LABEL_CELL,
)
import plan_report
import input_order
import input_record
import input_validation
import investment_results
import start_here
import funding_search
import kansas_annual_preview
import kansas_dated_savings_workbook
import kansas_invested_live
import kansas_invested_native
import kansas_invested_settlement
import kansas_market_receipt
import kansas_shared_invested_trial
import kansas_market_workbook
import kansas_variable_cpi
import missouri_brokerage_intake
import risk_cleanup
import risk_presentation
import risk_workbook
import roth_contributions
import workbook_layout
import workbook_guide
import native_risk
import oregon_combined_credit_quote
import oregon_combined_credit_path
import oregon_combined_credit_bound
import oregon_combined_ordered_intake
import oregon_combined_credit_search
import oregon_combined_credit_settlement
import oregon_dated_settlement
import oregon_marketplace_worksheet
import oregon_ira_credit_worksheet
import oregon_state_details
import oregon_workbook
import oregon_market_receipt
import oregon_market_workbook
import oregon_sampled_cpi_comparison
import oregon_sampled_cpi_common
import oregon_shared_combined_route
import oregon_shared_live_annual
import oregon_later_medicare
import oregon_shared_live_trial
import oregon_shared_market_trial
import oregon_year_context
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.scenario import HSA_RETURN_ROWS
import healthcare
import irmaa_history
import published_tax
import state_tax_table
import tax_policy
import targeting
from example_inputs import example_asset_cells
from formula_sources import LocalSources

END = 130
FUNDING_ROWS = STEPS = funding_search.ROWS
MODULES = ['Cash_Flow', 'Roth_Access', 'Funding_Calc', 'Checks','Healthcare','Targeting_Calc','Risk_Settings',risk_presentation.SHEET,risk_workbook.SHEET,dashboard.SHEET,plan_report.METRICS,plan_report.APPENDIX,plan_report.INDEX]
cells = defaultdict(dict)
styles = defaultdict(dict)
shared = defaultdict(dict)

def put(sheet, address, value, style=None):
    cells[sheet][address] = value
    if style: styles[sheet][address] = style


source_cache = LocalSources(put)

def row(sheet, r, values, style=None):
    for i,value in enumerate(values,1):
        put(sheet,f'{L(i)}{r}',value,style)

def outside(r): return f'{r}-4>Inputs!$B$70'
def active(r,x): return f'=IF({outside(r)},"",{x})'
def pj(col,r): return f'Projection!${col}${r}'
def cf(col,r): return f'Cash_Flow!${col}${r}'
def hc(col,r): return f'Healthcare!${col}${r}'
def rt(col,r): return f'Roth_Access!${col}${r}'
def fd(col,r): return f'Funding_Calc!${funding_search.detail_column(col)}${r}'
def group(r): return 2+(r-6)*STEPS

def primary_share(r, *, with_single_filing_profile=False):
    primary_only = (f'{pj("CH",r)}<>"Joint"' if with_single_filing_profile
                    else f'{pj("F",r)}="Single"')
    return f'IF({primary_only},1,Inputs!$B$91)'

def original(ws, addr):
    value=ws[addr].value
    if not isinstance(value,str) or not value.startswith('='): raise ValueError((ws.title,addr,value))
    return value[1:]

def _cash_input_checks(*, primary_only=False):
    if primary_only:
        numeric = ('COUNT(INDEX(D86:F89,0,B4),INDEX(D93:F93,0,B4),'
                   'INDEX(D95:F95,0,B4),INDEX(D97:F98,0,B4))=8')
        splits = ('MIN(B86,B89)>=0', 'MAX(B86,B89)<=1')
        owner_check = 'B97=1'
    else:
        numeric = 'COUNT(INDEX(D86:F98,0,B4))=13'
        splits = ('MIN(B86,B89:B91)>=0', 'MAX(B86,B89:B91)<=1')
        owner_check = 'OR(B97=1,B97=2)'
    age_limits = ((29, 'B130'), (87, 125), (88, 125), (92, 'B130'), (93, 'B130'),
                  (94, 'B130'), (95, 126), (96, 126))
    ages = ','.join(f'B{r}=INT(B{r}),B{r}>=0,B{r}<={limit}' for r,limit in age_limits
                    if not primary_only or r not in (92,94,96))
    survivor = (() if primary_only else
                ('ISNUMBER(CHOOSE(B4,D55,E55,F55))','CHOOSE(B4,D55,E55,F55)>=0','CHOOSE(B4,D55,E55,F55)<=1'))
    return ','.join((numeric,ages,'B87<=B88',*splits,owner_check,'OR(B98=0,B98=1)','OR(B28=1,B28=2)',
                     'MIN(B25:B27,B30:B38,B42:B44,B46:B47,B52,B59)>=0',*survivor,
                     'OR(B28=2,B30<=B27)','B13>=-1','B14>-1','MIN(Asset_Allocation!B99:C102)>-1'))


def inputs(wb: Workbook, *, with_single_filing_profile: bool = False, with_irmaa_history: bool = False,
           with_state_filing: bool = False, with_ordered_inputs: bool = False) -> None:
    rows = [
        ('Cash share of other taxable income',1,'0 to 1. The full amount is taxable during its active years.'),
        ('Other taxable income starts at age',0,'Age of the primary person. 0 includes all years from today.'),
        ('Other taxable income ends at age',125,'Last year included. Use the same age for a one-year receipt.'),
        ('Cash share of tax-exempt interest',1,'External cash only. Do not also include this interest in brokerage returns.'),
        ('Primary share of opening Roth',0.5,'Allocate the opening balance and accessible IRA basis by owner. Confirm the split.'),
        ('Primary share of Roth IRA savings',0.5,'Remaining savings go to the spouse. Use 100% for the primary person only.'),
        ('Spouse first Roth IRA tax year',0,'0 means unknown. Confirm before relying on access to earnings.'),
        ('Primary workplace Roth first tax year',0,'0 excludes this balance from withdrawals until the plan is confirmed.'),
        ('Spouse workplace Roth first tax year',0,'0 excludes this balance from withdrawals until the plan is confirmed.'),
        ('Primary first workplace distribution age',126,'Access unconfirmed excludes withdrawals. Enter the distribution age confirmed by the plan.'),
        ('Spouse first workplace distribution age',126,'Access unconfirmed excludes withdrawals. Enter the distribution age confirmed by the plan.'),
        ('Traditional account owner',1,'1 = primary, 2 = spouse. One owner for withdrawals, conversions and RMDs.'),
        ('Include eligible Roth IRA savings?',1,'1 applies the direct Roth IRA limit. 0 leaves new Roth IRA savings out.'),
    ]
    put('Inputs','A85','CASH AND ACCOUNT ACCESS','band')
    for r,(label,value,note) in enumerate(rows,86):
        put('Inputs',f'A{r}',label,'label')
        put('Inputs',f'B{r}',f'=INDEX($D{r}:$F{r},1,$B$4)','percent_active' if r in (86,89,90,91) else 'input_active')
        for col in 'DEF': put('Inputs',f'{col}{r}',value,'percent_input' if r in (86,89,90,91) else 'input')
        put('Inputs',f'G{r}',note,'note')
        put('Inputs',f'H{r}',f'=IF(AND(D{r}=E{r},E{r}=F{r}),"","VARIES")','note')
    for r in (95, 96):
        styles['Inputs'][f'B{r}'] = 'access_active'
        styles['Inputs'].update({f'{column}{r}': 'access_input' for column in 'DEF'})
    put('Inputs','A99','Cash and account input check','label')
    cash_ready = f'AND({_cash_input_checks()})'
    profile_conditions = []
    solo = None
    if with_single_filing_profile:
        profile_row = input_validation.WORKBOOK_HOUSEHOLD_PROFILE_ROW
        solo = f'EXACT(B{profile_row},"Single")'
        label = state_filing.PROFILE_LABEL if with_state_filing else filing_profile.PROFILE_LABEL
        put('Inputs', f'A{profile_row}', label, 'label')
        put('Inputs', f'B{profile_row}', filing_profile.PROFILE_ACTIVE_FORMULA, 'input_active')
        for col in 'DEF':
            put('Inputs', f'{col}{profile_row}', 'Joint', 'input')
        profile_note = ('Joint uses married filing jointly. Single models one person.' if with_state_filing else
                        'Joint uses the survivor assumptions. Single models one person. Market risk is disabled.')
        put('Inputs', f'G{profile_row}', profile_note, 'note')
        put('Inputs', f'H{profile_row}',
            f'=IF(AND(D{profile_row}=E{profile_row},E{profile_row}=F{profile_row}),"","VARIES")', 'note')
        entered_formulas = ','.join(f'_xlfn.ISFORMULA({col}{profile_row})' for col in 'DEF')
        profile_conditions = [
            (f'OR(CHOOSE(B4,{entered_formulas}),NOT(OR(EXACT(B{profile_row},"Joint"),{solo})))',
             'Enter Joint or Single in the selected household profile'),
            (f'AND({solo},IFERROR(B97<>1,TRUE()))', 'For Single, assign the traditional account to the primary person'),
            (f'AND({solo},IFERROR(B121<>1,TRUE()))', 'For Single, assign the HSA to the primary person'),
        ]
        cash_ready = f'IF({solo},AND({_cash_input_checks(primary_only=True)}),{cash_ready})'
    put('Inputs','B99',f'=IFERROR(IF({cash_ready},"OK","Check cash and Roth inputs"),"Check cash and Roth inputs")','note')
    put('Inputs','A83',"Use today's dollars. Shared by all scenarios.", 'note')
    put('Inputs','A84','One-time expense check','label')
    put('Inputs','B84',input_validation.expense_check(),'note')
    put('Inputs','A130','Opening year for plan and balances','label')
    put('Inputs','B130',2026,'input')
    put('Inputs','A131','Annual investment fee','label')
    put('Inputs','B131',0,'percent_input')
    put('Inputs','A132','Annual healthcare inflation','label')
    put('Inputs','B132','','percent_input')
    put('Inputs','A133','Year, fee and healthcare check','label')
    put('Inputs','B133','=IFERROR(IF(AND(ISNUMBER(B130),B130=INT(B130),B130>=2026,B130<=9999-125,ISNUMBER(B131),B131>=0,B131<1,OR(B132="",AND(ISNUMBER(B132),B132>-1))),"OK","Check opening year, fees and healthcare inflation"),"Check opening year, fees and healthcare inflation")','note')
    selector = 'AND(ISNUMBER(B4),B4=INT(B4),B4>=1,B4<=3)'
    age_checks = []
    for number, label in ((8, 'your current age'), (10, 'your retirement age'), (53, 'the last age to show')):
        source = f'INDEX(D{number}:F{number},1,B4)'
        age_checks.append((f'COUNT({source})<>1', f'Enter {label} on Inputs'))
        age_checks.append((f'OR(B{number}<>INT(B{number}),B{number}<0,B{number}>125)',
                           f'Enter {label} as a whole number from 0 to 125'))
    if with_ordered_inputs:
        age_checks.append((f'AND(EXACT(B{input_validation.WORKBOOK_HOUSEHOLD_PROFILE_ROW},"Joint"),'
                           'COUNT(INDEX(D9:F9,1,B4))<>1)', 'Enter your spouse’s age on Inputs'))
    working = 'AND(B53>B8,B10>B8+1)'
    retired = 'B53>=MAX(B10,B8+1)'
    required = [
        ('B53<B8', 'The last age to show must be at least your current age'),
        (f'AND({working},COUNT(INDEX(D12:F12,1,B4))<>1)', 'Enter annual pay on Inputs'),
        (f'AND({working},COUNT(INDEX(D36:F36,1,B4))<>1)', 'Enter annual spending now on Inputs'),
        (f'AND({retired},COUNT(INDEX(D37:F37,1,B4))<>1)', 'Enter retirement spending on Inputs'),
        ('OR(Asset_Allocation!B94<>"OK",Asset_Allocation!B95<>"OK")', 'Check the selected mixes on Asset_Allocation'),
        ('IFERROR(OR(COUNT(Asset_Allocation!B6:E10)<>20,MIN(Asset_Allocation!B6:B10)<=-1,'
         'MIN(Asset_Allocation!C6:E10)<0),TRUE())', 'Check asset returns, volatility and income on Asset_Allocation'),
    ]
    readiness = f'B{irmaa_history.HISTORY_CHECK_ROW}' if with_irmaa_history else '"OK"'
    for condition, message in reversed(profile_conditions + age_checks + required +
                                       input_validation.core_input_checks(single_profile=solo)):
        readiness = f'IF({condition},"{message}",{readiness})'
    put('Inputs', 'B71', f'=IFERROR(IF({selector},{readiness},"Choose scenario 1, 2 or 3"),"Check scenario and ages")')
    put('Inputs','B70','=IF(AND(B71="OK",B84="OK",B99="OK",B125="OK",B129="OK",B133="OK"),B53-B8+1,0)')
    investment_results.configure(put)
    for col in 'DEF':
        styles['Inputs'][f'{col}55'] = 'percent_input'
    put('Inputs','A55','Survivor’s share of combined Social Security','label')
    survivor_benefit = 'B44*CHOOSE(B4,D55,E55,F55)'
    if solo is not None:
        survivor_benefit = f'IF({solo},0,{survivor_benefit})'
    put('Inputs','B55','='+survivor_benefit)
    put('Inputs','C55','today’s $','label')
    for addr, val in {'A13':'Annual wage growth',
                      'A26':'Opening pre-tax IRA or 401(k) balance','A27':'Opening Roth balance',
                      'A28':'Opening Roth type: 1 = Roth IRA, 2 = workplace Roth',
                      'A29':'Primary first Roth IRA tax year','A30':'Opening Roth IRA basis accessible today',
                      'A35':'Annual Roth IRA savings target (combined)','A50':'Last conversion age (traditional owner)',
                     }.items():
        put('Inputs',addr,val)

CASH_HEADERS = ['Year','Age','Cash income','Required spending','HSA paid','Opening tax payable',
                'Roth target','Taxable available','Traditional available','Roth available','Gross draw capacity',
                'Funding status','Current tax','Tax paid','Ending tax payable','Spending paid','Unpaid spending',
                'Roth contribution','Unfunded Roth target','Taxable deposit','Cash residual','Essential shortfall',
                'Net cash need before tax','Eligible Roth savings cap','Cash before payments','Draw search width',
                'Eligible assets before draws','Cash income before premium credit','ACA premium credit']
ROTH_HEADERS = ['Year','Primary age','Spouse age','Primary IRA opening','Spouse IRA opening',
                'Primary workplace opening','Spouse workplace opening','Primary eligible opening basis','Spouse eligible opening basis',
                'Primary conversion basis','Spouse conversion basis','Primary seasoned basis','Spouse seasoned basis',
                'Primary IRA first year','Spouse IRA first year','Primary IRA accessible','Spouse IRA accessible',
                'Primary workplace accessible','Spouse workplace accessible','Roth accessible','Primary IRA draw',
                'Spouse IRA draw','Primary workplace draw','Spouse workplace draw','Primary savings','Spouse savings',
                'Primary conversion','Spouse conversion','Primary basis remaining','Spouse basis remaining',
                'Primary conversion basis remaining','Spouse conversion basis remaining','Primary seasoned basis remaining',
                'Spouse seasoned basis remaining','Primary IRA closing','Spouse IRA closing','Primary workplace closing',
                'Spouse workplace closing','Roth closing','Primary savings capacity','Spouse savings capacity','Roth net transfer']
FUND_HEADERS = ['Requested draw','Lower draw','Upper draw','Allow conversion','Taxable draw','Traditional draw',
                'Roth draw','Conversion','Realized gain','Ordinary before Social Security','Provisional income',
                'Taxable Social Security','Ordinary income','Adjusted gross income','Ordinary taxable','Federal ordinary',
                'Federal gains','Investment income tax','AMT','California taxable','California tax','Current tax','Funding margin']

def cash_ledger(*, with_single_filing_profile=False, with_oregon_preview=False, oregon_years=None):
    s='Cash_Flow'
    put(s,'A1','Annual cash flow','title')
    put(s,'A2','Future dollars. Income and draws pay taxes, prior unpaid bills and current costs in that order. Income sources start in AN; unpaid bills start in AR.','report_caption')
    put(s,'A3','Open income sources','report_link')
    put(s,'AN1','Cash income sources','detail_title')
    put(s,'AN2','These amounts total cash income before any Marketplace credit.','report_caption')
    put(s,'AN3','Back to cash flow','report_link')
    row(s,4,CASH_HEADERS,'header')
    wage_label = 'Pay after savings and Oregon payroll' if with_oregon_preview or oregon_years else 'Pay after pre-tax savings'
    for col, label in zip(('AN','AO','AP','AQ'), (wage_label,'Social Security',
                                                'Other spendable income','Outside cash interest')):
        put(s,f'{col}4',label,'report_table_head')
    put(s, 'AR1', 'Unpaid required spending', 'detail_title')
    put(s, 'AR2', 'Prior unpaid bills are paid before current spending. Financing interest is zero.', 'report_caption')
    for column, label in zip(('AR', 'AS', 'AT', 'AU', 'AV', 'AW'), (
        'Opening unpaid spending', 'Prior spending repaid', 'Current spending paid',
        'Newly unpaid spending', 'Cumulative newly unpaid spending', 'Spending obligation reconciliation',
    )):
        put(s, f'{column}4', label, 'header')
    for r in range(5,END+1):
        prev=r-1; f=group(r)+STEPS-1; p=lambda c:pj(c,r); b=lambda c:pj(c,prev)
        obligations = {
            'AR': '0' if r == 5 else f'Q{prev}',
            'AS': '0' if r == 5 else f'MIN(AR{r},P{r})',
            'AT': '0' if r == 5 else f'P{r}-AS{r}',
            'AU': '0' if r == 5 else f'MAX(0,D{r}-AR{r}-E{r}-AT{r})',
            'AV': '0' if r == 5 else f'AV{prev}+AU{r}',
            'AW': '0' if r == 5 else f'AR{r}+AU{r}-AS{r}-Q{r}',
        }
        for column, expression in obligations.items():
            put(s, f'{column}{r}', active(r, expression), 'cents')
        wage_cash = f'{p("I")}-{p("J")}-{p("K")}'
        if with_oregon_preview and r == 6:
            wage_cash += f'-IF({oregon_workbook.ACTIVE},{oregon_workbook.PAYROLL},0)'
        if (oregon_years and 2027 + r - 6 in oregon_dated_settlement.HOURS_ROWS
                and (year_policy := oregon_years.get(2027 + r - 6))):
            wage_cash += f'-IF({oregon_workbook.ACTIVE},{year_policy.employee_payroll(r)},0)'
        income_sources = (wage_cash, p('N'),
                          f'{p("O")}*Inputs!$B$86', f'{p("AG")}*Inputs!$B$89')
        for col, amount in zip(('AN','AO','AP','AQ'), income_sources if r != 5 else ('0',) * 4):
            put(s,f'{col}{r}',active(r,amount),'money')
        if r==5:
            values=[p('B'),p('C'),*['0']*9,'"Opening balances"',*['0']*17]
        else:
            cap=f'MAX(0,{b("BE")})'
            age=f'IF(Inputs!$B$97=1,{p("C")},{p("D")})'
            capacity=f'IF(OR({p("E")}="Working",{age}<60,{p("R")}>0),{p("T")},{cap})'
            share=primary_share(r, with_single_filing_profile=with_single_filing_profile)
            savings_cap=f'MIN(MAX(0,{p("I")}-{p("J")}-{p("K")}),IF({share}=0,G{r},{rt("AN",r)}/{share}),IF({share}=1,G{r},{rt("AO",r)}/(1-{share})))'
            base_cash=f'AN{r}+AO{r}+AP{r}+AQ{r}'
            values=[p('B'),p('C'),f'AB{r}+AC{r}',
                    f'SUM({p("AW")},{p("AX")},{p("BA")},AR{r})',p('P'),f'O{prev}',
                    f'IF({p("E")}="Working",Inputs!$B$35*{p("G")},0)',b('BC'),capacity,
                    rt("T",r),f'SUM(H{r}:J{r})',
                    fd('Z',f),
                    p('AV'),f'MIN(F{r}+M{r},Y{r})',f'MAX(0,F{r}+M{r}-N{r})',
                    f'MIN(D{r}-E{r},MAX(0,Y{r}-N{r}))',f'MAX(0,D{r}-E{r}-P{r})',
                    f'MIN(G{r},X{r},MAX(0,Y{r}-N{r}-P{r}))',f'G{r}-R{r}',
                    f'MAX(0,Y{r}-N{r}-P{r}-R{r})',f'Y{r}-N{r}-P{r}-R{r}-T{r}',
                    f'O{r}+Q{r}',f'D{r}-E{r}+F{r}-C{r}',
                    f'IF(AND({p("E")}="Working",Inputs!$B$98=1),{savings_cap},0)',
                    f'C{r}+{p("V")}+{p("W")}+{p("Y")}',f'{fd("C",f)}-{fd("B",f)}',
                    f'H{r}+I{r}+J{r}',base_cash,fd('Y',f)]
        assert len(values)==len(CASH_HEADERS),(r,len(values))
        row(s,r,[active(r,x) for x in values],'money')

def roth(*, with_single_filing_profile=False):
    s='Roth_Access'; put(s,'A1','Roth balances and access','title')
    put(s,'A2','Future dollars. Roth IRA and workplace Roth (such as a Roth 401(k)) each have their own access limits.','report_caption')
    put(s,'A3','See Projection for pre-tax IRA and 401(k) balances.','report_caption')
    row(s,4,[label.replace(' IRA', ' Roth IRA').replace(' workplace', ' workplace Roth')
             for label in ROTH_HEADERS],'header')
    for r in range(5,END+1):
        prev=r-1; p=lambda c:pj(c,r)
        rv='Inputs!$B$27'; split='Inputs!$B$90'; typ='Inputs!$B$28'; pri='Inputs!$B$29'; spouse='Inputs!$B$92'
        initial=lambda kind,share:f'IF({typ}={kind},{rv}*{share},0)'
        solo = f'{p("CH")}="Single"'
        if r==5:
            if with_single_filing_profile:
                split = f'IF({solo},1,{split})'
                spouse = f'IF({solo},0,{spouse})'
            opens=[initial(1,split),initial(1,f'(1-{split})'),initial(2,split),initial(2,f'(1-{split})'),
                   f'IF({typ}=1,Inputs!$B$30*{split},0)',f'IF({typ}=1,Inputs!$B$30*(1-{split}),0)',
                   '0','0','0','0',pri,spouse]
        else:
            seasoned1=f'AA{r-5}' if r>=11 else '0'; seasoned2=f'AB{r-5}' if r>=11 else '0'
            opens=[f'AI{prev}',f'AJ{prev}',f'AK{prev}',f'AL{prev}',f'AC{prev}',f'AD{prev}',f'AE{prev}',f'AF{prev}',
                   f'IF(B{r}>=60,J{r},MIN(J{r},AG{prev}+{seasoned1}))',
                   f'IF(C{r}>=60,K{r},MIN(K{r},AH{prev}+{seasoned2}))',
                   f'IF(N{prev}>0,N{prev},IF(Y{prev}+AA{prev}>0,A{prev},0))',
                   f'IF(O{prev}>0,O{prev},IF(Z{prev}+AB{prev}>0,A{prev},0))']
        acc=[f'IF(AND(B{r}>=60,N{r}>0,A{r}>=N{r}+5),D{r},MIN(D{r},H{r}+L{r}))',
             f'IF(AND(C{r}>=60,O{r}>0,A{r}>=O{r}+5),E{r},MIN(E{r},I{r}+M{r}))',
             f'IF(AND(B{r}>=MAX(60,Inputs!$B$95),Inputs!$B$95<126,Inputs!$B$93>0,A{r}>=Inputs!$B$93+5),F{r},0)',
             f'IF(AND(C{r}>=MAX(60,Inputs!$B$96),Inputs!$B$96<126,Inputs!$B$94>0,A{r}>=Inputs!$B$94+5),G{r},0)',f'SUM(P{r}:S{r})']
        if with_single_filing_profile:
            acc[3] = f'IF({solo},0,{acc[3]})'
        y=p('Y'); m=p('M'); cv=p('AA'); rate=f'IF({p("E")}="Working",{investment_results.reference(21)},{investment_results.reference(22)})'
        alloc=primary_share(r, with_single_filing_profile=with_single_filing_profile)
        moves=['0']*8 if r==5 else [f'MIN({y},P{r})',f'MIN(MAX(0,{y}-U{r}),Q{r})',
            f'MIN(MAX(0,{y}-SUM(U{r}:V{r})),R{r})',f'MIN(MAX(0,{y}-SUM(U{r}:W{r})),S{r})',
            f'{m}*{alloc}',
            f'{m}-Y{r}',f'IF(Inputs!$B$97=1,{cv},0)',f'IF(Inputs!$B$97=2,{cv},0)']
        basis=[f'MAX(0,H{r}-U{r})+Y{r}',f'MAX(0,I{r}-V{r})+Z{r}',
               f'MAX(0,J{r}-MAX(0,U{r}-H{r}))+AA{r}',f'MAX(0,K{r}-MAX(0,V{r}-I{r}))+AB{r}',
               f'MAX(0,L{r}-MAX(0,U{r}-H{r}))',f'MAX(0,M{r}-MAX(0,V{r}-I{r}))']
        close=['D5','E5','F5','G5'] if r==5 else [f'MAX(0,D{r}+Y{r}+AA{r}-U{r})*(1+{rate})',
            f'MAX(0,E{r}+Z{r}+AB{r}-V{r})*(1+{rate})',f'MAX(0,F{r}-W{r})*(1+{rate})',f'MAX(0,G{r}-X{r})*(1+{rate})']
        single = f'{p("F")}="Single"'
        no_spouse = f'{p("CH")}<>"Joint"' if with_single_filing_profile else single
        magi = f'({p("AK")}-{p("AA")})'
        capacity = ['0', '0'] if r == 5 else [
            roth_contributions.formula_capacity(p('B'), p('H'), f'B{r}', single, magi),
            f'IF({no_spouse},0,{roth_contributions.formula_capacity(p("B"), p("H"), f"C{r}", single, magi)})',
        ]
        vals=[p('B'),p('C'),p('D'),*opens,*acc,*moves,*basis,*close,f'SUM(AI{r}:AL{r})',*capacity,
              f'SUM(Y{r}:AB{r})-SUM(U{r}:X{r})']
        assert len(vals)==len(ROTH_HEADERS),(r,len(vals))
        row(s,r,[active(r,x) for x in vals],'money')

TAX_MAP={'AE':'I','AD':'J','AH':'K','AI':'L','AJ':'M','AK':'N','AM':'O','AN':'P','AO':'Q','AP':'R','AQ':'S','AS':'T','AT':'U','AV':'V'}
CANDIDATE={**TAX_MAP,'V':'E','W':'F','Y':'G','AA':'H'}

def funding_headers(sheet: str, *, with_oregon_preview: bool = False, kansas_2027: bool = False,
                    with_kansas_state_columns: bool = False, table: bool = False) -> None:
    """Write headings for the selected annual funding mode; ``table`` when every year reads the state tax table."""
    funding_search.headers(sys.modules[__name__],sheet,tax_policy,
                           with_oregon_preview=with_oregon_preview, kansas_2027=kansas_2027,
                           with_kansas_state_columns=with_kansas_state_columns, table=table)


def emit_funding_group(sheet: str, first: int, context: dict[str, Callable[[str], str] | str],
                       requested_conversion: str | None, *, quote: tax_policy.StateQuoteBuild | None = None,
                       with_oregon_preview: bool = False, oregon_year: oregon_dated_settlement.Year | None = None,
                       oregon_combined: oregon_shared_combined_route.Selection | None = None,
                       candidate_cells: list[str] | None = None) -> tuple[int, dict[str, str]]:
    """Write the candidate search for one annual settlement or conversion request."""
    return funding_search.emit(sys.modules[__name__],sheet,first,context,requested_conversion,tax_policy,healthcare,
                               quote=quote, with_oregon_preview=with_oregon_preview,
                               oregon_year=oregon_year, oregon_combined=oregon_combined,
                               candidate_cells=candidate_cells)


def funding(wb: Workbook, *, with_multi_state_policy: bool = False, with_oregon_preview: bool = False,
            oregon_years: dict[int, oregon_dated_settlement.Year] | None = None,
            kansas_years: dict[int, tax_policy.KansasWorksheetInputs] | None = None,
            shared_oregon_combined: str | None = None,
            candidates_by_year: dict[int, list[str]] | None = None) -> None:
    """Author the baseline's search blocks and any admitted state-specific year."""
    del wb
    s="Funding_Calc"
    state_columns = bool(kansas_years and next(iter(kansas_years.values())).with_state_columns)
    funding_headers(s, with_oregon_preview=with_oregon_preview or bool(oregon_years),
                    kansas_2027=bool(kansas_years) and not state_columns, with_kansas_state_columns=state_columns,
                    table=with_multi_state_policy and not oregon_years and not kansas_years)
    if oregon_years:
        labels = ('Oregon deduction', 'Eligible federal tax', 'Federal tax subtraction',
                  'Oregon tax before credit', 'Oregon exemption credit')
        for column, label in zip(oregon_dated_settlement.QUOTE_COLUMNS.values(), labels, strict=True):
            put(s, f'{funding_search.detail_column(column)}1', label, 'header')
        if oregon_years[2027].ira_credit or shared_oregon_combined in state_catalog.ORDERED_OR_KS_MEDICARE_SCHEMAS:
            column = funding_search.detail_column(oregon_ira_credit_worksheet.CREDIT_COLUMN)
            put(s, f'{column}1', 'Oregon retirement-income credit', 'header')
        for label, column in oregon_dated_settlement.SCORE_COLUMNS.items():
            put(s, f'{funding_search.detail_column(column)}1', label, 'header')
        if oregon_years[2027].full_horizon:
            put(s, f'{funding_search.detail_column(oregon_dated_settlement.GUARD_COLUMN)}1', 'Oregon scope ready', 'header')
            for label, column in oregon_dated_settlement.CHART_COLUMNS.items():
                put(s, f'{funding_search.detail_column(column)}1', label.replace('_', ' ').capitalize(), 'header')
    for r in range(6,END+1):
        p=lambda c:pj(c,r); prior=lambda c:pj(c,r-1)
        context={"p":p,"prev":prior,"cash":lambda c:cf("AB" if c=="C" else c,r),
                 "health":lambda c:hc(c,r),"active":f"NOT({outside(r)})",
                 "fed_loss":prior("BW"),"ca_loss":prior("BY")}
        year = 2027 + r - 6
        if year == 2028 and shared_oregon_combined in (
            state_catalog.ORDERED_SHARED_CREDIT_TRIAL_SCHEMA, state_catalog.ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
            *oregon_shared_combined_route.LIVE_SCHEMAS,
        ):
            context['stage_guard'] = oregon_shared_combined_route.prior_ready()
        if shared_oregon_combined in state_catalog.ORDERED_OR_KS_MEDICARE_SCHEMAS and year == 2029:
            context['stage_guard'] = (f'OR(NOT({oregon_shared_combined_route.ACTIVE}),'
                                      f'{oregon_shared_combined_route.MEDICARE_ENABLED})')
        combined = None
        if shared_oregon_combined is not None and oregon_years is not None and year <= oregon_shared_combined_route.LAST_YEAR:
            combined = oregon_shared_combined_route.select(
                sys.modules[__name__], oregon_years[year], oregon_years,
                p=p, prior=prior, cash=context['cash'], health=context['health'], active=context['active'],
                schema=shared_oregon_combined,
            )
        quote = tax_policy.StateQuoteBuild(with_multi_state_policy, kansas_years.get(r) if kansas_years else None)
        end,_=emit_funding_group(s,group(r),context,None,quote=quote,
                                 with_oregon_preview=with_oregon_preview and r == 6,
                                 oregon_year=oregon_years.get(year) if oregon_years else None, oregon_combined=combined,
                                 candidate_cells=candidates_by_year.setdefault(r, []) if candidates_by_year is not None else None)
        assert end==group(r)+STEPS-1


def projection(wb):
    s='Projection'
    work_hsa, retired_hsa = (investment_results.reference(row) for row in HSA_RETURN_ROWS)
    for row in wb[s].iter_rows(min_row=5, max_row=END):
        for cell in row:
            if cell.data_type == 'f':
                formula = investment_results.from_template(cell.value)
                if formula != cell.value:
                    put(s, cell.coordinate, formula)
    for a,label in {'M4':'Roth IRA savings funded','Q4':'Cash need before current tax','X4':'Accessible Roth at year start',
                    'Z4':'Essential funding shortfall','AV4':'Current-year tax','BB4':'Taxable savings deposited',
                    'CG4':'Social Security price index'}.items(): put(s,a,label)
    for r in range(5,END+1):
        p=r-1; f=group(r)+STEPS-1
        put(s,f'H{r}',active(r,f'(1+Inputs!$B$14)^(B{r}-2026)'))
        claim_start=f'MAX(1,MIN({r}-4,Inputs!$B$45-Inputs!$B$8+1))'
        put(s,f'CG{r}',active(r,f'MAX(INDEX($G$5:G{r},{claim_start}):G{r})'),'decimal')
        if r==5:
            put(s,'B5',active(5,'Inputs!$B$130'))
            put(s,'X5',active(r,rt('T',r))); put(s,'BF5',active(r,rt('AM',r)))
            continue
        values={**{c:fd(fc,f) for c,fc in CANDIDATE.items()},
            'I':f'IF(E{r}="Working",Inputs!$B$12*(1+Inputs!$B$13)^A{r},0)',
            'J':f'IF(E{r}="Working",MIN(MAX(0,I{r}),Inputs!$B$32*G{r}),0)',
            'K':f'IF(E{r}="Working",MIN(MAX(0,I{r}-J{r}),Inputs!$B$34*G{r}),0)',
            'M':cf('R',r),'O':f'IF(AND(C{r}>=Inputs!$B$87,C{r}<=Inputs!$B$88),Inputs!$B$52*G{r},0)',
            'N':f'IF(C{r}>=Inputs!$B$45,IF(F{r}="Single",Inputs!$B$55,Inputs!$B$44)*CG{r},0)',
            'Q':f'MAX(0,{cf("W",r)})','X':rt('T',r),'Z':cf('V',r),'BB':cf('T',r),'BF':rt('AM',r),
            'BG':f'MAX(0,BG{p}+K{r}-P{r})*(1+IF(E{r}="Working",{work_hsa},{retired_hsa}))',
            'U':f'MAX(0,Inputs!$B$49*G{r}+AL{r}-(T{r}+O{r}+AC{r}+0.85*N{r}))',
            'BJ':f'BH{r}-BI{r}-{cf("O",r)}-{cf("Q",r)}',
            'BO':f'SUM(J{r}:M{r})+BB{r}-SUM(V{r}:W{r})-Y{r}-P{r}',
            'BR':f'Z{r}',
        }
        age=f'IF(Inputs!$B$97=1,C{r},D{r})'
        start_age='MAX(Inputs!$B$10,Inputs!$B$8+1)-Inputs!$B$8+IF(Inputs!$B$97=1,Inputs!$B$8,Inputs!$B$9)'
        start_pos='MAX(1,Inputs!$B$10-Inputs!$B$8)'
        values['R']=f'IF(AND(Inputs!$B$68=1,E{r}<>"Working",{start_age}<60,{age}<MAX(60,{start_age}+5)),MIN(BE{p},INDEX($BE$5:BE{p},{start_pos})*Inputs!$B$69),0)'
        values['S']=f'IF({age}>=MAX(72,Inputs!$B$67),BE{p}/IF({age}=72,27.4,IF({age}<=105,INDEX(Tax_Tables!$B$99:$B$131,{age}-72),INDEX(Tax_Tables!$H$99:$H$113,MIN({age},120)-105))),0)'
        for c,x in values.items(): put(s,f'{c}{r}',active(r,x))


def _diagnostic_single_household(wb: Workbook, *, with_irmaa_history: bool = False,
                                 with_oregon_preview: bool = False,
                                 oregon_years: dict[int, oregon_dated_settlement.Year] | None = None) -> None:
    """Author the household-aware annual formulas used by diagnostic workbooks."""
    s = 'Projection'
    profile_row = input_validation.WORKBOOK_HOUSEHOLD_PROFILE_ROW
    solo = f'EXACT(Inputs!$B${profile_row},"Single")'
    put(s,'CH4',filing_profile.HOUSEHOLD_LABEL,'header')
    for r in range(5, END+1):
        household = '"Joint"' if r == 5 else f'IF(C{r}>Inputs!$B$54,"Survivor","Joint")'
        put(s, f'CH{r}', active(r, f'IF({solo},"Single",{household})'), 'label')
        spouse_age = 'Inputs!$B$9' if r == 5 else f'D{r-1}+1'
        put(s, f'D{r}', active(r, f'IF(CH{r}="Single",0,{spouse_age})'))
        put(s, f'F{r}', active(r, f'IF(CH{r}="Joint","MFJ","Single")'))
        if r > 5:
            expense = f'AW{r}'
            benefit = f'N{r}'
            inherited_expense = cells[s].get(expense) or '=' + original(wb[s], expense)
            for address, formula in ((expense, inherited_expense), (benefit, cells[s][benefit])):
                prior_check = f'F{r}="Single"'
                if prior_check not in formula:
                    raise ValueError(f'Expected legacy survivor condition in {s}!{address}')
                put(s, address, formula.replace(prior_check, f'CH{r}="Survivor"'))
    cash_ledger(with_single_filing_profile=True, with_oregon_preview=with_oregon_preview, oregon_years=oregon_years)
    roth(with_single_filing_profile=True)
    healthcare.configure_single_household(sys.modules[__name__], with_irmaa_history=with_irmaa_history)
    if with_oregon_preview:
        for address, key in (('AC6', 'AcaMagi'), ('R6', 'PremiumCredit')):
            inherited = cells['Healthcare'][address].removeprefix('=')
            quote = oregon_workbook.SELECTED_QUOTE[key]
            put('Healthcare', address, active(6, f'IF({oregon_workbook.ACTIVE},{quote},{inherited})'))


def reporting() -> None:
    """Write the base-plan metrics consumed by the Summary."""
    s='Summary'; h='Inputs!$B$70'; first='MAX(2,Inputs!$B$10-Inputs!$B$8+1)'
    shortfalls = 'Projection!$BR$5:$BR$130'
    eligible=f'AND({h}>={first},MAX(Inputs!$B$8+1,Inputs!$B$10)<60)'
    target=f'INDEX(Cash_Flow!$H$5:$H$130,{first})+INDEX(Roth_Access!$T$5:$T$130,{first})'
    for a,x in {'B5':'=COUNTIF(Inputs!$H$8:$H$69,"VARIES")+COUNTIF(Inputs!$H$86:$H$98,"VARIES")',
        'A12':'First-year savings rate','C12':'Actual savings, including employer contributions, divided by gross household cash receipts plus employer contributions.',
        'B12':'=IF(AND(Inputs!$B$70>=2,Projection!E6="Working",SUM(Cash_Flow!C6,Projection!J6:L6)>0),(SUM(Projection!J6:M6)+MAX(0,Projection!BB6-Projection!V6))/SUM(Cash_Flow!C6,Projection!J6:L6),"")',
        'A19':'Available bridge assets at retirement','B19':f'=IF({eligible},{target},"")',
        'C19':'Opening brokerage balance plus Roth funds available in the first bridge year. See Roth_Access.',
        'B25':'=IF(Inputs!$B$70=0,IF(Inputs!$B$71<>"OK",Inputs!$B$71,IF(Inputs!$B$84<>"OK",Inputs!$B$84,IF(Inputs!$B$99<>"OK",Inputs!$B$99,IF(Inputs!$B$125<>"OK","Check healthcare inputs",IF(Inputs!$B$129<>"OK",Inputs!$B$129,Inputs!$B$133))))),IF(COUNTIF(Healthcare!$T$6:$T$130,"Missing*")+COUNTIF(Healthcare!$T$6:$T$130,"Confirm*")>0,"Check healthcare inputs",IF(COUNTIF(Cash_Flow!$AM$5:$AM$130,"OK")<>Inputs!$B$70,"Check funding calculation",IF(MAX(Projection!$BR$5:$BR$130)<0.01,"YES","NO - cash shortfall"))))',
        'B26':('=IF(B25="YES","None",IF(B25="NO - cash shortfall",'
               f'INDEX(Projection!$B$5:$B$130,MATCH(TRUE(),INDEX(IF(ISNUMBER({shortfalls}),'
               f'{shortfalls}>=0.01,FALSE()),0),0)),""))'),
        'C25':'Checks required spending and tax in each working and retirement year.',
        'A33':'Opening Roth account type','B33':'=IF(Inputs!$B$70=0,"",IF(Inputs!$B$28=2,"Workplace Roth","Roth IRA"))',
        'C33':'New Roth IRA savings and conversions are tracked separately by owner.',
        'A34':'First-year Roth savings below target','B34':'=IF(Inputs!$B$70>=2,Cash_Flow!S6,"")',
        'C34':'An unfunded savings target is separate from a spending or tax shortfall.'}.items(): put(s,a,x)


def reconciliation(*, with_oregon_settlement: bool = False) -> None:
    """Calculate annual reconciliation in the ledger and show its details on Checks."""
    sheet = 'Checks'
    put(sheet, 'A1', 'Model checks', 'title')
    put(sheet, 'A2', 'Review flags a difference above one cent or a funding calculation that needs checking.', 'report_caption')
    put(sheet, 'A3', 'A year can pass these checks and still have unpaid spending or taxes.', 'report_caption')
    diagnostics = {
        'C': 'Cash balance error', 'D': 'Tax balance error', 'E': 'Roth balance error',
        'F': 'Portfolio flow error', 'G': 'Roth draw over access', 'H': 'Negative account balance',
        'K': 'ACA credit reconciliation', 'L': 'HSA over eligible costs', 'M': 'Taxable basis reconciliation',
    }
    row(sheet, 4, ['Year', 'Age', *(diagnostics[col] for col in 'CDEFGH'),
                   'Funding calculation', 'Reconciliation', *(diagnostics[col] for col in 'KLM')], 'header')
    ledger_columns = {col: L(index) for index, col in enumerate(diagnostics, len(CASH_HEADERS) + 1)}
    for col, label in diagnostics.items():
        put('Cash_Flow', f'{ledger_columns[col]}4', label, 'header')
    put('Cash_Flow', 'AM4', 'Reconciliation', 'header')
    for r in range(5, END + 1):
        p = lambda col: pj(col, r)
        prior = lambda col: pj(col, r - 1)
        cash = lambda col: cf(col, r)
        roth = lambda col: rt(col, r)
        rate = f'IF({p("E")}="Working",{investment_results.reference(21)},{investment_results.reference(22)})'
        errors = {
            'C': f'{cash("C")}+SUM({p("V")},{p("W")},{p("Y")})-SUM({cash("N")},{cash("P")},{cash("R")},{cash("T")})',
            'D': f'SUM({cash("F")},{cash("M")})-SUM({cash("N")},{cash("O")})',
            'E': '0' if r == 5 else f'{p("BF")}-({prior("BF")}+{roth("AP")})*(1+{rate})',
            'F': '0' if r == 5 else f'{p("BO")}-SUM({p("J")},{p("K")},{p("L")},{p("M")},{p("BB")})+SUM({p("V")},{p("W")},{p("Y")},{p("P")})',
            'G': f'MAX(0,{p("Y")}-{roth("T")})',
            'H': f'MIN(0,{p("BC")},{p("BE")},{p("BF")},{p("BG")})',
            'K': f'{cash("AC")}-{hc("R", r)}',
            'L': f'MAX(0,{p("P")}-{hc("Q", r)})',
            'M': '0' if r == 5 else f'{p("BD")}-IF({p("BC")}>0,MAX(0,{prior("BD")}-{p("CE")})+{p("CF")},0)',
        }
        for col, formula in errors.items():
            ledger_col = ledger_columns[col]
            put('Cash_Flow', f'{ledger_col}{r}', active(r, formula), 'cents')
            put(sheet, f'{col}{r}', active(r, cash(ledger_col)), 'cents')
        error_range = f'AD{r}:AL{r}'
        extra = f',L{r}="{oregon_dated_settlement.CASH_SCOPE_ERROR}"' if with_oregon_settlement else ''
        status = f'IF(OR(MAX({error_range})>0.01,MIN({error_range})<-0.01,ABS(AW{r})>0.01,L{r}="Check funding convergence"{extra}),"Review","OK")'
        put('Cash_Flow', f'AM{r}', active(r, status))
        for col, formula in {'A': p('B'), 'B': p('C'), 'I': cash('L'), 'J': cash('AM')}.items():
            put(sheet, f'{col}{r}', active(r, formula), 'money')

def guidance(start_sheet):
    """Replace the template's long introduction and explain editable inputs."""
    for address, (value, style) in start_here.CONTENT.items():
        put('README', address, value, style)
    for row in start_sheet.iter_rows():
        for cell in row:
            if cell.value is not None and cell.coordinate not in start_here.CONTENT:
                put('README', cell.coordinate, '')

    styles['Inputs'].update({f'G{row}': 'note' for row in (14, 55, 130, 131, 132)})
    notes = {
        'Inputs': {
            'A1': 'Set up your plan',
            'A2': 'Try the fictional Example plan first. Open Summary to see whether it pays spending and taxes through age 95.',
            'A3': ('=IF(B71<>"OK",B71,IF(B70=0,\'Planning Metrics\'!$B$25,'
                   '"For the example, choose 2 in B4 to compare retirement at 65. Edit shaded inputs for your own plan."))'),
            'A4': 'Scenario to view or edit (1–3)',
            'C4': '=IFERROR(B7,"Choose a scenario")',
            'G4': 'Open Summary',
            'G7': 'Rename the scenario if you change its purpose.',
            'G8': 'Enter your age at the start of the opening year.',
            'G9': 'Enter your spouse’s age at the start of the opening year.',
            'G10': 'Enter the age when wages stop.',
            'G11': 'Enter how many people earn wages.',
            'G12': 'Enter total yearly pay before taxes and deductions.',
            'G13': 'Enter the full annual pay increase, including inflation.',
            'G14': 'Enter expected yearly inflation for general expenses.',
            'A15': 'Investment profile during working years',
            'A16': 'Investment profile in retirement',
            'G15': 'Choose 1, 2 or 3. Compare profiles on Asset_Allocation.',
            'G16': 'Choose 1, 2 or 3. See returns for both profiles on Asset_Allocation.',
            'G25': 'Enter the current value of investments in taxable accounts.',
            'G26': 'Enter the pre-tax IRA and 401(k) balance for the owner in row 97.',
            'G27': 'Enter the combined Roth balance today.',
            'G28': 'Use 1 for Roth IRA or 2 for a Roth 401(k) or other workplace Roth.',
            'G29': 'Enter your first Roth IRA tax year. Use 0 if unknown.',
            'G30': 'Enter Roth IRA contributions and conversions available today.',
            'G31': 'Enter your current health savings account (HSA) balance.',
            'G32': 'Enter combined annual pre-tax 401(k) contributions.',
            'G33': 'Enter what your employer adds each year.',
            'G34': 'Enter your annual health savings account contribution.',
            'G35': 'Enter the annual Roth IRA savings goal for both people.',
            'G36': 'Enter what you spend now, including healthcare.',
            'G37': 'Enter retirement spending. Enter healthcare separately below.',
            'G38': 'Enter mortgage principal and interest included above.',
            'G39': 'Enter the calendar year of your last payment.',
            'G40': 'Enter months paid in that year. January counts as 1.',
            'G41': 'Enter the rate used to estimate your savings target.',
            'G42': 'Enter yearly premiums and care costs before Medicare.',
            'G43': 'Enter yearly Medicare, supplemental and out-of-pocket costs.',
            'G44': 'Enter both yearly benefits for the claim age in row 45.',
            'G45': 'Enter the claim age used for the benefits in row 44.',
            'G46': 'Enter yearly tax-exempt interest. See cash share in row 89.',
            'G47': 'Enter the yearly amount to move from traditional savings to Roth.',
            'G48': 'Use 1 for taxable first or 2 for traditional up to row 49.',
            'G49': 'Enter the income limit after the standard deduction.',
            'G50': 'Enter the account owner’s last age for Roth conversions.',
            'G51': 'Enter your cost basis from your brokerage records.',
            'G52': 'Enter annual taxable income apart from wages. See rows 86–88.',
            'G53': 'Enter the last age to show, up to 125.',
            'G54': 'Enter your age at first death. Use 999 for a two-person plan.',
            'G55': 'Enter a percentage of both benefits. Active value shows the annual survivor benefit.',
            'G56': 'Enter the share of the couple’s spending the survivor needs.',
            'G57': 'Enter the survivor’s share of the couple’s healthcare budget.',
            'G58': 'Enter the age care starts. Use 999 to leave it out.',
            'G59': 'Enter the yearly cost of care in today’s dollars.',
            'G60': 'Enter how many years you expect to pay for long-term care.',
            'G61': 'Enter the tax rate for estimating after-tax net worth.',
            'A62': 'Legacy Marketplace income reference',
            'G62': 'This value supplies the reference ratio on Projection.',
            'G67': 'Enter the age when required withdrawals begin.',
            'G68': 'Use 1 for fixed early withdrawals or 0 to leave them out.',
            'G69': 'Enter the annual rate used to set the fixed payment.',
            'A73': 'ONE-TIME EXPENSES',
            'G86': 'Enter 100% if you can spend all of the other taxable income in row 52.',
            'G87': 'Enter your age when the income starts. Use 0 for the first year.',
            'G88': 'Enter the last age you receive it. Match row 87 for one year.',
            'G89': 'Enter the share paid out in cash. Count the interest once.',
            'G90': 'Enter your share of the opening Roth balance and available basis.',
            'G91': 'Enter your share of planned Roth IRA savings.',
            'G92': 'Enter your spouse’s first Roth IRA tax year. Use 0 if unknown.',
            'G93': 'Enter the first workplace Roth tax year. Use 0 if unknown.',
            'G94': 'Enter the first workplace Roth tax year. Use 0 if unknown.',
            'G95': 'Enter the first withdrawal age. Use 126 to exclude the account.',
            'G96': 'Enter the first withdrawal age. Use 126 to exclude the account.',
            'G97': 'Use 1 for your account or 2 for your spouse’s.',
            'G98': 'Use 1 to include eligible Roth IRA savings or 0 to skip.',
            'G126': 'Enter your share of wages when both people work.',
            'G130': 'Enter the year your opening ages and balances apply to.',
            'G131': 'Enter 0 if your investment returns already include fees.',
            'G132': 'Enter a rate for medical costs or leave blank to use general inflation.',
        },
        'Summary': {
            'A25': 'Can the plan cover its costs?',
            'C25': 'YES means the plan covers spending, healthcare and tax through the selected end age.',
            'A26': 'First year the plan falls short',
            'C26': 'Find this year in Cash_Flow to see what went unpaid.',
            'A27': 'Largest amount unpaid in one year',
            'C27': 'Includes unpaid required spending and taxes.',
            'A30': 'Estimated tax on traditional savings today',
            'C30': 'Uses the tax rate you enter on Inputs.',
            'C34': 'This is the gap in planned savings. Required costs are checked above.',
            'C42': 'Total moved from traditional savings to Roth, in the dollars of each year.',
        },
        'Income_Targeting': {
            'A2': 'Enter an age and a conversion amount to compare costs for one retirement year.',
        },
    }
    for address, value in {
        'J4': 'Jump to',
        'J5': 'Ages and pay',
        'J6': 'Savings and contributions',
        'J7': 'Spending and healthcare',
        'J8': 'Social Security and income',
        'J9': 'End age and later-life costs',
        'J10': 'One-time expenses · all scenarios',
        'J11': 'Account access and taxes',
        'J12': 'Healthcare details',
        'J13': 'Settings for all scenarios',
        'J15': 'Review your result',
        'J16': 'View input decisions',
    }.items():
        put('Inputs', address, value, 'report_section' if address == 'J4' else 'report_link')
    for sheet, cells_by_address in notes.items():
        for address, text in cells_by_address.items():
            put(sheet, address, text)


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Keep diagnostic workbook schemas opt-in until the release gates are complete."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    states = parser.add_mutually_exclusive_group()
    states.add_argument('--test-california-policy', action='store_true',
                        help='Author the explicit California policy in a disposable test candidate.')
    states.add_argument('--test-florida-policy', action='store_true',
                        help='Author the California and Florida state selection pilot without saved market runs.')
    states.add_argument('--test-multi-state-runtime', action='store_true',
                        help='Author a disposable CA and FL draft for desktop risk qualification.')
    states.add_argument('--test-state-filing-preview', action='store_true',
                        help='Author the combined state and household preview without saved results.')
    states.add_argument('--test-ordered-inputs', action='store_true',
                        help='Build the ordered Inputs preview with California and Florida base projections.')
    states.add_argument('--test-ordered-inputs-runtime', action='store_true',
                        help='Build the ordered workbook for Mac native qualification.')
    states.add_argument('--test-ordered-state-catalog-runtime', action='store_true',
                        help='Build the ordered CA, FL and TX workbook for Mac native qualification.')
    states.add_argument('--test-state-filing-runtime', action='store_true',
                        help='Author the combined state and household candidate for native qualification.')
    states.add_argument('--test-texas-annual-preview', action='store_true',
                        help='Author an annual CA, FL and TX preview with no saved market runs.')
    states.add_argument('--test-kansas-annual-preview', action='store_true',
                        help='Author a macro-free Kansas annual preview for Single and Joint in 2027.')
    states.add_argument('--test-kansas-dated-settlement', action='store_true',
                        help='Author guarded Kansas cash years using published 2027 and forecast 2028 rates.')
    states.add_argument('--test-kansas-full-horizon', action='store_true',
                        help='Author a macro-free Kansas projection through age 105.')
    states.add_argument('--test-kansas-live-trial', action='store_true',
                        help='Author Kansas expected-return and fixed stress trial inspection.')
    states.add_argument('--test-kansas-market-receipt', action='store_true',
                        help='Author a macro-free Kansas policy and fiscal receipt diagnostic.')
    states.add_argument('--test-kansas-standard-stresses', action='store_true',
                        help='Inspect standard market stress paths in a macro-free Kansas workbook.')
    states.add_argument('--test-kansas-native-market', action='store_true',
                        help='Authorize a disposable Kansas workbook for desktop saved-batch verification.')
    states.add_argument('--test-kansas-variable-cpi', action='store_true',
                        help='Inspect cumulative inflation and market returns in a macro-free Kansas workbook.')
    states.add_argument('--test-kansas-native-variable-cpi', action='store_true',
                        help='Author the dedicated variable-CPI candidate for desktop batch verification.')
    states.add_argument('--test-kansas-social-security', action='store_true',
                        help='Inspect new Social Security claims after retirement in a macro-free Kansas workbook.')
    states.add_argument('--test-kansas-positive-brokerage', action='store_true',
                        help='Inspect taxable brokerage income and gains in a macro-free Kansas projection.')
    states.add_argument('--test-kansas-signed-brokerage', action='store_true',
                        help='Inspect long-term gains, losses and carryovers in a macro-free Kansas projection.')
    states.add_argument('--test-kansas-invested-live-trial', action='store_true',
                        help='Inspect a seeded Kansas path with invested brokerage and long-term loss carry.')
    states.add_argument('--test-kansas-invested-stresses', action='store_true',
                        help='Inspect standard stress paths with invested Kansas brokerage and signed losses.')
    states.add_argument('--test-kansas-invested-native', action='store_true',
                        help='Author the private invested Kansas workbook for native qualification.')
    states.add_argument('--test-kansas-invested-social-security', action='store_true',
                        help='Inspect Kansas retirement benefits and signed investments in a macro-free annual plan.')
    states.add_argument('--test-kansas-invested-benefit-trials', action='store_true',
                        help='Inspect seeded Kansas benefit and invested-brokerage paths and selected stresses.')
    states.add_argument('--test-oregon-annual-preview', action='store_true',
                        help='Author an Oregon annual preview with no saved market runs.')
    states.add_argument('--test-oregon-dated-context', action='store_true',
                        help='Add dated tax quote diagnostics to the guarded Oregon annual preview.')
    states.add_argument('--test-oregon-dated-settlement', action='store_true',
                        help='Author a guarded 2027–2028 Oregon workbook and expected-return trial.')
    states.add_argument('--test-oregon-dated-marketplace', action='store_true',
                        help='Author a disposable Oregon Marketplace worksheet for 2027 and 2028.')
    states.add_argument('--test-oregon-combined-credit-quote', action='store_true',
                        help='Price both Oregon credits at a supplied IRA withdrawal, without funding results.')
    states.add_argument('--test-oregon-combined-credit-funding', action='store_true',
                        help='Verify automatic annual funding with both Oregon credits.')
    states.add_argument('--test-oregon-combined-credit-settlement', action='store_true',
                        help='Settle both Oregon credits and carry closing balances for one dated year.')
    states.add_argument('--test-oregon-combined-credit-path', action='store_true',
                        help='Link the 2027 Oregon combined-credit settlement to projected 2028.')
    states.add_argument('--test-oregon-ordered-marketplace', action='store_true',
                        help='Use Plan Inputs and State Details for dated Oregon Marketplace estimates.')
    states.add_argument('--test-oregon-ordered-market-preflight', action='store_true',
                        help='Check the ordered Oregon full horizon and v7 live fiscal receipt without VBA.')
    states.add_argument('--test-oregon-ordered-native-market', action='store_true',
                        help='Author an ordered Oregon workbook for native desktop qualification.')
    states.add_argument('--test-ordered-state-catalog-preflight', action='store_true',
                        help='Check four resident states with the ordered editor and live trials.')
    states.add_argument('--test-ordered-state-catalog-marketplace-preflight', action='store_true',
                        help='Inspect dated Oregon Marketplace paths in the shared macro-free workbook.')
    states.add_argument('--test-ordered-state-catalog-ira-credit-preview', action='store_true',
                        help='Inspect Oregon taxable IRA withdrawals with the retirement-income credit.')
    states.add_argument('--test-ordered-state-catalog-combined-credit-intake', action='store_true',
                        help='Check ordered Oregon facts for the private two-year credit path.')
    states.add_argument('--test-ordered-state-catalog-combined-credit-bound', action='store_true',
                        help='Bind the private two-year Oregon credit path to ordered assumptions.')
    states.add_argument('--test-ordered-state-catalog-combined-credit-live-spending', action='store_true',
                        help='Recalculate private Oregon spending from the selected ordered form.')
    states.add_argument('--test-ordered-state-catalog-shared-combined-credit', action='store_true',
                        help='Author the private two-year Oregon combined-credit common cash projection.')
    states.add_argument('--test-ordered-state-catalog-shared-combined-credit-133', action='store_true',
                        help='Author the private Oregon shared cash projection with the 133%% Marketplace cutoff.')
    states.add_argument('--test-ordered-state-catalog-shared-combined-credit-trial', action='store_true',
                        help='Inspect the guarded Oregon two-year combined-credit stress trials.')
    states.add_argument('--test-ordered-state-catalog-shared-combined-credit-upper', action='store_true',
                        help='Inspect Oregon shared annual and trial cash across the 400%% Marketplace cutoff.')
    states.add_argument('--test-ordered-oregon-kansas-live-annual', action='store_true',
                        help='Calculate live Oregon and Kansas annual cash in one private workbook.')
    states.add_argument('--test-ordered-oregon-kansas-live-trial', action='store_true',
                        help='Inspect three guarded two-year Oregon trials in the shared workbook.')
    states.add_argument('--test-ordered-six-state-native-source', action='store_true',
                        help='Prepare the guarded six-state source with empty native capture targets.')
    states.add_argument('--test-ordered-six-state-stable-return-source', action='store_true',
                        help='Prepare the private six-state capture source with stable return parameters.')
    states.add_argument('--test-ordered-six-state-retirement-native-source', action='store_true',
                        help='Prepare the six-state source with combined-credit retirement cash and blank capture targets.')
    states.add_argument('--test-shared-missouri-brokerage-intake', action='store_true',
                        help='Verify Missouri owner brokerage inputs in a private, macro-free shared workbook.')
    states.add_argument('--test-ordered-oregon-kansas-cash-settlement', action='store_true',
                        help='Review Oregon and Kansas cash and selected trials in one private workbook.')
    states.add_argument('--test-ordered-kansas-dated-savings', action='store_true',
                        help='Author a private shared Kansas workbook with one dated payroll year.')
    states.add_argument('--test-ordered-oregon-kansas-live-medicare', action='store_true',
                        help='Add a guarded 2029 Oregon Medicare cash year for Single households.')
    states.add_argument('--test-ordered-oregon-sampled-cpi-comparison', action='store_true',
                        help='Check typed Oregon funding proposals against a live selected inflation path.')
    states.add_argument('--test-ordered-oregon-sampled-cpi-automatic', action='store_true',
                        help='Find the first guarded Oregon funding request on a selected inflation path.')
    states.add_argument('--test-ordered-oregon-sampled-cpi-common', action='store_true',
                        help='Inspect certified Oregon sampled inflation in the common trial ledgers.')
    states.add_argument('--test-ordered-oregon-sampled-cpi-medicare', action='store_true',
                        help='Inspect sampled Oregon Medicare cash for supported Single and Joint households.')
    states.add_argument('--test-ordered-state-catalog-retirement-credit-guard', action='store_true',
                        help='Withhold potentially eligible Oregon retirement-income credit scenarios.')
    states.add_argument('--test-ordered-state-catalog-marketplace-native', action='store_true',
                        help='Author a private native candidate for dated Oregon Marketplace coverage.')
    states.add_argument('--test-ordered-five-state-preflight', action='store_true',
                        help='Check the guarded annual Kansas calculation in the ordered state catalog.')
    states.add_argument('--test-ordered-five-state-trials', action='store_true',
                        help='Check guarded Kansas fixed-inflation trials in the ordered state catalog.')
    states.add_argument('--test-ordered-five-state-marketplace-trials', action='store_true',
                        help='Inspect Oregon Marketplace and Kansas variable-inflation trials in one shared workbook.')
    states.add_argument('--test-ordered-five-state-receipt-preflight', action='store_true',
                        help='Check the separate Kansas and Oregon fiscal receipts in the ordered workbook.')
    states.add_argument('--test-ordered-five-state-invested-annual', action='store_true',
                        help='Review invested Kansas annual cash in the private shared workbook.')
    states.add_argument('--test-ordered-five-state-invested-trial', action='store_true',
                        help='Inspect a seeded invested Kansas pair in the private shared workbook.')
    states.add_argument('--test-ordered-five-state-invested-stresses', action='store_true',
                        help='Inspect seeded pairs and standard Kansas stresses in the private shared workbook.')
    states.add_argument('--test-ordered-five-state-invested-settlement', action='store_true',
                        help='Verify the selected Kansas trial cash and tax before capture.')
    states.add_argument('--test-ordered-five-state-invested-native', action='store_true',
                        help='Build the private shared native workbook with invested Kansas receipts.')
    states.add_argument('--test-ordered-state-catalog-native', action='store_true',
                        help='Author the private four-state ordered desktop candidate.')
    states.add_argument('--test-oregon-market-receipt', action='store_true',
                        help='Inspect Oregon market receipt freshness without enabling saved results.')
    states.add_argument('--test-oregon-full-horizon', action='store_true',
                        help='Author guarded dated Oregon projections and live trials through age 105.')
    states.add_argument('--test-oregon-native-market', action='store_true',
                        help='Author an Oregon workbook for native desktop market qualification.')
    states.add_argument('--test-state-catalog-runtime', action='store_true',
                        help='Author a disposable CA, FL and TX native runtime draft.')
    household = parser.add_mutually_exclusive_group()
    household.add_argument('--test-single-filing-profile', action='store_true',
                           help='Author a disposable Joint or Single workbook without native market risk.')
    household.add_argument('--test-single-native-profile', action='store_true',
                           help='Author disposable annual Joint or Single trials without saving market results.')
    household.add_argument('--test-single-irmaa-history', action='store_true',
                           help='Verify dated Medicare return inputs and inspect annual trials without saved results.')
    household.add_argument('--test-single-native-identity', action='store_true',
                           help='Verify the California Single filing and Medicare risk identity without saving results.')
    household.add_argument('--test-single-native-candidate', action='store_true',
                           help='Author a disposable California filing candidate for the Mac risk harness.')
    options = parser.parse_args(argv)
    old_filing_mode = any((options.test_single_filing_profile, options.test_single_native_profile,
                           options.test_single_irmaa_history, options.test_single_native_identity,
                           options.test_single_native_candidate))
    if (options.test_florida_policy or options.test_multi_state_runtime) and old_filing_mode:
        parser.error('Use the Florida state pilot separately from the Single filing workbook.')
    if (options.test_ordered_inputs or options.test_ordered_inputs_runtime or options.test_state_filing_preview or options.test_state_filing_runtime
            or options.test_texas_annual_preview or options.test_state_catalog_runtime
            or options.test_ordered_kansas_dated_savings
            or options.test_ordered_state_catalog_runtime
            or options.test_kansas_annual_preview
            or options.test_oregon_annual_preview or options.test_oregon_dated_context
            or options.test_oregon_dated_settlement or options.test_oregon_dated_marketplace
            or options.test_oregon_combined_credit_quote
            or options.test_oregon_combined_credit_funding
            or options.test_oregon_combined_credit_settlement
            or options.test_oregon_combined_credit_path
            or options.test_oregon_ordered_marketplace
            or options.test_oregon_ordered_market_preflight
            or options.test_oregon_ordered_native_market
            or options.test_ordered_state_catalog_preflight
            or options.test_ordered_five_state_preflight
            or options.test_ordered_five_state_trials
            or options.test_ordered_five_state_marketplace_trials
            or options.test_ordered_five_state_receipt_preflight
            or options.test_ordered_state_catalog_native
            or options.test_ordered_state_catalog_ira_credit_preview
            or options.test_ordered_state_catalog_combined_credit_intake
            or options.test_ordered_state_catalog_combined_credit_bound
            or options.test_ordered_state_catalog_combined_credit_live_spending
            or options.test_ordered_state_catalog_shared_combined_credit
            or options.test_ordered_state_catalog_shared_combined_credit_133
            or options.test_ordered_state_catalog_shared_combined_credit_trial
            or options.test_ordered_state_catalog_shared_combined_credit_upper
            or options.test_ordered_oregon_kansas_live_annual
            or options.test_ordered_oregon_kansas_live_trial
            or options.test_ordered_oregon_kansas_live_medicare
            or options.test_ordered_oregon_kansas_cash_settlement
            or options.test_ordered_six_state_retirement_native_source
            or options.test_shared_missouri_brokerage_intake
            or options.test_ordered_oregon_sampled_cpi_comparison
            or options.test_ordered_oregon_sampled_cpi_automatic
            or options.test_ordered_oregon_sampled_cpi_common
            or options.test_ordered_oregon_sampled_cpi_medicare
            or options.test_ordered_six_state_native_source
            or options.test_ordered_six_state_stable_return_source
            or options.test_ordered_state_catalog_retirement_credit_guard
            or options.test_ordered_state_catalog_marketplace_preflight
            or options.test_ordered_five_state_invested_annual
            or options.test_ordered_five_state_invested_trial
            or options.test_ordered_five_state_invested_stresses
            or options.test_ordered_five_state_invested_settlement
            or options.test_ordered_five_state_invested_native
            or options.test_ordered_state_catalog_marketplace_native
            or options.test_oregon_market_receipt
            or options.test_oregon_full_horizon or options.test_oregon_native_market
            or options.test_kansas_dated_settlement or options.test_kansas_full_horizon
            or options.test_kansas_live_trial or options.test_kansas_market_receipt
            or options.test_kansas_standard_stresses or options.test_kansas_native_market
            or options.test_kansas_variable_cpi or options.test_kansas_native_variable_cpi
            or options.test_kansas_social_security or options.test_kansas_positive_brokerage
            or options.test_kansas_signed_brokerage or options.test_kansas_invested_live_trial
            or options.test_kansas_invested_stresses or options.test_kansas_invested_native
            or options.test_kansas_invested_social_security or options.test_kansas_invested_benefit_trials
            ) and old_filing_mode:
        parser.error('Select the combined state and filing mode on its own.')
    return options


def main() -> None:
    """Compile a plan for the workbook packager."""
    options = _arguments()
    template_sha256 = plan_digest(options.source)
    wb=load_workbook(options.source,data_only=False)
    if any(s in wb.sheetnames for s in MODULES): raise SystemExit('Use the pre-phase-1 horizon workbook as the build baseline.')
    m=sys.modules[__name__]
    with_filing_candidate = options.test_single_native_candidate
    with_filing_identity = options.test_single_native_identity or with_filing_candidate
    legacy_oregon = (options.test_oregon_annual_preview or options.test_oregon_dated_context
                     or options.test_oregon_market_receipt)
    preflight = options.test_oregon_ordered_market_preflight
    invested_kansas_native = options.test_ordered_five_state_invested_native
    marketplace_native = options.test_ordered_state_catalog_marketplace_native or invested_kansas_native
    shared_native = options.test_ordered_state_catalog_native or marketplace_native
    ordered_native = options.test_oregon_ordered_native_market or shared_native
    ira_credit_preview = options.test_ordered_state_catalog_ira_credit_preview
    missouri_intake = options.test_shared_missouri_brokerage_intake
    retirement_source = options.test_ordered_six_state_retirement_native_source or missouri_intake
    stable_parameters = options.test_ordered_six_state_stable_return_source or retirement_source
    native_source = options.test_ordered_six_state_native_source or stable_parameters
    kansas_dated_savings = options.test_ordered_kansas_dated_savings
    cash_settlement = options.test_ordered_oregon_kansas_cash_settlement or native_source or kansas_dated_savings
    shared_live_trial = options.test_ordered_oregon_kansas_live_trial or cash_settlement
    sampled_medicare = options.test_ordered_oregon_sampled_cpi_medicare or retirement_source
    shared_medicare = options.test_ordered_oregon_kansas_live_medicare or cash_settlement or sampled_medicare
    common_oregon_cpi = options.test_ordered_oregon_sampled_cpi_common or sampled_medicare
    automatic_oregon_cpi = options.test_ordered_oregon_sampled_cpi_automatic or common_oregon_cpi
    sampled_oregon_cpi = options.test_ordered_oregon_sampled_cpi_comparison or automatic_oregon_cpi
    shared_live_annual = (options.test_ordered_oregon_kansas_live_annual or shared_live_trial or shared_medicare
                          or sampled_oregon_cpi)
    upper_marketplace = options.test_ordered_state_catalog_shared_combined_credit_upper
    market_trial = options.test_ordered_state_catalog_shared_combined_credit_trial or upper_marketplace
    shared_oregon_combined = (
        state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA if sampled_medicare else
        state_catalog.ORDERED_SHARED_NATIVE_SOURCE_SCHEMA if native_source else
        state_catalog.ORDERED_SHARED_CASH_SETTLEMENT_SCHEMA if cash_settlement else
        state_catalog.ORDERED_OREGON_COMMON_CPI_SCHEMA if common_oregon_cpi else
        state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA if automatic_oregon_cpi else
        state_catalog.ORDERED_OREGON_SAMPLED_CPI_SCHEMA if sampled_oregon_cpi else
        state_catalog.ORDERED_SHARED_OR_KS_MEDICARE_SCHEMA if shared_medicare else
        state_catalog.ORDERED_SHARED_OR_KS_TRIAL_SCHEMA if shared_live_trial else
        state_catalog.ORDERED_SHARED_OR_KS_LIVE_SCHEMA if shared_live_annual else
        state_catalog.ORDERED_SHARED_CREDIT_UPPER_SCHEMA if upper_marketplace else
        state_catalog.ORDERED_SHARED_CREDIT_TRIAL_SCHEMA if options.test_ordered_state_catalog_shared_combined_credit_trial else
        state_catalog.ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA if options.test_ordered_state_catalog_shared_combined_credit_133 else
        state_catalog.ORDERED_SHARED_COMBINED_CREDIT_SCHEMA if options.test_ordered_state_catalog_shared_combined_credit else None
    )
    live_oregon_spending = (options.test_ordered_state_catalog_combined_credit_live_spending
                           or shared_oregon_combined is not None and not shared_live_annual)
    combined_credit_bound = options.test_ordered_state_catalog_combined_credit_bound or live_oregon_spending
    combined_credit_intake = options.test_ordered_state_catalog_combined_credit_intake or combined_credit_bound or shared_live_annual
    retirement_credit_guard = options.test_ordered_state_catalog_retirement_credit_guard
    invested_kansas_settlement = (options.test_ordered_five_state_invested_settlement
                                  or invested_kansas_native or cash_settlement)
    invested_kansas_stresses = options.test_ordered_five_state_invested_stresses or invested_kansas_settlement
    invested_kansas_trial = options.test_ordered_five_state_invested_trial or invested_kansas_stresses
    invested_kansas_annual = options.test_ordered_five_state_invested_annual or invested_kansas_trial or shared_live_annual
    shared_kansas_receipt = options.test_ordered_five_state_receipt_preflight or invested_kansas_annual
    shared_kansas_marketplace = options.test_ordered_five_state_marketplace_trials or shared_kansas_receipt
    shared_kansas_live = options.test_ordered_five_state_trials or shared_kansas_marketplace
    shared_kansas = options.test_ordered_five_state_preflight or shared_kansas_live
    # Every state of the shared state quote is admitted, Missouri among them.
    shared_quote = shared_kansas
    marketplace_preflight = (options.test_ordered_state_catalog_marketplace_preflight
                             or retirement_credit_guard or shared_kansas_marketplace or combined_credit_intake)
    shared_preflight = options.test_ordered_state_catalog_preflight or marketplace_preflight or ira_credit_preview or shared_kansas
    native_oregon = options.test_oregon_native_market or ordered_native
    with_oregon_full_horizon = options.test_oregon_full_horizon or native_oregon or preflight or shared_preflight
    ordered_oregon = options.test_oregon_ordered_marketplace or preflight or ordered_native or shared_preflight
    payroll_editor = (state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR if invested_kansas_native else
                      state_catalog.ORDERED_MARKETPLACE_NATIVE_EDITOR if marketplace_native else
                      state_catalog.ORDERED_NATIVE_EDITOR if shared_native else
                      oregon_state_details.NATIVE_VERSION if ordered_native else
                      state_catalog.ORDERED_OREGON_COMMON_MEDICARE_EDITOR if sampled_medicare else
                      state_catalog.ORDERED_SHARED_NATIVE_SOURCE_EDITOR if native_source else
                      state_catalog.ORDERED_SHARED_CASH_SETTLEMENT_EDITOR if cash_settlement else
                      state_catalog.ORDERED_OREGON_COMMON_CPI_EDITOR if common_oregon_cpi else
                      state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_EDITOR if automatic_oregon_cpi else
                      state_catalog.ORDERED_OREGON_SAMPLED_CPI_EDITOR if sampled_oregon_cpi else
                      state_catalog.ORDERED_SHARED_OR_KS_MEDICARE_EDITOR if shared_medicare else
                      state_catalog.ORDERED_SHARED_OR_KS_TRIAL_EDITOR if shared_live_trial else
                      state_catalog.ORDERED_SHARED_OR_KS_LIVE_EDITOR if shared_live_annual else
                      state_catalog.ORDERED_COMBINED_CREDIT_EDITOR if combined_credit_intake else
                      state_catalog.ORDERED_IRA_CREDIT_PREVIEW_EDITOR if ira_credit_preview else
                      state_catalog.ORDERED_RETIREMENT_GUARD_EDITOR if retirement_credit_guard else
                      state_catalog.KANSAS_MARKETPLACE_EDITOR if shared_kansas_marketplace else
                      state_catalog.ORDERED_MARKETPLACE_PREVIEW_EDITOR if marketplace_preflight else
                      state_catalog.KANSAS_EDITOR if shared_kansas else
                      state_catalog.ORDERED_PREVIEW_EDITOR if shared_preflight else None)
    with_marketplace = (options.test_oregon_dated_marketplace or options.test_oregon_ordered_marketplace
                        or marketplace_preflight or marketplace_native)
    combined_credit_settlement = options.test_oregon_combined_credit_settlement
    combined_credit_funding = options.test_oregon_combined_credit_funding or combined_credit_settlement
    combined_credit_quote = options.test_oregon_combined_credit_quote or combined_credit_funding
    combined_credit_path = options.test_oregon_combined_credit_path or combined_credit_bound
    with_oregon_settlement = (options.test_oregon_dated_settlement or with_oregon_full_horizon or with_marketplace
                              or combined_credit_quote or combined_credit_path)
    with_oregon_preview = legacy_oregon or with_oregon_settlement
    catalog_runtime = options.test_state_catalog_runtime or options.test_ordered_state_catalog_runtime
    ordered_runtime = options.test_ordered_inputs_runtime or options.test_ordered_state_catalog_runtime
    with_state_catalog = options.test_texas_annual_preview or catalog_runtime or with_oregon_preview
    with_state_preview = (options.test_ordered_inputs or options.test_state_filing_preview
                          or options.test_texas_annual_preview or with_oregon_preview)
    with_state_runtime = ordered_runtime or options.test_state_filing_runtime or catalog_runtime
    with_state_filing = with_state_preview or with_state_runtime
    with_multi_state_policy = options.test_florida_policy or options.test_multi_state_runtime or with_state_filing
    with_state_policy = options.test_california_policy or with_filing_identity or with_multi_state_policy
    with_history = options.test_single_irmaa_history or with_filing_identity or with_state_filing
    with_kansas_native = options.test_kansas_native_market or options.test_kansas_native_variable_cpi
    with_kansas_social_security = options.test_kansas_social_security
    with_kansas_invested_social = options.test_kansas_invested_social_security
    with_kansas_invested_benefit_trials = options.test_kansas_invested_benefit_trials
    with_kansas_variable_cpi = (options.test_kansas_variable_cpi or options.test_kansas_native_variable_cpi
                                or with_kansas_social_security)
    with_kansas_stresses = options.test_kansas_standard_stresses or with_kansas_native or with_kansas_variable_cpi
    with_kansas_invested_native = options.test_kansas_invested_native
    with_kansas_receipt = options.test_kansas_market_receipt or with_kansas_stresses or with_kansas_invested_native
    with_kansas_invested = (options.test_kansas_invested_live_trial or options.test_kansas_invested_stresses
                            or with_kansas_invested_native or with_kansas_invested_benefit_trials)
    with_kansas_trial = options.test_kansas_live_trial or with_kansas_receipt or with_kansas_invested
    trial_diagnostic = options.test_single_native_profile or with_history or with_kansas_trial
    kansas_brokerage: kansas_annual_preview.Brokerage | None = None
    if options.test_kansas_signed_brokerage or with_kansas_invested or with_kansas_invested_social:
        kansas_brokerage = 'signed'
    elif options.test_kansas_positive_brokerage:
        kansas_brokerage = 'positive'
    with_kansas_full_horizon = options.test_kansas_full_horizon or with_kansas_trial or kansas_brokerage is not None
    with_kansas_dated = options.test_kansas_dated_settlement or with_kansas_full_horizon
    with_kansas_preview = options.test_kansas_annual_preview or with_kansas_dated
    diagnostic = options.test_single_filing_profile or trial_diagnostic or with_kansas_preview
    ordered_inputs = options.test_ordered_inputs or ordered_runtime or ordered_oregon
    inputs(wb, with_single_filing_profile=diagnostic, with_irmaa_history=with_history,
           with_state_filing=with_state_filing or with_kansas_preview, with_ordered_inputs=ordered_inputs)
    oregon_years = (oregon_dated_settlement.configure(m, full_horizon=with_oregon_full_horizon,
                                                    with_marketplace=with_marketplace, ordered=ordered_oregon,
                                                    payroll_editor=payroll_editor)
                    if with_oregon_settlement else None)
    if shared_medicare:
        assert oregon_years is not None
        year = oregon_shared_live_annual.MEDICARE_YEAR
        oregon_years[year] = replace(oregon_years[year],ira_credit=True)
        if sampled_medicare:
            for date in (2030, 2031):
                oregon_years[date] = replace(oregon_years[date], ira_credit=True)
    ordinary_oregon_scope = cells['Inputs'].get('B147')
    if legacy_oregon:
        oregon_workbook.configure(m)
    cash_ledger(with_oregon_preview=legacy_oregon, oregon_years=oregon_years)
    roth()
    kansas_years = (kansas_annual_preview.planning_facts(annual_end=END, rows=state_catalog.KANSAS_CANONICAL_ROWS,
                                                        with_market_receipt=shared_kansas_receipt,
                                                        invested=invested_kansas_annual)
                    if shared_kansas else
                    kansas_annual_preview.planning_facts(annual_end=END if with_kansas_full_horizon else None,
                                                        with_market_receipt=with_kansas_receipt,
                                                        native=with_kansas_native or with_kansas_invested_native,
                                                        brokerage=kansas_brokerage)
                    if with_kansas_dated
                    else {6: kansas_annual_preview.facts()} if with_kansas_preview else None)
    invested_candidates: dict[int, list[str]] | None = {} if invested_kansas_trial else None
    funding(wb, with_multi_state_policy=with_multi_state_policy, with_oregon_preview=legacy_oregon,
            oregon_years=oregon_years, kansas_years=kansas_years,
            shared_oregon_combined=shared_oregon_combined, candidates_by_year=invested_candidates)
    projection(wb)
    reporting()
    risk_cleanup.configure(m, wb)
    reconciliation(with_oregon_settlement=with_oregon_settlement)
    tax_policy.configure(m,wb, with_single_filing_profile=diagnostic, with_multi_state_policy=with_multi_state_policy,
                         with_oregon_preview=legacy_oregon,
                         with_state_table=with_state_catalog and not with_oregon_preview)
    if with_oregon_full_horizon:
        oregon_dated_settlement.bind_cash_basis(m)
    if with_state_policy:
        tax_policy.configure_workbook_state_policy(put, with_single_filing_profile=diagnostic,
                                                  with_multi_state_policy=with_multi_state_policy,
                                                  with_state_filing=with_state_filing,
                                                  with_state_catalog=with_state_catalog,
                                                  with_oregon_preview=with_oregon_preview,
                                                  with_shared_kansas=shared_kansas,
                                                  with_shared_quote=shared_quote)
    if shared_kansas:
        kansas_annual_preview.configure_shared(m, invested=invested_kansas_annual, dated_savings=kansas_dated_savings)
    if kansas_dated_savings:
        kansas_dated_savings_workbook.configure_facts(m)
    if shared_kansas_receipt:
        check = cells['Inputs']['B129'][1:]
        put('Inputs', 'B129', f'=IF(AND(EXACT(B136,"KS"),NOT({kansas_market_receipt.SHEET}!$B$3)),'
            f'"Restore the Kansas published tax figures",{check})', 'note')
    if with_filing_identity or with_state_filing:
        put('Tax_Tables', WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_LABEL, 'note')
        filing_schema = state_filing.FILING_SCHEMA if with_state_filing else WORKBOOK_FILING_SCHEMA
        put('Tax_Tables', WORKBOOK_FILING_SCHEMA_CELL, filing_schema, 'note')
    published_tax.configure(m)
    roth_contributions.configure(m)
    tax_policy.bind_projection(m,lambda r,k:fd(funding_search.columns(tax_policy)[k],group(r)+STEPS-1))
    # Any workbook that admits several taxing states names the state columns for no one state.
    if with_oregon_preview or catalog_runtime:
        put('Projection', 'AS4', 'State taxable income', 'header')
        put('Projection', 'AT4', 'State income tax', 'header')
    healthcare.configure(m,wb, with_single_filing_profile=diagnostic, with_irmaa_history=with_history)
    targeting.configure(m,wb, with_multi_state_policy=with_multi_state_policy, with_oregon_preview=with_oregon_preview)
    for address, value in example_asset_cells().items():
        put('Asset_Allocation', address, value)
    put('Asset_Allocation','A22','Market risk uses these correlations. Keep the diagonal at 1.00 and matching values on either side equal.')
    put('Asset_Allocation','A91','The early-loss tests apply to stocks. Other assets keep their assumed returns.')
    put('Summary','B5','=COUNTIF(Inputs!$H$8:$H$69,"VARIES")+COUNTIF(Inputs!$H$86:$H$98,"VARIES")+COUNTIF(Inputs!$H$101:$H$124,"VARIES")+COUNTIF(Inputs!$H$126:$H$128,"VARIES")')
    put('Summary','A41','Marketplace MAGI as % of poverty guideline')
    rr='MAX(2,Inputs!$B$10-Inputs!$B$8+1)'
    guard=f'AND(Inputs!$B$70>={rr},Inputs!$B$101=1,INDEX(Healthcare!$O$5:$O$130,MIN(126,{rr}))>0)'
    put('Summary','B41',f'=IF({guard},INDEX(Healthcare!$AD$5:$AD$130,{rr}),"")')
    put('Summary','C41','Shown for the first retirement year when an eligible Marketplace quote is modeled.')
    modeled_taxes = 'Federal income tax and any modeled state income tax' if with_multi_state_policy else 'Federal and California income tax'
    put('Summary','C38',f'{modeled_taxes}, payroll taxes, and any applicable AMT or investment income tax.')
    put('Summary','C40','Tax liability from the first year without modeled wages.')
    put('Summary','A44','HEALTHCARE AT RETIREMENT','band')
    for r, title, col in [(45,'Gross annual healthcare','P'),(46,'Marketplace premium credit','R'),(47,'Net annual healthcare','S')]:
        put('Summary',f'A{r}',title,'label')
        put('Summary',f'B{r}',f'=IF(Inputs!$B$70>={rr},INDEX(Healthcare!${col}$5:${col}$130,{rr}),"")','summary_money')
    put('Summary','C47','After Marketplace credit, before HSA reimbursement. See Healthcare for coverage by person.','note')
    put('Income_Targeting','C38','Counts sweep rows that fully fund the requested conversion.','note')
    put('Income_Targeting','C39','Counts requests limited by cash, balances or the withdrawal policy.','note')
    guidance(wb['README'])
    for row in investment_results.RETIRED_ROWS:
        for cell in wb['Inputs'][row]:
            if cell.value is not None or cell.coordinate in cells['Inputs']:
                put('Inputs', cell.coordinate, '')
    dashboard.configure(put)
    plan_report.move_metrics(wb['Summary'], cells['Summary'], styles['Summary'], put)
    plan_report.configure(put, with_single_filing_profile=diagnostic, with_state_filing=with_state_filing)
    risk_presentation.configure(put, plan_report.display_dollars, plan_report.price_index_at,
                                plan_report.FUTURE_VIEW)
    if with_state_policy:
        plan_report.configure_policy_scope(put, with_single_filing_profile=diagnostic,
                                           with_multi_state_policy=with_multi_state_policy,
                                           with_state_filing=with_state_filing, with_state_catalog=with_state_catalog,
                                           with_oregon_preview=with_oregon_preview,
                                           with_oregon_settlement=with_oregon_settlement,
                                           with_oregon_full_horizon=with_oregon_full_horizon,
                                           with_shared_kansas=shared_kansas)
    def is_tax_formula(address):
        value = cells['Tax_Tables'].get(address, wb['Tax_Tables'][address].value)
        return isinstance(value, str) and value.startswith('=')
    risk_workbook.configure_freshness(put, is_tax_formula=is_tax_formula)
    if trial_diagnostic:
        _diagnostic_single_household(wb, with_irmaa_history=with_history, with_oregon_preview=legacy_oregon,
                                     oregon_years=oregon_years)
    if shared_kansas:
        kansas_annual_preview.bind_shared_cash_scope(m)
    if with_marketplace:
        oregon_marketplace_worksheet.bind_healthcare(m, ordered=ordered_oregon)
    kansas_display = ({(sheet, address): cells[sheet][address]
                       for sheet, address in kansas_market_workbook.DISPLAY_FIELDS}
                      if with_kansas_native or with_kansas_invested_native else {})
    if with_kansas_trial:
        kansas_annual_preview.configure(m, dated=True, full_horizon=True, with_live_trial=True,
                                        with_market_receipt=with_kansas_receipt, with_standard_stresses=with_kansas_stresses,
                                        social_security=with_kansas_social_security or with_kansas_invested_benefit_trials,
                                        brokerage=kansas_brokerage)
    market_display = ({(sheet, address): cells[sheet][address]
                       for sheet, address in oregon_market_workbook.DISPLAY_FIELDS}
                      if native_oregon else {})
    native_risk.configure(m, wb, with_state_policy=with_state_policy,
                          with_single_native_profile=trial_diagnostic, with_irmaa_history=with_history,
                          with_filing_identity=with_filing_identity, with_filing_candidate=with_filing_candidate,
                          with_multi_state_pilot=options.test_florida_policy,
                          with_multi_state_runtime=options.test_multi_state_runtime,
                          with_state_filing_preview=with_state_preview,
                          with_state_filing_runtime=with_state_runtime,
                          with_state_catalog=with_state_catalog, with_oregon_preview=with_oregon_preview,
                          with_oregon_settlement=with_oregon_settlement,
                          with_oregon_marketplace=with_marketplace,
                          with_oregon_state_details=ordered_oregon,
                          with_oregon_full_horizon=with_oregon_full_horizon, with_kansas_trial=with_kansas_trial,
                          with_oregon_ira_credit=ira_credit_preview or common_oregon_cpi, with_kansas_stresses=with_kansas_stresses,
                          with_kansas_native=with_kansas_native, with_shared_kansas_trial=shared_kansas_live,
                          with_invested_kansas_trial=invested_kansas_trial,
                          with_kansas_dated_savings=kansas_dated_savings)
    if native_oregon:
        oregon_market_workbook.configure(m, wb, oregon_years, END, market_display, ordered=ordered_native,
                                        shared=shared_native, marketplace=marketplace_native,
                                        kansas=invested_kansas_native, kansas_invested=invested_kansas_native)
    if (preflight or shared_preflight) and not invested_kansas_native:
        if sampled_medicare:
            oregon_dated_settlement.record_marketplace_basis(m)
        oregon_market_workbook.configure_preflight(m, oregon_years, END, shared=shared_preflight,
                                                   marketplace=marketplace_preflight, credit_guard=retirement_credit_guard,
                                                   ira_credit=ira_credit_preview,
                                                   combined_editor=payroll_editor if sampled_medicare else None)
    if shared_kansas:
        if invested_kansas_trial:
            inspection = native_risk.filing_inspection_formula(with_state_policy=True, with_irmaa_history=True)
            kansas_shared_invested_trial.configure_selector(
                m, inspection, native_risk.listed_trial_codes('B3', with_diagnostic=False),
                with_standard_stresses=invested_kansas_stresses,
            )
        elif shared_kansas_live and not invested_kansas_annual:
            inspection = native_risk.filing_inspection_formula(with_state_policy=True, with_irmaa_history=True)
            kansas_annual_preview.configure_shared_trial(
                m, inspection, native_risk.listed_trial_codes('B3', with_diagnostic=False),
                variable_cpi=shared_kansas_marketplace)
        else:
            kansas_annual_preview.guard_shared_trial(m)
        if invested_kansas_trial:
            trial_years = kansas_annual_preview.planning_facts(
                annual_end=END, rows=state_catalog.KANSAS_CANONICAL_ROWS, with_market_receipt=True, invested=True, trial=True,
            )
            assert invested_candidates is not None
            kansas_shared_invested_trial.configure_years(m, trial_years, invested_candidates,
                                                         dated_savings=kansas_dated_savings)
            if invested_kansas_settlement:
                kansas_invested_settlement.configure(m, END)
            put('Risk_Trials', 'C7', kansas_variable_cpi.shared_cash_capture(cells['Risk_Trials']['C7'], END), 'whole')
        elif shared_kansas_marketplace:
            kansas_variable_cpi.configure_shared_trial_checks(m, kansas_years, END)
        schema = (state_catalog.KANSAS_MARKETPLACE_TRIAL_SCHEMA if shared_kansas_marketplace else
                  state_catalog.KANSAS_TRIAL_SCHEMA if shared_kansas_live else state_catalog.KANSAS_RISK_SCHEMA)
        if shared_kansas_receipt:
            end_age = native_risk.trial_end_age(native_risk.CONTROL, 'Inputs!$B$53')
            kansas_market_receipt.configure(m, stress_end_age=end_age, variable_cpi=True, shared=True,
                                            invested_annual=invested_kansas_annual and not invested_kansas_trial,
                                            invested_trial=invested_kansas_trial, invested_stresses=invested_kansas_stresses,
                                            invested_settlement=invested_kansas_settlement)
            put('Risk_Trials', 'C7', kansas_market_receipt.shared_capture(cells['Risk_Trials']['C7']), 'whole')
            schema = (state_catalog.KANSAS_INVESTED_ANNUAL_SCHEMA if invested_kansas_annual
                      else state_catalog.KANSAS_RECEIPT_SCHEMA)
            if invested_kansas_native:
                from shared_kansas_invested_runner import configure_receipt

                put('Risk_Data', 'Z1', kansas_market_receipt.shared_freshness(cells['Risk_Data']['Z1']), 'report_caption')
                configure_receipt(m)
                schema = state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA
        if invested_kansas_trial:
            if not invested_kansas_native:
                schema = (state_catalog.KANSAS_INVESTED_SETTLEMENT_SCHEMA if invested_kansas_settlement else
                          state_catalog.KANSAS_INVESTED_STRESS_SCHEMA if invested_kansas_stresses else
                          state_catalog.KANSAS_INVESTED_TRIAL_SCHEMA)
            kansas_shared_invested_trial.configure_display(m, with_standard_stresses=invested_kansas_stresses,
                                                           native=invested_kansas_native or native_source)
        put('Risk_Data', 'Z2', schema, 'note')
    if combined_credit_intake:
        oregon_combined_ordered_intake.configure(m)
    if options.test_oregon_dated_context:
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026,
                                              cpi_u_average=Decimal('330'))
        oregon_year_context.configure(m, (forecast,), end=END)
    if options.test_oregon_market_receipt:
        oregon_market_receipt.configure_diagnostic(m, annual_end=END)
    if options.test_single_filing_profile or (with_kansas_preview and not with_kansas_trial):
        _diagnostic_single_household(wb)
    if options.test_single_filing_profile:
        put('Trial_Inputs', 'B70', '=0', 'whole')
        put('Market_Paths', 'AL3', filing_profile.MARKET_DISABLED_REASON, 'report_caption')
    plan_report.configure_index(put)
    input_record.configure(put, with_single_filing_profile=diagnostic, with_state_filing=with_state_filing,
                           with_state_catalog=with_state_catalog, with_oregon_preview=with_oregon_preview,
                           with_ordered_inputs=ordered_inputs, with_shared_kansas=shared_kansas,
                           with_shared_quote=shared_quote)
    workbook_guide.configure(put, with_state_filing=with_state_filing, with_state_catalog=with_state_catalog,
                             with_oregon_preview=with_oregon_preview, with_oregon_settlement=with_oregon_settlement,
                             with_oregon_full_horizon=with_oregon_full_horizon)
    if shared_quote:
        put('Tax_Tables', 'A2', state_tax_table.CAPTION, 'report_caption')
    workbook_layout.write_scenarios(put)
    if combined_credit_quote:
        funding_sheet = oregon_combined_credit_search.SHEET if combined_credit_funding else None
        oregon_combined_credit_quote.configure(m, oregon_years, funding_sheet=funding_sheet)
    if combined_credit_funding:
        oregon_combined_credit_search.configure(m, oregon_years, settlement=combined_credit_settlement)
    if combined_credit_settlement:
        oregon_combined_credit_settlement.configure(m)
    if combined_credit_path:
        combined_schema = (
            shared_oregon_combined if shared_oregon_combined else
            oregon_combined_credit_bound.LIVE_SCHEMA if live_oregon_spending else
            oregon_combined_credit_bound.SCHEMA if combined_credit_bound else oregon_combined_credit_path.SCHEMA
        )
        oregon_combined_credit_path.configure(m, oregon_years, schema=combined_schema, live_spending=live_oregon_spending)
    if combined_credit_bound:
        oregon_combined_credit_bound.configure(m, live_spending=live_oregon_spending)
    if shared_oregon_combined:
        assert ordinary_oregon_scope is not None
        oregon_shared_combined_route.scope(m, ordinary_oregon_scope, schema=shared_oregon_combined)
        oregon_shared_combined_route.settlement(m, wb, schema=shared_oregon_combined)
        if shared_live_annual:
            assert oregon_years is not None and payroll_editor is not None
            oregon_shared_live_annual.configure(
                m, oregon_years, editor=payroll_editor, medicare=shared_medicare, sampled_medicare=sampled_medicare,
                allow_marketplace_only=retirement_source,
            )
            if shared_medicare:
                final = group(8) + STEPS - 1
                status_address = funding_search.detail_column('Z')
                credit_address = funding_search.detail_column(oregon_ira_credit_worksheet.CREDIT_COLUMN)
                later = oregon_later_medicare.configure(m, oregon_years, trial=False) if sampled_medicare else None
                oregon_shared_combined_route.settle_medicare(m,wb,status=f'Funding_Calc!${status_address}${final}',
                                                           credit=f'Funding_Calc!${credit_address}${final}',
                                                           joint_medicare=sampled_medicare, later_medicare=later,
                                                           allow_marketplace_only=retirement_source)
            else:
                oregon_shared_combined_route.withhold_incomplete(m, wb, scope='annual')
            if sampled_oregon_cpi:
                oregon_sampled_cpi_comparison.configure(m,oregon_years,automatic=automatic_oregon_cpi,
                                                        common=common_oregon_cpi, medicare=sampled_medicare)
                if common_oregon_cpi:
                    oregon_sampled_cpi_common.configure(
                        m, wb, medicare=oregon_years[2029] if sampled_medicare else None,
                        later_medicare=oregon_years if sampled_medicare else None,
                        retirement_release=retirement_source,
                    )
            elif shared_live_trial:
                oregon_shared_live_trial.configure(m, wb, oregon_years, schema=shared_oregon_combined)
            else:
                trial_rows = cells['Trial_Inputs']['B70'][1:]
                put('Trial_Inputs', 'B70', f'=IF({oregon_shared_combined_route.STATE},0,{trial_rows})', 'whole')
                status = cells['Market_Paths']['AL4'][1:]
                put('Market_Paths', 'AL4',
                    f'=IF({oregon_shared_combined_route.STATE},"Oregon trial inspection is unavailable",{status})')
        put('Risk_Data', 'Z2', shared_oregon_combined, 'note')
        if market_trial:
            assert oregon_years is not None
            oregon_shared_market_trial.configure(m,oregon_years,schema=shared_oregon_combined)
            oregon_shared_combined_route.gate_private_search(m)
            oregon_shared_combined_route.withhold_incomplete(m,wb)
    if with_kansas_invested:
        if kansas_years is None:
            raise ValueError('Invested Kansas trials require a dated cash plan.')
        kansas_invested_live.configure(
            m, kansas_years, native_risk.filing_inspection_formula(with_state_policy=False, with_irmaa_history=False),
            standard_selector=native_risk.listed_trial_codes('B3', with_diagnostic=False)
            if options.test_kansas_invested_stresses or with_kansas_invested_native or with_kansas_invested_benefit_trials else None,
            native=with_kansas_invested_native, social_security=with_kansas_invested_benefit_trials,
        )
        if with_kansas_invested_native:
            kansas_invested_native.configure(m, kansas_display)
    elif with_kansas_trial:
        kansas_annual_preview.configure_live_trial(
            m, native_risk.filing_inspection_formula(with_state_policy=False, with_irmaa_history=False),
            with_market_receipt=with_kansas_receipt,
            standard_codes=native_risk.listed_trial_codes('B3', with_diagnostic=False) if with_kansas_stresses else None,
            native=with_kansas_native, variable_cpi=with_kansas_variable_cpi,
        )
        if with_kansas_receipt:
            trial_end = native_risk.trial_end_age(native_risk.CONTROL, 'Inputs!$B$53') if with_kansas_stresses else None
            kansas_market_receipt.configure(m, stress_end_age=trial_end, native=with_kansas_native,
                                            variable_cpi=with_kansas_variable_cpi, social_security=with_kansas_social_security)
        if with_kansas_variable_cpi:
            if kansas_years is None:
                raise ValueError('Kansas variable CPI requires a dated cash plan.')
            kansas_variable_cpi.configure_trial_checks(m, kansas_years)
        if with_kansas_social_security:
            put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA, 'note')
            put('Risk_Data', 'Z2', KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA, 'note')
        if with_kansas_native:
            kansas_market_workbook.configure(m, kansas_display, variable_cpi=with_kansas_variable_cpi)
    elif with_kansas_preview:
        kansas_annual_preview.configure(m, dated=with_kansas_dated, full_horizon=with_kansas_full_horizon,
                                        brokerage=kansas_brokerage, social_security=with_kansas_invested_social)
    if kansas_dated_savings:
        put('Risk_Data', 'Z2', kansas_dated_savings_workbook.SCHEMA, 'note')
    extra_sheets = []
    if ordered_inputs:
        standalone_oregon = options.test_oregon_ordered_native_market
        put('Inputs', 'D136', ('TX' if options.test_ordered_state_catalog_runtime else
                               'OR' if standalone_oregon else 'FL'))
        if options.test_ordered_state_catalog_runtime:
            put('Inputs', 'G128', 'California only. Other states ignore this amount.')
        put('Inputs', 'D137', 'Single')
        put('Inputs', 'D11', 1)
        if retirement_source and not missouri_intake:
            put('Inputs', 'B4', 3)
            put('Inputs', 'D7', 'Missouri Single')
            put('Inputs', 'E7', 'Missouri Joint')
            put('Inputs', 'F7', 'Texas Single example')
            put('Inputs', 'D136', 'MO')
            put('Inputs', 'E136', 'MO')
            put('Inputs', 'E137', 'Joint')
            put('Inputs', 'F136', 'TX')
            put('Inputs', 'F137', 'Single')
        if missouri_intake:
            put('Inputs', 'B4', 3)
            put('Inputs', 'F7', 'Texas Single example')
            put('Inputs', 'F136', 'TX')
            put('Inputs', 'F137', 'Single')
        input_order.configure(put, cells['Inputs'], lambda address: wb['Inputs'][address].value,
                              native=ordered_runtime or ordered_native)
        if shared_oregon_combined:
            oregon_shared_combined_route.editor_status(m,medicare=shared_medicare,extended=sampled_medicare,
                                                       allow_marketplace_only=retirement_source)
        for address, value in cells['Market_Paths'].items():
            if isinstance(value, str) and 'ISFORMULA(Inputs!' in value:
                put('Market_Paths', address, input_order.entry_checks(value))
        for sheet in ('Market_Paths', 'Summary', 'Asset_Allocation', 'Risk_Settings'):
            for address, value in cells[sheet].items():
                if isinstance(value, str) and (visible := input_order.editor_instructions(value)) != value:
                    put(sheet, address, visible)
        for address, text in input_order.START_HERE.items():
            put('README', address, text)
        if not (ordered_runtime or ordered_native):
            put('README', 'B14', 'Review and save the base plan')
            put('README', 'B15', 'This preview shows the base projection. Save a PDF from Summary to keep a result.')
            put('Summary', 'K22', 'Market risk is unavailable in this preview.')
        if ordered_oregon:
            version = payroll_editor or (oregon_state_details.MARKET_PREFLIGHT_VERSION if preflight
                                         else oregon_state_details.VERSION)
            put('Inputs', input_order.MARKER, version, 'note')
            put(input_order.SHEET, 'H19', 'Oregon state details', 'report_link')
            if marketplace_native:
                instructions = 'For Oregon, enter dated coverage and worker hours before running market risk.'
            elif shared_native:
                instructions = 'For Oregon, enter worker hours on State Details. Review the plan before running market risk.'
            elif ordered_native:
                instructions = 'Enter Oregon worker hours on State Details before reviewing the plan and running market risk.'
            elif ira_credit_preview:
                instructions = 'For Oregon, confirm IRA treatment and year-end ages on State Details.'
            elif combined_credit_intake and not combined_credit_bound:
                instructions = 'Enter Oregon facts on Plan Inputs and State Details for the independent two-year intake.'
            elif market_trial:
                instructions = 'Confirm both Oregon years. Choose a trial on Risk_Trials and read Oregon Trial Detail.'
            elif shared_oregon_combined:
                instructions = 'Confirm both Oregon years, then review the common cash flow. Market risk is unavailable.'
            elif live_oregon_spending:
                instructions = 'After the first refresh, edit whole-dollar retirement spending on Plan Inputs and review both Oregon settlements.'
            elif combined_credit_bound:
                instructions = 'Enter Oregon facts on Plan Inputs and State Details. Refresh the ordered inputs, then open Oregon Annual Settlement.'
            elif marketplace_preflight:
                instructions = 'For Oregon, enter dated coverage and worker hours on State Details before inspecting a path.'
            elif preflight or shared_preflight:
                instructions = 'For Oregon, enter worker hours on State Details before checking the base or stress trial.'
            else:
                instructions = 'For Oregon, open State Details. Inspect the dated base plan and available trial.'
            put('README', 'B15', instructions)
            if shared_kansas:
                put(input_order.SHEET, 'H19', 'Oregon and Kansas details', 'report_link')
                put('README', 'B11', 'Choose CA, FL, TX, OR or KS on Plan Inputs.')
                availability = (' and trials with variable inflation' if shared_kansas_marketplace else
                                ' and fixed-inflation trials' if shared_kansas_live else '')
                details_note = f'Kansas supports annual projections{availability} in this preview.'
                if invested_kansas_annual:
                    details_note = 'For Kansas, confirm the brokerage tax facts and review the annual projection.'
                if invested_kansas_trial:
                    details_note = 'For Kansas, confirm the brokerage tax facts, then inspect one seeded pair.'
                if invested_kansas_native:
                    details_note = 'For Kansas, confirm the brokerage tax facts before running market risk.'
                elif invested_kansas_stresses:
                    details_note = 'For Kansas, confirm the brokerage tax facts, then inspect one listed trial.'
                put('README', 'B15', 'For Oregon or Kansas, enter state facts on State Details. ' + details_note)
                if shared_live_annual:
                    put('README', 'B15',
                        'Confirm Oregon or Kansas facts on State Details, then review Cash Flow. Market risk is unavailable.')
                if cash_settlement:
                    put('README', 'B15',
                        'Confirm state facts on State Details. Review Oregon or Kansas cash and the available trials.')
                elif shared_live_trial:
                    put('README', 'B15',
                        'Confirm both Oregon years. Choose 1, 2001 or 2201 on Risk_Trials to inspect Oregon Trial Detail.')
                if automatic_oregon_cpi:
                    put('README', 'B15', 'Open Oregon CPI Funding to review the verified withdrawals for both trial years.')
                elif sampled_oregon_cpi:
                    put('README', 'B15', 'Open Oregon CPI Comparison to check the proposed withdrawals against the selected trial.')
            elif marketplace_preflight or marketplace_native:
                put('README', 'B11', 'Choose CA, FL, TX or OR on Plan Inputs. Oregon uses dated coverage through 2028.')
            elif shared_preflight or shared_native:
                put('README', 'B11', 'Choose CA, FL, TX or OR on Plan Inputs. Oregon covers ordinary income through age 105.')
        if retirement_source and not missouri_intake:
            put('README', 'B5', 'Use the fictional plan to see whether income and savings cover retirement costs.')
            put('README', 'B8', 'On Plan Inputs, choose scenario 3, Texas Single example. Read the base plan on Summary.')
            put('README', 'B10', 'Try another plan')
            put('README', 'B11', 'Change the state or filing profile in scenario 3. Use State Details for Oregon or Kansas.')
            put('README', 'B14', 'Open a prepared Missouri example')
            put('README', 'B15', 'Choose scenario 1 for Missouri Single or 2 for Missouri Joint. Keep the prepared inputs.')
            put(input_order.SHEET, f'G{input_order.ROWS[136]}',
                'Change the state in scenario 3. Use State Details for Oregon or Kansas.')
            put(input_order.SHEET, f'G{input_order.ROWS[7]}',
                'Rename scenario 3 as needed. Keep the prepared Missouri scenario names.')
            prepared = 'IFERROR(AND(EXACT(Inputs!$B$136,"MO"),EXACT(Market_Paths!$AL$3,"OK")),FALSE())'
            for address, message in {
                'B6': '"Missouri prepared market example"',
                'B7': 'IF(EXACT(Risk_Data!$Z$1,"current"),"Review the projected market paths.",'
                      '"Run market risk to see the projected paths.")',
            }.items():
                current = cells['Summary'][address][1:]
                put('Summary', address, f'=IF({prepared},{message},{current})')
        put('Summary', f'B{input_record.SECOND_ROW + 5}',
            'Input amounts use opening-year prices. See Plan Inputs for detailed healthcare settings.')
        put('Asset_Allocation', 'A2', 'Review the assumptions and choose both investment profiles on Plan Inputs.')
        extra_sheets.append(input_order.SHEET)
    if native_source:
        from shared_cash_native_source import configure as configure_native_source

        configure_native_source(m, wb, stable_parameters=stable_parameters, retirement=retirement_source)
    if missouri_intake:
        missouri_brokerage_intake.configure(put, cells['Inputs']['B129'])
        put(input_order.SHEET, 'A2', 'Use this preview to check Missouri opening brokerage.', 'report_caption')
        put(input_order.SHEET, 'H19', 'State Details', 'report_link')
        put(input_order.SHEET, f'G{input_order.ROWS[136]}',
            'For Missouri, enter owner brokerage balances and cost basis on State Details.')
        put('README', 'B14', 'Review Missouri opening brokerage')
        put('README', 'B15', 'Select MO and Single or Joint on Plan Inputs. Enter the owner amounts on State Details.')
    if retirement_source:
        label = funding_search.detail_column(oregon_ira_credit_worksheet.CREDIT_COLUMN) + '1'
        for sheet in ('Funding_Calc','Trial_Funding_Calc'):
            put(sheet,label,'Oregon retirement-income credit','header')
    order = workbook_layout.sheet_order(
        [s for s in wb.sheetnames if s not in risk_cleanup.LEGACY_SHEETS] + MODULES + extra_sheets,
    )
    if plan_digest(options.source) != template_sha256:
        raise ValueError('The workbook template changed while the plan was compiling.')
    write_plan(options.output, {'order': order, 'cells': cells, 'styles': styles, 'shared': shared,
                                'native_names': getattr(m, 'native_names', {})}, template_sha256)
    print('Authored cells by module:',{s:len(c) for s,c in cells.items()})

if __name__=='__main__': main()
