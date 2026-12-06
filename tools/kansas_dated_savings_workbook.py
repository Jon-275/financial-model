"""Author dated Kansas payroll facts for the shared annual and trial sheets."""

from types import ModuleType

from openpyxl import Workbook

import investment_results
from contribution_policy import published_limits
from oregon_state_details import SHEET, reference, selected
from payroll_policy import (
    _ADDITIONAL_MEDICARE_BPS, _ADDITIONAL_MEDICARE_THRESHOLD_CENTS, _BASIS_POINTS,
    _MEDICARE_BPS, _SOCIAL_SECURITY_BPS, published_payroll,
)
from payroll_wage_inputs import first_year_wage_cents
from risk_engine.kansas_savings_annual import MAX_DEPOSIT_PRODUCT, PRICE_GRID_TOLERANCE, PRICE_SCALE


SCHEMA = 'retirement-risk-ordered-kansas-dated-savings-preview-v1'
HEADING = 30
ENTRY_ROWS = tuple(range(31, 39))
BASE_READY = reference('H30')
TRIAL_READY = reference('I30')
FIRST_YEAR = 6
OPENING_YEAR = 2026
WORK_YEAR = OPENING_YEAR + 1


def applies(inputs: str = 'Inputs') -> str:
    """Apply the private rules only to an active Kansas contribution election."""
    return f'AND(EXACT({inputs}!$B$136,"KS"),OR({inputs}!$B$32<>0,{inputs}!$B$33<>0))'


def _entry(row: int) -> str:
    """Select the literal in the active plan's scenario column."""
    return selected(row, sheet=SHEET, visible=row)


def _literal(row: int) -> str:
    """Require a confirmed nonnegative number and prevent formulas becoming assumptions."""
    raw = _entry(row)
    return f'AND(NOT(ISBLANK({raw})),ISNUMBER({raw}),NOT(_xlfn.ISFORMULA({raw})),{raw}>=0,{raw}=ROUND({raw},2))'


def _deposit_product(units: str, row: int) -> str:
    """Multiply the literal opening cents by the accepted integer price units."""
    return f'({units}*ROUND(100*{_entry(row)},0))'


def _deposit(units: str, row: int) -> str:
    """Round the exact positive product to cents with ties rounded up."""
    return f'INT(({_deposit_product(units, row)}+{PRICE_SCALE // 2})/{PRICE_SCALE})'


def _facts() -> str:
    """Establish owner identity, totals and covered dates before Projection may calculate."""
    household, first, second = first_year_wage_cents(lambda row: f'Inputs!$B${row}')
    single = 'EXACT(Inputs!$B$137,"Single")'
    primary, spouse = (','.join(_literal(row) for row in rows) for rows in (ENTRY_ROWS[:4], ENTRY_ROWS[4:]))
    primary_age, primary_wage, primary_employee, primary_employer = map(_entry, ENTRY_ROWS[:4])
    spouse_age, spouse_wage, spouse_employee, spouse_employer = map(_entry, ENTRY_ROWS[4:])
    spouse_blank = ','.join(f'ISBLANK({_entry(row)})' for row in ENTRY_ROWS[4:])
    return ','.join((
        f'Inputs!$B$130={OPENING_YEAR},Inputs!$B$10=Inputs!$B$8+2,Inputs!$B$53=Inputs!$B$8+2',
        'Inputs!$B$44=0,Inputs!$B$52=0,Inputs!$B$25=Inputs!$B$51',
        'Asset_Allocation!$B$104=0,Asset_Allocation!$C$104=0,Asset_Allocation!$B$105=0,Asset_Allocation!$C$105=0',
        f'Inputs!$B$8+2<72,IF({single},TRUE(),AND(Inputs!$B$9+2<72,Inputs!$B$54>=Inputs!$B$53))',
        f'{first}+{second}={household}',
        primary, f'{primary_age}=Inputs!$B$8+1,ROUND(100*{primary_wage},0)={first}',
        f'IF({single},AND({spouse_blank}),AND({spouse},{spouse_age}=Inputs!$B$9+1,'
        f'ROUND(100*{spouse_wage},0)={second}))',
        f'ROUND(100*({primary_employee}+IF({single},0,{spouse_employee})),0)=ROUND(100*Inputs!$B$32,0)',
        f'ROUND(100*({primary_employer}+IF({single},0,{spouse_employer})),0)=ROUND(100*Inputs!$B$33,0)',
    ))


def configure_facts(model: ModuleType) -> None:
    """Expose only editable entries and calculate two guarded price-specific receipts."""
    model.put(SHEET, f'A{HEADING}', 'Kansas workplace savings for 2027', 'detail_band')
    for row, adult in zip(ENTRY_ROWS, ('Primary',) * 4 + ('Spouse',) * 4, strict=True):
        field = ('Year-end age', 'Covered wages in 2027', 'Employee traditional deferral',
                 'Confirmed employer deposit')[(row - ENTRY_ROWS[0]) % 4]
        model.put(SHEET, f'A{row}', WORK_YEAR, 'whole')
        model.put(SHEET, f'B{row}', adult, 'label')
        model.put(SHEET, f'C{row}', field, 'label')
        for column in 'DEF':
            model.put(SHEET, f'{column}{row}', '', 'decimal_input')
        note = {
            'Year-end age': 'Enter the age on December 31, 2027.',
            'Covered wages in 2027': 'Confirm nominal wages before payroll deductions, rounded to cents.',
            'Employee traditional deferral': 'Enter regular deferrals in opening-year dollars.',
            'Confirmed employer deposit': 'Enter the confirmed opening-year dollars and leave rate-based matches out.',
        }[field]
        if adult == 'Spouse':
            note += ' Leave blank for Single.'
        model.put(SHEET, f'G{row}', note, 'report_caption')

    limits = published_limits(WORK_YEAR)
    payroll = published_payroll(WORK_YEAR)
    fixed_trial = ('AND(Risk_Trials!$B$3=1,COUNT(Risk_Settings!$B$31:$B$32)=2,'
                   'Risk_Settings!$B$31=0,Risk_Settings!$B$32=0)')
    for column, inputs, price in (('H', 'Inputs', '(1+Inputs!$B$14)'), ('I', 'Trial_Inputs', 'Market_Paths!$G$7')):
        solo = f'EXACT({inputs}!$B$137,"Single")'
        verified = _facts() if column == 'H' else ','.join((
            BASE_READY, f'OR({fixed_trial},Risk_Trials!$B$3=2201)',
            *tuple(f'{inputs}!$B${row}=Inputs!$B${row}' for row in (8, 9, 10, 11, 12, 13, 32, 33, 126, 130, 136, 137)),
        ))
        valid_source = f'{column}29'
        ready = f'{column}30'
        scaled = f'({price}*{PRICE_SCALE})'
        units = f'ROUND({scaled},0)'
        active_products = ','.join(_deposit_product(units, row) for row in (33, 34, 37, 38))
        grid = f'AND({units}>0,ABS({scaled}-{units})<{PRICE_GRID_TOLERANCE},MAX({active_products})<={MAX_DEPOSIT_PRODUCT})'
        model.put(SHEET, valid_source,
                  f'=IFERROR(IF({applies(inputs)},AND({verified},ISNUMBER({price}),{grid}),FALSE()),FALSE())',
                  None)
        model.put(SHEET, ready, f'=IF({valid_source},AND({column}34<={column}36,{column}35<={column}37),FALSE())',
                  None)
        for index, (wages, employee, employer) in enumerate(((32, 33, 34), (36, 37, 38))):
            gross = f'ROUND(100*{_entry(wages)},0)'
            if index:
                gross = f'IF({solo},0,{gross})'
            model.put(SHEET, f'{column}{31+index}', f'=IF({valid_source},{gross},"")', None)
            eligible = f'MIN({column}{31+index},{limits.annual_additions_cents})'
            model.put(SHEET, f'{column}{36+index}', f'=IF({valid_source},{eligible},"")', None)
            requested = _deposit(units, employee)
            confirmed = _deposit(units, employer)
            if index:
                requested, confirmed = (f'IF({solo},0,{term})' for term in (requested, confirmed))
            model.put(SHEET, f'{column}{34+index}', f'=IF({valid_source},{confirmed},"")', None)
            model.put(SHEET, f'{column}{38+index}', f'=IF({ready},MIN({requested},{limits.elective_deferral_cents},'
                      f'{eligible}-{column}{34+index}),"")', None)
        wages = tuple(f'{column}{row}' for row in (31, 32))
        fica = [
            f'ROUND(MIN({wage},{payroll.social_security_wage_cap_cents})*{_SOCIAL_SECURITY_BPS}/{_BASIS_POINTS},0)'
            f'+ROUND({wage}*{_MEDICARE_BPS}/{_BASIS_POINTS},0)' for wage in wages
        ]
        thresholds = _ADDITIONAL_MEDICARE_THRESHOLD_CENTS
        extra_threshold = f'IF({solo},{thresholds["Single"]},{thresholds["MFJ"]})'
        fica.append(f'ROUND(MAX(0,SUM({":".join(wages)})-{extra_threshold})*{_ADDITIONAL_MEDICARE_BPS}/{_BASIS_POINTS},0)')
        model.put(SHEET, f'{column}40', f'=IF({ready},{"+".join(fica)},"")', None)


def bind_projection(model: ModuleType, baseline: Workbook) -> None:
    """Publish the accepted payroll and close after growth in each shared projector."""
    rate = f'IF(E6="Working",{investment_results.reference(19)},{investment_results.reference(20)})'
    for sheet, inputs, column, growth in (
        ('Projection', 'Inputs', 'H', rate), ('Trial_Projection', 'Trial_Inputs', 'I', 'Market_Paths!$AB$7'),
    ):
        employee = f'SUM({reference(column+"38")}:{column}$39)/100'
        employer = f'SUM({reference(column+"34")}:{column}$35)/100'
        fica = f'{reference(column+"40")}/100'
        retained = f'MAX(0,BE5-W6-AA6)*(1+{growth})'
        wages = {
            'I': f'SUM({reference(column+"31")}:{column}$32)/100',
            'BT': f'{reference(column+"31")}/100',
            'BU': f'{reference(column+"32")}/100',
        }
        for field, value in {**wages, 'J': employee, 'L': employer, 'AR': fica, 'BE': f'{retained}+J6+L6'}.items():
            address = f'{field}{FIRST_YEAR}'
            prior = model.cells[sheet].get(address, baseline['Projection'][address].value)
            if not isinstance(prior, str) or not prior.startswith('='):
                raise ValueError(f'{sheet}!{address} requires the existing common projection formula.')
            # The replaced branch still uses the ordinary capacity and trial readiness.
            model.put(sheet, address, f'=IF({applies(inputs)},IF(AND({inputs}!$B$70>=2,'
                      f'{reference(column+"30")}),{value},""),{prior[1:]})')
