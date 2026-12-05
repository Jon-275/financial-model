"""Connect one dated payroll receipt to the macro-free annual planner."""

from contribution_policy import (
    HSAContributionRequest, HSACoverage, HSAMonth, WorkplaceContributionRequest,
)
from payroll_policy import ANNUAL_PREVIEW_SCHEMA, CaliforniaMatchSDI, PayrollEarnerRequest
from payroll_worksheet import MONTHS, QUOTE, payroll_worksheet_plan
from plan_report import METRICS


def _quote(address: str) -> str:
    column, row = address[0], address[1:]
    return f"'{QUOTE}'!${column}${row}"


def _owners(*rows: int) -> str:
    return 'SUM(' + ','.join(f'{_quote(f"C{row}")}:$D${row}' for row in rows) + ')'


FEDERAL_WAGES = _owners(56)
FEDERAL_ORDINARY_WAGES = f'({FEDERAL_WAGES}-{_quote("C70")})/100'
CALIFORNIA_ADDBACK = f'({_owners(61)}-{FEDERAL_WAGES}+{_quote("C70")})/100'
STATUS = _quote('C73')
READY = 'Ready for the one-year projection'
INPUT_CELLS = frozenset({'C4', 'C5', 'C6', 'C8', 'C9',
                         *(f'{column}{row}' for column in 'CD' for row in range(15, 34))})
MONTH_CELLS = frozenset(f'{column}{row}' for column in 'CD' for row in range(8, 20))


def _starter_earner() -> PayrollEarnerRequest:
    """Fictional records for the disposable workbook's first active case."""
    wages = 10_000_000
    return PayrollEarnerRequest(
        gross_cash_wages_cents=wages,
        workplace=WorkplaceContributionRequest(
            age_at_year_end=36, compensation_cents=wages, available_pay_cents=wages,
            traditional_requested_cents=1_000_000, roth_requested_cents=300_000,
            match_rate_bps=5_000, match_pay_share_bps=600, roth_permitted=True,
        ),
        hsa=HSAContributionRequest(
            age_at_year_end=36, months=(HSAMonth(coverage=HSACoverage.SELF_ONLY),) * 12,
            employer_requested_cents=50_000, payroll_requested_cents=150_000,
            direct_requested_cents=55_000, eligible_payroll_cents=wages,
        ),
        california_match_sdi=CaliforniaMatchSDI.EXCLUDED,
    )


def _scope() -> str:
    # Use only Inputs and the confirmed facts to arm row 6. Reading any
    # Projection cell here would create a circular dependency via Inputs B70.
    def inputs(row: int) -> str:
        return f'Inputs!$B${row}'

    year = f'({inputs(130)}+1)'
    age = f'({inputs(8)}+1)'
    joint = 'EXACT(C6,"Joint")'
    household = f'IF({age}<{inputs(10)},{inputs(12)}*(1+{inputs(13)})*100,0)'
    primary = f'{household}*IF(OR(NOT({joint}),{inputs(11)}=1),1,{inputs(126)})'
    spouse = f'ROUND({household}-{primary},0)'
    states = ','.join(f'EXACT({inputs(136)},"{state}")' for state in ('CA', 'FL', 'TX'))
    tests = (
        (f'NOT(OR({year}=2026,{year}=2027))', 'Use a 2026 or 2027 payroll year'),
        (f'NOT(OR({states}))', 'Choose California, Florida or Texas'),
        (f'NOT(OR(EXACT({inputs(137)},"Single"),EXACT({inputs(137)},"Joint")))', 'Choose Single or Joint'),
        (f'OR(C5<>{year},NOT(EXACT(C6,{inputs(137)})),NOT(EXACT(C4,{inputs(136)})))',
         'Match the confirmed year, filing profile and state to Inputs'),
        (f'{inputs(53)}<>{age}', 'Set the last age to one year after the opening age'),
        (f'{inputs(101)}<>0', 'Use a budget estimate for healthcare in this preview'),
        (f'AND({joint},{inputs(54)}<{age})', 'Choose a year with no change in filing profile'),
        ('C10<>"Ready"', 'Confirm the annual payroll and HSA records'),
        (f'OR(C15<>ROUND({primary},0),C16<>{age},AND({joint},OR(D15<>{spouse},'
         f'D16<>{inputs(9)}+1)))', 'Match the payroll wages and ages to the selected scenario'),
    )
    result = f'"{READY}"'
    for check, message in reversed(tests):
        result = f'IF({check},"{message}",{result})'
    return f'=IFERROR({result},"Check the selected scenario and payroll records")'


def _replace(m, sheet: str, address: str, before: str, after: str) -> None:
    existing = m.cells[sheet][address]
    if existing.count(before) != 1:
        raise ValueError(f'Cannot connect the payroll receipt to {sheet}!{address}')
    m.put(sheet, address, existing.replace(before, after, 1))


def configure(m) -> dict:
    """Install the quote, gate the displayed year and post accepted amounts."""
    plan = payroll_worksheet_plan(2027, 'Single', _starter_earner(), california=True)
    plan['cells'][QUOTE].update({
        'B2': 'Enter the selected scenario’s payroll records in whole cents.',
        'B4': 'State confirmed for these records', 'C4': 'CA',
        'C7': '=--EXACT(C4,"CA")',
        'B73': 'Projection status', 'C73': _scope(),
        'B74': 'Review the accepted amounts before reading Projection or Cash Flow.',
    })
    entry_cells = {QUOTE: INPUT_CELLS, MONTHS: MONTH_CELLS}
    for sheet, records in plan['cells'].items():
        for address, value in records.items():
            style = 'input' if address in entry_cells.get(sheet, ()) else None
            m.put(sheet, address, value, 'title' if address == 'B3' else style)

    # The first annual cash flow follows the opening year. A 2026 cash year
    # therefore needs a 2025 opening. The standard mode keeps its own minimum.
    _replace(m, 'Inputs', 'B133', 'B130>=2026', 'B130>=2025')
    _replace(m, 'Inputs', 'B70', ',B53-B8+1,0)', f',IF({STATUS}="{READY}",2,0),0)')
    original_status = m.cells[METRICS]['B25'][1:]
    m.put(METRICS, 'B25', f'=IF({STATUS}<>"{READY}",{STATUS},{original_status})')
    for address, value in {
        'D8': 35, 'D9': 33, 'D10': 60, 'D11': 1, 'D12': 100_000, 'D13': 0,
        'D53': 36, 'D98': 0, 'D101': 0, 'D136': 'CA', 'D137': 'Single',
    }.items():
        m.put('Inputs', address, value)
    m.put('Inputs', 'A138', 'Dated payroll preview', 'label')
    m.put('Inputs', 'B138', f'={STATUS}', 'note')
    m.put('Inputs', 'G138', 'Enter and confirm payroll records on Payroll Quote and HSA Months.', 'note')
    for row in (32, 33, 34):
        m.put('Inputs', f'G{row}', 'Enter this amount on Payroll Quote for this preview.', 'note')
    retirement_preview = 'Conversion comparison is unavailable in the one-year payroll preview.'
    m.put('Income_Targeting', 'A2', retirement_preview)
    m.put('Income_Targeting', 'B6', '=0', 'whole')
    m.put('Income_Targeting', 'B7', 'Unavailable in this preview', 'label')
    market_preview = 'Market risk is unavailable in the one-year payroll preview.'
    for sheet, address in (
        ('Summary', 'B31'), ('Risk Results', 'B3'), ('Risk Results', 'B4'),
        ('Risk_Data', 'AA4'), ('Risk_Trials', 'A2'), ('Market_Paths', 'AL3'),
    ):
        m.put(sheet, address, market_preview, 'report_caption')
    m.put('Trial_Inputs', 'B70', '=0', 'whole')
    m.put('Risk_Data', 'Z2', ANNUAL_PREVIEW_SCHEMA, 'note')

    roth = f'{_owners(47, 49)}/100'
    for column, value in {
        'I': 'SUM(BT6:BU6)',
        'J': f'{_owners(46, 48)}/100',
        'K': f'{_owners(39, 40, 41)}/100',
        'L': f'{_owners(52)}/100',
        'AR': f'{_quote("C68")}/100', 'AU': f'{_quote("C69")}/100',
        'BT': f'{_quote("C15")}/100',
        'BU': f'IF(EXACT(Inputs!$B$137,"Joint"),{_quote("D15")}/100,0)',
    }.items():
        m.put('Projection', f'{column}6', m.active(6, value))
    m.put('Projection', 'K4', 'Accepted HSA deposits', 'header')
    m.put('Cash_Flow', 'AN4', 'Pay after accepted deferrals and HSA deposits', 'report_table_head')
    wage_cash = '+'.join(_quote(address) for address in ('C68', 'C69', 'C71'))
    m.put('Cash_Flow', 'AN6', m.active(6, f'({wage_cash})/100'))
    # The direct HSA deduction reduces cash exactly once. It does not change
    # the payroll wages used for this earned-income ceiling.
    _replace(m, 'Cash_Flow', 'X6', 'Projection!$I$6-Projection!$J$6-Projection!$K$6', f'{FEDERAL_WAGES}/100')
    for owner, column, opening, draw in (('C', 'AK', 'F', 'W'), ('D', 'AL', 'G', 'X')):
        amount = f'SUM({_quote(owner + "47")},{_quote(owner + "49")})/100'
        _replace(m, 'Roth_Access', f'{column}6', f'{opening}6-{draw}6', f'{opening}6+{amount}-{draw}6')
    _replace(m, 'Roth_Access', 'AP6', 'SUM(Y6:AB6)', f'SUM(Y6:AB6)+{roth}')
    _replace(m, 'Projection', 'BO6', 'SUM(J6:M6)', f'SUM(J6:M6)+{roth}')
    _replace(m, 'Cash_Flow', 'AG6', 'Projection!$BO$6-SUM(', f'Projection!$BO$6-{roth}-SUM(')
    _replace(m, METRICS, 'B12', 'SUM(Projection!J6:M6)', f'SUM(Projection!J6:M6)+{roth}')
    receipts = 'SUM(Cash_Flow!C6,Projection!J6:L6)'
    savings_rate = m.cells[METRICS]['B12']
    if savings_rate.count(receipts) != 2:
        raise ValueError('The first-year savings rate no longer uses the expected gross receipts.')
    m.put(METRICS, 'B12', savings_rate.replace(receipts, f'({receipts}+{roth})'))
    return {'order': plan['order'], 'column_widths': plan['column_widths']}
