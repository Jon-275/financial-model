"""Compile a macro-free worksheet witness for dated payroll receipts."""

from calendar import month_name
from pathlib import Path

from author_model import author
from contribution_policy import HSACoverage, published_limits
from payroll_policy import (
    CaliforniaMatchSDI, FilingStatus, PayrollEarnerRequest,
    _ADDITIONAL_MEDICARE_BPS, _ADDITIONAL_MEDICARE_THRESHOLD_CENTS, _MEDICARE_BPS, _SOCIAL_SECURITY_BPS,
    published_payroll, quote_payroll_return,
)


QUOTE = 'Payroll Quote'
CALC = 'Payroll Calculation'
MONTHS = 'HSA Months'
RATES = 'Payroll Limits'
_EARLIEST = 2026
_LATEST = 2027
_BASIS_POINT_SCALE = 10_000
_OWNER_COLUMNS = 'CD'
_RATE_ROWS = {
    7: 'Regular elective deferrals',
    8: 'Annual additions',
    9: 'Maximum compensation used for a match',
    10: 'Standard catch-up',
    11: 'Age 60 to 63 catch-up',
    12: 'Prior sponsor FICA wages for Roth catch-up',
    13: 'HSA self-only',
    14: 'HSA family',
    15: 'HSA catch-up',
    16: 'Social Security wage ceiling',
    17: 'California SDI rate in basis points',
    18: 'Social Security rate in basis points',
    19: 'Medicare rate in basis points',
    20: 'Additional Medicare rate in basis points',
    21: 'Single additional Medicare threshold',
    22: 'Joint additional Medicare threshold',
}
_INPUT_ROWS = {
    15: 'Gross cash wages',
    16: 'Age at year end',
    17: '401(k) compensation',
    18: 'Maximum available pay for deferral',
    19: 'Traditional 401(k) requested',
    20: 'Roth 401(k) requested',
    21: 'Optional lower plan deferral limit',
    22: 'Optional compensation eligible for a match',
    23: 'Employer matching rate in basis points',
    24: 'Pay matched in basis points',
    25: 'Plan permits catch-up (0 or 1)',
    26: 'Plan permits Roth (0 or 1)',
    27: 'Match includes catch-up (0 or 1)',
    28: 'Prior sponsor FICA wages when required',
    29: 'California SDI on employer match (0 or 1)',
    30: 'HSA employer funding requested',
    31: 'Section 125 HSA payroll requested',
    32: 'Direct HSA contribution requested',
    33: 'Pay available for an HSA deduction',
}

# Public worksheet receipt coordinates. The calculation has its own
# labeled rows for the source limits and withdrawal/reconciliation steps.
OWNER_OUTPUTS = {
    'hsa_base': (37, 'HSA base limit'),
    'hsa_catch_up': (38, 'HSA catch-up limit'),
    'hsa_employer': (39, 'Accepted employer HSA'),
    'hsa_payroll': (40, 'Accepted Section 125 HSA'),
    'hsa_direct': (41, 'Accepted direct HSA'),
    'hsa_employer_excess': (42, 'Unaccepted employer HSA'),
    'hsa_payroll_excess': (43, 'Unaccepted Section 125 HSA'),
    'hsa_direct_excess': (44, 'Unaccepted direct HSA'),
    'traditional_regular': (46, 'Accepted regular traditional 401(k)'),
    'roth_regular': (47, 'Accepted regular Roth 401(k)'),
    'traditional_catch_up': (48, 'Accepted traditional catch-up'),
    'roth_catch_up': (49, 'Accepted Roth catch-up'),
    'traditional_excess': (50, 'Unaccepted traditional 401(k)'),
    'roth_excess': (51, 'Unaccepted Roth 401(k)'),
    'match': (52, 'Accepted employer match'),
    'match_excess': (53, 'Unaccepted employer match'),
    'annual_additions': (54, '401(k) annual additions before catch-up'),
    'federal_income_wages': (56, 'Federal income-tax wages'),
    'federal_social_security_wages': (57, 'Federal Social Security wages'),
    'federal_medicare_wages': (58, 'Federal Medicare wages'),
    'social_security_tax': (59, 'Employee Social Security tax'),
    'medicare_tax': (60, 'Employee Medicare tax'),
    'california_pit_wages': (61, 'California income-tax wages'),
    'california_sdi_wages': (62, 'California SDI wages'),
    'california_sdi_tax': (63, 'California SDI deduction'),
    'cash_before_taxes': (64, 'Wage cash before tax and direct HSA'),
}
RETURN_OUTPUTS = {
    'additional_medicare': (67, 'Additional Medicare tax for the return'),
    'federal_payroll': (68, 'Total federal employee payroll tax'),
    'california_sdi': (69, 'Total California SDI'),
    'direct_hsa': (70, 'Federal direct HSA deduction'),
    'net_cash': (71, 'Cash after payroll and contributions'),
}
_OWNER_RESULT_ROW = {
    'hsa_base': 36, 'hsa_catch_up': 37, 'hsa_employer': 38, 'hsa_payroll': 39, 'hsa_direct': 40,
    'hsa_employer_excess': 41, 'hsa_payroll_excess': 42, 'hsa_direct_excess': 43,
    'traditional_regular': 50, 'roth_regular': 51, 'traditional_catch_up': 56, 'roth_catch_up': 57,
    'traditional_excess': 58, 'roth_excess': 59, 'match': 62, 'match_excess': 63,
    'annual_additions': 64, 'federal_income_wages': 66, 'federal_social_security_wages': 68,
    'federal_medicare_wages': 67, 'social_security_tax': 69, 'medicare_tax': 70,
    'california_pit_wages': 71, 'california_sdi_wages': 72, 'california_sdi_tax': 73,
    'cash_before_taxes': 74,
}


def _rates() -> dict[str, object]:
    cells = {
        'B2': 'Published annual limits in whole cents', 'B3': RATES,
        'C6': _EARLIEST, 'D6': _LATEST,
        **{f'B{row}': label for row, label in _RATE_ROWS.items()},
        'B25': '401(k) sources', 'B26': 'HSA sources', 'B27': 'Federal payroll and HSA',
        'C27': 'IRS Publication 15', 'B28': 'Federal retirement wages',
        'C28': 'IRS retirement plan FAQ', 'B29': 'Social Security wage ceiling',
        'C29': 'SSA Contribution and Benefit Base', 'B30': 'Additional Medicare tax',
        'C30': 'IRS Tax Topic 560', 'B31': 'California SDI rate',
        'C31': 'EDD annual rates', 'B32': 'California HSA wages',
        'C32': 'EDD DE 231EB', 'B33': 'California retirement wage rules',
        'C33': 'EDD DE 231TP',
        'C25': 'IRS Notice 2025-67', 'D25': 'IRS Notice 2026-66',
        'C26': 'IRS Rev. Proc. 2025-19', 'D26': 'IRS Rev. Proc. 2026-24',
    }
    for col, year in zip(_OWNER_COLUMNS, (_EARLIEST, _LATEST), strict=True):
        limits, payroll = published_limits(year), published_payroll(year)
        values = (
            limits.elective_deferral_cents, limits.annual_additions_cents, limits.match_compensation_cents,
            limits.standard_catch_up_cents, limits.age_60_to_63_catch_up_cents, limits.prior_pay_roth_threshold_cents,
            limits.hsa_self_only_cents, limits.hsa_family_cents, 100_000,
            payroll.social_security_wage_cap_cents, payroll.california_sdi_bps,
            _SOCIAL_SECURITY_BPS, _MEDICARE_BPS, _ADDITIONAL_MEDICARE_BPS,
            _ADDITIONAL_MEDICARE_THRESHOLD_CENTS['Single'], _ADDITIONAL_MEDICARE_THRESHOLD_CENTS['MFJ'],
        )
        cells.update({f'{col}{row}': value for row, value in zip(_RATE_ROWS, values, strict=True)})
    return cells


def _owner_source(person: PayrollEarnerRequest | None, col: str) -> dict[str, object]:
    if person is None:
        return {}
    workplace, hsa = person.workplace, person.hsa
    age = workplace.age_at_year_end if workplace else hsa.age_at_year_end if hsa else 0
    values = (
        person.gross_cash_wages_cents, age,
        workplace.compensation_cents if workplace else 0,
        workplace.available_pay_cents if workplace else 0,
        workplace.traditional_requested_cents if workplace else 0,
        workplace.roth_requested_cents if workplace else 0,
        workplace.plan_regular_limit_cents if workplace else None,
        workplace.match_eligible_compensation_cents if workplace else None,
        workplace.match_rate_bps if workplace else 0,
        workplace.match_pay_share_bps if workplace else 0,
        int(workplace.catch_up_permitted) if workplace else 0,
        int(workplace.roth_permitted) if workplace else 0,
        int(workplace.match_catch_up) if workplace else 0,
        workplace.prior_sponsor_fica_wages_cents if workplace else None,
        None if person.california_match_sdi is None else int(person.california_match_sdi is CaliforniaMatchSDI.SUBJECT),
        hsa.employer_requested_cents if hsa else 0, hsa.payroll_requested_cents if hsa else 0,
        hsa.direct_requested_cents if hsa else 0, hsa.eligible_payroll_cents if hsa else 0,
    )
    return {f'{col}{row}': value for row, value in zip(_INPUT_ROWS, values, strict=True) if value is not None}


def _months(primary: PayrollEarnerRequest, spouse: PayrollEarnerRequest | None) -> dict[str, object]:
    cells = {
        'B2': 'Confirmed HSA eligibility by month', 'B3': MONTHS,
        'B5': 'Enter 0 for ineligible, 1 for self-only or 2 for family.',
        'B7': 'Month', 'C7': 'Primary', 'D7': 'Spouse', 'E7': 'Shared family month',
        'F7': 'Primary individual tier', 'G7': 'Spouse individual tier',
    }
    codes = {None: 0, HSACoverage.SELF_ONLY: 1, HSACoverage.FAMILY: 2}
    for col, owner in zip(_OWNER_COLUMNS, (primary, spouse), strict=True):
        if owner is not None:
            tiers = [codes[item.eligible_coverage] for item in owner.hsa.months] if owner.hsa else [0] * 12
            cells.update({f'{col}{row}': value for row, value in enumerate(tiers, 8)})
    for row in range(8, 20):
        cells.update({
            f'B{row}': month_name[row - 7],
            f'E{row}': f'=--AND(\'{QUOTE}\'!$C$6="Joint",C{row}>0,D{row}>0,OR(C{row}=2,D{row}=2))',
            f'F{row}': f'=IF(E{row}=1,0,C{row})',
            f'G{row}': f'=IF(OR(E{row}=1,\'{QUOTE}\'!$C$6="Single"),0,D{row})',
        })
    return cells


def _source_check(col: str) -> str:
    # Numeric and blank are different at the source. Optional worksheet
    # terms 21/22/28/29 receive their own confirmation on the owning row.
    numeric = tuple(range(15, 21)) + tuple(range(23, 28)) + tuple(range(30, 34))
    references = [f"'{QUOTE}'!{col}{row}" for row in numeric]
    month_range = f"'{MONTHS}'!{col}8:{col}19"
    required = 'AND(' + ','.join(
        f'IF(COUNT({ref})=1,AND({ref}>=0,INT({ref})={ref}),FALSE)' for ref in references
    ) + ')'
    optional = 'AND(' + ','.join(
        f'IF(\'{QUOTE}\'!{col}{row}="",TRUE,IF(COUNT(\'{QUOTE}\'!{col}{row})=1,'
        f'AND(\'{QUOTE}\'!{col}{row}>=0,INT(\'{QUOTE}\'!{col}{row})=\'{QUOTE}\'!{col}{row}),FALSE))'
        for row in (21, 22, 28, 29)
    ) + ')'
    return (
        f'AND({required},{optional},COUNT({month_range})=12,'
        f'COUNTIF({month_range},0)+COUNTIF({month_range},1)+COUNTIF({month_range},2)=12)'
    )


def _calculation() -> dict[str, object]:
    q = f"'{QUOTE}'!"
    h = f"'{MONTHS}'!"
    cells = {
        'B2': 'Annual payroll calculation in whole cents', 'B3': CALC,
        'B5': 'Calendar year', 'C5': f'={q}C5', 'B6': 'Filing profile', 'C6': f'={q}C6',
        **{f'B{row}': label for row, label in _RATE_ROWS.items()},
        'B25': 'Shared HSA family annual limit times eligible months', 'C25': f'=SUM({h}E8:E19)*C14',
        'B28': 'Input check by owner', 'B30': 'Source values are complete',
        'B33': 'Unrounded HSA base numerator', 'B34': 'Unrounded joint family share numerator',
        'B35': 'Eligible HSA months',
        'B45': 'Pay available after Section 125 HSA', 'B47': 'Eligible 401(k) regular limit',
        'B48': 'Annual additions limit', 'B49': 'Regular deferral capacity',
        'B52': 'Traditional election available for catch-up', 'B53': 'Roth election available for catch-up',
        'B54': 'Catch-up under the age and plan rules', 'B55': 'Catch-up within available pay and election',
        'B60': 'Eligible 401(k) matching base', 'B61': 'Requested employer match',
        'B75': 'Additional Medicare tax', 'C75': f'=ROUND(MAX(0,SUM(C67:D67)-IF(C6="Joint",C22,C21))*C20/{_BASIS_POINT_SCALE},0)',
        'B76': 'Federal payroll tax', 'C76': '=SUM(C69:D70)+C75',
        'B77': 'California SDI', 'C77': '=SUM(C73:D73)',
        'B78': 'Direct HSA deduction', 'C78': '=SUM(C40:D40)',
        'B79': 'Cash after payroll and contributions', 'C79': '=SUM(C74:D74)-SUM(C76:C78)',
    }
    for row in _RATE_ROWS:
        cells[f'C{row}'] = f'=IF(C5={_EARLIEST},\'{RATES}\'!C{row},IF(C5={_LATEST},\'{RATES}\'!D{row},0))'
    for key, row in _OWNER_RESULT_ROW.items():
        cells[f'B{row}'] = OWNER_OUTPUTS[key][1]

    for col, individual in zip(_OWNER_COLUMNS, 'FG', strict=True):
        formula = lambda row: f'{q}{col}{row}'
        c = lambda row: f'{col}{row}'
        cells[c(30)] = f'={_source_check(col)}'
        month_tiers = f'{h}{individual}8:{individual}19'
        cells[c(35)] = f'=COUNTIF({h}{col}8:{col}19,">0")'
        family_share = f'{q}$C$8' if col == 'C' else f'{_BASIS_POINT_SCALE}-{q}$C$8'
        computations = {
            33: f'(COUNTIF({month_tiers},1)*$C$13+COUNTIF({month_tiers},2)*$C$14)*{_BASIS_POINT_SCALE}+{c(34)}',
            34: f'$C$25*({family_share})',
            36: f'QUOTIENT({c(33)},12*{_BASIS_POINT_SCALE})',
            37: f'IF({formula(16)}>=55,QUOTIENT({c(33)}+{c(35)}*$C$15*{_BASIS_POINT_SCALE},12*{_BASIS_POINT_SCALE})-{c(36)},0)',
            38: f'MIN({formula(30)},SUM({c(36)}:{c(37)}))',
            39: f'MIN({formula(31)},{formula(33)},SUM({c(36)}:{c(37)})-{c(38)})',
            40: f'MIN({formula(32)},SUM({c(36)}:{c(37)})-SUM({c(38)}:{c(39)}))',
            41: f'{formula(30)}-{c(38)}', 42: f'{formula(31)}-{c(39)}', 43: f'{formula(32)}-{c(40)}',
            45: f'MIN({formula(18)},{formula(15)}-{c(39)})',
            47: f'IF({formula(21)}="",$C$7,MIN({formula(21)},$C$7))',
            48: f'MIN({formula(17)},$C$8)',
            49: f'MIN({c(45)},{c(47)},{c(48)})',
            50: f'MIN({formula(19)},{c(49)})',
            51: f'MIN({formula(20)},{c(49)}-{c(50)})',
            52: f'{formula(19)}-{c(50)}', 53: f'{formula(20)}-{c(51)}',
            54: f'IF(AND({formula(25)}=1,{formula(16)}>=50),IF(AND({formula(16)}>=60,{formula(16)}<=63),$C$11,$C$10),0)',
            55: f'MIN({c(54)},{c(45)}-SUM({c(50)}:{c(51)}),SUM({c(52)}:{c(53)}))',
            56: f'IF({formula(28)}<=$C$12,MIN({c(52)},{c(55)}),0)',
            57: f'MIN({c(53)},{c(55)}-{c(56)})',
            58: f'{c(52)}-{c(56)}', 59: f'{c(53)}-{c(57)}',
            60: f'MIN(IF({formula(22)}="",{formula(17)},{formula(22)}),$C$9)',
            61: f'QUOTIENT(MIN(SUM({c(50)}:{c(51)})+IF({formula(27)}=1,SUM({c(56)}:{c(57)}),0),'
                f'QUOTIENT({c(60)}*{formula(24)},{_BASIS_POINT_SCALE}))*{formula(23)},{_BASIS_POINT_SCALE})',
            62: f'MIN({c(61)},{c(48)}-SUM({c(50)}:{c(51)}))',
            63: f'{c(61)}-{c(62)}',
            64: f'SUM({c(50)}:{c(51)})+{c(62)}',
            66: f'{c(67)}-{c(50)}-{c(56)}',
            67: f'{formula(15)}-{c(39)}',
            68: f'MIN({c(67)},$C$16)',
            69: f'ROUND({c(68)}*$C$18/{_BASIS_POINT_SCALE},0)',
            70: f'ROUND({c(67)}*$C$19/{_BASIS_POINT_SCALE},0)',
            71: f'{formula(15)}-{c(50)}-{c(56)}+{c(38)}',
            72: f'{formula(15)}+{c(38)}+IF({formula(29)}=1,{c(62)},0)',
            73: f'IF({q}$C$7=1,ROUND({c(72)}*$C$17/{_BASIS_POINT_SCALE},0),0)',
            74: f'{c(67)}-SUM({c(50)}:{c(51)})-SUM({c(56)}:{c(57)})',
        }
        for row, expression in computations.items():
            conditions = [f'{q}$C$11="Ready"', c(30)]
            if col == 'D':
                conditions.append('$C$6="Joint"')
            allowed = f'AND({",".join(conditions)})'
            cells[c(row)] = f'=IF({allowed},{expression},0)'
        raw_valid = 'AND(' + ','.join((
            f'{formula(18)}<={formula(15)}', f'{formula(18)}<={formula(17)}', f'{formula(33)}<={formula(15)}',
            f'OR({formula(22)}="",{formula(22)}<={formula(17)})',
            f'{formula(24)}<={_BASIS_POINT_SCALE}',
            f'MAX({formula(25)}:{col}27)<=1',
            f'OR({formula(29)}="",{formula(29)}<=1)',
            f'OR({formula(20)}=0,{formula(26)}=1)',
        )) + ')'
        status = (
            f'IF(NOT({c(30)}),"Confirm the owner inputs and HSA months",'
            f'IF(NOT({raw_valid}),"Check pay limits and plan settings",'
            f'IF(AND({c(55)}>0,{c(52)}>0,{formula(28)}=""),"Confirm prior sponsor wages",'
            f'IF(AND({q}$C$7=1,{c(62)}>0,{formula(29)}=""),"Confirm California SDI on the match","Ready"))))'
        )
        cells[c(28)] = f'={status}' if col == 'C' else f'=IF($C$6="Joint",{status},"")'
    return cells


def payroll_worksheet_plan(
    year: int,
    filing_status: FilingStatus,
    primary: PayrollEarnerRequest,
    *,
    spouse: PayrollEarnerRequest | None = None,
    california: bool = False,
    primary_family_share_bps: int = 5_000,
) -> dict:
    """Create a plan using confirmed facts. Python quote results are not stored."""
    quote_payroll_return(
        year, filing_status, primary, spouse=spouse, california=california,
        primary_family_share_bps=primary_family_share_bps,
    )
    case = {
        'B2': 'Annual payroll and contributions in whole cents', 'B3': QUOTE,
        'B5': 'Tax year', 'C5': year,
        'B6': 'Filing profile', 'C6': 'Joint' if filing_status == 'MFJ' else 'Single',
        'B7': 'California payroll applies (0 or 1)', 'C7': int(california),
        'B8': 'Primary family HSA share in basis points', 'C8': primary_family_share_bps,
        'B9': 'Confirm annual records (1)', 'C9': 1,
        'B10': 'Input status', 'B11': 'Year and filing check', 'C12': 'Primary', 'D12': 'Spouse',
        **{f'B{row}': label for row, label in _INPUT_ROWS.items()},
        **_owner_source(primary, 'C'), **_owner_source(spouse, 'D'),
    }
    case['C11'] = (
        f'=IF(OR(COUNT(C5)=0,AND(C5<>{_EARLIEST},C5<>{_LATEST})),"Use the published 2026 or 2027 schedule",'
        'IF(COUNT(C7:C9)<>3,"Confirm the filing and payroll inputs",'
        'IF(OR(AND(C6<>"Single",C6<>"Joint"),C7<0,C7>1,INT(C7)<>C7,'
        f'C8<0,C8>{_BASIS_POINT_SCALE},INT(C8)<>C8,C9<>1),"Confirm the filing and payroll inputs","Ready")))'
    )
    case['C10'] = (
        f'=IF(C11<>"Ready",C11,IF(\'{CALC}\'!C28<>"Ready",\'{CALC}\'!C28,'
        f'IF(C6="Joint",\'{CALC}\'!D28,"Ready")))'
    )
    for key, (row, label) in OWNER_OUTPUTS.items():
        case[f'B{row}'] = label
        for col in _OWNER_COLUMNS:
            scope = 'C7=1' if key in ('california_pit_wages', 'california_sdi_wages') else 'TRUE'
            included = 'C6="Joint"' if col == 'D' else 'TRUE'
            case[f'{col}{row}'] = f'=IF(AND($C$10="Ready",{scope},{included}),\'{CALC}\'!{col}{_OWNER_RESULT_ROW[key]},"")'
    for index, (row, label) in enumerate(RETURN_OUTPUTS.values(), 75):
        case[f'B{row}'] = label
        case[f'C{row}'] = f'=IF(C10="Ready",\'{CALC}\'!C{index},"")'
    return {
        'order': (QUOTE, MONTHS, CALC, RATES),
        'cells': {QUOTE: case, MONTHS: _months(primary, spouse), CALC: _calculation(), RATES: _rates()},
        'column_widths': {QUOTE: (2, 49, 32, 20), MONTHS: (2, 54, 16, 16, 24, 25, 25),
                          CALC: (2, 54, 26, 24), RATES: (2, 54, 28, 28)},
        'list_validations': {QUOTE: [('C6', ['Single', 'Joint'])]},
    }


def build_payroll_worksheet(destination: Path, **confirmed_inputs) -> None:
    """Export formulas with the same workbook writer used by native builders."""
    author(payroll_worksheet_plan(**confirmed_inputs), destination)
