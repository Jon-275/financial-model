"""Reconcile selected Oregon Medicare pricing and carry into the funding solver."""

from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

from oregon_dated_settlement import Year
import oregon_shared_combined_route as route
from oregon_shared_probe_binding import _same
from oregon_sampled_cpi_comparison import medical_floor
from state_catalog import OREGON_SAMPLED_PERIODS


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
    filing = 'Trial_Projection!$F$8'
    multiple = f'IF(EXACT({filing},"MFJ"),2,1)'
    threshold = f'ROUND({table}$B$183*B4/1000,0)*1000*{multiple}'
    # On this bounded CPI range the next four thresholds remain above the first.
    bottom = 'EXACT(_xlfn.FORMULATEXT(Tax_Tables!E89),"=(C89+D89)*12")'
    return (bottom,*rates,_same('Tax_Tables!E89','0'),_same(lookback,selected_magi),f'EXACT(Trial_Healthcare!$Z$8,{filing})',
            f'GESTEP({threshold},{lookback})')


def _candidate(
    model: ModuleType, previous: route.Selection, policy: Year, *,
    sampled_prior: tuple[str, str], ira_checks: tuple[str, ...], explicit_ira_decision: bool = False,
) -> None:
    """Price exact carried obligations and settle the first proved brokerage request."""
    put = model.put
    prior_price, certified_zero = sampled_prior
    put(SHEET, 'B3', f'=IFERROR({certified_zero},FALSE())')
    zero = _ref('B3')
    current_rate = 'Market_Paths!$F$9'
    rate_check = f'AND(ISNUMBER({current_rate}),{current_rate}>-1)'
    schedule = policy.schedule('verified')
    joint = 'EXACT(Trial_Projection!$F$8,"MFJ")'
    single = 'EXACT(Trial_Projection!$F$8,"Single")'
    filing = f'OR({single},AND({joint},Trial_Projection!$D$8=65))'
    closing_ira = 'Trial_Projection!$BE$7'
    depleted = f'AND({zero},{_same(closing_ira,"0")})'
    positive = f'AND(NOT({zero}),ISNUMBER({closing_ira}),{closing_ira}>0)'
    balance = f'OR({depleted},{positive})'
    unchanged = ('AA', 'AC', 'AD')
    cut = 'Market_Paths!$AE$9'
    cut_check = f'AND(ISNUMBER({cut}),{cut}>=0)'
    cash_checks = ('E', 'J', 'AB')
    pre = (
        route.ACTIVE, 'Market_Paths!$J$3="OK"',
        f'AND(Trial_Inputs!$B$70>=4,Trial_Inputs!$B$70<={OREGON_SAMPLED_PERIODS})', previous.ready(),
        'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$7,"OK")=3', balance, 'Trial_Projection!$B$8=2029',
        'Trial_Projection!$C$8=65', filing,
        f'AND(_xlfn.ISFORMULA({schedule}),{schedule})',
        f'AND(_xlfn.ISFORMULA({current_rate}),{rate_check},{current_rate}<=0.05)',
        'Market_Paths!$A$9=2029',
        *(_same(f'Market_Paths!${column}$9','0') for column in unchanged), cut_check,
        *(_same(f'Trial_Projection!${cell}','0') for cell in
          ('BF$7','BG$7','BW$7','BY$7','I$8','J$8','L$8','N$8','O$8','P$8','T$8','AC$8','AF$8','AG$8')),
        *(_same(f'Trial_Cash_Flow!${key}$8','0') for key in cash_checks), *ira_checks,
    )
    put(SHEET,'B22',f'=IFERROR(AND({",".join(pre)}),FALSE())')
    put(SHEET,'B4',f'=IF(B22,{prior_price}*(1+{current_rate}),"")')
    spending = f'Inputs!$B$37*B4-{cut}'
    put(SHEET,'B5',f'=IF(B22,{spending},"")')
    base_medical = 'SUM(Inputs!$B$108,Inputs!$B$110,Inputs!$B$112,Inputs!$B$114)'
    base_medical += f'+IF({joint},SUM(Inputs!$B$109,Inputs!$B$111,Inputs!$B$113,Inputs!$B$115),0)'
    gross = f'MAX(({base_medical})*B4,{medical_floor("Market_Paths!$I$9")})'
    put(SHEET,'B6',f'=IF(B22,{gross},"")')
    put(SHEET,'B7','=IF(B22,Trial_Cash_Flow!$F$8,"")')
    put(SHEET,'B8','=IF(B22,Trial_Cash_Flow!$AR$8,"")')
    put(SHEET,'B9','=IF(B22,Trial_Cash_Flow!$H$8,"")')
    put(SHEET,'B10','=IF(B22,SUM(B7,B8,B5,B6),"")')
    spouse = (f'IF({joint},AND(Trial_Healthcare!$X$8=1,EXACT(Trial_Healthcare!$E$8,"Medicare")),'
              'Trial_Healthcare!$X$8=0)')
    medical = (
        'EXACT(Trial_Healthcare!$D$8,"Medicare")', 'Trial_Healthcare!$W$8=1', spouse,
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
    if explicit_ira_decision:
        # The positive IRA search owns this decision in the approved release template.
        pricing = (*pricing,'TRUE()')
    checks = f'AND({",".join((*medical, *pricing))})'
    problem = '"Check the 2029 Medicare prices, surcharge or cash boundary"'
    depletion = '"Confirm a supported IRA balance and both prior trial years"'
    put(SHEET,'B2',f'=IF({route.STATE},IFERROR(IF(B22,IF({checks},"Current",{problem}),{depletion}),{problem}),"")')
