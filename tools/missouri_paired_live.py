"""Stage and audit the private live Missouri worksheet for a named random pair."""

from contextlib import closing
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
from io import BytesIO
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as E
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.utils.cell import column_index_from_string, get_column_letter

import input_order
from missouri_fixed_batch import (
    _PATH_COLUMNS, _WORDS_PER_YEAR, _named_annual_inputs, _named_dated_basis, _require_fixed_rng,
)
from missouri_market_path import _YEARS
from missouri_market_source import _NATIVE_ID_LIMIT, _typed_numeric, _workbook_bytes, require_market_source_inputs
from missouri_market_trials import (
    MissouriMarketTrialResult, MissouriMarketTrials, _EARLY_FIXED, _EARLY_FLEXIBLE, _INFLATION, _LONGEVITY, _MEDICAL_FLOORS,
    _baseline_reserves, _require_request_digest, verify_missouri_market_trial,
)
from missouri_retirement_receipt import RETIREMENT_RECEIPT, RETIREMENT_VERSION
from missouri_reusable_trial import NAMED, NAMED_LEDGER, NAMED_SELECTOR, NAMED_SELECTOR_LINKS
from missouri_trial1_proof import CONTEXT, RECEIPT, _raw_path_formulas, _sheet_names
from missouri_workbook_capture import BODY_COLUMNS, _PRICE_COLUMN, _WORDS, _annual_row, _capture_witness, _value_matches
from missouri_worksheet import _FINE
from package_model import pack, paths, read, x
from xlsx_values import update_sheet


VERSION = 'private-mo-live-paired-trial-v1'
STRESS_VERSION = 'private-mo-live-stress-trial-v1'
CAPTURE_FIRST = 'N'
_FIRST_COLUMN = column_index_from_string(CAPTURE_FIRST)
_LAST_COLUMN = _FIRST_COLUMN + len(BODY_COLUMNS) - 1
_LAST_RANDOM = 2 * _NATIVE_ID_LIMIT
_MEDICAL_GROWTH = f"'{input_order.SHEET}'!{input_order.ENTRIES['B132']}"


def _stress_scope(request: MissouriMarketTrials, enabled: bool, *, retirement: bool = False) -> tuple[int, ...]:
    """Allow a separate typed set of already approved five-year stress selectors."""
    if not enabled:
        return ()
    if any(type(code) is not int for code in request.trial_ids):
        raise ValueError('Supply whole-number Missouri stress IDs.')
    _require_request_digest(request)
    supported = (*_EARLY_FIXED, *_EARLY_FLEXIBLE, *_INFLATION, *_MEDICAL_FLOORS)
    if retirement:
        supported += tuple(_LONGEVITY)
    codes = tuple(code for code in request.trial_ids if code > _LAST_RANDOM)
    if not codes or any(code not in supported for code in codes):
        raise ValueError('Supply approved Missouri stresses within the five-year calendar.')
    if any(code in _MEDICAL_FLOORS for code in codes) and request._gross_healthcare_confirmed is not True:
        raise ValueError('Confirm the approved dated gross healthcare before enabling a Missouri reserve.')
    return codes


def _selector_list(codes: tuple[int, ...]) -> str:
    """Build an exact predicate for the literal sorted or caller-ordered stress IDs."""
    return f'OR({",".join(f"{NAMED_SELECTOR}={code}" for code in codes)})'


def _medical_codes(stresses: tuple[int, ...]) -> tuple[int, ...]:
    """Keep only the prepared dated healthcare stress IDs."""
    return tuple(code for code in stresses if code in _MEDICAL_FLOORS)


def _require_nominal_medical(book: Workbook, request: MissouriMarketTrials, stresses: tuple[int, ...]) -> None:
    """Check the physical common inputs used by the scoped cash-only floors."""
    if _medical_codes(stresses):
        growth = book[input_order.SHEET][input_order.ENTRIES['B132']]
        value = growth.value
        if (request._fixed._market.inflation != 0 or growth.data_type in ('f', 'e')
                or value is not None and (type(value) not in (int, float) or value != 0)):
            raise ValueError('Use approved literal zero growth and baseline inflation for the Missouri reserve.')


def _threshold_cents(reserve: Decimal, trigger: float) -> int:
    """Convert a strict dollar threshold to its exact boundary for whole-cent balances."""
    return int((reserve * Decimal(str(trigger)) * 100).to_integral_value(rounding=ROUND_CEILING))


def _replace_once(formula: str, old: str, updated: str, name: str) -> str:
    """Change only the one reviewed occurrence in the input worksheet's original expression."""
    if formula.count(old) != 1:
        raise ValueError(f'The named source has a different {name} formula.')
    result = formula.replace(old, updated)
    if len(result) > 8192:
        raise ValueError(f'The paired Missouri {name} formula exceeds the spreadsheet limit.')
    return result


def _sheet_values(sheet: E._Element, values: dict[str, str]) -> None:
    """Write the private formulas while retaining the workbook's other cached cells."""
    modified = set(values)
    for cell in sheet.iter(x('c')):
        if cell.get('r') not in modified:
            continue
        formula = cell.find(x('f'))
        if formula is not None:
            cell.remove(formula)
    if update_sheet(sheet, values):
        raise ValueError('The private paired source requires inline text for edited cells.')
    for cell in sheet.iter(x('c')):
        value = values.get(cell.get('r'), '')
        if value.startswith('='):
            cell.remove(cell.find(x('is')))
            cell.attrib.pop('t', None)
            E.SubElement(cell, x('f')).text = value[1:]


def _capture_formulas(request: MissouriMarketTrials, index: int, *, stresses: tuple[int, ...] = ()) -> tuple[str, ...]:
    """Link one writer-ready row to the live market, owned balances, and paid amounts."""
    identity = request._fixed._case.identity
    inputs_name, calc_name = _sheet_names(_YEARS[index])
    entry, calc = f"'{inputs_name}'!", f"'{calc_name}'!"
    market_row, price_row = index + 7, index + 12
    first_word = 5 + index * _WORDS_PER_YEAR
    joint = identity.filing == 'MFJ'
    amounts = tuple(
        value for prefix, row in ((entry, 10), (calc, 6), (calc, 7), (calc, 80))
        for value in (f'{prefix}B{row}', f'{prefix}C{row}' if joint else '""')
    )
    rng = ('Random_Numbers!B3', *(f'Random_Numbers!H{row}' for row in range(first_word, first_word + _WORDS_PER_YEAR)))
    if stresses:
        rng = tuple(f'IF({NAMED_SELECTOR}<={_LAST_RANDOM},{value},"")' for value in rng)
    formulas = (
        NAMED_SELECTOR, rng[0], f'Market_Paths!A{market_row}', f'ROUND(Market_Paths!F{market_row},12)',
        f'ROUND(Market_Paths!AB{market_row},12)', *rng[1:],
        *amounts, f'ROUND(SUM({entry}B11:C11)*100,0)', f'ROUND({entry}B20*100,0)', f'{entry}B21',
        f"'{RECEIPT}'!D{price_row}", f'{entry}B17', f'{entry}B18', f'{entry}B19',
        f'{calc}B13/10000', f'{entry}B16', f'{calc}B25/{_FINE}', f'{calc}C25/{_FINE}' if joint else '""',
        *(f'{calc}{cell}/{_FINE}' for cell in ('B26', 'B30', 'B31', 'B32', 'B33', 'B34', 'B35', 'C35')),
    )
    return tuple(f'=IF(\'{RECEIPT}\'!B9,{formula},"")' for formula in formulas)


def _guards(
    request: MissouriMarketTrials, active_formula: str, receipt_formula: str, stresses: tuple[int, ...],
    *, retirement: bool = False,
) -> tuple[str, str]:
    """Admit only numeric named pairs and enforce the common seed stream of the base ID."""
    limit = request._fixed._market.available
    code = NAMED_SELECTOR
    old = f'{code}>=1,{code}<={limit}'
    new = f'OR(AND({old}),AND({code}>={_NATIVE_ID_LIMIT + 1},{code}<={_NATIVE_ID_LIMIT + limit}))'
    if stresses:
        new = f'OR({new},{_selector_list(stresses)})'
    medical = _medical_codes(stresses)
    if medical:
        growth = _MEDICAL_GROWTH
        valid = (f'AND(NOT(_xlfn.ISFORMULA({growth})),OR(ISBLANK({growth}),AND(ISNUMBER({growth}),{growth}=0)),'
                 'ISNUMBER(Inputs!$B$14),Inputs!$B$14=0)')
        new = f'AND({new},IF({_selector_list(medical)},{valid},TRUE()))'
    context = _replace_once(active_formula, old, new, 'selector range')
    variation = 'Risk_Settings!$B$31'
    context = _replace_once(
        context, f'{variation}>=0,{variation}<=1', f'OR({variation}=0,{variation}=1)', 'return variation',
    )
    original_stream = f'Random_Numbers!B3={code}'
    expected_stream = f'IF({code}>{_NATIVE_ID_LIMIT},{code}-{_NATIVE_ID_LIMIT},{code})'
    if stresses:
        expected_stream = f'IF({code}>{_LAST_RANDOM},1,{expected_stream})'
    version = RETIREMENT_VERSION if retirement else STRESS_VERSION if stresses else VERSION
    receipt = _replace_once(
        receipt_formula, original_stream, f'Random_Numbers!B3={expected_stream}', 'random trial ID',
    ).replace(NAMED, version)
    policy = request._fixed._case.identity.assumptions_sha256
    policy_guard = f"EXACT('{CONTEXT}'!D2,\"{policy}\"),"
    years = f"'{RETIREMENT_RECEIPT}'!B5" if retirement else '6'
    receipt = _replace_once(receipt, 'Market_Paths!D3=6,', f'{policy_guard}Market_Paths!D3={years},', 'dated policy')
    return context, receipt


def _living_formulas(
    request: MissouriMarketTrials, planned: Decimal, index: int, *, compact: bool = False, stresses: tuple[int, ...] = (),
) -> tuple[str, str, str, str | None]:
    """Compile the exact living-only cut and preserve the common dated spending terms."""
    market = request._fixed._market
    period = request._fixed._case._periods[index]
    entry_name, _ = _sheet_names(_YEARS[index])
    entry, price = f"'{entry_name}'!", f"'{RECEIPT}'!D{12 + index}"
    spending, dated = period.spending, period.one_time
    if compact:
        spending, dated = spending.normalize(), dated.normalize()
    current = f'{spending:f}*{price}'
    trigger = _threshold_cents(planned, request._guardrail.trigger)
    multiplier = Decimal(1) - Decimal(str(request._guardrail.flexible_share)) * Decimal(str(request._guardrail.cut))
    if compact:
        multiplier = multiplier.normalize()
    retired = market.ages[index] >= market.retirement
    code = NAMED_SELECTOR
    cut = '0'
    if retired:
        flexible = f'{code}>{_NATIVE_ID_LIMIT}'
        if stresses:
            early = tuple(item for item in stresses if item in _EARLY_FLEXIBLE)
            flexible = f'AND({flexible},{code}<={_LAST_RANDOM})'
            if early:
                flexible = f'OR({flexible},{_selector_list(early)})'
        eligible = f'AND({flexible},ROUND(SUM({entry}B12:C12)*100,0)<{trigger})'
        cut = f'IF({eligible},ROUND((ROUND({current},2)-ROUND({current}*{multiplier:f},2))*100,0),0)'
    old = f'ROUND({current},2)'
    budget = f'={old}-B21/100+ROUND({dated:f}*{price},2)+SUM(B39:C39)'
    medical = _medical_codes(stresses)
    reserve = '=0' if medical else None
    if medical:
        budget += '+B22/100'
        if retired:
            floor = str(_MEDICAL_FLOORS[medical[0]])
            if len(medical) == 2:
                floor = f'IF({code}={medical[0]},{floor},{_MEDICAL_FLOORS[medical[1]]})'
            reserve = f'=IF({_selector_list(medical)},MAX(0,{floor}*100-ROUND(SUM({entry}B39:C39)*100,0)),0)'
    return old, budget, '=' + cut, reserve


def _budgets(
    request: MissouriMarketTrials, planned: Decimal, index: int, original_entry: str, original_guard: str,
    stresses: tuple[int, ...],
) -> tuple[dict[str, str], str]:
    """Preserve the budget proof and independently bind the new cents selected from actual opening cash."""
    entry = f"'{_sheet_names(_YEARS[index])[0]}'!"
    old, budget, cut, reserve = _living_formulas(request, planned, index, stresses=stresses)
    if original_entry != budget.replace('-B21/100', '').replace('+B22/100', ''):
        raise ValueError('The named source has a different annual expenses formula.')
    guard = _replace_once(original_guard, old, f'{old}-{entry}B21/100', 'annual budget proof')
    guard = _replace_once(guard, f'ROUND({entry}B20*100,0)=', f'{entry}B21={cut[1:]},ROUND({entry}B20*100,0)=',
                          'annual living cut proof')
    entries = {'B20': budget, 'B21': cut}
    if reserve is not None:
        entries.update({'A22': 'Additional healthcare reserve in cents', 'B22': reserve})
        rate = f'Market_Paths!I{index + 7}'
        basis = f'IF({_selector_list(_medical_codes(stresses))},AND(ISNUMBER({rate}),{rate}=1),TRUE())'
        guard = _replace_once(guard, f'ROUND({entry}B20*100,0)=',
                              f'{basis},{entry}B22={reserve[1:]},ROUND({entry}B20*100,0)=', 'healthcare reserve basis')
        guard = _replace_once(guard, ')*100,0)),FALSE())', f'+{entry}B22/100)*100,0)),FALSE())',
                              'annual healthcare obligation')
    return entries, guard


def stage_missouri_paired_live(
    named_source: Path, request: MissouriMarketTrials, output: Path, *, named_sha256: str, with_stresses: bool = False,
) -> None:
    """Create a self-contained five-year paired calculation from the named original."""
    _stage_missouri_paired_live(named_source, request, output, named_sha256=named_sha256,
                                with_stresses=with_stresses, retirement=False)


def _stage_missouri_paired_live(
    named_source: Path, request: MissouriMarketTrials, output: Path, *, named_sha256: str, with_stresses: bool,
    retirement: bool,
) -> None:
    """Write five-year evidence or the temporary input to the complete retirement author."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free workbook for the Missouri paired trial.')
    payload = _workbook_bytes(named_source)
    fixed, case = request._fixed, request._fixed._case
    stresses = _stress_scope(request, with_stresses, retirement=retirement)
    version = RETIREMENT_VERSION if retirement else STRESS_VERSION if stresses else VERSION
    if fixed.controls.volatility not in (0, 1):
        raise ValueError('The reviewed paired worksheet requires return variation 0 or 1.')
    if sha256(payload).hexdigest() != named_sha256:
        raise ValueError('Use the exact approved Missouri named source bytes.')
    with ZipFile(BytesIO(payload)) as archive:
        if not {CONTEXT, RECEIPT, NAMED_LEDGER, 'Market_Paths', 'Risk_Data'}.issubset(paths(archive)):
            raise ValueError('Use the complete Missouri named source workbook.')
    if dict(fixed._shape) != _raw_path_formulas(payload, columns=_PATH_COLUMNS, opening=('F6',)):
        raise ValueError('Use the exact approved Missouri named source bytes.')
    _require_fixed_rng(payload)
    market = fixed._market
    planned = _baseline_reserves(request)
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        pins = (case.identity.source_sha256, fixed.aged_sha256, NAMED)
        if (tuple(book[CONTEXT][f'B{row}'].value for row in (2, 3, 4)) != pins
                or tuple(book[RECEIPT][f'B{row}'].value for row in (2, 3, 4)) != pins
                or book['Risk_Data']['Z2'].value != NAMED or book['Risk_Data']['Z6'].value is not None
                or require_market_source_inputs(book, case) != market):
            raise ValueError('Use the matching named source, donor, and uncommitted worksheet.')
        _named_dated_basis(book, case)
        _named_annual_inputs(book, case)
        _require_nominal_medical(book, request, stresses)
        context, gate = _guards(request, book[CONTEXT]['B5'].value, book[RECEIPT]['B5'].value, stresses,
                                retirement=retirement)
        edits = {
            CONTEXT: {'B4': version, 'B5': context, 'D2': case.identity.assumptions_sha256},
            RECEIPT: {'B4': version, 'B5': gate, 'A10': 'Selected paired trial'},
            'Risk_Data': {'Z2': version},
            NAMED_LEDGER: {
                'A1': 'Missouri paired trial', 'A2': 'Private five-year path from the selected pair and market settings.',
                'A3': (f'=IF(\'{RECEIPT}\'!B9,"Verified paired trial "&{NAMED_SELECTOR},'
                       '"Choose the prepared case and a supported whole-number paired trial.")'),
                'A4': f'Fixed 1–{market.available:,}. Add 1,000 for flexible spending. Choose 0 to return to the plan.',
                **{f'{get_column_letter(column)}8': label
                   for column, label in enumerate(BODY_COLUMNS, _FIRST_COLUMN)},
            },
        }
        if stresses:
            edits[CONTEXT]['D3'] = ','.join(map(str, stresses))
            edits[RECEIPT]['A10'] = 'Selected private trial'
            edits[NAMED_LEDGER].update({
                'A1': 'Missouri paired and stress trials',
                'A2': 'Private five-year path for the selected pair or named stress.',
                'A3': (f'=IF(\'{RECEIPT}\'!B9,"Verified trial "&{NAMED_SELECTOR},'
                       '"Choose the prepared case and a reviewed trial number.")'),
                'A4': (f'Fixed 1–{market.available:,}. Add 1,000 for flexible spending. '
                       'Use a reviewed stress ending by 2031 or choose 0 to return to the plan.'),
            })
        if retirement:
            selector_checks = (f'ISNUMBER({NAMED_SELECTOR}),NOT(_xlfn.ISFORMULA({NAMED_SELECTOR})),'
                               f'{NAMED_SELECTOR}=INT({NAMED_SELECTOR}),{NAMED_SELECTOR}>=1,'
                               f'{NAMED_SELECTOR}<={market.available},')
            original = book[CONTEXT]['B5'].value
            settings = _replace_once(original, selector_checks, '', 'retirement selector controls')
            variation = 'Risk_Settings!$B$31'
            edits[CONTEXT]['D5'] = _replace_once(
                settings, f'{variation}>=0,{variation}<=1', f'OR({variation}=0,{variation}=1)', 'return variation',
            )
            original_horizon = book['Market_Paths']['D3'].value
            statement = _replace_once(original_horizon, f"'{CONTEXT}'!B5,6,0)",
                                      f"'{CONTEXT}'!B5,'{RETIREMENT_RECEIPT}'!B5,0)", 'common retirement horizon')
            market_edits = {'D3': statement}
            retirement_sheet = f"'{RETIREMENT_RECEIPT}'!"
            scope = 'EXACT(Inputs!$B$136,"MO")'
            limits = dict(min_row=7, max_row=6 + (105 - case.opening.owners[0].age), min_col=31, max_col=32,
                          values_only=True)
            for row, (nominal, real) in enumerate(book['Market_Paths'].iter_rows(**limits), 7):
                cut, index = f'{retirement_sheet}AF{row + 2}', f'{retirement_sheet}AG{row + 2}'
                reportable = f'AND({retirement_sheet}$B$6,ISNUMBER({cut}),ISNUMBER({index}),{index}>0)'
                market_edits[f'AE{row}'] = f'=IF({scope},IF({reportable},{cut}/100,0),{nominal[1:]})'
                market_edits[f'AF{row}'] = f'=IF({scope},IF({reportable},AE{row}/{index},0),{real[1:]})'
            edits['Market_Paths'] = market_edits
        for index, year in enumerate(_YEARS):
            entry, _ = _sheet_names(year)
            checked = f'J{index + 12}'
            slots = ('B21', 'B22') if _medical_codes(stresses) else ('B21',)
            if any(book[entry][address].value is not None for address in slots):
                raise ValueError(f'The named source already has a value in the {year} paired budget slot.')
            entries, guard = _budgets(
                request, planned[index], index, book[entry]['B20'].value, book[RECEIPT][checked].value, stresses,
            )
            edits[entry] = entries
            edits[RECEIPT][checked] = guard
            cells = _capture_formulas(request, index, stresses=stresses)
            edits[NAMED_LEDGER].update({f'{get_column_letter(column)}{index + 9}': formula
                                        for column, formula in enumerate(cells, _FIRST_COLUMN)})
    with ZipFile(BytesIO(payload)) as source, TemporaryDirectory(dir=output.parent) as folder:
        changed = {}
        files = paths(source)
        for name, values in edits.items():
            part = files[name]
            sheet = read(source, part)
            _sheet_values(sheet, values)
            changed[part] = pack(sheet)
        staged = Path(folder) / 'paired.xlsx'
        with ZipFile(staged, 'x', ZIP_DEFLATED) as target:
            for item in source.infolist():
                target.writestr(item, changed[item.filename] if item.filename in changed else source.read(item.filename))
        link(staged, output)


def read_missouri_paired_live(
    saved: Path, request: MissouriMarketTrials, *, trial_id: int, with_stresses: bool = False,
) -> MissouriMarketTrialResult:
    """Read the real selected row from a reopened workbook and independently reprice its fiscal cash."""
    return _read_missouri_paired_live(saved, request, trial_id=trial_id, with_stresses=with_stresses)[0]


def _read_missouri_paired_live(
    saved: Path, request: MissouriMarketTrials, *, trial_id: int, with_stresses: bool = False,
) -> tuple[MissouriMarketTrialResult, str]:
    """Return the independently priced result and the hash of the exact verified save."""
    fixed, case = request._fixed, request._fixed._case
    stresses = _stress_scope(request, with_stresses)
    version = STRESS_VERSION if stresses else VERSION
    if (type(trial_id) is not int or trial_id not in request.trial_ids
            or not (1 <= trial_id <= _LAST_RANDOM or trial_id in stresses)):
        raise ValueError('Choose a requested Missouri paired or stress trial.')
    if fixed.controls.volatility not in (0, 1):
        raise ValueError('The reviewed paired worksheet requires return variation 0 or 1.')
    payload = _workbook_bytes(saved)
    if dict(fixed._shape) != _raw_path_formulas(payload, columns=_PATH_COLUMNS, opening=('F6',)):
        raise ValueError('The saved Missouri paired market expressions differ from the approved source.')
    _require_fixed_rng(payload)
    planned = _baseline_reserves(request)
    with (closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as raw,
          closing(load_workbook(BytesIO(payload), read_only=True, data_only=True, keep_links=False)) as book):
        controls = fixed.controls
        status, ledger = book[RECEIPT], book[NAMED_LEDGER]
        before = (case.identity.source_sha256, fixed.aged_sha256, version)
        risk_controls = {'B30': controls.seed, 'B31': controls.volatility, 'B32': int(controls.vary_inflation)}
        base_trial = 1 if trial_id in stresses else (trial_id - 1) % _NATIVE_ID_LIMIT + 1
        if (tuple(status[f'B{row}'].value for row in (2, 3, 4)) != before
                or book['Risk_Data']['Z2'].value != version or raw[CONTEXT]['D2'].value != case.identity.assumptions_sha256
                or stresses and raw[CONTEXT]['D3'].value != ','.join(map(str, stresses))
                or any(book['Risk_Data'][f'Z{row}'].value is not None for row in range(6, 12))
                or any(_typed_numeric(book[tab], cell) != 0 for tab, cell in
                       (('Risk_Trials', 'C7'), ('Trial_Inputs', 'B70'), ('Inputs', 'B70')))
                or status['B5'].value is not True or status['B9'].value is not True
                or _typed_numeric(raw['Risk_Trials'], 'B3') != trial_id
                or _typed_numeric(status, 'B10') != trial_id
                or _typed_numeric(book['Market_Paths'], 'B3') != trial_id
                or _typed_numeric(book['Random_Numbers'], 'B3') != base_trial
                or tuple(raw[tab]['B3'].value for tab in ('Market_Paths', 'Random_Numbers')) != NAMED_SELECTOR_LINKS
                or require_market_source_inputs(raw, case) != fixed._market
                or any(Decimal(str(_typed_numeric(raw['Risk_Settings'], cell))) != value
                       or Decimal(str(_typed_numeric(book['Risk_Settings'], cell))) != value
                       for cell, value in risk_controls.items())):
            raise ValueError('Use a complete approved Missouri paired trial save with literal source controls.')
        _named_dated_basis(raw, case)
        _named_annual_inputs(raw, case)
        _require_nominal_medical(raw, request, stresses)
        for index, year in enumerate(_YEARS):
            budget_tab = raw[_sheet_names(year)[0]]
            forms = tuple(_living_formulas(request, planned[index], index, compact=compact, stresses=stresses)[1:]
                          for compact in (False, True))
            reserve = budget_tab['B22'].value if _medical_codes(stresses) else None
            if (budget_tab['B20'].value, budget_tab['B21'].value, reserve) not in forms:
                raise ValueError(f'The Missouri paired {year} living formula differs from the reviewed source.')
        extent = dict(min_row=9, max_row=13, min_col=_FIRST_COLUMN, max_col=_LAST_COLUMN, values_only=True)
        formulas = raw[NAMED_LEDGER].iter_rows(**extent)
        for index, actual in enumerate(formulas):
            if actual != _capture_formulas(request, index, stresses=stresses):
                raise ValueError(f'The Missouri paired {_YEARS[index]} capture differs from the approved worksheet formulas.')
        rows = tuple(tuple(Decimal(str(value)) if type(value) in (int, float) else value for value in row)
                     for row in ledger.iter_rows(**extent))
    captured = _capture_witness(request, trial_id, rows)
    result = verify_missouri_market_trial(request, captured)
    for index, (actual, fiscal) in enumerate(zip(rows, result.result.years, strict=True)):
        expected = _annual_row(result, index, fiscal)
        for col in range(_WORDS.stop, len(BODY_COLUMNS)):
            if not _value_matches(actual[col], expected[col], monetary=col >= _PRICE_COLUMN):
                raise ValueError(f'The Missouri paired {fiscal.rates.year} capture differs at {BODY_COLUMNS[col]}.')
    return result, sha256(payload).hexdigest()
