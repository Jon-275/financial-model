"""Author macro-free Missouri 2027 withdrawal diagnostics using workbook formulas."""

import argparse
from collections.abc import Mapping
from decimal import Decimal
from itertools import accumulate
from pathlib import Path

from author_model import author
from published_tax import FEDERAL, FEDERAL_STANDARD_DEDUCTIONS_2027, SCALARS
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import _ORDINARY_RATE_STEPS
from risk_engine.missouri_tax import (
    _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_COMBINED_LIMIT,
    _PRIVATE_PENSION_SINGLE_LIMIT,
)


CASE = 'Missouri 2027'
CALC = 'MO Calculation'
SEARCH = 'MO Draw Search'
_LIMIT = 75_000
_AUTO_LIMIT = 2_500
_FIRST_CANDIDATE_ROW = 9
_FINE = 100_000_000_000
_PER_MILL = _FINE // 1_000
_PER_CENT = _FINE // 100
_DEFAULT_INPUTS = {
    'B4': 2027, 'B5': 'Single', 'B6': 1, 'B7': 1,
    'B10': 61, 'C10': 0, 'B11': 16_602, 'C11': 0, 'B12': 10_000, 'C12': 0,
    'B13': 0, 'C13': 0, 'B14': 0, 'C14': 0,
    'B16': .10, 'B17': .004, 'B18': .001, 'B19': .003, 'B20': 16_601.70,
}
_LINKED_OPENING = {
    'B4': 'B37', 'B10': 'B38', 'C10': 'C38', 'B12': 'B39/100', 'C12': 'C39/100',
    'B17': f'B34/{_FINE}', 'B18': f'B35/{_FINE}', 'B19': f'C35/{_FINE}',
}
_INDEXED_FEDERAL = ('B42', 'C42', 'B43', 'C43', *(f'{col}{row}' for row in range(47, 54) for col in 'AB'))


def _case_cells(
    brackets: MissouriBracketForecast, inputs: Mapping[str, object], *, automatic: bool = False,
    calculation_sheet: str = CALC, search_sheet: str = SEARCH,
) -> dict[str, object]:
    """Prepare the entry and closing view. A failed guard withholds every numeric result."""
    cells: dict[str, object] = {
        'A1': 'Missouri proposed withdrawal',
        'A2': 'Development worksheet for 2027. Enter an owner draw to check cash and the next opening.',
        'A3': 'Enter the required inputs above Input check. The results appear below it.',
        'A4': 'Cash year', 'A5': 'Household filing profile', 'A6': 'Confirm the supported case (1)',
        'A7': 'First draw owner (1 or 2)', 'A8': 'Forecast basis',
        'B8': f'2026 Missouri rates. October 2025 CPI-U assumption {brackets.assumed_october_2025_cpi}.',
        'A9': 'Owner facts', 'B9': 'Owner 1', 'C9': 'Owner 2',
        'A10': 'Age at prior year end', 'A11': 'Ordinary income received before tax',
        'A12': 'Opening private retirement balance', 'A13': 'Penalty-free accessible balance',
        'A14': 'Proposed draw', 'A16': 'Federal payroll tax due', 'A17': 'Opening cash', 'A18': 'Prior unpaid tax',
        'A19': 'Prior unpaid bills', 'A20': 'Current bills',
        'D6': 'Confirm full-year Missouri residence, standard deduction and ordinary income only.',
        'D10': 'Current year ages must be 60 to 64. Use zeros for owner 2 in Single.',
        'D14': 'The first owner uses all accessible cash before the second owner draws.',
        'D16': 'Enter payroll separately. Opening cash, prior obligations and payroll allow three decimals.',
        'D20': 'Use whole cents elsewhere. Available cash, combined tax and combined bills each cap at $75,000.',
        'A22': 'Input check',
        'B22': f'=IF(\'{calculation_sheet}\'!B2<>"Ready",\'{calculation_sheet}\'!B2,IF(\'{calculation_sheet}\'!B28>{_LIMIT * _FINE},'
               '"Use no more than $75,000 in combined taxes due","Ready"))',
    }
    cells.update(inputs)
    if automatic:
        search = f"'{search_sheet}'!"
        cells.update({
            'A1': 'Missouri automatic withdrawal',
            'A2': 'Development worksheet for 2027. Choose an owner order and review the selected draw.',
            'A14': 'Selected draw',
            'D14': 'The search examines every cent up to $25 of combined accessible balances.',
            'D20': 'Use whole cents. Available cash and all obligations must each stay at or below $75,000.',
            'B14': f'=IF({search}B3="Ready",{search}D4/100,"")',
            'C14': f'=IF({search}B3="Ready",{search}E4/100,"")',
            'B22': f'=IF({search}B3<>"Ready",{search}B3,IF(AND(_xlfn.ISFORMULA(B14),_xlfn.ISFORMULA(C14),'
                   f'B14={search}D4/100,C14={search}E4/100),"Ready","Restore the selected draw formulas"))',
            'A39': 'Draw selection',
            'B39': f'=IF(B22="Ready",{search}B7,"")',
        })
    outputs = {
        23: ('Cash direction', 'B36'), 24: ('Federal income tax', 'B13/10000'),
        25: ('Missouri income tax', f'SUM(\'{calculation_sheet}\'!B25:C25)/{_FINE}'),
        26: ('Current tax including payroll', 'B26/' + str(_FINE)),
        27: ('Prior tax paid', 'B30/' + str(_FINE)), 28: ('Current tax paid', 'B31/' + str(_FINE)),
        29: ('Prior bills paid', 'B32/' + str(_FINE)), 30: ('Current bills paid', 'B33/' + str(_FINE)),
        31: ('Next opening year', 'B37'), 32: ('Age at next opening', 'B38'),
        33: ('Private balance at next opening', 'B39/100'), 34: ('Cash at next opening', 'B34/' + str(_FINE)),
        35: ('Unpaid tax at next opening', 'B35/' + str(_FINE)), 36: ('Unpaid bills at next opening', 'C35/' + str(_FINE)),
        37: ('Missouri taxable income by owner', 'B22/100000000'),
        38: ('Missouri income tax by owner', 'B25/' + str(_FINE)),
    }
    for index, (label, expression) in outputs.items():
        cells[f'A{index}'] = label
        formula = expression if index == 25 else f"'{calculation_sheet}'!{expression}"
        cells[f'B{index}'] = f'=IF(B22="Ready",{formula},"")'
    for index, expression in {32: 'C38', 33: 'C39/100', 37: 'C22/100000000', 38: f'C25/{_FINE}'}.items():
        cells[f'C{index}'] = f'=IF(AND(B22="Ready",B5="Joint"),\'{calculation_sheet}\'!{expression},"")'
    cells['D31'] = 'The next opening carries balances and liabilities. It has no tax calculation.'
    return cells


def _input_check(
    *, automatic: bool = False, case_sheet: str = CASE, opening_sheet: str | None = None, age65_review: bool = False,
    followup_year: int | None = None,
) -> str:
    """Check entries, dated carry links and conservative integer limits before pricing."""
    case = f"'{case_sheet}'!"
    ref = {address: f'{case}{address}' for address in _DEFAULT_INPUTS if not automatic or address not in ('B14', 'C14')}
    checks = [f'ISNUMBER({value})' for key, value in ref.items() if key != 'B5']
    linked = set(_LINKED_OPENING) | {'B5'} if opening_sheet else set()
    if opening_sheet and age65_review:
        linked.add('B20')
    if followup_year is not None:
        linked.update(('B13', 'C13'))
    highest_age = 64 if opening_sheet and age65_review else 63
    if followup_year is not None:
        highest_age = 65 + (followup_year - 2029)
    checks += [f'NOT(_xlfn.ISFORMULA({value}))' for cell, value in ref.items() if cell not in linked]
    year = followup_year if followup_year is not None else 2028 if opening_sheet else 2027
    if opening_sheet:
        checks += [f'_xlfn.ISFORMULA({ref[cell]})' for cell in sorted(linked)]
        checks += [f'AND(ISNUMBER({case}B15),NOT(_xlfn.ISFORMULA({case}B15)),{case}B15>=1,{case}B15<=1.1,'
                   f'{case}B15=ROUND({case}B15,3))']
    literals = ','.join(checks)
    absent_spouse = ','.join(f'{ref[f"C{row}"]}=0' for row in range(10, 14 if automatic else 15))
    household = (
        f'OR(AND(EXACT({ref["B5"]},"Single"),{ref["B7"]}=1,{absent_spouse}),'
        f'AND(EXACT({ref["B5"]},"Joint"),OR({ref["B7"]}=1,{ref["B7"]}=2),'
        f'{ref["C10"]}>=59,{ref["C10"]}<={highest_age},{ref["C10"]}=INT({ref["C10"]})))'
    )
    amounts = [cell for cell in ref if cell[1:] in ('11', '12', '13', '14', '16', '17', '18', '19', '20')]
    amount_check = []
    for cell in amounts:
        places = 6 if cell == 'B16' and age65_review else 3 if cell in ('B16', 'B17', 'B18', 'B19') else 2
        limit = 1_000_000 if cell in ('B12', 'C12') else 200_000
        value = ref[cell]
        rounding = f',{value}=ROUND({value},{places})' if not (opening_sheet and cell in ('B17', 'B18', 'B19')) else ''
        amount_check.append(f'AND({value}>=0,{value}<={limit}{rounding})')
    access = [f'{ref[f"{col}13"]}<={ref[f"{col}12"]}' for col in 'BC']
    if not automatic:
        access += [
            *(f'{ref[f"{col}14"]}<={ref[f"{col}13"]}' for col in 'BC'),
            f'IF({ref["B7"]}=1,OR({ref["C14"]}=0,{ref["B14"]}={ref["B13"]}),'
            f'OR({ref["B14"]}=0,{ref["C14"]}={ref["C13"]}))',
        ]
    draw_row = 13 if automatic else 14
    money = [f'ROUND(SUM({case}B11:C11,{case}B13:C13)*100,0)<=20000000', f'{ref["B16"]}<=SUM({case}B11:C11)']
    if opening_sheet:
        opening = f"'{opening_sheet}'!"
        cash_row = draw_row if age65_review else 14
        money += [
            f'{opening}B34+ROUND(SUM({case}B11:C11,{case}B{cash_row}:C{cash_row})*100,0)*{_PER_CENT}<={_LIMIT * _FINE}',
            f'{opening}B35+{opening}C35+ROUND({case}B20*100,0)*{_PER_CENT}<={_LIMIT * _FINE}',
        ]
    else:
        money += [f'ROUND(SUM({case}B17,{case}B11:C11,{case}B{draw_row}:C{draw_row})*1000,0)<={_LIMIT * 1000}',
                  f'ROUND(SUM({case}B18:B20)*1000,0)<={_LIMIT * 1000}']
    entry_message = 'Review the prepared entries and opening links' if age65_review else 'Enter literal data in every input'
    return (
        f'=IFERROR(IF(NOT(AND({literals})),"{entry_message}",'
        f'IF(NOT(AND({ref["B4"]}={year},{ref["B6"]}=1,{household},{ref["B10"]}>=59,{ref["B10"]}<={highest_age},'
        f'{ref["B10"]}=INT({ref["B10"]}))),"Check year, confirmed scope and owner ages",'
        f'IF(NOT(AND({",".join(amount_check + access)})),"Check amounts, access and draw order",'
        f'IF(AND({",".join(money)}),"Ready","Amounts exceed this worksheet scope")))),'
        '"Check the required inputs")'
    )


def _federal_slice(filing: str, taxable: str, row: int, basis: str = '') -> str:
    """Price one part of the progressive federal chart against the sourced floors."""
    upper = f'MIN({taxable},IF({filing}, {basis}$A${row + 1},{basis}$B${row + 1}))' if row < 53 else taxable
    return f'MAX(0,{upper}-IF({filing},{basis}$A${row},{basis}$B${row}))*{basis}$C${row}'


def _deduction_tier(agi: str, basis: str = '') -> str:
    """Select the applicable Missouri deduction rate with inclusive AGI limits."""
    return f'INDEX({basis}$B$57:$B$61,COUNTIF({basis}$A$57:$A$60,"<"&{agi})+1)'


def _primary_share(filing: str, primary_agi: str, combined_agi: str) -> str:
    """Round the positive primary share to a whole percent with half ties up."""
    return f'IF({filing},IF({combined_agi}>0,QUOTIENT(200*{primary_agi}+{combined_agi},2*{combined_agi}),0),100)'


def _state_bracket(taxable: str, basis: str = '') -> str:
    """Select an owner's band using the quote's inclusive bracket ceiling."""
    return f'COUNTIF({basis}$D$47:$D$53,"<"&{taxable})+1'


def _state_tax(taxable: str, bracket: str, basis: str = '') -> str:
    """Use the rounded chart base plus the marginal tax for an owner's band."""
    return (f'INDEX({basis}$F$47:$F$54,{bracket})+({taxable}-INDEX({basis}$E$47:$E$54,{bracket}))'
            f'*INDEX({basis}$G$47:$G$54,{bracket})')


def _calculation_cells(
    brackets: MissouriBracketForecast, *, automatic: bool = False,
    case_sheet: str = CASE, opening_sheet: str | None = None, search_sheet: str = SEARCH, age65_review: bool = False,
    followup_year: int | None = None,
) -> dict[str, object]:
    """Build integer tax and payment formulas under sourced input bounds."""
    case = f"'{case_sheet}'!"
    active = f"'{search_sheet}'!B3" if automatic else 'B2'
    filing = f'{case}B5="Joint"'
    payroll_units = 1_000_000 if age65_review else 1000
    cells: dict[str, object] = {
        'A1': '2027 tax and cash calculation',
        'A2': 'Entry guard', 'B2': _input_check(automatic=automatic, case_sheet=case_sheet, opening_sheet=opening_sheet,
                                               age65_review=age65_review, followup_year=followup_year),
        'A3': 'Money labels show the precision used internally. Final cash uses units of $0.00000000001.',
        'A5': 'Ordinary income and draw (cents)',
        'A6': 'Opening private balance (cents)', 'A7': 'Proposed owner draw (cents)',
        'A8': 'Household adjusted gross income (cents)', 'B8': '=SUM(B5:C5)',
        'A9': 'Federal standard deduction (cents)', 'B9': f'=IF({case}B5="Joint",B42,C42)',
        'A10': 'Federal taxable ordinary amount (cents)', 'B10': '=MAX(0,B8-B9)',
        'A11': 'Federal ordinary tax ($0.0001)', 'B11': '=SUM(H47:H53)',
        'A12': 'Federal tentative AMT ($0.0001)', 'B12': f'=MAX(0,B8-IF({case}B5="Joint",B43,C43))*26',
        'A13': 'Federal income tax ($0.0001)', 'B13': '=MAX(B11,B12)',
        'A14': 'Federal tax deduction rate (whole percent)',
        'B14': '=' + _deduction_tier('B8'),
        'A15': 'Federal tax deduction ($0.000001)',
        'B15': f'=MIN(IF({case}B5="Joint",10000,5000)*1000000,B13*B14)',
        'A16': 'Private pension phaseout starts (cents)', 'B16': f'=IF({case}B5="Joint",B44,C44)',
        'A17': 'Private retirement subtraction (cents)',
        'B17': '=MAX(0,MIN(B45,B7)+MIN(B45,C7)-MAX(0,B8-B16))',
        'A18': 'Household Missouri taxable amount ($0.000001)',
        'B18': '=MAX(0,(B8-B9-B17)*10000-B15)',
        'A19': 'Taxable percentage by owner (whole percent)',
        'B19': '=' + _primary_share(filing, 'B5', 'B8'), 'C19': '=100-B19',
        'A22': 'Missouri taxable amount by owner ($0.00000001)', 'B22': '=B18*B19', 'C22': '=B18*C19',
        'A23': 'Missouri bracket table row by owner',
        'A25': 'Missouri tax by owner (fine units)',
        'A26': 'Current tax including payroll (fine units)',
        'B26': f'=B13*10000000+SUM(B25:C25)+IF({active}="Ready",ROUND({case}B16*{payroll_units},0),0)'
               f'*{_FINE // payroll_units}',
        'A27': 'Available cash (fine units)',
        'B27': f'=(B8*10+IF({active}="Ready",ROUND({case}B17*1000,0),0))*{_PER_MILL}',
        'A28': 'Prior and current tax due (fine units)', 'B28': f'=B26+B29*{_PER_MILL}',
        'A29': 'Prior tax due (mills)', 'B29': f'=IF({active}="Ready",ROUND({case}B18*1000,0),0)',
        'A30': 'Prior tax paid (fine units)', 'B30': f'=IF(B28<={_LIMIT * _FINE},MIN(B27,B29*{_PER_MILL}),0)',
        'A31': 'Current tax paid (fine units)', 'B31': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30,B26),0)',
        'A32': 'Prior bills paid (fine units)',
        'C32': f'=IF({active}="Ready",ROUND({case}B19*1000,0),0)*{_PER_MILL}',
        'B32': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30-B31,C32),0)',
        'A33': 'Current bills paid (fine units)',
        'C33': f'=IF({active}="Ready",ROUND({case}B20*100,0),0)*{_PER_CENT}',
        'B33': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30-B31-B32,C33),0)',
        'A34': 'Cash at next opening (fine units)', 'B34': f'=IF(B28<={_LIMIT * _FINE},B27-SUM(B30:B33),0)',
        'A35': 'Tax and bills payable at next opening (fine units)',
        'B35': f'=IF(B28<={_LIMIT * _FINE},B28-B30-B31,0)',
        'C35': f'=IF(B28<={_LIMIT * _FINE},C32+C33-B32-B33,0)',
        'A36': 'Cash direction',
        'B36': f'=IF(OR({active}<>"Ready",B28>{_LIMIT * _FINE}),"",'
               'IF(OR(B35>0,C35>0),"Shortfall",IF(B34>0,"Cash left","Exactly covered")))',
        'A37': 'Next opening year', 'B37': f'=IF({active}="Ready",{case}B4+1,0)',
        'A38': 'Owner age at next opening', 'A39': 'Private balances at next opening (cents)',
        'A41': 'Federal and Missouri assumptions (cents unless shown)', 'B41': 'Joint', 'C41': 'Single',
        'A42': '2027 standard deduction',
        'B42': FEDERAL_STANDARD_DEDUCTIONS_2027['MFJ'][0] * 100,
        'C42': FEDERAL_STANDARD_DEDUCTIONS_2027['Single'][0] * 100,
        'A43': '2027 AMT exemption', 'B43': SCALARS[235][1] * 100, 'C43': SCALARS[236][1] * 100,
        'A44': 'Private pension phaseout begins',
        'B44': _PRIVATE_PENSION_COMBINED_LIMIT * 100, 'C44': _PRIVATE_PENSION_SINGLE_LIMIT * 100,
        'A45': 'Private pension cap per owner', 'B45': _PRIVATE_PENSION_CAP * 100,
        'A46': 'Joint federal floor', 'B46': 'Single federal floor',
        'C46': 'Federal rate (whole percent)', 'D46': 'State upper bound ($0.00000001)',
        'E46': 'State lower bound ($0.00000001)', 'F46': 'State tax base (fine units)',
        'G46': 'State rate (mills per dollar)', 'H46': 'Federal tax by bracket ($0.0001)',
        'A56': 'Federal deduction AGI cap (cents)', 'B56': 'Rate (whole percent)',
        'A64': 'Federal source', 'B64': 'https://www.irs.gov/irb/2026-48_IRB',
        'A65': 'Missouri rate basis', 'B65': 'https://dor.mo.gov/forms/MO-1040ES_2026.pdf',
        'A66': 'Missouri combined allocation', 'B66': 'https://revisor.mo.gov/main/OneSection.aspx?section=143.031',
        'A67': 'Missouri federal deduction', 'B67': 'https://revisor.mo.gov/main/OneSection.aspx?section=143.171',
        'A68': 'Missing CPI-U basis', 'B68': 'https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm',
        'A69': 'Missouri private pension', 'B69': 'https://dor.mo.gov/faq/taxation/individual/pension.html',
    }
    for col in 'BC':
        draw = f"'{search_sheet}'!{'D' if col == 'B' else 'E'}4" if automatic else f'ROUND({case}{col}14*100,0)'
        cells.update({
            f'{col}5': f'=IF({active}="Ready",ROUND({case}{col}11*100,0)+{col}7,0)',
            f'{col}6': f'=IF({active}="Ready",ROUND({case}{col}12*100,0),0)',
            f'{col}7': f'=IF({active}="Ready",{draw},0)',
            f'{col}23': '=' + _state_bracket(f'{col}22'),
            f'{col}25': '=' + _state_tax(f'{col}22', f'{col}23'),
            f'{col}38': f'=IF({active}="Ready",{case}{col}10+1,0)',
            f'{col}39': f'={col}6-{col}7',
        })
    for row, (joint, single, rate) in enumerate(zip(FEDERAL[6], FEDERAL[144], accumulate(_ORDINARY_RATE_STEPS), strict=True), 47):
        cells.update({f'A{row}': joint * 100, f'B{row}': single * 100, f'C{row}': round(rate * 100)})
        cells[f'H{row}'] = '=' + _federal_slice(filing, 'B10', row)
    for row, upper in enumerate(brackets.upper_bounds, 47):
        cells[f'D{row}'] = upper * 100_000_000
    for row, (lower, base, rate) in enumerate(zip((0, *brackets.upper_bounds), brackets.base_tax, brackets.rates, strict=True), 47):
        cells.update({f'E{row}': lower * 100_000_000, f'F{row}': base * _FINE, f'G{row}': int(rate * 1000)})
    for row, limit in enumerate(_FEDERAL_DEDUCTION_BOUNDS, 57):
        cells[f'A{row}'] = limit * 100
    for row, rate in enumerate(_FEDERAL_DEDUCTION_RATES, 57):
        cells[f'B{row}'] = round(rate * 100)
    if opening_sheet:
        opening = f"'{opening_sheet}'!"
        cells.update({
            'A1': '2028 tax and cash forecast', 'A42': '2028 indexed standard deduction', 'A43': '2028 indexed AMT exemption',
            'B27': f'=IF({active}="Ready",B8*{_PER_CENT}+{opening}B34,0)',
            'B28': '=B26+B29',
            'A29': 'Prior tax due (fine units)', 'B29': f'=IF({active}="Ready",{opening}B35,0)',
            'B30': f'=IF(B28<={_LIMIT * _FINE},MIN(B27,B29),0)',
            'C32': f'=IF({active}="Ready",{opening}C35,0)',
            'A64': '2027 federal source',
            'A70': 'Missouri standard deduction', 'B70': 'https://revisor.mo.gov/main/OneSection.aspx?section=143.131',
        })
        for address in _INDEXED_FEDERAL:
            cells[address] = f'=IF(B2="Ready",ROUND({opening}{address}*{case}B15,0),0)'
    return cells


def _candidate_cells(
    row: int, case: str, basis: str, candidate: str, *, age65_review: bool = False,
) -> dict[str, object]:
    """Price the draw cents in column A using the common integer tax formulas."""
    filing = f'{case}B5="Joint"'
    slices = ','.join(_federal_slice(filing, f'F{row}', band, basis) for band in range(47, 54))
    federal_base = f'E{row}-{basis}$B$9-{basis}$B$72' if age65_review else f'E{row}-IF({filing},{basis}$B$42,{basis}$C$42)'
    state_base = f'E{row}-{basis}$B$9' if age65_review else f'F{row}'
    return {
        f'B{row}': f'=IF({candidate},IF({case}B7=1,MIN(A{row},$E$6),MAX(0,A{row}-$F$6)),0)',
        f'C{row}': f'=IF({candidate},A{row}-B{row},0)',
        f'D{row}': f'=$C$6+B{row}',
        f'E{row}': f'=D{row}+$D$6+C{row}',
        f'F{row}': f'=MAX(0,{federal_base})',
        f'G{row}': f'=MAX(SUM({slices}),MAX(0,E{row}-IF({filing},{basis}$B$43,{basis}$C$43))*26)',
        f'H{row}': f'=MIN(IF({filing},10000,5000)*1000000,G{row}*{_deduction_tier(f"E{row}", basis)})',
        f'I{row}': f'=MAX(0,MIN({basis}$B$45,B{row})+MIN({basis}$B$45,C{row})'
                   f'-MAX(0,E{row}-IF({filing},{basis}$B$44,{basis}$C$44)))',
        f'J{row}': f'=MAX(0,({state_base}-I{row})*10000-H{row})',
        f'K{row}': '=' + _primary_share(filing, f'D{row}', f'E{row}'),
        f'L{row}': f'=J{row}*K{row}',
        f'M{row}': f'=J{row}*(100-K{row})',
        f'N{row}': '=' + _state_bracket(f'L{row}', basis),
        f'O{row}': '=' + _state_bracket(f'M{row}', basis),
        f'P{row}': '=' + _state_tax(f'L{row}', f'N{row}', basis),
        f'Q{row}': '=' + _state_tax(f'M{row}', f'O{row}', basis),
        f'R{row}': f'=IF({candidate},G{row}*10000000+P{row}+Q{row}+$G$6,"")',
        f'S{row}': f'=IF(AND($B$3="Ready",{candidate}),E{row}*{_PER_CENT}+$H$6-R{row}-$I$6,"")',
        f'T{row}': f'=IF(AND(ISNUMBER(S{row}),S{row}>=0),A{row},$B$6+1)',
    }


def _search_cells(
    *, case_sheet: str = CASE, calculation_sheet: str = CALC, max_cents: int = _AUTO_LIMIT,
) -> dict[str, object]:
    """Quote every eligible cent, then choose first coverage or least unpaid cash."""
    case, basis = f"'{case_sheet}'!", f"'{calculation_sheet}'!"
    first, last = _FIRST_CANDIDATE_ROW, _FIRST_CANDIDATE_ROW + max_cents
    obligations = f'MAX(R{first}:R{last})+I6'
    ready = f'{basis}B2="Ready"'
    cells: dict[str, object] = {
        'A1': 'Fixed-order whole-cent search',
        'A2': 'Candidate zero appears first. Each active row prices the next cent in the same owner order.',
        'A3': 'Search input check',
        'B3': f'=IF(NOT({ready}),{basis}B2,IF(B6>{max_cents},"Use no more than ${max_cents / 100:g} of accessible balances",'
               f'IF({obligations}>{_LIMIT * _FINE},"Keep every candidate within $75,000 of obligations","Ready")))',
        'A4': 'Selected total cents and first owner cents',
        'B4': f'=IF(B3<>"Ready","",IF(MIN(T{first}:T{last})<=B6,MIN(T{first}:T{last}),'
               f'MATCH(MAX(S{first}:S{last}),S{first}:S{last},0)-1))',
        'C4': f'=IF(B3="Ready",MIN(B4,IF({case}B7=1,E6,F6)),"")',
        'D4': f'=IF(B3="Ready",IF({case}B7=1,C4,B4-C4),"")',
        'E4': '=IF(B3="Ready",B4-D4,"")',
        'B5': 'Accessible total cents', 'C5': 'Owner 1 ordinary cents', 'D5': 'Owner 2 ordinary cents',
        'E5': 'Owner 1 access cents', 'F5': 'Owner 2 access cents', 'G5': 'Payroll tax (fine units)',
        'H5': 'Opening cash (fine units)', 'I5': 'Bills and prior tax (fine units)',
        'B6': f'=IF({ready},SUM(E6:F6),-1)',
        'G6': f'=IF({ready},ROUND({case}B16*1000,0)*{_PER_MILL},0)',
        'H6': f'=IF({ready},ROUND({case}B17*1000,0)*{_PER_MILL},0)',
        'I6': f'=IF({ready},ROUND(SUM({case}B18:B20)*1000,0)*{_PER_MILL},0)',
        'A7': 'Selection',
        'B7': f'=IF(B3<>"Ready","",IF(MIN(T{first}:T{last})<=B6,"First funded draw","Least unpaid amount"))',
    }
    for col, source in zip('CDEF', ('B11', 'C11', 'B13', 'C13'), strict=True):
        cells[f'{col}6'] = f'=IF({ready},ROUND({case}{source}*100,0),0)'
    headings = (
        'Total draw (cents)', 'Owner 1 draw (cents)', 'Owner 2 draw (cents)', 'Primary AGI (cents)',
        'Household AGI (cents)', 'Federal taxable (cents)', 'Federal tax ($0.0001)',
        'Federal tax deduction ($0.000001)', 'Private pension subtraction (cents)', 'State taxable ($0.000001)',
        'Owner 1 share (%)', 'Owner 1 state taxable ($0.00000001)', 'Owner 2 state taxable ($0.00000001)',
        'Owner 1 bracket', 'Owner 2 bracket', 'Owner 1 state tax (fine units)', 'Owner 2 state tax (fine units)',
        'Current taxes (fine units)', 'Cash margin (fine units)', 'Eligible funded cent',
    )
    for column, label in zip('ABCDEFGHIJKLMNOPQRST', headings, strict=True):
        cells[f'{column}{first - 1}'] = label

    for cent, row in enumerate(range(first, last + 1)):
        # The guarded cap applies to integer cents regardless of which owner draws first.
        cells[f'A{row}'] = cent
        cells.update(_candidate_cells(row, case, basis, f'A{row}<=$B$6'))
    return cells


def build_missouri_worksheet(
    output: Path, brackets: MissouriBracketForecast, *, edits: Mapping[str, object] | None = None,
    automatic: bool = False,
) -> None:
    """Build an isolated diagnostic, optionally filling literal fictional inputs for a test."""
    if output.suffix != '.xlsx' or not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Use a macro-free .xlsx path and an explicit Missouri 2027 forecast.')
    if max(brackets.base_tax) * _FINE > 2**53 or max(brackets.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The chart exceeds the worksheet integer precision available for this CPI assumption.')
    inputs = dict(_DEFAULT_INPUTS)
    if edits is not None:
        if set(edits) - inputs.keys() or (automatic and set(edits) & {'B14', 'C14'}):
            raise ValueError('Override proposed-draw inputs only.')
        inputs.update(edits)
    sheets = {CASE: _case_cells(brackets, inputs, automatic=automatic),
              CALC: _calculation_cells(brackets, automatic=automatic)}
    widths = {CASE: (36, 18, 18, 102), CALC: (51, 31, 28, 31, 31, 26, 25, 31)}
    if automatic:
        sheets[SEARCH] = _search_cells()
        widths[SEARCH] = (42, 22, 22, 22, 25, 23, 26, 30, 32, 29, 18, 36, 36, 19, 19, 32, 32, 27, 27, 23)
    author({
        'order': list(sheets),
        'cells': sheets,
        'column_widths': widths,
    }, output)


def main() -> None:
    """Build the documented fictional diagnostic with an explicit CPI assumption."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    parser.add_argument('--automatic-draw', action='store_true')
    args = parser.parse_args()
    brackets = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                       assumed_october_2025_cpi=args.october_2025_cpi)
    build_missouri_worksheet(args.output, brackets, automatic=args.automatic_draw)


if __name__ == '__main__':
    main()
