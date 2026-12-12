"""Build a native Excel trial model from the same annual financial compiler."""
import investment_results
import irmaa_history
from kansas_annual_preview import TRIAL_BASIS_COLUMNS
import kansas_dated_savings_workbook
import oregon_dated_settlement
import oregon_state_details
import oregon_workbook
import state_catalog
import state_filing
import state_tax_table
from copy import deepcopy
import re
from types import ModuleType

from openpyxl import Workbook
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils.cell import get_column_letter as L
from filing_profile import HOUSEHOLD_COLUMN, MARKET_DISABLED_REASON, PROFILE_ROW
from risk_engine.scenario import ONE_TIME_EXPENSE_ROWS
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_PREVIEW_INPUT_ROWS, MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_PREVIEW_MARKET_DISABLED,
    WORKBOOK_JURISDICTION_ERROR,
    WORKBOOK_JURISDICTION_ROW,
)

import native_balance_checks
import native_random
import native_capture
import native_results
import native_funding_paths

TRIAL = 'Risk_Trials'
MARKET = 'Market_Paths'
RANDOM = 'Random_Numbers'
CONTROL = f'{TRIAL}!$B$3'
NATIVE_SHEETS = (TRIAL, MARKET, RANDOM)
MODEL_SHEETS = {
    'Inputs': 'Trial_Inputs', 'Projection': 'Trial_Projection',
    'Cash_Flow': 'Trial_Cash_Flow', 'Roth_Access': 'Trial_Roth_Access',
    'Healthcare': 'Trial_Healthcare', 'Funding_Calc': 'Trial_Funding_Calc',
    'Checks': 'Trial_Checks',
}
BASE_LAYOUT = {trial: base for base,trial in MODEL_SHEETS.items() if base!='Inputs'}
DIAGNOSTIC_PRECUT_COLUMN = 'CK'
INSPECTION_HISTORY_ADDRESS = 'AL5'
BATCH_HISTORY_ADDRESS = 'AL6'
BATCH_HISTORY_HORIZON = 'MAX(Inputs!$B$53,105)'


def _rename(value):
    if not isinstance(value, str):
        return value
    if not value.startswith('='):
        for old, new in MODEL_SHEETS.items():
            value=re.sub(r'\b'+re.escape(old)+r'\b',new,value)
        return value
    tokens = Tokenizer(value)
    for token in tokens.items:
        if token.type == 'OPERAND' and token.subtype == 'RANGE' and '!' in token.value:
            sheet, address = token.value.rsplit('!', 1)
            name = sheet.strip("'").replace("''", "'")
            if name in MODEL_SHEETS:
                token.value = MODEL_SHEETS[name] + '!' + address
    return tokens.render()


def _settings(m):
    m.put('Risk_Settings', 'A28', 'Market simulation', 'detail_band')
    settings = (
        (29, 'Paired market paths', 1000, 'Enter 1 to 1,000. Use 100 while editing and 1,000 for the final report.', 'input'),
        (30, 'Random seed', 2026, 'A whole number from 0 to 4,294,967,295. Keep it fixed to compare plans.', 'input'),
        (31, 'Market variation multiplier', 1, '1 uses the asset volatility assumptions. 0 repeats the expected returns.', 'decimal_input'),
        (32, 'Vary annual inflation?', 0, '0 = expected inflation only. 1 = annual variation around that expectation.', 'input'),
        (33, 'Long-run inflation variation', .015, 'Illustrative annual standard deviation: 1.5 percentage points.', 'percent_input'),
        (34, 'Inflation persistence', .5, 'The share of the prior year’s inflation difference carried into the next year.', 'percent_input'),
        (35, 'Lowest annual inflation', -.02, 'Lower bound for the variable-inflation option.', 'percent_input'),
        (36, 'Highest annual inflation', .10, 'Upper bound for the variable-inflation option.', 'percent_input'),
    )
    for row,label,value,note,style in settings:
        for column, item, kind in (('A',label,'label'),('B',value,style),('C',note,'report_caption')):
            m.put('Risk_Settings',f'{column}{row}',item,kind)
    m.put('Risk_Settings','A38','Refresh market risk','report_section')
    m.put('Risk_Settings','A39','Use Run market risk on Summary after changing the plan or risk settings.','report_body')
    m.put('Risk_Settings','A40','The success rate depends on these assumptions. It is not a forecast or guarantee.','report_caption')
    m.put('Risk_Settings','A42','Last run status','report_section')
    m.put('Risk_Settings','A43','=IF(Risk_Data!Z6="","No completed workbook run",Risk_Data!Z6)','report_body')
    m.put('Risk_Settings','A44','=IF(Market_Paths!AL3<>"OK",Market_Paths!AL3,IF(Risk_Data!Z9="","",Risk_Data!Z9))','report_caption')


def _clone_annual(m: ModuleType, baseline: Workbook, *, with_state_policy: bool = False,
                  with_single_native_profile: bool = False, with_irmaa_history: bool = False,
                  with_oregon_preview: bool = False, with_oregon_settlement: bool = False,
                  with_oregon_marketplace: bool = False, with_oregon_state_details: bool = False,
                  with_oregon_ira_credit: bool = False, with_kansas_trial: bool = False,
                  with_shared_kansas_trial: bool = False) -> None:
    """Instantiate the compiled financial formulas; do not maintain a second policy."""
    for source, target in MODEL_SHEETS.items():
        if source == 'Inputs':
            rows = (*range(4, 134), WORKBOOK_JURISDICTION_ROW) if with_state_policy else range(4, 134)
            if with_single_native_profile:
                rows = (*rows, PROFILE_ROW)
            if with_irmaa_history:
                rows = (*rows, *irmaa_history.HISTORY_ENTRY_ROWS)
            if with_oregon_settlement:
                rows = (*rows, *state_catalog.OREGON_PAYROLL_ROWS)
            if with_oregon_marketplace:
                coverage = (oregon_state_details.COVERAGE.values() if with_oregon_state_details
                            else state_catalog.OREGON_MARKETPLACE_ROWS.values())
                rows = (*rows, *sorted(row for pair in coverage for row in pair))
            if with_oregon_ira_credit:
                rows = (*rows, *oregon_state_details.IRA_CREDIT_ROWS)
            if with_kansas_trial:
                rows = (*rows, WORKBOOK_JURISDICTION_ROW, *KANSAS_PREVIEW_INPUT_ROWS)
            if with_shared_kansas_trial:
                rows = (*rows, *state_catalog.KANSAS_CANONICAL_ROWS)
            for row in rows:
                if row in investment_results.RETIRED_ROWS:
                    continue
                m.put(target,f'A{row}',f'=Inputs!A{row}','label')
                m.put(target,f'B{row}',f'=IF(ISBLANK(Inputs!B{row}),"",Inputs!B{row})','money')
            for column in 'ABC':
                m.put(target,f'{column}74',f'=Inputs!{column}74','header')
            for row in ONE_TIME_EXPENSE_ROWS:
                for column, style in (('A','label'),('B','whole'),('C','report_money')):
                    address = f'{column}{row}'
                    m.put(target, address, f'=IF(ISBLANK(Inputs!{address}),"",Inputs!{address})', style)
            continue
        inherited = {}
        if source in baseline.sheetnames:
            inherited = {c.coordinate:c.value for row in baseline[source].iter_rows()
                         for c in row if c.row<=130 and c.column<=84 and c.value is not None}
        values = {**inherited, **deepcopy(m.cells[source])}
        for address, value in values.items():
            row = int(''.join(c for c in address if c.isdigit()))
            style = m.styles[source].get(address,
                'header' if row==4 else 'report_caption' if row in (2,3) else 'money')
            # The preview has no Oregon trial quote. Its audit column must
            # withhold the base quote even though the solver itself is dormant.
            if (with_oregon_preview and source == 'Funding_Calc' and isinstance(value, str)
                    and value.startswith(f"='{oregon_workbook.SHEET}'!")):
                value = '=""'
            if (with_kansas_trial or with_shared_kansas_trial) and source == 'Projection':
                column = address.rstrip('0123456789')
                address = f'{TRIAL_BASIS_COLUMNS.get(column, column)}{row}'
            m.put(target,address,_rename(value),style)
        m.shared[target] = deepcopy(m.shared[source])
    trial_inputs = MODEL_SHEETS['Inputs']
    m.put(trial_inputs,'A1','Market trial assumptions','detail_title')
    m.put(trial_inputs,'A2','Values link to Inputs. Trial overrides appear in rows 14, 53 and 70.','report_caption')
    m.put(trial_inputs,'A3','Choose a trial on Risk_Trials to inspect its annual ledger.','report_caption')
    m.put(trial_inputs,'B14',f'=IF(Inputs!B130=2026,{MARKET}!F7,Inputs!B14)','percent_active')
    m.put(trial_inputs,'A14','2026–2027 price growth for published tax limits','label')
    m.put(trial_inputs,'A53','End age used by this trial','label')
    m.put(trial_inputs,'A70','Rows used by the trial model','label')
    m.put(trial_inputs,'B53',f'={MARKET}!F3','whole')
    m.put(trial_inputs,'B70',f'=IF(AND({CONTROL}>0,{MARKET}!J3="OK",Inputs!B70>1),{MARKET}!D3,0)','whole')


def filing_inspection_formula(*, with_state_policy: bool, with_irmaa_history: bool,
                              with_state_filing: bool = False, with_state_catalog: bool = False,
                              with_state_table: bool = False) -> str:
    """Build the annual trial gate from the effective household and market inputs.

    ``with_state_table`` admits every state the shared state tax table lists.
    """
    selected = f'Inputs!$B${PROFILE_ROW}'
    cloned = f'Trial_Inputs!$B${PROFILE_ROW}'
    matching = (f'AND(OR(EXACT({selected},"Joint"),EXACT({selected},"Single")),'
                f'EXACT({selected},{cloned}))')
    annual_validation = _validation(with_state_policy=with_state_policy)[1:]
    if with_irmaa_history:
        annual_validation = f'IF({INSPECTION_HISTORY_ADDRESS}="OK",{annual_validation},{INSPECTION_HISTORY_ADDRESS})'
    household = f'IF(IFERROR({matching},FALSE()),{annual_validation},"Check household identity for the annual trial")'
    if with_state_filing:
        state = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
        trial_state = f'Trial_Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
        policies = state_catalog.POLICIES if with_state_catalog else (CALIFORNIA_POLICY, FLORIDA_POLICY)
        known_states = 'OR(' + ','.join(f'EXACT({state},"{policy.jurisdiction}")' for policy in policies) + ')'
        if with_state_table:
            known_states = state_tax_table.admitted(state)
        state_matches = f'IFERROR(AND({known_states},EXACT({state},{trial_state})),FALSE())'
        return (f'=IF(Inputs!B129<>"OK",Inputs!B129,IF({state_matches},{household},'
                '"Check state identity for the annual trial"))')
    return '=' + household


def listed_trial_codes(code: str, *, with_diagnostic: bool = True) -> str:
    """Return the standard trial list for a workbook selector."""
    paired = (f'AND({code}>=1,{code}<=2000,IF(ISNUMBER(Risk_Settings!B29),'
              f'IF({code}>1000,{code}-1000,{code})<=Risk_Settings!B29,TRUE()))')
    diagnostic = f',{code}=-1' if with_diagnostic else ''
    return (f'OR({code}=0{diagnostic},{paired},AND({code}>=2001,{code}<=2013),'
            f'AND({code}>=2101,{code}<=2113),AND({code}>=2201,{code}<=2207))')


def trial_end_age(code: str, base_age: str) -> str:
    """Keep the plan end age unless the selected stress extends it."""
    return f'MAX({base_age},IF({code}=2203,100,IF(OR({code}=2204,{code}=2205),105,0)))'


def oregon_trial_validation(*, with_state_policy: bool, with_irmaa_history: bool, with_settlement: bool,
                            with_full_horizon: bool, with_marketplace: bool, with_state_details: bool) -> str:
    """Build the Oregon selector above the existing household and state checks."""
    regular = filing_inspection_formula(with_state_policy=with_state_policy,with_irmaa_history=with_irmaa_history,
                                        with_state_filing=True,with_state_catalog=True)
    state = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
    oregon = (oregon_dated_settlement.trial_gate(_validation(with_state_policy=True)[1:],
                                              full_horizon=with_full_horizon,with_marketplace=with_marketplace,
                                              ordered=with_state_details)
              if with_settlement else f'"{state_catalog.OREGON_TRIAL_DISABLED}"')
    return f'=IF(EXACT({state},"OR"),{oregon},{regular[1:]})'


def _calendar_and_returns(m: ModuleType, *, with_state_policy: bool = False,
                          with_single_native_profile: bool = False, with_irmaa_history: bool = False,
                          with_filing_identity: bool = False, with_filing_candidate: bool = False,
                          with_multi_state_pilot: bool = False, with_state_filing_preview: bool = False,
                          with_state_filing_runtime: bool = False, with_state_catalog: bool = False,
                          with_oregon_full_horizon: bool = False, with_kansas_stresses: bool = False,
                          with_shared_kansas_trial: bool = False, with_invested_kansas_trial: bool = False) -> None:
    """Author the selected trial calendar and the applicable input checks."""
    put = lambda a,v,s=None:m.put(MARKET,a,v,s)
    put('A1','Market path and annual prices','detail_title')
    put('A2','Inspect the selected trial. Fixed and flexible policies share its returns and inflation.','report_caption')
    # AL3 reports an invalid path count. Keep invalid trial IDs distinguishable.
    listed = listed_trial_codes('B3', with_diagnostic=not with_kansas_stresses)
    annual_status = 'AL4' if with_single_native_profile or with_multi_state_pilot else 'AL3'
    for address,label,value in (
        ('A3','Trial',f'={CONTROL}'),('C3','Modeled years',f'=IF(OR({CONTROL}<=0,Inputs!B70=0),0,F3-Inputs!B8+1)'),
        ('E3','End age',f'={trial_end_age(CONTROL, "Inputs!B53")}'),
        ('G3','Flexible spending',f'=OR(AND({CONTROL}>=1001,{CONTROL}<=2000),AND({CONTROL}>=2101,{CONTROL}<=2113))'),
        ('I3','Input check',f'=IF(IF(ISNUMBER(B3),AND(B3=INT(B3),{listed}),FALSE()),{annual_status},"Enter a listed trial number")'),
    ):
        col = ord(address[0])-64
        put(address,label,'label');put(f'{L(col+1)}3',value,'input_active' if address=='A3' else 'whole')
    put('AK3','Risk assumptions','label')
    if with_single_native_profile:
        with_state_filing = with_state_filing_preview or with_state_filing_runtime
        batch_status = '=IF(AL6="OK",AL4,AL6)' if with_filing_candidate else MARKET_DISABLED_REASON
        if with_state_filing_preview:
            batch_status = (state_catalog.PREVIEW_MARKET_DISABLED if with_state_catalog
                            else state_filing.PREVIEW_MARKET_DISABLED)
        elif with_state_filing_runtime:
            batch_status = state_filing.BATCH_STATUS_FORMULA
        put('AL3', batch_status, 'report_caption')
        put('AK4', 'Annual trial verification', 'label')
        if with_irmaa_history:
            put('AK5', 'Trial Medicare return history', 'label')
            put(INSPECTION_HISTORY_ADDRESS, irmaa_history.workbook_status_formula(end_age='$F$3', prefix='Inputs!'),
                'report_caption')
            if with_filing_identity or with_state_filing:
                put('AK6', 'Full-batch Medicare return history', 'label')
                put(BATCH_HISTORY_ADDRESS,
                    irmaa_history.workbook_status_formula(end_age=BATCH_HISTORY_HORIZON, prefix='Inputs!'),
                    'report_caption')
        # The Oregon preview replaces AL4 with its own list (configure); every other catalog uses the table.
        put('AL4', filing_inspection_formula(with_state_policy=with_state_policy, with_irmaa_history=with_irmaa_history,
                                            with_state_filing=with_state_filing, with_state_catalog=with_state_catalog,
                                            with_state_table=with_state_catalog),
            'report_caption')
    elif with_multi_state_pilot:
        put('AL3', MULTI_STATE_PREVIEW_MARKET_DISABLED, 'report_caption')
        put('AK4', 'Annual trial verification', 'label')
        put('AL4', _validation(with_state_policy=True), 'report_caption')
    else:
        put('AL3', _validation(with_state_policy=with_state_policy), 'report_caption')
    headers = ('Year','Primary age','Spouse age','Stage','Inflation shock','Annual inflation','Price index',
               'Medical growth','Medical price index','Tax index',
               'Independent normal 1','Independent normal 2','Independent normal 3',
               'Independent normal 4','Independent normal 5','Independent normal 6',
               'Correlated normal 1','Correlated normal 2','Correlated normal 3','Correlated normal 4','Correlated normal 5',
               'US stock return','International stock return','Bond return','Cash return','Property return',
               'Taxable account return','Traditional account return','Roth account return','HSA return',
               'Living-cost cut','Cut in today’s dollars','Benefit price index',
               'Possible flexible spending cut','Cut threshold, prior balance')
    for index,title in enumerate(headers,1):put(f'{L(index)}5',title,'header')
    _correlation(m)
    for row in range(6,132):
        period = row-6
        on = f'AND({period}<$D$3,$J$3="OK")'
        def emit(column,expression,style='money'):
            put(f'{column}{row}',f'=IF({on},{expression},"")',style)
        emit('A',f'Inputs!$B$130+{period}','whole')
        emit('B',f'Inputs!$B$8+{period}','whole')
        spouse_age = f'Inputs!$B$9+{period}'
        if with_single_native_profile:
            spouse_age = f'IF(EXACT(Inputs!$B${PROFILE_ROW},"Single"),0,{spouse_age})'
        emit('C',spouse_age,'whole')
        emit('D',f'IF(B{row}<Inputs!$B$10,"Working","Retirement")','label')
        random = f'AND($B$3>=1,$B$3<=2000)'
        mean = 'Inputs!$B$14'
        stress_mean = f'IF($B$3=2201,0.04,IF(OR($B$3=2202,$B$3=2205),0.05,{mean}))'
        if period==0:
            for col,expr in (('E','0'),('F',mean),('G','1'),('H','IF(ISNUMBER(Inputs!$B$132),Inputs!$B$132,Inputs!$B$14)'),('I','1'),('J','(1+Inputs!$B$14)^(Inputs!$B$130-2026)')):
                emit(col,expr,'percent_active' if col in ('F','H') else 'decimal')
        else:
            emit('E',f'IF(AND({random},Risk_Settings!$B$32=1),P{row},0)','decimal')
            variable = (f'MIN(Risk_Settings!$B$36,MAX(Risk_Settings!$B$35,{mean}+'
                        f'Risk_Settings!$B$34*(F{row-1}-{mean})+'
                        f'Risk_Settings!$B$33*SQRT(1-Risk_Settings!$B$34^2)*E{row}))')
            emit('F',f'IF(AND({random},Risk_Settings!$B$32=1),{variable},{stress_mean})','percent_active')
            variable_prices=f'AND({random},Risk_Settings!$B$32=1)'
            emit('G',f'IF({variable_prices},G{row-1}*(1+F{row}),(1+F{row})^{period})','decimal')
            medical_mean='IF(ISNUMBER(Inputs!$B$132),Inputs!$B$132,Inputs!$B$14)'
            emit('H',f'IF(F{row}=Inputs!$B$14,{medical_mean},(1+{medical_mean})*(1+F{row})/(1+Inputs!$B$14)-1)','percent_active')
            emit('I',f'IF({variable_prices},I{row-1}*(1+H{row}),(1+H{row})^{period})','decimal')
            emit('J',f'IF(AND(NOT({variable_prices}),F{row}=Inputs!$B$14),(1+Inputs!$B$14)^(A{row}-2026),G{row}*(1+Inputs!$B$14)^(Inputs!$B$130-2026))','decimal')
        for number in range(6):
            if period==0:expr='0'
            else:
                pair=number//2
                first=5+(period-1)*6+pair*2
                radius=f'SQRT(-2*LN({RANDOM}!$I${first}))'
                angle=f'2*PI()*{RANDOM}!$I${first+1}'
                expr=f'{radius}*{"COS" if number%2==0 else "SIN"}({angle})'
            emit(L(11+number),expr,'decimal')
        for asset in range(5):
            terms='+'.join(f'${L(41+j)}${8+asset}*{L(11+j)}{row}' for j in range(asset+1))
            emit(L(17+asset),terms,'decimal')
            ar=asset+6
            base=f'Asset_Allocation!$B${ar}'
            sampled=f'(1+{base})*EXP($AS${18+asset}+$AR${18+asset}*{L(17+asset)}{row})-1'
            first_age='MAX(Inputs!$B$8+1,Inputs!$B$10)'
            early=f'AND(OR(AND($B$3>=2001,$B$3<=2013),AND($B$3>=2101,$B$3<=2113)),B{row}>={first_age},B{row}<{first_age}+Risk_Settings!$B$5)'
            loss=f'INDEX(Risk_Settings!$B$14:$B$26,MOD($B$3-1,100)+1)'
            expected=f'MAX(-1,{base}-IF($B$3=2205,0.02,0))'
            expr=f'IF({random},{sampled},IF({early},{loss},{expected}))' if asset<2 else f'IF({random},{sampled},{expected})'
            emit(L(22+asset),expr,'percent_active')
        for account,(working,retired) in enumerate(((17,18),(19,20),(21,22),(134,135))):
            mixcol=L(account+2)
            terms=[]; expected=[]
            for asset in range(5):
                profile=f'IF(D{row}="Working",Inputs!$B$15,Inputs!$B$16)'
                weight=f'INDEX(Asset_Allocation!${mixcol}$26:${mixcol}$48,{asset+1}+9*({profile}-1))'
                terms.append(f'({weight})*(1+{L(22+asset)}{row})')
                expected.append(f'({weight})*(1+Asset_Allocation!$B${asset+6})')
            nominal=f'IF(D{row}="Working",{investment_results.reference(working)},{investment_results.reference(retired)})'
            sample=f'(({"+".join(terms)})/({"+".join(expected)}))*(1+{nominal})-1'
            result = f'IF(AND({random},Risk_Settings!$B$31=0),{nominal},{sample})'
            if account == 0 and with_oregon_full_horizon:
                result = f'IF({oregon_workbook.ACTIVE},0,{result})'
            if account == 0 and with_shared_kansas_trial and not with_invested_kansas_trial:
                result = f'IF(EXACT(Inputs!$B$136,"KS"),0,{result})'
            if account == 0 and with_kansas_stresses:
                result = '0'
            emit(L(27+account),result,'percent_active')
        # The cut formula is bound after the trial engine has been instantiated.
        emit('AE','0','money');emit('AF',f'AE{row}/G{row}','money')
        claim_start=f'MAX(1,MIN({period+1},Inputs!$B$45-Inputs!$B$8+1))'
        emit('AG',f'MAX(INDEX($G$6:G{row},{claim_start}):G{row})','decimal')


def _correlation(m):
    put = lambda a,v,s=None:m.put(MARKET,a,v,s)
    put('AO6','Correlation calculation','detail_title')
    put('AO15','Annual asset-return parameters','detail_title')
    for i in range(5):
        for j in range(5):
            a_source=f'Asset_Allocation!{L(2+j)}{16+i}'
            b_source=f'Asset_Allocation!{L(2+i)}{16+j}'
            comparison=(f'IF(AND(ISNUMBER({a_source}),ISNUMBER({b_source})),'
                        f'--AND({a_source}>=-1,{a_source}<=1,ABS({a_source}-{b_source})<=0.000000000001'
                        f'{","+a_source+"=1" if i==j else ""}),0)')
            put(f'{L(47+j)}{8+i}','='+comparison,'whole')
            a=f'{L(41+j)}{8+i}'
            if j>i:put(a,0,'decimal');continue
            source=f'Asset_Allocation!{L(2+j)}{16+i}'
            if j:
                left=f'$AO${8+i}:${L(40+j)}${8+i}'
                right=f'$AO${8+j}:${L(40+j)}${8+j}'
                residual=f'{source}-SUMPRODUCT({left},{right})'
                valid=f'AND(COUNT({left})={j},COUNT({right})={j})'
            else:residual=source;valid='TRUE()'
            if i==j:formula=f'IF({valid},IF(({residual})>=-0.000000000001,SQRT(MAX(0,{residual})),"Check correlation"),"Check correlation")'
            else:
                diagonal=f'${L(41+j)}${8+j}'
                formula=f'IF(AND({valid},ISNUMBER({diagonal})),IF({diagonal}>0,({residual})/{diagonal},IF(ABS({residual})<=0.000000000001,0,"Check correlation")),"Check correlation")'
            put(a,'='+formula,'decimal')
        row=18+i;mean=f'Asset_Allocation!$B${6+i}';sd=f'Asset_Allocation!$C${6+i}'
        variance=f'({sd}/(1+{mean})*Risk_Settings!$B$31)^2'
        logvar=f'LN(1+{variance}/IF(Risk_Settings!$B$9=1,0.5+SQRT(0.25+{variance}),1))'
        for col,label in (('AO','Asset'),('AP','Expected return'),('AQ','Annual volatility'),('AR','Log scale'),('AS','Log shift')):put(f'{col}17',label,'header')
        put(f'AO{row}',f'=Asset_Allocation!A{6+i}','label')
        put(f'AP{row}','='+mean,'percent_active');put(f'AQ{row}','='+sd,'percent_active')
        valid=f'IF(AND(ISNUMBER({mean}),ISNUMBER({sd}),ISNUMBER(Risk_Settings!$B$31)),AND({mean}>-1,{sd}>=0,Risk_Settings!$B$31>=0),FALSE())'
        put(f'AR{row}',f'=IF({valid},SQRT({logvar}),"Review asset returns")','decimal')
        put(f'AS{row}',f'=IF({valid},IF(Risk_Settings!$B$9=1,0,-({logvar})/2),"Review asset returns")','decimal')


def _validation(*, with_state_policy: bool = False) -> str:
    number = lambda row,condition:f'IF(ISNUMBER(Risk_Settings!B{row}),{condition},FALSE())'
    checks = [
        number(5,'AND(Risk_Settings!B5=INT(Risk_Settings!B5),Risk_Settings!B5>=0,Risk_Settings!B5<=125)'),
        *(number(row,f'AND(Risk_Settings!B{row}>=0,Risk_Settings!B{row}<=1)') for row in (6,7,8)),
        number(29,'AND(Risk_Settings!B29=INT(Risk_Settings!B29),Risk_Settings!B29>=1,Risk_Settings!B29<=1000)'),
        number(30,f'AND(Risk_Settings!B30=INT(Risk_Settings!B30),Risk_Settings!B30>=0,Risk_Settings!B30<={native_random.MASK})'),
        number(31,'Risk_Settings!B31>=0'),
        'OR(Risk_Settings!B9=1,Risk_Settings!B9=2)',
        'OR(Risk_Settings!B32=0,Risk_Settings!B32=1)',
        'COUNT($AO$8:$AS$12)=25','SUM($AU$8:$AY$12)=25','COUNT($AR$18:$AS$22)=10',
        'AND(COUNT(Risk_Settings!B14:B26)=13,MIN(Risk_Settings!B14:B26)>=-1)',
        'IF(Risk_Settings!B32=1,AND(COUNT(Risk_Settings!B33:B36)=4,Risk_Settings!B33>=0,'
        'Risk_Settings!B34>=0,Risk_Settings!B34<1,Risk_Settings!B35>-1,'
        'Risk_Settings!B35<=Inputs!B14,Risk_Settings!B36>=Inputs!B14),TRUE())',
    ]
    retirement_in_tests = 'MAX(Inputs!B53,105)>=MAX(Inputs!B10,Inputs!B8+1)'
    missing_budget = 'COUNT(INDEX(Inputs!D37:F37,1,Inputs!B4))<>1'
    validation = ('IF(Inputs!B70<2,"Extend or correct the plan",'
                  f'IFERROR(IF(AND({retirement_in_tests},{missing_budget}),'
                  '"Enter retirement spending on Inputs for the longer market tests.",'
                  f'IF(AND({",".join(checks)}),"OK","Review risk assumptions")),"Review risk assumptions"))')
    if with_state_policy:
        validation = f'IF(Inputs!B129="{WORKBOOK_JURISDICTION_ERROR}",Inputs!B129,{validation})'
    return '=' + validation


def _bind_annual(m: ModuleType, *, with_single_native_profile: bool = False) -> None:
    """Bind the trial price path and apply its policy to the cloned annual costs."""
    projection = MODEL_SHEETS['Projection']
    healthcare = MODEL_SHEETS['Healthcare']
    precut_column = DIAGNOSTIC_PRECUT_COLUMN if with_single_native_profile else 'CH'
    if with_single_native_profile and any(f'{precut_column}{r}' in m.cells[projection] for r in range(4, 131)):
        raise ValueError(f'Trial spending requires an unused column {precut_column}.')
    for row in range(5,131):
        market_row=row+1
        active=f'{row}-4<=Trial_Inputs!$B$70'
        m.put(projection,f'G{row}',f'=IF({active},{MARKET}!G{market_row},"")','decimal')
        m.put(projection,f'H{row}',f'=IF({active},{MARKET}!J{market_row},"")','decimal')
        m.put(projection,f'CG{row}',f'=IF({active},{MARKET}!AG{market_row},"")','decimal')
        if row==5:
            for column in ('AH','AI'):
                m.put(MARKET,f'{column}{market_row}',f'=IF(AND(0<$D$3,$J$3="OK"),0,"")','money')
            continue
        replacements={}
        for working, retired, market_col in ((17,18,'AA'),(19,20,'AB'),(21,22,'AC'),(134,135,'AD')):
            for phase in (f'E{row}',f'{projection}!$E${row}'):
                original=f'IF({phase}="Working",{investment_results.reference(working)},{investment_results.reference(retired)})'
                replacements[original]=f'{MARKET}!${market_col}${market_row}'
        medical=(f'(1+IF(ISNUMBER(Trial_Inputs!$B$132),Trial_Inputs!$B$132,'
                 f'Trial_Inputs!$B$14))^{projection}!$A${row}')
        replacements[medical]=f'{MARKET}!$I${market_row}'
        for target in MODEL_SHEETS.values():
            for address, formula in tuple(m.cells[target].items()):
                if not address.endswith(str(row)) or not isinstance(formula,str) or not formula.startswith('='):
                    continue
                # Exact expressions are compiler-owned. References in other
                # annual rows are left intact rather than rewritten by substring.
                if int(''.join(c for c in address if c.isdigit())) != row:continue
                for before,after in replacements.items():formula=formula.replace(before,after)
                m.cells[target][address]=formula
        original=m.cells[projection][f'AW{row}']
        precut = f'{precut_column}{row}'
        m.put(projection,precut,original,'money')
        m.put(projection,f'AW{row}',f'=IF({active},{precut}-{MARKET}!AE{market_row},"")','money')
        survivor = (f'{projection}!{HOUSEHOLD_COLUMN}{row}="Survivor"' if with_single_native_profile
                    else f'{projection}!F{row}="Single"')
        year = f'{projection}!B{row}'
        fixed=(f'Trial_Inputs!$B$38*IF({year}<Trial_Inputs!$B$39,1,'
               f'IF({year}=Trial_Inputs!$B$39,Trial_Inputs!$B$40/12,0))*'
               f'IF({survivor},Trial_Inputs!$B$56,1)')
        # The applied cut and the fixed-path comparison share one policy formula.
        active_year=f'AND({market_row}-6<$D$3,$J$3="OK")'
        # The first year past the base plan still has its final balance as an opening.
        comparison_year=f'AND({active_year},{market_row}-6<=Inputs!$B$70)'
        threshold=f'IF(D{market_row}="Working",0,Risk_Settings!$B$6*Projection!BH{row-1})'
        cut=(f'IF(AND(D{market_row}<>"Working",{projection}!BH{row-1}<AI{market_row}),'
             f'MAX(0,{projection}!{precut}-({fixed}))'
             f'*Risk_Settings!$B$7*Risk_Settings!$B$8,0)')
        m.put(MARKET,f'AI{market_row}',f'=IF({comparison_year},{threshold},"")','money')
        m.put(MARKET,f'AH{market_row}',f'=IF({comparison_year},{cut},"")','money')
        m.put(MARKET,f'AE{market_row}',f'=IF({active_year},IF($H$3,AH{market_row},0),"")','money')
        # Additional medical reserves are deliberately outside HSA eligibility.
        m.put(healthcare,f'AG{row}',m.cells[healthcare][f'P{row}'],'money')
        reserve=(f'IF(AND(OR({CONTROL}=2206,{CONTROL}=2207),{projection}!E{row}<>"Working"),'
                 f'MAX(0,IF({CONTROL}=2206,18000,25000)*{MARKET}!I{market_row}*'
                 f'IF({survivor},Trial_Inputs!B57,1)-(AG{row}-K{row})),0)')
        m.put(healthcare,f'AH{row}',f'=IF({active},{reserve},"")','money')
        m.put(healthcare,f'P{row}',f'=IF({active},AG{row}+AH{row},"")','money')
        tokens=Tokenizer(m.cells[healthcare][f'Q{row}'])
        for token in tokens.items:
            if token.type=='OPERAND' and token.subtype=='RANGE' and token.value==f'P{row}':token.value=f'AG{row}'
        m.cells[healthcare][f'Q{row}']=tokens.render()
    m.put(projection,f'{precut_column}4','Living costs before temporary cuts','header')
    m.put(healthcare,'AG4','Gross cost before stress reserve','header')
    m.put(healthcare,'AH4','Additional medical cash reserve','header')
    for source,target in MODEL_SHEETS.items():
        if source=='Inputs':continue
        if source=='Funding_Calc':
            m.put(target,'BF1','Market trial withdrawal calculation','detail_title')
        else:
            m.put(target,'A1',f'Market trial — {source.replace("_"," ").lower()}','detail_title')
            m.put(target,'A2','Choose a trial on Risk_Trials. Amounts use that trial’s future dollars.','report_caption')


def configure(m: ModuleType, baseline: Workbook, *, with_state_policy: bool = False,
              with_single_native_profile: bool = False, with_irmaa_history: bool = False,
              with_filing_identity: bool = False, with_filing_candidate: bool = False,
              with_multi_state_pilot: bool = False, with_multi_state_runtime: bool = False,
              with_state_filing_preview: bool = False, with_state_filing_runtime: bool = False,
              with_state_catalog: bool = False, with_oregon_preview: bool = False,
              with_oregon_settlement: bool = False, with_oregon_full_horizon: bool = False,
              with_oregon_marketplace: bool = False, with_oregon_state_details: bool = False,
              with_oregon_ira_credit: bool = False, with_kansas_trial: bool = False,
              with_kansas_stresses: bool = False, with_kansas_native: bool = False,
              with_shared_kansas_trial: bool = False, with_invested_kansas_trial: bool = False,
              with_kansas_dated_savings: bool = False) -> None:
    """Build the trial ledger while retaining the release guard in verification mode."""
    if with_filing_identity and not (with_state_policy and with_single_native_profile and with_irmaa_history):
        raise ValueError('Native filing identity requires the guarded California diagnostic with dated Medicare history.')
    if with_filing_candidate and not with_filing_identity:
        raise ValueError('The disposable filing candidate requires the complete filing identity.')
    if with_multi_state_runtime and (with_multi_state_pilot or not with_state_policy
                                     or with_single_native_profile or with_irmaa_history):
        raise ValueError('Use the dedicated state-only profile for multi-state risk qualification.')
    if with_state_filing_preview or with_state_filing_runtime:
        if (not (with_state_policy and with_single_native_profile and with_irmaa_history)
                or with_filing_identity or with_multi_state_pilot or with_multi_state_runtime
                or (with_state_filing_preview and with_state_filing_runtime)):
            raise ValueError('Use one combined mode with state, household and dated Medicare inputs.')
    if with_state_catalog and not (with_state_filing_preview or with_state_filing_runtime):
        raise ValueError('The state catalog requires the combined workbook.')
    if with_oregon_preview and not (with_state_catalog and with_state_filing_preview):
        raise ValueError('Oregon requires the annual preview.')
    if with_oregon_settlement and not with_oregon_preview:
        raise ValueError('Oregon settlement requires the guarded Oregon preview.')
    if with_oregon_full_horizon and not with_oregon_settlement:
        raise ValueError('Full-horizon Oregon trials require the dated workbook settlement.')
    if with_kansas_trial and (with_state_policy or not with_single_native_profile or with_irmaa_history):
        raise ValueError('Use the separate Kansas household trial preview.')
    if with_kansas_stresses and not with_kansas_trial:
        raise ValueError('Kansas stresses require the separate Kansas household trial preview.')
    if with_invested_kansas_trial and not with_shared_kansas_trial:
        raise ValueError('Use the macro-free shared Kansas inspection.')
    if with_kansas_dated_savings and (not with_invested_kansas_trial or with_kansas_native):
        raise ValueError('Dated Kansas savings require the macro-free shared Kansas inspection.')
    if with_kansas_native and not with_kansas_stresses:
        raise ValueError('Native Kansas requires the qualified standard stress workbook.')
    if with_shared_kansas_trial and not (with_oregon_full_horizon and with_state_filing_preview and not with_kansas_trial):
        raise ValueError('Shared Kansas trials require the guarded ordered catalog.')
    _settings(m)
    _clone_annual(m, baseline, with_state_policy=with_state_policy,
                  with_single_native_profile=with_single_native_profile, with_irmaa_history=with_irmaa_history,
                  with_oregon_preview=with_oregon_preview, with_oregon_settlement=with_oregon_settlement,
                  with_oregon_marketplace=with_oregon_marketplace, with_oregon_state_details=with_oregon_state_details,
                  with_oregon_ira_credit=with_oregon_ira_credit, with_kansas_trial=with_kansas_trial,
                  with_shared_kansas_trial=with_shared_kansas_trial)
    _calendar_and_returns(m, with_state_policy=with_state_policy, with_single_native_profile=with_single_native_profile,
                          with_irmaa_history=with_irmaa_history, with_filing_identity=with_filing_identity,
                          with_filing_candidate=with_filing_candidate, with_multi_state_pilot=with_multi_state_pilot,
                          with_state_filing_preview=with_state_filing_preview,
                          with_state_filing_runtime=with_state_filing_runtime, with_state_catalog=with_state_catalog,
                          with_oregon_full_horizon=with_oregon_full_horizon, with_kansas_stresses=with_kansas_stresses,
                          with_shared_kansas_trial=with_shared_kansas_trial, with_invested_kansas_trial=with_invested_kansas_trial)
    if with_oregon_preview:
        m.put(MARKET, 'AL3', state_catalog.OREGON_MARKET_DISABLED, 'report_caption')
        m.put(MARKET,'AL4',oregon_trial_validation(with_state_policy=with_state_policy,
              with_irmaa_history=with_irmaa_history,with_settlement=with_oregon_settlement,
              with_full_horizon=with_oregon_full_horizon,with_marketplace=with_oregon_marketplace,
              with_state_details=with_oregon_state_details),'report_caption')
    _bind_annual(m, with_single_native_profile=with_single_native_profile)
    if with_kansas_dated_savings:
        kansas_dated_savings_workbook.bind_projection(m, baseline)
    native_balance_checks.configure(m)
    native_random.configure(m.put)
    m.put(TRIAL,'A1','Market trial results','detail_title')
    m.put(TRIAL,'A2','Enter a trial number in B3. Row 7 shows its results. Saved trials start in row 8. Enter 0 to return to the main plan.','report_caption')
    m.put(TRIAL,'A3','Trial to inspect','label');m.put(TRIAL,'B3',0,'input')
    m.put(TRIAL,'A4','Each pair has two saved rows. Random path 1 pairs with 1001 (add 1,000). Early-loss tests 2001–2013 pair with 2101–2113 (add 100). Tests 2201–2207 use fixed spending.','report_caption')
    combined_runtime = {}
    if with_state_filing_runtime:
        combined_runtime = {'with_state_filing_runtime': True}
        if with_state_catalog:
            combined_runtime['with_state_catalog'] = True
    native_capture.configure(m, baseline, with_state_policy=with_state_policy, with_filing_identity=with_filing_identity,
                             with_multi_state_runtime=with_multi_state_runtime, **combined_runtime)
    native_funding_paths.configure(m)
    native_results.configure(m, with_state_policy=with_state_policy, with_filing_identity=with_filing_identity,
                             with_multi_state_runtime=with_multi_state_runtime, **combined_runtime)
    if with_multi_state_pilot or with_state_filing_preview:
        if with_state_filing_preview:
            schema, message = ((state_catalog.PREVIEW_SCHEMA, state_catalog.PREVIEW_MARKET_DISABLED)
                               if with_state_catalog else (state_filing.NATIVE_SCHEMA, state_filing.PREVIEW_MARKET_DISABLED))
            if with_oregon_preview:
                schema, message = state_catalog.OREGON_PREVIEW_SCHEMA, state_catalog.OREGON_MARKET_DISABLED
            short_status = 'Saved results unavailable in this preview'
        else:
            schema, message = MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_PREVIEW_MARKET_DISABLED
            short_status = 'Saved results unavailable in this pilot'
        m.put('Risk_Data', 'Z2', schema, 'note')
        m.put(MARKET, 'BB3', '', 'note')
        m.put('Summary', 'F13', short_status, 'report_caption')
        m.put('Summary', 'B31', message, 'report_caption')
        m.put('Risk Results', 'B3', message, 'report_caption')
        m.put('Risk Results', 'B4', 'Use Risk_Trials to inspect an individual market path.', 'report_caption')
        m.put('Risk_Data', 'AA4', message, 'report_caption')
        m.put(TRIAL, 'A2', 'Enter a trial number in B3 to inspect it. Enter 0 to return to the main plan.',
              'report_caption')
        if with_oregon_preview:
            detail = ('Use trial 1 with zero market variation or trial 2201 for the inflation test.' if with_oregon_settlement
                      else 'The Oregon preview covers the base plan only.')
            if with_oregon_full_horizon:
                detail = 'Use Risk_Trials to inspect a listed path. Oregon holds brokerage cash at cost on every path.'
            m.put('Risk Results', 'B4', detail, 'report_caption')
    if with_single_native_profile and not (with_filing_candidate or with_state_filing_preview
                                           or with_state_filing_runtime or with_kansas_native):
        # Inspection is available before a filing-aware runner can save a batch.
        m.put(TRIAL, 'A2', 'Select a trial in B3 to inspect the live annual calculation. Saved results are disabled.',
              'report_caption')
        m.put(TRIAL, 'C7', '=0', 'whole')
        m.native_names[MARKET] = {'SingleNativePublicationGuard': '$AL$3'}
    m.MODULES.extend((*NATIVE_SHEETS,*MODEL_SHEETS.values()))
