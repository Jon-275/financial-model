"""Read a private Missouri audit table from the same save as its named anchor."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from lxml.etree import _Element
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from missouri_fixed_batch import (
    MissouriFixedTrialWitness, _MAX_TRIALS, _NATIVE_ID_LIMIT, _WORDS_PER_YEAR, _read_missouri_fixed_trial_witness,
    _workbook_bytes,
)
from missouri_market_path import MissouriMarketClose, MissouriMarketPath, MissouriMarketYear, _RATE_GRID, _YEARS
from missouri_market_trials import (
    MissouriMarketTrialResult, MissouriMarketTrialWitness, MissouriMarketTrials, MissouriMarketTrialsReceipt,
    verify_missouri_market_trials,
)
from native_random import MASK
from package_model import paths, read, shared_strings, x


SHEET = 'Missouri Market Capture'
SCHEMA = 'private-mo-native-capture-v1'
HEADER_COLUMNS = (
    'Schema', 'Status', 'Request SHA-256', 'Fixed SHA-256', 'Source SHA-256', 'Aged donor SHA-256',
    'Policy assumptions SHA-256', 'Anchor fixed ID', 'Scenario', 'State', 'Filing profile', 'Owner with IRA',
    'Source seed', 'Return variation', 'Variable CPI', 'Annual rows',
)
BODY_COLUMNS = (
    'Trial ID', 'Random trial ID', 'Fiscal year', 'Inflation', 'Traditional return',
    *(f'RNG word {draw}' for draw in range(1, _WORDS_PER_YEAR + 1)),
    'Owner 1 opening age', 'Owner 2 opening age', 'Owner 1 opening IRA cents', 'Owner 2 opening IRA cents',
    'Owner 1 IRA draw cents', 'Owner 2 IRA draw cents', 'Owner 1 closing IRA cents', 'Owner 2 closing IRA cents',
    'Ordinary income cents', 'Current bills due cents', 'Living cost cut cents', 'Price index',
    'Opening cash', 'Opening tax due', 'Opening bills due', 'Federal income tax', 'Federal payroll tax',
    'Missouri owner 1 tax', 'Missouri owner 2 tax', 'Current tax due',
    'Prior tax paid', 'Current tax paid', 'Prior bills paid', 'Current bills paid',
    'Closing cash', 'Closing tax due', 'Closing bills due',
)
_MAX_ANNUAL_ROWS = (2 * _MAX_TRIALS + 30) * len(_YEARS)
_MAX_TABLE_BYTES = 2_000_000
_MONEY_EPSILON = Decimal('.00000001')
_RATE_EPSILON = Decimal('.000000000000001')
_NUMERIC_RATE_FIELDS = slice(3, 5)
_WORDS = slice(5, 5 + _WORDS_PER_YEAR)
_PRICE_COLUMN = BODY_COLUMNS.index('Price index')
_Cell = Decimal | str | None
_Field = int | Decimal | str | None


@dataclass(frozen=True, slots=True)
class MissouriWorkbookCapture:
    """Expose the full independent replay only for a consistent workbook snapshot."""

    workbook_sha256: str
    anchor: MissouriFixedTrialWitness
    receipt: MissouriMarketTrialsReceipt


def _header(request: MissouriMarketTrials, anchor_id: int) -> tuple[_Field, ...]:
    """Summarize the already approved case as literals writable through a VBA array."""
    fixed = request._fixed
    identity, controls = fixed._case.identity, fixed.controls
    if type(anchor_id) is not int or anchor_id not in fixed.trial_ids or anchor_id not in request.trial_ids:
        raise ValueError('Use an approved fixed ID in the capture request as the Missouri anchor.')
    profile = 'Joint' if identity.filing == 'MFJ' else identity.filing
    return (
        SCHEMA, 'Complete', request.snapshot_sha256, fixed.snapshot_sha256, identity.source_sha256,
        fixed.aged_sha256, identity.assumptions_sha256, anchor_id, identity.scenario_number, 'MO', profile,
        fixed._case.traditional_owner, controls.seed, controls.volatility, int(controls.vary_inflation),
        len(request.trial_ids) * len(_YEARS),
    )


def _annual_row(trial: MissouriMarketTrialResult, index: int, fiscal: MissouriMarketClose) -> tuple[_Field, ...]:
    """Project the dated reserve, owner draw, taxes and complete cash carry for readback."""
    cash, close = fiscal.settlement, fiscal.closing
    opening = cash.opening
    quote = cash.funding.quote
    opening_ages = tuple(owner.age for owner in opening.owners)
    opening_balances = tuple(int(owner.balance.scaleb(2)) for owner in opening.owners)
    closing_balances = tuple(int(owner.balance.scaleb(2)) for owner in close.owners)
    state = tuple(Decimal(str(value)) for value in quote.missouri.tax.owner_tax)
    payroll = Decimal(str(quote.federal_payroll_tax))
    federal = quote.cash_tax_due - payroll - sum(state)
    words: tuple[int | None, ...] = trial.witness.words[index * _WORDS_PER_YEAR:(index + 1) * _WORDS_PER_YEAR]
    if trial.witness.random_trial_id is None:
        words = (None,) * _WORDS_PER_YEAR
    owner_fields = (opening_ages, opening_balances, cash.funding.owner_draw_cents, closing_balances)
    return (
        trial.trial_id, trial.witness.random_trial_id, fiscal.rates.year,
        fiscal.rates.inflation, fiscal.rates.traditional_return, *words,
        *(value for group in owner_fields for value in (group[0], group[1] if len(group) == 2 else None)),
        cash.ordinary_income_cents, cash.bills_due_cents, int(trial.spending_cuts[index].scaleb(2)), fiscal.price_index,
        opening.cash, opening.tax_payable, opening.bills_payable, federal, payroll,
        state[0], state[1] if len(state) == 2 else None, quote.cash_tax_due, cash.prior_tax_paid, cash.current_tax_paid,
        cash.prior_bills_paid, cash.current_bills_paid, close.cash, close.tax_payable, close.bills_payable,
    )


def workbook_capture_rows(
    request: MissouriMarketTrials, receipt: MissouriMarketTrialsReceipt, *, anchor_id: int,
) -> tuple[tuple[_Field, ...], ...]:
    """Lay out a verified headless receipt for the independently tested worksheet contract."""
    if (receipt.snapshot_sha256 != request.snapshot_sha256
            or tuple(trial.trial_id for trial in receipt.trials) != request.trial_ids):
        raise ValueError('Use a complete matching Missouri receipt to lay out the audit table.')
    return (HEADER_COLUMNS, _header(request, anchor_id), (), BODY_COLUMNS,
            *(_annual_row(trial, index, year)
              for trial in receipt.trials for index, year in enumerate(trial.result.years)))


def _literal(cell: _Element, strings: list[str]) -> _Cell:
    """Decode an actual worksheet literal without accepting formulas or logical aliases."""
    if cell.find(x('f')) is not None:
        raise ValueError('The Missouri capture sheet requires literal values.')
    kind, value = cell.get('t', 'n'), cell.findtext(x('v'))
    if kind == 'inlineStr':
        content = cell.find(x('is'))
        return ''.join(content.itertext()) if content is not None else None
    if value is None:
        return None
    if kind == 's' and value.isascii() and value.isdigit() and 0 <= int(value) < len(strings):
        return strings[int(value)]
    if kind == 'n':
        try:
            number = Decimal(value)
        except InvalidOperation:
            number = Decimal('NaN')
        if number.is_finite():
            return number
    raise ValueError('The Missouri capture sheet requires finite numeric and text literals.')


def _read_rows(payload: bytes, annual_count: int) -> tuple[tuple[_Cell, ...], ...]:
    """Read only one bounded literal range and refuse duplicate, missing or trailing evidence."""
    if not 0 < annual_count <= _MAX_ANNUAL_ROWS:
        raise ValueError('The Missouri capture row count exceeds the private 25-pair contract.')
    count = annual_count + 4
    table: list[list[_Cell]] = [[None] * len(BODY_COLUMNS) for _ in range(count)]
    seen, occupied = set(), set()
    with ZipFile(BytesIO(payload)) as archive:
        book = read(archive, 'xl/workbook.xml')
        sheets = [item for item in book.find(x('sheets')) if item.get('name') == SHEET]
        if len(sheets) != 1:
            raise ValueError('Use one complete Missouri capture sheet in the named workbook save.')
        path = paths(archive)[SHEET]
        parts = [item for item in archive.infolist() if item.filename == path]
        if len(parts) != 1 or parts[0].file_size > _MAX_TABLE_BYTES:
            raise ValueError('The Missouri capture sheet is duplicated or exceeds the bounded size.')
        root = read(archive, path)
        strings = shared_strings(archive)
    for cell in root.findall(f'{x("sheetData")}/{x("row")}/{x("c")}'):
        address = cell.get('r', '')
        column, row = coordinate_from_string(address)
        position = column_index_from_string(column)
        if (row, position) in seen:
            raise ValueError('The Missouri capture sheet has duplicate cell references.')
        seen.add((row, position))
        value = _literal(cell, strings)
        if value is None:
            continue
        if row > count or position > len(BODY_COLUMNS):
            raise ValueError('The Missouri capture row count or column count differs from the expected range.')
        table[row - 1][position - 1] = value
        occupied.add(row)
    if occupied != set(range(1, count + 1)) - {3}:
        raise ValueError('The Missouri capture row count differs from the complete expected range.')
    return tuple(tuple(row) for row in table)


def _value_matches(actual: _Cell, expected: _Field, *, monetary: bool = False) -> bool:
    """Require typed literal identity and allow only sub-cent workbook serialization error for dollars."""
    if expected is None or isinstance(expected, str):
        return actual == expected
    if not isinstance(actual, Decimal):
        return False
    return abs(actual - expected) <= _MONEY_EPSILON if monetary else actual == expected


def _check_row(actual: tuple[_Cell, ...], expected: tuple[_Field, ...]) -> bool:
    """Compare the exact header and withhold extra values past its reviewed columns."""
    return (all(_value_matches(a, e) for a, e in zip(actual[:len(expected)], expected, strict=True))
            and all(value is None for value in actual[len(expected):]))


def _captured_rate(value: _Cell, code: int) -> Decimal:
    """Remove only insignificant workbook serialization noise from a 12-place numeric rate."""
    if not isinstance(value, Decimal) or not -1 <= value <= 1:
        raise ValueError(f'Missouri capture trial {code} requires numeric market rates.')
    normalized = value.quantize(_RATE_GRID, rounding=ROUND_HALF_UP)
    if abs(normalized - value) > _RATE_EPSILON:
        raise ValueError(f'Missouri capture trial {code} market rates differ from the 12-place grid.')
    return normalized


def _capture_witness(
    request: MissouriMarketTrials, code: int, rows: tuple[tuple[_Cell, ...], ...],
) -> MissouriMarketTrialWitness:
    """Rebuild a named path from worksheet literals before any financial comparison."""
    random_id = (code - 1) % _NATIVE_ID_LIMIT + 1 if code <= 2 * _NATIVE_ID_LIMIT else None
    words, market = [], []
    for year, row in zip(_YEARS, rows, strict=True):
        for column, expected in enumerate((code, random_id, year)):
            if not _value_matches(row[column], expected):
                raise ValueError(f'Missouri capture trial {code} has a different {BODY_COLUMNS[column]}.')
        for value in row[_WORDS]:
            if random_id is None and value is None:
                continue
            if (random_id is None or not isinstance(value, Decimal)
                    or value != value.to_integral_value() or not 0 <= value <= MASK):
                raise ValueError(f'Missouri capture trial {code} has a different random word.')
            words.append(int(value))
        inflation, traditional = (_captured_rate(value, code) for value in row[_NUMERIC_RATE_FIELDS])
        market.append(MissouriMarketYear(year, traditional, inflation))
    path = MissouriMarketPath(request._fixed._case.identity, tuple(market))
    return MissouriMarketTrialWitness(request.snapshot_sha256, code, random_id, tuple(words), path)


def _audit_capture_body(
    request: MissouriMarketTrials,
    anchor: MissouriFixedTrialWitness,
    annual: tuple[tuple[_Cell, ...], ...],
) -> MissouriMarketTrialsReceipt:
    """Reprice recorded paths and cash from the typed body and the verified anchor."""
    anchor_id = anchor.trial_id
    size = len(_YEARS)
    witnesses = tuple(_capture_witness(request, code, annual[index * size:(index + 1) * size])
                      for index, code in enumerate(request.trial_ids))
    receipt = verify_missouri_market_trials(request, witnesses)
    anchored = next((witness for witness in witnesses if witness.trial_id == anchor_id), None)
    if anchored is None or (anchored.words, anchored.path) != (anchor.words, anchor.path):
        raise ValueError('The Missouri capture does not match the named fixed workbook anchor.')
    for actual, wanted in zip(annual, workbook_capture_rows(request, receipt, anchor_id=anchor_id)[4:], strict=True):
        for column in range(_WORDS.stop, len(BODY_COLUMNS)):
            got, expected_field = actual[column], wanted[column]
            if not _value_matches(got, expected_field, monetary=column >= _PRICE_COLUMN):
                raise ValueError(
                    f'Missouri capture trial {wanted[0]}, year {wanted[2]} differs at {BODY_COLUMNS[column]}.'
                )
    return receipt


def read_missouri_workbook_capture(
    saved: Path, request: MissouriMarketTrials, *, anchor_id: int,
) -> MissouriWorkbookCapture:
    """Reconcile a single macro-free save of the named route and full captured economics."""
    payload = _workbook_bytes(saved)
    expected = _header(request, anchor_id)
    rows = _read_rows(payload, len(request.trial_ids) * len(_YEARS))
    if (not _check_row(rows[0], HEADER_COLUMNS) or not _check_row(rows[1], expected)
            or not _check_row(rows[3], BODY_COLUMNS)):
        raise ValueError('The Missouri capture header differs from the completed approved request.')
    anchor = _read_missouri_fixed_trial_witness(payload, request._fixed, trial_id=anchor_id, require_named=True)
    receipt = _audit_capture_body(request, anchor, rows[4:])
    return MissouriWorkbookCapture(sha256(payload).hexdigest(), anchor, receipt)
