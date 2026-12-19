"""Replay the 23 recorded v1.7.0 audit cases and say which observations still hold.

Each case edits a disposable copy of a workbook, recalculates it in LibreOffice Calc, reads
the recorded cells and reconciles the annual plan with the Python model. Anything that breaks
a rule below fails and is named.

The record (``tests/audit/v170_cases.json``)

- It holds 23 cases and 190 checks. Each check keeps the v1.7.0 value of one cell in ``v170``.
- ``workbook_sha256`` is the baseline: the workbook published as v1.7.0.
- ``status`` is ``open`` or ``fixed``. The fixed checks are exactly the checks that the
  files in ``tests/golden/expected_moves`` name.
- ``correct_basis`` says where the correct value comes from:

  - ``recorded`` or ``derived``: ``correct`` and ``source`` are set. No decision was needed.
  - ``decided``: an owner decision settles the value. ``correct``, ``source``, ``decision``
    and the date ``decided`` are set.
  - ``decided_rule``: an owner decision settles the rule but not the value. ``correct`` is
    null. ``decision``, ``decided`` and ``computed_by`` (what will compute the value, and in
    which plan unit) are set. ``computed_by`` names each unit as ``plan unit <id>``, and every
    id it names is one of ``PLAN_UNITS``. A unit that computes the value moves the check to
    ``decided``.
  - ``needs_decision``: ``decision`` states the open question. ``correct`` is null.
  - ``none``: no correct value is recorded.

- ``decided`` and ``computed_by`` are absent, not null, on every basis that does not use them.
- A correct value differs from ``v170`` by more than a cent. A fixed check has a correct value.
- A run validates the record before it reads or copies any workbook.

The workbook a run reads

- Baseline (a run without ``--current``): the file's hash must equal ``workbook_sha256``. A
  file with any other hash is refused. Every check must show ``v170``, whatever its status,
  and the engine's first shortfall age must be the recorded one.
- Current (a run with ``--current``): the one thing checked about the file is that its hash
  differs from ``workbook_sha256``, so the baseline itself is refused. Any other file is
  accepted. Nothing checks that it is later than v1.7.0, which version it is, or that it was
  built from this repository: whoever names the file vouches for that. An open check must
  still show ``v170``. A fixed check must show ``correct``.
- A run never guesses which workbook it has: the mode comes from the command line alone.
- A run prints which workbook it read, with its hash.

The engine leg (owner ruling of 2026-12-16, reconcile to the first sale)

- The workbook leg above is unchanged. The engine taxes brokerage income on what a sale
  leaves invested (H2); the workbook's formulas do not. So ``annual.reconcile`` compares the
  engine with the workbook under a cent only in the years before the case's first brokerage
  sale with a nonzero yield, read from the workbook's own sale column, and counts the later
  years as known H2 differences.
- ``H2_PREFIX`` pins, per case, that first sale year, the years compared and the years not
  compared. 15 cases sell with a yield; the 8 others compare every year. A run checks the
  engine's receipt against the pin, and that compared and uncompared values add up to the
  recorded ``values_compared``. ``test_audit_cases`` derives the pins from the v1.7.0 records.
- An H2 check with a correct value (its source names H2: other/large Z6, AC6, AF6 and AV6,
  edge/liquidate AC6 and AF6) stays open in the workbook, and the engine must show its correct
  value (engine-side status ``engine_fixed``).
- ``H2_ENGINE_AGE`` holds an engine first shortfall age that H2 moved, as the stage S2 section
  of ``golden/precision_moves`` names it: other/large, 36 to 37.
- The engine runs again with the rule before H2 put back (``h2_undone``) and must reconcile
  with the workbook in every year, 0 values beyond a cent: so the later years differ by H2
  alone, which is what "known H2 differences" claims (``h2_undone`` in the receipt).
- What is lost: that the engine with H2 equals the workbook after a yielding sale. What
  holds those years: the H2-undone leg above; the hex chain of the recorded households
  (the stage S1c record with the S2 movement is the S2 record, and the engine with H2 undone
  is the S1c record; the 23 cases are among the 52 recorded households); and
  ``tests/reference``, which reprices each recorded year from the engine's own inputs and
  checks that each year's closing value and basis are the next year's opening. VBA parity
  compares VBA with Python, so it does not judge Python's H2 years.

Run ``PYTHONPATH=tools:tests python tests/audit_cases.py [--current workbook.xlsm] [case id ...]``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from threading import Lock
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
# Cases run on threads; ``h2_undone.undone`` patches shared engine functions, so the engine leg
# (both runs of a receipt) holds this lock. Calc recalculation stays parallel.
ENGINE_LOCK = Lock()

FINDINGS = ('C1', 'H1', 'H2', 'H3', 'H4', 'H5', 'H7', 'M1')
LOG_COUNTS = {'age': 9, 'edge': 4, 'other': 3, 'claim': 2, 'cohort': 2, 'control': 3}
NUMBERED = ('recorded', 'derived', 'decided')  # bases that carry a correct value
DECIDED = ('decided', 'decided_rule')          # bases settled by a dated owner decision
BASES = (*NUMBERED, 'decided_rule', 'needs_decision', 'none')
PLAN_UNITS = ('H1-1', 'H1-4', 'H3-2', 'M1')    # the plan units computed_by may name; the record names each one
SUMMARY = 'Summary!B8'
OPEN_TOLERANCE = 1e-6    # an open check still shows the v1.7.0 value
FIXED_TOLERANCE = 0.005  # a fixed check shows the corrected value to the cent
DISTINCT = 0.01          # a corrected value must differ from v1.7.0 by more than this
RECONCILED = 0.01        # largest allowed gap between the workbook and the Python model
OUTCOMES = ('reproduced', 'fixed', 'failed', 'skipped')
# Per case: the first brokerage sale with a yield (from the workbook's sale column), the years
# the engine leg compares before it and the years after it, counted as known H2 differences.
H2_PREFIX: dict[str, tuple[int | None, int, int]] = {
    'age/base': (2051, 24, 36), 'age/45': (2036, 9, 51), 'age/65': (2056, 29, 31), 'age/67': (2058, 31, 29),
    'age/all': (2027, 0, 60), 'age/excess': (2027, 0, 60), 'age/rmd': (2051, 24, 36), 'age/early': (2036, 9, 51),
    'age/cpi': (2042, 15, 45), 'edge/oregon': (None, 5, 0), 'edge/pay': (2027, 0, 60), 'edge/senior': (None, 5, 0),
    'edge/liquidate': (2027, 0, 60), 'other/oregon': (None, 5, 0), 'other/large': (2027, 0, 60),
    'other/health': (2051, 24, 36), 'claim/claim45': (2036, 9, 51), 'claim/employed62': (2032, 5, 29),
    'cohort/default75': (None, 8, 0), 'cohort/cohort73': (None, 8, 0), 'control/smaller': (None, 5, 0),
    'control/nonqualified': (None, 60, 0), 'control/medicare': (None, 5, 0)}
# An engine first shortfall age that H2 moved, named in the stage S2 section of golden/precision_moves.
H2_ENGINE_AGE: dict[str, int | None] = {'other/large': 37}
# TRANSITIONAL, until unit K-5 (lead ruling of 2026-12-17): the workbook asks cents and the engine walks
# whole dollars. Each case's workbook is held to the engine under the workbook's own cent requests, and
# what the walk moves is pinned here: the values of the results shown that differ from that run by more
# than RECONCILED, the years that hold one, and the largest difference to the cent. 15 cases move, 8 do not.
WALK_MOVES: dict[str, tuple[int, int, float]] = {
    'age/base': (335, 36, 1.38), 'age/45': (27, 3, 0.43), 'age/65': (341, 31, 1.97), 'age/67': (326, 29, 1.04),
    'age/all': (0, 0, 0.0), 'age/excess': (751, 36, 1.6), 'age/rmd': (310, 36, 1.18), 'age/early': (1139, 51, 1.91),
    'age/cpi': (646, 45, 9.3), 'edge/oregon': (168, 5, 748.73), 'edge/pay': (1313, 60, 2.65),
    'edge/senior': (0, 0, 0.0), 'edge/liquidate': (0, 0, 0.0), 'other/oregon': (85, 5, 2609.47),
    'other/large': (0, 0, 0.0), 'other/health': (202, 36, 2.07), 'claim/claim45': (1058, 51, 3.89),
    'claim/employed62': (376, 29, 2.18), 'cohort/default75': (0, 0, 0.0), 'cohort/cohort73': (0, 0, 0.0),
    'control/smaller': (39, 5, 0.74), 'control/nonqualified': (0, 0, 0.0), 'control/medicare': (0, 0, 0.0)}
# The first shortfall age of the results shown (the walk) where it differs from the age under the workbook's
# cent requests, named in the stage S4 section of golden/precision_moves: 2 cases; the other 21 are equal.
WALK_ENGINE_AGE: dict[str, int | None] = {'edge/oregon': None, 'other/oregon': 67}

Value = float | int | str | None
Case = Mapping[str, Any]
Check = Mapping[str, Any]


@dataclass(frozen=True)
class Result:
    """What one case showed: its outcome, every message that explains it, and the years its engine leg compared.

    ``engine_years`` is printed with the outcome; it is not part of what makes two results equal.
    """

    case: str
    outcome: str
    messages: tuple[str, ...] = ()
    engine_years: str = field(default='', compare=False)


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


def _is_date(value: object) -> bool:
    """Say whether a value is a calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def named_units(text: object) -> list[str]:
    """List the plan unit ids a text names, each written as ``plan unit <id>``."""
    return re.findall(r'[Pp]lan unit ([\w-]+)', str(text))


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
    if basis in NUMBERED:
        if new is None or not check.get('source'):
            found.append(f'{where}: a {basis} value needs a number and a source')
        elif _number(new) != _number(old) or _same(old, new, DISTINCT):
            found.append(f'{where}: the correct value must differ from v1.7.0 by more than {DISTINCT}')
    else:
        if new is not None:
            found.append(f'{where}: correct must be null when the basis is {basis}')
        if status == 'fixed':
            found.append(f'{where}: a fixed check needs a recorded, derived or decided correct value')
    if (basis == 'needs_decision' or basis in DECIDED) != bool(check.get('decision')):
        found.append(f'{where}: decision text belongs to needs_decision, decided and decided_rule checks, '
                     'and only to them')
    if _is_date(check.get('decided')) is not (basis in DECIDED) or (basis not in DECIDED and 'decided' in check):
        found.append(f'{where}: decided must be a date (YYYY-MM-DD) on decided and decided_rule checks, '
                     'and only on them')
    rule = basis == 'decided_rule'
    if rule != bool(check.get('computed_by')) or (not rule and 'computed_by' in check):
        found.append(f'{where}: computed_by belongs to decided_rule checks, and only to them')
    elif rule and (not named_units(check['computed_by']) or set(named_units(check['computed_by'])) - set(PLAN_UNITS)):
        found.append(f'{where}: computed_by must name a plan unit, each as "plan unit <id>" '
                     f'with an id from {", ".join(PLAN_UNITS)}')
    return found


def problems(record: Mapping[str, Any], listed: Iterable[str]) -> list[str]:
    """Name every way the record breaks its schema; an empty list means it is valid."""
    found: list[str] = []
    cases = record.get('cases', [])
    if record.get('schema') != 2 or not all(record.get(key) for key in ('tag', 'commit', 'workbook_sha256')):
        found.append('header: schema 2 with tag, commit and workbook_sha256 is required')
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


def outcome(check: Check, actual: Value, *, baseline: bool = False) -> tuple[str, str]:
    """Classify one observed cell as reproduced, fixed, or a failure with its reason.

    On the baseline workbook every check is judged as open: it must show the v1.7.0 value.
    """
    cell, old, new = check['cell'], check['v170'], check.get('correct')
    still = _same(actual, old, OPEN_TOLERANCE)
    corrected = new is not None and _same(actual, new, FIXED_TOLERANCE if _number(new) else 0)
    if baseline or check['status'] == 'open':
        if still:
            return 'reproduced', ''
        if corrected and not baseline:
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


def engine_checks(case: Case) -> list[Check]:
    """Return a case's H2 checks with a correct value: the engine must show it while the workbook check stays open."""
    return [check for check in case['checks'] if check.get('correct_basis') in NUMBERED
            and 'H2' in str(check.get('source'))]


def undone_years(engine: Mapping[str, Any]) -> str:
    """Say what the engine with H2 undone showed against the workbook, when the receipt has it."""
    undone = engine.get('h2_undone')
    if undone is None:
        return ''
    return f'; with H2 undone {undone["values_differing"]} of {undone["values"]} values differ by more than {RECONCILED}'


def walk_moves(engine: Mapping[str, Any]) -> str:
    """Say what the whole-dollar walk moves against the run the workbook is held to, when the receipt has it."""
    if 'known_walk_values' not in engine:
        return ''
    return (f'; held to the engine under the workbook\'s cent requests; whole-dollar requests move '
            f'{engine["known_walk_values_differing"]} of {engine["known_walk_values"]} values by more than {RECONCILED}')


def compared_years(engine: Mapping[str, Any]) -> str:
    """Say which years the engine leg compared and which it counted as known H2 differences."""
    first = engine.get('first_yielding_sale_year')
    if first is None:
        return f'engine compared all {engine["years"]} years: no brokerage sale with a yield{walk_moves(engine)}'
    if engine['years_reconciled'] == 0:
        return (f'engine compared no year: its first plan year, {first}, sells from the brokerage account with a yield; '
                f'all {engine["known_h2_years"]} years ({engine["known_h2_values"]} values) are known H2 differences, '
                f'not compared{undone_years(engine)}{walk_moves(engine)}')
    return (f'engine compared {engine["years_reconciled"]} years before the first brokerage sale with a yield in {first}; '
            f'{engine["known_h2_years"]} years ({engine["known_h2_values"]} values) from it are known H2 differences, '
            f'not compared{undone_years(engine)}{walk_moves(engine)}')


def judge(case: Case, cells: Mapping[str, Value], engine: Mapping[str, Any], *, baseline: bool = False) -> Result:
    """Compare what one case showed with its record; on the baseline nothing counts as fixed."""
    messages: list[str] = []
    kinds: list[str] = []
    for check in case['checks']:
        kind, message = outcome(check, cells.get(check['cell']), baseline=baseline)
        kinds.append(kind)
        if message:
            messages.append(message)
    recorded = {**case['engine'], 'first_failure_age': H2_ENGINE_AGE.get(case['id'], case['engine']['first_failure_age'])}
    summary = next(check for check in case['checks'] if check['cell'] == SUMMARY)
    if baseline:
        summary = {**summary, 'status': 'open'}
    age, text = engine['first_failure_age'], f'engine first shortfall age is {engine["first_failure_age"]!r}'
    # The age may move only to the age a fixed Summary line states; a move is always shown.
    if summary['status'] == 'fixed' and age != stated_age(summary['correct']):
        kinds.append('moved')
        messages.append(f'{text}, but the corrected {SUMMARY} says {stated_age(summary["correct"])!r}')
    elif age != recorded['first_failure_age']:
        text = f'{text}, recorded {recorded["first_failure_age"]!r}'
        messages.append(text if summary['status'] == 'open' else f'{text} (allowed: {SUMMARY} is fixed)')
        kinds.append('moved' if summary['status'] == 'open' else 'fixed')
    # The age above is the engine's under the workbook's own cent requests, which the workbook's Summary
    # is held to. The results shown come from the whole-dollar walk: its age and what it moves are pinned.
    walk_age, pinned_age = engine['walk_first_failure_age'], WALK_ENGINE_AGE.get(case['id'], age)
    if walk_age != pinned_age:
        kinds.append('moved')
        messages.append(f'engine first shortfall age with whole-dollar requests is {walk_age!r}, pinned {pinned_age!r}')
    moves = (engine['known_walk_values_differing'], engine['known_walk_years_differing'],
             round(engine['known_walk_max_difference'], 2))
    if moves != WALK_MOVES[case['id']]:
        kinds.append('moved')
        messages.append(f'whole-dollar requests move (values, years, largest) {moves}, pinned {WALK_MOVES[case["id"]]}')
    if engine['request_rule_ended_year'] is not None:
        kinds.append('moved')
        messages.append(f'the workbook\'s request rule ended in {engine["request_rule_ended_year"]}: '
                        f'{engine["request_rule_ended_reason"]}')
    if engine['years'] != recorded['years']:
        kinds.append('moved')
        messages.append(f'engine years is {engine["years"]}, recorded {recorded["years"]}')
    if engine['values_compared'] + engine['known_h2_values'] + engine['unmeasured_values'] != recorded['values_compared']:
        kinds.append('moved')
        messages.append(f'engine values_compared is {engine["values_compared"]} with {engine["known_h2_values"]} known '
                        f'H2 differences, recorded {recorded["values_compared"]}')
    found = (engine['first_yielding_sale_year'], engine['years_reconciled'], engine['known_h2_years'])
    if found != H2_PREFIX[case['id']]:
        kinds.append('moved')
        messages.append(f'engine first yielding sale, compared and uncompared years are {found}, '
                        f'pinned {H2_PREFIX[case["id"]]}')
    for check in engine_checks(case):
        shown = engine.get('cells', {}).get(check['cell'])
        if not _same(shown, check['correct'], FIXED_TOLERANCE):
            kinds.append('moved')
            messages.append(f'engine shows {shown!r} at {check["cell"]}, not the correct value {check["correct"]!r} (H2)')
    if not engine['max_difference'] < RECONCILED:
        kinds.append('moved')
        messages.append(f'engine differs from the workbook by {engine["max_difference"]}')
    undone = engine['h2_undone']
    if undone['values'] != recorded['values_compared'] or undone['values_differing'] or not undone['max_difference'] < RECONCILED:
        kinds.append('moved')
        messages.append(f'with H2 undone the engine differs from the workbook in {undone["values_differing"]} of '
                        f'{undone["values"]} values (recorded {recorded["values_compared"]}), the largest by '
                        f'{undone["max_difference"]}: the later years do not differ by H2 alone')
    failed = any(kind not in ('reproduced', 'fixed') for kind in kinds)
    return Result(case['id'], 'failed' if failed else 'fixed' if 'fixed' in kinds else 'reproduced', tuple(messages),
                  compared_years(engine))


def identify(record: Mapping[str, Any], workbook: Path = WORKBOOK, *, current: bool = False) -> tuple[str, str]:
    """Say whether a workbook is the baseline or a named current one, with its hash.

    Without ``current`` any file but the baseline is refused. With it only the baseline is refused.
    """
    actual, recorded = sha256(workbook.read_bytes()).hexdigest(), record['workbook_sha256']
    if current and actual == recorded:
        raise ValueError(f'{workbook.name} is the {record["tag"]} baseline (sha256 {actual}): '
                         'run it without --current.')
    if not current and actual != recorded:
        raise ValueError(f'{workbook.name} has sha256 {actual}, not the recorded {record["tag"]} baseline {recorded}. '
                         'Name a later workbook with --current.')
    return ('current' if current else 'baseline'), actual


def describe(record: Mapping[str, Any], workbook: Path = WORKBOOK, *, current: bool = False) -> str:
    """Write the line that says which workbook a run reads."""
    kind, actual = identify(record, workbook, current=current)
    if kind == 'baseline':
        return f'workbook: baseline {record["tag"]}, {workbook.name}, sha256 {actual}'
    return (f'workbook: current, {workbook.name}, sha256 {actual} '
            f'(baseline {record["tag"]} is sha256 {record["workbook_sha256"]})')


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


def priced_before_or1(file: Path) -> bool:
    """Say whether a workbook prices Oregon as v1.7.0 did: its tax table has no indexing guard row.

    Unit OR-1 moved Oregon to the Department of Revenue's 2026 figures and added the guard row
    to the tax table. The tracked v1.7.0 workbook is rebuilt only at release, so until then it
    holds the Legislative Revenue Office amounts, and the engine that replays it must too.
    """
    import state_tax_table  # here, not at the top: it is a tools module only the engine legs need

    row = state_tax_table.row_numbers()[state_tax_table.GUARD]
    with Workbook(file) as book:
        return book[state_tax_table.SHEET][f'A{row}'].value != state_tax_table.GUARD


@contextmanager
def workbook_oregon_amounts(file: Path) -> Iterator[None]:
    """Run the engine on the Oregon amounts the workbook holds: v1.7.0's (``or1_undone``) when it predates OR-1."""
    if not priced_before_or1(file):
        yield
        return
    import or1_undone  # here, not at the top, like h2_undone below

    with or1_undone.undone():
        yield


def engine_receipt(file: Path, cells: Iterable[str] = ()) -> dict[str, Any]:
    """Run the Python annual model on a calculated workbook, reconcile it with the sheets and read the named engine cells.

    Each named cell (``Sheet!ColumnRow``) is the engine's audited amount of the plan year saved
    in that row, from the run shown (the whole-dollar walk). ``first_failure_age`` is the age
    under the workbook's own cent requests, which the workbook's Summary is held to;
    ``walk_first_failure_age`` is the shown run's. A workbook that predates unit OR-1 (the
    tracked v1.7.0 workbook, until the release rebuild) is replayed on its own Oregon amounts
    (``workbook_oregon_amounts``). All runs hold ``ENGINE_LOCK``: the
    H2-undone and cent runs patch shared engine functions, so no other case may run the engine
    while they do.
    """
    with ENGINE_LOCK, workbook_oregon_amounts(file):
        return _engine_receipt(file, cells)


def _engine_receipt(file: Path, cells: Iterable[str]) -> dict[str, Any]:
    """Compute ``engine_receipt``; the caller holds ``ENGINE_LOCK``."""
    model = NativeAnnualModel(load_state_runtime_scenario(file))
    plan = model.run(model.baseline_returns, audit=True)
    rows = {source.row: position for position, source in enumerate(model.scenario.years)}
    shown: dict[str, Value] = {}
    for cell in cells:
        sheet, address = cell.split('!')
        found = re.fullmatch(r'([A-Z]+)(\d+)', address)
        if found is None:
            raise ValueError(f'{cell} is not a cell of a plan year.')
        shown[cell] = plan.years[rows[int(found.group(2))]].audit[sheet][found.group(1)]
    import h2_undone  # here, not at the top: h2_undone imports python_baseline, which imports this module

    with h2_undone.undone():
        undone = reconcile(model, model.run(model.baseline_returns, audit=True))
    import funding_s3  # here for the same reason

    # The workbook's Summary age is held to the engine under the workbook's own cent requests and the
    # released shortfall rule (the walk undone); the walk's own age is reported beside it.
    with funding_s3.undone():
        cents = model.run(model.baseline_returns, audit=True)
    return {'first_failure_age': cents.first_failure_age, 'walk_first_failure_age': plan.first_failure_age,
            **reconcile(model, plan), 'cells': shown,
            'h2_undone': {'values': undone['values_compared'] + undone['known_h2_values'],
                          'values_differing': undone['known_h2_values_differing'],
                          'max_difference': max(undone['max_difference'], undone['known_h2_max_difference'])}}


def run_case(case: Case, clean: Path, work: Path, workbook: Path = WORKBOOK, *, baseline: bool = False) -> Result:
    """Calculate and judge one case; any error is a named failure, never a pass."""
    try:
        file = calculate(case, clean, work) if case['recalculate'] else workbook
        cells = read_cells(file, [check['cell'] for check in case['checks']])
        return judge(case, cells, engine_receipt(file, [check['cell'] for check in engine_checks(case)]),
                     baseline=baseline)
    except Exception as error:  # noqa: BLE001 - every failure is reported against its case
        return Result(case['id'], 'failed', (f'{type(error).__name__}: {error}',))


def require_valid(record: Mapping[str, Any]) -> None:
    """Raise with every problem in the record, before any workbook is read."""
    found = problems(record, listed_fixes())
    if found:
        raise ValueError('The case record is not valid:\n  ' + '\n  '.join(found))


def run(record: Mapping[str, Any], selected: Iterable[str] | None = None, *, workers: int = 1,
        workbook: Path = WORKBOOK, current: bool = False) -> list[Result]:
    """Run the selected cases (all by default); the rest, and Calc cases without Calc, are skipped.

    The workbook is the baseline unless ``current`` names it as a later one. The record is
    validated first: an invalid record is refused before any workbook is read or copied.
    """
    require_valid(record)
    baseline = identify(record, workbook, current=current)[0] == 'baseline'
    cases = record['cases']
    chosen = {case['id'] for case in cases} if selected is None else set(selected)
    if chosen - {case['id'] for case in cases}:
        raise ValueError(f'Unknown case: {sorted(chosen - {case["id"] for case in cases})}')
    with TemporaryDirectory(prefix='audit-cases-') as temporary:
        work = Path(temporary)
        clean = work / 'clean.xlsx'
        prepare_trial_copy(workbook, clean)

        def one(case: Case) -> Result:
            """Run one case, or say why it did not run."""
            if case['id'] not in chosen:
                return Result(case['id'], 'skipped', ('not selected',))
            if case['recalculate'] and SOFFICE is None:
                return Result(case['id'], 'skipped', ('LibreOffice Calc is not installed',))
            return run_case(case, clean, work, workbook, baseline=baseline)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(one, cases))


def summary(results: Iterable[Result]) -> str:
    """Count the outcomes; the four counts must cover all 23 cases."""
    counts = Counter(result.outcome for result in results)
    if sum(counts.values()) != 23 or set(counts) - set(OUTCOMES):
        raise ValueError(f'The outcomes do not cover the 23 cases: {dict(counts)}')
    return ' / '.join(f'{name} {counts[name]}' for name in OUTCOMES)


def main(arguments: list[str]) -> int:
    """Run the cases named on the command line; print the workbook read, each result and the totals."""
    parser = ArgumentParser(description='Replay the recorded v1.7.0 audit cases.')
    parser.add_argument('cases', nargs='*', metavar='case', help='case ids to run (default: all 23)')
    parser.add_argument('--current', type=Path, metavar='WORKBOOK',
                        help='a workbook later than v1.7.0: fixed checks must show their correct value')
    options = parser.parse_args(arguments)
    arguments, record = options.cases, load()
    require_valid(record)
    chosen = {'workbook': options.current or WORKBOOK, 'current': options.current is not None}
    print(describe(record, **chosen), flush=True)
    results = run(record, arguments or None, workers=int(os.environ.get(WORKERS, '1')), **chosen)
    for result in results:
        print(f'{result.outcome} {result.case}', *result.messages, *([result.engine_years] if result.engine_years else []),
              sep='\n  ', flush=True)
    print(summary(results))
    # An unselected case is counted as skipped but is not a failure; a selected one skips only for lack of Calc.
    skipped = os.environ.get(REQUIRE_CALC) == '1' and any(
        result.outcome == 'skipped' and (not arguments or result.case in arguments) for result in results)
    return 1 if skipped or any(result.outcome == 'failed' for result in results) else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
