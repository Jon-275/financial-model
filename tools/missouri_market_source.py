"""Verify a Missouri market source before a dated path uses its opening balances."""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from math import fsum, isfinite
from pathlib import Path
from zipfile import ZipFile

from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

import input_order
from missouri_age65_binding import missouri_ordered_layout
from missouri_market_path import MissouriMarketCase, _YEARS
from ordered_input_reader import OrderedInputWorkbook
from package_model import CT, q, read
from risk_engine.missouri_ordered_inputs import _integer, _literal, _number
from risk_engine.paths import AccountReturns, RiskInputs
from risk_engine.scenario import _allocation


_NATIVE_ID_LIMIT = 1_000


@dataclass(frozen=True, slots=True)
class _MarketSettings:
    """Freeze the market assumptions derived from the original workbook."""

    inputs: RiskInputs
    ages: tuple[int, ...]
    retirement: int
    baseline: tuple[AccountReturns, ...]
    retirement_baseline: AccountReturns
    return_basis: int
    inflation: float
    inflation_sd: float
    persistence: float
    lower: float
    upper: float
    available: int
    active_entries: tuple[tuple[str, str, object], ...]


def _workbook_bytes(path: Path) -> bytes:
    """Read a single immutable snapshot and refuse executable or linked packages."""
    if path.suffix != '.xlsx':
        raise ValueError('Use a separate macro-free .xlsx for the Missouri trial proof.')
    payload = path.read_bytes()
    with ZipFile(BytesIO(payload)) as archive:
        content = read(archive, '[Content_Types].xml')
        main = content.find(f'{q(CT, "Override")}[@PartName="/xl/workbook.xml"]')
        if (main is None or main.get('ContentType') !=
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
                or any(any(part in name.lower() for part in ('vbaproject', 'externallink', 'activex'))
                       for name in archive.namelist())):
            raise ValueError('Use a separate macro-free .xlsx for the Missouri trial proof.')
    return payload


def _typed_numeric(tab: ReadOnlyWorksheet, address: str) -> float | int:
    """Read an actual finite number and reject formulas, blanks, text and Boolean values."""
    cell = tab[address]
    value = cell.value
    if cell.data_type != 'n' or type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f'{tab.title}!{address} requires an actual numeric value.')
    return value


def require_market_source_inputs(book: Workbook, case: MissouriMarketCase) -> _MarketSettings:
    """Verify the source and return stage-dependent net returns for its authorized case."""
    ordered = OrderedInputWorkbook(book, expected_layout=missouri_ordered_layout(book))
    editor, risk = ordered.inputs, book['Risk_Settings']
    chosen = case.identity.scenario_number
    col = 'DEF'[chosen - 1]
    profile = 'Single' if case.identity.filing == 'Single' else 'Joint'
    actual_scenario = _integer(_literal(editor, 'B4', 'Active scenario'), 'Active scenario', 1, 3)
    if (actual_scenario != chosen or _literal(editor, f'{col}136', 'State') != 'MO'
            or _literal(editor, f'{col}137', 'Filing profile') != profile):
        raise ValueError('Use the approved shared source scenario and Missouri filing profile.')
    working, retired = (_integer(_literal(editor, f'{col}{row}', 'Allocation choice'), 'Allocation choice', 1, 3)
                        for row in (15, 16))
    retirement = _integer(_literal(editor, f'{col}10', 'Retirement age'), 'Retirement age', 1, 125)
    fee = float(_number(_literal(editor, 'B131', 'Investment fee'), 'Investment fee', largest=1))
    inflation = float(_number(_literal(editor, f'{col}14', 'Inflation'), 'Inflation', largest=1))
    household = 1 if profile == 'Single' else 2
    account_owner = _integer(_literal(editor, f'{col}97', 'Traditional owner'), 'Traditional owner', 1, household)
    opening_balance = _number(_literal(editor, f'{col}26', 'Opening traditional balance'), 'Opening traditional balance')
    opening_ages = tuple(_integer(_literal(editor, f'{col}{row}', 'Opening age'), 'Opening age', 59, 65)
                         for row in range(8, 8 + household))
    expected = tuple((index, age, opening_balance if index == account_owner else Decimal(0))
                     for index, age in enumerate(opening_ages, 1))
    actual = tuple((item.owner_number, item.age, item.balance) for item in case.opening.owners)
    if (case.opening.filing != case.identity.filing or case.opening.year != _YEARS[0]
            or case.traditional_owner != account_owner or expected != actual
            or any((case.opening.cash, case.opening.tax_payable, case.opening.bills_payable))):
        raise ValueError('The Missouri fixed trial requires the approved opening balance and owner facts.')
    alloc = _allocation(book, {15: working, 16: retired}, reconcile_yields=False)
    inputs = RiskInputs(alloc.means, alloc.volatilities, alloc.correlation, alloc.working, alloc.retirement)
    base = tuple(tuple((1 + fsum(w * r for w, r in zip(weights, alloc.means, strict=True))) * (1 - fee) - 1
                       for weights in stage) for stage in (alloc.working, alloc.retirement))
    ages = tuple(period.year_end_ages[0] for period in case._periods)
    return_basis = _integer(_typed_numeric(risk, 'B9'), 'Return basis', 1, 2)
    available = _integer(_typed_numeric(risk, 'B29'), 'Fixed path count', 1, _NATIVE_ID_LIMIT)
    sd, persistence, lower, upper = (float(_typed_numeric(risk, f'B{row}')) for row in range(33, 37))
    entries = tuple((physical, editor[logical].data_type, _literal(editor, logical, 'Shared Plan Inputs entry'))
                    for logical, physical in input_order.ENTRIES.items()
                    if logical.startswith((col, 'B')) or 75 <= int(logical[1:]) <= 82)
    return _MarketSettings(inputs, ages, retirement, tuple(base[age >= retirement] for age in ages), base[1],
                           return_basis, inflation, sd, persistence, lower, upper, available, entries)
