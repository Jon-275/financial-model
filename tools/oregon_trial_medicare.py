"""Settle the selected Oregon Medicare trial after the prior IRA is exactly depleted."""

from types import ModuleType

from openpyxl.formula.translate import Translator
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, range_boundaries

from formula_sources import VALUE_COLUMN
from funding_search import ROWS, columns, detail_address
from oregon_dated_settlement import Year
import oregon_shared_combined_route as route
from oregon_shared_probe_binding import _same
import tax_policy


SHEET = 'Oregon Trial Medicare'
_FUNDING = 'Trial_Funding_Calc'
_MATCH = route._matches
_FIRST_TRIAL = route.Selection(2027,trial=True)


def _ref(address: str) -> str:
    """Address one compiler-owned Medicare calculation."""
    column, row = coordinate_from_string(address)
    return f"'{SHEET}'!${column}${row}"


READY = f'EXACT({_ref("B2")},"Current")'
SETTLED = _ref('B20')
STATUS = _ref('B21')
_DECISION_GAP = '0.00001'
_MAX_CASH = '200000'


def _typed_money(cell: str) -> str:
    """Keep the reviewed floating error bound inside the certified money range."""
    return f'AND(ISNUMBER({cell}),{cell}>=0,{cell}<={_MAX_CASH})'


def _charge_checks() -> tuple[str, ...]:
    """Tie the zero surcharge to the actual 2027 return and reviewed table."""
    table = 'Tax_Tables!'
    reviewed = {'C89':0,'D89':0,'B183':109000,'B184':137000,'B185':171000,'B186':205000,'B187':500000}
    rates = tuple(f'AND(NOT(_xlfn.ISFORMULA({table}{cell})),{_same(table+cell,str(value))})'
                  for cell,value in reviewed.items())
    lookback = 'Trial_Healthcare!$Y$8'
    selected_magi = _FIRST_TRIAL.work(6)
    threshold = f'ROUND({table}$B$183*B4/1000,0)*1000'
    # On this bounded CPI range the next four thresholds remain above the first.
    bottom = 'EXACT(_xlfn.FORMULATEXT(Tax_Tables!E89),"=(C89+D89)*12")'
    return (bottom,*rates,_same('Tax_Tables!E89','0'),_same(lookback,selected_magi),f'Trial_Healthcare!$Z$8="Single"',
            f'GESTEP({threshold},{lookback})')


def _candidate(
    model: ModuleType, previous: route.Selection, policy: Year, *,
    sampled_prior: tuple[str, str],
) -> None:
    """Price exact carried obligations and settle the first proved brokerage request."""
    put = model.put
    prior_price, certified_zero = sampled_prior
    put(SHEET, 'B3', f'=IFERROR({certified_zero},FALSE())')
    zero = _ref('B3')
    current_rate = 'Market_Paths!$F$9'
    rate_check = f'AND(ISNUMBER({current_rate}),{current_rate}>-1)'
    schedule = policy.schedule('verified')
    balance = (zero, _same('Trial_Projection!$BE$7', '0'))
    unchanged = ('AA', 'AB', 'AC', 'AD', 'AE')
    cash_checks = ('E', 'I', 'J', 'AB')
    pre = (
        route.ACTIVE, 'Market_Paths!$J$3="OK"', 'Trial_Inputs!$B$70=4', previous.ready(),
        'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$7,"OK")=3', *balance, 'Trial_Projection!$B$8=2029',
        'Trial_Projection!$C$8=65','EXACT(Trial_Projection!$F$8,"Single")',
        f'AND(_xlfn.ISFORMULA({schedule}),{schedule})',
        f'AND(_xlfn.ISFORMULA({current_rate}),{rate_check},{current_rate}<=0.05)',
        'Market_Paths!$A$9=2029',
        *(_same(f'Market_Paths!${column}$9','0') for column in unchanged),
        *(_same(f'Trial_Projection!${cell}','0') for cell in
          ('BF$7','BG$7','BW$7','BY$7','I$8','J$8','L$8','N$8','O$8','P$8','T$8','AC$8','AF$8','AG$8')),
        *(_same(f'Trial_Cash_Flow!${key}$8','0') for key in cash_checks),
    )
    put(SHEET,'B22',f'=IFERROR(AND({",".join(pre)}),FALSE())')
    put(SHEET,'B4',f'=IF(B22,{prior_price}*(1+{current_rate}),"")')
    put(SHEET,'B5','=IF(B22,Inputs!$B$37*B4,"")')
    put(SHEET,'B6','=IF(B22,SUM(Inputs!$B$108,Inputs!$B$110,Inputs!$B$112,Inputs!$B$114)*B4,"")')
    put(SHEET,'B7','=IF(B22,Trial_Cash_Flow!$F$8,"")')
    put(SHEET,'B8','=IF(B22,Trial_Cash_Flow!$AR$8,"")')
    put(SHEET,'B9','=IF(B22,Trial_Cash_Flow!$H$8,"")')
    put(SHEET,'B10','=IF(B22,SUM(B7,B8,B5,B6),"")')
    medical = (
        'EXACT(Trial_Healthcare!$D$8,"Medicare")', 'Trial_Healthcare!$W$8=1','Trial_Healthcare!$X$8=0',
        *(_same(f'Trial_Healthcare!${key}$8','0') for key in ('L','M','N','O')),
        _MATCH('Trial_Healthcare!$P$8','B6'),'B6>0',*_charge_checks(),
    )
    pricing = (
        *(_typed_money(f'B{row}') for row in range(7,11)),
        _same('B7','Trial_Cash_Flow!$O$7'), _same('B8','Trial_Cash_Flow!$Q$7'),
        _same('B9','Trial_Projection!$BC$7'), _same('B9','Trial_Projection!$BD$7'),
        *(_MATCH(f'Market_Paths!${column}$9','B4') for column in 'GIJ'),
        _MATCH('Trial_Projection!$AW$8','B5'),_MATCH('Trial_Cash_Flow!$D$8','SUM(B8,B5,B6)'),
    )
    # A separated shortfall uses the entire account. If there is enough cash,
    # require a margin on both sides of the cent comparison before choosing
    # the next cent or the actual fractional cap.
    decision = (f'OR(B9<B10-{_DECISION_GAP},AND(B9>B10+{_DECISION_GAP},'
                f'ABS(B10-ROUND(B10,2))>{_DECISION_GAP}))')
    checks = f'AND({",".join((*medical,*pricing,decision))})'
    problem = '"Check the 2029 Medicare prices, surcharge or cash boundary"'
    depletion = '"Close both Oregon trial years with exactly zero IRA"'
    put(SHEET,'B2',f'=IF({route.STATE},IFERROR(IF(B22,IF({checks},"Current",{problem}),{depletion}),{problem}),"")')
    ready = 'EXACT(B2,"Current")'
    for row, expression in (
        (11,'IF(B9<B10,B9,MIN(B9,ROUNDUP(B10,2)))'),
        (12,'IF(B9<B10,"Unfunded","Funded")'),
        (13,'MIN(B11,B7)'),
        (14,'MIN(B11-B13,SUM(B8,B5,B6))'),
        (15,'B7-B13'),
        (16,'SUM(B8,B5,B6)-B14'),
        (17,'B9-(B13+B14)'),
    ):
        put(SHEET,f'B{row}',f'=IF({ready},{expression},"")')


def _selected(model: ModuleType) -> None:
    """Mount the terminal quote in the existing 2029 common funding result."""
    first, last = 2+2*ROWS, 1+3*ROWS
    cells, groups = model.cells[_FUNDING], model.shared[_FUNDING]
    outputs = {'V':_ref('B11'),'FundingMargin':f'{_ref("B11")}-{_ref("B10")}',
               'FundingStatus':_ref('B12')}
    values = {'A':_ref('B11'),'B':_ref('B11'),'C':_ref('B11'),'D':'0'}
    values.update({column:outputs.get(key,'0') for key,column in columns(tax_policy).items()})
    physical = {detail_address(f'{column}{last}'):expression for column,expression in values.items()}
    anchors = {}
    for source, span in tuple(groups.items()):
        _, top, _, bottom = range_boundaries(span)
        if top >= first and bottom == last:
            column, _ = coordinate_from_string(source)
            target = f'{column}{last}'
            if target in physical:
                anchors[target] = Translator(cells[source],origin=source).translate_formula(target)
                groups[source] = f'{source}:{column}{last-1}'
    for cell, formula in tuple(cells.items()):
        column, row = coordinate_from_string(cell)
        # The linked policy inputs in BD/BE extend through unrelated funding years.
        inside = first <= row <= last and column_index_from_string(column) < VALUE_COLUMN-1
        if inside and isinstance(formula,str) and formula.startswith('=') and cell not in physical:
            model.put(_FUNDING,cell,f'=IF({route.STATE},"",{formula[1:]})')
    for cell, expression in physical.items():
        old = anchors[cell] if cell in anchors else cells[cell]
        model.put(_FUNDING,cell,f'=IF({route.STATE},IF({READY},{expression},""),{old[1:]})')


def _settled(model: ModuleType) -> None:
    """Publish only a completed common ledger that matches the terminal quote."""
    cash, projection = 'Trial_Cash_Flow!', 'Trial_Projection!'
    old = model.cells['Trial_Cash_Flow']['AM8'][1:]
    model.put('Trial_Cash_Flow','AM8',f'=IF({route.STATE},IF({READY},{old},"Review"),{old})')
    # AX is the preview's Oregon retirement-income credit column, blank for other states.
    model.put('Trial_Cash_Flow','AX8',f'=IF(AND({route.STATE},{READY}),0,"")','cents')
    amounts = {
        projection+'V8':'B11', projection+'W8':'0',projection+'BE8':'0',projection+'BC8':'B17',
        projection+'BD8':'B17',projection+'AV8':'0',projection+'AT8':'0',cash+'N8':'B13',
        cash+'P8':'B14',cash+'O8':'B15',cash+'Q8':'B16',cash+'AX8':'0',cash+'AC8':'0',
    }
    checks = ','.join(_MATCH(cell,amount) for cell,amount in amounts.items())
    model.put(SHEET,'B20',f'=IFERROR(IF({READY},AND({cash}AM8="OK",EXACT({cash}L8,B12),{checks}),FALSE()),FALSE())')
    model.put(SHEET,'B21',f'=IF({route.STATE},IF(B20,"Current",IF({READY},"Check the 2029 cash reconciliation",B2)),"")')


def configure(
    model: ModuleType, previous: route.Selection, policy: Year, *, sampled_prior: tuple[str, str],
) -> None:
    """Retain the ordinary common ledgers and certify a single guarded trial row."""
    model.MODULES.append(SHEET)
    model.put(SHEET,'A1','Oregon trial Medicare handoff','report_title')
    model.put(SHEET,'A2','2029 forecast. Uses the selected 2027 return and 2028 closing cash.','report_caption')
    for row,label in enumerate(('Price factor','Living costs','Medical costs','Old taxes due','Old bills due',
                                'Opening brokerage','Total due','Selected draw','Funding status','Tax paid',
                                'Bills paid','Unpaid tax','Unpaid bills','Closing brokerage and basis'),4):
        model.put(SHEET,f'A{row}',label,'label')
    _candidate(model, previous, policy, sampled_prior=sampled_prior)
    _selected(model)
    _settled(model)
