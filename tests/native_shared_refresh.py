"""Audit the physical sources of the shared preview without installing VBA."""

from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from openpyxl.utils.cell import range_boundaries

from funding_search import ROWS
import native_capture as trials
import native_funding_paths as paths
from native_order_acceptance import (
    ADDRESS, FIRST, LAST, MARKET, SHEETS, SOLVER, STABLE, X, Reference, annual_reference, cells, letter, number,
    prep_regions, public_input_link, read_stages, references, require, sheet_parts, solver_references,
    verify_preparation, verify_state_preparation, walk_order,
)
from oregon_market_receipt import SHEET as RECEIPT
from oregon_state_details import SHEET as STATE_DETAILS
from oregon_year_context import DATED_SCHEDULE
from package_macro import _runner_source
from state_catalog import ORDERED_PREVIEW_SCHEMA
from xlsx_read import Workbook

SOURCE_COLUMN = number('BE')
ANNUAL_SHEETS = frozenset(SHEETS.values())
WORKER_INPUT_PREPARATION = ('Trial_Inputs', (2, 143, 2, 146))


@dataclass(frozen=True)
class SolverSlot:
    """A physical solver block and the distinct cache rows it reads."""

    first_row: int
    last_row: int
    solver_width: int
    source_rows: frozenset[int]
    bank_first: int
    bank_last: int


@dataclass(frozen=True)
class RefreshContract:
    """Compiled prerequisites retained for comparing an ordered retry."""

    slots: dict[int, SolverSlot]
    source_targets: dict[int, Reference]
    trial_inputs: frozenset[tuple[int, int]]
    formula_count: int
    annual_order_gaps: tuple[str, ...]


def coordinates(ref: Reference) -> set[tuple[int, int]]:
    """Enumerate all workbook positions in a referenced range."""
    return {(col, row) for col in range(ref.left, ref.right + 1) for row in range(ref.top, ref.bottom + 1)}


def solver_first(model_row: int) -> int:
    """Return the first of the compiler's fixed rows for the selected slot."""
    return 2 + (model_row - 6) * ROWS


def book_formulas(archive: ZipFile, part: str) -> dict[tuple[int, int], str]:
    """Read an authored control or annual sheet's independent formulas."""
    result: dict[tuple[int, int], str] = {}
    for col, row, formula, shared in cells(archive, part):
        require(formula is not None and shared is None, f'Unexpected shared formula in {part}!{letter(col)}{row}')
        result[col, row] = formula
    return result


def solver_formulas(archive: ZipFile, part: str) -> list[tuple[int, int, str | None, str | None]]:
    """Verify all physical shared-formula followers belong to their one declared master."""
    result = []
    members: dict[str, set[tuple[int, int]]] = {}
    masters: dict[str, str] = {}
    occupied = set()
    for _, row in etree.iterparse(archive.open(part), events=('end',), tag=X + 'row'):
        for cell in row.iterchildren(X + 'c'):
            formula = cell.find(X + 'f')
            if formula is None:
                continue
            address = cell.get('r')
            raw_col, raw_row = ADDRESS.fullmatch(address).groups()
            col, index = number(raw_col), int(raw_row)
            require((col, index) not in occupied, f'Duplicate solver formula at {address}')
            occupied.add((col, index))
            shared_id = formula.get('si')
            span = formula.get('ref')
            if shared_id is None:
                require(formula.text is not None and span is None, f'Unsupported solver formula at {address}')
            else:
                require(formula.get('t') == 'shared' and bool(span) == bool(formula.text),
                        f'Unsupported shared solver formula at {address}')
                members.setdefault(shared_id, set()).add((col, index))
                if span is not None:
                    require(shared_id not in masters, f'Duplicate solver master at {address}')
                    masters[shared_id] = span
            result.append((col, index, formula.text, span))
        row.clear()
        while row.getprevious() is not None:
            del row.getparent()[0]
    require(set(members) == set(masters), 'A shared solver formula has no authored master')
    for shared_id, actual in members.items():
        left, top, right, bottom = range_boundaries(masters[shared_id])
        expected = coordinates(Reference(SOLVER, left, top, right, bottom, False))
        require(actual == expected, f'The solver followers do not match {masters[shared_id]}')
    return result


def solver_reference_envelopes(col: int, row: int, formula: str, shared: str | None, first: int,
                               width: int) -> tuple[Reference, ...]:
    """Cover every translated follower using the affine references at the four corners."""
    endpoints = tuple(solver_references(col, row, formula, shared, first, width))
    if shared is None or not endpoints:
        return endpoints
    count = sum(1 for _ in references(formula, SOLVER))
    require(count and len(endpoints) % count == 0, f'A shared formula changed its reference shape at {letter(col)}{row}')
    bounds = []
    for i in range(count):
        family = endpoints[i::count]
        require(len({ref.sheet for ref in family}) == 1, f'A shared formula changed its source sheet at {letter(col)}{row}')
        bounds.append(Reference(
            family[0].sheet, min(ref.left for ref in family), min(ref.top for ref in family),
            max(ref.right for ref in family), max(ref.bottom for ref in family), all(ref.absolute for ref in family),
        ))
    return tuple(bounds)


def derive_slots(per_slot: dict[int, set[int]], widths: dict[int, int],
                 targets: dict[int, Reference]) -> dict[int, SolverSlot]:
    """Partition every source once and refuse shared caches that hold trial-year values."""
    opening = per_slot[6]
    previous_end = 1
    result = {}
    for year, used in per_slot.items():
        if year == 6:
            bank = used
        else:
            static = used & opening
            require(all(targets[row].sheet in STABLE | {'Trial_Inputs', DATED_SCHEDULE} for row in static),
                    f'Model row {year} would reuse an earlier trial-year source')
            bank = used - opening
        end = max(bank, default=0)
        require(bank and bank == set(range(previous_end + 1, end + 1)),
                f'Model row {year} has a gap or alias in its funding-source bank')
        first = solver_first(year)
        result[year] = SolverSlot(first, first + ROWS - 1, widths[year], frozenset(used), previous_end + 1, end)
        previous_end = end
    require(set(targets) == set(range(2, previous_end + 1)), 'Unassigned rows remain in the funding-source cache')
    return result


def stage_dependencies(ref: Reference, model_row: int) -> set[tuple[str, int]]:
    """Return the current-year dependencies that an explicit schedule must calculate."""
    if ref.sheet == SOLVER:
        return {('solve', 0)}
    if ref.sheet not in ANNUAL_SHEETS or (ref.sheet == MARKET and (ref.top < 6 or ref.left > number('AI'))):
        return set()
    row = model_row + int(ref.sheet == MARKET)
    return {(ref.sheet, col) for col in range(ref.left, ref.right + 1)} if ref.top <= row <= ref.bottom else set()


def audit_capture_inputs(terminal: dict[str, dict[tuple[int, int], str]], annual: dict[str, dict[tuple[int, int], str]],
                         prepared: list[tuple[str, tuple[int, int, int, int]]], schedule_end: int,
                         editor_formulas: dict[tuple[int, int], str]) -> int:
    """Prove the current receipts and captures read prepared or independently completed values."""
    graph = TopologicalSorter()
    visited: set[Reference] = set()
    editor = ((STATE_DETAILS, (4, 12, 6, 15)), (STATE_DETAILS, (8, 1, 8, 1)))
    receipt = ((RECEIPT, (1, 1, number('EL'), 131)),)
    policy = ((DATED_SCHEDULE, (1, 2, number('BL'), schedule_end)),)
    for sheet, expressions in terminal.items():
        for (col, row), formula in expressions.items():
            local = set()
            owner = f'{sheet}!{letter(col)}{row}'
            for ref in references(formula, sheet):
                if ref.sheet == RECEIPT:
                    require(ref.inside(receipt), f'{owner} reads outside the typed receipt')
                    local.update((RECEIPT, c, r) for c, r in coordinates(ref) & terminal[RECEIPT].keys())
                elif ref.sheet in terminal and not ref.is_cell('Risk_Trials', 2, 3):
                    coords = coordinates(ref)
                    require(coords <= terminal[ref.sheet].keys(), f'{owner} reads outside the current capture')
                    local.update((ref.sheet, c, r) for c, r in coords)
                elif ref not in visited:
                    visited.add(ref)
                    if ref.sheet in STABLE or ref.is_cell('Risk_Trials', 2, 3):
                        continue
                    if ref.is_cell(MARKET, number('BB'), 3):
                        continue  # The preflight withholds the saved-batch signature.
                    if ref.sheet == STATE_DETAILS:
                        require(ref.inside(editor) and not coordinates(ref) & editor_formulas.keys(),
                                f'{owner} reads a nonliteral Oregon editor source')
                    elif ref.sheet == DATED_SCHEDULE:
                        require(ref.inside(policy), f'{owner} reads outside the dated policy calendar')
                    elif ref.sheet == 'Trial_Inputs':
                        require(ref.inside(prepared), f'{owner} reads an unprepared trial input')
                    elif ref.sheet in ANNUAL_SHEETS:
                        require(coordinates(ref) <= annual[ref.sheet].keys(), f'{owner} reads an absent annual result')
                    else:
                        raise ValueError(f'{owner} reads an unclassified capture source {ref.sheet}')
            graph.add((sheet, col, row), *local)
    try:
        graph.prepare()
    except CycleError as error:
        raise ValueError(f'Circular receipt or current capture dependency: {error}') from error
    return sum(map(len, terminal.values()))


def audit_refresh_contract(workbook: Path) -> RefreshContract:
    """Validate the reachable worksheet ranges for both arms of every state guard."""
    with Workbook(workbook) as values:
        require(values['Risk_Data']['Z2'].value == ORDERED_PREVIEW_SCHEMA, 'Use the exact shared preview contract.')
        schedule_end = values[DATED_SCHEDULE].max_row
    legacy = _runner_source(False, None, state_catalog_preflight=True)
    regions = [*prep_regions(legacy), WORKER_INPUT_PREPARATION]
    verify_state_preparation(regions)
    with ZipFile(workbook) as archive:
        parts = sheet_parts(archive)
        prepared, static_market, trial_input_formulas = verify_preparation(archive, parts, regions)
        annual = {sheet: book_formulas(archive, parts[sheet]) for sheet in ANNUAL_SHEETS}
        schedule = book_formulas(archive, parts[DATED_SCHEDULE])
        solver = solver_formulas(archive, parts[SOLVER])
        receipt = book_formulas(archive, parts[RECEIPT])
        editor = book_formulas(archive, parts[STATE_DETAILS])
        captures = {}
        for sheet, row, width in ((trials.SHEET, trials.FIRST - 1, trials.SIGNATURE_COLUMN),
                                  (paths.DATA_SHEET, paths.CURRENT_ROW, paths.SIGNATURE_COLUMN)):
            current = {key: formula for key, formula in book_formulas(archive, parts[sheet]).items()
                       if key[1] == row and 2 <= key[0] <= width}
            require(set(current) == {(col, row) for col in range(2, width + 1)}, f'Incomplete live capture row on {sheet}')
            captures[sheet] = current
    trial_inputs: set[tuple[int, int]] = set()
    source_targets: dict[int, Reference] = {}
    per_slot: dict[int, set[int]] = {year: set() for year in range(6, LAST + 1)}
    direct_stages: dict[int, set[tuple[str, int]]] = {year: set() for year in per_slot}
    annual_graphs: dict[int, dict[tuple[str, int], set[tuple[str, int]]]] = {
        year: {} for year in range(FIRST, LAST + 1)
    }
    solver_cells: set[tuple[int, int]] = set()
    solver_widths: dict[int, int] = {}
    for col, row, formula, _ in solver:
        if row < 2:
            continue
        if col == SOURCE_COLUMN:
            require(formula is not None, f'Missing source formula at BE{row}')
            origins = tuple(references(formula, SOLVER))
            require(len(origins) == 1 and len(coordinates(origins[0])) == 1 and origins[0].sheet != SOLVER,
                    f'BE{row} must point to one external workbook cell')
            source_targets[row] = origins[0]
        else:
            model_row = 6 + (row - 2) // ROWS
            require(model_row in per_slot, f'Solver formula falls outside the authored horizon at {letter(col)}{row}')
            solver_cells.add((col, row))
            solver_widths[model_row] = max(solver_widths.get(model_row, 0), col)

    def check_reference(ref: Reference, model_row: int, owner: str) -> None:
        """Prove a referenced cell is prepared or belongs to a valid annual stage."""
        if ref.sheet == 'Trial_Inputs':
            for col, row in coordinates(ref) - trial_inputs:
                public_input_link(col, row, trial_input_formulas)
                trial_inputs.add((col, row))
            require(ref.inside(prepared), f'{owner} reads an unprepared trial input')
        elif ref.sheet == DATED_SCHEDULE:
            require(ref.left == ref.right and ref.top == ref.bottom, f'{owner} uses an undated policy range')
            if (ref.left, ref.top) in schedule:
                parent = schedule[ref.left, ref.top]
                for source in references(parent, DATED_SCHEDULE):
                    require(source.sheet == DATED_SCHEDULE and not coordinates(source) & schedule.keys(),
                            f'Oregon policy guard reads a mutable calculation at {letter(ref.left)}{ref.top}')
        elif ref.sheet in STABLE:
            return
        elif ref.sheet == 'Risk_Trials':
            require(ref.is_cell('Risk_Trials', 2, 3), f'{owner} reads a saved market result')
        elif ref.sheet == 'Random_Numbers':
            require(ref.inside(prepared), f'{owner} reaches an unprepared market draw')
        elif ref.sheet == SOLVER:
            start = solver_first(model_row)
            require(start <= ref.top <= ref.bottom < start + ROWS and coordinates(ref) <= solver_cells,
                    f'{owner} reads a different or missing solver slot at {letter(ref.left)}{ref.top}')
        elif ref.sheet in ANNUAL_SHEETS:
            if ref.sheet == MARKET and (ref.top < 6 or ref.left > number('AI')):
                require(ref.inside(prepared) or static_market(ref, set()), f'{owner} reads a market helper before preparation')
            else:
                require(coordinates(ref) <= annual[ref.sheet].keys(),
                        f'{owner} reads a missing annual value at {ref.sheet}!{letter(ref.left)}{ref.top}')
                annual_reference(ref, model_row, ())
        else:
            raise ValueError(f'{owner} reads an unclassified worksheet {ref.sheet}')

    for col, row, formula, shared in solver:
        if row < 2 or col == SOURCE_COLUMN or formula is None:
            continue
        model_row = 6 + (row - 2) // ROWS
        owner = f'{SOLVER}!{letter(col)}{row}'
        for ref in solver_reference_envelopes(col, row, formula, shared, solver_first(model_row), solver_widths[model_row]):
            if ref.sheet == SOLVER and ref.left == ref.right == SOURCE_COLUMN:
                require(ref.absolute, f'{owner} has a relative funding source')
                per_slot[model_row].update(range(ref.top, ref.bottom + 1))
            else:
                check_reference(ref, model_row, owner)
                if ref.sheet != SOLVER:
                    direct_stages[model_row].update(stage_dependencies(ref, model_row))
    for model_row, cache_rows in per_slot.items():
        for row in cache_rows:
            require(row in source_targets, f'Model row {model_row} has no source at BE{row}')
            check_reference(source_targets[row], model_row, f'Model row {model_row} using BE{row}')
    formula_count = len(solver_cells) + len(source_targets)
    for sheet, formulas in annual.items():
        for (col, row), formula in formulas.items():
            model_row = row - int(sheet == MARKET)
            if not FIRST <= model_row <= LAST or (sheet == MARKET and col > number('AI')):
                continue
            formula_count += 1
            sources = tuple(references(formula, sheet))
            for ref in sources:
                check_reference(ref, model_row, f'{sheet}!{letter(col)}{row}')
            annual_graphs[model_row][sheet, col] = set().union(*(stage_dependencies(ref, model_row) for ref in sources))
    for address in ('B2', 'B5'):
        require((2, int(address[1:])) in receipt, f'The Oregon receipt lost {address}')
    receipt_gate, = (ref for ref in references(captures[trials.SHEET][3, 7], trials.SHEET) if ref.sheet == RECEIPT)
    require(receipt_gate.is_cell(RECEIPT, 2, 5), 'The selected Oregon capture lost its fiscal-year gate.')
    formula_count += audit_capture_inputs(captures | {RECEIPT: receipt}, annual, prepared, schedule_end, editor)
    slots = derive_slots(per_slot, solver_widths, source_targets)
    for model_row, slot in slots.items():
        graph = annual_graphs[model_row]
        ref_rows = range(slot.bank_first, slot.bank_last + 1)
        graph['sources', 0] = set().union(*(stage_dependencies(source_targets[row], model_row) for row in ref_rows))
        graph['solve', 0] = {('sources', 0)} | direct_stages[model_row]
    orders, _, _, _ = read_stages(legacy)
    order_gaps = []
    for model_row, graph in annual_graphs.items():
        try:
            walk_order(graph, orders[min(model_row - FIRST, 2)])
        except ValueError as error:
            order_gaps.append(f'Model row {model_row}: {error}')
    return RefreshContract(slots, source_targets, frozenset(trial_inputs), formula_count, tuple(order_gaps))


def legacy_gaps(contract: RefreshContract, vba: str) -> tuple[str, ...]:
    """Compare the workbook's actual source ranges with the legacy prepared windows."""
    _, _, (prefix, next_bank, base_row, stride), width = read_stages(vba)
    preparation = prep_regions(vba)
    errors = [
        f'Trial_Inputs!{letter(col)}{row} was not prepared'
        for col, row in sorted(contract.trial_inputs)
        if not Reference('Trial_Inputs', col, row, col, row, True).inside(preparation)
    ]
    for year, slot in contract.slots.items():
        if slot.solver_width > width:
            errors.append(f'Model row {year}: solver needs {letter(slot.solver_width)}, ends at {letter(width)}')
        current_bank = next_bank + (year - base_row) * stride
        missed = [
            row for row in sorted(slot.source_rows)
            if (row > prefix if year == 6 else not (
                current_bank <= row < current_bank + stride or
                (row <= prefix and contract.source_targets[row].sheet in STABLE | {'Trial_Inputs', DATED_SCHEDULE})
            ))
        ]
        if missed:
            label = ', '.join(f'BE{row}' for row in missed)
            errors.append(f'Model row {year}: legacy funding preparation misses {label}')
    return tuple(errors)
