"""Bind the shared cash-candidate cells to the confirmed two-year Oregon quote."""

from collections.abc import Callable

from funding_search import account_draws
from oregon_combined_credit_quote import MAX_AMOUNT, SCALE
from oregon_combined_credit_search import EPSILON
from oregon_dated_settlement import Year
from oregon_shared_candidate_quote import candidate_formulas


Cell = int | str


def _same(first: str, second: str) -> str:
    """Require both strict numeric comparisons instead of approximate Excel equality."""
    return f'AND(ISNUMBER({first}),ISNUMBER({second}),GESTEP({first},{second}),GESTEP({second},{first}))'


def _fixed(value: str, decimals: int) -> str:
    """Check a payable amount before using its integer representation."""
    return _same(value, f'ROUND({value},{decimals})')


def scaled_units(units: str, factor: str) -> str:
    """Return a proved integer amount after scaling within the exact range."""
    product = f'({units}*{factor})'
    return (f'IFERROR(IF(AND(ISNUMBER({units}),{units}>=0,{units}<={MAX_AMOUNT*SCALE},'
            f'MOD({product},{SCALE})=0),{product}/{SCALE},""),"")')


def _facts(
    year: Year, live: Callable[[str], str], signed: Callable[[int], str], receipt_ready: str,
    opening_spouse_age: str | None,
) -> tuple[dict[Cell, str], str]:
    """Reconcile the shared year's inputs with the previously confirmed dated facts."""
    joint = f'EXACT({live("filing")},"MFJ")'
    values = {
        15: live('year'), 16: f'IF({joint},"Joint","Single")', 17: live('inflation_bps'),
        18: live('primary_age'), 19: f'IF({joint},{live("spouse_age")},"")',
        20: live('owner'), 28: live('premium'), 29: live('benchmark'),
    }
    owner = live('owner')
    inflation = live('inflation_bps')
    primary, spouse = live('primary_age'), live('spouse_age')
    primary_covered, spouse_covered = live('primary_covered'), live('spouse_covered')
    policy_ready = year.schedule('verified')
    no_spouse = f'ISBLANK({signed(19)})'
    if opening_spouse_age is not None:
        # The ordered 2028 quote carries the prior household by formula.
        no_spouse = (f'AND(ISBLANK({opening_spouse_age}),_xlfn.ISFORMULA({signed(19)}),'
                     f'EXACT({signed(19)},""))')
    checks = [
        f'ISLOGICAL({receipt_ready})', receipt_ready,
        f'_xlfn.ISFORMULA({policy_ready})', f'ISLOGICAL({policy_ready})', policy_ready,
        f'OR(EXACT({live("filing")},"Single"),{joint})',
        f'EXACT({signed(16)},{values[16]})',
        _same(live('year'), str(year.year)), _same(signed(15), str(year.year)),
        _same(year.schedule('B1'), str(year.year)),
        f'OR({_same(owner,"1")},AND({joint},{_same(owner,"2")}))',
        _fixed(inflation, 0), f'{inflation}>=0', f'{inflation}<={SCALE}',
        _same(inflation, '0') if year.year == 2027 else 'TRUE()',
        *(_same(values[field], signed(field)) for field in (17, 18, 20, 28, 29)),
        _same(live('ordinary'), signed(22)), _fixed(live('ordinary'), 4),
        _fixed(primary, 0), f'{primary}>=18', f'{primary}<65',
        f'IF({joint},AND({_same(spouse,signed(19))},{_fixed(spouse,0)},{spouse}>=18,{spouse}<65),'
        f'AND({_same(spouse,"0")},{no_spouse}))',
        f'IF({_same(owner,"1")},{primary},{spouse})>=60',
        _same(primary_covered, signed(26)),
        f'OR({_same(primary_covered,"0")},{_same(primary_covered,"1")})',
        f'IF({joint},AND({_same(spouse_covered,signed(27))},'
        f'OR({_same(spouse_covered,"0")},{_same(spouse_covered,"1")})),'
        f'AND({_same(spouse_covered,"0")},ISBLANK({signed(27)})))',
        f'OR({_same(primary_covered,"1")},{_same(spouse_covered,"1")})',
        f'{values[28]}>0', f'{values[29]}>0',
    ]
    return values, f'AND({",".join(checks)})'


def bind_candidate(
    year: Year, years: dict[int, Year], ref: Callable[[Cell], str], *,
    live: Callable[[str], str], signed: Callable[[int], str], receipt_ready: str,
    opening_spouse_age: str | None = None,
) -> dict[Cell, str]:
    """Bind actual common allocations and dated facts before pricing one candidate.

    The compiler supplies the request kind (zero, cent, mandatory,
    brokerage, or capacity). Only a verified at-cost closing brokerage transfer can
    introduce fractional units. Unresolved reachable regions belong to the
    caller's separate coverage proof. The returned work cells and quote
    readiness neither select a request nor activate an annual ledger.
    """
    if year.year not in (2027, 2028) or years.get(year.year) != year:
        raise ValueError('Use the matching 2027 or 2028 Oregon policy row.')
    if opening_spouse_age is not None and year.year != 2028:
        raise ValueError('Use a carried spouse age only in the second Oregon year.')
    quoted, facts_ready = _facts(year, live, signed, receipt_ready, opening_spouse_age)
    broker, ira, mandatory, request, kind = (live(name) for name in (
        'brokerage', 'ira', 'mandatory', 'request', 'request_kind',
    ))
    broker_end = f'({mandatory}+{broker})'
    limit = f'({ira}+{broker})'
    zero, cent, minimum, account, capacity = (
        f'EXACT({kind},"{name}")' for name in ('zero', 'cent', 'mandatory', 'brokerage', 'capacity')
    )
    fixed_broker = _fixed(broker, 4)
    bank, ira_limit, required, gross = (ref(key) for key in ('bank_units', 'ira_limit', 'mandatory_units', 'request_units'))
    bank_end, cap = f'({required}+{bank})', f'({ira_limit}+{bank})'
    taxable, traditional, roth = account_draws(
        gross, mandatory=required, brokerage=bank, traditional=ira_limit, roth='0',
        brokerage_start=required, brokerage_end=bank_end, traditional_end=cap, capacity=cap,
    )
    work: dict[Cell, str] = {
        **quoted,
        'ordinary_units': f'ROUND({live("ordinary")}*{SCALE},0)',
        'bank_units': f'IF({fixed_broker},ROUND({broker}*{SCALE},0),{broker}*{SCALE})',
        'ira_limit': f'ROUND({ira}*{SCALE},0)',
        'mandatory_units': f'ROUND({mandatory}*{SCALE},0)',
        'request_units': f'IF({minimum},{required},IF({account},{bank_end},IF({capacity},{cap},ROUND({request}*100,0)*{SCALE//100})))',
        'broker_draw_units': taxable, 'ira_draw_units': traditional, 'roth_draw_units': roth,
        'fractional_draw': (f'AND(NOT({fixed_broker}),{cent},'
                            f'{ref("ira_draw_units")}>{required},{ref("ira_draw_units")}<{ira_limit})'),
    }
    candidate_request = (
        f'OR(AND({zero},{_same(request,"0")}),AND({cent},{_fixed(request,2)}),AND({minimum},{_same(request,mandatory)}),'
        f'AND({account},{_same(request,broker_end)}),AND({capacity},{_same(request,limit)}))'
    )
    separated = f'AND(ABS({request}-{broker_end})>{EPSILON},ABS({request}-{limit})>{EPSILON})'
    carry_verified = live('carry_verified')
    checks = [
        facts_ready, _same(broker, live('basis')), f'{broker}>=0', _fixed(ira, 4), _fixed(mandatory, 4),
        f'{mandatory}>=0', f'{ira}>={mandatory}', f'{limit}<={MAX_AMOUNT}',
        _same(live('capacity'), limit), candidate_request, f'{request}>=0', f'{request}<={limit}',
        f'OR({fixed_broker},AND(ISLOGICAL({carry_verified}),{carry_verified}))',
        f'OR({fixed_broker},NOT({cent}),{separated})',
        *(
            f'AND(ISNUMBER({live(actual)}),{live(actual)}>=0,ABS({live(actual)}-{ref(expected)}/{SCALE})<={EPSILON})'
            for actual, expected in (('broker_draw','broker_draw_units'), ('ira_draw','ira_draw_units'))
        ),
        _same(live('roth_draw'), '0'),
    ]
    work['binding_ready'] = f'IFERROR(AND({",".join(checks)}),FALSE())'
    work.update(candidate_formulas(
        years, ref, ordinary_units=ref('ordinary_units'), ira_units=ref('ira_draw_units'),
        fractional_carry=ref('fractional_draw'), verified=ref('binding_ready'),
    ))
    return work


def reachable_probe_ready(reachable: str, ready: str) -> str:
    """Certify one required quote and refuse an unknown reachability marker."""
    return f'IFERROR(IF(ISLOGICAL({reachable}),IF({reachable},AND(ISLOGICAL({ready}),{ready}),TRUE()),FALSE()),FALSE())'


def reachable_quotes_ready(reachable: str, certificates: str, unresolved: str) -> str:
    """Withhold a region when a required candidate or coverage proof is missing."""
    return (f'IFERROR(AND(ISLOGICAL({unresolved}),NOT({unresolved}),ROWS({reachable})=ROWS({certificates}),'
            f'COLUMNS({reachable})=COLUMNS({certificates}),COUNTIF({reachable},TRUE)>0,'
            f'COUNTIF({certificates},TRUE)=ROWS({certificates})*COLUMNS({certificates})),FALSE())')
