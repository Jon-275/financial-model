"""Check a saved native Oregon workbook against independently calculated paths."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import ModuleType
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string, get_column_letter, range_boundaries
from lxml import etree

import input_order
import state_catalog
from filing_profile import PROFILE_ROW
from funding_search import ROWS as FUNDING_ROWS_PER_YEAR
from multi_state_native_acceptance import _completed_batch, check_hidden_risk_results
from native_bootstrap import RunSettings, build_captures
from native_capture_acceptance import same
from native_excel_acceptance import check_reuse_note, positions, same_saved_value
from native_filing_desktop_acceptance import CAPTURE_RANGES
from native_results import ENGINE
from oregon_dated_settlement import (
    DATED_SCHEDULE, HOURS_ROWS, MARKETPLACE_BASIS, MARKETPLACE_BASIS_ADDRESS, configure, full_horizon_calendar,
)
from oregon_market_receipt import SHEET as RECEIPT_SHEET, SCHEMA as RECEIPT_SCHEMA
from ordered_input_reader import OrderedInputWorkbook
from oregon_market_runner import (
    CONTEXT_PREFIX, ORDERED_CONTEXT_PREFIX, ORDERED_SCHEMA, POLICY_VERSION, POLICY_VERSION_CELL, SCHEMA,
    require_oregon_market_layout,
)
from oregon_ordered_reader import (
    read_catalog_marketplace_facts, read_catalog_marketplace_native_facts, read_ordered_market_facts,
)
import oregon_state_details as details
from package_macro import CFB, ExcelFile, MODULE, _runner_source
from shared_catalog_runner import require_layout as require_shared_layout
from risk_engine.annual import reconcile
from risk_engine.oregon_funding import OregonWageInputs, quote_oregon_wage_cash
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.oregon_projection import OregonProjectionModel, OregonProjectionYear
from risk_engine.scenario import (
    SCENARIO_INPUT_ROWS, Scenario, YearSnapshot, _allocation, _cell, _grid, _inputs, _matches, _MODEL_RANGES, _MODEL_TEXT,
    _number, _risk_inputs, _tax_tables, _validate_year,
)
from risk_engine.tax import TaxTables
from state_catalog import (
    OREGON_POLICY, OREGON_VERSION_CELL, OREGON_WORKBOOK_SCHEMA, ORDERED_NATIVE_CONTEXT as SHARED_CONTEXT,
    ORDERED_MARKETPLACE_NATIVE_CONTEXT, ORDERED_MARKETPLACE_NATIVE_EDITOR, ORDERED_MARKETPLACE_NATIVE_SCHEMA,
    ORDERED_MARKETPLACE_PREVIEW_EDITOR, ORDERED_MARKETPLACE_PREVIEW_SCHEMA,
    ORDERED_NATIVE_EDITOR as SHARED_EDITOR, ORDERED_NATIVE_SCHEMA as SHARED_SCHEMA,
)
from state_policy import FLORIDA_POLICY, WORKBOOK_STATE_POLICY_SCHEMA_CELL
from xlsx_read import Workbook, col_letter
import native_capture as trials
import native_funding_paths as paths


@dataclass(frozen=True, slots=True)
class Source:
    """The recalculated annual scenario and exact worksheet controls."""

    scenario: Scenario
    settings: RunSettings
    expenses: dict[int, float]
    hours: tuple[float, ...]
    binary: bytes
    raw_inputs: dict[str, object]
    raw_tax: dict[str, object]
    ordered_editor_literals: tuple[int | float | str | None, ...] = ()
    coverage: tuple[OregonMarketplaceCoverage | None, ...] = ()
    editor: str = ''


def typed(value: bool | str | int | float | None) -> str | int | float:
    """Encode an independently read literal as the worksheet receipt does."""
    if type(value) is bool:
        return 'v1' if value else 'v0'
    if value is None:
        return 'b'
    return 't' + value if isinstance(value, str) else value


def exact(actual: object, expected: object) -> bool:
    """Keep numeric, text, and Boolean contents distinct."""
    if type(expected) in (int, float):
        return type(actual) in (int, float) and actual == expected
    if expected in (None, ''):
        return actual in (None, '')
    return type(actual) is type(expected) and actual == expected


def desktop_vba(text: str, *, ordered: bool = False, shared: bool = False) -> tuple[str, ...]:
    """Normalize only casing Excel rewrites in reviewed members and built-ins."""
    split = re.compile(r'("(?:[^"\n]|"")*")')
    members = 'count|hasformula|column|name|areas'
    if ordered:
        members += '|rows|address'
    builtins = 'left|right' if shared else 'left'
    cases = re.compile(rf'\.(?:{members})\b|\b(?:{builtins})(?=\$\()', re.IGNORECASE)
    return tuple(''.join(token if i % 2 else cases.sub(lambda match: match[0].lower(), token)
                         for i, token in enumerate(split.split(line))) for line in text.splitlines())


def verify_saved_runner(binary: bytes, *, shared: bool = False, marketplace: bool = False,
                        invested_kansas: bool = False) -> None:
    """Check the Mac evidence archive without imposing pristine build metadata."""
    with ZipFile(BytesIO(binary)) as archive:
        layout = etree.fromstring(archive.read('xl/workbook.xml'))
        with closing(load_workbook(BytesIO(binary), read_only=True, keep_links=False)) as raw:
            ordered = input_order.SHEET in raw.sheetnames
            if invested_kansas:
                from shared_kansas_invested_runner import verify_receipt_layout
                if not ordered:
                    raise ValueError('The invested Kansas save requires ordered inputs.')
                verify_receipt_layout(raw, layout, require_empty_output=False)
            elif shared or marketplace:
                require_shared_layout(raw, layout, marketplace=marketplace)
            else:
                require_oregon_market_layout(raw, layout, ordered=ordered)
        payload = CFB.from_bytes(archive.read('xl/vbaProject.bin'))
    expected = {MODULE, 'ThisWorkbook', *(f'Sheet{i}' for i in range(1, len(layout.find('{*}sheets')) + 1))}
    streams = set(payload.list_streams_at(('VBA',)))
    mandatory = expected | {'dir', '_VBA_PROJECT'}
    if (set(payload.list_storages_at()) != {'VBA'} or payload.list_storages_at(('VBA',))
            or set(payload.list_streams_at()) != {'PROJECT', 'PROJECTwm'} or not mandatory <= streams
            or any(not re.fullmatch(r'__SRP_[0-9a-f]+', name) for name in streams-mandatory)):
        raise ValueError('The Excel-saved VBA archive contains unexpected modules or cache records.')
    # ExcelFile accepts a path. Give it the same immutable bytes as the layout
    # and results checks so a concurrent save cannot mix two revisions.
    with TemporaryDirectory() as folder:
        snapshot = Path(folder) / 'saved.xlsm'
        snapshot.write_bytes(binary)
        with ExcelFile(snapshot) as saved:
            modules, forms, refs = saved.vba_modules(), saved.forms(), saved.references()
    if set(modules) != expected or forms:
        raise ValueError('The Excel-saved VBA archive contains unexpected code or forms.')
    reviewed = _runner_source(False, None, oregon_market_preflight=not (shared or marketplace or invested_kansas),
                              ordered_catalog_preflight=shared, ordered_catalog_marketplace=marketplace,
                              ordered_five_state_invested_preflight=invested_kansas, ordered=ordered)
    normalization = {'ordered': ordered, 'shared': shared or marketplace or invested_kansas}
    if desktop_vba(modules.pop(MODULE), **normalization) != desktop_vba(reviewed, **normalization):
        raise ValueError('The Excel-saved VBA source differs from the reviewed market runner.')
    if any(line.strip() and not line.startswith('Attribute VB_')
           for source in modules.values() for line in source.splitlines()):
        raise ValueError('The Excel-saved VBA archive added workbook or sheet code.')
    if len(refs) != 2 or {ref.name for ref in refs} != {'Office', 'stdole'}:
        raise ValueError('The Excel-saved VBA archive has unexpected references.')
    for ref in refs:
        location = (ref.libid + ref.libid_secondary).replace('\\', '/').lower()
        if '/users/' in location or '/home/' in location or '@' in location:
            raise ValueError('The saved VBA references contain a local profile path.')


def settings(raw: object, cached: object, inflation: float) -> RunSettings:
    """Read and check exact selected market controls from the two workbook views."""
    def values(book: object) -> tuple[float, ...]:
        """Require literal numeric fields instead of evaluating formulas."""
        sheet = book['Risk_Settings']
        return tuple(_number(_cell(sheet[f'B{r}'], f'Risk_Settings!B{r}'), f'Risk_Settings!B{r}')
                     for r in range(29, 37))

    control = values(raw)
    if values(cached) != control:
        raise ValueError('The risk controls have different literal and saved contents.')
    count, seed, volatility, vary, sd, persistence, lower, upper = control
    if (not count.is_integer() or not 1 <= count <= 1000 or not seed.is_integer() or not 0 <= seed < 2**32
            or volatility < 0 or vary not in (0, 1)
            or (vary and not (sd >= 0 and 0 <= persistence < 1 and -1 < lower <= inflation <= upper))):
        raise ValueError('Unexpected Oregon market run controls.')
    return RunSettings(int(count), int(seed), volatility, bool(vary), sd, persistence, lower, upper)


def annual_rows(cached: object, inputs: dict, expenses: dict[int, float], tax: dict,
                hours: tuple[float, ...]) -> tuple[YearSnapshot, ...]:
    """Read worksheets in bulk and account for the separate Oregon wage debit."""
    calendar = full_horizon_calendar()
    tables = TaxTables.from_cells(tax, state_policy=FLORIDA_POLICY)
    ranges = {sheet: _grid(cached[sheet], 5, 130, width + (2 if sheet == 'Projection' else 0))
              for sheet, width in _MODEL_RANGES.items()}
    snapshots = []
    for row in range(5, 131):
        p, cash, health, roth, checks = (rows[row] for rows in ranges.values())
        if row > inputs[70] + 4:
            if any(value not in (None, '') for cells in (p, cash, health, roth, checks) for value in cells.values()):
                raise ValueError(f'Results extend beyond the active horizon at row {row}.')
            continue
        for (sheet, text), cells in zip(_MODEL_TEXT.items(), (p, cash, health, roth), strict=True):
            for column, value in cells.items():
                if sheet == 'Healthcare' and column == 'Z' and value in (None, ''):
                    continue
                if column not in text and not (sheet == 'Projection' and column == 'CH'):
                    _number(value, f'{sheet}!{column}{row}')
                elif not isinstance(value, str):
                    raise ValueError(f'{sheet}!{column}{row} needs saved text.')
        year = int(p['B'])
        payroll = 0
        if row > 5 and p['I'] > 0:
            if year not in HOURS_ROWS:
                raise ValueError(f'Employment in {year} has no scoped payroll inputs.')
            federal = tables.for_year(year, inputs[14], p['H'], p['F'], p['C'], p['D'])
            schedule = calendar.for_year(year, federal_tax=federal)
            start = 2 * (year - 2027)
            jobs = tuple(OregonWageInputs(gross_wages=wage,
                        elective_retirement_deferral=p['J'] if inputs[97] == i + 1 else 0,
                        payroll_hsa_contribution=0,
                        assessable_hours=hours[start+i], employee_paid_leave_share=.6,
                        employee_hours_assessment_share=.5) for i, wage in enumerate((p['BT'], p['BU']))
                        if i == 0 or inputs[PROFILE_ROW] == 'Joint')
            payroll = quote_oregon_wage_cash(year, p['F'], jobs, forecast=schedule.payroll_forecast).payroll.total
        _validate_year(row, p, {**cash, 'AB': cash['AB'] + payroll}, health, roth, checks, inputs, expenses,
                       False, lookback_projection=snapshots[-2].projection if row >= 8 else None)
        for col in ('AU', 'BX', 'BY', 'CC', 'CD'):
            if row > 5:
                _matches(p[col], 0, f'Projection!{col}{row}')
        _matches(p['BD'], p['BC'], f'Projection!BD{row}')
        snapshots.append(YearSnapshot(row, year, p, cash, health, roth))
    return tuple(snapshots)


def read_source(binary: bytes, *, shared: bool = False, marketplace: bool = False,
                marketplace_native: bool = False, with_kansas: bool = False) -> Source:
    """Read actual raw and cached annual facts from the same immutable v7 data."""
    digest = sha256(binary).hexdigest()
    with (closing(load_workbook(BytesIO(binary), read_only=True, keep_links=False)) as raw,
          closing(load_workbook(BytesIO(binary), read_only=True, data_only=True, keep_links=False)) as cached):
        ordered = input_order.SHEET in raw.sheetnames
        has_coverage = marketplace or marketplace_native
        editor = ''
        if with_kansas and (not marketplace or marketplace_native):
            raise ValueError('Use the macro-free shared Marketplace preview for Kansas catalog checks.')
        if has_coverage:
            if marketplace_native:
                facts = read_catalog_marketplace_native_facts(raw, cached)
                editor = ORDERED_MARKETPLACE_NATIVE_EDITOR
            else:
                facts = read_catalog_marketplace_facts(raw, cached, with_kansas=with_kansas)
                editor = state_catalog.KANSAS_MARKETPLACE_EDITOR if with_kansas else ORDERED_MARKETPLACE_PREVIEW_EDITOR
            input_source = OrderedInputWorkbook(raw, versions=(editor,))
        elif ordered:
            facts = read_ordered_market_facts(raw, cached, shared=shared)
            editor = SHARED_EDITOR if shared else details.NATIVE_VERSION
            input_source = OrderedInputWorkbook(raw, versions=(editor,))
        else:
            input_source = raw
        schema = (state_catalog.KANSAS_MARKETPLACE_TRIAL_SCHEMA if with_kansas else
                  ORDERED_MARKETPLACE_NATIVE_SCHEMA if marketplace_native else
                  ORDERED_MARKETPLACE_PREVIEW_SCHEMA if marketplace else SHARED_SCHEMA if shared else
                  ORDERED_SCHEMA if ordered else SCHEMA)
        policy_marker = () if marketplace else (('Tax_Tables', POLICY_VERSION_CELL, POLICY_VERSION),)
        for name, address, expected in (
            ('Risk_Data', 'Z2', schema),
            ('Risk_Data', 'Z4', ENGINE),
            ('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL,
             state_catalog.KANSAS_WORKBOOK_SCHEMA if with_kansas else OREGON_WORKBOOK_SCHEMA),
            ('Tax_Tables', OREGON_VERSION_CELL, OREGON_POLICY.version), *policy_marker,
            ('Projection', 'CF4', 'Basis added to retained investments'),
            ('Inputs', 'A13', 'Annual wage growth'), ('Inputs', 'B136', 'OR'), ('Inputs', 'B147', 'OK'),
        ):
            if cached[name][address].value != expected:
                raise ValueError(f'Expected qualified v7 Oregon input or schema at {name}!{address}.')
        selected, inputs, expenses = _inputs(input_source, cached, with_state_filing=True, california_loss_applies=False)
        col = get_column_letter(selected + 3)
        raw_plan = input_source['Inputs']
        if raw_plan[f'{col}136'].value != 'OR' or cached[RECEIPT_SHEET]['B2'].value is not True:
            raise ValueError('The selected Oregon input or extended policy coverage is not ready.')
        if type(inputs[70]) not in (int, float) or inputs[70] != inputs[53]-inputs[8]+1:
            raise ValueError('Inputs!B70 does not match the selected horizon.')
        worker_rows = tuple(entry for group in HOURS_ROWS.values() for entry in group)
        if ordered:
            hours = tuple(value for pair in facts.hours for value in pair)
            entries = details.WORKER_ENTRIES + (details.ENTRIES[:4] if has_coverage else ())
            editor_literals = tuple(raw[details.SHEET][f'{col}{entry.visible}'].value for entry in entries)
            if marketplace_native:
                editor_literals += (raw[DATED_SCHEDULE][MARKETPLACE_BASIS_ADDRESS].value,)
        else:
            amounts = []
            for row in worker_rows:
                address = f'{col}{row}'
                value = _cell(raw_plan[address], f'Inputs!{address}')
                actual = 0 if value is None else _number(value, f'Inputs!{address}')
                _matches(cached['Inputs'][f'B{row}'].value, actual, f'Inputs!B{row}')
                if not 0 <= actual <= 8784:
                    raise ValueError(f'Inputs!{address} is outside the payroll hour range.')
                amounts.append(actual)
            hours = tuple(amounts)
            editor_literals = ()
        allocation = _allocation(raw, inputs)
        sequence, stresses, return_basis = _risk_inputs(raw)
        tax, raw_tax = _tax_tables(raw, cached)
        exact_rows = (*SCENARIO_INPUT_ROWS, 136, PROFILE_ROW, 138, 139, 140, 141, *(() if ordered else worker_rows))
        input_cells = [f'{col}{row}' for row in exact_rows if row != 53] + ['B4', 'B130', 'B131', 'B132']
        raw_inputs = {address: raw_plan[address].value for address in input_cells}
        opening, *years = annual_rows(cached, inputs, expenses, tax, hours)
        result = Scenario(selected, inputs, tax, allocation, sequence, stresses, return_basis,
                          opening.projection, opening.cash, opening.health, opening.roth, tuple(years),
                          digest, digest, retained_investment_basis=True, state_policy=OREGON_POLICY,
                          state_filing=True)
        return Source(result, settings(raw, cached, inputs[14]), expenses, hours, binary, raw_inputs, raw_tax,
                      editor_literals, facts.coverage if has_coverage else (), editor=editor)


def matched_ledger(left: dict, right: dict, location: str) -> None:
    """Allow ordinary cached arithmetic rounding across Excel and Calc."""
    if left.keys() != right.keys():
        raise ValueError(f'The stress source has a different {location} layout.')
    for key, value in left.items():
        _matches(right[key], value, f'{location} {key}')


def model(source: Source, extended: Source | None) -> OregonProjectionModel:
    """Join only the additional dates from an otherwise identical stress copy."""
    base = source.scenario
    years = base.years
    if extended is not None:
        stress = extended.scenario
        if ((extended.settings, extended.expenses, extended.hours, extended.ordered_editor_literals, extended.coverage)
                != (source.settings, source.expenses, source.hours, source.ordered_editor_literals, source.coverage)):
            raise ValueError('Risk settings, employee hours, Marketplace coverage or expenses differ in the stress copy.')
        for name in ('raw_inputs', 'raw_tax'):
            left, right = getattr(source, name), getattr(extended, name)
            if left.keys() != right.keys() or any(not same_saved_value(left[k], right[k]) for k in left):
                raise ValueError(f'The stress copy changes the literal {name.replace("_", " ")}.')
        for field in ('selected', 'allocation', 'sequence', 'stress_returns', 'return_basis'):
            if getattr(base, field) != getattr(stress, field):
                raise ValueError(f'The stress copy changes {field}.')
        for field in ('tax', 'opening_projection', 'opening_cash', 'opening_health', 'opening_roth'):
            matched_ledger(getattr(base, field), getattr(stress, field), field)
        for old, new in zip(years, stress.years[:len(years)], strict=True):
            if (old.row, old.year) != (new.row, new.year):
                raise ValueError('The stress copy changes a common fiscal year.')
            for field in ('projection', 'cash', 'health', 'roth'):
                matched_ledger(getattr(old, field), getattr(new, field), f'{field} row {old.row}')
        years += stress.years[len(years):]
    stress_age = min(105, int(base.inputs[8]) + len(years))
    if extended is not None and stress_age != 105:
        raise ValueError('The extended copy needs recalculated rows through age 105.')
    coverage_by_year = {coverage.year: coverage for coverage in source.coverage if coverage is not None}
    facts = tuple(OregonProjectionYear(
        year=row.year, primary_hours=source.hours[2*(row.year-2027)] if row.projection['BT'] else 0,
        spouse_hours=source.hours[2*(row.year-2027)+1] if row.projection['BU'] else 0,
        aca_eligible=row.year in coverage_by_year, marketplace_coverage=coverage_by_year.get(row.year),
        primary_deferral_share=1.0 if base.inputs[97] == 1 else 0.0,
    ) for row in years)
    return OregonProjectionModel(replace(base, years=years), full_horizon_calendar(), facts,
                                 stress_through_age=stress_age, cash_brokerage=True)


def receipt_bounds(binary: bytes) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Resolve the exact local receipt names from the checked package."""
    with ZipFile(BytesIO(binary)) as zipped:
        xml = fromstring(zipped.read('xl/workbook.xml'))
    index = next(i for i, node in enumerate(xml.findall('{*}sheets/{*}sheet')) if node.get('name') == RECEIPT_SHEET)
    names = {node.get('name'): node.text for node in xml.findall('{*}definedNames/{*}definedName')
             if node.get('localSheetId') == str(index)}
    return tuple(range_boundaries(names[name].rsplit('!', 1)[1])
                 for name in ('OregonLiveReceipt', 'OregonSavedReceipt'))


def compare_receipt(book: Workbook, binary: bytes, source: Source, *, complete: bool, shared: bool = False) -> int:
    """Rebuild the live and saved typed receipts from the exact annual policy literals."""
    base = source.scenario
    sheet = book[RECEIPT_SHEET]
    if sheet['B2'].value is not True or (complete and
            (sheet['B3'].value, sheet['B4'].value, sheet['B5'].value) != ('matching', True, True)):
        raise ValueError('The typed Oregon receipt does not have coverage and complete freshness.')
    author = ModuleType('policy_reference')
    author.MODULES = []
    author.cells = defaultdict(dict)
    author.put = lambda sheet, address, value, *_: author.cells[sheet].__setitem__(address, value)
    years = configure(author, full_horizon=True)
    calendar_sheet = book[DATED_SCHEDULE]
    literals = author.cells[DATED_SCHEDULE]
    for address, expected in literals.items():
        if not (isinstance(expected, str) and expected.startswith('=')):
            observed = calendar_sheet[address]
            if observed.formula is not None or not exact(observed.value, expected):
                raise ValueError(f'Oregon dated policy differs at {address}.')
    live, saved = receipt_bounds(binary)
    columns = tuple(value for key, value in years[2027].columns.items() if key != 'verified')
    width, first, last = live[2]-live[0]+1, live[1], live[3]
    if width != len(columns)+1 or (saved[2]-saved[0]+1, saved[1], saved[3]) != (width, first, last):
        raise ValueError('The receipt rectangles do not match the dated policy width.')
    opened, age, end = (int(base.inputs[row]) for row in (130, 8, 53))
    base_last, stress_last = opened+end-age, opened+105-age
    header = ('t'+RECEIPT_SCHEMA, base.selected, typed(base.inputs[PROFILE_ROW]), 'tOR', opened, age, end,
              base_last, stress_last)
    if source.ordered_editor_literals:
        editor = source.editor or (SHARED_EDITOR if shared else details.NATIVE_VERSION)
        header += (typed(editor), *(typed(value) for value in source.ordered_editor_literals))
    checked = 0
    for row in range(first, last+1):
        year = opened + row-first
        if row == first:
            expected = header + (None,)*(width-len(header))
        elif year <= stress_last:
            policy_row = year-2027+2
            expected = (year, *(typed(literals.get(f'{col}{policy_row}')) for col in columns))
        else:
            expected = (None,)*width
        for offset, value in enumerate(expected):
            for block in (live, saved) if complete else (live,):
                cell = sheet[f'{col_letter(block[0]+offset)}{row}']
                if (block is saved and cell.formula is not None) or not exact(cell.value, value):
                    raise ValueError(f'{RECEIPT_SHEET}!{cell.coordinate} differs from the independently read receipt.')
                checked += 1
    return checked


def compare_results(book: Workbook, expected: dict, expected_pairs: int) -> Counter:
    """Compare every stored outcome and funding column using the existing cent gate."""
    rows = positions(book)
    outcomes = 2 * expected_pairs + 33
    meta = book['Risk_Data']
    if len(rows) != outcomes or not exact(meta['AB3'].value, outcomes):
        raise ValueError('Required paired paths and all 33 stresses were not captured.')
    if meta['Z1'].value != 'current':
        raise ValueError('The saved workbook does not show current risk results.')
    checks = Counter()
    differences = Counter()
    examples = []
    for name, active, length in (
        (trials.SHEET, rows.values(), trials.SIGNATURE_COLUMN),
        (paths.DATA_SHEET, range(paths.FIRST_ROW, paths.LAST_ROW+1), paths.SIGNATURE_COLUMN),
    ):
        actual = book[name]
        target = expected[name]
        for row in active:
            for col in range(1, length+1):
                if name == trials.SHEET and col == 28:
                    continue
                address = f'{col_letter(col)}{row}'
                found, wanted = actual[address].value, target.get(address)
                if name == trials.SHEET:
                    discrete = col in (1, 3, 4, 5, 9, 11, trials.ANNUAL_FIRST-1)
                else:
                    discrete = col in (1, 3) or (4 <= col < length and (col-4) % paths.FIELD_COUNT in (0, 1))
                correct_type = type(wanted) not in (int, float) or type(found) in (int, float)
                matches = exact(found, wanted) if discrete else correct_type and same(found, wanted)
                if not matches:
                    differences[name] += 1
                    if len(examples) < 12:
                        examples.append(f'{name}!{address} (saved {found!r}, expected {wanted!r})')
                checks[name] += 1
    if differences:
        raise ValueError(f'{dict(differences)} capture differences. ' + ' / '.join(examples))
    for cell in ('Z6', 'Z8', 'Z10', 'Z11'):
        if meta[cell].value != expected['Risk_Data'][cell]:
            raise ValueError(f'Risk_Data!{cell} differs from its independent value.')
    actual = book[trials.SHEET]
    no_cuts = sum(actual[f'I{row}'].value == 0 for code, row in rows.items()
                  if 1001 <= code <= 2000 or 2101 <= code <= 2113)
    checks['Verified no-cut reuse'] = check_reuse_note(meta['Z9'].value, book['Risk_Settings']['A44'].value, no_cuts)
    return checks


def inactive_funding(book: Workbook) -> None:
    """Check that all visible withdrawal detail after the selected horizon is blank."""
    horizon = book['Trial_Inputs']['B70'].value
    if type(horizon) not in (int, float) or int(horizon) != horizon or not 0 <= horizon <= trials.ANNUAL_CAPACITY:
        raise ValueError('Trial_Inputs!B70 is not a saved trial horizon.')
    first = 2 + max(0, int(horizon)-1)*FUNDING_ROWS_PER_YEAR
    last = 1 + (trials.ANNUAL_CAPACITY-1)*FUNDING_ROWS_PER_YEAR
    width = column_index_from_string('AO')
    examples = []
    errors = 0
    for row, cells in book.iter_sheet_rows('Trial_Funding_Calc'):
        if first <= row <= last:
            for column, cell in cells.items():
                if column <= width and cell.value not in (None, ''):
                    errors += 1
                    if len(examples) < 5:
                        examples.append(cell.coordinate)
    if errors:
        raise ValueError(f'Trial_Funding_Calc contains {errors:,} inactive values in A:AO. First: {", ".join(examples)}.')


def retained_after_edit(before: Workbook, after: Workbook, binary: bytes) -> tuple[str, int]:
    """Require the stale workbook to keep the previous results and policy receipt."""
    previous, edited = before['Risk_Data'], after['Risk_Data']
    status = edited['Z1'].value
    if previous['Z1'].value != 'current' or status not in ('stale', 'invalid'):
        raise ValueError('The assumption edit must suppress a previously current batch.')
    if after['Summary']['F13'].value == before['Summary']['F13'].value:
        raise ValueError('The Summary still displays the previous risk status message.')
    check_hidden_risk_results(before, after)
    for address in ('Z2', 'Z4', 'Z6', 'Z7', 'Z8', 'Z9', 'Z10', 'Z11', 'AB3'):
        if not same_saved_value(edited[address].value, previous[address].value):
            raise ValueError(f'The edit changed the saved metadata at Risk_Data!{address}.')
    checked = 0
    _, (left, first, right, last) = receipt_bounds(binary)
    receipt = (RECEIPT_SHEET, first, last, right)
    for name, start, stop, width in (*CAPTURE_RANGES, receipt):
        old, new = before[name], after[name]
        low = left if name == RECEIPT_SHEET else 1
        for row in range(start, stop + 1):
            prior, actual = old.rows.get(row, {}), new.rows.get(row, {})
            for column in (prior.keys() | actual.keys()):
                if not low <= column <= width:
                    continue
                expected = prior[column].value if column in prior else None
                captured = actual[column].value if column in actual else None
                if not same_saved_value(captured, expected):
                    address = f'{col_letter(column)}{row}'
                    raise ValueError(f'The edit changed a retained result at {name}!{address}.')
        checked += (stop - start + 1) * (width - low + 1)
    return status, checked


def main() -> None:
    """Run source-only preflight or compare the complete saved native batch."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('saved', type=Path)
    parser.add_argument('--stress-source', type=Path)
    parser.add_argument('--pairs', type=int)
    parser.add_argument('--prepare', action='store_true')
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument('--ordered-catalog', action='store_true')
    layout.add_argument('--marketplace-preflight', action='store_true')
    layout.add_argument('--ordered-catalog-marketplace', action='store_true')
    parser.add_argument('--stale-copy', type=Path, action='append', default=[])
    args = parser.parse_args()
    if args.marketplace_preflight and not args.prepare:
        parser.error('Use --prepare for the macro-free Marketplace preflight.')
    binary = args.saved.read_bytes()
    if not args.prepare:
        verify_saved_runner(binary, shared=args.ordered_catalog, marketplace=args.ordered_catalog_marketplace)
    mode = {'shared': args.ordered_catalog, 'marketplace': args.marketplace_preflight,
            'marketplace_native': args.ordered_catalog_marketplace}
    source = read_source(binary, **mode)
    stress = read_source(args.stress_source.read_bytes(), **mode) if args.stress_source else None
    pairs = source.settings.count
    if args.pairs is not None and pairs != args.pairs:
        parser.error('The native workbook has a different requested pair count.')
    if stress is not None:
        with Workbook(BytesIO(stress.binary)) as book:
            count = compare_receipt(book, stress.binary, stress, complete=False, shared=args.ordered_catalog)
            print(f'PASS {count:,} independently reconstructed stress-source receipt fields.', flush=True)
    with Workbook(BytesIO(source.binary)) as book:
        inactive_funding(book)
        count = compare_receipt(book, source.binary, source, complete=not args.prepare, shared=args.ordered_catalog)
        print(f'PASS {count:,} independently reconstructed typed receipt fields.', flush=True)
        base = model(source, None)
        print('PASS annual reconciliation', reconcile(base, base.run(base.baseline_returns, audit=True)), flush=True)
        reference = model(source, stress)
        if args.prepare:
            print('PASS active input and extended stress snapshot checks.', flush=True)
            return
        if reference._market_periods[-1].age != 105:
            parser.error('Provide a recalculated --stress-source with the active plan extended to age 105.')
        schema, prefix = (ORDERED_SCHEMA, ORDERED_CONTEXT_PREFIX) if source.ordered_editor_literals else (SCHEMA, CONTEXT_PREFIX)
        if args.ordered_catalog_marketplace:
            schema, prefix = ORDERED_MARKETPLACE_NATIVE_SCHEMA, ORDERED_MARKETPLACE_NATIVE_CONTEXT
        elif args.ordered_catalog:
            schema, prefix = SHARED_SCHEMA, SHARED_CONTEXT
        batch = _completed_batch(BytesIO(source.binary), schema=schema)
        calendar = f't{full_horizon_calendar().identity}|'
        shared = args.ordered_catalog or args.ordered_catalog_marketplace
        calendar_matches = calendar in batch.context if shared else batch.context.endswith(calendar)
        basis_matches = not args.ordered_catalog_marketplace or f't{MARKETPLACE_BASIS}|' in batch.context
        if not batch.context.startswith(prefix) or not calendar_matches or not basis_matches:
            raise ValueError('The native context lacks the expected policy calendar or forecast basis.')
        completed = book['Risk_Data']['Z7'].value
        captures = build_captures(reference, source.settings, int(source.scenario.inputs[53]), batch.context,
                                  completed, progress=lambda message: print(message, flush=True))
        print('PASS workbook capture comparisons', dict(compare_results(book, captures, pairs)))
        for edited in args.stale_copy:
            with Workbook(edited) as saved:
                status, count = retained_after_edit(book, saved, binary)
            print(f'PASS {edited.name} reports {status} and retained {count:,} result and receipt cells.')


if __name__ == '__main__':
    main()
