"""Declare visible output ranges read by the workbook's on-demand runner.

The runner changes only Risk_Trials!B3. The current output row links to the
second instance of the annual financial compiler. The main plan stays fixed.
"""
from collections.abc import Callable
from types import ModuleType

from openpyxl import Workbook
from openpyxl.utils.cell import absolute_coordinate, get_column_letter as L

from filing_risk_identity import FILING_CONTEXT_REFS, FILING_NATIVE_CONTEXT
from filing_profile import PROFILE_ROW, SINGLE_DORMANT_INPUTS
import investment_results
import state_catalog
import state_quote_slots
from native_capture_layout import (
    ANNUAL_CAPACITY, FIRST_CAPTURE_ROW as FIRST, TRIAL_ANNUAL_FIRST as ANNUAL_FIRST,
    TRIAL_RECORD_COLUMN as SIGNATURE_COLUMN,
)
from risk_engine.scenario import SCENARIO_INPUT_ROWS, ASSET_ROWS, TAX_TABLE_LAST_ROW
from state_filing import NATIVE_CONTEXT as STATE_FILING_NATIVE_CONTEXT
from state_policy import (
    MULTI_STATE_NATIVE_CONTEXT, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
    WORKBOOK_FLORIDA_POLICY_VERSION_LABEL, WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_ROW,
    WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
)

SHEET='Risk_Trials'
MARKET='Market_Paths'
CAPACITY=1000
LAST=FIRST+2*CAPACITY+33-1
SIGNATURE=L(SIGNATURE_COLUMN)
COLUMN_STYLES = {
    1:'whole', 2:'report_caption', 3:'whole', 4:'whole', 5:'whole',
    9:'whole', 11:'whole', 12:'decimal', 28:'report_date', 31:'decimal', 33:'whole',
    SIGNATURE_COLUMN:'report_caption', SIGNATURE_COLUMN+1:'whole', SIGNATURE_COLUMN+2:'whole',
}
RANK=L(SIGNATURE_COLUMN+1)
FAILURE_RANK=L(SIGNATURE_COLUMN+2)
CONTEXT=f'{MARKET}!$BB$3'
CONTEXT_PREFIX='native-risk-v1|'

FIELDS=(
    'Assumptions used','Calculation valid','Paid every year’s costs','First shortfall age',
    'Largest unpaid balance, today’s dollars','Ending portfolio, today’s dollars',
    'Ending portfolio, future dollars','Years with spending cuts','Total cuts, today’s dollars',
    'First shortfall year','Price index at first shortfall','First unpaid balance, today’s dollars',
    'First unpaid spending, today’s dollars','First unpaid tax, today’s dollars',
    'Spending due at first shortfall, today’s dollars','Tax due at first shortfall, today’s dollars',
    'Income available at first shortfall, today’s dollars','Income used at first shortfall, today’s dollars',
    'HSA used at first shortfall, today’s dollars','HSA-eligible costs at first shortfall, today’s dollars',
    'Brokerage available at first shortfall, today’s dollars','Brokerage used at first shortfall, today’s dollars',
    'Traditional available at first shortfall, today’s dollars','Traditional used at first shortfall, today’s dollars',
    'Roth available at first shortfall, today’s dollars','Roth used at first shortfall, today’s dollars',
    'Refresh date','Ending unpaid tax, today’s dollars','Ending unpaid spending, today’s dollars',
    'Ending price index','First unpaid balance, future dollars','Selected end age',
)


def write_context(put: Callable[[str, str, str], None], tax_value: Callable[[str], object], *,
                  with_state_policy: bool = False, with_filing_identity: bool = False,
                  with_multi_state_runtime: bool = False, with_state_filing_runtime: bool = False,
                  with_state_catalog: bool = False, shared_catalog: bool = False, marketplace: bool = False,
                  kansas: bool = False, kansas_invested: bool = False) -> int:
    """Write the complete authored formula graph for the market assumption record."""
    if with_multi_state_runtime and (not with_state_policy or with_filing_identity):
        raise ValueError('The multi-state risk runtime requires the state policy without a filing identity.')
    if with_filing_identity and not with_state_policy:
        raise ValueError('Native filing identity requires the explicit California policy.')
    if with_state_filing_runtime and (not with_state_policy or with_filing_identity or with_multi_state_runtime):
        raise ValueError('Use the dedicated combined filing and state risk context.')
    if with_state_catalog and not with_state_filing_runtime:
        raise ValueError('The native state catalog requires the combined filing and state risk context.')
    if shared_catalog and not with_state_catalog:
        raise ValueError('The shared risk context requires the native state catalog.')
    if kansas and not marketplace:
        raise ValueError('The Kansas context requires the dated Marketplace catalog.')
    if kansas_invested and not kansas:
        raise ValueError('The invested Kansas context requires the Kansas native layout.')
    if marketplace and not shared_catalog:
        raise ValueError('The dated Marketplace context requires the shared native state catalog.')
    refs=[('Active scenario','Inputs!B4')]
    for row in SCENARIO_INPUT_ROWS:
        if row == 7:
            continue
        ref = f'INDEX(Inputs!D{row}:F{row},1,Inputs!B4)'
        if (with_multi_state_runtime or with_state_filing_runtime) and row == 128:
            # Florida keeps the entered California loss for a later state switch.
            ref = 'Inputs!$B$128'
        if with_state_filing_runtime and row in SINGLE_DORMANT_INPUTS:
            ref = f'IF(EXACT(Inputs!$B${PROFILE_ROW},"Single"),{SINGLE_DORMANT_INPUTS[row]},{ref})'
        refs.append((f'Selected input {row}', ref))
    for row in (*range(17,25), *range(63,67), 130, 131, 132, 134, 135):
        if row in investment_results.CELLS:
            refs.append((investment_results.LABELS[row], investment_results.reference(row)))
        else:
            refs.append((f'Effective input {row}', f'Inputs!B{row}'))
    refs.extend((f'Expense {col}{row}',f'Inputs!{col}{row}')
                for row in range(75,84) for col in 'BC')
    refs.extend((f'Asset {col}{row}',f'Asset_Allocation!{col}{row}')
                for row in ASSET_ROWS for col in 'BCDE')
    refs.extend((f'Correlation {col}{row}',f'Asset_Allocation!{col}{row}')
                for row in range(16,21) for col in 'BCDEF')
    refs.extend((f'Mix {stage} {col}{asset}',
                 f'INDEX(Asset_Allocation!{col}26:{col}48,{asset}+9*(Inputs!B{stage}-1))')
                for stage in (15,16) for col in 'BCDE' for asset in range(1,6))
    refs.extend((f'Risk input {row}',f'Risk_Settings!B{row}')
                for row in (*range(5,10),*range(14,27),*range(29,37)))
    for row in range(1,TAX_TABLE_LAST_ROW+1):
        for col in 'ABCDEFGH':
            address=f'{col}{row}'
            value=tax_value(address)
            if type(value) in (int,float) or isinstance(value,str) and value.startswith('='):
                refs.append((f'Tax data {address}',f'Tax_Tables!{address}'))
    if shared_catalog:
        from oregon_dated_settlement import CALENDAR_ID_ADDRESS, DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS
        from oregon_market_runner import POLICY_VERSION_CELL

        oregon = 'EXACT(Inputs!$B$136,"OR")'
        refs.extend((
            ('Oregon market policy', f'IF({oregon},Tax_Tables!{absolute_coordinate(POLICY_VERSION_CELL)},"")'),
            ('Oregon dated calendar', f'IF({oregon},{DATED_SCHEDULE}!{CALENDAR_ID_ADDRESS},"")'),
        ))
        if marketplace:
            refs.append(('Oregon Marketplace basis', f'IF({oregon},{DATED_SCHEDULE}!{MARKETPLACE_BASIS_ADDRESS},"")'))
    if kansas:
        from kansas_market_receipt import SHEET as kansas_receipt

        selected = 'EXACT(Inputs!$B$136,"KS")'
        residence, pension = state_catalog.KANSAS_CANONICAL_ROWS
        # The shared Kansas catalog is the one that writes the quote contract cell.
        refs.append((state_quote_slots.IDENTITY_LABEL,
                     f'Tax_Tables!{absolute_coordinate(state_quote_slots.IDENTITY_CELL)}'))
        refs.extend((
            ('Kansas full-year residence', f'IF({selected},Inputs!$B${residence},"")'),
            ('Kansas exempt pension', f'IF({selected},Inputs!$B${pension},"")'),
            ('Kansas fiscal receipt version', f'IF({selected},{kansas_receipt}!$H$1,"")'),
        ))
        if kansas_invested:
            refs.append(('Kansas brokerage confirmation',
                         f'IF({selected},Inputs!$B${state_catalog.KANSAS_BASIS_ROW},"")'))
    if with_filing_identity or with_state_filing_runtime:
        refs.extend(FILING_CONTEXT_REFS)
    if with_state_policy:
        row = WORKBOOK_JURISDICTION_ROW
        refs.extend((
            (WORKBOOK_JURISDICTION_LABEL, f'Inputs!$B${row}'),
            ('State tax workbook schema', f'Tax_Tables!{absolute_coordinate(WORKBOOK_STATE_POLICY_SCHEMA_CELL)}'),
        ))
        if not with_state_catalog:
            refs.append(('State tax policy version', f'Tax_Tables!{absolute_coordinate(WORKBOOK_CA_POLICY_VERSION_CELL)}'))
    if with_state_catalog:
        refs.extend((
            ('State policy catalog', 'Tax_Tables!$B$270'),
            ('State policy count', 'Tax_Tables!$B$271'),
        ))
        if shared_catalog:
            policies = state_catalog.KANSAS_PREVIEW_POLICIES if kansas else state_catalog.OREGON_POLICIES
            addresses = (*state_catalog.POLICY_VERSION_CELLS, state_catalog.OREGON_VERSION_CELL)
            if kansas:
                addresses += (state_catalog.KANSAS_VERSION_CELL,)
            for policy, address in zip(policies, addresses, strict=True):
                code = policy.jurisdiction
                refs.extend(((f'State code {code}', f'"{code}"'),
                             (f'State policy {code}', f'Tax_Tables!{absolute_coordinate(address)}')))
        else:
            # Each state's code and version are read from the shared state tax table.
            for policy, code_cell, version_cell in zip(state_catalog.POLICIES, state_catalog.TABLE_CODE_CELLS,
                                                       state_catalog.TABLE_VERSION_CELLS, strict=True):
                code = policy.jurisdiction
                refs.extend(((f'State code {code}', f'Tax_Tables!{absolute_coordinate(code_cell)}'),
                             (f'State policy {code}', f'Tax_Tables!{absolute_coordinate(version_cell)}')))
    elif with_multi_state_runtime or with_state_filing_runtime:
        refs.append((WORKBOOK_FLORIDA_POLICY_VERSION_LABEL,
                     f'Tax_Tables!{absolute_coordinate(WORKBOOK_FLORIDA_POLICY_VERSION_CELL)}'))
    put('BA1','Assumptions used by the simulation','detail_title')
    put('BA2','Current typed values are compared with the completed run and its captured trials.','report_caption')
    for col,label in zip(('BA','BB','BC','BD'),('Financial driver','Current value','Typed value','Context segment')):
        put(f'{col}4',label,'header')
    for row,(label,ref) in enumerate(refs,5):
        put(f'BA{row}',label,'report_caption')
        put(f'BB{row}',f'=IF(ISBLANK({ref}),"",{ref})','report_caption')
        # Scientific notation keeps units and small rates. Type prefixes distinguish
        # a missing input, a valid zero, and text that happens to look numeric.
        put(f'BC{row}',f'=IF(ISNUMBER(BB{row}),"n"&TEXT(BB{row},"0.00000000000000E+00"),'
            f'IF(BB{row}="","b","t"&BB{row}))&"|"','report_caption')
    chunks=[]
    for row,start in enumerate(range(5,5+len(refs),16),5):
        stop=min(start+16,5+len(refs))
        put(f'BD{row}','='+'&'.join(f'BC{i}' for i in range(start,stop)),'report_caption')
        chunks.append(f'BD{row}')
    put('BA3','Current assumption record','label')
    prefix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT if with_state_policy else CONTEXT_PREFIX
    if with_filing_identity:
        prefix = FILING_NATIVE_CONTEXT
    if with_multi_state_runtime:
        prefix = MULTI_STATE_NATIVE_CONTEXT
    if with_state_filing_runtime:
        prefix = state_catalog.NATIVE_CONTEXT if with_state_catalog else STATE_FILING_NATIVE_CONTEXT
    if shared_catalog:
        prefix = (state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT if kansas_invested else
                  state_catalog.ORDERED_FIVE_STATE_NATIVE_CONTEXT if kansas else
                  state_catalog.ORDERED_MARKETPLACE_NATIVE_CONTEXT if marketplace else
                  state_catalog.ORDERED_NATIVE_CONTEXT)
    put('BB3', f'="{prefix}"&' + '&'.join(chunks),'report_caption')
    return len(refs)


def _context(m: ModuleType, baseline: Workbook, *, with_state_policy: bool = False,
             with_filing_identity: bool = False, with_multi_state_runtime: bool = False,
             with_state_filing_runtime: bool = False, with_state_catalog: bool = False,
             shared_catalog: bool = False, marketplace: bool = False, kansas: bool = False,
             kansas_invested: bool = False) -> int:
    """Bind the shared context formulas to the workbook compiler's effective tax cells."""
    def tax_value(address: str) -> object:
        """Use an authored override before reading the baseline."""
        authored = m.cells['Tax_Tables']
        return authored[address] if address in authored else baseline['Tax_Tables'][address].value

    return write_context(lambda address, value, style: m.put(MARKET, address, value, style),
                         tax_value,
                         with_state_policy=with_state_policy, with_filing_identity=with_filing_identity,
                         with_multi_state_runtime=with_multi_state_runtime,
                         with_state_filing_runtime=with_state_filing_runtime, with_state_catalog=with_state_catalog,
                         shared_catalog=shared_catalog, marketplace=marketplace, kansas=kansas,
                         kansas_invested=kansas_invested)


def _outputs(m):
    put=lambda a,v,s='report_money':m.put(SHEET,a,v,s)
    n='Trial_Inputs!$B$70'
    p=lambda c:f'Trial_Projection!${c}$5:${c}$130'
    cash=lambda c:f'Trial_Cash_Flow!${c}$5:${c}$130'
    end=lambda rng:f'INDEX({rng},{n})'
    has=f'{n}>1'
    first='IF($E$7="",1,$E$7-Trial_Inputs!$B$8+1)'
    at=lambda rng:f'INDEX({rng},{first})'
    price=at(p('G'))
    gap=lambda expression:f'IF($E$7<>"",({expression})/{price},"")'
    valid=(f'--AND(Market_Paths!$J$3="OK",COUNTIF(Trial_Cash_Flow!$AM$5:$AM$130,"OK")={n},'
           'COUNTIF(Trial_Healthcare!$T$6:$T$130,"Missing*")+COUNTIF(Trial_Healthcare!$T$6:$T$130,"Confirm*")=0)')
    expr=[CONTEXT,valid,f'--(MAX({p("BR")})<0.01)',
          f'IF(MIN({p("CI")})=999,"",MIN({p("CI")}))',
          f'MAX({p("CJ")})',end(p('BN')),end(p('BH')),
          'COUNTIF(Market_Paths!$AE$7:$AE$131,">0")','SUM(Market_Paths!$AF$7:$AF$131)',
          f'IF($E$7<>"",{at(p("B"))},"")',f'IF($E$7<>"",{price},"")',
          gap(at(p('BR'))),gap(at(cash('Q'))),gap(at(cash('O'))),gap(at(cash('D'))),
          gap(f'{at(cash("F"))}+{at(cash("M"))}'),gap(at(cash('C'))),
          gap(f'MIN({at(cash("C"))},{at(cash("N"))}+{at(cash("P"))})'),
          gap(at(cash('E'))),gap(at('Trial_Healthcare!$Q$5:$Q$130')),
          *(gap(at(cash(col))) for col in ('H',)),gap(at(p('V'))),
          gap(at(cash('I'))),gap(at(p('W'))),gap(at(cash('J'))),gap(at(p('Y'))),
          'TODAY()',f'{end(cash("O"))}/{end(p("G"))}',
          f'{end(cash("Q"))}/{end(p("G"))}',end(p('G')),
          f'IF($E$7<>"",{at(p("BR"))},"")','Trial_Inputs!B53']
    assert len(expr)==len(FIELDS)==32
    put('A6','Trial','header')
    for column,(label,formula) in enumerate(zip(FIELDS,expr,strict=True),2):
        address=f'{L(column)}7'
        put(f'{L(column)}6',label,'header')
        if column in (2,28):wrapped=formula
        else:wrapped=f'IF({has},{formula},{0 if column==3 else chr(34)+chr(34)})'
        put(address,'='+wrapped,COLUMN_STYLES.get(column,'report_money'))
    for offset in range(ANNUAL_CAPACITY):
        for nominal in (False,True):
            column=ANNUAL_FIRST+offset+int(nominal)*ANNUAL_CAPACITY
            put(f'{L(column)}6',f'Year {offset} balance, {"future" if nominal else "today’s"} dollars','header')
            put(f'{L(column)}7',f'=IF({offset}<{n},Trial_Projection!{"BH" if nominal else "BN"}{offset+5},"")')
    put(f'{SIGNATURE}6','Assumptions after capture','header')
    put(f'{SIGNATURE}7','='+CONTEXT,'report_caption')
    # Per-year flags simplify first-failure retrieval without array formulas.
    m.put('Trial_Projection','CI4','Shortfall age, or 999','header')
    m.put('Trial_Projection','CJ4','Unpaid balance, today’s dollars','header')
    for row in range(5,131):
        m.put('Trial_Projection',f'CI{row}',f'=IF({row}-4<={n},IF(BR{row}>=0.01,C{row},999),"")','whole')
        m.put('Trial_Projection',f'CJ{row}',f'=IF({row}-4<={n},BR{row}/G{row},"")','money')


def configure(m: ModuleType, baseline: Workbook, *, with_state_policy: bool = False,
              with_filing_identity: bool = False, with_multi_state_runtime: bool = False,
              with_state_filing_runtime: bool = False, with_state_catalog: bool = False) -> None:
    """Author the live capture cells and the selected assumption record format."""
    _context(m, baseline, with_state_policy=with_state_policy, with_filing_identity=with_filing_identity,
             with_multi_state_runtime=with_multi_state_runtime, with_state_filing_runtime=with_state_filing_runtime,
             with_state_catalog=with_state_catalog)
    _outputs(m)
    m.put(SHEET,'A7','=B3','whole')
    # The runner writes a contiguous batch: fixed, flexible, early-loss and
    # required stresses. Unused capacity remains genuinely blank.
    m.native_names={SHEET:capture_names()}


def capture_names() -> dict[str, str]:
    """Return the local names of the typed current row and contiguous saved block."""
    return {
        'RiskTrialCurrent':f'$B$7:${SIGNATURE}$7',
        'RiskTrialResults':f'$B${FIRST}:${SIGNATURE}${LAST}',
        'RiskTrialIDs':f'$A${FIRST}:$A${LAST}',
    }
