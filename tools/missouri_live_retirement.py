"""Compile the selected Missouri retirement tape into guarded native cash worksheets."""

from decimal import Decimal
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl.utils.cell import get_column_letter

from author_model import author
from missouri_2032_cash_workbook import _LiveCashLinks
from missouri_fixed_batch import _WORDS_PER_YEAR
from missouri_later_cash_workbook import _compile_years, _names
from missouri_later_ira import MissouriLaterCashInputs, MissouriLaterCashYear
from missouri_market_trials import (
    MissouriMarketTrials, _EARLY_FIXED, _EARLY_FLEXIBLE, _INFLATION, _LONGEVITY, _MEDICAL_FLOORS,
    _require_request_digest, _reserve,
)
from missouri_paired_live import _capture_formulas, _stage_missouri_paired_live, _threshold_cents
from missouri_retirement_batch import _retirement_calendar, _retirement_reference
from missouri_retirement_receipt import (
    AUX_COLUMNS, BODY_COLUMNS, CAPTURE_FIRST_COL, CAPTURE_FIRST_ROW, RETIREMENT_RECEIPT, RETIREMENT_VERSION,
)
from missouri_retirement_medical import _IRMAA_LIMITS
from missouri_reusable_trial import NAMED_SELECTOR
from missouri_mount_parts import _mount_parts
from missouri_trial1_proof import CONTEXT, RECEIPT, _formula_identity, _raw_path_formulas, _sheet_names
from package_model import paths, read
from risk_engine.missouri_exact_cash import FINE_PER_CENT



def _ref(sheet: str) -> str:
    """Return one safely qualified compiler-owned worksheet name."""
    return f"'{sheet}'!"


def _cash_links(
    request: MissouriMarketTrials, period: MissouriLaterCashInputs, expected: MissouriLaterCashYear,
) -> _LiveCashLinks:
    """Read the current tape and preceding authoritative owner, tax and cash amounts."""
    year = period.policy.year
    owner = 'BC'[request._fixed._case.traditional_owner - 1]
    joint = request._fixed._case.opening.filing == 'MFJ'
    offset = year - 2032
    active = f"{_ref(RETIREMENT_RECEIPT)}C{offset + 9}"
    prefix = _ref(RECEIPT)
    current_market_row = 12 + offset
    price = f'{prefix}D16' if not offset else f'{_ref(_names(year - 1)[0])}B28'
    lookback = _sheet_names(year - 2)[1] if offset < 2 else _names(year - 2)[1]
    baseline = Decimal(str(request._fixed._market.inflation))
    inputs = {
        'B22': f'={_ref(lookback)}B8',
        'B28': f'={price}*(1+B34)',
        'B29': f'=ROUND(Market_Paths!AB{current_market_row},12)',
        'B34': f'=ROUND(Market_Paths!F{current_market_row},12)',
    }
    guardrail = request._guardrail
    cutoff = _threshold_cents(_reserve(expected.opening), guardrail.trigger)
    multiplier = Decimal(1) - Decimal(str(guardrail.cut)) * Decimal(str(guardrail.flexible_share))
    code = NAMED_SELECTOR
    base_medical = int(sum((person.cash_cost.dollars for person in period.medical), Decimal(0)).scaleb(2))
    floor = (f'IF({code}=2206,{int(_MEDICAL_FLOORS[2206] * 100)},'
             f'IF({code}=2207,{int(_MEDICAL_FLOORS[2207] * 100)},0))')
    inputs['B26'] = f'=MAX({base_medical},{floor})'
    flexible = f'OR(AND({code}>1000,{code}<=2000),AND({code}>=2101,{code}<=2113))'
    inputs['B27'] = (f'=IF(AND({flexible},{owner}31<{cutoff}),'
                     f'ROUND(B24*B28,0)-ROUND(B24*B28*{multiplier:f},0),0)')
    if not offset:
        previous = _ref(_sheet_names(2031)[1])
        inputs[f'{owner}31'] = f'={previous}{owner}80'
        carry = {}
        for current, old in ((11, 'B34'), (16, 'B35'), (17, 'C35')):
            carry[f'B{current}'] = f'=QUOTIENT({previous}{old},{FINE_PER_CENT})'
            carry[f'C{current}'] = f'=MOD({previous}{old},{FINE_PER_CENT})'
        prior_ready = f'{prefix}B9'
    else:
        previous = _ref(_names(year - 1)[3])
        inputs[f'{owner}31'] = f'={previous}B45'
        carry = {f'{col}{current}': f'={previous}{col}{old}' for col in 'BC'
                 for current, old in ((11, 40), (16, 43), (17, 44))}
        prior_ready = f'EXACT({previous}B2,"Ready")'
    entry = _ref(_names(year)[0])
    magi, index = f'{entry}B22', f'{entry}B28'
    low = (2 if joint else 1) * 100_000
    top = (1500 if joint else 1000) * 100
    irmaa = (
        f'{magi}<={low}*ROUND({_IRMAA_LIMITS[0]}*{index}/1000,0),'
        f'{magi}<{top}*ROUND({_IRMAA_LIMITS[-1]}*MAX(1,{index}/(1+{baseline:f}))/1000,0)'
    )
    ready = f'AND({active},{prior_ready},ISNUMBER({magi}),{irmaa})'
    current = f'AND({active},{prior_ready})'
    inputs = {cell: f'=IF({current},{formula[1:]},0)' for cell, formula in inputs.items()}
    carry = {cell: f'=IF({current},{formula[1:]},0)' for cell, formula in carry.items()}
    return _LiveCashLinks(inputs, carry, ready)


def _dollars(sheet: str, row: int) -> str:
    """Represent the carried cents and exact remainder in common dollars."""
    return f'({sheet}B{row}+{sheet}C{row}/{FINE_PER_CENT})/100'


def _capture_late(year: int, *, owner: int, joint: bool) -> tuple[str, ...]:
    """Expose a late year in the same typed order as the common Missouri cash receipt."""
    entry, tax, draw, cash = map(_ref, _names(year))
    code = NAMED_SELECTOR
    source, first_word = year - 2020, 5 + (year - 2027) * _WORDS_PER_YEAR
    rng = ('Random_Numbers!B3', *(f'Random_Numbers!H{row}' for row in range(first_word, first_word + _WORDS_PER_YEAR)))
    rng = tuple(f'IF({code}<=2000,{value},"")' for value in rng)
    owners = (
        f'{entry}B10', f'{entry}C10' if joint else '""',
        f'{entry}B31', f'{entry}C31' if joint else '""',
        f'{draw}D4', f'{draw}E4' if joint else '""',
        f'{cash}B45' if owner == 1 else '0',
        (f'{cash}B45' if owner == 2 else '0') if joint else '""',
    )
    return (
        code, rng[0], f'Market_Paths!A{source}', f'{entry}B34', f'{entry}B29', *rng[1:], *owners,
        '0', f'{cash}B18', f'{entry}B27', f'{entry}B28', *(_dollars(cash, row) for row in (11, 16, 17)),
        _dollars(cash, 19), '0', f'{tax}B25/100000000000', f'{tax}C25/100000000000' if joint else '""',
        *(_dollars(cash, row) for row in (31, 32, 33, 34, 35, 40, 43, 44)),
    )


def _write_fields(
    receipt: dict[str, object], row: int, gate: str, expressions: tuple[str, ...], *, first: int,
) -> None:
    """Put a selected year into the guarded, fixed-column reader block."""
    receipt.update({f'{get_column_letter(column)}{row}': f'=IF({gate},{value},"")'
                    for column, value in enumerate(expressions, first)})


def missouri_retirement_sheets(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], *,
    end_age: int,
) -> dict[str, dict[str, object]]:
    """Author the long-horizon cash grid against the live five-year Missouri receipt."""
    _require_request_digest(request)
    inflation = _retirement_calendar(request, years, end_age)
    _, _, planned = _retirement_reference(source, request, years, inflation)
    case = request._fixed._case
    route = _ref(RECEIPT)
    code = NAMED_SELECTOR
    opening_age = case.opening.owners[0].age
    shape = _raw_path_formulas(source.read_bytes(), periods=5 + len(years))
    age = f'MAX({end_age},IF({code}=2203,100,IF(OR({code}=2204,{code}=2205),105,0)))'
    versions = f'EXACT({route}B4,"{RETIREMENT_VERSION}")'
    general = f'{_ref(CONTEXT)}D5'
    receipt: dict[str, object] = {
        'A1': 'Private Missouri live retirement receipt',
        'A2': 'Version', 'B2': RETIREMENT_VERSION,
        'A3': 'Selected trial', 'B3': f'=IF(B6,{code},"")',
        'A4': 'Market inputs ready',
        'B4': (f'=IFERROR(AND(NOT(_xlfn.ISFORMULA(B2)),EXACT(B2,"{RETIREMENT_VERSION}"),{versions},'
               f'_xlfn.ISFORMULA({general}),{general}),FALSE())'),
        'A5': 'Selected calendar rows', 'B5': f'={age}-{opening_age}+1',
        'A6': 'Selected retirement path ready',
        'B6': (f'=IFERROR(AND(B4,{route}B9,{versions},Market_Paths!D3=B5,'
               f'COUNTIF(D9:D{8 + len(years)},TRUE)=B5-6),FALSE())'),
        'A8': 'Calendar year', 'B8': 'Selected', 'C8': 'Market rows match', 'D8': 'Cash closed',
        'E8': 'Lookback MAGI cents', 'F8': 'Closing owner IRA cents',
    }
    receipt.update({f'{get_column_letter(column)}8': label
                    for column, label in enumerate((*BODY_COLUMNS, *AUX_COLUMNS), CAPTURE_FIRST_COL)})
    stresses = (*_EARLY_FIXED, *_EARLY_FLEXIBLE, *_INFLATION, *_LONGEVITY, *_MEDICAL_FLOORS)
    for index, period in enumerate(case._periods):
        early_capture = _capture_formulas(request, index, stresses=stresses)
        early = _ref(_sheet_names(period.policy.year)[0])
        price = f'{route}D{12 + index}'
        aux = (f'ROUND({period.spending:f}*{price},2)-{early}B21/100',
               f'ROUND({period.one_time:f}*{price},2)', f'SUM({early}B39:C39)+{early}B22/100',
               f'SUM({early}B13:C13)')
        _write_fields(receipt, CAPTURE_FIRST_ROW + index, '$B$6',
                      (*(value[1:] for value in early_capture), *aux), first=CAPTURE_FIRST_COL)
    sheets = {RETIREMENT_RECEIPT: receipt}
    _compile_years(sheets, case, years, planned, live_links=lambda row, anchor: _cash_links(request, row, anchor))
    for index, year in enumerate(years):
        date, row, market_row = year.policy.year, 9 + index, 12 + index
        entry, _, _, cash = map(_ref, _names(date))
        refs = tuple(f'Market_Paths!{col}{market_row}' for col in ('A', 'F', 'AB'))
        structures = ','.join(_formula_identity(ref, f'{dest}{row}', scalar_index=dest == 'I')
                              for ref, dest in zip(refs, 'GHI', strict=True))
        receipt.update({
            f'A{row}': date,
            f'B{row}': f'=AND({route}B5,{row - 2}<=$B$5)',
            f'C{row}': (f'=IFERROR(IF(B{row},AND(COUNT({",".join(refs)})=3,{refs[0]}=A{row},{structures}),'
                        'FALSE()),FALSE())'),
            f'D{row}': f'=AND(B{row},EXACT({cash}B2,"Ready"))',
            f'E{row}': f'=IF(D{row},{entry}B22,"")',
            f'F{row}': f'=IF(D{row},{cash}B45,"")',
            **{f'{column}{row}': shape[f'{src}{market_row}'] for column, src in zip('GHI', ('A', 'F', 'AB'), strict=True)},
        })
        captures = _capture_late(date, owner=case.traditional_owner, joint=case.opening.filing == 'MFJ')
        aux = (f'(ROUND({entry}B24*{entry}B28,0)-{entry}B27)/100',
               f'ROUND({entry}B25*{entry}B28,0)/100', f'{entry}B26/100',
               f'SUM({entry}B32:C32)/100')
        _write_fields(receipt, row + 5, f'AND($B$6,D{row})', (*captures, *aux), first=CAPTURE_FIRST_COL)
    return sheets


def stage_missouri_live_retirement(
    source: Path, named_source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...],
    output: Path, *, named_sha256: str, end_age: int,
) -> None:
    """Mount the guarded live continuation on a separate approved macro-free workbook."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free Missouri retirement workbook.')
    checked_stresses = {*_EARLY_FIXED, *_EARLY_FLEXIBLE, *_INFLATION, *_LONGEVITY, *_MEDICAL_FLOORS}
    if checked_stresses - set(request.trial_ids):
        raise ValueError('Supply the approved Missouri request with all 33 retirement stresses.')
    worksheets = missouri_retirement_sheets(source, request, years, end_age=end_age)
    with TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        paired, donor, candidate = (work / name for name in ('paired.xlsx', 'cash.xlsx', 'candidate.xlsx'))
        _stage_missouri_paired_live(named_source, request, paired, named_sha256=named_sha256,
                                    with_stresses=True, retirement=True)
        author({'order': list(worksheets), 'cells': worksheets}, donor)
        with ZipFile(paired) as base, ZipFile(donor) as addition, ZipFile(candidate, 'x', ZIP_DEFLATED) as target:
            if set(worksheets).intersection(paths(base)):
                raise ValueError('The Missouri source already contains a retirement worksheet.')
            sheets = {name: read(addition, part) for name, part in paths(addition).items()}
            changed = _mount_parts(base, sheets)
            for item in base.infolist():
                payload = changed.pop(item.filename) if item.filename in changed else base.read(item.filename)
                target.writestr(item, payload)
            for part, payload in changed.items():
                target.writestr(part, payload)
        link(candidate, output)
