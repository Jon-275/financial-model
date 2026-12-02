"""Confirm Oregon Marketplace coverage in a disposable dated worksheet."""

from collections.abc import Callable
from types import ModuleType

from oregon_workbook import ACTIVE
import oregon_state_details as details
from oregon_year_context import DATED_SCHEDULE
from risk_engine.oregon_marketplace import _PUBLISHED_BANDS, _PUBLISHED_GUIDELINE
from state_catalog import OREGON_MARKETPLACE_ROWS as CONFIRMATION_ROWS


CASH_BREAKS = ('1', '1.33', '4')
# The highest derivative of the statutory MAGI times its rate is .1958 at 300%.
# The existing Oregon proof allows combined federal tax and lost PTC up to .75.
MAX_FEDERAL_SLOPE = '0.5542'
GUIDELINE_CHECK = 'B5'
CONTRIBUTION_CHECK = 'B6'


def coverage_rows(ordered: bool) -> dict[int, tuple[int, int]]:
    """Select the canonical dated rows for this workbook layout."""
    return details.COVERAGE if ordered else CONFIRMATION_ROWS


def configure_inputs(model: ModuleType, *, ordered: bool = False, editor: str | None = None,
                     policy_cells: tuple[str, str] = (GUIDELINE_CHECK, CONTRIBUTION_CHECK)) -> None:
    """Expose a literal yes or no for each selected scenario and year."""
    if ordered:
        details.configure(model.put, version=editor)
        _configure_policy_checks(model, policy_cells)
        return
    for year, rows in CONFIRMATION_ROWS.items():
        for adult, row in zip(('Primary', 'Spouse'), rows, strict=True):
            model.put('Inputs', f'A{row}', f'{adult} Marketplace eligibility in {year}', 'label')
            model.put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
            for column in 'DEF':
                model.put('Inputs', f'{column}{row}', '', 'input')
            model.put('Inputs', f'G{row}',
                      'Enter 1 if eligible all year across modeled incomes, or 0 if no credit.', 'note')
    _configure_policy_checks(model, policy_cells)


def _exact_number(cell: str, value: float) -> str:
    """Keep each sourced policy value as the original literal number."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})),GESTEP({cell},{value}),GESTEP({value},{cell}))'


def _configure_policy_checks(model: ModuleType, policy_cells: tuple[str, str]) -> None:
    """Check published literals without expanding the main scope formula."""
    tax = 'Tax_Tables!'
    guideline = (('A214', 2026), ('A215', 2027), ('B215', _PUBLISHED_GUIDELINE['Single']),
                 ('C215', _PUBLISHED_GUIDELINE['MFJ']))
    guidelines = ','.join(_exact_number(f'{tax}${address[0]}${address[1:]}', amount)
                          for address, amount in guideline)
    contributions = ','.join(_exact_number(f'{tax}${column}${row}', amount)
                             for row, band in enumerate(_PUBLISHED_BANDS, 221)
                             for column, amount in zip('ABCD', band, strict=True))
    for cell, label, literals in (
        (policy_cells[0], 'Marketplace poverty guideline verified', guidelines),
        (policy_cells[1], 'Marketplace contribution table verified', contributions),
    ):
        model.put(DATED_SCHEDULE, 'A' + cell[1:], label, 'label')
        model.put(DATED_SCHEDULE, cell, f'=IFERROR(AND({literals}),FALSE())')


def _literal_status(row: int, *, ordered: bool = False) -> str:
    """Require a literal 0 or 1 that matches its selected row."""
    if ordered:
        return f'AND({details.literal(row)},OR(B{row}=0,B{row}=1))'
    raw = f'INDEX(D{row}:F{row},1,B4)'
    return (f'AND(NOT(ISBLANK({raw})),ISNUMBER({raw}),NOT(_xlfn.ISFORMULA({raw})),'
            f'_xlfn.ISFORMULA(B{row}),B{row}={raw},OR(B{row}=0,B{row}=1))')


def scope_checks(*, ordered: bool = False, stress_coverage: bool = False,
                 policy_cells: tuple[str, str] = (GUIDELINE_CHECK, CONTRIBUTION_CHECK)) -> list[tuple[str, str]]:
    """Validate filing, year and member facts before the projection is enabled."""
    joint = 'EXACT(B137,"Joint")'
    checks = [
        (f'OR({joint},EXACT(B137,"Single"))', 'Use Single or Joint filing for this Oregon Marketplace preview'),
        ('AND(B116=0,B117=0,B14>=0)', 'Use the dated Oregon Marketplace eligibility inputs and nonnegative inflation'),
        (f'AND(_xlfn.ISFORMULA({DATED_SCHEDULE}!{policy_cells[0]}),{DATED_SCHEDULE}!{policy_cells[0]})',
         'Restore the published Marketplace poverty guideline'),
        (f'AND(_xlfn.ISFORMULA({DATED_SCHEDULE}!{policy_cells[1]}),{DATED_SCHEDULE}!{policy_cells[1]})',
         'Restore the published Marketplace contribution table'),
    ]
    if ordered:
        check = details.reference(details.POLICY_CHECK)
        checks.append((f'AND(_xlfn.ISFORMULA({check}),{check})', 'Restore the Oregon year or adult on State Details'))
    if stress_coverage:
        checks.extend((
            (f'AND(B8+3>=MIN(65,B104),OR(NOT({joint}),AND(B9>=18,B9+3>=MIN(65,B105))))',
             'Use Marketplace eligibility ending by 2028 for both adults'),
            (f'OR(B101<>1,AND(OR(B104>105,SUM(B108,B110)>0),'
             f'OR(NOT({joint}),B105=126,B105>B9+105-B8,SUM(B109,B111)>0)))',
             'Enter Medicare costs through the required stress years'),
        ))
    for offset, (primary, spouse) in enumerate(coverage_rows(ordered).values(), 1):
        primary_on, spouse_on = f'B{primary}=1', f'B{spouse}=1'
        active = 'TRUE()' if stress_coverage else f'B53>=B8+{offset}'
        confirmed = f'AND({active},OR({primary_on},{spouse_on}))'
        primary_age, spouse_age = f'B8+{offset}', f'B9+{offset}'
        spouse_raw = details.selected(spouse) if ordered else f'INDEX(D{spouse}:F{spouse},1,B4)'
        spouse_status = _literal_status(spouse, ordered=ordered)
        absent = f'AND(_xlfn.ISFORMULA(B{spouse}),B{spouse}=0,OR(ISBLANK({spouse_raw}),{spouse_status}))'
        benchmark = f'IF(AND({primary_on},{spouse_on}),B118,IF({primary_on},B119,B120))'
        checks.extend((
            (f'IF({active},{_literal_status(primary, ordered=ordered)},TRUE())',
             'Enter 0 or 1 for primary Marketplace eligibility in each active year'),
            (f'IF(AND({active},{joint}),{spouse_status},TRUE())',
             'Enter 0 or 1 for spouse Marketplace eligibility in each active year'),
            (f'IF(AND({active},NOT({joint})),{absent},TRUE())', 'Leave spouse eligibility blank or 0 for Single'),
            (f'IF({confirmed},{primary_age}>=B10,TRUE())', 'Confirm Marketplace eligibility only after retirement'),
            (f'IF({confirmed},AND(IF({primary_on},AND({primary_age}>=18,{primary_age}<65,{primary_age}<B104),TRUE()),'
             f'IF({spouse_on},AND({spouse_age}>=18,{spouse_age}<65,{spouse_age}<B105),TRUE())),TRUE())',
             'Confirm Marketplace eligibility before age 65 and before Medicare'),
            (f'IF({confirmed},AND(B101=1,IF({primary_on},AND(B102=1,B106>0),TRUE()),'
             f'IF({spouse_on},AND(B103=1,B107>0),TRUE()),{benchmark}>0),TRUE())',
             'Enter each Marketplace premium and the benchmark for the eligible adults'),
        ))
    return checks


def annual_guard(year: int, p: Callable[[str], str], h: Callable[[str], str], prior_tax_index: str,
                 *, ordered: bool = False) -> str:
    """Ensure the local ledger's coverage is ready before pricing any draw."""
    primary, spouse = (f'Inputs!$B${row}' for row in coverage_rows(ordered)[year])
    joint = f'EXACT({p("F")},"MFJ")'
    single = f'EXACT({p("F")},"Single")'
    guideline = f'IF({joint},Tax_Tables!$C$215,Tax_Tables!$B$215)*{prior_tax_index}'
    premiums = [h(column) for column in ('M', 'N', 'O')]
    numeric = ','.join(f'ISNUMBER({value})' for value in premiums)
    zeros = ','.join(f'{value}=0' for value in premiums)
    enrollment = f'IF({primary}=1,{h("F")},0)+IF({spouse}=1,{h("G")},0)'
    covered_primary = f'IF({primary}=1,AND(EXACT({h("D")},"Marketplace"),{h("W")}=0,{h("F")}>0),TRUE())'
    covered_spouse = f'IF({spouse}=1,AND(EXACT({h("E")},"Marketplace"),{h("X")}=0,{h("G")}>0),TRUE())'
    enrolled = (f'AND({covered_primary},{covered_spouse},{p("E")}<>"Working",{h("M")}={enrollment},'
                f'{h("N")}>0,{h("O")}={guideline},{h("O")}>0,{h("P")}>={h("M")},MAX({",".join(premiums)})<=10000000)')
    return (f'AND(OR({joint},AND({single},{spouse}=0)),{h("A")}={year},{h("U")}={primary},{h("V")}={spouse},'
            f'{numeric},IF(OR({primary}=1,{spouse}=1),{enrolled},AND({zeros})))')


def bind_healthcare(model: ModuleType, *, ordered: bool = False) -> None:
    """Bind the year-specific confirmation and display the selected credit once."""
    for projection_row, (primary, spouse) in enumerate(coverage_rows(ordered).values(), 6):
        for column, replacement in (
            ('U', f'Inputs!$B${primary}'),
            ('V', f'Inputs!$B${spouse}'),
            ('R', f'IF(ISNUMBER({model.cf("AC", projection_row)}),{model.cf("AC", projection_row)},"")'),
        ):
            address = f'{column}{projection_row}'
            previous = model.cells['Healthcare'][address].removeprefix('=')
            formula = f'IF({ACTIVE},{replacement},{previous})'
            model.put('Healthcare', address, model.active(projection_row, formula))
