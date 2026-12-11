"""A bounded, discontinuity-aware annual withdrawal solver for Excel.

Probe both conversion policies, choose the earliest feasible cash interval,
then refine to a cent. Every evaluated draw has its own tax and ACA credit.
"""
from dataclasses import replace
import re
from types import ModuleType
from typing import TYPE_CHECKING, Any

import oregon_dated_settlement
import oregon_ira_credit_worksheet
import oregon_workbook
import state_quote_slots
import state_rules
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, get_column_letter as L

if TYPE_CHECKING:
    from oregon_shared_combined_route import Selection
    from tax_policy import StateQuoteBuild

POINTS = 9
CLIFF_PROBES = 27
GRID = POINTS + CLIFF_PROBES
ITERATIONS = 49
ROWS = 2 * GRID + 1 + ITERATIONS + 1
SHARED_KANSAS_SCOPE_COLUMN = 'DA'
# The year's state amounts: a label and a value column beside the source bank, one row each
# from the first row of the year's search (``state_rules.AMOUNTS``).
YEAR_LABEL_COLUMN, YEAR_VALUE_COLUMN = 'CC', 'CD'

BASE_COLUMNS = {'V':'E','W':'F','Y':'G','AA':'H','AE':'I','AD':'J','AH':'K','AI':'L','AJ':'M','AK':'N',
                'AM':'O','AN':'P','AO':'Q','AP':'R','AQ':'S','AS':'T','AT':'U','AV':'V',
                'FundingMargin':'W','AcaMagi':'X','PremiumCredit':'Y','FundingStatus':'Z'}
BASE_HEADERS = ['Requested draw','Lower draw','Upper draw','Allow conversion','Taxable draw','Traditional draw',
                'Roth draw','Conversion','Realized gain or loss','Ordinary before Social Security','Provisional income',
                'Taxable Social Security','Ordinary income','Adjusted gross income','Ordinary taxable','Federal ordinary',
                'Federal gains','Investment income tax','AMT','State taxable income','State income tax','Current tax',
                'Funding margin','ACA MAGI','Premium credit','Funding status']

def _extra_headers(tax: ModuleType, kansas_2027: bool, table: bool = False) -> dict[str, str]:
    """Choose the extra result columns for the requested compiler mode.

    A quote that reads the shared state tax table (``table``) adds its own columns last.
    """
    extra = {**tax.EXTRA_HEADERS, **tax.KANSAS_CANDIDATE_HEADERS} if kansas_2027 else tax.EXTRA_HEADERS
    return {**extra, **tax.TABLE_HEADERS} if table else extra


def columns(tax: ModuleType, *, kansas_2027: bool = False, table: bool = False) -> dict[str, str]:
    """Keep legacy result addresses and append any opted-in state details."""
    return {**BASE_COLUMNS,**{key:L(i) for i,key in enumerate(_extra_headers(tax, kansas_2027, table),27)}}


def oregon_columns(tax: ModuleType, *, ira_credit: bool = False) -> dict[str, str]:
    """Add separate probe columns for the Oregon quote's intermediate amounts."""
    base = columns(tax)
    extra = oregon_dated_settlement.QUOTE_COLUMNS.copy()
    if ira_credit:
        extra[oregon_ira_credit_worksheet.CREDIT_KEY] = oregon_ira_credit_worksheet.CREDIT_COLUMN
    if base.keys() & extra.keys() or set(base.values()) & set(extra.values()):
        raise ValueError('Oregon quote intermediates must use distinct probe columns.')
    return base | extra


def detail_column(column):
    return L(column_index_from_string(column) + 3)


def detail_address(address):
    column, row = coordinate_from_string(address)
    return f'{detail_column(column)}{row}'


def _detail_formula(formula):
    """Shift local references past the worksheet’s audit columns."""
    tokens = Tokenizer('=' + formula)
    for token in tokens.items:
        if token.subtype == 'RANGE' and '!' not in token.value:
            token.value = re.sub(r'([A-Z]+)(?=\$?\d+)', lambda match: detail_column(match[1]), token.value)
    return tokens.render()


def year_amounts(m: ModuleType, sheet: str, first: int, c: dict[str, Any], quote: 'StateQuoteBuild',
                 tax: ModuleType) -> state_rules.YearAmounts | None:
    """Write the year's state amounts once, at the first rows of the year's search, and return where they are.

    Only a quote that reads the shared state tax table has them. They read the year's
    Projection codes and are blank where the year is inactive (``c['active']``). The
    returned cells are in the solver's unshifted columns, like every candidate reference.
    """
    if not quote.reads_table():
        return None
    amounts = state_rules.YearAmounts(L(column_index_from_string(YEAR_VALUE_COLUMN) - 3), first)
    m.put(sheet, f'{YEAR_LABEL_COLUMN}1', 'State amount for the year', 'header')
    m.put(sheet, f'{YEAR_VALUE_COLUMN}1', 'Value', 'header')
    for name, formula in tax.year_amounts(c['p'], quote, amounts).items():
        row = amounts.row(name)
        m.put(sheet, f'{YEAR_LABEL_COLUMN}{row}', name, 'label')
        value = m.source_cache.localize(sheet, _detail_formula(f'IF({c["active"]},{formula},"")'), first)
        state_quote_slots.check_formula_limits(name, value, state_quote_slots.MAX_AMOUNT_LENGTH)
        m.put(sheet, f'{YEAR_VALUE_COLUMN}{row}', value, 'decimal' if 'factor' in name.lower() else 'cents')
    return amounts


def headers(m, sheet: str, tax: ModuleType, *, with_oregon_preview: bool = False, kansas_2027: bool = False,
            with_kansas_state_columns: bool = False, table: bool = False) -> None:
    """Label the result columns for the selected funding mode."""
    if with_oregon_preview and kansas_2027:
        raise ValueError('The Kansas annual candidate uses a separate worksheet mode.')
    base = BASE_HEADERS
    if with_kansas_state_columns:
        base = [name.replace('State taxable income', 'Kansas taxable income').replace('State income tax', 'Kansas income tax')
                for name in base]
    guide_space = [''] if kansas_2027 else []
    m.row(sheet, 1, ['Year', 'Age', 'Calculation step', *base, *_extra_headers(tax, kansas_2027, table).values(),
                    *guide_space, 'Candidate point or lower bound', 'Best funding margin', 'Best available draw'], 'header')


def account_draws(request: str, *, mandatory: str, brokerage: str, traditional: str, roth: str,
                  brokerage_start: str, brokerage_end: str, traditional_end: str, capacity: str) -> tuple[str, str, str]:
    """Return the shared draw formulas using the supplied account endpoints."""
    taxable = (f'IF({request}>={brokerage_end},{brokerage},'
               f'MIN({brokerage},MAX(0,{request}-{brokerage_start})))')
    pretax = (f'IF({request}>={traditional_end},{traditional},'
              f'IF({request}<={brokerage_end},MIN(MAX({request},{mandatory}),{brokerage_start}),'
              f'MIN({traditional},MAX({brokerage_start},{request}-{brokerage}))))')
    aftertax = f'IF({request}>={capacity},{roth},MIN({roth},MAX(0,{request}-{traditional_end})))'
    return taxable, pretax, aftertax


def emit(m,sheet,first,c,request,tax,health,*,quote=None, with_oregon_preview=False,
         oregon_year: oregon_dated_settlement.Year | None = None,
         oregon_combined: 'Selection | None' = None, candidate_cells: list[str] | None = None):
    quote = quote if quote is not None else tax.StateQuoteBuild()
    priced = replace(quote, oregon=oregon_year.quote_inputs() if oregon_year is not None else None)
    if amounts := c.get('year_amounts') or year_amounts(m, sheet, first, c, priced, tax):
        priced = replace(priced, amounts=amounts)
    kansas_2027 = quote.kansas
    kansas = kansas_2027 is not None
    shared_kansas = (kansas and quote.multi_state
                     and kansas_2027.with_state_columns and kansas_2027.planning_year is not None)
    if kansas:
        if not shared_kansas and (quote.multi_state or with_oregon_preview or oregon_year is not None):
            raise ValueError('The Kansas annual candidate uses a separate worksheet mode.')
        if first != 2 and kansas_2027.planning_year is None:
            raise ValueError('The Kansas worksheet candidate supports one funding year.')
    with_kansas_details = kansas and not kansas_2027.with_state_columns
    table = priced.reads_table()
    common_columns = columns(tax, kansas_2027=with_kansas_details, table=table)
    col = oregon_columns(tax, ira_credit=oregon_year.ira_credit) if oregon_year is not None else common_columns
    extra_count = len(_extra_headers(tax, with_kansas_details, table))
    p,prev,cash,h=(c[k] for k in ('p','prev','cash','health'))
    base_enabled=c['active']; cap=cash('K'); mandatory=p('T'); trad_limit=cash('I'); broker_cap=cash('H')
    if kansas:
        scope = tax.kansas_candidate_scope(p, c['fed_loss'], c['ca_loss'], kansas_2027)
        cell = tax.KANSAS_CHECK_CELL
        if shared_kansas:
            cell = f'${SHARED_KANSAS_SCOPE_COLUMN}${first}'
        elif kansas_2027.planning_year is not None:
            column, _ = coordinate_from_string(cell.replace('$', ''))
            cell = f'${column}${first}'
        ready = f'IF({scope},"{tax.KANSAS_READY}","{tax.KANSAS_NEEDS_FACTS}")'
        qualified = f'EXACT({cell},"{tax.KANSAS_READY}")'
        if shared_kansas:
            state = f'EXACT({kansas_2027.jurisdiction},"KS")'
            ready = f'IF({state},{ready},"")'
            qualified = f'IF({state},{qualified},TRUE())'
        elif kansas_2027.clear_dormant_check:
            ready = f'IF({base_enabled},{ready},"")'
        m.put(sheet, detail_address(cell.replace('$', '')), '=' + ready, 'note')
        base_enabled = f'AND({base_enabled},{qualified})'
    oregon = oregon_workbook.ACTIVE if with_oregon_preview else None
    state = oregon_workbook.ACTIVE if oregon_year is not None else oregon
    enabled = f'AND({base_enabled},NOT({state}))' if state else base_enabled
    room=f'MAX(0,{trad_limit}-{mandatory})'
    pref=f'IF(Inputs!$B$48=2,MIN({room},{p("U")}),0)'
    # Use the exact traditional balance when the preferred draw exhausts it.
    # Re-adding a mandatory draw to the remaining room can change its last bit.
    preferred_limit=f'IF({pref}>={room},{trad_limit},{mandatory}+{pref})'
    aca=f'AND({h("M")}>0,{h("N")}>0,{h("O")}>0)'
    exact_conversion=request is not None
    req=request if exact_conversion else f'Inputs!$B$47*{p("G")}'
    allow=(f'AND({p("E")}<>"Working",{p("R")}=0)' if exact_conversion else
           f'AND({p("E")}<>"Working",{p("R")}=0,IF(Inputs!$B$97=1,{p("C")},{p("D")})<=Inputs!$B$50)')
    control=first+2*GRID
    search=control+1; final=first+ROWS-1
    # The shorter Kansas previews keep one blank column after their quote details.
    scratch_start=27+extra_count+int(with_kansas_details)
    scratch=L(scratch_start)
    best=L(scratch_start+1)
    scratch_cell=lambda t:f'${scratch}${t}'
    # The first grid always has these source values, including during a
    # no-conversion retry. Both policies use the same withdrawal boundaries.
    broker_lo = scratch_cell(first+1)
    broker_hi = scratch_cell(first+2)
    trad_hi = scratch_cell(first+3)
    short_draw=L(scratch_start+2)
    overrides = {}
    scores = {}
    combined_selection = {}
    if oregon_year is not None:
        ordinary_enabled = (f'AND({base_enabled},NOT({oregon_combined.active()}))'
                            if oregon_combined else base_enabled)
        overrides, scores = oregon_dated_settlement.search_fields(
            oregon_year, first, GRID, control, final, p=p, cash=cash, health=h, prior_tax_index=prev('H'),
            active=ordinary_enabled,
            lower=scratch, best=best, short=short_draw,
        )
    if oregon_combined:
        for letter in 'ABC':
            combined_selection[f'{letter}{final}'] = f'IF({oregon_combined.ready()},{oregon_combined.value(7)},"")'
        combined_selection[f'D{final}'] = f'IF({oregon_combined.ready()},0,"")'
        combined_selection[f'Z{final}'] = f'IF({base_enabled},{oregon_combined.value(6)},"")'
    def put(addr,value,limit_key=None):
        if addr in overrides:
            value = f'IF({state},{overrides[addr]},{value})'
        if oregon_combined and addr in combined_selection:
            value = f'IF({oregon_combined.active()},{combined_selection[addr]},{value})'
        if stage_guard := c.get('stage_guard'):
            value = f'IF({stage_guard},{value},"")'
        address = detail_address(addr)
        formula = m.source_cache.localize(sheet, _detail_formula(value), first)
        if limit_key is not None:
            # Check the formula as written, after every guard has wrapped it.
            step = table and limit_key in state_quote_slots.STEP_KEYS
            state_quote_slots.check_formula_limits(
                limit_key, formula, state_quote_slots.MAX_STEP_LENGTH if step else state_quote_slots.MAX_FORMULA_LENGTH)
        m.put(sheet, address, formula)
        if candidate_cells is not None:
            candidate_cells.append(address)
    def on(guard,formula): return f'IF({guard},{formula},"")'
    def at(letter,t): return f'${letter}${t}'
    def shared(letter,lo,hi,formula,limit_key=None):
        put(f'{letter}{lo}',formula,limit_key)
        if hi>lo:
            column = detail_column(letter)
            m.shared[sheet][f'{column}{lo}'] = f'{column}{lo}:{column}{hi}'

    for column, value in zip('AB', (p('B'), p('C'))):
        m.put(sheet, f'{column}{first}', _detail_formula(on(base_enabled, value)), 'whole')
        following = f'{column}{first + 1}'
        m.put(sheet, following, f'=IF(ISNUMBER($A${first}),${column}${first},"")', 'whole')
        m.shared[sheet][following] = f'{following}:{column}{final}'

    grid_end = first + GRID - 1
    for start, stop, label in (
        (first, grid_end, 'Test with conversion'),
        (grid_end + 1, control - 1, 'Test without conversion'),
        (control, control, 'Choose search range'),
        (search, final - 1, 'Refine draw'),
        (final, final, 'Selected draw'),
    ):
        row = f'C{start}'
        label_text = f'"{label}"'
        if oregon_year is not None and start in (first, first+GRID):
            label_text = f'IF({state},"Oregon withdrawal probe",{label_text})'
        m.put(sheet, row, f'=IF(ISNUMBER($A{start}),IF(ISNUMBER($D{start}),{label_text},"Skipped"),"")', 'label')
        if stop > start:
            m.shared[sheet][row] = f'{row}:C{stop}'

    if request is not None:
        request_column = detail_column(L(scratch_start+3))
        m.put(sheet, f'{request_column}1', 'Conversion request', 'header')
        m.put(sheet, f'{request_column}{first}', f'=IF(ISNUMBER($A{first}),{request},"")', 'cents')
        following = f'{request_column}{first + 1}'
        m.put(sheet, following, f'=IF(ISNUMBER($A${first}),${request_column}${first},"")', 'cents')
        m.shared[sheet][following] = f'{following}:{request_column}{final}'

    # Structural nodes partition gross draw into traditional, brokerage and
    # Roth sections, and partition the capped conversion and loss formulas.
    def draw_for_trad(amount):
        w=f'MAX({mandatory},MIN({trad_limit},{amount}))'
        return f'IF({w}<={broker_lo},{w},{w}+{broker_cap})'
    base_points=['0',preferred_limit,f'{broker_lo}+{broker_cap}',f'{trad_limit}+{broker_cap}',cap,
                 draw_for_trad(f'{prev("BE")}-{req}'),draw_for_trad(f'{mandatory}+{p("U")}-{req}'),
                 draw_for_trad(f'{mandatory}+{p("U")}'),
                 f'IF({p("AB")}=1,{broker_lo},{broker_lo}+MAX(0,MIN({broker_cap},({c["fed_loss"]}-Tax_Tables!$B$190)/(1-{p("AB")}))))']

    def min_feasible(lo,hi):
        options=','.join(f'IF(AND(ISNUMBER(W{t}),W{t}>=0),A{t},{cap}+1)' for t in range(lo,hi+1))
        return f'MIN({options})'

    grid_1_end=first+GRID-1
    mode1_ok=f'{at("A",control)}<={cap}'
    for mode,g in ((1,first),(0,first+GRID)):
        guard=enabled if mode==1 else f'AND({enabled},NOT({mode1_ok}))'
        if exact_conversion and mode==0:
            # A request is tested as a policy, not silently replaced with zero.
            guard='FALSE()'
        # Stable sort nodes; default legacy coverage evaluates just zero and capacity.
        for j,node in enumerate(base_points):
            put(f'{scratch}{g+j}',on(guard,node))
        for j in range(POINTS):
            run=guard if j in (0,POINTS-1) else f'AND({guard},{aca})'
            put(f'A{g+j}',on(run,f'SMALL({scratch_cell(g)}:{scratch_cell(g+POINTS-1)},{j+1})'))
        phase_ranges=[('0',broker_lo),(broker_lo,broker_hi),(broker_hi,cap)]
        t=g+POINTS
        for low,high in phase_ranges:
            for ratio in ('1','1.33','4'):
                cutoff=f'({h("O")}*{ratio})'; terms=[]
                for j in range(POINTS-1):
                    a,b=at('A',g+j),at('A',g+j+1); ml,mh=at('X',g+j),at('X',g+j+1)
                    crossed=(f'OR(AND({ml}<={cutoff},{mh}>{cutoff}),AND({mh}<={cutoff},{ml}>{cutoff}))' if ratio=='4'
                             else f'OR(AND({ml}<{cutoff},{mh}>={cutoff}),AND({mh}<{cutoff},{ml}>={cutoff}))')
                    terms.append(f'IF(AND({b}>{a},{a}>={low},{b}<={high},{crossed}),{a}+({cutoff}-{ml})*({b}-{a})/({mh}-{ml}),{cap}+1)')
                put(f'{scratch}{t}',on(f'AND({guard},{aca})',f'MIN({",".join(terms)})'))
                cross=scratch_cell(t)
                eps=f'MAX(0.00001,ABS({cross})*0.000000000000002)'
                for k,x in enumerate((f'MAX({low},{cross}-{eps})',cross,f'MIN({high},{cross}+{eps})')):
                    put(f'A{t+k}',on(f'AND(ISNUMBER({cross}),{cross}<={cap})',x))
                t+=3
        assert t==g+GRID
        shared('D',g,g+GRID-1,on('ISNUMBER($A'+str(g)+')',str(mode)))

    put(f'A{control}',on(enabled,min_feasible(first,grid_1_end)))
    put(f'B{control}',on(enabled,min_feasible(first+GRID,control-1)))
    if exact_conversion:
        put(f'D{control}',on(enabled,'1'))
        chosen=f'A{control}'
    else:
        put(f'D{control}',on(enabled,f'IF({mode1_ok},1,0)'))
        chosen=f'MIN(A{control},B{control})'
    put(f'C{control}',on(enabled,chosen))
    feasible=f'{at("C",control)}<={cap}'
    initial_lo=','.join(f'IF(AND(ISNUMBER(A{t}),D{t}={at("D",control)},A{t}<{at("C",control)}),A{t},0)' for t in range(first,control))
    put(f'{scratch}{control}',on(enabled,f'IF({feasible},MAX({initial_lo}),0)'))
    best_margin=(f'IF({at("D",control)}=1,MAX(W{first}:W{grid_1_end}),'
                 f'MAX(W{first+GRID}:W{control-1}))')
    put(f'{best}{control}',on(f'AND({enabled},NOT({feasible}))',best_margin))
    best_draw=','.join(f'IF(AND(ISNUMBER(W{t}),D{t}={at("D",control)},W{t}>={at(best,control)}-0.0000001),A{t},{cap}+1)' for t in range(first,control))
    put(f'{short_draw}{control}',on(f'AND({enabled},NOT({feasible}))',f'MIN({best_draw})'))
    lo0=scratch_cell(control); hi0=at('C',control)
    search_needed=f'AND({enabled},{feasible},{hi0}>{lo0})'
    put(f'B{search}',on(search_needed,lo0)); put(f'C{search}',on(search_needed,hi0))
    t=search+1
    shared('B',t,final-1,on(search_needed,f'IF(W{t-1}<0,A{t-1},B{t-1})'))
    shared('C',t,final-1,on(search_needed,f'IF(W{t-1}>=0,A{t-1},C{t-1})'))
    shared('A',search,final-1,on(search_needed,f'(B{search}+C{search})/2'))
    shared('D',search,final-1,on(f'ISNUMBER(A{search})',at('D',control)))
    final_lo = f'IF({search_needed},IF(W{final-1}<0,A{final-1},B{final-1}),0)'
    final_hi = f'IF({search_needed},IF(W{final-1}>=0,A{final-1},C{final-1}),IF({feasible},{hi0},{at(short_draw,control)}))'
    final_mode = at('D',control)
    if oregon:
        final_lo = f'IF({oregon},{oregon_workbook.DRAW},{final_lo})'
        final_hi = f'IF({oregon},{oregon_workbook.DRAW},{final_hi})'
        final_mode = f'IF({oregon},0,{final_mode})'
    put(f'B{final}',on(base_enabled,final_lo))
    put(f'C{final}',on(base_enabled,final_hi))
    put(f'A{final}',on(base_enabled,f'C{final}'))
    put(f'D{final}',on(base_enabled,final_mode))

    # One shared candidate block. The control row has a numeric A, so exclude
    # it explicitly to prevent its result cells from entering either grid.
    t=first; a=f'A{t}'
    # Each exact breakpoint returns the account's stated capacity. Between
    # breakpoints, only the current account takes a partial withdrawal.
    taxable, trad, roth = account_draws(
        a, mandatory=mandatory, brokerage=broker_cap, traditional=trad_limit, roth=cash('J'),
        brokerage_start=broker_lo, brokerage_end=broker_hi, traditional_end=trad_hi, capacity=cap,
    )
    # The comparison varies the request, using the same capped conversion
    # policy and bracket as the projection.
    conversion=f'IF(AND(D{t}=1,{allow}),MIN(MAX(0,{prev("BE")}-F{t}),{req},IF(Inputs!$B$48=2,MAX(0,{p("U")}-MAX(0,F{t}-{mandatory})),{req})),0)'
    def ref(k):
        if k=='OpeningFedLoss': return c['fed_loss']
        if k=='OpeningCaLoss': return c['ca_loss']
        if k in col: return f'{col[k]}{t}'
        return p(k)
    old_ordinary=f'{p("I")}-{p("J")}-{p("K")}+F{t}+H{t}+{p("O")}+{p("AC")}'
    formulas={'V':taxable,'W':trad,'Y':roth,'AA':conversion,'AD':old_ordinary,
              **tax.candidate_formulas(ref, priced)}
    # Keep state audit columns after the shared cash fields in the workbook plan.
    state_details = {key: formulas.pop(key) for key in col if key not in common_columns}
    formulas['AcaMagi']=f'N{t}+{p("N")}-L{t}+{p("AG")}'
    formulas['PremiumCredit']=health.credit_from(f'X{t}',h('M'),h('N'),h('O'),p('B'))
    formulas['FundingMargin']=f'{cash("C")}+SUM(E{t}:G{t})-{cash("D")}+{cash("E")}-{cash("F")}-V{t}+Y{t}'
    formulas.update(state_details)
    probe=f'AND(ISNUMBER(A{t}),ROW()<>{control})'
    if oregon:
        for key, source in oregon_workbook.SELECTED_QUOTE.items():
            formulas[key] = f'IF({oregon},{source},{formulas[key]})'
    if oregon_combined:
        for key, source in oregon_combined.fields().items():
            formulas[key] = f'IF(AND(ROW()={final},{oregon_combined.active()}),{source},{formulas[key]})'
    for key,formula in formulas.items():
        assert key in col,(key,formula)
        shared(col[key],first,final,on(probe,formula.lstrip('=')),key)
    for address, formula in scores.items():
        put(address, on(state, formula))
    status = f'IF(AND({feasible},OR(C{final}-B{final}>0.005,W{final}<-0.005),{search_needed}),"Check funding convergence",IF(W{final}<-0.009999,"Unfunded","Funded"))'
    if oregon:
        status = f'IF({oregon},{oregon_workbook.STATUS},{status})'
    put(f'Z{final}',on(base_enabled,status))
    return final,col
