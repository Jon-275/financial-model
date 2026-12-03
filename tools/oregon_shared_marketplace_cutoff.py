"""Certify consecutive Oregon Marketplace withdrawal regions."""

from collections.abc import Callable
from functools import partial
from types import ModuleType

from oregon_combined_credit_quote import MAX_AMOUNT, SCALE
from oregon_combined_credit_search import CENT, EPSILON
from oregon_dated_settlement import Year
from oregon_shared_exhaustive_search import FIRST, LAST, _at, _candidate, _column, _extent
from oregon_shared_probe_binding import _fixed, _same
from oregon_shared_wide_prefix import BROKER, PREFIX, PRIOR, ROOT, _narrow, _negative, _positive, _regimes, margin_floor


RIGHT_FIRST, CAPACITY = PRIOR + 1, PRIOR + 2


def configure(
    model: ModuleType, sheet: str, year: Year, years: dict[int, Year], *,
    live: Callable[[str], str], signed: Callable[[int], str], receipt_ready: str,
    opening_spouse_age: str | None = None, include_upper: bool = False, guard_unavailable: bool = False,
    gate_unready: bool = False,
) -> None:
    """Find the earliest funded request or prove the best full-domain shortfall."""
    margin_floor()
    mandatory, ira, broker = (live(key) for key in ('mandatory', 'ira', 'brokerage'))
    broker_end, cap = f'({mandatory}+{broker})', f'({ira}+{broker})'
    fixed = _fixed(broker, 4)
    full_shape = (f'AND(OR({fixed},ABS(B2/{CENT}-ROUND(B2/{CENT},0))>2*{EPSILON}*100),'
                  f'OR({_same(broker,"0")},NOT(GESTEP({mandatory},{broker_end}))),'
                  f'OR({_same(ira,mandatory)},NOT(GESTEP({broker_end},{cap}))))')

    def put(cell: str, expression: str) -> None:
        """Write one interval control or selected result."""
        if gate_unready:
            inactive = '"Confirm Oregon credit inputs"' if cell == 'B6' else '""'
            expression = f'IF({receipt_ready},{expression},{inactive})'
        model.put(sheet, cell, f'={expression}')

    def beyond(income: str) -> str:
        """Test the actual signed MAGI against the chosen cutoff's right side."""
        step = f'GESTEP(100*{income},$V$2)'
        return f'IF($V$1=400,NOT(GESTEP($V$2,100*{income})),{step})' if include_upper else step

    def high_side(row: int) -> str:
        """Resolve the right-side test for one priced candidate."""
        return beyond(_at(row,34))

    def valid(row: int) -> str:
        """Require both a reachable candidate and a verified independent quote."""
        return f'AND(C{row},F{row})'

    price = partial(_candidate, model, sheet, year=year, years=years,
                    live=live, signed=signed, receipt_ready=receipt_ready, opening_spouse_age=opening_spouse_age)

    def candidate(row: int, *, kind: str, request: str, reachable: str) -> None:
        """Skip account formulas when no verified route is active."""
        if gate_unready:
            reachable = f'IF({receipt_ready},{reachable},FALSE())'
            if kind.startswith('='):
                kind = f'=IF({receipt_ready},{kind[1:]},"")'
        price(row, kind=kind, request=request, reachable=reachable)

    for cell, expression in _extent(live,bounded=False).items():
        put(cell,expression)
    candidate(FIRST, kind='zero', request='0', reachable='$B$5')
    put('T5', _positive(f'G{FIRST}'))
    put('T6', f'AND({valid(FIRST)},{_negative(f"G{FIRST}")})')

    # MAGI and account quantities use integer $0.0001 units unless the prior
    # settled brokerage residual is fractional. Never round a fractional edge.
    ordinary, available_ira, brokerage = tuple(_at(FIRST,key) for key in ('ordinary_units','ira_limit','bank_units'))
    fpl, opening = _at(FIRST,35), _at(FIRST,34)
    if include_upper:
        # Do not skip the earlier jump if the actual opening MAGI is below 133%.
        put('V1',f'IF({valid(FIRST)},IF(GESTEP(100*{opening},133*{fpl}),400,133),133)')
    guard_unavailable = guard_unavailable or include_upper
    threshold = f'V1*{fpl}' if include_upper else f'133*{fpl}'
    put('V2', f'IF({valid(FIRST)},{threshold},"")' if guard_unavailable else threshold)
    maximum = f'({ordinary}+{available_ira})'
    crosses_end = beyond(maximum) if include_upper else f'GESTEP(100*{maximum},V2)'
    put('V3', f'IF(T6,AND(NOT({high_side(FIRST)}),{crosses_end}),FALSE())')
    put('V4', f'IF(V3,(V2-100*{ordinary}+100*{brokerage})/(100*{CENT}),"")')
    # Equality is within the upper band at 133% and on the eligible side at 400%.
    rank = 'IF(V1=400,INT(V4)+1,-INT(-V4))' if include_upper else '-INT(-V4)'
    put('V5', f'IF(V3,{rank},"")')
    # The exact brokerage endpoint belongs to the left interval. If it lies
    # in the skipped cent gap, this certificate cannot cover all left payouts.
    shape = (f'AND(V5-1>=B3,GESTEP((V5-1)/100,{broker_end}),GESTEP(B2,(V5-1)*{CENT}),'
             f'OR({fixed},ABS(V4-ROUND(V4,0))>2*{EPSILON}*100))')
    put('V6', f'IFERROR(AND(T6,{full_shape},IF(V3,{shape},TRUE())),FALSE())')
    limit = f'IF(V3,(V5-1)/100,{cap})'
    put('T2', f'IF(V6,{limit},"")' if guard_unavailable else limit)
    candidate(PREFIX, kind='=IF($V$3,"cent","capacity")', request='$T$2', reachable='$V$6')
    left_margin = f'G{PREFIX}'
    left_units = _at(PREFIX,'request_units')
    left_upper = f'MAX(B3,-INT(-{left_units}/{CENT}))'
    nearest = f'ROUND({broker_end}*100,0)'
    separated = (f'OR({fixed},{nearest}<B3,{nearest}>={left_upper},'
                 f'ABS({broker_end}*100-{nearest})>2*{EPSILON}*100)')
    left_membership = f'IF(V3,AND(NOT({high_side(PREFIX)}),{_same(left_units,f"(V5-1)*{CENT}")}),TRUE())'
    put('T7', f'IFERROR(AND(V6,{valid(PREFIX)},{left_membership},{separated},{_regimes(year)}),FALSE())')
    put('V7', f'AND(T7,{_positive(left_margin)})')
    put('V8', f'AND(V3,T7,{_negative(left_margin)})')
    brokerage_reachable = (f'IF($V$7,AND({broker}>0,{broker_end}<$T$2),FALSE())'
                           if guard_unavailable else f'AND($V$7,{broker}>0,{broker_end}<$T$2)')
    candidate(BROKER,kind='brokerage',request=broker_end,reachable=brokerage_reachable)

    first_right = f'V5*{CENT}'
    candidate(RIGHT_FIRST, kind='cent', request='$V$5/100',
              reachable=f'IF($V$8,NOT(GESTEP({first_right},B2)),FALSE())')
    right_margin, cap_margin = f'G{RIGHT_FIRST}', f'G{CAPACITY}'
    signed_first = _same(_at(RIGHT_FIRST,'request_units'),first_right)
    put('V9', f'IFERROR(AND(V8,{valid(RIGHT_FIRST)},{signed_first},{high_side(RIGHT_FIRST)}),FALSE())')
    candidate(CAPACITY, kind='capacity', request=cap,
              reachable=f'AND($V$8,IF(C{RIGHT_FIRST},AND(V9,{_negative(right_margin)}),TRUE()))')
    signed_cap = _same(_at(CAPACITY,'request_units'),'B2')
    put('V10', f'IFERROR(AND(V8,{valid(CAPACITY)},{signed_cap},{high_side(CAPACITY)}),FALSE())')
    put('V11', f'IFERROR(AND(V9,V10,{_regimes(year,RIGHT_FIRST,CAPACITY)}),FALSE())')
    first_right_funds = f'AND(V9,{_positive(right_margin)})'
    # GESTEP cannot price an empty cut rank when there is no right interval.
    only_cap = f'IF(V10,AND(NOT(C{RIGHT_FIRST}),GESTEP({first_right},B2)),FALSE())'
    cap_first_funds = f'AND({only_cap},{_positive(cap_margin)})'

    # Only one region needs bisection. The left one runs first; the right
    # one can run only once the highest legal left request is negative.
    put('V12', f'IF(V7,{PREFIX},IF(AND(V11,{_positive(cap_margin)}),{CAPACITY},""))')
    put('V13', f'IF(ISNUMBER(V12),IF(V7,B3,V5),"")')
    put('V14', f'IF(ISNUMBER(V12),IF(V7,{left_upper},-INT(-B2/{CENT})),"")')
    put('T8', 'ISNUMBER(V12)')
    _narrow(put,candidate,lower='$V$13',upper='$V$14')
    proof = (
        f'AND(T9,IF(C{ROOT},AND(F{ROOT},{_positive(f"G{ROOT}")}),TRUE()),'
        f'IF(C{PRIOR},AND(F{PRIOR},{_negative(f"G{PRIOR}")}),TRUE()),'
        f'IF(C{BROKER},AND(F{BROKER},OR({_positive(f"G{BROKER}")},{_negative(f"G{BROKER}")})),TRUE()))'
    )
    put('T10', f'IFERROR({proof},FALSE())')
    earlier_broker = (f'IF(C{BROKER},AND({_positive(f"G{BROKER}")},'
                      f'NOT(GESTEP({_at(BROKER,"request_units")},'
                      f'{_at(ROOT,"request_units")}))),FALSE())')
    # If no interior cent funds, the certified endpoint is the comparator.
    upper_index = f'INDEX({_column("request_units")}{FIRST}:{_column("request_units")}{LAST},V12-{FIRST}+1)'
    broker_funds = f'AND({valid(BROKER)},{_positive(f"G{BROKER}")})'
    before_upper = f'NOT(GESTEP({_at(BROKER,"request_units")},{upper_index}))'
    earliest = (f'IF({valid(ROOT)},IF({earlier_broker},{BROKER},{ROOT}),'
                f'IF(AND({broker_funds},{before_upper}),{BROKER},V12))')

    # A shortfall requires coverage through full capacity. A discontinuity can
    # make the left maximum larger even though the right can withdraw more.
    completes = f'AND(OR(V11,{only_cap}),{_negative(cap_margin)})'
    margin_gap = f'({cap_margin}-{left_margin})'
    complete_short = (f'IF({completes},IF(NOT(GESTEP(2*{EPSILON},{margin_gap})),{CAPACITY},'
                      f'IF(NOT(GESTEP(2*{EPSILON},-{margin_gap})),{PREFIX},"")),"")')
    one_region_short = (f'IF(AND(T7,{_negative(left_margin)}),'
                        f'IF(AND({_same(broker,"0")},{_same(ira,mandatory)}),{FIRST},{PREFIX}),"")')
    put('B14', (f'IF(T5,{FIRST},IF({first_right_funds},{RIGHT_FIRST},IF({cap_first_funds},{CAPACITY},'
                f'IF(T10,{earliest},IF(V3,{complete_short},{one_region_short})))))'))
    selected = f'INDEX(G{FIRST}:G{LAST},B14-{FIRST}+1)'
    refusal = ('IF(NOT(V6),"Check Marketplace boundary or account extent",'
               'IF(NOT(T7),"Left interval crosses an unverified tax or account cutoff",'
               'IF(AND(V8,NOT(V11),NOT(V10)),"Check the first right-side quote",'
               '"Funding interval or margin ordering is unverified")))')
    put('B6', f'IF(ISNUMBER(B14),IF({_positive(selected)},"Funded","Unfunded"),{refusal})')
    for row, (key, scale) in enumerate((
        ('request_units',SCALE), ('broker_draw_units',SCALE), ('ira_draw_units',SCALE), (11,1), (7,1),
    ),7):
        column = _column(key)
        put(f'B{row}',f'IF(ISNUMBER(B14),INDEX({column}{FIRST}:{column}{LAST},B14-{FIRST}+1)/{scale},"")')
    put('B12',f'IF(ISNUMBER(B14),{selected},"")')
