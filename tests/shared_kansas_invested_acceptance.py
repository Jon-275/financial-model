"""Independently reconcile a saved v11 Kansas batch and its ranked tax paths."""

from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
from math import isclose
from pathlib import Path
from unittest import TestCase

import input_order
from kansas_native_acceptance import pair_count, require
from native_capture_layout import (
    ANNUAL_CAPACITY, FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH,
    TRIAL_ANNUAL_FIRST, TRIAL_RECORD_COLUMN,
)
from native_excel_acceptance import check_reuse_note, positions
from oregon_native_acceptance import exact, receipt_bounds, verify_saved_runner
from risk_engine.paths import Guardrail, TrialOutcome
from risk_engine.report import _representative_trials
from shared_kansas_invested_runner import CASH_YEARS, CONTEXT, EDITOR, RECEIPT_VERSION, SCHEMA, SHEET
from test_risk_shared_kansas_invested_annual import SettlementYear, check_settlement, settlement_years
from test_risk_shared_kansas_invested_stresses import JOINT, SETTINGS, SINGLE, oracle, stress_path
from test_risk_shared_kansas_invested_trial import fixture, seeded_path
from xlsx_read import Cell, Sheet, Workbook, col_letter


CASES = {'single': SINGLE, 'joint': JOINT}
BASE_YEAR = 2026
AUDIT_FIELDS = (
    ('opening', 'BC'), ('opening', 'BD'), ('opening', 'BW'), ('projection', 'V'), ('projection', 'AE'),
    ('projection', 'CE'), ('projection', 'CF'), ('projection', 'BC'), ('projection', 'BD'),
    ('projection', 'BV'), ('projection', 'BW'), ('projection', 'N'), ('projection', 'AI'),
    ('projection', 'AS'), ('projection', 'AT'), ('projection', 'AV'),
)


def compare(cell: Cell, value: object, where: str, *, numeric_tolerance: float = 0.) -> None:
    """Compare exact literal types and allow only a bounded independent numeric difference."""
    actual = cell.value
    if type(value) in (int, float) and numeric_tolerance:
        matches = type(actual) in (int, float) and isclose(actual, value, rel_tol=2e-14, abs_tol=numeric_tolerance)
    else:
        matches = exact(actual, value)
    require(cell.formula is None and matches, f'{where} differs from the independent result (saved {actual!r}, expected {value!r}).')


def check_scope(book: Workbook, binary: bytes, inputs: dict, settings: dict) -> str:
    """Verify literal inputs, restored selector, case identity and dormant Oregon receipt."""
    for name, expected in input_order.route_entries(fixture(inputs, 1, settings), ordered=True).items():
        for address, value in expected.items():
            compare(book[name][address], value, f'{name}!{address}')
    compare(book['Plan Inputs']['B4'], 1, 'Plan Inputs!B4')
    compare(book['Inputs'][input_order.MARKER], EDITOR, f'Inputs!{input_order.MARKER}')
    data, trial = book['Risk_Data'], book['Risk_Trials']
    compare(data['Z2'], SCHEMA, 'Risk_Data!Z2')
    require(trial['C7'].value == 1 and book['Trial_Inputs']['B70'].value == inputs['D53'] - inputs['D8'] + 1,
            'The original trial and horizon did not return.')
    context = book['Market_Paths']['BB3'].value
    require(type(context) is str and context.startswith(CONTEXT), 'Wrong live v11 context.')
    compare(data['Z8'], context, 'Risk_Data!Z8')
    require(book['Oregon_Market_Receipt']['B3'].value == 'inactive', 'An Oregon receipt became active for Kansas.')
    _, (left, first, right, last) = receipt_bounds(binary)
    for row in range(first, last + 1):
        for column in range(left, right + 1):
            ref = f'{col_letter(column)}{row}'
            compare(book['Oregon_Market_Receipt'][ref], None, f'Oregon_Market_Receipt!{ref}')
    return context


def check_receipt(book: Workbook, inputs: dict, settings: dict) -> None:
    """Rebuild the full typed Kansas receipt, including inactive years and household facts."""
    final = BASE_YEAR + CASH_YEARS - inputs['D8']
    head = (
        f't{RECEIPT_VERSION}', 1, f"t{inputs['D137']}", 'tKS', 'tks-individual-2027-nominal-v1', 2027,
        'tHold the published 2027 Kansas amounts and rates', 'tYes', 0, BASE_YEAR, inputs['D8'], inputs['D53'],
        BASE_YEAR + inputs['D53'] - inputs['D8'], final, 2027, CASH_YEARS,
        3605, 850, 9160, 23000, 8240, 700, 18320, 46000, .052, .0558,
        'tinvested brokerage and signed federal loss', settings['B32'],
        *(settings[f'B{row}'] for row in range(33, 37)),
    )
    rows = [head[i:i+4] for i in range(0, len(head), 4)]
    for year in range(2027, 2027 + CASH_YEARS):
        rows.append((year, 2027, 'tPublished' if year == 2027 else 'tNominal forecast',
                     'tks-individual-2027-nominal-v1') if year <= final else (None,) * 4)
    rows += [
        (inputs['D9'] if inputs['D137'] == 'Joint' else 'b', inputs['D52'], inputs['D87'], inputs['D88']),
        (inputs['D44'], inputs['D45'] if inputs['D44'] else 'b', inputs['D25'], inputs['D51']),
        (inputs['D127'], 'tYes', None, None),
    ]
    sheet = book[SHEET]
    require(all(sheet[key].value is True for key in ('B3', 'B4', 'B5', 'B7')) and sheet['B6'].value == 'matching',
            'The saved Kansas fiscal receipt must match.')
    for row, values in enumerate(rows, 9):
        for live, saved, expected in zip('EFGH', 'JKLM', values, strict=True):
            require(exact(sheet[f'{live}{row}'].value, expected), f'{SHEET}!{live}{row} differs from the live policy.')
            compare(sheet[f'{saved}{row}'], expected, f'{SHEET}!{saved}{row}')


def compare_row(sheet: Sheet, row: int, fields: dict[int, object], *, exact_columns: tuple[int, ...] = ()) -> int:
    """Compare the selected literal financial fields in one saved row."""
    for column, number in fields.items():
        address = f'{col_letter(column)}{row}'
        compare(sheet[address], number, f'{sheet.title}!{address}',
                numeric_tolerance=0. if column in exact_columns else .011)
    return len(fields)


def compare_blank_tail(sheet: Sheet, row: int, first: int, stop: int) -> None:
    """Verify that no formula or result survives outside the expected horizon."""
    for column, cell in sheet.rows.get(row, {}).items():
        if first <= column < stop:
            compare(cell, None, f'{sheet.title}!{cell.coordinate}')


def compare_audit(sheet: Sheet, ranked: tuple[int, ...], years_by_code: dict[int, tuple[SettlementYear, ...]]) -> int:
    """Check every ranked audit cell, including duplicate and unused path slots."""
    seen: set[int] = set()
    for slot, code in enumerate(ranked):
        annual = () if code in seen else years_by_code[code]
        seen.add(code)
        for offset in range(CASH_YEARS):
            if offset < len(annual):
                year = annual[offset]
                values = (code, year.projection['B'], *(getattr(year, group)[key] for group, key in AUDIT_FIELDS))
            else:
                values = (None,) * 18
            row = 9 + slot * CASH_YEARS + offset
            compare_row(sheet, row, dict(enumerate(values, 19)), exact_columns=(19, 20))
    return sum(len(years_by_code[code]) for code in seen)


def compare_batch(book: Workbook, inputs: dict, settings: dict, context: str) -> tuple[int, int, int]:
    """Independently settle every paired and stress trial and rank the fixed paths."""
    runs = positions(book)
    count = settings['B29']
    table, funding = book['Risk_Trials'], book['Funding_Path_Data']
    tables, costs = oracle()
    opening = inputs['D25'] + inputs['D26']
    baseline = (opening, *(year.projection['BH'] for year in settlement_years(tables, inputs, stress=costs)))
    policy = Guardrail(settings['B6'], settings['B7'], settings['B8'])
    fixed: dict[int, tuple[SettlementYear, ...]] = {}
    outcomes: list[TrialOutcome] = []
    checked = 0
    for code, row in runs.items():
        path = stress_path(inputs, code, settings) if code >= 2001 else seeded_path(inputs, code, settings)
        flexible = 1001 <= code <= 2000 or 2101 <= code <= 2113
        annual = settlement_years(tables, inputs, path=path, policy=policy if flexible else None,
                                  baseline=baseline, stress=costs._replace(code=code))
        real = tuple(year.projection['BH'] / year.projection['H'] for year in annual)
        nominal = tuple(year.projection['BH'] for year in annual)
        deficits = tuple(step.cash['Q'] / step.projection['H'] for step in annual)
        cuts = tuple(step.market['AE'] / step.projection['H'] for step in annual)
        failed = next((year for year in annual if year.cash['Q'] >= .01), None)
        first_age = failed.projection['C'] if failed else None
        fields = {1: code, 2: context, 3: 1, 4: int(failed is None), 5: first_age, 6: max(deficits),
                  7: real[-1], 8: nominal[-1], 9: sum(cut > 0 for cut in cuts), 10: sum(cuts),
                  29: 0, 30: deficits[-1], 31: annual[-1].projection['H'],
                  32: failed.cash['Q'] if failed else None, 33: annual[-1].projection['C'],
                  TRIAL_RECORD_COLUMN: context}
        if failed:
            price = failed.projection['H']
            fields.update({11: failed.projection['B'], 12: price, 13: failed.cash['Q'] / price,
                           14: failed.cash['Q'] / price, 15: 0})
        else:
            fields.update(dict.fromkeys(range(11, 28)))
        for start, values in ((TRIAL_ANNUAL_FIRST, real), (TRIAL_ANNUAL_FIRST + ANNUAL_CAPACITY, nominal)):
            fields.update({start: opening, **{start+i: value for i, value in enumerate(values, 1)}})
            compare_blank_tail(table, row, start + len(values) + 1, start + ANNUAL_CAPACITY)
        checked += compare_row(table, row, fields, exact_columns=(1, 3, 4, 5, 9, 11, 33))
        if code <= count:
            fixed[code] = annual
            outcomes.append(TrialOutcome(code, first_age, real[-1], max(deficits)))

    ranked = tuple(code for _, _, code in _representative_trials(outcomes))
    for row, code in enumerate(ranked, 8):
        fields = {1: code, 2: context, 3: 1, FUNDING_RECORD_COLUMN: context}
        for i, year in enumerate(fixed[code], 1):
            group = FUNDING_ANNUAL_FIRST + i * FUNDING_YEAR_WIDTH
            p = year.projection
            fields.update({group + offset: value for offset, value in {
                0: p['B'], 1: p['C'], 2: p['H'], 17: p['V'], 18: p['W'], 23: p['BC'], 24: p['BE'],
                27: p['BH'], 29: year.cash['Q'], 34: p['N'], 37: p['AV'],
            }.items()})
        compare_blank_tail(funding, row, FUNDING_ANNUAL_FIRST + (len(fixed[code]) + 1) * FUNDING_YEAR_WIDTH,
                           FUNDING_RECORD_COLUMN)
        checked += compare_row(funding, row, fields, exact_columns=(1, 3))
    audit_years = compare_audit(book[SHEET], ranked, fixed)
    check_reuse_note(book['Risk_Data']['Z9'].value, book['Risk_Settings']['A44'].value, count, expected=0)
    check_settlement(TestCase(), book, tables, inputs, path=seeded_path(inputs, 1, settings),
                     stress=costs, threshold_witness=False)
    return len(runs), checked, audit_years


def run(path: Path, case: str, count: int) -> None:
    """Verify a fixed workbook snapshot rather than reading a moving desktop save."""
    binary = path.read_bytes()
    verify_saved_runner(binary, invested_kansas=True)
    inputs, settings = CASES[case], SETTINGS | {'B29': count}
    with Workbook(BytesIO(binary)) as book:
        context = check_scope(book, binary, inputs, settings)
        check_receipt(book, inputs, settings)
        trials, fields, years = compare_batch(book, inputs, settings, context)
    print(f'{case}-{count}: {trials} captured trials, {fields} independent fields, {years} ranked tax years.')
    print(sha256(binary).hexdigest())


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=CASES)
    parser.add_argument('saved', type=Path)
    parser.add_argument('--pairs', type=pair_count, default=5)
    args = parser.parse_args()
    run(args.saved, args.case, args.pairs)
