"""Author a macro-free 2027 Missouri proposed-draw diagnostic using workbook formulas."""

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
_LIMIT = 75_000
_FINE = 100_000_000_000
_PER_MILL = _FINE // 1_000
_PER_CENT = _FINE // 100
_DEFAULT_INPUTS = {
    'B4': 2027, 'B5': 'Single', 'B6': 1, 'B7': 1,
    'B10': 61, 'C10': 0, 'B11': 16_602, 'C11': 0, 'B12': 10_000, 'C12': 0,
    'B13': 0, 'C13': 0, 'B14': 0, 'C14': 0,
    'B16': .10, 'B17': .004, 'B18': .001, 'B19': .003, 'B20': 16_601.70,
}


def _case_cells(brackets: MissouriBracketForecast, inputs: Mapping[str, object]) -> dict[str, object]:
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
        'B22': f'=IF(\'{CALC}\'!B2<>"Ready",\'{CALC}\'!B2,IF(\'{CALC}\'!B28>{_LIMIT * _FINE},'
               '"Use no more than $75,000 in combined taxes due","Ready"))',
    }
    cells.update(inputs)
    outputs = {
        23: ('Cash direction', 'B36'), 24: ('Federal income tax', 'B13/10000'),
        25: ('Missouri income tax', f'SUM(\'{CALC}\'!B25:C25)/{_FINE}'),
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
        formula = expression if index == 25 else f"'{CALC}'!{expression}"
        cells[f'B{index}'] = f'=IF(B22="Ready",{formula},"")'
    for index, expression in {32: 'C38', 33: 'C39/100', 37: 'C22/100000000', 38: f'C25/{_FINE}'}.items():
        cells[f'C{index}'] = f'=IF(B22="Ready",IF(B5="Joint",\'{CALC}\'!{expression},""),"")'
    cells['D31'] = 'The next opening carries balances and liabilities. It has no tax calculation.'
    return cells


def _input_check() -> str:
    """Check literal entries, owner order and conservative integer limits before calculating."""
    ref = {address: f"'{CASE}'!{address}" for address in _DEFAULT_INPUTS}
    checks = [f'ISNUMBER({value})' for key, value in ref.items() if key != 'B5']
    checks += [f'NOT(_xlfn.ISFORMULA({value}))' for value in ref.values()]
    literals = ','.join(checks)
    absent_spouse = ','.join(f'{ref[f"C{row}"]}=0' for row in range(10, 15))
    household = (
        f'OR(AND(EXACT({ref["B5"]},"Single"),{ref["B7"]}=1,{absent_spouse}),'
        f'AND(EXACT({ref["B5"]},"Joint"),OR({ref["B7"]}=1,{ref["B7"]}=2),'
        f'{ref["C10"]}>=59,{ref["C10"]}<=63,{ref["C10"]}=INT({ref["C10"]})))'
    )
    amounts = [cell for cell in _DEFAULT_INPUTS if cell[1:] in ('11', '12', '13', '14', '16', '17', '18', '19', '20')]
    amount_check = []
    for cell in amounts:
        places = 3 if cell in ('B16', 'B17', 'B18', 'B19') else 2
        limit = 1_000_000 if cell in ('B12', 'C12') else 200_000
        value = ref[cell]
        amount_check.append(f'AND({value}>=0,{value}<={limit},{value}=ROUND({value},{places}))')
    access = [
        f'{ref[f"{col}14"]}<={ref[f"{col}13"]}' for col in 'BC'
    ] + [f'{ref[f"{col}13"]}<={ref[f"{col}12"]}' for col in 'BC']
    order = (
        f'IF({ref["B7"]}=1,OR({ref["C14"]}=0,{ref["B14"]}={ref["B13"]}),'
        f'OR({ref["B14"]}=0,{ref["C14"]}={ref["C13"]}))'
    )
    money = (
        f'ROUND(SUM(\'{CASE}\'!B11:C11,\'{CASE}\'!B13:C13)*100,0)<=20000000,'
        f'{ref["B16"]}<=SUM(\'{CASE}\'!B11:C11),'
        f'ROUND(SUM(\'{CASE}\'!B17,\'{CASE}\'!B11:C11,\'{CASE}\'!B14:C14)*1000,0)<={_LIMIT * 1000},'
        f'ROUND(SUM(\'{CASE}\'!B18:B20)*1000,0)<={_LIMIT * 1000}'
    )
    return (
        f'=IFERROR(IF(NOT(AND({literals})),"Enter literal data in every input",'
        f'IF(NOT(AND({ref["B4"]}=2027,{ref["B6"]}=1,{household},{ref["B10"]}>=59,{ref["B10"]}<=63,'
        f'{ref["B10"]}=INT({ref["B10"]}))),"Check year, confirmed scope and owner ages",'
        f'IF(NOT(AND({",".join(amount_check + access)},{order})),"Check amounts, access and draw order",'
        f'IF(AND({money}),"Ready","Amounts exceed this worksheet scope")))),'
        '"Check the required inputs")'
    )


def _calculation_cells(brackets: MissouriBracketForecast) -> dict[str, object]:
    """Build integer tax and payment formulas under sourced input bounds."""
    case = f"'{CASE}'!"
    joint_case = f'IF(B2="Ready",{case}B5="Joint",FALSE())'
    cells: dict[str, object] = {
        'A1': '2027 tax and cash calculation',
        'A2': 'Entry guard', 'B2': _input_check(),
        'A3': 'Money labels show the precision used internally. Final cash uses units of $0.00000000001.',
        'A5': 'Ordinary income and draw (cents)',
        'A6': 'Opening private balance (cents)', 'A7': 'Proposed owner draw (cents)',
        'A8': 'Household adjusted gross income (cents)', 'B8': '=SUM(B5:C5)',
        'A9': 'Federal standard deduction (cents)', 'B9': f'=IF({joint_case},B42,C42)',
        'A10': 'Federal taxable ordinary amount (cents)', 'B10': '=MAX(0,B8-B9)',
        'A11': 'Federal ordinary tax ($0.0001)', 'B11': '=SUM(H47:H53)',
        'A12': 'Federal tentative AMT ($0.0001)', 'B12': f'=MAX(0,B8-IF({joint_case},B43,C43))*26',
        'A13': 'Federal income tax ($0.0001)', 'B13': '=MAX(B11,B12)',
        'A14': 'Federal tax deduction rate (whole percent)',
        'B14': '=INDEX(B57:B61,COUNTIF(A57:A60,"<"&B8)+1)',
        'A15': 'Federal tax deduction ($0.000001)',
        'B15': f'=MIN(IF({joint_case},10000,5000)*1000000,B13*B14)',
        'A16': 'Private pension phaseout starts (cents)', 'B16': f'=IF({joint_case},B44,C44)',
        'A17': 'Private retirement subtraction (cents)',
        'B17': '=MAX(0,MIN(B45,B7)+MIN(B45,C7)-MAX(0,B8-B16))',
        'A18': 'Household Missouri taxable amount ($0.000001)',
        'B18': '=MAX(0,(B8-B9-B17)*10000-B15)',
        'A19': 'Taxable percentage by owner (whole percent)',
        'B19': f'=IF({joint_case},IF(B8>0,QUOTIENT(200*B5+B8,2*B8),0),100)', 'C19': '=100-B19',
        'A22': 'Missouri taxable amount by owner ($0.00000001)', 'B22': '=B18*B19', 'C22': '=B18*C19',
        'A23': 'Missouri bracket table row by owner',
        'A25': 'Missouri tax by owner (fine units)',
        'A26': 'Current tax including payroll (fine units)',
        'B26': f'=B13*10000000+SUM(B25:C25)+IF(B2="Ready",ROUND({case}B16*1000,0),0)*{_PER_MILL}',
        'A27': 'Available cash (fine units)',
        'B27': f'=(B8*10+IF(B2="Ready",ROUND({case}B17*1000,0),0))*{_PER_MILL}',
        'A28': 'Prior and current tax due (fine units)', 'B28': f'=B26+B29*{_PER_MILL}',
        'A29': 'Prior tax due (mills)', 'B29': f'=IF(B2="Ready",ROUND({case}B18*1000,0),0)',
        'A30': 'Prior tax paid (fine units)', 'B30': f'=IF(B28<={_LIMIT * _FINE},MIN(B27,B29*{_PER_MILL}),0)',
        'A31': 'Current tax paid (fine units)', 'B31': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30,B26),0)',
        'A32': 'Prior bills paid (fine units)',
        'C32': f'=IF(B2="Ready",ROUND({case}B19*1000,0),0)*{_PER_MILL}',
        'B32': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30-B31,C32),0)',
        'A33': 'Current bills paid (fine units)',
        'C33': f'=IF(B2="Ready",ROUND({case}B20*100,0),0)*{_PER_CENT}',
        'B33': f'=IF(B28<={_LIMIT * _FINE},MIN(B27-B30-B31-B32,C33),0)',
        'A34': 'Cash at next opening (fine units)', 'B34': f'=IF(B28<={_LIMIT * _FINE},B27-SUM(B30:B33),0)',
        'A35': 'Tax and bills payable at next opening (fine units)',
        'B35': f'=IF(B28<={_LIMIT * _FINE},B28-B30-B31,0)',
        'C35': f'=IF(B28<={_LIMIT * _FINE},C32+C33-B32-B33,0)',
        'A36': 'Cash direction',
        'B36': f'=IF(OR(B2<>"Ready",B28>{_LIMIT * _FINE}),"",'
               'IF(OR(B35>0,C35>0),"Shortfall",IF(B34>0,"Cash left","Exactly covered")))',
        'A37': 'Next opening year', 'B37': f'=IF(B2="Ready",{case}B4+1,0)',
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
        cells.update({
            f'{col}5': f'=IF(B2="Ready",ROUND({case}{col}11*100,0)+{col}7,0)',
            f'{col}6': f'=IF(B2="Ready",ROUND({case}{col}12*100,0),0)',
            f'{col}7': f'=IF(B2="Ready",ROUND({case}{col}14*100,0),0)',
            f'{col}23': f'=COUNTIF($D$47:$D$53,"<"&{col}22)+1',
            f'{col}25': f'=INDEX($F$47:$F$54,{col}23)+({col}22-INDEX($E$47:$E$54,{col}23))*INDEX($G$47:$G$54,{col}23)',
            f'{col}38': f'=IF(B2="Ready",{case}{col}10+1,0)',
            f'{col}39': f'={col}6-{col}7',
        })
    for row, (joint, single, rate) in enumerate(zip(FEDERAL[6], FEDERAL[144], accumulate(_ORDINARY_RATE_STEPS), strict=True), 47):
        cells.update({f'A{row}': joint * 100, f'B{row}': single * 100, f'C{row}': round(rate * 100)})
        upper = f'MIN(B10,IF({joint_case},A{row + 1},B{row + 1}))' if row < 53 else 'B10'
        cells[f'H{row}'] = f'=MAX(0,{upper}-IF({joint_case},A{row},B{row}))*C{row}'
    for row, upper in enumerate(brackets.upper_bounds, 47):
        cells[f'D{row}'] = upper * 100_000_000
    for row, (lower, base, rate) in enumerate(zip((0, *brackets.upper_bounds), brackets.base_tax, brackets.rates, strict=True), 47):
        cells.update({f'E{row}': lower * 100_000_000, f'F{row}': base * _FINE, f'G{row}': int(rate * 1000)})
    for row, limit in enumerate(_FEDERAL_DEDUCTION_BOUNDS, 57):
        cells[f'A{row}'] = limit * 100
    for row, rate in enumerate(_FEDERAL_DEDUCTION_RATES, 57):
        cells[f'B{row}'] = round(rate * 100)
    return cells


def build_missouri_worksheet(
    output: Path, brackets: MissouriBracketForecast, *, edits: Mapping[str, object] | None = None,
) -> None:
    """Build an isolated diagnostic, optionally filling literal fictional inputs for a test."""
    if output.suffix != '.xlsx' or not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Use a macro-free .xlsx path and an explicit Missouri 2027 forecast.')
    if max(brackets.base_tax) * _FINE > 2**53 or max(brackets.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The chart exceeds the worksheet integer precision available for this CPI assumption.')
    inputs = dict(_DEFAULT_INPUTS)
    if edits is not None:
        if set(edits) - inputs.keys():
            raise ValueError('Override proposed-draw inputs only.')
        inputs.update(edits)
    author({
        'order': [CASE, CALC],
        'cells': {CASE: _case_cells(brackets, inputs), CALC: _calculation_cells(brackets)},
        'column_widths': {CASE: (36, 18, 18, 102), CALC: (51, 31, 28, 31, 31, 26, 25, 31)},
    }, output)


def main() -> None:
    """Build the documented fictional diagnostic with an explicit CPI assumption."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    args = parser.parse_args()
    brackets = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                       assumed_october_2025_cpi=args.october_2025_cpi)
    build_missouri_worksheet(args.output, brackets)


if __name__ == '__main__':
    main()
