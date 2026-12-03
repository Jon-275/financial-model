"""Inspect a confirmed Oregon cash path using the common trial ledger."""

from collections.abc import Callable
from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

from oregon_combined_credit_path import QUOTE as NEXT_QUOTE, SEARCH as NEXT_SEARCH
from oregon_combined_credit_quote import MAX_AMOUNT, SCALE, SHEET as FIRST_QUOTE
from oregon_combined_credit_search import SHEET as FIRST_SEARCH
from oregon_dated_settlement import Year
from oregon_shared_combined_route import ACTIVE, READY, FIRST_YEAR, Selection, _matches, _ref, _schema_check, prior_ready
from oregon_shared_marketplace_cutoff import configure as certify
from state_catalog import ORDERED_SHARED_CREDIT_TRIAL_SCHEMA as SCHEMA
from state_catalog import ORDERED_SHARED_CREDIT_UPPER_SCHEMA


DETAIL = 'Oregon Trial Detail'
_CONTROL = 'Risk_Trials!$B$3'
_FIRST_RATE = 'Market_Paths!$F$7'
_SECOND_RATE = 'Market_Paths!$F$8'
_CPI_CASE = f'{_CONTROL}=2201'
_LOSS_CASE = f'{_CONTROL}=2001'
_LOSS = 'Risk_Settings!$B$14'
_VALID = 'Risk_Trials!$C$7=1'
_POSTED = 'Market_Paths!$J$3="OK"'
_RAW_FAILURE = 'Confirm Oregon facts and choose trial 1, 2001 or 2201'
_MAX_UNITS = MAX_AMOUNT*SCALE


def _basis_points(rate: str) -> str:
    """Accept only a bounded rate represented to a whole basis point."""
    units = f'ROUND({rate}*{SCALE},0)'
    return (f'IFERROR(IF(AND(ISNUMBER({rate}),{rate}>=-1,{rate}<=1,'
            f'ABS({rate}-{units}/{SCALE})<0.000000000001),{units},""),"")')


def _scaled(units: str, factor: str) -> str:
    """Return a proved integer amount after scaling. All products fit below 2^53."""
    product = f'({units}*{factor})'
    return (f'IFERROR(IF(AND(ISNUMBER({units}),{units}>=0,{units}<={_MAX_UNITS},'
            f'MOD({product},{SCALE})=0),{product}/{SCALE},""),"")')


def _literal_number(cell: str) -> str:
    """Require a numeric input rather than an empty value or derived setting."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})))'


def _raw_amounts(
    put: Callable[[str, str], None], row: int, *, next_year: bool, year: int,
) -> tuple[str, dict[int, str]]:
    """Map exact signed starting cash amounts to the chosen trial's dated prices."""
    q = NEXT_QUOTE if next_year else FIRST_QUOTE
    s = NEXT_SEARCH if next_year else FIRST_SEARCH
    inp = lambda number: f'Trial_Inputs!$B${number}'
    primary, spouse = _ref(q,26), _ref(q,27)
    joint = f'EXACT({_ref(q,16)},"Joint")'
    first_age = f'Trial_Projection!$C${row}'
    event = f'SUMIF(Trial_Inputs!$B$75:$B$82,{year},Trial_Inputs!$C$75:$C$82)'
    raw = {
        15: (f'{inp(37)}+{event}+{inp(106)}+{inp(112)}+{inp(114)}'
             f'+IF({joint},{inp(107)}+{inp(113)}+{inp(115)},0)'),
        22: f'IF(AND({first_age}>={inp(87)},{first_age}<={inp(88)}),{inp(52)},0)',
        28: f'IF({primary}=1,{inp(106)},0)+IF({spouse}=1,{inp(107)},0)',
        29: f'IF({primary}=1,IF({spouse}=1,{inp(118)},{inp(119)}),{inp(120)})',
    }
    amounts = {}
    for line, (key, value) in enumerate(raw.items(),5):
        raw_cell, units, first, second = (f'{column}{line}' for column in 'JKLM')
        put(raw_cell,f'IF({_CPI_CASE},{value},"")')
        integer = f'ROUND({raw_cell}*{SCALE},0)'
        amount = (f'IF(AND({_matches(raw_cell,f"{integer}/{SCALE}")},'
                  f'{raw_cell}>=0,{raw_cell}<={MAX_AMOUNT}),{integer},"")')
        put(units,f'IF(ISNUMBER({raw_cell}),{amount},"")')
        put(first,_scaled(units,f'({SCALE}+$J$2)'))
        put(second,_scaled(first,f'({SCALE}+$J$3)'))
        bound = _ref(s if key == 15 else q,key)
        priced = second if next_year else first
        output = f'N{line}'
        put(output,f'IF({_CPI_CASE},IF(ISNUMBER({priced}),{priced}/{SCALE},""),{bound})')
        amounts[key] = '$' + output[0] + '$' + output[1:]
    # The spending input's B15 belongs to the funding sheet. The dated
    # quote's B15 remains its original signed calendar year.
    return amounts.pop(15), amounts


def _bank(model: ModuleType, year: Year, years: dict[int, Year], row: int, *, include_upper: bool) -> Selection:
    """Price the actual pre-selection trial cash with the reviewed withdrawal search."""
    selected = Selection(year.year,trial=True)
    first = year.year == FIRST_YEAR
    quote = FIRST_QUOTE if first else NEXT_QUOTE

    def put(cell: str, expression: str) -> None:
        """Write one compiler-owned trial figure."""
        model.put(selected.sheet,cell,f'={expression}')

    def signed(line: int) -> str:
        """Keep the previously confirmed household and the newly priced cash together."""
        return signed_amounts.get(line,_ref(quote,line))

    p = lambda col: f'Trial_Projection!${col}${row}'
    p0 = lambda col: f'Trial_Projection!${col}${row-1}'
    cf = lambda col: f'Trial_Cash_Flow!${col}${row}'
    h = lambda col: f'Trial_Healthcare!${col}${row}'
    market_row = row+1
    put('J2',_basis_points(_FIRST_RATE))
    put('J3',_basis_points(_SECOND_RATE))
    expenses, signed_amounts = _raw_amounts(put,row,next_year=not first,year=year.year)
    inflation = '0' if first else '$J$2'
    signed_amounts[17] = inflation
    expected_return = f'IF({_LOSS_CASE},ROUND({_LOSS}*{SCALE},0),0)' if first else '0'
    actual_return = f'Market_Paths!$AB${market_row}'
    put('J10',expected_return)
    prior = f'AND({Selection(FIRST_YEAR,trial=True).ready()},ISNUMBER({p0("BE")}))'
    expected_cpi = f'IF({_CPI_CASE},400,ROUND(Inputs!$B$14*{SCALE},0))'
    facts = {
        'year': p('B'), 'filing': p('F'), 'inflation_bps': inflation, 'owner': 'Trial_Inputs!$B$97',
        'primary_age': p('C'), 'spouse_age': p('D'), 'ordinary': signed(22),
        'primary_covered': h('U'), 'spouse_covered': h('V'),
        'premium': signed(28), 'benchmark': signed(29), 'expenses': expenses,
        'unpaid_expenses': cf('AR'), 'unpaid_tax': cf('F'), 'mandatory': p('T'), 'ira': cf('I'),
        'brokerage': cf('H'), 'basis': p0('BD'), 'carry_verified': 'FALSE()' if first else prior,
    }
    checks = (
        _POSTED, 'Trial_Inputs!$B$70=3',
        f'Market_Paths!$A${market_row}={year.year}', f'Market_Paths!$AA${market_row}=0',
        f'ISNUMBER(Market_Paths!$AC${market_row})', f'ISNUMBER(Market_Paths!$AD${market_row})',
        f'ISNUMBER({p0("BF")})', f'{p0("BF")}=0', f'ISNUMBER({p0("BG")})', f'{p0("BG")}=0',
        f'ISNUMBER({actual_return})', f'ABS({actual_return}-J10/{SCALE})<0.000000000001',
        'ISNUMBER(J2)', 'ISNUMBER(J3)', f'J2={expected_cpi}', f'J3={expected_cpi}',
        f'OR(EXACT({p("E")},"Bridge"),EXACT({p("E")},"Pre-Medicare"))',
        f'{cf("E")}=0', f'{cf("J")}=0',
        _matches(p('O'),signed(22)), _matches(cf('AB'),signed(22)),
        _matches(f'({cf("D")}-{cf("AR")})',expenses),
        _matches(h('M'),signed(28)), _matches(h('N'),signed(29)),
        _matches(h('O'),f'IF(EXACT({p("F")},"MFJ"),Tax_Tables!$C$215,Tax_Tables!$B$215)*({SCALE}+{inflation})/{SCALE}'),
        'TRUE()' if first else prior,
    )
    put('B13',f'IFERROR(AND({",".join(checks)}),FALSE())')
    model.MODULES.append(selected.sheet)
    certify(model,selected.sheet,year,years,live=facts.__getitem__,signed=signed,receipt_ready='$B$13',
            opening_spouse_age=None if first else _ref(FIRST_QUOTE,19),include_upper=include_upper,guard_unavailable=True)
    return selected


def _admit(model: ModuleType, schema: str) -> None:
    """Admit only confirmed deterministic modes before the common ledger evaluates."""
    code = _CONTROL
    choice = f'OR({code}=1,{code}=2001,{_CPI_CASE})'
    covered = ','.join(f'Inputs!$B${row}=Trial_Inputs!$B${row}' for row in (160,161,162,163))
    medical = 'OR(NOT(ISNUMBER(Inputs!$B$132)),Inputs!$B$132=Inputs!$B$14)'
    equity = ('SUM(INDEX(Asset_Allocation!$C$26:$C$48,1+9*(Inputs!$B$16-1)):'
              'INDEX(Asset_Allocation!$C$26:$C$48,2+9*(Inputs!$B$16-1)))')
    loss_duration = 'Risk_Settings!$B$5'
    loss = (f'IF({_LOSS_CASE},AND({_literal_number(loss_duration)},{loss_duration}=1,'
            f'{_literal_number(_LOSS)},{_LOSS}>=-1,{_LOSS}<=0,'
            f'GESTEP({_LOSS},ROUND({_LOSS},4)),GESTEP(ROUND({_LOSS},4),{_LOSS}),{equity}=1),TRUE())')
    checks = (
        ACTIVE, READY, _schema_check(schema), f'ISNUMBER({code})', f'NOT(_xlfn.ISFORMULA({code}))', choice,
        'Inputs!$B$129="OK"', 'Inputs!$B$130=2026', 'Inputs!$B$70=3', 'Inputs!$B$53=Inputs!$B$8+2',
        *(_literal_number(f'Risk_Settings!$B${row}') for row in (29,31,32)),
        'Risk_Settings!$B$29>=1', 'Risk_Settings!$B$29<=1000',
        'Risk_Settings!$B$29=INT(Risk_Settings!$B$29)', 'Risk_Settings!$B$31=0', 'Risk_Settings!$B$32=0',
        f'IF({_CPI_CASE},{medical},TRUE())', loss, covered,
    )
    model.put('Market_Paths','AL4',f'=IFERROR(IF(AND({",".join(checks)}),"OK","{_RAW_FAILURE}"),"{_RAW_FAILURE}")')
    model.put('Risk_Trials','A2','Enter 1, 2001 or 2201. Open Oregon Trial Detail to review the two cash years.',
              'report_caption')


def _bind_settlement(model: ModuleType, first: Selection) -> None:
    """Apply the first year return after its selected withdrawal and tax settlement."""
    current = 'Trial_Projection'
    available, used = 'BE5','W6'
    net = f'(ROUND({available}*{SCALE},0)-ROUND({used}*{SCALE},0))'
    normalized = _matches(f'({available}-{used})',f'{net}/{SCALE}')
    factor = f'({SCALE}+\'{first.sheet}\'!$J$10)'
    close = _scaled(net,factor)
    model.put(current,'BE6',
              f'=IFERROR(IF(AND({first.ready()},{normalized},ISNUMBER(\'{first.sheet}\'!$J$10)),'
              f'IF(ISNUMBER({close}),{close}/{SCALE},""),""),"")')
    settled = prior_ready(trial=True)
    # The cash certificate can pass even when the return-adjusted closing balance is unavailable.
    for sheet, columns in ((current, ('BH','BI','BJ','BN','BQ','BS')), ('Trial_Checks', ('O','X','Y'))):
        for column in columns:
            cell = f'{column}6'
            original = model.cells[sheet][cell]
            model.put(sheet,cell,f'=IF({settled},{original[1:]},"")')


def _report(model: ModuleType, first: Selection, second: Selection) -> None:
    """Show both reconciled years together and suppress a partial inspection."""
    checked = (
        _POSTED, first.ready(), second.ready(), 'Trial_Inputs!$B$70=3',
        'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$7,"OK")=3',
        'ISNUMBER(Trial_Projection!$BE$6)', 'ISNUMBER(Trial_Projection!$BE$7)',
    )
    model.put('Risk_Trials','C7',f'=IFERROR(--AND({",".join(checked)}),0)','whole')
    for sheet in ('Risk_Trials','Funding_Path_Data'):
        for cell, value in tuple(model.cells[sheet].items()):
            if cell != 'C7' and coordinate_from_string(cell)[1] == 7 and isinstance(value,str) and value.startswith('='):
                model.put(sheet,cell,f'=IF({_VALID},{value[1:]},"")')
    model.MODULES.append(DETAIL)
    model.put(DETAIL,'A1','Oregon trial cash flow','report_title')
    model.put(DETAIL,'A2','Amounts use each trial year’s prices. Saved trial batches are unavailable.',
              'report_caption')
    model.put(DETAIL,'A3','Status','label')
    precision = 'Check trial prices, exact IRA carry or withdrawal boundaries'
    model.put(DETAIL,'B3',f'=IF({_VALID},"Ready",IF({_POSTED},"{precision}",Market_Paths!$J$3))','report_caption')
    for column, (label, book, field) in zip('ABCDEFGHIJKLMNOP',(
        ('Year','Trial_Projection','B'), ('Inflation','Market_Paths','F'), ('IRA return','Market_Paths','AB'),
        ('Funding','Trial_Cash_Flow','L'), ('Brokerage draw','Trial_Projection','V'),
        ('IRA draw','Trial_Projection','W'), ('Marketplace credit','Trial_Cash_Flow','AC'),
        ('Current tax','Trial_Projection','AV'), ('Tax paid','Trial_Cash_Flow','N'),
        ('Required spending paid','Trial_Cash_Flow','P'), ('Unpaid tax','Trial_Cash_Flow','O'),
        ('Unpaid spending','Trial_Cash_Flow','Q'), ('Closing brokerage','Trial_Projection','BC'),
        ('Closing IRA','Trial_Projection','BE'),
        ('Oregon retirement credit','Trial_Cash_Flow','AX'), ('Oregon income tax','Trial_Projection','AT'),
    ),strict=True):
        model.put(DETAIL,f'{column}5',label,'header')
        for row in (6,7):
            source = row+1 if book=='Market_Paths' else row
            style = 'whole' if column=='A' else 'percent_active' if column in 'BC' else 'cents' if column!='D' else 'label'
            model.put(DETAIL,f'{column}{row}',f'=IF({_VALID},{book}!{field}{source},"")',style)


def configure(model: ModuleType, years: dict[int, Year], *, schema: str = SCHEMA) -> None:
    """Bind the common selected Trial_Funding_Calc rows to the trial certificates."""
    _admit(model,schema)
    upper = schema == ORDERED_SHARED_CREDIT_UPPER_SCHEMA
    selections = tuple(_bank(model,years[year],years,row,include_upper=upper) for row,year in enumerate((2027,2028),6))
    for cell, value in tuple(model.cells['Trial_Funding_Calc'].items()):
        if not isinstance(value,str) or not value.startswith('='):
            continue
        expression = value
        for selected in selections:
            expression = expression.replace(f"'{Selection(selected.year).sheet}'!",f"'{selected.sheet}'!")
        if expression != value:
            model.put('Trial_Funding_Calc',cell,expression)
    first, second = selections
    _bind_settlement(model,first)
    model.put('Trial_Cash_Flow','AX4','Oregon retirement-income credit','header')
    for row, selected in enumerate(selections,6):
        model.put('Trial_Cash_Flow',f'AX{row}',f'=IF({selected.ready()},{selected.work(8)},"")','cents')
    _report(model,first,second)
