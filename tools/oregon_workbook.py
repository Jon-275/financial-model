"""Author 2027 Oregon cash funding on the guarded ordinary-income domain."""

from collections.abc import Callable

from healthcare import credit_from, payroll_hsa_eligibility
from oregon_candidate_worksheet import candidate_formulas, schedule_cells, SCHEDULE
from risk_engine.oregon_tax import (
    OregonIncomeBasis, _EMPLOYEE_PAYROLL_RULES, _PAID_LEAVE_EMPLOYEE_MAX_SHARE, _PAID_LEAVE_TOTAL_RATE,
    _STATEWIDE_TRANSIT_RATE,
)
import tax_policy
import state_catalog

SHEET = 'Oregon_Funding'
SCOPE_CELL = state_catalog.OREGON_STATUS
ACTIVE = 'EXACT(Inputs!$B$136,"OR")'
DRAW = f'{SHEET}!$B$12'
PAYROLL = f'{SHEET}!$B$15'
STATUS = f'{SHEET}!$B$16'

# The shared funding ledger reads the selected quote through stable cells.
_SELECTED_OUTPUTS = {
    'V': ('D3', 'Brokerage draw', 'B', True),
    'W': ('D4', 'Traditional draw', 'C', True),
    'Y': ('D5', 'Roth draw', 'D', True),
    'AK': ('D6', 'Federal adjusted gross income', 'E', False),
    'AN': ('D7', 'Federal ordinary income tax', 'F', False),
    'AmtTaxable': ('D8', 'Federal AMT taxable income', 'G', False),
    'AQ': ('D9', 'Federal alternative minimum tax', 'H', False),
    'PremiumCredit': ('D10', 'Marketplace credit', 'I', False),
    'AV': ('D11', 'Current tax due', 'R', False),
    'AS': ('B13', 'Oregon taxable income', 'N', False),
    'AT': ('B14', 'Oregon income tax', 'Q', False),
    'FundingMargin': ('B17', 'Selected cash margin', 'S', False),
}
SELECTED_QUOTE = {key: f'{SHEET}!${cell[0]}${cell[1:]}' for key, (cell, *_) in _SELECTED_OUTPUTS.items()}
# Guarded Oregon income consists of wages and traditional withdrawals. The
# same exact cent-based income is also ordinary income and Marketplace MAGI.
for _key in ('AD', 'AJ', 'AcaMagi'):
    SELECTED_QUOTE[_key] = SELECTED_QUOTE['AK']

_ACA_BOUNDARIES = ('1', '1.33', '1.5', '2', '2.5', '3', '4')
# The supported capacity is at most $10m. Thirty binary steps cover every cent.
_STEPS = 30
_FIRST = 25


def scope_formula() -> str:
    """Check all scope and wage assumptions before enabling the 2027 cash row."""
    primary_wages = 'IF(OR(B137="Single",B11=1),B12,B12*B126)'
    working = 'B8+1<B10'
    eligibility = payroll_hsa_eligibility(legacy='B101=0', living_spouse='B137="Joint"',
                                          primary_age='B8+1', spouse_age='B9+1', prefix='')
    eligible_hsa = f'IF({eligibility},MIN(B34,MAX(0,B12-B32)),0)'
    after_deductions = f'MAX(0,B12-B32-({eligible_hsa}))'
    paid_leave_primary = f'({primary_wages})-IF(B121=1,{eligible_hsa},0)'
    paid_leave_spouse = f'B12-({primary_wages})-IF(B121=2,{eligible_hsa},0)'
    primary_valid = f'AND(ISNUMBER(INDEX(D143:F143,1,B4)),ISNUMBER(INDEX(D144:F144,1,B4)),B143<={paid_leave_primary})'
    spouse_valid = f'AND(ISNUMBER(INDEX(D145:F145,1,B4)),ISNUMBER(INDEX(D146:F146,1,B4)),B145<={paid_leave_spouse})'
    spouse_required = f'AND({working},B137="Joint",B11=2)'
    cent_inputs = ('B12', 'B25', 'B26', 'B32', 'B34', 'B49')
    checks = (
        ('AND(B130=2026,B53=B8+1,Tax_Tables!$B$219=1)', 'Use opening year 2026 and one cash year'),
        ('AND(B8<71,OR(B137="Single",AND(B9<71,B54>=B53)),B68=0)',
         'Oregon preview excludes RMDs, SEPP and survivor years'),
        ('AND(B13=0,B14=0,B44=0,B46=0,B47=0,B52=0,B127=0,B27=0)',
         'Use ordinary wages with no conversions, opening Roth or capital loss carryforward'),
        ('OR(B25=0,AND(B51=B25,IF(B8+1<B10,MAX(Asset_Allocation!B104:B105),MAX(Asset_Allocation!C104:C105))=0))',
         'Use at-par brokerage with zero investment income'),
        ('AND(' + ','.join(f'ABS({cell}-ROUND({cell},2))<0.000000001' for cell in cent_inputs)
         + ',SUM(B12,B25:B26)<=10000000)', 'Use amounts in cents and at most $10 million combined'),
        (f'AND(IF({working},{primary_valid},AND(B143=0,B144=0)),IF({spouse_required},{spouse_valid},AND(B145=0,B146=0)),'
         f'IF({working},AND(ABS(B143+B145-({after_deductions}))<0.00000001,{paid_leave_primary}>=0,{paid_leave_spouse}>=0),TRUE()),'
         'MIN(B143:B146)>=0,MAX(B144,B146)<=8784)',
         'Enter Oregon transit wages and assessable hours for each worker'),
    )
    result = '"OK"'
    for condition, error in reversed(checks):
        result = f'IF({condition},{result},"{error}")'
    return f'=IFERROR(IF(EXACT(B136,"OR"),{result},""),"Check Oregon inputs")'


def payroll_wages(primary: str, spouse: str, hsa: str) -> tuple[str, str]:
    """Exclude payroll HSA deferrals from Social Security and Paid Leave wages."""
    return (
        f'({primary}-IF(Inputs!$B$121=1,{hsa},0))',
        f'({spouse}-IF(Inputs!$B$121=2,{hsa},0))',
    )


def _configure_inputs(put: Callable) -> None:
    """Expose the dated per-worker facts required to compute Oregon payroll."""
    put('Inputs', 'A147', 'Oregon plan scope', 'label')
    put('Inputs', SCOPE_CELL, scope_formula(), 'note')
    for row, name, note in (
        (143, 'Primary Oregon transit wages', 'Enter taxable wages for the statewide transit tax.'),
        (144, 'Primary Oregon assessable hours', 'Enter Workers’ Benefit Fund hours. Use 0 when none apply.'),
        (145, 'Spouse Oregon transit wages', 'Enter taxable transit wages for your spouse’s job.'),
        (146, 'Spouse Oregon assessable hours', 'Enter Workers’ Benefit Fund hours. Use 0 when none apply.'),
    ):
        put('Inputs', f'A{row}', name, 'label')
        put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
        for col in 'DEF':
            put('Inputs', f'{col}{row}', '', 'input')
        put('Inputs', f'G{row}', note, 'note')


def _value(put: Callable, cell: str, expression: str) -> None:
    """Skip this isolated calculation bank when another state is selected."""
    put(SHEET, cell, f'=IF($B$2,{expression},"")')


def _candidate(put: Callable, row: int, amount: str) -> None:
    """Quote the whole current-year tax and credit at one cent-denominated draw."""
    record = {
        'A': amount,
        'B': f'MIN($B$5,MAX(0,A{row}-$B$8))',
        'C': f'MIN($B$6,MAX($B$4,MIN($B$8,A{row}),A{row}-$B$5))',
        'D': f'MIN($B$7,MAX(0,A{row}-$B$5-$B$6))',
        'E': f'($B$3+C{row})/100',
    }
    feds = tax_policy.candidate_formulas(
        lambda key: {
            'F': 'Projection!$F$6', 'H': 'Projection!$H$6', 'B': 'Projection!$B$6',
            'AK': f'E{row}', 'AM': f'MAX(0,E{row}-Projection!$AL$6)', 'AN': f'F{row}',
        }.get(key, '0'),
    )
    record['F'] = feds['AN']
    record['G'] = feds['AmtTaxable']
    record['H'] = f'MAX(0,{tax_policy._amt_rates(f"G{row}", "Projection!$H$6", "Projection!$B$6")}-F{row})'
    record['I'] = credit_from(f'E{row}', 'Healthcare!$M$6', 'Healthcare!$N$6',
                              'Healthcare!$O$6', 'Projection!$B$6')
    joint = 'Projection!$F$6="MFJ"'
    refs = {
        'year': 'Projection!$B$6', 'basis': f'{SCHEDULE}!$B$2', 'state': 'Inputs!$B$136',
        'filing': 'Projection!$F$6', 'primary_age': 'Projection!$C$6',
        'spouse_age': f'IF({joint},Projection!$D$6,$B$19)',
        'full_year_resident': 'TRUE()', 'uses_standard_deduction': 'TRUE()',
        'primary_blind': 'FALSE()', 'spouse_blind': 'FALSE()',
        'federal_income_tax': f'SUM(F{row},H{row})', 'federal_agi': f'E{row}', 'allowable_aca': f'I{row}',
        'federal_payroll_tax': 'Projection!$AR$6',
        **{key: f'{column}{row}' for column, key in zip('JKLMNO', (
            'oregon_agi', 'standard_deduction', 'eligible_federal_tax', 'federal_subtraction',
            'taxable_income', 'gross_oregon_tax',
        ), strict=True)},
        'exemption_credit': f'P{row}', 'oregon_tax': f'Q{row}',
    }
    quote = candidate_formulas(lambda key: refs.get(key, '0'), validate=False)
    record.update({column: quote[key] for column, key in zip('JKLMNOPQR', (
        'oregon_agi', 'standard_deduction', 'eligible_federal_tax', 'federal_subtraction',
        'taxable_income', 'gross_oregon_tax', 'exemption_credit', 'oregon_tax', 'tax_due',
    ), strict=True)})
    record['S'] = f'$B$10+SUM(B{row}:D{row})/100-R{row}+I{row}'
    for column, formula in record.items():
        _value(put, f'{column}{row}', formula)


def _search(put: Callable, start: int, lo: str, hi: str, accepts: str) -> int:
    """Refine between known bounds using the preceding candidate for the decision."""
    for row in range(start, start + _STEPS + 1):
        previous = row - 1
        previous_lower, previous_upper = f'T{previous}', f'U{previous}'
        found = f'{previous_upper}-{previous_lower}<=1'
        choose = accepts.format(previous)
        _value(put, f'T{row}', lo if row == start else f'IF({found},{previous_lower},IF({choose},{previous_lower},A{previous}))')
        _value(put, f'U{row}', hi if row == start else f'IF({found},{previous_upper},IF({choose},A{previous},{previous_upper}))')
        if row < start + _STEPS:
            _candidate(put, row, f'INT((T{row}+U{row})/2)')
    return start + _STEPS


def _draw_at_agi(agi_cents: str) -> str:
    """Map a first eligible AGI cent back to the ordered account cash draw."""
    need = f'({agi_cents}-$B$3)'
    return f'IF({need}<=$B$4,0,IF({need}>$B$6,$B$9,IF({need}<=$B$8,{need},{need}+$B$5)))'


def _probe_points(put: Callable) -> list[str]:
    """Partition cash at structural boundaries and on both sides of each tax jump."""
    cut_rows = range(25, 25 + len(_ACA_BOUNDARIES) * 3 + 2)
    aca_points = ['0']
    for ratio in _ACA_BOUNDARIES:
        cutoff = f'ROUND(Healthcare!$O$6*{ratio}*100,8)'
        threshold = f'INT({cutoff})+1' if ratio == '4' else f'ROUNDUP({cutoff},0)'
        first = _draw_at_agi(threshold)
        aca_points.extend(f'IF($B$11,MAX(0,MIN($B$9,{first}+({offset}))),0)' for offset in (-1, 0, 1))
    aca_points.append('$B$9')
    first_cut, last_cut = cut_rows.start, cut_rows.stop - 1
    for row, expression in zip(cut_rows, aca_points, strict=True):
        _value(put, f'V{row}', expression)
        cut_range = '$V$' + str(first_cut) + ':$V$' + str(last_cut)
        _value(put, f'W{row}', f'SMALL({cut_range},{row - first_cut + 1})')

    points = ['0', '$B$4', '$B$8', '$B$8+$B$5', '$B$5+$B$6', '$B$9']
    points.extend(f'W{row}' for row in cut_rows)
    joint = 'Projection!$F$6="MFJ"'
    for single_cell, joint_cell, strictly in (
        ('D8', 'D9', 1),
        *((f'B{row}', f'C{row}', 0) for row in range(13, 18)),
    ):
        bound = f'IF({joint},{SCHEDULE}!{joint_cell},{SCHEDULE}!{single_cell})'
        first = _draw_at_agi(f'{bound}*100+{strictly}')
        points.extend((f'MAX(0,{first}-1)', first))

    # Only the second Oregon chart boundary jumps upward in both 2027 charts.
    # Within an ACA band the state taxable amount cannot fall as AGI rises.
    upper = f'IF({joint},{SCHEDULE}!$A$28,{SCHEDULE}!$A$22)'
    start = _FIRST + len(points) + 2 * (len(cut_rows) - 1) + 1
    for band, low_row in enumerate(range(first_cut, last_cut)):
        end = _search(put, start + band * (_STEPS + 1), f'W{low_row}', f'W{low_row+1}',
                      f'GESTEP({upper},N{{}})=0')
        points.extend((f'T{end}', f'U{end}'))
    return points


def configure(model: object) -> None:
    """Connect Oregon’s dated policy and search to the existing annual workbook."""
    model.MODULES.extend((SCHEDULE, SHEET))
    put = model.put
    _configure_inputs(put)
    for address, content in schedule_cells(basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026).items():
        put(SCHEDULE, address, content)
    put(SHEET, 'A1', 'Oregon 2027 funding verification', 'title')
    put(SHEET, 'B2', f'=AND({ACTIVE},Inputs!{SCOPE_CELL}="OK",Inputs!$B$70=2)')
    cap, hours_rate = _EMPLOYEE_PAYROLL_RULES[2027]
    primary, spouse = payroll_wages('Projection!$BT$6', 'Projection!$BU$6', 'Projection!$K$6')
    payroll = (
        f'{_STATEWIDE_TRANSIT_RATE}*(Inputs!$B$143+Inputs!$B$145)'
        f'+{_PAID_LEAVE_TOTAL_RATE * _PAID_LEAVE_EMPLOYEE_MAX_SHARE}*(MIN({cap},{primary})+MIN({cap},{spouse}))'
        f'+{hours_rate * .5}*(Inputs!$B$144+Inputs!$B$146)'
    )
    for row, label, expression in (
        (3, 'Ordinary income in cents', 'ROUND((Projection!$I$6-Projection!$J$6-Projection!$K$6)*100,0)'),
        (4, 'Mandatory draw in cents', 'ROUND(Projection!$T$6*100,0)'),
        (5, 'Brokerage capacity in cents', 'ROUND(Cash_Flow!$H$6*100,0)'),
        (6, 'Traditional capacity in cents', 'ROUND(Cash_Flow!$I$6*100,0)'),
        (7, 'Roth capacity in cents', 'ROUND(Cash_Flow!$J$6*100,0)'),
        (8, 'Traditional draw before brokerage', 'IF(Inputs!$B$48=2,MIN(B6,B4+ROUND(Projection!$U$6*100,0)),B4)'),
        (9, 'Total capacity in cents', 'SUM(B5:B7)'),
        (10, 'Opening fixed cash margin', 'Cash_Flow!$AB$6-Cash_Flow!$D$6+Cash_Flow!$E$6-Cash_Flow!$F$6'),
        (11, 'Marketplace credit applies', 'AND(Healthcare!$M$6>0,Healthcare!$N$6>0,Healthcare!$O$6>0)'),
        (15, 'Oregon employee payroll', payroll),
    ):
        put(SHEET, f'A{row}', label, 'label')
        _value(put, f'B{row}', expression)

    points = _probe_points(put)
    last = _FIRST + len(points) - 1
    for row, point in enumerate(points, _FIRST):
        _candidate(put, row, point)
        _value(put, f'X{row}', f'IF(S{row}>=0,A{row},$B$9+1)')
        _value(put, f'Y{row}', f'IF(A{row}<$B$18,A{row},0)')
        _value(put, f'Z{row}', f'IF(S{row}=$F$18,A{row},$B$9+1)')
    selected = last + 1
    _value(put, 'B18', f'MIN(X{_FIRST}:X{last})')
    _value(put, 'D18', f'MAX(Y{_FIRST}:Y{last})')
    _value(put, 'F18', f'MAX(S{_FIRST}:S{last})')
    end = _search(put, selected + 800, 'MIN($D$18,$B$9)', 'MIN($B$18,$B$9)', 'S{}>=0')
    _candidate(put, selected, f'IF($B$18>$B$9,MIN(Z{_FIRST}:Z{last}),U{end})')
    for cell, label, column, in_cents in _SELECTED_OUTPUTS.values():
        put(SHEET, ('A' if cell.startswith('B') else 'C') + cell[1:], label, 'label')
        _value(put, cell, f'{column}{selected}' + ('/100' if in_cents else ''))
    for row, label, expression in (
        (12, 'Selected draw in dollars', f'A{selected}/100'),
        (16, 'Funding status', 'IF(B17<0,"Unfunded","Funded")'),
    ):
        put(SHEET, f'A{row}', label, 'label')
        _value(put, f'B{row}', expression)
