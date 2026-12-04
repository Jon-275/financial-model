"""Certify the existing taxable-first age-65 trial solver with a remaining Oregon IRA."""

from decimal import Decimal
from types import ModuleType

from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from formula_sources import VALUE_COLUMN
from funding_search import BASE_COLUMNS, ROWS, detail_address
from oregon_candidate_worksheet import candidate_formulas
from oregon_combined_credit_quote import _FEDERAL_SLOPES, _regular_tax
from oregon_dated_settlement import DATED_SCHEDULE, Year
from oregon_ira_credit_worksheet import CREDIT_COLUMN, amount_formula
import oregon_shared_combined_route as route
from oregon_shared_probe_binding import _fixed, _same
from oregon_trial_medicare import (
    READY, SHEET, _DECISION_GAP, _FUNDING, _MATCH, _candidate, _ref,
)
from published_tax import SCALARS
from risk_engine.oregon_retirement_income_credit import _CREDIT_RATE


PRICED = _ref('B40')
_MAX_REVIEWED_IRA_DRAW = 50_000
_FIRST, _LAST = 2 + 2 * ROWS, 1 + 3 * ROWS
_FILING = 'Trial_Projection!$F$8'
_JOINT = f'EXACT({_FILING},"MFJ")'
_STANDARD = f'IF({_JOINT},{SCALARS[231][1]}+2*{SCALARS[233][1]},{SCALARS[232][1]}+{SCALARS[234][1]})*B24'


def _verify_schedule(model: ModuleType, policy: Year) -> None:
    """Prove continuous cash margins before the third chart or any AGI tier drop."""

    def figure(name: str) -> Decimal:
        """Use the exact decimal policy that the dated schedule verifies at runtime."""
        address = policy.schedule(name).split('!',1)[1].replace('$','')
        return Decimal(str(model.cells[DATED_SCHEDULE][address]))

    federal_rates = tuple(map(Decimal,_FEDERAL_SLOPES))
    profiles = ((21, 'D8', 'B', 236), (27, 'D9', 'C', 235))
    for first, exemption, tiers, federal_amt in profiles:
        for row in (first, first + 1):
            limit = figure(f'A{row}')
            prior = figure(f'B{row}')+(limit-figure(f'C{row}'))*figure(f'D{row}')
            if prior != figure(f'B{row+1}') or limit != figure(f'C{row+1}'):
                raise ValueError('The 2029 Oregon trial requires continuous tax across the first two chart joins.')
        state_rates = tuple(figure(f'D{row}') for row in range(first, first + 3))
        top_rate = sum(federal_rates)+max(state_rates)+Decimal(str(_CREDIT_RATE))
        if (any(rate < 0 for rate in (*state_rates,*federal_rates)) or top_rate >= 1
                or _MAX_REVIEWED_IRA_DRAW >= min(figure(f'A{first + 2}'), figure(exemption),
                                   *(figure(f'{tiers}{row}') for row in range(13,18)))
                or _MAX_REVIEWED_IRA_DRAW >= Decimal(str(SCALARS[federal_amt][1]))):
            raise ValueError('The 2029 Oregon trial requires bounded marginal rates below unproved tax thresholds.')
    # Federal ordinary tax and its capped subtraction are continuous in
    # this domain. A dollar of IRA can add at most top_rate to the combined
    # bill, even across the continuous retirement-credit phaseout.


def _funding_ref(key: str) -> str:
    """Read a selected funding output from the actual third-year candidate."""
    column = BASE_COLUMNS.get(key,key)
    return f'{_FUNDING}!{detail_address(f"{column}{_LAST}")}'


def _guard_funding(model: ModuleType) -> None:
    """Keep the existing dated solver and leave its shared fiscal source cache intact."""
    for cell,value in tuple(model.cells[_FUNDING].items()):
        column,row = coordinate_from_string(cell)
        if (_FIRST <= row <= _LAST and column_index_from_string(column) < VALUE_COLUMN-1
                and isinstance(value,str) and value.startswith('=')):
            model.put(_FUNDING,cell,f'=IF(OR(NOT({route.STATE}),{READY}),{value[1:]},"")')


def _quote(model: ModuleType, policy: Year, column: str, request: str) -> None:
    """Reprice a selected or immediately preceding legal request outside the solver."""

    def cell(row: int) -> str:
        """Read one field from this request's quote."""
        return f'{column}{row}'

    def put(row: int, expression: str) -> None:
        """Keep unpriced candidates blank."""
        model.put(SHEET,cell(row),f'=IFERROR(IF(ISNUMBER({cell(25)}),{expression},""),"")')

    model.put(SHEET,cell(25),f'=IFERROR(IF(AND({READY},ISNUMBER({request})),{request},""),"")')
    draw = cell(27)
    put(26,f'MIN({cell(25)},B9)')
    exhausted = _same(cell(25),'B9+B23')
    put(27,f'IF({exhausted},B23,MAX(0,{cell(25)}-{cell(26)}))')
    taxable = f'MAX(0,{draw}-{_STANDARD})'
    put(28,f'IF({_JOINT},{_regular_tax(taxable,"B24",6)},{_regular_tax(taxable,"B24",144)})')
    facts = {
        'federal_agi':draw,'oregon_agi':draw,'federal_income_tax':cell(28),'filing':_FILING,
        'primary_age':'65','spouse_age':f'IF({_JOINT},65,0)',
        'standard_deduction':cell(29),'eligible_federal_tax':cell(30),'federal_subtraction':cell(31),
        'taxable_income':cell(32),'gross_oregon_tax':cell(33),'exemption_credit':cell(34),
    }
    state = candidate_formulas(lambda key:facts.get(key,'0'),validate=False,schedule_ref=policy.schedule)
    for row,key in enumerate(('standard_deduction','eligible_federal_tax','federal_subtraction','taxable_income',
                              'gross_oregon_tax','exemption_credit','oregon_tax'),29):
        put(row,state[key])
    put(36,amount_formula(_FILING,'65',draw,draw,cell(35),'TRUE()'))
    put(37,f'SUM({cell(28)},{cell(35)})-{cell(36)}')
    put(38,f'{cell(25)}-B10-{cell(37)}')


def _search_proof(model: ModuleType, policy: Year) -> None:
    """Prove the selected request is first funded, or the exact best shortfall."""
    put = model.put
    put(SHEET,'B23',f'=IF({READY},Trial_Cash_Flow!$I$8,"")')
    put(SHEET,'B24',f'=IF({READY},B4/(1+Market_Paths!$F$7),"")')
    request = _funding_ref('A')
    _quote(model,policy,'C',request)
    # A reachable fractional request is either the exact brokerage boundary
    # or the cap. Its predecessor is the greatest earlier cent or brokerage.
    cent = 'ROUND(C25*100,0)/100'
    earlier = f'IF({_fixed("C25",2)},MAX(0,{cent}-0.01),IF(ABS(C25-{cent})>{_DECISION_GAP},INT(C25*100)/100,""))'
    put(SHEET,'B28',f'=IFERROR(IF(AND({READY},ISNUMBER(C25)),{earlier},""),"")')
    prior = 'IF(ISNUMBER(B28),MAX(B28,IF(B9<C25,B9,0)),"")'
    _quote(model,policy,'D',prior)
    cap = _same('C25','B9+B23')
    approved = f'OR({_fixed("C25",2)},{_same("C25","B9")},{cap})'
    predecessor = 'AND(ISNUMBER(D27),D27>=0,D27<=C27)'
    priced_margin = f'AND(C38>{_DECISION_GAP},ISNUMBER(D38),D38<-{_DECISION_GAP})'
    # A brokerage-only pair with no current tax has no tax approximation.
    # Compare each actual request against the same billed cash, beyond roundoff.
    roundoff = route._CASH_TOLERANCE
    direct_cash = (f'AND(COUNT(C25,D25,B10,C27,D27,C37,D37)=7,C27=0,D27=0,C37=0,D37=0,'
                   f'C25-B10>{roundoff},B10-D25>{roundoff})')
    funded = f'AND({predecessor},OR({priced_margin},{direct_cash}))'
    short = f'AND(C38<-{_DECISION_GAP},{cap})'
    amounts = {'V':'C26','W':'C27','AK':'C27','AT':'(C35-C36)','AV':'C37','FundingMargin':'C38','PremiumCredit':'0'}
    matches = tuple(_MATCH(_funding_ref(key),amount) for key,amount in amounts.items())
    status = f'EXACT({_funding_ref("FundingStatus")},IF(C38>0,"Funded","Unfunded"))'
    credit = _MATCH(_funding_ref(CREDIT_COLUMN),'C36')
    amt = f'IF({_JOINT},{SCALARS[235][1]},{SCALARS[236][1]})*B24'
    # Only IRA cash within the reviewed tax range enters the proof. A shortfall
    # must quote full liquidation, so it still requires the entire IRA in range.
    draw_in_range = f'AND(ISNUMBER(C27),C27>=0,C27<={_MAX_REVIEWED_IRA_DRAW},C27<{amt})'
    checks = (READY,_MATCH('Trial_Projection!$AL$8',_STANDARD),draw_in_range,
              'ISNUMBER(C25)','C25>=0','C25<=B9+B23',approved,f'OR({funded},{short})',status,credit,*matches)
    put(SHEET,'B40',f'=IFERROR(AND({",".join(checks)}),FALSE())')


def _settlement(model: ModuleType) -> None:
    """Publish the matching common payments and the after-withdrawal return."""
    cash, projection = 'Trial_Cash_Flow!', 'Trial_Projection!'
    for cell in ('V8','W8','Y8','AA8','AK8','AS8','AT8','AV8'):
        old = model.cells['Trial_Projection'][cell][1:]
        model.put('Trial_Projection',cell,f'=IF(OR(NOT({route.STATE}),{PRICED}),{old},"")')
    old = model.cells['Trial_Cash_Flow']['AM8'][1:]
    model.put('Trial_Cash_Flow','AM8',f'=IF({route.STATE},IF({PRICED},{old},"Review"),{old})')
    model.put('Trial_Cash_Flow','AX8',f'=IF(AND({route.STATE},{PRICED}),{_funding_ref(CREDIT_COLUMN)},"")','cents')
    expressions = {
        11:'C26',12:'IF(C38>0,"Funded","Unfunded")',13:'MIN(C25,B7+C37)',
        14:'MIN(C25-B13,SUM(B8,B5,B6))',15:'B7+C37-B13',16:'SUM(B8,B5,B6)-B14',
        17:'B9-C26+C25-B13-B14',27:'(B23-C27)*(1+Market_Paths!$AB$9)',
    }
    for row,expression in expressions.items():
        model.put(SHEET,f'B{row}',f'=IF({PRICED},{expression},"")')
    amounts = {
        projection+'V8':'C26',projection+'W8':'C27',projection+'AV8':'C37',projection+'AT8':'(C35-C36)',
        projection+'BC8':'B17',projection+'BD8':'B17',projection+'BE8':'B27',
        cash+'N8':'B13',cash+'P8':'B14',cash+'O8':'B15',cash+'Q8':'B16',cash+'AX8':'C36',cash+'AC8':'0',
    }
    exact_zero = f'IF({_same("C27","B23")},{_same(projection+"BE8","0")},TRUE())'
    checks = ','.join(_MATCH(cell,amount) for cell,amount in amounts.items())
    model.put(SHEET,'B20',f'=IFERROR(IF({PRICED},AND({cash}AM8="OK",EXACT({cash}L8,B12),{exact_zero},{checks}),FALSE()),FALSE())')
    problem = '"Review the complete 2029 funding and cash proof"'
    model.put(SHEET,'B21',f'=IF({route.STATE},IF(B20,"Current",IF({READY},{problem},B2)),"")')


def _label_preview(model: ModuleType) -> None:
    """Give the settled cash and the two candidate quotes separate labels."""
    cash = {
        3: 'Prior IRA exhausted', 4: 'Cumulative price factor', 5: 'Living costs', 6: 'Medicare costs',
        7: 'Unpaid taxes carried in', 8: 'Unpaid bills carried in', 9: 'Opening brokerage balance',
        10: 'Due before current tax', 11: 'Brokerage withdrawal', 12: 'Funding status', 13: 'Taxes paid',
        14: 'Bills paid', 15: 'Unpaid taxes', 16: 'Unpaid bills', 17: 'Closing brokerage and cost basis',
        20: 'Settlement verified', 21: 'Settlement status', 22: 'Policy and cash inputs verified',
        23: 'Opening IRA balance', 24: 'Federal price factor', 27: 'Closing IRA balance',
        28: 'Prior cent candidate', 40: 'Withdrawal verified',
    }
    quotes = (
        'Total withdrawal', 'Brokerage withdrawal', 'IRA withdrawal', 'Federal tax',
        'Oregon standard deduction', 'Eligible federal tax', 'Federal tax subtraction',
        'Oregon taxable income', 'Oregon tax before credits', 'Oregon exemption credit',
        'Oregon tax after exemption', 'Oregon retirement-income credit', 'Tax due after credits', 'Cash after taxes and bills',
    )
    for row, label in cash.items():
        model.put(SHEET, f'A{row}', label, 'label')
    for row, label in enumerate(quotes, 25):
        model.put(SHEET, f'E{row}', label, 'label')
    model.put(SHEET, 'E24', 'Quote field', 'header')


def configure(
    model: ModuleType, previous: route.Selection, policy: Year, *,
    return_check: str, sampled_prior: tuple[str, str],
    explicit_ira_decision: bool = False, preview_labels: bool = True,
) -> None:
    """Attach the live 2029 candidate to the same verified two-year trial."""
    _verify_schedule(model,policy)
    model.MODULES.append(SHEET)
    model.put(SHEET,'A1','Oregon Medicare trial with IRA withdrawals','report_title')
    caption = ('2029 forecast from 2027–28 results.' if preview_labels else
               '2029 forecast. Uses the selected 2027 return and 2028 closing cash.')
    model.put(SHEET,'A2',caption,'report_caption')
    model.put(SHEET,'C24','Selected request','header')
    model.put(SHEET,'D24','Preceding request','header')
    if preview_labels:
        _label_preview(model)
    ira = 'Trial_Cash_Flow!$I$8'
    owner = 'Trial_Inputs!$B$97'
    owner_check = f'OR({_same(owner,"1")},AND({_JOINT},{_same(owner,"2")}))'
    checks = (route.MEDICARE_ENABLED,_same(ira,'Trial_Projection!$BE$7'),
              _same('Trial_Inputs!$B$48','1'),owner_check,return_check)
    _candidate(model,previous,policy,ira_checks=checks,sampled_prior=sampled_prior,
               explicit_ira_decision=explicit_ira_decision)
    _guard_funding(model)
    _search_proof(model,policy)
    _settlement(model)
