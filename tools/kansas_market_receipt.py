"""Bind the Kansas forecast, input facts and fiscal dates to a typed receipt."""

from types import ModuleType

from openpyxl.utils.cell import absolute_coordinate

from market_receipt_cells import literal_match, typed_formula
import state_catalog
from risk_engine.kansas_tax import KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE
from state_policy import (
    KANSAS_BROKERAGE_FACTS_ROW, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA, KANSAS_MARKET_WORKBOOK_SCHEMA, KANSAS_PLANNING_POLICY, KANSAS_PREVIEW_INPUT_ROWS,
    KANSAS_RECEIPT_PREVIEW_SCHEMA, KANSAS_STRESS_PREVIEW_SCHEMA, KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA,
    KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA, KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA,
)


SHEET = 'Kansas_Market_Receipt'
SCHEMA = 'kansas-market-receipt-v1'
VARIABLE_NATIVE_RECEIPT = 'kansas-market-receipt-v2'
SHARED_RECEIPT = 'kansas-market-receipt-shared-v2'
INVESTED_NATIVE_RECEIPT = 'kansas-market-receipt-v3'
SOCIAL_SECURITY_RECEIPT = 'kansas-market-receipt-social-security-preview-v1'
POLICY_CHECK = 'B3'
MAX_AGE = 105
OPENING_YEAR = 2026
SOURCE_YEAR = OPENING_YEAR + 1
FORECAST_BASIS = 'Hold the published 2027 Kansas amounts and rates'
FIXED_INFLATION = 'AND(ISNUMBER(Risk_Settings!$B$32),Risk_Settings!$B$32=0)'
CPI_MODE = 'AND(ISNUMBER(Risk_Settings!$B$32),OR(Risk_Settings!$B$32=0,Risk_Settings!$B$32=1))'
INVESTED_FACTS = (KANSAS_BROKERAGE_FACTS_ROW, 25, 51, 127)
INVESTED_LABEL = 'invested brokerage with matched basis'
_FIRST_HEADER = 9
_FIRST_YEAR = 16
_LAST_YEAR = _FIRST_YEAR + MAX_AGE - 1
_HOUSEHOLD_ROW = _LAST_YEAR + 1
_LIVE = 'EFGH'
_SAVED = 'JKLM'
_SOURCE = 'Q19'
_BASIS = 'Q20'
_FIGURES = {
    'single_deduction': ('Single standard deduction', KANSAS_SINGLE_AMOUNTS.standard_deduction),
    'single_age': ('Single age addition', KANSAS_SINGLE_AMOUNTS.age_addition),
    'single_exemption': ('Single personal exemption', KANSAS_SINGLE_AMOUNTS.personal_exemption),
    'single_band': ('Single first bracket limit', KANSAS_SINGLE_AMOUNTS.lower_band_limit),
    'joint_deduction': ('Joint standard deduction', KANSAS_JOINT_AMOUNTS.standard_deduction),
    'joint_age': ('Joint age addition for each filer', KANSAS_JOINT_AMOUNTS.age_addition),
    'joint_exemption': ('Joint personal exemption', KANSAS_JOINT_AMOUNTS.personal_exemption),
    'joint_band': ('Joint first bracket limit', KANSAS_JOINT_AMOUNTS.lower_band_limit),
    'lower_rate': ('First bracket rate', KANSAS_LOWER_RATE),
    'upper_rate': ('Second bracket rate', KANSAS_UPPER_RATE),
}
_ADDRESSES = dict(zip(_FIGURES, (f'Q{row}' for row in range(_FIRST_HEADER, _FIRST_HEADER + len(_FIGURES))), strict=True))


def policy_ref(key: str) -> str:
    """Point the annual quote to the same literal values recorded by the receipt."""
    return f"'{SHEET}'!{absolute_coordinate(_ADDRESSES[key])}"


def _integer(ref: str, low: str | int, high: str | int) -> str:
    """Accept a bounded number without treating text or logical values as dates."""
    return f'AND(ISNUMBER({ref}),{ref}=INT({ref}),{ref}>={low},{ref}<={high})'


def _period_matches(year: str, observed: str, source: str, basis: str, expected_basis: str) -> str:
    """Require the fiscal year and source shown in the appropriate financial ledger."""
    return (f'AND(ISNUMBER({year}),ISNUMBER({observed}),{observed}={year},'
            f'ISNUMBER({source}),{source}={absolute_coordinate(_SOURCE)},EXACT({basis},{expected_basis}))')


def invested_literal_facts() -> str:
    """Require the protected effective classification and numerics to match the selected literals."""
    chosen = 'Inputs!$B$4'
    checks = []
    for row in INVESTED_FACTS:
        raw = f'INDEX(Inputs!$D${row}:$F${row},1,{chosen})'
        effective = f'Inputs!$B${row}'
        authored = ','.join(f'_xlfn.ISFORMULA(Inputs!${column}${row})' for column in 'DEF')
        exact = (f'AND(EXACT({raw},"Yes"),EXACT({effective},"Yes"))' if row == KANSAS_BROKERAGE_FACTS_ROW
                 else f'AND(COUNT({raw},{effective})=2,{raw}>=0,ABS({raw}-{effective})=0)')
        checks.append(f'AND(NOT(CHOOSE({chosen},{authored})),{exact})')
    return 'AND(' + ','.join(checks) + ')'


def invested_native_settlement(row: int) -> str:
    """Verify the settled brokerage and selected ending carry before a trial may be captured."""
    from funding_search import ROWS, columns, detail_column
    import tax_policy

    def projection(column: str, year_row: int = row) -> str:
        """Point to the fiscal ledger rather than a saved chart or trial result."""
        return f'Trial_Projection!${column}${year_row}'

    def close(actual: str, expected: str) -> str:
        """Reconcile equivalent arithmetic without rounding the source amounts."""
        return f'ABS({actual}-({expected}))<=0.000000000001*MAX(1,ABS({actual}),ABS({expected}))'

    opening, basis = (projection(column, row - 1) for column in ('BC', 'BD'))
    draw, proceeds, interest, dividends, deposit, closing, retained_basis, carry, ca_loss, removed, added = (
        projection(column) for column in ('V', 'AE', 'AC', 'AF', 'BB', 'BC', 'BD', 'BW', 'BY', 'CE', 'CF'))
    rate = f'Market_Paths!$AA${row+1}'
    funding_column = detail_column(columns(tax_policy)['ClosingFedLoss'])
    funding = f'Trial_Funding_Calc!${funding_column}${1 + (row-5)*ROWS}'
    inputs = (opening, basis, draw, proceeds, interest, dividends, deposit, closing, retained_basis,
              carry, ca_loss, removed, added, rate, funding)
    remainder = f'MAX(0,{opening}-{draw})'
    return ('AND(' + ','.join((
        f'COUNT({",".join(inputs)})={len(inputs)}',
        f'MIN({opening},{basis},{draw},{deposit},{closing},{retained_basis},{carry},{removed},{added})>=0',
        f'{ca_loss}=0', f'ABS({carry}-{funding})=0',
        close(removed, f'IF({draw}>={opening},{basis},{draw}*({basis}/{opening}))'),
        close(proceeds, f'{draw}-{removed}'),
        close(closing, f'MAX(0,{opening}-{draw}+{deposit})*(1+{rate})'),
        close(added, f'IF({closing}>0,{deposit}+IF({opening}>0,({interest}+{dividends})*({remainder}/{opening}),0),0)'),
        close(retained_basis, f'IF({closing}>0,MAX(0,{basis}-{removed})+{added},0)'),
    )) + ')')


def configure(model: ModuleType, *, stress_end_age: str | None = None, native: bool = False,
              variable_cpi: bool = False, social_security: bool = False, shared: bool = False,
              invested_annual: bool = False, invested_trial: bool = False,
              invested_stresses: bool = False, invested_settlement: bool = False, invested: bool = False) -> None:
    """Bind the complete receipt to the applicable worksheet identity."""
    if native and stress_end_age is None:
        raise ValueError('A native Kansas receipt requires the full standard trial calendar.')
    if variable_cpi and stress_end_age is None:
        raise ValueError('Variable CPI needs the full standard trial calendar.')
    if shared and not variable_cpi:
        raise ValueError('The shared Kansas receipt requires the variable-inflation contract.')
    if ((invested_annual or invested_trial) and (native or not shared)) or (invested_annual and invested_trial):
        raise ValueError('Use one invested diagnostic in the macro-free shared preview.')
    if social_security and (native or shared or not variable_cpi):
        raise ValueError('Use Social Security in the separate annual and trial preview.')
    if invested_stresses and not invested_trial:
        raise ValueError('Invested Kansas stresses require the private shared trial diagnostic.')
    if invested_settlement and not invested_stresses:
        raise ValueError('Verify the Kansas settlement only in the full trial diagnostic.')
    if invested and not (native and variable_cpi):
        raise ValueError('Invested Kansas receipts require their dedicated native trial workbook.')
    variable_native = native and variable_cpi
    typed_cpi = variable_native or shared
    receipt_version = SHARED_RECEIPT if shared else VARIABLE_NATIVE_RECEIPT if variable_native else SCHEMA
    if invested_annual:
        receipt_version = 'kansas-invested-annual-diagnostic-v1'
    if invested_trial:
        receipt_version = 'kansas-invested-trial-diagnostic-v1'
    if invested_stresses:
        receipt_version = 'kansas-invested-stress-diagnostic-v1'
    if invested_settlement:
        from kansas_invested_settlement import trial_check
        receipt_version = 'kansas-invested-settlement-diagnostic-v1'
    if social_security:
        receipt_version = SOCIAL_SECURITY_RECEIPT
    if invested:
        receipt_version = INVESTED_NATIVE_RECEIPT
    shift = int(typed_cpi or social_security) + int(invested)
    first_year_row = _FIRST_YEAR + shift
    last_year_row = _LAST_YEAR + shift
    receipt_end = _HOUSEHOLD_ROW + shift
    model.MODULES.append(SHEET)

    def put(address: str, value: str | int | float, style: str = 'report_caption') -> None:
        """Add one protected sheet value through the existing compiler."""
        model.put(SHEET, address, value, style)

    opened, age, end = ('Inputs!$B$130', 'Inputs!$B$8', 'Inputs!$B$53')
    selected, profile, state = ('Inputs!$B$4', 'Inputs!$B$137', 'Inputs!$B$136')
    rows = state_catalog.KANSAS_CANONICAL_ROWS if shared else KANSAS_PREVIEW_INPUT_ROWS
    residence, pension = (f'Inputs!$B${row}' for row in rows)
    is_active = f'EXACT({state},"KS")'
    spouse, total_pension, pension_start, pension_end = (f'Inputs!$B${row}' for row in (9, 52, 87, 88))
    joint = f'EXACT({profile},"Joint")'
    plan_rows, trial_rows, trial_code = ('Inputs!$B$70', 'Trial_Inputs!$B$70', 'Risk_Trials!$B$3')
    source, basis = map(absolute_coordinate, (_SOURCE, _BASIS))
    base_end, stress_end, first_year = (f'{opened}+{end}-{age}', f'{opened}+{MAX_AGE}-{age}', f'{opened}+1')
    trial_end = f'IF({trial_code}=2204,{MAX_AGE},{end})'
    schema = KANSAS_RECEIPT_PREVIEW_SCHEMA
    code_ok = f'OR({trial_code}=0,{trial_code}=1,{trial_code}=2201,{trial_code}=2204)'
    fixed = ''
    if stress_end_age is not None:
        trial_end = stress_end_age
        schema = KANSAS_MARKET_WORKBOOK_SCHEMA if native else KANSAS_STRESS_PREVIEW_SCHEMA
        code_ok = 'EXACT(Market_Paths!$J$3,"OK")'
        fixed = f',{FIXED_INFLATION}'
    if variable_cpi:
        schema = KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA if variable_native else KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA
        fixed = f',{CPI_MODE}'
    if social_security:
        schema = KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA
    if shared:
        schema = state_catalog.KANSAS_WORKBOOK_SCHEMA
    if invested_annual:
        code_ok = 'FALSE()'
    if invested:
        schema = KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA
        fixed += f',{invested_literal_facts()}'
        code_ok = f'AND({code_ok},OR({trial_code}=0,EXACT(Market_Paths!$AL$7,"OK")))'
    live = f'$E${_FIRST_HEADER}:$H${receipt_end}'
    saved = f'$J${_FIRST_HEADER}:$M${receipt_end}'

    put('A1', 'Kansas market receipt diagnostic', 'detail_title')
    message = ('Review the Kansas tax figures and annual forecast dates.' if invested_annual else
               'Review the tax figures, forecast years and matching receipt. Saved market runs remain unavailable.')
    if invested_trial:
        message = 'Review the Kansas tax figures and the years in the selected trial.'
    put('A2', message)
    put('H1', receipt_version, 'note')
    for row, label in enumerate(('Policy figures verified', 'Calendar covers plan and longest trial', 'Inspected trial years',
                                 'Saved receipt status', 'Saved receipt matches'), 3):
        put(f'A{row}', label, 'label')
    for column, title in (('A', 'Fiscal year'), ('B', 'Base year verified'), ('C', 'Trial year verified'),
                          ('D', 'Receipt row matches'), ('E', 'Live receipt'), ('J', 'Saved receipt'),
                          ('P', 'Kansas published figures'), ('Q', 'Amount or rate')):
        put(f'{column}8', title, 'header')

    figure_checks = []
    for key, (label, value) in _FIGURES.items():
        cell = _ADDRESSES[key]
        label_cell = 'P' + cell[1:]
        put(label_cell, label, 'label')
        put(cell, value, 'decimal' if key.endswith('rate') else 'whole')
        number = absolute_coordinate(cell)
        label_ref = absolute_coordinate(label_cell)
        figure_checks.append(f'AND(NOT(_xlfn.ISFORMULA({label_ref})),EXACT({label_ref},"{label}"))')
        figure_checks.append(f'AND(ISNUMBER({number}),NOT(_xlfn.ISFORMULA({number})),ABS({number}-{value})=0)')
    for address, label, value in ((_SOURCE, 'Published source year', SOURCE_YEAR), (_BASIS, 'Forecast rule', FORECAST_BASIS)):
        put('P' + address[1:], label, 'label')
        put(address, value)
    policy = 'Tax_Tables!$B$275'
    markers = ((policy, KANSAS_PLANNING_POLICY.version), ('Tax_Tables!$B$266', schema),
               ('$H$1', receipt_version), (basis, FORECAST_BASIS))
    for ref, value in markers:
        figure_checks.append(f'AND(NOT(_xlfn.ISFORMULA({ref})),EXACT({ref},"{value}"))')
    figure_checks.append(f'AND(ISNUMBER({source}),NOT(_xlfn.ISFORMULA({source})),{source}={SOURCE_YEAR})')
    figures = 'IFERROR(AND(' + ','.join(figure_checks) + '),FALSE())'
    put(POLICY_CHECK, '=' + (f'IF({is_active},{figures},FALSE())' if shared else figures))

    refs = ('$H$1', selected, profile, state, policy, source, basis, residence, pension, opened, age, end,
            base_end, stress_end, first_year, str(MAX_AGE), *map(absolute_coordinate, _ADDRESSES.values()))
    if stress_end_age is not None:
        brokerage = 'invested brokerage annual forecast' if invested_annual else 'cash brokerage at cost'
        if invested_trial:
            brokerage = 'invested brokerage and signed federal loss'
        if invested:
            brokerage = INVESTED_LABEL
        refs += (f'"{brokerage}"', 'Risk_Settings!$B$32')
    if typed_cpi:
        from kansas_variable_cpi import fiscal_ready
        refs += tuple(f'Risk_Settings!$B${row}' for row in range(33, 37))
    if social_security:
        refs += ('Inputs!$B$44', 'Inputs!$B$45')
    if invested:
        refs += tuple(f'Inputs!$B${row}' for row in INVESTED_FACTS)
    for index, ref in enumerate(refs):
        typed = typed_formula(ref)
        put(f'{_LIVE[index % len(_LIVE)]}{_FIRST_HEADER + index // len(_LIVE)}',
            '=' + (f'IF({is_active},{typed},"")' if shared else typed))

    spouse_fact = f'IF({joint},{typed_formula(spouse)},"b")'
    if shared:
        put(f'A{receipt_end}', 'Household pension facts', 'label')
        for column, fact in zip(_LIVE, (spouse_fact, *map(typed_formula, (total_pension, pension_start, pension_end))),
                                strict=True):
            put(f'{column}{receipt_end}', f'=IF({is_active},{fact},"")', 'note')
    else:
        put(f'A{receipt_end}', 'Household tax facts', 'label')
        put(f'E{receipt_end}', '=' + spouse_fact, 'whole')
        for column, ref, style in (('F', total_pension, 'cents'), ('G', pension_start, 'whole'), ('H', pension_end, 'whole')):
            put(f'{column}{receipt_end}', '=' + typed_formula(ref), style)

    for row in range(_FIRST_HEADER, receipt_end + 1):
        fields = (literal_match(f'{left}{row}', f'{right}{row}') for left, right in zip(_LIVE, _SAVED, strict=True))
        style = 'note' if shared and row == receipt_end else 'report_caption'
        put(f'D{row}', '=IFERROR(AND(' + ','.join(fields) + '),FALSE())', style)
        if not first_year_row <= row <= last_year_row:
            continue
        step = row - first_year_row + 1
        projection_row = 5 + step
        year = f'$A{row}'
        expected_basis = f'IF({year}={source},"Published","Nominal forecast")'
        due = f'{opened}+{step}<={stress_end}'
        if shared:
            due = f'AND({is_active},{due})'
        put(f'A{row}', f'=IFERROR(IF({due},{opened}+{step},""),"")', 'whole')
        put(f'E{row}', f'=IF(ISNUMBER({year}),{year},"")', 'whole')
        put(f'F{row}', f'=IF(ISNUMBER({year}),{source},"")', 'whole')
        put(f'G{row}', f'=IF(ISNUMBER({year}),"t"&{expected_basis},"")')
        put(f'H{row}', f'=IF(ISNUMBER({year}),"t"&{policy},"")')
        base_year = f'Projection!$B${projection_row}'
        trial_year, market_year = f'Trial_Projection!$B${projection_row}', f'Market_Paths!$A${projection_row + 1}'
        base = _period_matches(year, base_year, f'Projection!$CJ${projection_row}',
                               f'Projection!$CI${projection_row}', expected_basis)
        trial = _period_matches(year, trial_year, f'Trial_Projection!$CM${projection_row}',
                                f'Trial_Projection!$CL${projection_row}', expected_basis)
        if typed_cpi:
            trial = f'AND({trial},{fiscal_ready(projection_row, shared=shared)})'
        if invested_settlement:
            trial = f'AND({trial},{trial_check(projection_row)})'
        if invested:
            trial = f'AND({trial},{invested_native_settlement(projection_row)})'
        put(f'B{row}', f'=IFERROR(IF(AND(ISNUMBER({year}),{year}<={base_end}),{base},{base_year}=""),FALSE())')
        put(f'C{row}', f'=IFERROR(IF({step}<{trial_rows},AND({trial},ISNUMBER({market_year}),{market_year}={year}),'
            f'AND({trial_year}="",{market_year}="")),FALSE())')

    put('B4', (f'=IFERROR(AND({POLICY_CHECK},{_integer(selected,1,3)},EXACT({state},"KS"),'
               f'OR(EXACT({profile},"Single"),{joint}),EXACT({residence},"Yes"),'
               f'ISNUMBER({pension}),{pension}>=0,{_integer(opened,OPENING_YEAR,OPENING_YEAR)},'
               f'ISNUMBER({total_pension}),{total_pension}>={pension},'
               f'{_integer(pension_start,0,125)},{_integer(pension_end,pension_start,125)},'
               f'{_integer(age,0,MAX_AGE-1)},{_integer(end,f"{age}+1",MAX_AGE)},'
               f'IF({joint},{_integer(spouse,0,f"{MAX_AGE}-({end}-{age})")},TRUE()),'
               f'EXACT(Inputs!$B$129,"OK"),{plan_rows}={end}-{age}+1,AND(B{first_year_row}:B{last_year_row}){fixed}),FALSE())'))
    put('B5', (f'=IFERROR(AND(B4,{code_ok},'
               f'ISNUMBER({trial_code}),{trial_rows}=IF({trial_code}=0,0,{trial_end}-{age}+1),'
               f'Trial_Inputs!$B$130={opened},Market_Paths!$D$3={trial_rows},AND(C{first_year_row}:C{last_year_row})),FALSE())'))
    saved_status = (f'IF(NOT(B4),"invalid",IF(COUNTA({saved})=0,"missing",'
                    f'IF(AND(D{_FIRST_HEADER}:D{receipt_end}),"matching","stale")))')
    put('B6', '=' + (f'IF({is_active},{saved_status},"inactive")' if shared else saved_status))
    put('B7', '=EXACT(B6,"matching")')
    model.native_names[SHEET] = {
        'KansasPolicyFigures': '$B$3', 'KansasReceiptCoverage': '$B$4', 'KansasTrialPolicyYears': '$B$5',
        'KansasReceiptMatches': '$B$7', 'KansasLiveReceipt': live, 'KansasSavedReceipt': saved,
    }


def shared_capture(original: str) -> str:
    """Require verified cash years for an active Kansas capture."""
    state = 'EXACT(Inputs!$B$136,"KS")'
    check = f'OR(NOT({state}),IFERROR({SHEET}!$B$5,FALSE()))'
    if not original.startswith('='):
        raise ValueError('The Kansas receipt requires an existing capture guard.')
    return f'=IF({check},{original[1:]},0)'


def shared_freshness(original: str) -> str:
    """Make an active Kansas batch stale when its fiscal receipt changes."""
    if not original.startswith('='):
        raise ValueError('The Kansas receipt requires an existing batch status.')
    return (f'=IF(AND(EXACT(Inputs!$B$136,"KS"),Z6="complete",Market_Paths!AL3="OK",'
            f'NOT(IFERROR({SHEET}!$B$7,FALSE()))),"stale",{original[1:]})')
