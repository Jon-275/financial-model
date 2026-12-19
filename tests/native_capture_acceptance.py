"""Compare populated release examples with the visible worksheet trial formulas.

A captured trial comes from the Python engine, which taxes brokerage income by the H2 rule;
the worksheet trial formulas keep the rule before H2 until the formula sheets are deleted.
By owner ruling A (2026-12-16), each checked trial is held three ways: its captured row equals
the engine's own run of that trial, the worksheet equals the engine run with H2 undone
(``h2_undone``) in every captured cell, and the cells H2 moves are reported by name and count.
H2 may move no per-year cell of a year before the first brokerage sale with a yield, so there the
captured row equals the worksheet; only path-summary cells and later years are reported as moved.
A trial with no brokerage sale with a yield must match the worksheet directly.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from math import isclose, isfinite
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import native_capture as trial
import native_funding_paths as paths
from native_capture_layout import (
    ANNUAL_CAPACITY, FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH, TRIAL_ANNUAL_FIRST,
    TRIAL_RECORD_COLUMN,
)
from workbook_recalc import clear_formula_results, recalculate
from xlsx_read import Sheet, Workbook, col_letter
from xlsx_values import X, sheet_parts, write_values


def same(actual, expected):
    if expected in (None, ''):
        return actual in (None, '')
    if isinstance(expected, (float, int)) and type(actual) in (float, int):
        return isclose(actual, expected, rel_tol=2e-14, abs_tol=.01)
    return actual == expected


def check_refresh_date(sheet, cell, code):
    # The trial stores a calendar date from TODAY(); the run time is recorded separately.
    value = cell.value
    if type(value) not in (int, float) or not isfinite(value) or value <= 0 or value != int(value):
        raise AssertionError(f'Trial {code}, {sheet.title}!{cell.coordinate} needs a valid refresh date.')


def compare_rows(sheet, saved_sheet, live, saved, last, code, *, first=1, refresh_date=False):
    count = 0
    for column in range(first, last + 1):
        label = col_letter(column)
        calculated = sheet[f'{label}{live}']
        stored = saved_sheet[f'{label}{saved}']
        # A release example can be checked on a different day.
        if refresh_date and label == 'AB':
            check_refresh_date(sheet, calculated, code)
            check_refresh_date(saved_sheet, stored, code)
        elif not same(stored.value, calculated.value):
            raise AssertionError(f'Trial {code}, {sheet.title}!{label}{saved} differs from its worksheet result.')
        count += 1
    return count


def trial_year(column: int) -> int | None:
    """Return the year position of a ``Risk_Trials`` column (-1 for the opening balance), or None for a path summary."""
    if not TRIAL_ANNUAL_FIRST <= column < TRIAL_RECORD_COLUMN:
        return None
    return (column - TRIAL_ANNUAL_FIRST) % ANNUAL_CAPACITY - 1


def funding_year(column: int) -> int | None:
    """Return the year position of a funding ledger column (-1 for the opening year), or None outside the years."""
    if not FUNDING_ANNUAL_FIRST <= column < FUNDING_RECORD_COLUMN:
        return None
    return (column - FUNDING_ANNUAL_FIRST) // FUNDING_YEAR_WIDTH - 1


@dataclass(frozen=True)
class EngineRows:
    """One captured row as the engine lays it out from column A: as it runs, with H2 undone, and with only the walk undone.

    ``h2`` is the engine's own run (H2, whole-dollar requests), which the captured row holds.
    ``undone`` is the engine of stage S1c (the brokerage rule before H2, requests to the cent),
    which the worksheet computes. ``cents`` is the engine with only the funding walk undone
    (H2 with requests to the cent): it parts what H2 moves (``cents`` against ``undone``, never
    before the first yielding sale) from what whole-dollar requests move (``h2`` against
    ``cents``, in any year; counted and named, lead ruling of 2026-12-17, until unit K-5).
    ``None`` stands for a run with no walk move (``cents`` is ``h2``).

    ``first_sale`` is the year position of the first brokerage sale with a yield (None when
    there is none); ``year_of`` gives a column's year position, or None for a path-summary cell.
    """

    h2: Sequence[object]
    undone: Sequence[object]
    first_sale: int | None
    year_of: Callable[[int], int | None]
    cents: Sequence[object] | None = None


def compare_h2_rows(sheet: Any, saved_sheet: Any, live: int, saved: int, last: int, code: int, engine: EngineRows,
                    *, first: int = 1, refresh_date: bool = False) -> tuple[int, list[str], list[str]]:
    """Hold a captured row to the engine and the worksheet to the engine with H2 undone; return the count, the H2 cells and the walk cells.

    For every column: the captured cell equals the engine's own run (``same``); the worksheet
    cell equals the engine run with H2 undone. A cell that H2 moves (the cent run against the
    H2-undone run) is named; it may not lie in a year before the first yielding sale. A cell
    that whole-dollar requests move (the engine's own run against the cent run) is named
    separately and may lie in any year. A path with no brokerage sale with a yield may have
    no H2 cell, and when no walk cell either its captured row must also equal the worksheet
    directly. A refresh date is checked for validity on both sides.
    """
    count, moved, walked = 0, [], []
    cents_row = engine.h2 if engine.cents is None else engine.cents
    for column in range(first, last + 1):
        label = col_letter(column)
        calculated = sheet[f'{label}{live}']
        stored = saved_sheet[f'{label}{saved}']
        count += 1
        if refresh_date and label == 'AB':
            check_refresh_date(sheet, calculated, code)
            check_refresh_date(saved_sheet, stored, code)
            continue
        h2, undone, cents = engine.h2[column - 1], engine.undone[column - 1], cents_row[column - 1]
        if not same(stored.value, h2):
            raise AssertionError(f"Trial {code}, {saved_sheet.title}!{label}{saved} differs from the engine's own run.")
        if not same(calculated.value, undone):
            raise AssertionError(f'Trial {code}, {saved_sheet.title}!{label}{saved} differs from the engine run '
                                 'with H2 undone.')
        if not same(h2, cents):
            walked.append(f'{label}{saved}')
        if not same(cents, undone):
            year = engine.year_of(column)
            if year is not None and engine.first_sale is not None and year < engine.first_sale:
                raise AssertionError(f'Trial {code}, {saved_sheet.title}!{label}{saved} moves under H2 in year {year}, '
                                     f'before the first brokerage sale with a yield in year {engine.first_sale}.')
            moved.append(f'{label}{saved}')
    if engine.first_sale is None:
        if moved:
            raise AssertionError(f'Trial {code} has no brokerage sale with a yield, but H2 moves {", ".join(moved)}.')
        if not walked:
            compare_rows(sheet, saved_sheet, live, saved, last, code, first=first, refresh_date=refresh_date)
    return count, moved, walked


def engine_rows(workbook: Path, codes: Collection[int], representatives: Collection[int]) -> dict[int, dict[str, EngineRows]]:
    """Run each code's path on the engine as the release run captured it, with H2 undone, and with only the walk undone.

    The plan is read from the completed run's own calculated sheets and its market settings
    from ``Risk_Settings``; each trial row is laid out with its saved assumption record and
    refresh date, so a captured row that equals it is the engine's own result. A representative
    code also lays out its funding ledger row. The runs are serial: ``h2_undone`` patches
    shared engine functions.
    """
    import funding_s3
    import h2_undone
    from native_bootstrap import RunSettings, _funding_row, _run_inputs, _trial_row, planned_openings
    from risk_engine.annual import first_yielding_sale
    from risk_engine.facts import assumptions
    from risk_engine.market import path_model, path_specs
    from risk_engine.native_annual import NativeAnnualModel
    from risk_engine.paths import Guardrail
    from risk_engine.scenario import load_state_runtime_scenario

    with Workbook(workbook) as book:
        count, seed, volatility, vary, deviation, persistence, lower, upper = (
            book['Risk_Settings'][f'B{row}'].value for row in range(29, 37))
        settings = RunSettings(int(count), int(seed), volatility, bool(vary), deviation, persistence, lower, upper)
        data = book[trial.SHEET]
        saved = {int(data[f'A{row}'].value): (data[f'B{row}'].value, data[f'AB{row}'].value)
                 for row in range(trial.FIRST, trial.LAST + 1) if data[f'A{row}'].value is not None}
    calendar = NativeAnnualModel(load_state_runtime_scenario(workbook))
    inputs = _run_inputs(calendar, settings)
    specs = {spec.code: spec for spec in path_specs(inputs, assumptions(inputs), pairs=settings.count)}

    def run(code: int) -> tuple[dict[str, tuple[object, ...]], int | None]:
        """Lay out one code's captured rows on the running engine, with the year of its first yielding sale."""
        spec, (context, timestamp) = specs[code], saved[code]
        annual = path_model(inputs, spec)
        flexible = {'guardrail': Guardrail(*inputs.risk.guardrail),
                    'planned_openings': planned_openings(inputs, calendar)} if spec.flexible else {}
        path = annual.run(spec.returns, audit=True, **flexible)
        rows = {trial.SHEET: _trial_row(code, annual, path, context, timestamp)}
        if code in representatives:
            rows[paths.DATA_SHEET] = _funding_row(code, annual, annual.run(spec.returns, audit=True), context)
        return rows, first_yielding_sale([year.audit['Projection'] for year in path.years])

    result = {}
    for code in codes:
        h2, h2_sale = run(code)
        with h2_undone.undone():
            undone, undone_sale = run(code)
        with funding_s3.undone():
            cents, cents_sale = run(code)
        sales = [sale for sale in (h2_sale, undone_sale, cents_sale) if sale is not None]
        sale = min(sales) if sales else None
        result[code] = {sheet: EngineRows(h2[sheet], undone[sheet], sale,
                                          funding_year if sheet == paths.DATA_SHEET else trial_year, cents[sheet])
                        for sheet in h2}
    return result


def _number(value, location, maximum=None):
    if type(value) not in (int, float) or not isfinite(value) or value < 0 or (maximum is not None and value > maximum):
        raise AssertionError(f'{location} must contain a finite number in the expected range.')
    return value


def expected_cut(fixed_openings, plan_years, threshold, fraction, share):
    """Before the first cut, a flexible path has the fixed path's opening balances."""
    _number(threshold, 'Risk_Settings!B6', 1)
    _number(fraction, 'Risk_Settings!B7', 1)
    _number(share, 'Risk_Settings!B8', 1)
    cut = False
    for fixed, (base, has_flexible_spending) in zip(fixed_openings, plan_years, strict=True):
        _number(fixed, 'Fixed opening balance')
        _number(base, 'Base opening balance')
        cut |= bool(fraction and share and has_flexible_spending and fixed < threshold * base)
    return cut


def validate_cut_decisions(book: Workbook, data: Sheet, positions: dict[int, int], *, announce: bool = True) -> int:
    """Check the first cut against the fixed path and count the compared pairs."""
    inputs, projection, settings = (book[name] for name in ('Inputs', 'Projection', 'Risk_Settings'))
    horizon = _number(inputs['B70'].value, 'Inputs!B70', trial.ANNUAL_CAPACITY)
    if horizon != int(horizon) or horizon < 2:
        raise AssertionError('The paired trials require a valid plan horizon.')
    budget = _number(inputs['B37'].value, 'Inputs!B37')
    mortgage = _number(inputs['B38'].value, 'Inputs!B38')
    survivor = _number(inputs['B56'].value, 'Inputs!B56')
    threshold, fraction, share = (settings[f'B{row}'].value for row in (6, 7, 8))
    plan_years = []
    for row in range(6, 5 + int(horizon)):
        stage, filing = projection[f'E{row}'].value, projection[f'F{row}'].value
        if stage not in ('Working', 'Bridge', 'Pre-Medicare', 'Medicare') or filing not in ('MFJ', 'Single'):
            raise AssertionError(f'Projection row {row} has an unknown stage or filing status.')
        # Only the nonmortgage part of retirement living costs can be cut.
        # Its sign is unchanged by the positive simulated price index.
        eligible = stage != 'Working' and budget > mortgage and (filing != 'Single' or survivor > 0)
        plan_years.append((projection[f'BH{row-1}'].value, eligible))
    nominal_start = trial.ANNUAL_FIRST + trial.ANNUAL_CAPACITY
    openings = [col_letter(nominal_start + offset) for offset in range(len(plan_years))]
    pairs = 0
    for code, row in positions.items():
        if 1 <= code <= 1000:
            partner = code + 1000
        elif 2001 <= code <= 2013:
            partner = code + 100
        else:
            continue
        fixed = (data[f'{col}{row}'].value for col in openings)
        actual = data[f'I{positions[partner]}'].value
        if expected_cut(fixed, plan_years, threshold, fraction, share) != (actual > 0):
            raise AssertionError(f'Flexible trial {partner} cut decision disagrees with its fixed path.')
        pairs += 1
    if announce:
        print(f'PASS independent first-cut decisions for {pairs} fixed and flexible pairs.')
    return pairs


def validate_uncut_pairs(data: Sheet, positions: dict[int, int], *, announce: bool = True) -> int:
    """Compare complete paired financial histories and their capture metadata."""
    compared = 0
    for code, row in positions.items():
        if 1001 <= code <= 2000:
            fixed = code - 1000
        elif 2101 <= code <= 2113:
            fixed = code - 100
        else:
            continue
        fixed_row = positions[fixed]
        signature = col_letter(trial.SIGNATURE_COLUMN)
        context = data[f'B{fixed_row}'].value
        if not isinstance(context, str) or not context:
            raise AssertionError(f'Fixed trial {fixed} has no captured assumption record.')
        for number, saved in ((code, row), (fixed, fixed_row)):
            for col in ('B', signature):
                if data[f'{col}{saved}'].value != context:
                    raise AssertionError(f'Trial {number} has a different captured assumption record in {col}.')
            check_refresh_date(data, data[f'AB{saved}'], number)
        years = _number(data[f'I{row}'].value, f'Flexible trial {code} cut years', trial.ANNUAL_CAPACITY - 1)
        amount = _number(data[f'J{row}'].value, f'Flexible trial {code} spending reduction')
        if years != int(years) or bool(years) != bool(amount):
            raise AssertionError(f'Flexible trial {code} has inconsistent spending cuts.')
        if data[f'I{fixed_row}'].value != 0 or data[f'J{fixed_row}'].value != 0:
            raise AssertionError(f'Fixed trial {fixed} recorded a spending cut.')
        if years:
            continue
        for index in range(3, trial.SIGNATURE_COLUMN):
            if index == 28:  # The two trials can run on opposite sides of midnight.
                continue
            column = col_letter(index)
            if data[f'{column}{row}'].value != data[f'{column}{fixed_row}'].value:
                raise AssertionError(f'No-cut trial {code} differs from fixed trial {fixed} in {column}{row}.')
        compared += 1
    if announce:
        print(f'PASS {compared} no-cut flexible paths exactly match their fixed paths.')
    return compared


def prepare_trial_copy(workbook, destination):
    """Run the live worksheet formulas with empty capture areas, as on first use.

    Compare the results to the published file independently. Loading thousands
    of completed paths into Calc for each trial would calculate the report
    repeatedly and compare its saved data with a resaved version of itself.
    """
    with ZipFile(workbook) as source, ZipFile(destination, 'x', ZIP_DEFLATED, compresslevel=3) as output:
        parts = sheet_parts(source)
        ranges = {parts[trial.SHEET]: (trial.FIRST, trial.LAST),
                  parts[paths.DATA_SHEET]: (paths.FIRST_ROW, paths.LAST_ROW)}
        for part in source.namelist():
            payload = source.read(part)
            if part in ranges:
                root = etree.fromstring(payload)
                first, last = ranges[part]
                for row in root.find(X + 'sheetData'):
                    if first <= int(row.get('r')) <= last:
                        # The primary table also has ranking formulas beyond
                        # the captured columns. Keep every calculation intact.
                        row[:] = [c for c in row if c.find(X + 'f') is not None]
                payload = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
            output.writestr(part, payload)


def validate(workbook, requested, office, jobs=1):
    with Workbook(workbook) as book:
        if book['Risk_Data']['Z1'].value != 'current':
            raise AssertionError('The workbook requires a completed run.')
        n = int(book['Risk_Settings']['B29'].value)
        codes = [*range(1, n + 1), *range(1001, 1001 + n), *range(2001, 2014),
                 *range(2101, 2114), *range(2201, 2208)]
        positions = {code: trial.FIRST + index for index, code in enumerate(codes)}
        data = book[trial.SHEET]
        for code, row in positions.items():
            if data[f'A{row}'].value != code or data[f'C{row}'].value != 1:
                raise AssertionError(f'Trial {code} is missing or invalid.')
        for row in range(trial.FIRST + len(codes), trial.LAST + 1):
            if data[f'A{row}'].value is not None or data[f'C{row}'].value is not None:
                raise AssertionError('Unused trial capacity contains results.')
        validate_uncut_pairs(data, positions)
        validate_cut_decisions(book, data, positions)
        if requested == 'pairs':
            return
        funding = book[paths.DATA_SHEET]
        representatives = {r: int(funding[f'A{r}'].value) for r in range(paths.FIRST_ROW, paths.LAST_ROW + 1)}
    checked = tuple(codes if requested == 'all' else map(int, requested.split(',')))
    if any(code not in positions for code in checked):
        raise ValueError('A requested code does not belong to this completed batch.')
    # Serial, before the Calc threads: the H2-undone run patches shared engine functions.
    engine = engine_rows(workbook, checked, set(representatives.values()))
    with TemporaryDirectory() as temp:
        root = Path(temp)
        cleared = root / 'empty-trials.xlsx'
        clean = root / 'clean.xlsx'
        prepare_trial_copy(workbook, cleared)
        clear_formula_results(cleared, clean)
        def verify(code):
            with TemporaryDirectory(dir=root) as run:
                folder = Path(run)
                source = folder / 'trial.xlsx'
                write_values(clean, source, {trial.SHEET: {'B3': code}, 'Risk_Data': {'Z6': 'running'}})
                out = folder / 'out'
                out.mkdir()
                calculated = recalculate(source, out, folder / 'profile', office, 600)
                with Workbook(calculated) as book:
                    if book['Market_Paths']['J3'].value != 'OK' or book[trial.SHEET]['C7'].value != 1:
                        raise AssertionError(f'Trial {code} failed a worksheet check.')
                    rows = engine[code]
                    total, moved, walked = compare_h2_rows(book[trial.SHEET], data, 7, positions[code],
                                                           trial.SIGNATURE_COLUMN, code, rows[trial.SHEET],
                                                           refresh_date=True)
                    moved = [f'{trial.SHEET}!{label}' for label in moved]
                    walked = [f'{trial.SHEET}!{label}' for label in walked]
                    for row, representative in representatives.items():
                        if code == representative:
                            cells, funding_moved, funding_walked = compare_h2_rows(
                                book[paths.DATA_SHEET], funding, paths.CURRENT_ROW, row, paths.SIGNATURE_COLUMN, code,
                                rows[paths.DATA_SHEET], first=2)
                            total += cells
                            moved += [f'{paths.DATA_SHEET}!{label}' for label in funding_moved]
                            walked += [f'{paths.DATA_SHEET}!{label}' for label in funding_walked]
                return code, total, moved, walked
        comparisons = h2_cells = walk_cells = 0
        pool = ThreadPoolExecutor(max_workers=jobs)
        try:
            for result in as_completed([pool.submit(verify, code) for code in checked]):
                code, count, moved, walked = result.result()
                print(f'PASS worksheet trial {code}: {count:,} captured cells', flush=True)
                if moved:
                    print(f'  Trial {code} sells from the brokerage account with a yield: {len(moved):,} captured cells '
                          f'differ between the H2 and H2-undone runs, both with requests to the cent (worksheet held to '
                          f'the H2-undone run, captured row to the engine\'s own run): {", ".join(moved)}', flush=True)
                if walked:
                    print(f'  Trial {code}: {len(walked):,} captured cells differ between the engine\'s own run '
                          f'(whole-dollar requests) and the run with requests to the cent: {", ".join(walked)}', flush=True)
                comparisons += count
                h2_cells += len(moved)
                walk_cells += len(walked)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        print(f'PASS {len(checked)} direct worksheet trials, {comparisons:,} captured cells; '
              f'{h2_cells:,} of them differ between the H2 and H2-undone runs (both with requests to the cent), and '
              f'{walk_cells:,} between the engine\'s own run (whole-dollar requests) and the cent run.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--codes', default='all', help='Comma-separated trial codes, pairs for saved no-cut paths, or all.')
    parser.add_argument('--soffice', default='soffice')
    parser.add_argument('--jobs', type=int, default=1)
    options = parser.parse_args()
    validate(options.workbook, options.codes, options.soffice, options.jobs)
