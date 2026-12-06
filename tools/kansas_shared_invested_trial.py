"""Bind the shared Kansas inspection to its selected price path and tax facts."""

from dataclasses import replace
from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

import kansas_annual_preview as annual
import kansas_dated_savings_workbook
import kansas_variable_cpi
from kansas_market_receipt import CPI_MODE
from native_capture import SIGNATURE
from native_risk import _rename
from state_catalog import KANSAS_BASIS_ROW, KANSAS_CANONICAL_ROWS
from tax_policy import KansasWorksheetInputs


_ACTIVE = 'EXACT(Inputs!$B$136,"KS")'
_PATH_CHECK = 'CN'
_OPEN_CHECK = 'CO'
_PATH_INPUTS = frozenset(('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'N', 'CG', 'CH'))


def configure_selector(model: ModuleType, inspection: str, standard_codes: str, *,
                       with_standard_stresses: bool = False) -> None:
    """Admit the scoped Kansas selector before allowing its annual model to run."""
    model.put('Trial_Inputs', f'A{KANSAS_BASIS_ROW}', f'=Inputs!A{KANSAS_BASIS_ROW}', 'label')
    model.put('Trial_Inputs', f'B{KANSAS_BASIS_ROW}', f'=Inputs!B{KANSAS_BASIS_ROW}', 'input_active')
    fields = (25, 44, 51, 127, KANSAS_CANONICAL_ROWS[1])
    numeric = ','.join(f'Trial_Inputs!$B${row}' for row in fields)
    matched = ','.join(f'Trial_Inputs!$B${row}=Inputs!$B${row}' for row in fields)
    basis, residence = KANSAS_BASIS_ROW, KANSAS_CANONICAL_ROWS[0]
    source_claim, trial_claim = 'Inputs!$B$45', 'Trial_Inputs!$B$45'
    trial_wage = 'Trial_Inputs!$B$13'
    wage_matches = (f'IF(Inputs!$B$8+1>=Inputs!$B$10,TRUE(),AND(ISNUMBER({trial_wage}),'
                    f'_xlfn.ISFORMULA({trial_wage}),{trial_wage}=Inputs!$B$13))')
    facts = (
        f'AND(EXACT(Trial_Inputs!$B$136,"KS"),EXACT(Trial_Inputs!$B${basis},"Yes"),'
        f'_xlfn.ISFORMULA(Trial_Inputs!$B${basis}),EXACT(Trial_Inputs!$B${residence},"Yes"),'
        f'COUNT({numeric})={len(fields)},{matched},_xlfn.ISFORMULA(Trial_Inputs!$B$44),'
        f'IF(Inputs!$B$44=0,TRUE(),AND(ISNUMBER({trial_claim}),_xlfn.ISFORMULA({trial_claim}),'
        f'{trial_claim}={source_claim})))'
    )
    selection = (f'AND(ISNUMBER(B3),B3=INT(B3),{standard_codes})' if with_standard_stresses
                 else f'AND(ISNUMBER(B3),B3=INT(B3),B3>=0,B3<=2000,{standard_codes})')
    selector_message = '"Choose a listed Kansas trial"' if with_standard_stresses else '"Choose a seeded Kansas pair"'
    checks = (
        ('EXACT(Inputs!B129,"OK")', 'Inputs!B129'),
        (selection, selector_message),
        (CPI_MODE, '"Choose fixed or variable inflation"'),
        (facts, '"Check Kansas basis, benefit and claim age"'),
        (wage_matches, '"Check Kansas trial wage growth"'),
        (annual.horizon_age_check('$F$3'), '"Check ages and survivor settings for this Kansas trial"'),
    )
    formula = inspection[1:]
    for condition, reason in reversed(checks):
        formula = f'IF({condition},{formula},{reason})'
    inherited = model.cells['Market_Paths']['AL4'][1:]
    model.put('Market_Paths', 'AL4', f'=IF({_ACTIVE},IFERROR({formula},"Check Kansas trial inputs"),{inherited})',
              'report_caption')


def _path_check(row: int) -> str:
    """Check the market year and the benefit price floor before the funding search."""
    market_row = row + 1
    year, cpi, price, invested, claim_price = (f'Market_Paths!${column}${market_row}' for column in ('A', 'F', 'G', 'AA', 'AG'))
    age, benefit, index = (f'{column}{row}' for column in ('C', 'N', 'CG'))
    claim_age = 'Trial_Inputs!$B$45'
    annual_amount = 'Trial_Inputs!$B$44'
    previous = f'G{row-1}'
    compounded = f'{previous}*(1+{cpi})'
    eligible_index = f'IF({age}<={claim_age},{price},MAX(CG{row-1},{price}))'
    expected_benefit = f'IF({age}>={claim_age},{annual_amount}*{index},0)'
    financial = (f'AND(COUNT({year},{cpi},{price},{invested},{previous})=5,{year}=B{row},'
                 f'{age}=Inputs!$B$8+{row-5},{cpi}>-1,{price}>0,{previous}>0,GESTEP(-1,{invested})=0,'
                 f'G{row}={price},ABS({price}-{compounded})<=0.000000000001*MAX({price},{compounded}))')
    benefit_check = (
        f'AND(ISNUMBER({benefit}),_xlfn.ISFORMULA({benefit}),'
        f'IF({annual_amount}=0,{benefit}=0,AND(ISNUMBER({index}),_xlfn.ISFORMULA({index}),'
        f'ISNUMBER({claim_price}),{index}={claim_price},'
        f'IF({age}>{claim_age},ISNUMBER(CG{row-1}),TRUE()),'
        f'ABS({index}-{eligible_index})<=0.000000000001*MAX({index},{eligible_index}),'
        f'ABS({benefit}-{expected_benefit})<=0.000000000001*MAX(1,{benefit},{expected_benefit}))))'
    )
    return f'=IF({_ACTIVE},IF({row}-4<=Trial_Inputs!$B$70,IFERROR(AND({financial},{benefit_check}),FALSE()),""),"")'


def _open_check(row: int, facts: KansasWorksheetInputs) -> str:
    """Validate the current source path and prior settlement before any cash calculation."""
    previous_index = f'Projection!$H${row-1}'
    current_index = f'Projection!$H${row}'
    expected = f'{previous_index}*(1+Inputs!$B$14)'
    fixed = f'ABS({current_index}-{expected})<=0.000000000001*MAX({current_index},{expected})'
    index = kansas_variable_cpi.index_proof(row, fixed)
    checks = (f'AND({index},{facts.matching_capital_basis},{facts.supported_items})')
    active = f'AND({_ACTIVE},{row}-4<=Trial_Inputs!$B$70)'
    return _rename(f'=IF({active},IF({_PATH_CHECK}{row}=TRUE(),IFERROR({checks},FALSE()),FALSE()),"")')


def _guarded(model: ModuleType, sheet: str, address: str, year_row: int, *, ready: str | None = None) -> None:
    """Skip calculations for an unverified Kansas year at their entry point."""
    formula = model.cells[sheet][address][1:]
    ready = ready or _ready(year_row)
    withheld = '""'
    if sheet == 'Trial_Cash_Flow' and address == f'AM{year_row}':
        withheld = f'IF({year_row}-4<=Trial_Inputs!$B$70,"Review","")'
    model.put(sheet, address, f'=IF({ready},{formula},{withheld})')


def _ready(row: int) -> str:
    """Leave every other state's settlement open."""
    return f'IF({_ACTIVE},Trial_Projection!${_OPEN_CHECK}${row}=TRUE(),TRUE())'


def configure_years(model: ModuleType, years: dict[int, KansasWorksheetInputs],
                    candidates: dict[int, list[str]], *, dated_savings: bool = False) -> None:
    """Require the selected path and opening facts before cash and funding run."""
    model.put('Trial_Projection', f'{_PATH_CHECK}4', 'Kansas invested path check', 'header')
    model.put('Trial_Projection', f'{_OPEN_CHECK}4', 'Kansas opening settlement check', 'header')
    model.put('Trial_Funding_Calc', 'DE1', 'Year open for settlement', 'header')
    for row, facts in years.items():
        if dated_savings and row == annual.FIRST_CASH_ROW:
            savings = kansas_dated_savings_workbook
            ready = f'IF({savings.applies()},{savings.TRIAL_READY},TRUE())'
            facts = replace(facts, supported_items=f'AND({facts.supported_items},{ready})')
        address = f'{_PATH_CHECK}{row}'
        model.put('Trial_Projection', address, _path_check(row), 'note')
        model.put('Trial_Projection', f'{_OPEN_CHECK}{row}', _open_check(row, facts), 'note')
        opened = f'Trial_Projection!${_OPEN_CHECK}${row}'
        verified = replace(facts, matching_capital_basis=opened, supported_items=opened)
        funding = kansas_variable_cpi.funding_check_address(row, shared=True)
        model.put('Trial_Funding_Calc', funding, kansas_variable_cpi.trial_scope(row, verified, shared=True), 'note')
        funding_row = coordinate_from_string(funding)[1]
        local_gate = f'DE{funding_row}'
        if local_gate in model.cells['Trial_Funding_Calc']:
            raise ValueError(f'Kansas trial funding gate conflicts with {local_gate}.')
        model.put('Trial_Funding_Calc', local_gate, '=' + _ready(row), 'note')
        for column in ('V', 'W', 'AE', 'AH', 'AI', 'AK', 'AS', 'AT', 'AV'):
            cell = f'{column}{row}'
            previous = model.cells['Trial_Projection'][cell][1:]
            ready = kansas_variable_cpi.fiscal_ready(row, shared=True)
            model.put('Trial_Projection', cell, f'=IF(IF({_ACTIVE},{ready},TRUE()),{previous},"")')
        for cell in candidates[row]:
            _guarded(model, 'Trial_Funding_Calc', cell, row, ready=f'$DE${funding_row}')
        for column in ('AE', 'AF', 'AH'):
            _guarded(model, 'Market_Paths', f'{column}{row+1}', row)

    for sheet in ('Trial_Projection', 'Trial_Cash_Flow', 'Trial_Checks', 'Trial_Roth_Access', 'Trial_Healthcare'):
        for address, formula in tuple(model.cells[sheet].items()):
            column, row = coordinate_from_string(address)
            if (row in years and isinstance(formula, str) and formula.startswith('=')
                    and not (sheet == 'Trial_Projection' and column in _PATH_INPUTS | {_PATH_CHECK, _OPEN_CHECK})):
                _guarded(model, sheet, address, row)


def configure_display(model: ModuleType, *, with_standard_stresses: bool = False, native: bool = False) -> None:
    """Withhold the captured balance and shortfall until the selected path verifies."""
    sheet = 'Risk_Trials'
    cells = model.cells[sheet]
    if not native:
        previous_status = cells['B7'][1:]
        prompt = 'Choose a listed Kansas trial' if with_standard_stresses else 'Choose a seeded Kansas pair'
        status = (f'IF(B3=0,"{prompt}",IF(C7=1,"OK",IF(Market_Paths!J3<>"OK",'
                  'Market_Paths!J3,"Check the trial return, benefit, basis or loss carry")))')
        model.put(sheet, 'B7', f'=IF({_ACTIVE},{status},{previous_status})', 'report_caption')
    fixed = ('A', 'B', 'C', SIGNATURE) if native else ('A', 'B', 'C')
    for address, value in tuple(cells.items()):
        col, row = coordinate_from_string(address)
        if row == 7 and col not in fixed and isinstance(value, str) and value.startswith('='):
            model.put(sheet, address, f'=IF(IF({_ACTIVE},$C$7=1,TRUE()),{value[1:]},"")')
