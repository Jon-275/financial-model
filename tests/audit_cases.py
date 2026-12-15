"""Replay the 23 recorded v1.7.0 audit cases and say which observations still hold.

Each case edits a disposable copy of the published workbook, recalculates it in LibreOffice
Calc, reads the recorded cells and reconciles the annual plan with the Python model. A check
marked ``open`` must still show the v1.7.0 value. A check marked ``fixed`` must show the
corrected value and be named in an expected-moves file. Anything else fails and is named.

Run ``PYTHONPATH=tools:tests python tests/audit_cases.py [case id ...]``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from typing import Any

import input_order
from native_capture_acceptance import prepare_trial_copy
from risk_engine.annual import reconcile
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import load_state_runtime_scenario
from workbook_recalc import clear_formula_results, recalculate
from xlsx_read import Workbook
from xlsx_values import write_values

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / 'tests' / 'audit' / 'v170_cases.json'
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
EXPECTED_MOVES = ROOT / 'tests' / 'golden' / 'expected_moves'
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
REQUIRE_CALC = 'AUDIT_REQUIRE_CALC'
WORKERS = 'AUDIT_CASE_WORKERS'

FINDINGS = ('C1', 'H1', 'H2', 'H3', 'H4', 'H5', 'H7', 'M1')
LOG_COUNTS = {'age': 9, 'edge': 4, 'other': 3, 'claim': 2, 'cohort': 2, 'control': 3}
BASES = ('recorded', 'derived', 'needs_decision', 'none')
SUMMARY = 'Summary!B8'
OPEN_TOLERANCE = 1e-6    # an open check still shows the v1.7.0 value
FIXED_TOLERANCE = 0.005  # a fixed check shows the corrected value to the cent
DISTINCT = 0.01          # a corrected value must differ from v1.7.0 by more than this
RECONCILED = 0.01        # largest allowed gap between the workbook and the Python model
OUTCOMES = ('reproduced', 'fixed', 'failed', 'skipped')

Value = float | int | str | None
Case = Mapping[str, Any]
Check = Mapping[str, Any]


@dataclass(frozen=True)
class Result:
    """What one case showed: its outcome and every message that explains it."""

    case: str
    outcome: str
    messages: tuple[str, ...] = ()


def load(path: Path = RECORD) -> dict[str, Any]:
    """Read the recorded cases."""
    return json.loads(path.read_text(encoding='utf-8'))


def _number(value: object) -> bool:
    """Say whether a value is a number (a boolean is not)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same(left: object, right: object, tolerance: float) -> bool:
    """Compare two numbers within a tolerance, or two other values exactly."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(left - right) <= tolerance
    return type(left) is type(right) and left == right


def listed_fixes(directory: Path = EXPECTED_MOVES) -> set[str]:
    """Collect the audit checks that expected-moves files name, as ``case:Sheet!Cell``."""
    names: set[str] = set()
    for path in sorted(directory.glob('*.json')):
        names.update(json.loads(path.read_text(encoding='utf-8')).get('audit_checks', ()))
    return names


def _check_problems(where: str, check: Check) -> list[str]:
    """Name every rule one recorded check breaks."""
    found: list[str] = []
    status, basis, old, new = (check.get(key) for key in ('status', 'correct_basis', 'v170', 'correct'))
    if status not in ('open', 'fixed'):
        found.append(f'{where}: status must be open or fixed')
    if basis not in BASES:
        found.append(f'{where}: unknown correct_basis {basis!r}')
    if not (_number(old) or isinstance(old, str)):
        found.append(f'{where}: v170 must be a number or text')
    if not set(check.get('findings', ('?',))) <= set(FINDINGS):
        found.append(f'{where}: findings must come from {", ".join(FINDINGS)}')
    if basis in ('recorded', 'derived'):
        if new is None or not check.get('source'):
            found.append(f'{where}: a {basis} value needs a number and a source')
        elif _number(new) != _number(old) or _same(old, new, DISTINCT):
            found.append(f'{where}: the correct value must differ from v1.7.0 by more than {DISTINCT}')
    else:
        if new is not None:
            found.append(f'{where}: correct must be null when the basis is {basis}')
        if status == 'fixed':
            found.append(f'{where}: a fixed check needs a recorded or derived correct value')
    if (basis == 'needs_decision') != bool(check.get('decision')):
        found.append(f'{where}: decision text belongs to needs_decision checks, and only to them')
    return found


def problems(record: Mapping[str, Any], listed: Iterable[str]) -> list[str]:
    """Name every way the record breaks its schema; an empty list means it is valid."""
    found: list[str] = []
    cases = record.get('cases', [])
    if record.get('schema') != 1 or not all(record.get(key) for key in ('tag', 'commit', 'workbook_sha256')):
        found.append('header: schema 1 with tag, commit and workbook_sha256 is required')
    ids = [case.get('id') for case in cases]
    if len(ids) != 23 or len(set(ids)) != len(ids):
        found.append(f'cases: expected 23 unique ids, found {len(ids)} with {len(set(ids))} unique')
    if Counter(case.get('log') for case in cases) != LOG_COUNTS:
        found.append(f'cases: counts by log must be {LOG_COUNTS}')
    for missing in sorted(set(FINDINGS) - {case.get('finding') for case in cases}):
        found.append(f'cases: finding {missing} has no case')
    fixed: set[str] = set()
    for case in cases:
        name = str(case.get('id'))
        if name != f'{case.get("log")}/{case.get("name")}':
            found.append(f'{name}: id must be log/name')
        if case.get('finding') is not None and case['finding'] not in FINDINGS:
            found.append(f'{name}: unknown finding {case["finding"]!r}')
        inputs = case.get('inputs', {})
        for address in inputs:
            if not re.fullmatch(r'D\d+', address) or address not in input_order.ENTRIES:
                found.append(f'{name}: input {address} is not an editable scenario cell')
        if case.get('recalculate') is not bool(inputs):
            found.append(f'{name}: recalculate must be true exactly when the case has inputs')
        engine = case.get('engine', {})
        age = engine.get('first_failure_age', '')
        if not (age is None or _number(age)) or not all(
                isinstance(engine.get(key), int) and engine[key] > 0 for key in ('years', 'values_compared')):
            found.append(f'{name}: engine needs first_failure_age, years and values_compared')
        named = {finding for check in case.get('checks', ()) for finding in check.get('findings', ())}
        if case.get('finding') is not None and case['finding'] not in named:
            found.append(f'{name}: finding {case["finding"]} is on none of its checks')
        cells = [check.get('cell', '') for check in case.get('checks', ())]
        if SUMMARY not in cells or len(set(cells)) != len(cells):
            found.append(f'{name}: checks must be unique and include {SUMMARY}')
        for check in case.get('checks', ()):
            where = f'{name}:{check.get("cell")}'
            if not re.fullmatch(r'[A-Za-z_]+![A-Z]{1,3}[1-9]\d*', str(check.get('cell'))):
                found.append(f'{where}: cell must look like Sheet!A1')
            found.extend(_check_problems(where, check))
            if check.get('status') == 'fixed':
                fixed.add(where)
    listed = set(listed)
    found.extend(f'{where}: fixed but not named in an expected-moves file' for where in sorted(fixed - listed))
    found.extend(f'{where}: named in an expected-moves file but not fixed' for where in sorted(listed - fixed))
    return found


def outcome(check: Check, actual: Value) -> tuple[str, str]:
    """Classify one observed cell as reproduced, fixed, or a failure with its reason."""
    cell, old, new = check['cell'], check['v170'], check.get('correct')
    still = _same(actual, old, OPEN_TOLERANCE)
    corrected = new is not None and _same(actual, new, FIXED_TOLERANCE if _number(new) else 0)
    if check['status'] == 'open':
        if still:
            return 'reproduced', ''
        if corrected:
            return 'moved', f'{cell} now shows the correct value {actual!r}: mark it fixed and list the move'
        return 'moved', f'{cell} moved from the v1.7.0 value {old!r} to {actual!r}'
    if still:
        return 'not_fixed', f'{cell} is marked fixed but still shows the v1.7.0 value {old!r}'
    if corrected:
        return 'fixed', ''
    return 'moved', f'{cell} shows {actual!r}, neither the v1.7.0 value {old!r} nor the correct value {new!r}'


def stated_age(line: object) -> int | None:
    """Read the first-shortfall age from a Summary line; a line that says the plan covers has none."""
    match = re.match(r'First shortfall at age (\d+)', str(line))
    return int(match.group(1)) if match else None


def judge(case: Case, cells: Mapping[str, Value], engine: Mapping[str, Any]) -> Result:
    """Compare what one case showed with its record."""
    messages: list[str] = []
    kinds: list[str] = []
    for check in case['checks']:
        kind, message = outcome(check, cells.get(check['cell']))
        kinds.append(kind)
        if message:
            messages.append(message)
    recorded = case['engine']
    summary = next(check for check in case['checks'] if check['cell'] == SUMMARY)
    age, text = engine['first_failure_age'], f'engine first shortfall age is {engine["first_failure_age"]!r}'
    # The age may move only to the age a fixed Summary line states; a move is always shown.
    if summary['status'] == 'fixed' and age != stated_age(summary['correct']):
        kinds.append('moved')
        messages.append(f'{text}, but the corrected {SUMMARY} says {stated_age(summary["correct"])!r}')
    elif age != recorded['first_failure_age']:
        text = f'{text}, recorded {recorded["first_failure_age"]!r}'
        messages.append(text if summary['status'] == 'open' else f'{text} (allowed: {SUMMARY} is fixed)')
        kinds.append('moved' if summary['status'] == 'open' else 'fixed')
    for key in ('years', 'values_compared'):
        if engine[key] != recorded[key]:
            kinds.append('moved')
            messages.append(f'engine {key} is {engine[key]}, recorded {recorded[key]}')
    if not engine['max_difference'] < RECONCILED:
        kinds.append('moved')
        messages.append(f'engine differs from the workbook by {engine["max_difference"]}')
    failed = any(kind not in ('reproduced', 'fixed') for kind in kinds)
    return Result(case['id'], 'failed' if failed else 'fixed' if 'fixed' in kinds else 'reproduced', tuple(messages))


def assert_workbook(record: Mapping[str, Any], workbook: Path = WORKBOOK) -> None:
    """Refuse to run against any workbook other than the recorded one."""
    actual = sha256(workbook.read_bytes()).hexdigest()
    if actual != record['workbook_sha256']:
        raise ValueError(f'{workbook.name} has sha256 {actual}, not the recorded {record["workbook_sha256"]}.')


def calculate(case: Case, clean: Path, work: Path) -> Path:
    """Write one case's inputs into a copy and recalculate it in its own Calc profile."""
    if SOFFICE is None:
        raise RuntimeError('LibreOffice Calc is required: install it or set SOFFICE_BIN.')
    folder = work / case['id'].replace('/', '-')
    (folder / 'clean').mkdir(parents=True)
    (folder / 'saved').mkdir()
    edited = folder / 'edited.xlsx'
    write_values(clean, edited, input_order.route_entries({'Inputs': dict(case['inputs'])}, ordered=True))
    clear_formula_results(edited, folder / 'clean' / 'model.xlsx')
    return recalculate(folder / 'clean' / 'model.xlsx', folder / 'saved', folder / 'profile', SOFFICE, 600)


def read_cells(file: Path, cells: Iterable[str]) -> dict[str, Value]:
    """Read saved cell values named as ``Sheet!A1``."""
    with Workbook(file) as book:
        return {cell: book[cell.split('!')[0]][cell.split('!')[1]].value for cell in cells}


def engine_receipt(file: Path) -> dict[str, Any]:
    """Run the Python annual model on a calculated workbook and reconcile it with the sheets."""
    model = NativeAnnualModel(load_state_runtime_scenario(file))
    plan = model.run(model.baseline_returns, audit=True)
    return {'first_failure_age': plan.first_failure_age, **reconcile(model, plan)}


def run_case(case: Case, clean: Path, work: Path, workbook: Path = WORKBOOK) -> Result:
    """Calculate and judge one case; any error is a named failure, never a pass."""
    try:
        file = calculate(case, clean, work) if case['recalculate'] else workbook
        return judge(case, read_cells(file, [check['cell'] for check in case['checks']]), engine_receipt(file))
    except Exception as error:  # noqa: BLE001 - every failure is reported against its case
        return Result(case['id'], 'failed', (f'{type(error).__name__}: {error}',))


def run(record: Mapping[str, Any], selected: Iterable[str] | None = None, *, workers: int = 1) -> list[Result]:
    """Run the selected cases (all by default); the rest, and Calc cases without Calc, are skipped."""
    assert_workbook(record)
    found = problems(record, listed_fixes())
    if found:
        raise ValueError('The case record is not valid:\n  ' + '\n  '.join(found))
    cases = record['cases']
    chosen = {case['id'] for case in cases} if selected is None else set(selected)
    if chosen - {case['id'] for case in cases}:
        raise ValueError(f'Unknown case: {sorted(chosen - {case["id"] for case in cases})}')
    with TemporaryDirectory(prefix='audit-cases-') as temporary:
        work = Path(temporary)
        clean = work / 'clean.xlsx'
        prepare_trial_copy(WORKBOOK, clean)

        def one(case: Case) -> Result:
            """Run one case, or say why it did not run."""
            if case['id'] not in chosen:
                return Result(case['id'], 'skipped', ('not selected',))
            if case['recalculate'] and SOFFICE is None:
                return Result(case['id'], 'skipped', ('LibreOffice Calc is not installed',))
            return run_case(case, clean, work)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(one, cases))


def summary(results: Iterable[Result]) -> str:
    """Count the outcomes; the four counts must cover all 23 cases."""
    counts = Counter(result.outcome for result in results)
    if sum(counts.values()) != 23 or set(counts) - set(OUTCOMES):
        raise ValueError(f'The outcomes do not cover the 23 cases: {dict(counts)}')
    return ' / '.join(f'{name} {counts[name]}' for name in OUTCOMES)


def main(arguments: list[str]) -> int:
    """Run the cases named on the command line, print each result and the totals."""
    results = run(load(), arguments or None, workers=int(os.environ.get(WORKERS, '1')))
    for result in results:
        print(f'{result.outcome} {result.case}', *result.messages, sep='\n  ', flush=True)
    print(summary(results))
    # An unselected case is counted as skipped but is not a failure; a selected one skips only for lack of Calc.
    skipped = os.environ.get(REQUIRE_CALC) == '1' and any(
        result.outcome == 'skipped' and (not arguments or result.case in arguments) for result in results)
    return 1 if skipped or any(result.outcome == 'failed' for result in results) else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
