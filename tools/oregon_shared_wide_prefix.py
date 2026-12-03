"""Certify an ordinary-income Oregon prefix before selecting a shared withdrawal."""

from collections.abc import Callable
from decimal import Decimal
from functools import partial
from itertools import pairwise
from types import ModuleType

from oregon_combined_credit_quote import MAX_AMOUNT, SCALE, _AMT_LOWER, _AMT_PHASEOUT, _AMT_UPPER, _FEDERAL_SLOPES
from oregon_combined_credit_search import CENT, EPSILON, SEARCH_STEPS
from oregon_dated_settlement import Year
from oregon_marketplace_worksheet import CASH_BREAKS
from oregon_shared_exhaustive_search import FIRST, LAST, _at, _candidate, _column, _extent
from oregon_shared_probe_binding import _fixed, _same
from risk_engine.oregon_marketplace import _PUBLISHED_BANDS
from risk_engine.oregon_retirement_income_credit import _CREDIT_RATE
from risk_engine.oregon_tax import _federal_agi_boundaries


PREFIX, BROKER, BISECTION = FIRST+1, FIRST+2, FIRST+3
ROOT = BISECTION + SEARCH_STEPS
PRIOR = ROOT + 1
_STATE_RATE = '.099'


def margin_floor() -> Decimal:
    """Prove the ordinary IRA margin slope between the checked jumps."""
    decimal = lambda value: Decimal(str(value))
    aca = tuple(tuple(map(decimal, band)) for band in _PUBLISHED_BANDS)
    if not aca or aca[0][0] != 1 or aca[-1][1] != 4:
        raise ValueError('The wide Oregon proof requires the reviewed Marketplace eligibility range.')
    for (_, old_end, _, old_high), (start, _, low, _) in pairwise(aca):
        if old_end != start or old_high != low and start not in map(decimal, CASH_BREAKS):
            raise ValueError('The wide Oregon proof does not cover another Marketplace jump.')
    if any(not 0 <= low <= high or end <= start for start, end, low, high in aca):
        raise ValueError('The wide Oregon proof requires nondecreasing contribution rates.')
    loss = max(high + end*(high-low)/(end-start) for start,end,low,high in aca)
    ordinary = tuple(map(decimal, _FEDERAL_SLOPES))
    lower, upper, phaseout = map(decimal, (_AMT_LOWER, _AMT_UPPER, _AMT_PHASEOUT))
    if any(rate < 0 for rate in ordinary) or not 0 <= lower <= upper or phaseout < 0:
        raise ValueError('The wide Oregon proof requires nondecreasing federal tax functions.')
    federal = max(sum(ordinary), upper*(1+phaseout))
    pension_credit = decimal(_CREDIT_RATE)
    floor = 1 - (federal + loss + decimal(_STATE_RATE) + pension_credit)
    if pension_credit < 0 or floor/100 <= 2*decimal(EPSILON):
        raise ValueError('The wide Oregon proof cannot resolve adjacent cent margins.')
    return floor


def _positive(cell: str) -> str:
    """Use a cash margin only when it is definitely positive."""
    return f'IF(ISNUMBER({cell}),NOT(GESTEP({EPSILON},{cell})),FALSE())'


def _negative(cell: str) -> str:
    """Use a cash margin only when it is definitely negative."""
    return f'IF(ISNUMBER({cell}),NOT(GESTEP({cell},-{EPSILON})),FALSE())'


def _regimes(year: Year, start: int = FIRST, stop: int = PREFIX) -> str:
    """Prove that the whole prefix stays on one side of each modeled jump."""
    low, high = _at(start,34), _at(stop,34)
    fpl = _at(start,35)
    joint = f'EXACT({_at(start,16)},"Joint")'
    fiscal = tuple(_federal_agi_boundaries(flag) for flag in (False, True))

    def same_side(left: str, right: str, edge: str, *, inclusive: bool) -> str:
        """Compare the correct closed side of a statutory threshold."""
        if inclusive:
            return f'GESTEP({left},{edge})=GESTEP({right},{edge})'
        return f'GESTEP({edge},{left})=GESTEP({edge},{right})'

    checks = [
        _same(fpl, _at(stop,35)), f'{fpl}>0', f'GESTEP({high},{low})',
        *(same_side(f'100*{low}',f'100*{high}',f'{int(Decimal(edge)*100)}*{fpl}',inclusive=edge!='4')
          for edge in CASH_BREAKS),
    ]
    for index, (single, married) in enumerate(zip(
        (fiscal[0][0],*fiscal[0][1]), (fiscal[1][0],*fiscal[1][1]), strict=True,
    )):
        checks.append(same_side(low,high,f'{SCALE}*IF({joint},{married},{single})',inclusive=index!=0))
    # Federal liability is nondecreasing and ACA is nonincreasing inside
    # the matched regimes. Their capped difference has slope below one.
    # State taxable income is therefore nondecreasing between these quotes.
    taxable_start, taxable_end = _at(start,45), _at(stop,45)
    checks.append(f'GESTEP({taxable_end},{taxable_start})')
    for offset in range(3):
        edge = f'IF({joint},{year.schedule(f"A{27+offset}")},{year.schedule(f"A{21+offset}")})'
        checks.append(same_side(taxable_start,taxable_end,edge,inclusive=False))
    rates = ','.join(year.schedule(f'D{row}') for row in (*range(21,25),*range(27,31)))
    checks.extend((f'COUNT({rates})=8',f'MIN({rates})>=0',f'MAX({rates})<={_STATE_RATE}'))
    return f'AND({",".join(checks)})'


def _narrow(
    put: Callable[[str, str], None], candidate: Callable[..., None], *, lower: str, upper: str,
) -> None:
    """Narrow the certified bracket to one cent and quote its predecessor."""
    for row in range(BISECTION,ROOT):
        previous = row-1
        prior = '$T$8' if row == BISECTION else f'P{previous}'
        low, high = (lower,upper) if row == BISECTION else (f'N{previous}',f'O{previous}')
        put(f'K{row}', f'IF({prior},{low},"")')
        put(f'L{row}', f'IF({prior},{high},"")')
        put(f'M{row}', f'IF({prior},INT((K{row}+L{row})/2),"")')
        candidate(row, kind='cent', request=f'M{row}/100', reachable=f'AND({prior},K{row}<L{row})')
        up, down = _positive(f'G{row}'), _negative(f'G{row}')
        put(f'P{row}', f'IF({prior},IF(C{row},AND(F{row},OR({up},{down})),TRUE()),FALSE())')
        put(f'N{row}', f'IF(P{row},IF({down},M{row}+1,K{row}),"")')
        put(f'O{row}', f'IF(P{row},IF({up},M{row},L{row}),"")')
    final = ROOT-1
    put('T9', f'IF(P{final},AND(ISNUMBER(N{final}),N{final}=O{final}),FALSE())')
    candidate(ROOT, kind='cent', request=f'N{final}/100', reachable=f'AND($T$9,N{final}<{upper})')
    candidate(PRIOR, kind='cent', request=f'(N{final}-1)/100', reachable=f'AND($T$9,N{final}>{lower})')


def configure(
    model: ModuleType, sheet: str, year: Year, years: dict[int, Year], *,
    live: Callable[[str], str], signed: Callable[[int], str], receipt_ready: str,
    prefix_rank: str | None = None, opening_spouse_age: str | None = None,
) -> None:
    """Select the first funded request inside one proved monotone prefix.

    A truncated prefix needs a definite success. The full capacity is the
    best negative margin only when the entire domain is certified. A zero
    request with a positive margin needs no later interval proof.
    """
    margin_floor()
    mandatory, ira, brokerage = (live(key) for key in ('mandatory','ira','brokerage'))
    cap, broker_end = f'({ira}+{brokerage})', f'({mandatory}+{brokerage})'
    nominal = cap if prefix_rank is None else f'({prefix_rank})/100'
    fixed_brokerage = _fixed(brokerage, 4)

    def put(cell: str, expression: str) -> None:
        """Write a control or proof formula without enabling any existing mode."""
        model.put(sheet, cell, f'={expression}')

    candidate = partial(_candidate, model, sheet, year=year, years=years,
                        live=live, signed=signed, receipt_ready=receipt_ready, opening_spouse_age=opening_spouse_age)
    for cell, expression in _extent(live,bounded=False).items():
        put(cell,expression)
    put('T2', nominal)
    endpoint_shape = (
        f'OR({fixed_brokerage},ABS(B2/{CENT}-ROUND(B2/{CENT},0))>2*{EPSILON}*100)'
        if prefix_rank is None else _fixed(f'({prefix_rank})',0)
    )
    distinct_endpoints = (f'OR({_same(brokerage,"0")},NOT(GESTEP({mandatory},{broker_end}))),'
                          f'OR({_same(ira,mandatory)},NOT(GESTEP({broker_end},{cap})))')
    put('T3', f'IFERROR(AND(B5,{endpoint_shape},{distinct_endpoints},GESTEP({cap},T2),GESTEP(T2,{mandatory})),FALSE())')
    prefix_units = _at(PREFIX,'request_units')
    put('T4', f'IF(ISNUMBER({prefix_units}),MAX(B3,-INT(-{prefix_units}/{CENT})),"")')
    candidate(FIRST, kind='zero', request='0', reachable='$B$5')
    extent = 'IFERROR(AND(ISLOGICAL(B5),B5),FALSE())'
    zero_quote = f'{extent},ISLOGICAL(F{FIRST}),F{FIRST}'
    put('T5', f'IFERROR(AND({zero_quote},{_positive(f"G{FIRST}")}),FALSE())')
    put('T6', f'IFERROR(AND({zero_quote},{_negative(f"G{FIRST}")}),FALSE())')
    candidate(PREFIX, kind='capacity' if prefix_rank is None else 'cent', request='$T$2',
              reachable='AND($T$3,$T$6)')
    broker_rank = f'({broker_end}*100)'
    nearest = f'ROUND({broker_rank},0)'
    separated = (f'OR({fixed_brokerage},{nearest}<B3,{nearest}>=T4,'
                 f'ABS({broker_rank}-{nearest})>2*{EPSILON}*100)')
    end_margin = f'G{PREFIX}'
    put('T7', f'IFERROR(AND(T3,T6,F{PREFIX},{separated},{_regimes(year)}),FALSE())')
    put('T8', f'AND(T7,{_positive(end_margin)})')
    candidate(BROKER, kind='brokerage', request=broker_end,
              reachable=f'AND($T$8,{brokerage}>0,{broker_end}<$T$2)')
    _narrow(put,candidate,lower='$B$3',upper='$T$4')
    proof = (
        f'AND(T9,IF(C{ROOT},AND(F{ROOT},{_positive(f"G{ROOT}")}),TRUE()),'
        f'IF(C{PRIOR},AND(F{PRIOR},{_negative(f"G{PRIOR}")}),TRUE()),'
        f'IF(C{BROKER},AND(F{BROKER},OR({_positive(f"G{BROKER}")},{_negative(f"G{BROKER}")})),TRUE()))'
    )
    put('T10', f'IFERROR({proof},FALSE())')
    for control, row in enumerate((PREFIX,BROKER,ROOT),2):
        put(f'U{control}', f'IF({_positive(f"G{row}")},{_at(row,"request_units")},{MAX_AMOUNT*SCALE+1})')
    put('U5', 'MIN(U2:U4)')
    first_success = f'IF({_same("U2","U5")},{PREFIX},IF({_same("U3","U5")},{BROKER},{ROOT}))'
    full_short = (
        f'IF(AND(T7,{_negative(end_margin)}),'
        f'IF(AND({_same(brokerage,"0")},{_same(ira,mandatory)}),{FIRST},{PREFIX}),"")'
        if prefix_rank is None else '""'
    )
    put('B14', f'IF(T5,{FIRST},IF(T10,{first_success},{full_short}))')
    selected = f'INDEX(G{FIRST}:G{LAST},B14-{FIRST}+1)'
    refusal = (f'IF(OR(NOT({extent}),AND(T6,NOT(T3))),"Extent has an unverified cash or request boundary",'
               'IF(NOT(T6),"Selection has an unverified zero quote or margin",'
               'IF(NOT(T7),"Prefix crosses an unverified tax or account cutoff",'
               f'IF({_negative(end_margin)},"Prefix ends before a verified funded request",'
               '"Selection has an unverified quote or margin"))))')
    put('B6', f'IF(ISNUMBER(B14),IF({_positive(selected)},"Funded","Unfunded"),{refusal})')
    for row, (key, scale) in enumerate((
        ('request_units',SCALE), ('broker_draw_units',SCALE), ('ira_draw_units',SCALE), (11,1), (7,1),
    ),7):
        column = _column(key)
        put(f'B{row}', f'IF(ISNUMBER(B14),INDEX({column}{FIRST}:{column}{LAST},B14-{FIRST}+1)/{scale},"")')
    put('B12', f'IF(ISNUMBER(B14),{selected},"")')
