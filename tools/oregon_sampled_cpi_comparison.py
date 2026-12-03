"""Certify Oregon funding against a live sampled inflation path."""

from types import ModuleType

from openpyxl.utils.cell import absolute_coordinate, get_column_letter

from healthcare import credit_from
from oregon_combined_credit_quote import SCALE, formulas
from oregon_combined_credit_search import EPSILON, _adapt
from oregon_dated_settlement import DATED_SCHEDULE, MARKETPLACE_BASIS, MARKETPLACE_BASIS_ADDRESS, Year
import oregon_shared_combined_route as route
import oregon_shared_live_annual as annual
from oregon_shared_probe_binding import _fixed, _same
from oregon_shared_wide_prefix import _negative, _positive, margin_floor
from state_catalog import (
    OREGON_SAMPLED_PERIODS,
    ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA, ORDERED_OREGON_COMMON_CPI_SCHEMA, ORDERED_OREGON_COMMON_MEDICARE_SCHEMA,
    ORDERED_OREGON_SAMPLED_CPI_SCHEMA,
)


SHEET = 'Oregon CPI Comparison'
AUTOMATIC_SHEET = 'Oregon CPI Funding'
BATCH_INPUTS_CELL = 'H50'
ENTRIES = ('B5','C5')
_MAX_AMOUNT = 200_000
_MAX_RANK = 500_000
_STATE_RATE = '.099'
_POSTED = 'Market_Paths!$J$3="OK"'
_TRIAL_CODE = 'Risk_Trials!$B$3'
_FLEXIBLE = (f'OR(AND({_TRIAL_CODE}>1000,{_TRIAL_CODE}<=2000),'
             f'AND({_TRIAL_CODE}>=2101,{_TRIAL_CODE}<=2113))')
_PERIODS = 'Market_Paths!$D$3'
_GUARDRAIL = tuple(f'Risk_Settings!$B${row}' for row in (6, 7, 8))
_LABELS = {
    7:'Calendar year',8:'Annual inflation',9:'Cumulative cash price factor',10:'Federal forecast factor',
    11:'Marketplace poverty guideline',12:'Ordinary cash income',13:'Covered Marketplace premium',
    14:'Marketplace benchmark premium',15:'Required bills',16:'Selected withdrawal request',17:'Brokerage withdrawal',
    18:'IRA withdrawal',19:'Marketplace premium credit',20:'Oregon retirement-income credit',
    21:'Federal income tax',22:'Oregon income tax',23:'Current tax owed',24:'Previous request margin',
    25:'Selected request margin',26:'Closing brokerage and cost basis',27:'Closing IRA',28:'Opening brokerage',
    29:'Opening IRA',30:'Unpaid tax',31:'Unpaid bills',32:'Bills paid',33:'Tax paid',
    37:'Opening unpaid tax',38:'Opening unpaid bills',39:'Funding status',
}


def _literal(cell: str) -> str:
    """Require a numeric literal at an editable control."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})))'


def _input_checks(
    schema_id: str, periods: int, *, sampled_ira: bool, selected: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Check the raw market controls before inspecting a trial selector."""
    schema = route._schema_check(schema_id)
    settings = lambda row: f'Risk_Settings!$B${row}'
    count, seed, spread, persistence, low, high = (settings(row) for row in (29,30,33,34,35,36))
    variation = settings(31)
    return_scope = f'AND({variation}>=0,{variation}<=1)' if sampled_ira else f'{variation}=0'
    window = (f'Inputs!$B$70={periods}', f'Inputs!$B$53=Inputs!$B$8+{periods - 1}')
    spread_bound = '.10'
    if sampled_ira:
        window = (f'AND(Inputs!$B$70>={periods},Inputs!$B$70<={OREGON_SAMPLED_PERIODS},'
                  'Inputs!$B$53=Inputs!$B$8+Inputs!$B$70-1)',)
        spread_bound = '0.1'
    return (
        route.ACTIVE,route.READY,schema,'Inputs!$B$129="OK"','Inputs!$B$130=2026',*window,*selected,
        *(_literal(settings(row)) for row in range(29,37)),
        _fixed(count,0),f'{count}>=1',f'{count}<=1000',_fixed(seed,0),f'{seed}>=0',f'{seed}<=4294967295',
        return_scope,f'{settings(32)}=1',f'{spread}>0',f'{spread}<={spread_bound}',
        f'{persistence}>=0',f'{persistence}<1',f'{low}>-1',f'{low}<=Inputs!$B$14',
        f'{high}>=Inputs!$B$14',f'{high}<=1',
    )


def batch_input_formula() -> str:
    """Bind the combined market inputs without requiring a selected trial."""
    context = _input_checks(ORDERED_OREGON_COMMON_MEDICARE_SCHEMA, 4, sampled_ira=True)
    basis = f'{DATED_SCHEDULE}!{absolute_coordinate(MARKETPLACE_BASIS_ADDRESS)}'
    context += (f'NOT(_xlfn.ISFORMULA({basis}))', f'EXACT({basis},"{MARKETPLACE_BASIS}")')
    return f'=IFERROR(AND({",".join(context)}),FALSE())'


def _admission(
    model: ModuleType, sheet: str, schema_id: str, *, common: bool, periods: int, sampled_ira: bool,
) -> None:
    """Admit the exact seeded market controls supported by the inspection."""
    code = 'Risk_Trials!$B$3'
    settings = lambda row: f'Risk_Settings!$B${row}'
    count = settings(29)
    selector = f'{code}<={count}'
    if sampled_ira:
        selector = (f'OR({selector},AND({code}>1000,{code}-1000<={count}),'
                    f'AND({code}>=2001,{code}<=2013),AND({code}>=2101,{code}<=2113),'
                    f'AND({code}>=2201,{code}<=2207))')
    selected = (_literal(code), _fixed(code, 0), f'{code}>=1', selector)
    checks = _input_checks(schema_id, periods, sampled_ira=sampled_ira, selected=selected)
    if sampled_ira:
        model.put(sheet, 'A50', 'Market inputs ready', 'label')
        model.put(sheet, BATCH_INPUTS_CELL, batch_input_formula())
        checks = (absolute_coordinate(BATCH_INPUTS_CELL), *selected)
        guardrail = ','.join(f'AND({_literal(cell)},{cell}>=0,{cell}<=1)' for cell in _GUARDRAIL)
        duration = settings(5)
        shocks = ','.join(f'AND({_literal(settings(row))},{settings(row)}>=-1,{settings(row)}<=1)'
                          for row in range(14, 27))
        early = f'OR(AND({code}>=2001,{code}<=2013),AND({code}>=2101,{code}<=2113))'
        checks += (f'IF({_FLEXIBLE},AND({guardrail}),TRUE())',
                   f'IF({early},AND({_literal(duration)},{_fixed(duration,0)},{duration}>=0,'
                   f'{duration}<=125,{shocks}),TRUE())')
    # Market_Paths can generate the selected tape without activating trial cash rows.
    failure = '"Choose a seeded Oregon trial and confirm both Marketplace years"'
    original = model.cells['Market_Paths']['AL4'][1:]
    model.put(sheet,'H1',f'=IFERROR(IF(AND({",".join(checks)}),"OK",{failure}),{failure})')
    model.put('Market_Paths','AL4',f'=IF({route.STATE},\'{sheet}\'!$H$1,{original})','report_caption')
    prior = model.cells['Market_Paths']['J3'][1:]
    model.put('Market_Paths','J3',f'=IF({route.STATE},AL4,{prior})','report_caption')
    active_periods = _PERIODS if sampled_ira else periods
    outcome = f"IF(AND('{sheet}'!$H$4,'{sheet}'!$P$4),{active_periods},0)" if common else '0'
    for target,cell,admitted in (('Trial_Inputs','B70',outcome),('Risk_Trials','C7','0')):
        original = model.cells[target][cell][1:]
        model.put(target,cell,f'=IF({route.STATE},{admitted},{original})','whole')
    for cell in (() if sampled_ira else ('AH7','AH8','AI7','AI8')):
        original = model.cells['Market_Paths'][cell][1:]
        model.put('Market_Paths',cell,f'=IF({route.STATE},"",{original})')


def _observations(periods: int, *, sampled_ira: bool) -> str:
    """Cross-check actual CPI, cash, healthcare and tax prices before any quote."""
    market = lambda column,row: f'Market_Paths!${column}${row}'
    r1,r2 = (market('F',row) for row in (7,8))
    checks = [_POSTED]
    if not sampled_ira:
        checks.append(f'ABS({r1}-{r2})>{EPSILON}')
    horizon = (f'AND({_PERIODS}>=Inputs!$B$70,{_PERIODS}<={OREGON_SAMPLED_PERIODS})' if sampled_ira
               else f'{_PERIODS}={periods}')
    checks.append(horizon)
    for row,year in ((7,2027),(8,2028)):
        rate = market('F',row)
        factor = f'(1+{r1})' if row==7 else f'(1+{r1})*(1+{r2})'
        lower_bound = f'{rate}>-1' if sampled_ira else f'{rate}>=0'
        checks.extend((f'{market("A",row)}={year}',f'_xlfn.ISFORMULA({rate})',f'ISNUMBER({rate})',
                       lower_bound,f'{rate}<=0.05'))
        unchanged = ('AA','AC','AD') if sampled_ira else ('AA','AB','AC','AD','AE')
        checks.extend(_same(market(column,row),'0') for column in unchanged)
        if sampled_ira:
            checks.append(ira_observation(market('AB',row)))
        checks.extend(route._matches(market(column,row),f'({factor})') for column in 'GIJ')
    return f'IFERROR(AND({",".join(checks)}),FALSE())'


def medical_floor(index: str) -> str:
    """Price the common retirement medical stresses using the actual medical index."""
    return f'(IF({_TRIAL_CODE}=2206,18000,IF({_TRIAL_CODE}=2207,25000,0))*{index})'


def _unused_account_returns(model: ModuleType) -> None:
    """Keep absent Roth and HSA sleeves inactive during the lower-return stress."""
    for row in range(7, 7 + OREGON_SAMPLED_PERIODS - 1):
        for column in ('AC', 'AD'):
            address = f'{column}{row}'
            original = model.cells['Market_Paths'][address][1:]
            model.put('Market_Paths', address, f'=IF(AND({route.STATE},{_TRIAL_CODE}=2205),0,{original})')


def ira_observation(cell: str) -> str:
    """Use a signed return from the original market formula within the verified range."""
    return f'AND(_xlfn.ISFORMULA({cell}),ISNUMBER({cell}),{cell}>=-1,{cell}<=1)'


def _configure_sampled_spending(model: ModuleType, sheet: str) -> None:
    """Compare verified opening balances before connecting the cut to the common ledger."""
    trigger, cut, share = _GUARDRAIL
    for market, control, prior in ((7, 'H', ''), (8, 'P', 'H'), (9, 'V', 'P')):
        planned = f'Projection!$BH${market - 2}'
        threshold = f'{control}34'
        ready = '$H$36' if not prior else f'AND($H$36,{prior}4)'
        model.put(sheet, threshold, f'=IF(AND({ready},ISNUMBER({planned})),{planned}*{trigger},"")')
        if prior:
            current = f'({prior}26+{prior}27)'
            separated = f'OR({threshold}=0,ABS({current}-{threshold})>{EPSILON})'
            amount = f'Inputs!$B$37*Market_Paths!$G${market}*{cut}*{share}'
            applied = f'IF(AND(ISNUMBER({threshold}),{separated}),IF({current}<{threshold},{amount},0),"")'
        else:
            # Both policies begin with the same assets, so no valid trigger cuts year one.
            applied = '0'
        model.put(sheet, f'{control}35', f'=IFERROR(IF({ready},IF({_FLEXIBLE},{applied},0),""),"")')
        for market_column, control_row in (('AI', 34), ('AH', 35), ('AE', 35)):
            address = f'{market_column}{market}'
            previous = model.cells['Market_Paths'][address][1:]
            target = absolute_coordinate(f'{control}{control_row}')
            model.put('Market_Paths', address,
                      f'=IF({route.STATE},\'{sheet}\'!{target},{previous})', 'money')


def _quote(
    model: ModuleType, years: dict[int,Year], year: Year, control: str, column: str, request: str,
    *, sheet: str, reachable: str | None = None,
) -> None:
    """Price one dollar request without fitting CPI or money to the fixed policy lattice."""
    ref = lambda row: f'{column}{row}'
    source = lambda row: f'{control}{row}'
    joint = 'EXACT(Inputs!$B$137,"Joint")'
    facts = {
        15:str(year.year),16:f'IF({joint},"Joint","Single")',
        **{row:annual.signed(year.year,row) for row in (18,19,20)},
        22:source(12),23:f'IF({ref(1)}={source(28)}+{source(29)},{source(29)},MAX(0,{ref(1)}-{ref(2)}))',
        28:source(13),29:source(14),36:source(10),
        6:f'SUM({ref(22)},{ref(23)})',
        7:credit_from(ref(6),ref(28),ref(29),source(11),ref(15)),
        1:request,2:f'MIN({ref(1)},{source(28)})',
        3:f'{ref(22)}+{ref(1)}+{ref(7)}-{source(15)}-{source(38)}-{ref(11)}-{source(37)}',
    }
    reused = {row:_adapt(formula,ref) for row,(_,formula) in formulas(years).items()
              if row not in (34,35,49)}
    for row,expression in (reused|facts).items():
        guard = source(3)
        if reachable is not None:
            guard = f'AND({guard},{reachable})' if row==1 else f'ISNUMBER({ref(1)})'
        model.put(sheet,ref(row),f'=IF({guard},{expression},"")')


def _region(year: Year, zero: str, chosen: str, fpl: str) -> tuple[str, ...]:
    """Prove a single continuous region over the complete reachable prefix."""
    joint = 'EXACT(Inputs!$B$137,"Joint")'
    first_agi,last_agi = f'{zero}6',f'{chosen}6'
    max_agi = ','.join([
        f'IF({joint},{year.schedule(f"C{row}")},{year.schedule(f"B{row}")})' for row in range(13,18)
    ]+[f'IF({joint},{year.schedule("D9")},{year.schedule("D8")})'])
    checks = [
        f'{first_agi}>1.33*{fpl}+{EPSILON}', f'{last_agi}<4*{fpl}-{EPSILON}',
        f'{last_agi}<MIN({max_agi})-{EPSILON}',f'GESTEP({last_agi},{first_agi})',
        f'GESTEP({chosen}45,{zero}45)',
    ]
    # Below the checked AGI reductions, the federal tax and credit slope
    # is less than one. Oregon taxable income cannot reverse inside this span.
    for row in range(21,24):
        edge=f'IF({joint},{year.schedule(f"A{row+6}")},{year.schedule(f"A{row}")})'
        checks.append(f'OR({chosen}45<{edge}-{EPSILON},{zero}45>{edge}+{EPSILON})')
    rates = ','.join(year.schedule(f'D{row}') for row in (*range(21,25),*range(27,31)))
    checks.extend((f'COUNT({rates})=8',f'MIN({rates})>=0',f'MAX({rates})<={_STATE_RATE}'))
    return tuple(checks)


def _zero_marketplace_request(zero: str, guideline: str) -> str:
    """At a fully funded zero draw, certify the point without crossing another quote band."""
    distances = (f'ABS({zero}6-{factor}*{guideline})>{EPSILON}' for factor in ('1', '1.33', '4'))
    return f'AND(ISNUMBER({zero}6),{",".join(distances)})'


def _automatic(
    model: ModuleType, sheet: str, years: dict[int,Year], policy: Year, control: str, zero: str,
    *, allow_zero_point: bool = False,
) -> tuple[str,str,str]:
    """Prove the earliest funded request or the exact best shortfall."""
    def put(cell: str, expression: str) -> None:
        """Write a search control formula on the separately identified sheet."""
        model.put(sheet,cell,f'={expression}')

    upper_rank, certified, first_cent, has_broker, selected, preceding = (f'{control}{row}' for row in range(40,46))
    bank, capacity, ready = f'{control}28',f'({control}28+{control}29)',f'{control}3'
    start = 23 if policy.year==2027 else 45
    upper = get_column_letter(start)
    # Leave a full price-error gap below the true liquidation endpoint.
    put(upper_rank,f'IF({ready},MAX(0,MIN({_MAX_RANK},INT(({capacity}-2*{EPSILON})*100))),"")')
    within = f'IF({ready},AND({upper_rank}>0,{upper_rank}/100<{capacity}-{EPSILON}),FALSE())'
    _quote(model,years,policy,control,upper,f'{upper_rank}/100',sheet=sheet,reachable=within)
    regime = ','.join(_region(policy,zero,upper,f'{control}11'))
    put(certified,f'IFERROR(AND({within},{_negative(f"{zero}3")},{_positive(f"{upper}3")},{regime}),FALSE())')
    low,high,previous = '0',upper_rank,certified
    # Each useful probe preserves one negative and one positive integer rank.
    for index in range(_MAX_RANK.bit_length()):
        col = get_column_letter(start+1+index)
        a,b,mid,ok = (f'{col}{row}' for row in (51,52,53,54))
        put(a,f'IF({previous},{low},"")')
        put(b,f'IF({previous},{high},"")')
        put(mid,f'IF({previous},IF({b}-{a}>1,INT(({a}+{b})/2),""),"")')
        _quote(model,years,policy,control,col,f'{mid}/100',sheet=sheet,reachable=f'ISNUMBER({mid})')
        positive,negative = _positive(f'{col}3'), _negative(f'{col}3')
        put(ok,f'IFERROR(IF({previous},IF(ISNUMBER({mid}),OR({positive},{negative}),{b}-{a}=1),FALSE()),FALSE())')
        low,high,previous = f'{col}55',f'{col}56',ok
        put(low,f'IF({ok},IF({negative},{mid},{a}),"")')
        put(high,f'IF({ok},IF({positive},{mid},{b}),"")')
    put(first_cent,f'IF({previous},IF({high}-{low}=1,{high}/100,""),"")')
    put(has_broker,f'IF(ISNUMBER({first_cent}),AND({bank}>0,{bank}<{first_cent}),FALSE())')
    brokerage_quote = get_column_letter(start+1+_MAX_RANK.bit_length())
    _quote(model,years,policy,control,brokerage_quote,bank,sheet=sheet,reachable=has_broker)
    up,down = _positive(f'{brokerage_quote}3'),_negative(f'{brokerage_quote}3')
    separated = (f'AND(ISNUMBER({first_cent}),OR({bank}=0,ABS({bank}-{first_cent})>{EPSILON}),'
                 f'IF({has_broker},OR({up},{down}),TRUE()))')
    zero_region = (_zero_marketplace_request(zero, f'{control}11') if allow_zero_point else
                   ','.join(_region(policy, zero, zero, f'{control}11')))
    cash_funded = f'AND({ready},{_positive(f"{zero}3")},{zero_region})'
    endpoint = get_column_letter(start + 2 + _MAX_RANK.bit_length())
    _quote(model, years, policy, control, endpoint, capacity, sheet=sheet)
    end_region = ','.join(_region(policy, zero, endpoint, f'{control}11'))
    all_short = f'AND({ready},{_negative(f"{endpoint}3")},{end_region})'
    put(selected, f'IFERROR(IF({cash_funded},0,IF({all_short},{capacity},IF({separated},IF({up},{bank},{first_cent}),""))),"")')
    earlier = f'IF(OR({cash_funded},{all_short}),0,MAX({low}/100,IF({bank}<{selected},{bank},0)))'
    put(preceding, f'IF(ISNUMBER({selected}),{earlier},"")')
    legal = f'IF(ISNUMBER({selected}),OR({cash_funded},{all_short},{selected}-{preceding}>{EPSILON}),FALSE())'
    return selected,preceding,legal


def _year(
    model: ModuleType, years: dict[int,Year], sheet: str, control: str, entry: str | None, columns: str, year: int,
    *, sampled_ira: bool,
) -> None:
    """Price, certify and carry one year using only actual state and market inputs."""
    first = year == 2027
    row = 7 if first else 8
    policy = years[year]
    ready = control+'2'
    cell = lambda line: f'{control}{line}'
    zero,prior,chosen = columns
    def put(line: int, expression: str) -> None:
        """Write one work formula without publishing the calculation early."""
        model.put(sheet,cell(line),f'={expression}')

    schedule = policy.schedule('verified')
    rank = 'TRUE()' if entry is None else f'AND({_literal(entry)},{_fixed(entry,0)},{entry}>0)'
    prior_ready = 'TRUE()' if first else 'H4'
    put(2,f'IFERROR(AND($H$36,{rank},{prior_ready},_xlfn.ISFORMULA({schedule}),{schedule}),FALSE())')
    base_fpl = 'IF(EXACT(Inputs!$B$137,"Joint"),Tax_Tables!$C$215,Tax_Tables!$B$215)'
    values={
        7:str(year),8:f'Market_Paths!$F${row}',9:f'Market_Paths!$G${row}',
        10:'1' if first else '(1+Market_Paths!$F$8)',
        11:base_fpl if first else f'{base_fpl}*(1+Market_Paths!$F$7)',
        28:'Inputs!$B$25' if first else 'H26',29:'Inputs!$B$26' if first else 'H27',
        37:'0' if first else 'H30',38:'0' if first else 'H31',
    }
    values.update({line:f'{annual.opening_units(year,key)}/{SCALE}*{cell(9)}'
                   for line,key in ((12,22),(13,28),(14,29),(15,30))})
    if sampled_ira:
        nominal_living = f'Inputs!$B$37*{cell(9)}'
        floor = medical_floor(f'Market_Paths!$I${row}')
        gross_medical = f'({values[15]}-{nominal_living})'
        values[15] = f'{nominal_living}+MAX({gross_medical},{floor})-{cell(35)}'
    for line,expression in values.items():
        put(line,f'IF({ready},{expression},"")')
    bounds = tuple(f'AND(ISNUMBER({cell(line)}),{cell(line)}>=0,{cell(line)}<={_MAX_AMOUNT})'
                   for line in (12,13,14,15,28,29,37,38))
    limit = f'{cell(28)}+{cell(29)}'
    checks = (ready,*bounds,f'{cell(13)}>0',f'{cell(14)}>0',f'{cell(15)}>={cell(13)}')
    if sampled_ira:
        checks += (f'ISNUMBER({cell(35)})',)
    if entry is not None:
        checks += (f'{entry}/100<{limit}-{EPSILON}',)
    checks += (f'{limit}<={_MAX_AMOUNT}',)
    put(3,f'IFERROR(AND({",".join(checks)}),FALSE())')
    _quote(model,years,policy,control,zero,'0',sheet=sheet)
    if entry is None:
        request,earlier,reachable = _automatic(
            model, sheet, years, policy, control, zero, allow_zero_point=sampled_ira,
        )
    else:
        request = f'{entry}/100'
        earlier = f'MAX(({entry}-1)/100,IF({cell(28)}<{entry}/100,{cell(28)},0))'
        reachable = None
    _quote(model,years,policy,control,prior,earlier,sheet=sheet,reachable=reachable)
    _quote(model,years,policy,control,chosen,request,sheet=sheet,reachable=reachable)
    later_funded = f'AND({zero}3<-{EPSILON},{prior}3<-{EPSILON})'
    first_funded = (f'IF({chosen}1=0,{prior}1=0,{later_funded})' if entry is None else later_funded)
    funded = f'AND({first_funded},{chosen}3>{EPSILON})'
    within = ','.join(_region(policy, zero, chosen, cell(11)))
    if sampled_ira:
        within = f'IF({chosen}1=0,{_zero_marketplace_request(zero,cell(11))},AND({within}))'
    proof = (cell(3), f'OR({funded},AND({chosen}1={limit},{chosen}3<-{EPSILON}))' if entry is None else funded, within)
    put(4,f'IFERROR(AND({",".join(proof)}),FALSE())')
    available = f'SUM({cell(12)},{chosen}1,{chosen}7)'
    taxes, bills = f'({cell(37)}+{chosen}11)', f'({cell(38)}+{cell(15)})'
    closing_ira = f'{cell(29)}-{chosen}23'
    if sampled_ira:
        closing_ira = f'({closing_ira})*(1+Market_Paths!$AB${row})'
    settled = {
        16:f'{chosen}1',17:f'{chosen}2',18:f'{chosen}23',19:f'{chosen}7',20:f'{chosen}8',
        21:f'{chosen}10',22:f'{chosen}9',23:f'{chosen}11',24:f'{prior}3',25:f'{chosen}3',
        26:f'{cell(28)}-{chosen}2+{available}-{cell(33)}-{cell(32)}',27:closing_ira,
        30:f'{taxes}-{cell(33)}',31:f'{bills}-{cell(32)}',32:f'MIN({bills},MAX(0,{available}-{cell(33)}))',
        33:f'MIN({taxes},{available})',39:f'IF({chosen}3>0,"Funded","Unfunded")',
    }
    for line,expression in settled.items():
        put(line,f'IF({cell(4)},{expression},"")')


def configure(
    model: ModuleType, years: dict[int,Year], *, automatic: bool = False, common: bool = False, medicare: bool = False,
) -> None:
    """Publish only the separately versioned live comparison for two certified years."""
    if margin_floor() <= 0:
        raise ValueError('The Oregon sampled CPI comparison requires increasing cash margins.')
    sheet = AUTOMATIC_SHEET if automatic else SHEET
    schema = (ORDERED_OREGON_COMMON_MEDICARE_SCHEMA if medicare else
              ORDERED_OREGON_COMMON_CPI_SCHEMA if common else
              ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA if automatic else ORDERED_OREGON_SAMPLED_CPI_SCHEMA)
    periods = 4 if medicare else 3
    model.MODULES.append(sheet)
    _admission(model, sheet, schema, common=common, periods=periods, sampled_ira=medicare)
    model.put(sheet, 'H36', f'={_observations(periods,sampled_ira=medicare)}')
    if medicare:
        _configure_sampled_spending(model, sheet)
        _unused_account_returns(model)
    _year(model,years,sheet,'H',None if automatic else 'B5','JKL',2027,sampled_ira=medicare)
    _year(model,years,sheet,'P',None if automatic else 'C5','RST',2028,sampled_ira=medicare)
    title = 'Oregon sampled inflation funding' if automatic else 'Oregon sampled inflation comparison'
    prompt = ('Review withdrawals and unpaid bills for two selected Marketplace years.' if automatic else
              'Check proposed cents for two selected Marketplace years.')
    model.put(sheet,'A1',title,'report_title')
    model.put(sheet,'A2',prompt+' Saved market risk stays unavailable.','report_caption')
    model.put(sheet,'A3','Status','label')
    good = 'AND(H4,P4,H48,P48)' if common else 'AND(H4,P4)'
    problem = 'Review the supported funding range, dates and coverage' if automatic else 'Review the proposed cents, dates and coverage'
    model.put(sheet,'B3',f'=IF({route.STATE},IF({good},"Ready","{problem}"),"Choose Oregon")','report_caption')
    model.put(sheet,'B4','2027 policy','header')
    model.put(sheet,'C4','2028 forecast','header')
    if not automatic:
        model.put(sheet,'A5','Proposed request in whole cents','label')
        for entry in ENTRIES:
            model.put(sheet,entry,'','input')
    for line,label in _LABELS.items():
        model.put(sheet,f'A{line}',label,'label')
        style = 'whole' if line==7 else 'percent_active' if line==8 else 'decimal' if line in (9,10) else 'cents'
        if automatic and line in (16,17,18,24,25,26,27,28,29):
            style = 'decimal'
        for target,control in (('B','H'),('C','P')):
            model.put(sheet,f'{target}{line}',f'=IF({good},{control}{line},"")',style)
