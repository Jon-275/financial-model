"""Confirm Single Oregon Marketplace coverage in a disposable dated worksheet."""

from collections.abc import Callable
from types import ModuleType

from oregon_workbook import ACTIVE
from risk_engine.oregon_marketplace import _PUBLISHED_BANDS, _PUBLISHED_GUIDELINE
from state_catalog import OREGON_MARKETPLACE_ROWS as CONFIRMATION_ROWS


CASH_BREAKS = ('1', '1.33', '4')
# The highest derivative of the statutory MAGI times its rate is .1958 at 300%.
# The existing Oregon proof allows combined federal tax and lost PTC up to .75.
MAX_FEDERAL_SLOPE = '0.5542'


def configure_inputs(model: ModuleType) -> None:
    """Expose a literal yes or no for each selected scenario and year."""
    for year, row in CONFIRMATION_ROWS.items():
        model.put('Inputs', f'A{row}', f'Confirmed Marketplace eligibility in {year}', 'label')
        model.put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
        for column in 'DEF':
            model.put('Inputs', f'{column}{row}', '', 'input')
        model.put('Inputs', f'G{row}',
                  'Enter 1 if eligible all year across the modeled income range, or 0 if no credit.', 'note')


def _exact_number(cell: str, value: float) -> str:
    """Keep each sourced policy value as the original literal number."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})),GESTEP({cell},{value}),GESTEP({value},{cell}))'


def scope_checks() -> list[tuple[str, str]]:
    """Validate raw inputs and the pinned policy without depending on projection cells."""
    tax = 'Tax_Tables!'
    guideline = (('A214', 2026), ('A215', 2027), ('B215', _PUBLISHED_GUIDELINE['Single']),
                 ('C215', _PUBLISHED_GUIDELINE['MFJ']))
    checks = [
        ('EXACT(B137,"Single")', 'Use Single filing for this Oregon Marketplace preview'),
        ('AND(B116=0,B117=0,B14>=0)', 'Use the dated Oregon Marketplace eligibility inputs and nonnegative inflation'),
        ('AND(' + ','.join(_exact_number(f'{tax}${address[0]}${address[1:]}', amount)
                           for address, amount in guideline) + ')',
         'Restore the published Marketplace poverty guideline'),
        ('AND(' + ','.join(_exact_number(f'{tax}${column}${row}', amount)
                           for row, band in enumerate(_PUBLISHED_BANDS, 221)
                           for column, amount in zip('ABCD', band, strict=True)) + ')',
         'Restore the published Marketplace contribution table'),
    ]
    for offset, row in enumerate(CONFIRMATION_ROWS.values(), 1):
        raw = f'INDEX(D{row}:F{row},1,B4)'
        active = f'B53>=B8+{offset}'
        confirmed = f'AND({active},B{row}=1)'
        age = f'B8+{offset}'
        checks.extend((
            (f'IF({active},AND(NOT(ISBLANK({raw})),ISNUMBER({raw}),NOT(_xlfn.ISFORMULA({raw})),'
             f'_xlfn.ISFORMULA(B{row}),B{row}={raw},OR(B{row}=0,B{row}=1)),TRUE())',
             'Enter 0 or 1 for Oregon Marketplace eligibility in each active year'),
            (f'IF({confirmed},{age}>=B10,TRUE())', 'Confirm Marketplace eligibility only after retirement'),
            (f'IF({confirmed},AND({age}>=18,{age}<65,{age}<B104),TRUE())',
             'Confirm Marketplace eligibility before age 65 and before Medicare'),
            (f'IF({confirmed},AND(B101=1,B102=1,B106>0,B119>0),TRUE())',
             'Enter the Marketplace enrollment premium and a primary-only benchmark premium'),
        ))
    return checks


def annual_guard(year: int, p: Callable[[str], str], h: Callable[[str], str], prior_tax_index: str) -> str:
    """Ensure the local ledger's coverage is ready before pricing any draw."""
    confirmed = f'Inputs!$B${CONFIRMATION_ROWS[year]}'
    guideline = f'Tax_Tables!$B$215*{prior_tax_index}'
    premiums = [h(column) for column in ('M', 'N', 'O')]
    numeric = ','.join(f'ISNUMBER({value})' for value in premiums)
    zeros = ','.join(f'{value}=0' for value in premiums)
    enrolled = (f'AND(EXACT({h("D")},"Marketplace"),{p("E")}<>"Working",{h("W")}=0,'
                f'{h("F")}>0,{h("M")}={h("F")},{h("N")}>0,{h("O")}={guideline},{h("O")}>0,'
                f'{h("P")}>={h("M")},MAX({",".join(premiums)})<=10000000)')
    return (f'AND(EXACT({p("F")},"Single"),{h("A")}={year},{h("U")}={confirmed},{h("V")}=0,'
            f'{numeric},IF({confirmed}=1,{enrolled},AND({zeros})))')


def bind_healthcare(model: ModuleType) -> None:
    """Bind the year-specific confirmation and display the selected credit once."""
    for projection_row, confirmation in enumerate(CONFIRMATION_ROWS.values(), 6):
        for column, replacement in (
            ('U', f'Inputs!$B${confirmation}'),
            ('R', f'IF(ISNUMBER({model.cf("AC", projection_row)}),{model.cf("AC", projection_row)},"")'),
        ):
            address = f'{column}{projection_row}'
            previous = model.cells['Healthcare'][address].removeprefix('=')
            formula = f'IF({ACTIVE},{replacement},{previous})'
            model.put('Healthcare', address, model.active(projection_row, formula))
