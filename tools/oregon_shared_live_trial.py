"""Inspect two Oregon trial years directly from the current ordered scenario."""

from collections.abc import Callable
from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string
from openpyxl.workbook.workbook import Workbook

from oregon_combined_credit_quote import SCALE
from oregon_dated_settlement import Year
import oregon_shared_live_annual as annual
import oregon_shared_combined_route as route
from oregon_shared_marketplace_cutoff import configure as certify
from oregon_shared_probe_binding import _fixed, _same, scaled_units
from risk_engine.scenario import asset_profile_start
from state_catalog import ORDERED_SHARED_OR_KS_TRIAL_SCHEMA as SCHEMA


DETAIL = 'Oregon Trial Detail'
_CONTROL = 'Risk_Trials!$B$3'
_FIRST_RATE = 'Market_Paths!$F$7'
_SECOND_RATE = 'Market_Paths!$F$8'
_CPI = f'{_CONTROL}=2201'
_LOSS = f'{_CONTROL}=2001'
_LOSS_RATE = 'Risk_Settings!$B$14'
_POSTED = 'Market_Paths!$J$3="OK"'
_VALID = 'AND(EXACT(Inputs!$B$136,"OR"),Risk_Trials!$C$7=1)'
_FAILURE = 'Confirm both Oregon cash years and choose trial 1, 2001 or 2201'


def _basis_points(rate: str) -> str:
    """Accept a computed market rate only near an exact whole basis point."""
    units = f'ROUND({rate}*{SCALE},0)'
    return (f'IFERROR(IF(AND(ISNUMBER({rate}),{rate}>=-1,{rate}<=1,'
            f'ABS({rate}-{units}/{SCALE})<0.000000000001),{units},""),"")')


def _amounts(put: Callable[[str,str],None], year: int) -> dict[int,str]:
    """Apply each actual trial price factor to the verified live opening amounts."""
    outputs = {}
    for line, key in enumerate((22,28,29,30),5):
        opening = annual.opening_units(year,key)
        one, two, output = f'J{line+6}', f'K{line+6}', f'L{line+6}'
        put(one,f'IF(AND({_POSTED},{_CPI}),{scaled_units(opening,f"({SCALE}+$J$2)")},"")')
        put(two,scaled_units(one,f'({SCALE}+$J$3)'))
        price = one if year == route.FIRST_YEAR else two
        put(output,f'IF({_CPI},IF(ISNUMBER({price}),{price}/{SCALE},""),{annual.signed(year,key)})')
        outputs[key] = f'$L${line+6}'
    return outputs


def _bank(model: ModuleType, year: Year, years: dict[int,Year], row: int) -> route.Selection:
    """Bind the year's certified search to the actual common trial cash and price rows."""
    selected = route.Selection(year.year,trial=True)
    first = year.year == route.FIRST_YEAR

    def put(cell: str, expression: str) -> None:
        """Write a compiler-owned amount on this trial-only sheet."""
        model.put(selected.sheet,cell,f'={expression}')

    def signed(key: int) -> str:
        """Link the currently selected dated editor facts to the tested trial price."""
        return amounts.get(key,annual.signed(year.year,key))

    p = lambda key: f'Trial_Projection!${key}${row}'
    p0 = lambda key: f'Trial_Projection!${key}${row-1}'
    cash = lambda key: f'Trial_Cash_Flow!${key}${row}'
    health = lambda key: f'Trial_Healthcare!${key}${row}'
    market = row + 1
    put('J2',_basis_points(_FIRST_RATE))
    put('J3',_basis_points(_SECOND_RATE))
    amounts = _amounts(put,year.year)
    inflation = '0' if first else '$J$2'
    amounts[17] = inflation
    put('J10',f'IF({_LOSS},ROUND({_LOSS_RATE}*{SCALE},0),0)' if first else '0')
    actual_return = f'Market_Paths!$AB${market}'
    prior = route.prior_ready(trial=True)
    expected = f'IF({_CPI},400,ROUND(Inputs!$B$14*{SCALE},0))'
    expenses = signed(30)
    facts = {
        'year': p('B'), 'filing': p('F'), 'inflation_bps': inflation, 'owner': 'Trial_Inputs!$B$97',
        'primary_age': p('C'), 'spouse_age': p('D'), 'ordinary': signed(22),
        'primary_covered': health('U'), 'spouse_covered': health('V'),
        'premium': signed(28), 'benchmark': signed(29), 'expenses': expenses,
        'unpaid_expenses': cash('AR'), 'unpaid_tax': cash('F'), 'mandatory': p('T'), 'ira': cash('I'),
        'brokerage': cash('H'), 'basis': p0('BD'), 'carry_verified': 'FALSE()' if first else prior,
    }
    checks = (
        route.ACTIVE, _POSTED, 'Trial_Inputs!$B$70=3',
        f'Market_Paths!$A${market}={year.year}',f'Market_Paths!$AA${market}=0',
        f'ISNUMBER(Market_Paths!$AC${market})',f'ISNUMBER(Market_Paths!$AD${market})',
        _same(p0('BF'),'0'),_same(p0('BG'),'0'),
        f'ISNUMBER({actual_return})',f'ABS({actual_return}-J10/{SCALE})<0.000000000001',
        _same('J2',expected),_same('J3',expected),
        f'OR(EXACT({p("E")},"Bridge"),EXACT({p("E")},"Pre-Medicare"))',
        f'{cash("E")}=0',f'{cash("J")}=0',
        route._matches(p('O'),signed(22)),route._matches(cash('AB'),signed(22)),
        route._matches(f'({cash("D")}-{cash("AR")})',expenses),
        route._matches(health('M'),signed(28)),route._matches(health('N'),signed(29)),
        route._matches(health('O'),f'IF(EXACT({p("F")},"MFJ"),Tax_Tables!$C$215,Tax_Tables!$B$215)*({SCALE}+{inflation})/{SCALE}'),
        'TRUE()' if first else prior,
    )
    put('B13',f'IFERROR(AND({",".join(checks)}),FALSE())')
    model.MODULES.append(selected.sheet)
    certify(model,selected.sheet,year,years,live=facts.__getitem__,signed=signed,receipt_ready='$B$13',
            opening_spouse_age=None if first else annual.signed(route.FIRST_YEAR,19),gate_unready=True,include_upper=True)
    return selected


def _literal(cell: str) -> str:
    """Require a real numeric control entry."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})))'


def _equity(sleeve: str) -> str:
    """Use the selected retirement account's actual equity mix."""
    first, last = asset_profile_start(1), asset_profile_start(3)+4
    stride = asset_profile_start(2)-first
    block = f'Asset_Allocation!${sleeve}${first}:${sleeve}${last}'
    profile = f'{stride}*(Inputs!$B$16-1)'
    return f'SUM(INDEX({block},1+{profile}):INDEX({block},2+{profile}))'


def _admit(model: ModuleType, schema: str) -> None:
    """Use the Oregon guard only for Oregon and keep every other inspection route."""
    covered = (f'Inputs!$B${row}=Trial_Inputs!$B${row}' for row in (160,161,162,163))
    duration = 'Risk_Settings!$B$5'
    loss = (f'IF({_LOSS},AND({_literal(duration)},{_same(duration,"1")},{_literal(_LOSS_RATE)},'
            f'{_LOSS_RATE}>=-1,{_LOSS_RATE}<=0,{_fixed(_LOSS_RATE,4)},'
            f'{_same(_equity("B"),"0")},{_same(_equity("C"),"1")}),TRUE())')
    choice = ','.join(_same(_CONTROL,str(code)) for code in (1,2001,2201))
    checks = (
        route.ACTIVE,route.READY,route._schema_check(schema),_literal(_CONTROL),f'OR({choice})',
        'Inputs!$B$129="OK"','Inputs!$B$130=2026','Inputs!$B$70=3','Inputs!$B$53=Inputs!$B$8+2',
        route.Selection(2027).ready(),route.Selection(2028).ready(),
        *(_literal(f'Risk_Settings!$B${row}') for row in (29,31,32)),
        'Risk_Settings!$B$29>=1','Risk_Settings!$B$29<=1000',_fixed('Risk_Settings!$B$29',0),
        'Risk_Settings!$B$31=0','Risk_Settings!$B$32=0',loss,*covered,
    )
    paths = model.cells['Market_Paths']
    original = paths['AL4'][1:]
    check = f'IFERROR(IF(AND({",".join(checks)}),"OK","{_FAILURE}"),"{_FAILURE}")'
    if schema != SCHEMA:
        # Keep the combined Oregon and Kansas selector under Excel's formula limit.
        bank = route.Selection(route.FIRST_YEAR, trial=True).sheet
        model.put(bank, 'J4', f'={check}')
        check = f"'{bank}'!$J$4"
    model.put('Market_Paths','AL4',f'=IF({route.STATE},{check},{original})','report_caption')
    model.put('Market_Paths','J3',f'=IF({route.STATE},AL4,{paths["J3"][1:]})','report_caption')
    instructions = 'Enter 1, 2001 or 2201 and review Oregon Trial Detail.'
    original = model.cells['Risk_Trials']['A2'].replace('"','""')
    model.put('Risk_Trials','A2',f'=IF({route.STATE},"{instructions}","{original}")','report_caption')


def bind_funding_sources(model: ModuleType, selections: tuple[route.Selection, route.Selection]) -> None:
    """Point cloned funding formula references at the trial-specific banks."""
    for cell, expression in tuple(model.cells['Trial_Funding_Calc'].items()):
        if not isinstance(expression,str) or not expression.startswith('='):
            continue
        bound = expression
        for selected in selections:
            bound = bound.replace(f"'{route.Selection(selected.year).sheet}'!",f"'{selected.sheet}'!")
        if bound != expression:
            model.put('Trial_Funding_Calc',cell,bound)


def _bind(model: ModuleType, selections: tuple[route.Selection, route.Selection]) -> None:
    """Apply the selected return to the balance after withdrawal."""
    bind_funding_sources(model, selections)
    first = selections[0]
    net = f'(ROUND(BE5*{SCALE},0)-ROUND(W6*{SCALE},0))'
    normalized = route._matches('(BE5-W6)',f'{net}/{SCALE}')
    rate = f"'{first.sheet}'!$J$10"
    close = scaled_units(net,f'({SCALE}+{rate})')
    original = model.cells['Trial_Projection']['BE6'][1:]
    tested = f'IFERROR(IF(AND({first.ready()},{normalized},ISNUMBER({rate})),IF(ISNUMBER({close}),{close}/{SCALE},""),""),"")'
    model.put('Trial_Projection','BE6',f'=IF({route.STATE},{tested},{original})')
    model.put('Trial_Cash_Flow','AX4','Oregon retirement-income credit','header')
    for row, selected in enumerate(selections,6):
        model.put('Trial_Cash_Flow',f'AX{row}',f'=IF({selected.ready()},{selected.work(8)},"")','cents')
        cell = f'AM{row}'
        existing = model.cells['Trial_Cash_Flow'][cell][1:]
        closed = f'AND({selected.ready()},ISNUMBER(Trial_Projection!$BE${row}))'
        reviewed = f'IF({closed},{existing},"Review")'
        model.put('Trial_Cash_Flow',cell,
                  f'=IF(AND({route.STATE},Trial_Inputs!$B$70=3),{reviewed},{existing})')
    # Keep Oregon readiness out of every neighboring calculation.
    next_opening_ready = f'IF({route.STATE},{route.prior_ready(trial=True)},TRUE())'
    for cell in ('AH8','AI8'):
        existing = model.cells['Market_Paths'][cell][1:]
        model.put('Market_Paths',cell,f'=IF({next_opening_ready},{existing},"")')


def bind_capture(model: ModuleType, selections: tuple[route.Selection,route.Selection]) -> None:
    """Gate current capture rows on both Oregon annual settlements."""
    checks = (
        _POSTED,*(selected.ready() for selected in selections),'Trial_Inputs!$B$70=3',
        'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$7,"OK")=3',
        'ISNUMBER(Trial_Projection!$BE$6)','ISNUMBER(Trial_Projection!$BE$7)',
    )
    existing = model.cells['Risk_Trials']['C7'][1:]
    model.put('Risk_Trials','C7',f'=IF({route.STATE},IFERROR(--AND({",".join(checks)}),0),{existing})','whole')
    guard_capture_sources(model, _VALID)


def guard_capture_sources(model: ModuleType, ready: str) -> None:
    """Evaluate the current Oregon capture fields only from settled cash."""
    active = f'OR(NOT({route.STATE}),{ready})'
    # Keep both numeric validity flags (0 or 1) while withholding refused cash values.
    validity_flag = 'C7'
    for sheet in ('Risk_Trials','Funding_Path_Data'):
        for cell, value in tuple(model.cells[sheet].items()):
            if cell != validity_flag and coordinate_from_string(cell)[1] == 7 and isinstance(value,str) and value.startswith('='):
                model.put(sheet,cell,f'=IF({active},{value[1:]},"")')


def report_trial_detail(model: ModuleType, *, ready: str = _VALID) -> None:
    """Expose both verified years together without replacing neighbor reports."""
    model.MODULES.append(DETAIL)
    model.put(DETAIL,'A1','Oregon trial cash flow','report_title')
    model.put(DETAIL,'A2','Cash uses each trial year’s prices. Saved market results are unavailable.','report_caption')
    model.put(DETAIL,'A3','Status','label')
    reason = 'Check trial prices, exact IRA carry or withdrawal boundaries'
    model.put(DETAIL,'B3',f'=IF({route.STATE},IF({ready},"Ready",IF({_POSTED},"{reason}",Market_Paths!$J$3)),"Choose Oregon")',
              'report_caption')
    columns = (
        ('Year','Trial_Projection','B'),('Inflation','Market_Paths','F'),('IRA return','Market_Paths','AB'),
        ('Funding','Trial_Cash_Flow','L'),('Brokerage draw','Trial_Projection','V'),
        ('IRA draw','Trial_Projection','W'),('Marketplace credit','Trial_Cash_Flow','AC'),
        ('Current tax','Trial_Projection','AV'),('Tax paid','Trial_Cash_Flow','N'),
        ('Required spending paid','Trial_Cash_Flow','P'),('Unpaid tax','Trial_Cash_Flow','O'),
        ('Unpaid spending','Trial_Cash_Flow','Q'),('Closing brokerage','Trial_Projection','BC'),
        ('Closing IRA','Trial_Projection','BE'),('Oregon retirement credit','Trial_Cash_Flow','AX'),
        ('Oregon income tax','Trial_Projection','AT'),
    )
    for column,(label,sheet,field) in zip('ABCDEFGHIJKLMNOP',columns,strict=True):
        model.put(DETAIL,f'{column}5',label,'header')
        for row in (6,7):
            source = row+1 if sheet=='Market_Paths' else row
            style = 'whole' if column=='A' else 'percent_active' if column in 'BC' else 'label' if column=='D' else 'cents'
            model.put(DETAIL,f'{column}{row}',f'=IF({ready},{sheet}!{field}{source},"")',style)


def configure(model: ModuleType, baseline: Workbook, years: dict[int,Year], *, schema: str = SCHEMA) -> None:
    """Use the exact trial certificates and keep all saved and other-state gates."""
    _admit(model, schema)
    selections = (_bank(model,years[2027],years,6),_bank(model,years[2028],years,7))
    _bind(model,selections)
    route.withhold_incomplete(model,baseline,scope='live trial')
    bind_capture(model,selections)
    report_trial_detail(model)
