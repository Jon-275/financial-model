"""Admit current ordered Oregon facts for an exact, macro-free annual projection."""

from types import ModuleType

from openpyxl.utils.cell import get_column_letter

import input_order
from oregon_combined_credit_bound import SHEET, _Field
from oregon_combined_credit_quote import MAX_AMOUNT, SCALE
from oregon_combined_ordered_intake import _ZERO_ROWS, federal_inputs
from oregon_dated_settlement import DATED_SCHEDULE, MARKETPLACE_POLICY_CELLS, Year
from oregon_marketplace_worksheet import _exact_number
from oregon_shared_probe_binding import _fixed, _same, scaled_units
import oregon_state_details as details
from risk_engine.scenario import ASSET_ROWS, asset_profile_start
from state_catalog import (
    OREGON_SAMPLED_LAST_AGE,
    ORDERED_OREGON_AUTOMATIC_CPI_EDITOR, ORDERED_OREGON_SAMPLED_CPI_EDITOR,
    ORDERED_SHARED_CASH_SETTLEMENT_EDITOR, ORDERED_SHARED_NATIVE_SOURCE_EDITOR,
    ORDERED_SHARED_OR_KS_LIVE_EDITOR as EDITOR, ORDERED_SHARED_OR_KS_TRIAL_EDITOR,
)

FIRST_YEAR, LAST_YEAR = 2027, 2028
MEDICARE_YEAR = 2029
_INPUT = 'Inputs!$B$'
_JOINT = f'EXACT({_INPUT}137,"Joint")'
_THREE_YEARS = f'{_INPUT}53={_INPUT}8+3'
CONTINUATION = f'{_INPUT}53>={_INPUT}8+3'
_COMBINED_EDITORS = (ORDERED_SHARED_CASH_SETTLEMENT_EDITOR, ORDERED_SHARED_NATIVE_SOURCE_EDITOR)
_COMMON_CASH = (25, 26, 37, 51, 52, 106, 112, 114, 118, 119, 120)
_SPOUSE_CASH = (107, 113, 115)
_IRA_ROWS = {entry.canonical: entry.visible for entry in details.ira_entries(EDITOR)}


def _entry(row: int, *, shared: bool = False) -> str:
    """Address the physical literal rather than trusting its canonical relay."""
    address = input_order.ENTRIES[f'{"B" if shared else "D"}{row}']
    return _Field(input_order.SHEET,address,not shared).ref()


def _literal(cell: str) -> str:
    """Require a typed numeric literal."""
    return f'AND(ISNUMBER({cell}),NOT(_xlfn.ISFORMULA({cell})))'


def _linked(row: int, *, shared: bool = False) -> str:
    """Require both a literal source and its matching model relay."""
    raw, active = _entry(row,shared=shared), _INPUT + str(row)
    return f'AND({_literal(raw)},_xlfn.ISFORMULA({active}),{_same(raw,active)})'


def _whole(row: int, lower: int | str, upper: int | str, *, shared: bool = False) -> str:
    """Validate an integer selected assumption within the supported range."""
    value = _INPUT + str(row)
    return f'AND({_linked(row,shared=shared)},{_fixed(value,0)},{value}>={lower},{value}<={upper})'


def _state(row: int) -> str:
    """Preserve blanks and literal provenance in the matching editor column."""
    return details.selected(row,sheet=SHEET,visible=_IRA_ROWS.get(row))


def _ira_literal(row: int) -> str:
    """Require the typed Oregon IRA input in its versioned physical row."""
    return details.literal(row,visible=_IRA_ROWS[row])


def signed(year: int, row: int) -> str:
    """Return the bound dated field in the format used by candidate quotes."""
    if row == 19 and year == FIRST_YEAR:
        return _state(166)
    if row in (26,27):
        return _state(details.COVERAGE[year][row-26])
    column = 'B' if year == FIRST_YEAR else 'C'
    return f"'{SHEET}'!${column}${row}"


def _household(editor: str, *, medicare: bool = False, sampled_medicare: bool = False,
               allow_marketplace_only: bool = False) -> tuple[str, ...]:
    """Confirm the exact two-year retired household and payout owner."""
    p, s = _INPUT + '8', _INPUT + '9'
    raw_state, raw_filing = _entry(136), _entry(137)
    title = details.reference(f'G{_IRA_ROWS[164]}')
    identity = details.reference(details.POLICY_CHECK)
    first_end = f'{p}+3' if medicare else f'{p}+2'
    last_end = str(OREGON_SAMPLED_LAST_AGE) if sampled_medicare else first_end
    survivor = f'{_INPUT}53' if sampled_medicare else f'{p}+2'
    if editor in _COMBINED_EDITORS or allow_marketplace_only:
        first_end = f'{p}+2'
    return (
        f'AND({_whole(4,1,3,shared=True)},EXACT({raw_state},"OR"),'
        f'NOT(_xlfn.ISFORMULA({raw_state})),_xlfn.ISFORMULA({_INPUT}136))',
        f'AND(NOT(_xlfn.ISFORMULA({raw_filing})),_xlfn.ISFORMULA({_INPUT}137),'
        f'EXACT({raw_filing},{_INPUT}137),OR(EXACT({_INPUT}137,"Single"),{_JOINT}))',
        f'AND(EXACT(Inputs!$J$1,"{editor}"),NOT(_xlfn.ISFORMULA(Inputs!$J$1)),'
        f'_xlfn.ISFORMULA({identity}),{identity},EXACT({title},"{details.COMBINED_TAX_CONFIRMATION}"),'
        f'NOT(_xlfn.ISFORMULA({title})))',
        _whole(130,2026,2026,shared=True), _whole(8,18,62),
        _whole(10,18,f'{p}+1'), _whole(53,first_end,last_end),
        f'IF({_JOINT},AND({_whole(9,18,62)},{_whole(54,survivor,999)}),TRUE())',
        _whole(97,1,f'IF({_JOINT},2,1)'),
        f'AND({_ira_literal(164)},{_INPUT}164=1,{_ira_literal(167)},{_INPUT}167=1)',
        f'AND({_ira_literal(165)},{_same(_INPUT+"165",p+"+1")},'
        f'IF({_JOINT},AND({_ira_literal(166)},{_same(_INPUT+"166",s+"+1")}),ISBLANK({_state(166)})),'
        f'IF({_INPUT}97=1,{p},{s})>=59)',
    )


def _retirement_allocation(*, sampled_ira: bool = False) -> tuple[str, ...]:
    """Check zero returns and taxable yields on the assets this household actually holds."""
    first = asset_profile_start(1)
    last = asset_profile_start(3) + len(ASSET_ROWS) - 1
    stride = asset_profile_start(2) - first
    sheet = 'Asset_Allocation!'
    checks = []
    taxable_fields = 'BCDE' if sampled_ira else 'BDE'
    for sleeve, fields in (('B', taxable_fields), ('C', 'B')):
        weights = []
        for index, asset in enumerate(ASSET_ROWS, 1):
            weight = f'INDEX({sheet}${sleeve}${first}:${sleeve}${last},{index}+{stride}*({_INPUT}16-1))'
            weights.append(weight)
            zero = ','.join(_exact_number(f'{sheet}${column}${asset}',0) for column in fields)
            checks.append(f'AND({_literal(weight)},{weight}>=0,{weight}<=1,IF({weight}=0,TRUE(),AND({zero})))')
        checks.append(f'ABS(SUM({",".join(weights)})-1)<=0.000000001')
    checks.extend(_same(f'{sheet}$C${row}','0') for row in (99,100,104,105))
    return tuple(checks)


def _source_checks(editor: str, *, sampled_ira: bool = False) -> tuple[str, ...]:
    """Prove deterministic income, cash held at cost, and exact opening prices."""
    med = _entry(132,shared=True)
    expenses = (f"'{input_order.SHEET}'!$A${input_order.EXPENSE_FIRST}:"
                f'$C${input_order.EXPENSE_FIRST+7}')
    amounts = []
    for row in (*_COMMON_CASH,*_SPOUSE_CASH):
        value = _INPUT + str(row)
        check = f'AND({_linked(row)},{_fixed(value,4)},{value}>=0,{value}<={MAX_AMOUNT})'
        amounts.append(f'IF({_JOINT},{check},TRUE())' if row in _SPOUSE_CASH else check)
    selected_scope = (ORDERED_SHARED_OR_KS_TRIAL_EDITOR, ORDERED_OREGON_SAMPLED_CPI_EDITOR,
                      ORDERED_OREGON_AUTOMATIC_CPI_EDITOR)
    allocations = (_retirement_allocation(sampled_ira=sampled_ira) if sampled_ira or editor in selected_scope else
                   tuple(_exact_number(f'Asset_Allocation!${column}${row}',0) for column in 'BDE' for row in ASSET_ROWS))
    if editor in _COMBINED_EDITORS:
        allocations = (*(f'IF({_THREE_YEARS},{check},TRUE())' for check in allocations),
                       *(f'IF({_THREE_YEARS},TRUE(),{check})' for check in _retirement_allocation()))
    return (
        *(_whole(row,0,0) for row in _ZERO_ROWS),
        _whole(16,1,3),_whole(48,1,1),_whole(86,1,1),_whole(101,1,1),
        _whole(87,0,125),_whole(88,f'{_INPUT}87',125),
        _whole(131,0,0,shared=True),
        f'AND({_linked(14)},{_fixed(_INPUT+"14",4)},{_INPUT}14>=0,{_INPUT}14<=1)',
        f'OR(ISBLANK({med}),AND({_linked(132,shared=True)},{_same(med,_INPUT+"14")}))',
        f'COUNTA({expenses})=0',
        f'AND({_same(_INPUT+"25",_INPUT+"51")},{_INPUT}26>0)',
        *amounts,
        *allocations,
    )


def _coverage() -> tuple[str, ...]:
    """Validate pre-Medicare prices and two separately confirmed covered households."""
    checks = []
    for offset in (0,1):
        plan, premium, medicare = _INPUT + str(102+offset), _INPUT + str(106+offset), 104+offset
        last_age = _INPUT + str(8+offset) + '+2'
        check = (f'AND({_whole(102+offset,0,1)},{_whole(medicare,last_age+"+1",126)},'
                 f'IF({plan}=1,{premium}>0,{premium}=0))')
        checks.append(f'IF({_JOINT},{check},TRUE())' if offset else check)
    for primary, spouse in details.COVERAGE.values():
        checks.append(f'AND({details.literal(primary)},OR({_INPUT}{primary}=0,{_INPUT}{primary}=1),'
                      f'IF({_JOINT},AND({details.literal(spouse)},OR({_INPUT}{spouse}=0,{_INPUT}{spouse}=1)),'
                      f'ISBLANK({_state(spouse)})),'
                      f'OR({_INPUT}{primary}=1,{_INPUT}{spouse}=1),'
                      f'OR({_INPUT}{primary}=0,{_INPUT}102=1),OR({_INPUT}{spouse}=0,{_INPUT}103=1))')
    for pair in details.HOURS.values():
        for row in pair:
            raw = _state(row)
            checks.append(f'OR(ISBLANK({raw}),AND({details.literal(row)},{raw}=0))')
    return tuple(checks)


def _policies(years: dict[int, Year], *, through: int = LAST_YEAR) -> tuple[str, ...]:
    """Check the active dated records and the published federal worksheet inputs."""
    checks = [f'AND(_xlfn.ISFORMULA({cell}),{cell})' for cell in (
        *(years[year].schedule('verified') for year in range(FIRST_YEAR,through+1)),
        *(f'{DATED_SCHEDULE}!{cell}' for cell in MARKETPLACE_POLICY_CELLS),
    )]
    for address, value in federal_inputs().items():
        cell = f'Tax_Tables!${address[0]}${address[1:]}'
        check = (f'EXACT(_xlfn.FORMULATEXT({cell}),"{value}")' if isinstance(value,str)
                 else _exact_number(cell,value))
        checks.append(check)
    return tuple(checks)


def _medicare_inputs(*, allow_joint: bool = False) -> tuple[str, ...]:
    """Admit each confirmed age-65 enrollee and literal Medicare premium."""
    def amount(row: int, lower: str) -> str:
        """Keep the dated input literal within the verified cash scope."""
        value = _INPUT + str(row)
        return f'AND({_linked(row)},{_fixed(value,4)},{value}{lower},{value}<={MAX_AMOUNT})'

    def confirmed(row: int) -> str:
        """Require the selected adult's actual coverage confirmation."""
        return f'AND({details.literal(row)},{_INPUT}{row}=1)'

    spouse_row = details.SPOUSE_MEDICARE_ENTRY.canonical
    household = f'EXACT({_INPUT}137,"Single")'
    if allow_joint:
        married = (_whole(9,62,62),_whole(105,65,65),confirmed(spouse_row),amount(109,'>0'),amount(111,'>=0'))
        household = f'IF({_JOINT},AND({",".join(married)}),ISBLANK({_state(spouse_row)}))'
    return (
        household, _whole(8,62,62), _whole(104,65,65), confirmed(details.MEDICARE_ENTRY.canonical),
        # The first continuation keeps nonpension cash in the earlier
        # Marketplace years and makes the Medicare-year quote IRA-only.
        f'{_INPUT}88<=64',
        amount(108,'>0'), amount(110,'>=0'),
    )


def opening_units(year: int, row: int) -> str:
    """Give a trial the authored address of a verified opening-year amount."""
    column = get_column_letter(4 + 3 * (year-FIRST_YEAR))
    return f"'{SHEET}'!${column}${row}"


def _quote(model: ModuleType, year: int, ready: str) -> list[str]:
    """Price one fiscal year directly from the current household and prices."""
    offset = year - FIRST_YEAR + 1
    column = 'B' if offset == 1 else 'C'
    primary, spouse = (_INPUT + str(n) for n in details.COVERAGE[year])
    ages = f'{_INPUT}8+{offset}'
    values = {
        15: str(year), 16: f'{_INPUT}137', 17: '0' if offset == 1 else '$B$5',
        18: _state(165) if offset == 1 else f'{_state(165)}+1',
        20: f'{_INPUT}97',
    }
    if offset == 2:
        values[19] = f'IF({_JOINT},{_state(166)}+1,"")'
    for row, value in values.items():
        model.put(SHEET,f'{column}{row}',f'=IF({ready},{value},"")')
    # Combine whole $0.0001 amounts as integers before either annual index.
    def units(row: int) -> str:
        """Convert an already verified amount to its exact integer units."""
        return f'ROUND({_INPUT}{row}*{SCALE},0)'

    raw = {
        22: f'IF(AND({ages}>={_INPUT}87,{ages}<={_INPUT}88),{units(52)},0)',
        28: f'IF({primary}=1,{units(106)},0)+IF({spouse}=1,{units(107)},0)',
        29: f'IF({primary}=1,IF({spouse}=1,{units(118)},{units(119)}),{units(120)})',
        30: f'{units(37)}+{units(106)}+{units(112)}+{units(114)}'
            f'+IF({_JOINT},{units(107)}+{units(113)}+{units(115)},0)',
    }
    checks = []
    for row, expression in raw.items():
        base, first, second = (f'{get_column_letter(k+3*offset)}{row}' for k in (1,2,3))
        model.put(SHEET,base,f'=IF({ready},{expression},"")')
        model.put(SHEET,first,'='+scaled_units(base,f'({SCALE}+$B$5)'))
        model.put(SHEET,second,'='+scaled_units(first,f'({SCALE}+$B$5)'))
        priced = first if offset == 1 else second
        model.put(SHEET,f'{column}{row}',f'=IF(ISNUMBER({priced}),{priced}/{SCALE},"")')
        checks.append(f'AND(ISNUMBER({priced}),{priced}<={MAX_AMOUNT*SCALE})')
    checks.extend(f'IF(ISNUMBER({column}{row}),{column}{row}>0,FALSE())' for row in (28, 29))
    combined_income = f'{column}22+{_INPUT}25+{_INPUT}26'
    checks.append(f'IF(ISNUMBER({column}22),{combined_income}<={MAX_AMOUNT},FALSE())')
    return checks


def configure(
    model: ModuleType, years: dict[int, Year], *, editor: str = EDITOR, medicare: bool = False,
    sampled_medicare: bool = False, allow_marketplace_only: bool = False,
) -> None:
    """Route live typed facts without any staged or refresh-dependent worksheet."""
    model.MODULES.append(SHEET)
    put = model.put
    put(SHEET,'A1','Oregon annual inputs','report_title')
    put(SHEET,'A2','Confirm both years on Plan Inputs and State Details.','report_caption')
    extended_policy = medicare and not allow_marketplace_only
    checks = (
        ('Check Oregon household and IRA owner',_household(
            editor,medicare=medicare,sampled_medicare=sampled_medicare,allow_marketplace_only=allow_marketplace_only)),
        (('Use at-cost brokerage cash, zero expected returns and matching general and medical inflation'
          if sampled_medicare else 'Use zero returns, at-cost cash and the same general and medical inflation'),
         _source_checks(editor, sampled_ira=sampled_medicare)),
        ('Confirm both years of Marketplace coverage and leave retired hours blank or zero',_coverage()),
        ('Restore the 2027 policy and later forecast tables' if extended_policy else
         'Restore the 2027 policy and 2028 forecast tables',
         _policies(years,through=MEDICARE_YEAR if extended_policy else LAST_YEAR)),
    )
    if medicare:
        label = ('Confirm 2029 Medicare for each adult and enter nonpension income in the earlier years'
                 if sampled_medicare else 'Confirm 2029 Medicare costs and earlier nonpension income')
        continuation = _medicare_inputs(allow_joint=sampled_medicare)
        if allow_marketplace_only:
            schedule = years[MEDICARE_YEAR].schedule('verified')
            dated = f'AND(_xlfn.ISFORMULA({schedule}),{schedule})'
            continuation = tuple(f'IF({CONTINUATION},{check},TRUE())' for check in (dated,*continuation))
        elif editor in _COMBINED_EDITORS:
            continuation = tuple(f'IF({_THREE_YEARS},{check},TRUE())' for check in continuation)
        checks = (*checks, (label, continuation))
    valid = []
    counter = 52
    for row, (label, conditions) in enumerate(checks,8):
        addresses = []
        for condition in conditions:
            counter += 1
            address = f'B{counter}'
            put(SHEET,address,f'=IFERROR({condition},FALSE())')
            addresses.append(address)
        put(SHEET,f'A{row}',label,'label')
        put(SHEET,f'B{row}',f'=AND({",".join(addresses)})')
        valid.append(f'B{row}')
    admitted = 'AND(' + ','.join(valid) + ')'
    put(SHEET,'B5',f'=IF({admitted},ROUND({_INPUT}14*{SCALE},0),"")')
    prices = [check for year in (FIRST_YEAR,LAST_YEAR) for check in _quote(model,year,admitted)]
    message = f'IF(AND({",".join(prices)}),"Current","Use confirmed prices that are exact to four decimals in both years")'
    for row in reversed(range(8,8+len(checks))):
        message = f'IF(B{row},{message},A{row})'
    put(SHEET,'B2',f'=IF(EXACT({_INPUT}136,"OR"),IFERROR({message},"Check Oregon annual inputs"),"Choose Oregon")')
