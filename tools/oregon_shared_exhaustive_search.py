"""Certify a complete bounded request domain using common Oregon quote rows."""

from collections.abc import Callable
from types import ModuleType

from openpyxl.utils.cell import get_column_letter

from funding_search import GRID, account_draws
from oregon_combined_credit_quote import MAX_AMOUNT, SCALE
from oregon_combined_credit_search import CENT, EPSILON
from oregon_dated_settlement import Year
from oregon_shared_probe_binding import (
    Cell, _fixed, _same, bind_candidate, reachable_probe_ready, reachable_quotes_ready,
)


FIRST = 16
LAST = FIRST + 2 * GRID - 1
MAX_CENTS = 2 * GRID - 4
_BINDINGS = (
    'ordinary_units', 'bank_units', 'ira_limit', 'mandatory_units', 'request_units',
    'broker_draw_units', 'ira_draw_units', 'roth_draw_units', 'fractional_draw', 'binding_ready',
)


def _column(key: Cell) -> str:
    """Keep the current shared request and dollar-draw columns available."""
    return get_column_letter(key + 12 if isinstance(key, int) else 61 + _BINDINGS.index(key))


def _at(row: int, key: Cell) -> str:
    """Address a candidate's common typed work or tax cell."""
    return f'{_column(key)}{row}'


def _candidate(
    model: ModuleType, sheet: str, row: int, year: Year, years: dict[int, Year], *,
    kind: str, request: str, reachable: str, live: Callable[[str], str],
    signed: Callable[[int], str], receipt_ready: str, opening_spouse_age: str | None = None,
) -> None:
    """Price one actual shared account allocation and its spendable cash."""
    mandatory, ira, broker = (live(key) for key in ('mandatory','ira','brokerage'))
    broker_end, cap = f'({mandatory}+{broker})', f'({ira}+{broker})'

    def formula(cell: str, expression: str) -> None:
        """Write a candidate formula on the explicit bank sheet."""
        model.put(sheet, cell, f'={expression}')

    def ref(key: Cell) -> str:
        """Address the work or quote cell for this candidate."""
        return _at(row,key)

    formula(f'C{row}', reachable)
    formula(f'D{row}', f'IF(C{row},{request},"")')
    model.put(sheet, f'E{row}', kind)
    addresses = {'request': f'D{row}', 'request_kind': f'E{row}', 'capacity': cap,
                 'broker_draw': f'H{row}', 'ira_draw': f'I{row}', 'roth_draw': f'J{row}'}
    for column, expression in zip('HIJ', account_draws(
        addresses['request'], mandatory=mandatory, brokerage=broker, traditional=ira, roth='0',
        brokerage_start=mandatory, brokerage_end=broker_end, traditional_end=cap, capacity=cap,
    ), strict=True):
        formula(f'{column}{row}', f'IF(C{row},{expression},"")')
    binding = bind_candidate(
        year, years, ref, live=lambda key: addresses[key] if key in addresses else live(key),
        signed=signed, receipt_ready=f'AND(ISLOGICAL({receipt_ready}),{receipt_ready},C{row})',
        opening_spouse_age=opening_spouse_age,
    )
    for key, expression in binding.items():
        formula(ref(key), f'IF(C{row},{expression},"")')
    payouts = f'({ref("broker_draw_units")}+{ref("ira_draw_units")})/{SCALE}'
    obligations = '-'.join(live(key) for key in ('expenses','unpaid_expenses','unpaid_tax'))
    margin = f'{live("ordinary")}+{payouts}+{ref(7)}-{ref(11)}-{obligations}'
    formula(f'F{row}', reachable_probe_ready(f'C{row}', ref(5)))
    formula(f'G{row}', f'IF(AND(C{row},F{row}),{margin},"")')


def _extent(live: Callable[[str], str], *, bounded: bool = True) -> dict[str, str]:
    """Cover every rank whose actual payout can differ from the zero request."""
    mandatory, ira, broker = (live(key) for key in ('mandatory', 'ira', 'brokerage'))
    fixed_broker = _fixed(broker, 4)
    budget = (live('ordinary'), *(live(key) for key in ('expenses','unpaid_expenses','unpaid_tax')))
    bounds = ','.join(f'ISNUMBER({cell}),{cell}>=0,{cell}<={MAX_AMOUNT}' for cell in budget)
    rank_check = f'OR({fixed_broker},ABS(B2/{CENT}-ROUND(B2/{CENT},0))>2*{EPSILON}*100),' if bounded else ''
    slots = f',B4<={MAX_CENTS}' if bounded else ''
    known = (f'AND({_fixed(mandatory,4)},{_fixed(ira,4)},ISNUMBER({broker}),{broker}>=0,'
             f'{mandatory}>=0,{ira}>={mandatory},{ira}+{broker}<={MAX_AMOUNT},'
             f'OR({fixed_broker},AND(ISLOGICAL({live("carry_verified")}),{live("carry_verified")})),'
             f'{rank_check}{bounds},{live("expenses")}>={live("premium")}{slots})')
    return {
        'B2': f'IFERROR(ROUND({ira}*{SCALE},0)+IF({fixed_broker},ROUND({broker}*{SCALE},0),{broker}*{SCALE}),0)',
        'B3': f'IFERROR(INT(ROUND({mandatory}*{SCALE},0)/{CENT})+1,0)',
        'B4': f'IFERROR(MAX(0,-INT(-B2/{CENT})-B3),0)',
        'B5': f'IFERROR({known},FALSE())',
    }


def configure(
    model: ModuleType, sheet: str, year: Year, years: dict[int, Year], *,
    live: Callable[[str], str], signed: Callable[[int], str], receipt_ready: str,
) -> None:
    """Emit a bounded proof group with no fallback to partial or approximate search.

    This author uses the same 72 rows as the common two-grid probe bank.
    It is a complete exhaustive route only when the variable domain fits.
    Requests below mandatory receive identical actual payouts and taxes,
    represented by the zero endpoint. The caller supplies a verified
    two-year fact record and already-incurred cash obligations.
    """
    mandatory, ira, broker = (live(key) for key in ('mandatory','ira','brokerage'))
    broker_end, cap = f'({mandatory}+{broker})', f'({ira}+{broker})'
    endpoints = (('zero','0'), ('mandatory',mandatory), ('brokerage',broker_end), ('capacity',cap))

    def formula(cell: str, expression: str) -> None:
        """Write a formula without changing workbook-wide calculation settings."""
        model.put(sheet, cell, f'={expression}')

    for cell, expression in _extent(live).items():
        formula(cell, expression)
    broker_column, ira_column = _column('broker_draw_units'), _column('ira_draw_units')
    broker_range = f'${broker_column}${FIRST}:${broker_column}${LAST}'
    ira_range = f'${ira_column}${FIRST}:${ira_column}${LAST}'
    funded, negative = (f'${column}${FIRST}:${column}${LAST}' for column in 'KL')
    for row in range(FIRST, LAST+1):
        offset = row-FIRST-4
        kind, request = endpoints[row-FIRST] if offset < 0 else ('cent', f'($B$3+{offset})/100')
        _candidate(
            model, sheet, row, year, years, kind=kind, request=request,
            reachable='$B$5' if offset < 0 else f'AND($B$5,{offset}<$B$4)',
            live=live, signed=signed, receipt_ready=receipt_ready,
        )

        def ref(key: Cell) -> str:
            """Address this candidate's typed work or quote cell."""
            return _at(row,key)
        formula(f'K{row}', f'IF(ISNUMBER(G{row}),IF(GESTEP(G{row},{EPSILON}),{ref("request_units")},""),"")')
        formula(f'L{row}', f'IF(ISNUMBER(G{row}),IF(GESTEP(G{row},$B$13-2*{EPSILON}),{ref("request_units")},""),"")')
        same_draws = (
            f'AND({_same(ref("broker_draw_units"),f"INDEX({broker_range},$B$15)")},'
            f'{_same(ref("ira_draw_units"),f"INDEX({ira_range},$B$15)")})'
        )
        formula(f'M{row}', (f'IF(OR(COUNT({funded})>0,NOT(ISNUMBER(L{row}))),TRUE(),'
                            f'IF(ISNUMBER($B$15),{same_draws},FALSE()))'))
        formula(f'N{row}', f'IF(C{row},IF(ISNUMBER(G{row}),NOT(GESTEP({EPSILON},ABS(G{row}))),FALSE()),TRUE())')
        units = ref('request_units')
        formula(f'O{row}', (f'IF(AND(C{row},ISNUMBER({units}),ISNUMBER($B$14)),'
                            f'IF({_same(units,"$B$14")},{row-FIRST+1},""),"")'))

    covered = reachable_quotes_ready(f'C{FIRST}:C{LAST}', f'F{FIRST}:F{LAST}', 'NOT(B5)')
    indices = f'O{FIRST}:O{LAST}'
    formula('B13', f'MAX(G{FIRST}:G{LAST})')
    formula('B14', f'IF(COUNT({funded})>0,MIN({funded}),IF(COUNT({negative})>0,MIN({negative}),""))')
    formula('B15', f'IF(COUNT({indices})>0,MIN({indices}),"")')
    comparison = (f'AND({covered},COUNTIF(N{FIRST}:N{LAST},TRUE)={2*GRID},ISNUMBER(B15),'
                  f'OR(COUNT({funded})>0,COUNTIF(M{FIRST}:M{LAST},TRUE)={2*GRID}))')
    extent_error = (f'IF(B4>{MAX_CENTS},"Extent exceeds the {MAX_CENTS} interior cent slots",'
                    '"Extent has unverified cash or account boundaries")')
    formula('B6', f'IF(NOT(B5),{extent_error},'
                  f'IF(IFERROR({comparison},FALSE()),IF(COUNT({funded})>0,"Funded","Unfunded"),'
                  '"Selection has an unverified quote or margin"))')
    for row, expression in enumerate((
        f'B14/{SCALE}', f'INDEX({broker_range},B15)/{SCALE}', f'INDEX({ira_range},B15)/{SCALE}',
        f'INDEX({_column(11)}{FIRST}:{_column(11)}{LAST},B15)',
        f'INDEX({_column(7)}{FIRST}:{_column(7)}{LAST},B15)', f'INDEX(G{FIRST}:G{LAST},B15)',
    ), 7):
        formula(f'B{row}', f'IF(OR(B6="Funded",B6="Unfunded"),{expression},"")')
