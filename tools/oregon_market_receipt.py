"""Author a typed calendar receipt for the Oregon market diagnostic.

The live block and saved block have the same rectangular shape. The live
block reads the selected plan and all policy years needed by the longest
stress. The saved block starts empty and will contain values from a completed
batch. A change to any live field invalidates its saved receipt on calculation.
The runner and publication gate are outside this diagnostic.
"""

from decimal import Decimal
from types import ModuleType

from openpyxl.utils.cell import get_column_letter

from oregon_candidate_worksheet import YEAR
from oregon_year_context import DATED_SCHEDULE, _dated_schedule
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import OregonIncomeBasis


SHEET = 'Oregon_Market_Receipt'
SCHEMA = 'oregon-market-receipt-v1'
COVERAGE = 'B2'
STATUS = 'B3'
MATCHES = 'B4'
TRIAL_YEARS = 'B5'

_HEADER = 6
_FIRST_ANNUAL = 6
_LAST_ANNUAL = 130
_LIVE_FIRST = 5
_FIELDS_PER_CHECK = 12
_STRESS_AGE = 105
_TEXT_FIELDS = frozenset(('B2', 'B4', 'B5', 'A24', 'A30'))


def _integer(ref: str, minimum: int | str, maximum: int | str) -> str:
    """Require a numeric integer, never a numeric string or logical value."""
    return f'AND(ISNUMBER({ref}),{ref}=INT({ref}),{ref}>={minimum},{ref}<={maximum})'


def _typed(ref: str) -> str:
    """Preserve numeric cells, and tag text, blank and logical values distinctly."""
    return (f'IF(ISBLANK({ref}),"b",IF(ISNUMBER({ref}),{ref},'
            f'IF(ISLOGICAL({ref}),IF({ref},"v1","v0"),IF(AND(ISTEXT({ref}),LEN({ref})<=512),"t"&{ref},NA()))))')


def _equal(live: str, saved: str) -> str:
    """Compare literal saved values without converting numbers to rounded text."""
    return (f'AND(NOT(_xlfn.ISFORMULA({saved})),IF(ISNUMBER({live}),'
            f'AND(ISNUMBER({saved}),ABS({live}-{saved})=0),'
            f'IF(EXACT({live},""),OR(ISBLANK({saved}),AND(ISTEXT({saved}),EXACT({saved},""))),'
            f'AND(ISTEXT({saved}),EXACT({live},{saved})))))')


def _policy_valid(
    source: dict[str, str], dates: str, year: str, source_row: str,
    text_fields: frozenset[str], year_fields: frozenset[str],
) -> str:
    """Check the exact dated record and its types before reading the receipt."""
    tax_year, observed, basis, cpi = (source[key] for key in ('B1', 'B3', 'B2', 'B5'))
    nominal = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026.value
    indexed = OregonIncomeBasis.STATUTORY_INDEX_FORECAST.value
    checks = [
        f'ISNUMBER({tax_year})', f'{tax_year}={year}', f'COUNTIF({dates},{year})=1',
        f'NOT(_xlfn.ISFORMULA({source_row}))', _integer(observed, 1, f'{year}-1'),
        f'IF({year}={YEAR},AND(EXACT({basis},"t{nominal}"),{observed}=2026,EXACT({cpi},"b")),'
        f'AND(EXACT({basis},"t{indexed}"),EXACT(LEFT({cpi},1),"t"),LEN({cpi})>1))',
    ]
    for key, ref in source.items():
        if key in year_fields:
            checks.append(f'AND(ISNUMBER({ref}),{ref}={year})')
        elif key not in ('B1', 'B2', 'B3', 'B5'):
            checks.append(f'AND(EXACT(LEFT({ref},1),"t"),LEN({ref})>1)' if key in text_fields else
                          f'AND(ISNUMBER({ref}),{ref}>=0)')
    return 'AND(' + ','.join(checks) + ')'


def configure(
    model: ModuleType, *, schedule_end: int, annual_end: int, schedule_columns: dict[str, str],
    extra_text_fields: frozenset[str] = frozenset(), same_year_fields: frozenset[str] = frozenset(),
    extra_header_refs: tuple[str, ...] = (),
    state_scoped: bool = False,
) -> None:
    """Author the named receipt and separate coverage, freshness and trial guards.

    The source columns must contain one ordered fiscal record per year from
    2027. Additional state policy fields in that row enter the same receipt.
    Name any additional text fields and same-year source keys explicitly.
    The active base ledger and a live trial are checked against independently
    generated calendar keys. Optional plan facts reuse the typed header row.
    A shared workbook leaves the live block dormant outside Oregon.
    """
    if (type(annual_end) is not int or not _FIRST_ANNUAL <= annual_end <= _LAST_ANNUAL
            or type(schedule_end) is not int or not 2 <= schedule_end <= 1_048_576):
        raise ValueError('Use a bounded Oregon market receipt and an explicit policy calendar.')
    text_fields = _TEXT_FIELDS | extra_text_fields
    if (not {'B1', 'B2', 'B3', 'B4', 'B5'}.issubset(schedule_columns) or not 8 <= len(schedule_columns) <= 80
            or not (extra_text_fields | same_year_fields).issubset(schedule_columns)
            or same_year_fields & (text_fields | {'B1', 'B3'})
            or tuple(schedule_columns.values()) != tuple(get_column_letter(i) for i in range(1, len(schedule_columns) + 1))):
        raise ValueError('Use ordered columns for the complete Oregon policy receipt.')
    model.MODULES.append(SHEET)

    def put(address: str, value: str, style: str = 'report_caption') -> None:
        """Write a receipt cell on the diagnostic worksheet."""
        if value.startswith('=') and len(value) > 8_192:
            raise ValueError(f'Oregon receipt formula is too long at {address}.')
        model.put(SHEET, address, value, style)

    live = tuple(get_column_letter(i) for i in range(_LIVE_FIRST, _LIVE_FIRST + len(schedule_columns) + 1))
    saved = tuple(get_column_letter(i) for i in range(_LIVE_FIRST + len(live) + 1, _LIVE_FIRST + 2 * len(live) + 1))
    checks = tuple(get_column_letter(i) for i in range(_LIVE_FIRST + 2 * len(live) + 2,
                                                     _LIVE_FIRST + 2 * len(live) + 2 + (len(live) - 1) // _FIELDS_PER_CHECK + 1))
    final = annual_end + 1
    if len(extra_header_refs) > len(live) - 9:
        raise ValueError('The Oregon receipt has insufficient space for the declared plan fields.')
    opened, age, end_age = 'Inputs!$B$130', 'Inputs!$B$8', 'Inputs!$B$53'
    age_limit = annual_end - _FIRST_ANNUAL + 1
    base_last = f'{opened}+{end_age}-{age}'
    stress_last = f'{opened}+MAX({end_age},{_STRESS_AGE})-{age}'
    oregon = 'EXACT(Inputs!$B$136,"OR")'
    code, trial_count = 'Risk_Trials!$B$3', 'Trial_Inputs!$B$70'
    trial_age = f'MAX({end_age},IF({code}=2203,100,IF(OR({code}=2204,{code}=2205),{_STRESS_AGE},0)))'
    listed_trial = (f'OR({code}<=2000,AND({code}>=2001,{code}<=2013),'
                    f'AND({code}>=2101,{code}<=2113),AND({code}>=2201,{code}<=2207))')
    first_live = f'${live[0]}${_HEADER}'
    live_range = f'${live[0]}${_HEADER}:${live[-1]}${final}'
    saved_range = f'${saved[0]}${_HEADER}:${saved[-1]}${final}'
    date_col = schedule_columns['B1']
    dates = f'{DATED_SCHEDULE}!${date_col}$2:${date_col}${schedule_end}'

    put('A1', 'Oregon market receipt diagnostic', 'detail_title')
    for row, label in ((2, 'Policy coverage'), (3, 'Receipt freshness'), (4, 'Matching receipt'),
                       (5, 'Inspected trial year binding')):
        put(f'A{row}', label, 'label')
    put('A6', 'Required fiscal year', 'header')
    put('B6', 'Calendar and base year', 'header')
    put('C6', 'Trial year', 'header')
    put('D5', 'Receipt row matches', 'header')
    put(live[0] + '5', 'Current receipt', 'header')
    put(saved[0] + '5', 'Saved receipt', 'header')
    def put_header(column: str, expression: str) -> None:
        """Withhold the live header when the shared workbook selects another state."""
        value = f'IF({oregon},{expression},"")' if state_scoped else expression
        put(f'{column}{_HEADER}', '=' + value)

    if state_scoped:
        put_header(live[0], f'"t{SCHEMA}"')
    else:
        put(first_live.replace('$', ''), f't{SCHEMA}')
    for col, ref in zip(live[1:], ('Inputs!$B$4', 'Inputs!$B$137', 'Inputs!$B$136',
                                   opened, age, end_age), strict=False):
        put_header(col, _typed(ref))
    put_header(live[7], base_last)
    put_header(live[8], stress_last)
    for col, ref in zip(live[9:], extra_header_refs):
        put_header(col, _typed(ref))

    for row in range(_HEADER, final + 1):
        for offset, column in enumerate(checks):
            start = offset * _FIELDS_PER_CHECK
            stop = start + _FIELDS_PER_CHECK
            fields = (_equal(f'{left}{row}', f'{right}{row}')
                      for left, right in zip(live[start:stop], saved[start:stop], strict=True))
            put(f'{column}{row}', '=IFERROR(AND(' + ','.join(fields) + '),FALSE())')
        put(f'D{row}', f'=AND({checks[0]}{row}:{checks[-1]}{row})')
        if row == _HEADER:
            continue

        step, projection = row - _HEADER, row - 1
        year, base_year = f'$A{row}', f'Projection!$B${projection}'
        trial_year, market_year = f'Trial_Projection!$B${projection}', f'Market_Paths!$A${row}'
        active_year = f'{opened}+{step}<={stress_last}'
        if state_scoped:
            active_year = f'AND({oregon},{active_year})'
        put(f'A{row}', f'=IFERROR(IF({active_year},{opened}+{step},""),"")')
        key = f'{year}-{YEAR}+1'
        put(live[0] + str(row), f'=IF(ISNUMBER({year}),{year},"")')
        source = {field: f'INDEX({DATED_SCHEDULE}!${column}$2:${column}${schedule_end},{key})'
                  for field, column in schedule_columns.items()}
        typed = {field: f'{col}{row}' for field, col in zip(source, live[1:], strict=True)}
        policy = _policy_valid(typed, dates, year, f'INDEX({dates},{key})', text_fields, same_year_fields)
        put(f'B{row}', f'=IFERROR(IF({year}="",TRUE(),AND({key}>=1,{key}<{schedule_end},{policy},'
            f'IF({year}<={base_last},AND(ISNUMBER({base_year}),{base_year}={year}),TRUE()))),FALSE())')
        for field, ref in source.items():
            put(typed[field], f'=IF(ISNUMBER({year}),IF(AND({key}>=1,{key}<{schedule_end}),{_typed(ref)},""),"")')
        put(f'C{row}', f'=IFERROR(IF({step}>={trial_count},TRUE(),AND(ISNUMBER({year}),'
            f'ISNUMBER({trial_year}),{trial_year}={year},ISNUMBER({market_year}),{market_year}={year})),FALSE())')

    covered = (f'AND({oregon},OR(EXACT(Inputs!$B$137,"Single"),EXACT(Inputs!$B$137,"Joint")),'
               f'{_integer("Inputs!$B$4",1,3)},{_integer(opened,YEAR-1,9998)},'
               f'{_integer(age,0,125)},{_integer(end_age,f"{age}+1",125)},'
               f'{stress_last}<={opened}+{age_limit},AND(B7:B{final}))')
    put(COVERAGE, f'=IFERROR({covered},FALSE())')
    status = (f'IF(NOT({COVERAGE}),"invalid",IF(COUNTA({saved_range})=0,"missing",'
              f'IF(AND(D{_HEADER}:D{final}),"matching","stale")))')
    put(STATUS, f'=IF({oregon},{status},"inactive")' if state_scoped else '=' + status)
    put(MATCHES, f'=EXACT({STATUS},"matching")')
    put(TRIAL_YEARS, f'=IFERROR(AND({COVERAGE},{_integer(code,0,2207)},{listed_trial},'
        f'IF({code}=0,TRUE(),AND({_integer(trial_count,2,age_limit+1)},'
        f'{trial_count}={trial_age}-{age}+1,ISNUMBER(Market_Paths!$D$3),Market_Paths!$D$3={trial_count},'
        f'ISNUMBER(Trial_Inputs!$B$130),Trial_Inputs!$B$130={opened},AND(C7:C{final})))),FALSE())')
    model.native_names[SHEET] = {
        'OregonReceiptCoverage': '$B$2', 'OregonReceiptMatches': '$B$4',
        'OregonTrialPolicyYears': '$B$5', 'OregonLiveReceipt': live_range, 'OregonSavedReceipt': saved_range,
    }


def configure_diagnostic(model: ModuleType, *, annual_end: int) -> None:
    """Author an opt-in receipt using explicitly fictional future CPI amounts."""
    forecasts = tuple(
        OregonIndexedIncomeForecast(year=year, observed_through_year=2026,
                                    cpi_u_average=Decimal(330 + year - 2028))
        for year in range(2028, YEAR + _LAST_ANNUAL - _FIRST_ANNUAL + 1)
    )
    columns, end = _dated_schedule(model, forecasts)
    model.MODULES.append(DATED_SCHEDULE)
    configure(model, schedule_end=end, annual_end=annual_end, schedule_columns=columns)
