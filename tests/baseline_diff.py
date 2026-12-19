"""Name every figure that moved from the v1.7.0 baseline, by case, path, calendar year and field.

The baseline is the twelve stored state cases plus the shipped Texas example's market record.
A later change lists the moves it means to make in ``tests/golden/expected_moves/<slug>.json``;
``check`` fails on a move that is not listed and on a listed move that did not happen.
"""

from __future__ import annotations

import json
import math
import re
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from operator import eq
from pathlib import Path

import ledger_fields
import shared_state_baseline as baseline
from native_bootstrap import planned_openings
from risk_engine.annual import SHORTFALL
from risk_engine.facts import assumptions, plan_facts
from risk_engine.market import path_specs, run_path
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.plan_inputs import load_plan_inputs


ROOT = baseline.ROOT
CONFIRMATION = baseline.BASELINE / 'confirmation.json'
TEXAS_FILE = ROOT / 'tests' / 'golden' / 'texas_example_v170.json'
EXPECTED = ROOT / 'tests' / 'golden' / 'expected_moves'
TEXAS = 'texas-example'
HEADER_ROW = 4
YEAR_HEADERS = ('Calendar year', 'Year')
SHORTFALL_HEADER = 'Essential funding shortfall'
REQUIRED = ('unit', 'base', 'reviewer', 'reason', 'moves', 'counts', 'audit_checks')

Value = baseline.Value
Key = tuple[str, str, int | None, str]
Snapshot = Mapping[str, Mapping[str, object]]


@dataclass(frozen=True)
class Move:
    """One figure that differs: ``kind`` is ``changed``, ``added`` or ``removed``."""

    case: str
    path: str
    year: int | None
    field: str
    kind: str
    old: Value | None
    new: Value | None

    @property
    def key(self) -> Key:
        """Return the case, path, calendar year and field that identify the figure."""
        return self.case, self.path, self.year, self.field


def _split(address: str) -> tuple[str, int]:
    """Split a cell address into its column letters and row number."""
    letters, row = re.fullmatch(r'([A-Z]+)(\d+)', address).groups()
    return letters, int(row)


def _year_rows(sheet: str, cells: Mapping[str, Value]) -> dict[int, int]:
    """Map each annual row to the calendar year in its year column."""
    columns = {_split(address)[0] for address, value in cells.items()
               if _split(address)[1] == HEADER_ROW and value in YEAR_HEADERS}
    rows: dict[int, int] = {}
    for address, value in cells.items():
        letters, row = _split(address)
        number = baseline._number(value)
        if letters in columns and row > HEADER_ROW and number is not None and math.isfinite(number) and number == int(number):
            rows[row] = int(number)
    if len(columns) > 1 or len(set(rows.values())) != len(rows):
        raise ValueError(f'{sheet}: the year column must be single and must not repeat a year: {sorted(rows.values())}')
    return rows


def _texas_figures(record: Mapping[str, object]) -> dict[Key, Value]:
    """Key the Texas record: plan figures on ``base``, each failing trial on its policy path."""
    names = ('seed', 'pairs', 'real_end', 'fixed_successes', 'flexible_successes', 'outcomes_sha256')
    figures: dict[Key, Value] = {
        (TEXAS, 'base', None, name): record[name] if isinstance(record[name], str) else float(record[name]).hex()
        for name in names}
    for policy in ('fixed', 'flexible'):
        for trial in record[f'{policy}_failed']:
            figures[(TEXAS, f'{policy}:{trial}', None, 'failed')] = 1.0.hex()
    return figures


def figures(snapshot: Snapshot) -> dict[Key, Value]:
    """Key every stored value; a cell outside the year rows keeps its full address and has no year."""
    found: dict[Key, Value] = {}
    for case, record in snapshot.items():
        if case == TEXAS:
            found.update(_texas_figures(record))
            continue
        for sheet, cells in record.items():
            years = _year_rows(sheet, cells)
            for address, value in cells.items():
                letters, row = _split(address)
                name = letters if row in years else address
                found[(case, 'base', years.get(row), f'{sheet}!{name}')] = value
    return found


def unsound(value: Value | None) -> bool:
    """Say whether a stored value is spreadsheet error text or a non-finite number."""
    return isinstance(value, str) and (
        value.startswith(('#', 'Err:')) or value.lstrip('+-').lower() in ('nan', 'inf', 'infinity'))


def _same(old: Value | None, new: Value | None) -> bool:
    """Compare two values with the baseline's own tolerance; an unsound value equals nothing."""
    if old is None or new is None or unsound(old) or unsound(new):
        return old is None and new is None
    numbers = baseline._number(old), baseline._number(new)
    return old == new or (None not in numbers and baseline._close(*numbers))


def moves(before: Snapshot, after: Snapshot) -> list[Move]:
    """List every figure that was added, removed or changed beyond the tolerance."""
    if before.keys() != after.keys():
        raise ValueError(f'The case sets differ: {sorted(before.keys() ^ after.keys())} appear on one side only.')
    old, new = figures(before), figures(after)
    found: list[Move] = []
    for key in sorted(old.keys() | new.keys(), key=lambda key: (key[0], key[1], key[2] or 0, key[3])):
        first, second = old.get(key), new.get(key)
        if not _same(first, second):
            kind = 'added' if first is None else 'removed' if second is None else 'changed'
            found.append(Move(*key, kind, first, second))
    return found


def load() -> dict[str, Mapping[str, object]]:
    """Load the twelve state cases and the Texas record, refusing error and non-finite values."""
    stored: dict[str, Mapping[str, object]] = {case.name: baseline.read(case) for case in baseline.CASES}
    stored[TEXAS] = json.loads(TEXAS_FILE.read_text())
    bad = sorted(key[:2] + (key[3],) for key, value in figures(stored).items() if unsound(value))
    if bad:
        raise ValueError(f'{len(bad)} error or non-finite values in the baseline, the first at {bad[0]}.')
    return stored


def coverage(sheets: Mapping[str, Mapping[str, Value]]) -> tuple[int, int, int]:
    """Return the first year, last year and number of years a case holds, the same on every sheet."""
    years = {sheet: sorted(_year_rows(sheet, cells).values()) for sheet, cells in sheets.items()}
    (covered,) = {tuple(found) for found in years.values()}
    return covered[0], covered[-1], len(covered)


def first_shortfall(sheets: Mapping[str, Mapping[str, Value]]) -> int | None:
    """Return the first calendar year whose essential funding shortfall is a cent or more."""
    cells = sheets['Projection']
    years = _year_rows('Projection', cells)
    column = next(_split(address)[0] for address, value in cells.items()
                  if _split(address)[1] == HEADER_ROW and value == SHORTFALL_HEADER)
    short = [year for row, year in years.items()
             if (baseline._number(cells.get(f'{column}{row}', '')) or 0) >= SHORTFALL]
    return min(short, default=None)


def report(found: Iterable[Move], before: Snapshot, after: Snapshot) -> str:
    """Describe the moves case by case: counts by year, first changed year, shortfalls and success counts."""
    found, lines = list(found), []
    for case in sorted(before):
        mine = [move for move in found if move.case == case]
        by_year = Counter(move.year for move in mine)
        first = min((year for year in by_year if year is not None), default='none')
        lines.append(f'{case}: {len(mine)} moved fields, first changed year {first}')
        if case == TEXAS:
            for policy in ('fixed', 'flexible'):
                old, new = (set(record[case][f'{policy}_failed']) for record in (before, after))
                lines.append(f'  {policy}: {before[case][f"{policy}_successes"]} -> {after[case][f"{policy}_successes"]}'
                             f' of {after[case]["pairs"]}; newly failing {sorted(new - old)},'
                             f' newly passing {sorted(old - new)}')
        else:
            shortfalls = (first_shortfall(record[case]) or 'none' for record in (before, after))
            lines.append('  first shortfall {} -> {}'.format(*shortfalls))
        lines += [f'  {"no year" if year is None else year}: {count}'
                  for year, count in sorted(by_year.items(), key=lambda item: item[0] or 0)]
    return '\n'.join(lines)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build a JSON object, refusing a name that appears twice."""
    names = Counter(name for name, _ in pairs)
    if max(names.values(), default=1) > 1:
        raise ValueError(f'Repeated names in one JSON object: {sorted(name for name in names if names[name] > 1)}')
    return dict(pairs)


def load_expected(folder: Path = EXPECTED) -> dict[str, dict[str, object]]:
    """Read every expected-moves file in the folder, keyed by file name."""
    return {path.name: json.loads(path.read_text(), object_pairs_hook=_unique) for path in sorted(folder.glob('*.json'))}


def field_key(case: str, field: str) -> str:
    """Return the comparison's key for a listed field: a registered ledger name becomes ``Sheet!Column``.

    The baseline is v1.7.0, so a name resolves to the field's v1.7.0 column. ``Sheet!Column``
    text, a full address outside the year rows and the Texas record's names are kept as written.
    Raises ``ValueError`` for a name that is not a ledger field of v1.7.0.
    """
    if case == TEXAS or '!' in field:
        return field
    names = field_names()
    if field not in names:
        raise ValueError(f'{field!r} is not a ledger field of v1.7.0 (contracts/ledger_fields.json).')
    return names[field]


@cache
def field_names() -> dict[str, str]:
    """Map each v1.7.0 ledger field's name to its ``Sheet!Column``, reading the registry once per process."""
    return {field.name: f'{field.sheet}!{field.v170_column}' for field in ledger_fields.load() if field.v170_column}


def _in_scope(case: str, texas: bool | None) -> bool:
    """Say whether a case belongs to the comparison: the Texas example only, the state cases only, or all."""
    return texas is None or (case == TEXAS) is texas


def _order(files: Mapping[str, Mapping[str, object]]) -> list[str]:
    """Order the files so that each comes after the file it ``follows``; a missing or circular link is left last."""
    def depth(name: str, seen: frozenset[str] = frozenset()) -> int:
        """Count the files before this one in its chain."""
        before = files[name].get('follows')
        if not isinstance(before, str) or before not in files or before in seen:
            return 0
        return 1 + depth(before, seen | {name})
    return sorted(files, key=lambda name: (depth(name), name))


def check(found: Iterable[Move], files: Mapping[str, Mapping[str, object]], *, texas: bool | None = None) -> list[str]:
    """Return every way the observed moves and the listed moves disagree; an empty list passes.

    ``texas=True`` considers only the Texas example's moves and entries and ``texas=False`` only
    the others, so the two comparisons between them check each listed entry exactly once.
    A listed Texas value must equal the move's by hex; a state value is compared within the
    baseline's tolerance, as Calc captures are.

    A later unit that moves a figure an earlier unit's file lists names that file in
    ``follows`` and lists the same key again: its ``old`` must be the earlier file's ``new``.
    The first file's ``old`` must be the baseline and the last file's ``new`` the run, so each
    unit's file keeps its own values. A key listed twice in any other way fails.
    """
    observed = {move.key: move for move in found if _in_scope(move.case, texas)}
    problems: list[str] = []
    owner: dict[Key, str] = {}
    chains: dict[Key, list[tuple[str, Value | None, Value | None]]] = {}
    for name in _order(files):
        record = files[name]
        absent = [field for field in REQUIRED if record.get(field) in (None, '')]
        if absent:
            problems.append(f'{name}: needs {", ".join(absent)}.')
            continue
        follows = record.get('follows')
        if follows is not None and follows not in files:
            problems.append(f'{name}: follows {follows!r}, which is not a file here.')
        matched, outside, listed = 0, 0, Counter()
        for entry in record['moves']:
            if not _in_scope(entry['case'], texas):
                outside += 1
                continue
            years = entry['years']
            if not years or any(type(year) is not int and year is not None for year in years):
                problems.append(f'{name}: years must be an explicit list of whole years (null for a cell outside the year rows).')
                continue
            if not len(entry.get('old', ())) == len(entry.get('new', ())) == len(years):
                problems.append(f'{name}: {entry["field"]} needs one old and one new value for each year.')
                continue
            try:
                field = field_key(entry['case'], entry['field'])
            except ValueError as error:
                problems.append(f'{name}: {error}')
                continue
            for year, old, new in zip(years, entry['old'], entry['new']):
                key = (entry['case'], entry['path'], year, field)
                # The Texas record is the Python route's exact doubles: its listed values match by hex.
                same = eq if key[0] == TEXAS else _same
                if key in owner:
                    if follows != owner[key] or chains[key][-1][0] == name:
                        problems.append(f'{name}: {key} is listed twice (first in {owner[key]}).')
                        continue
                    if not same(old, chains[key][-1][2]):
                        problems.append(f'{name}: {key} old value {old!r} is not the new value '
                                        f'{chains[key][-1][2]!r} of {owner[key]}.')
                owner[key] = name
                chains.setdefault(key, []).append((name, old, new))
                listed[key[0]] += 1
                if key not in observed:
                    problems.append(f'{name}: {key} is listed but did not happen.')
                    continue
                matched += 1
        counts = {case: count for case, count in record['counts'].items() if _in_scope(case, texas)}
        if dict(listed) != counts:
            problems.append(f'{name}: counts {counts} do not match the listed moves {dict(listed)}.')
        if not matched and not outside and not (record['audit_checks'] and not record['moves']):
            problems.append(f'{name}: matches no observed move.')
    for key, chain in chains.items():
        move = observed.get(key)
        if move is None:
            continue
        same = eq if key[0] == TEXAS else _same
        (first, old, _), (last, _, new) = chain[0], chain[-1]
        if not same(old, move.old):
            problems.append(f'{first}: {key} old value {old!r} is not the baseline {move.old!r}.')
        if not same(new, move.new):
            problems.append(f'{last}: {key} new value {new!r} is not the run {move.new!r}.')
    problems += [f'{key} moved ({observed[key].old!r} -> {observed[key].new!r}) but no file lists it.'
                 for key in observed.keys() - owner.keys()]
    return problems


def _problems(stored: Snapshot, fresh: Snapshot, files: Mapping[str, Mapping[str, object]] | None,
              texas: bool) -> list[str]:
    """Check a fresh run against the stored figures and the move files; add the count and the report on failure."""
    found = moves(stored, fresh)
    problems = check(found, load_expected() if files is None else files, texas=texas)
    return problems and [*problems[:20], f'{len(problems)} problems in all.\n{report(found, stored, fresh)}']


def unlisted(stored: Snapshot, fresh: Snapshot, files: Mapping[str, Mapping[str, object]] | None = None) -> list[str]:
    """Name each figure that moved in these cases without a listed move showing its new value.

    For a test that recalculates only some cases. It does not report a listed move that did not
    happen: ``state_problems``, which sees all twelve cases, does.
    """
    chosen = load_expected() if files is None else files
    problems: list[str] = []
    listed: dict[Key, Value | None] = {}
    # A chain of units keeps the last file's value: files are read so that each follows its earlier unit.
    for name in _order(chosen):
        for entry in chosen[name].get('moves', ()):
            try:
                field = field_key(entry['case'], entry['field'])
            except ValueError as error:
                problems.append(f'{name}: {error}')
                continue
            for year, new in zip(entry['years'], entry['new']):
                listed[(entry['case'], entry['path'], year, field)] = new
    return problems + [f'{move.key} moved ({move.old!r} -> {move.new!r}) but no file lists it with that new value.'
                       for move in moves(stored, fresh) if move.key not in listed or not _same(listed[move.key], move.new)]


def state_problems(captured: Snapshot, files: Mapping[str, Mapping[str, object]] | None = None) -> list[str]:
    """Compare a fresh capture of the twelve state cases with the stored ones, apart from listed moves."""
    return _problems({case.name: baseline.read(case) for case in baseline.CASES}, captured, files, False)


def texas_problems(record: Mapping[str, object], files: Mapping[str, Mapping[str, object]] | None = None) -> list[str]:
    """Compare a fresh Texas example record with the stored one, apart from listed moves."""
    return _problems({TEXAS: json.loads(TEXAS_FILE.read_text())}, {TEXAS: record}, files, True)


def texas_record() -> dict[str, object]:
    """Price the shipped Example plan and its paired market paths in Python, the way the release run does.

    The outcomes digest covers each trial's first failure age and real ending balance to the cent,
    so a last-digit difference between machines' math libraries does not read as a move.
    """
    workbook = ROOT / 'workbook' / 'retirement-model.xlsm'
    inputs = load_plan_inputs(workbook)
    pairs, seed = inputs.risk.pairs, inputs.risk.seed
    if inputs.risk.vary_inflation:
        raise ValueError('The recorded example holds inflation fixed.')
    plan = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
    base = plan.run(plan.baseline_returns)
    # The guardrail's planned balances are those of the plan priced at its entered rate, as in the release run.
    planned = planned_openings(inputs, plan)
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=pairs))
    failed: dict[str, list[int]] = {'fixed': [], 'flexible': []}
    digest = sha256()
    for trial in range(1, pairs + 1):
        for policy, spec in (('fixed', specs[trial - 1]), ('flexible', specs[pairs + trial - 1])):
            path = run_path(inputs, spec, planned)
            digest.update(f'{policy}:{trial}:{path.first_failure_age}:{path.ending_balance_real:.2f}\n'.encode())
            if path.first_failure_age is not None:
                failed[policy].append(trial)
    return {
        'schema': 1, 'case': TEXAS, 'tag': 'v1.7.0', 'workbook_sha256': sha256(workbook.read_bytes()).hexdigest(),
        'seed': int(seed), 'pairs': int(pairs), 'real_end': base.ending_balance_real.hex(),
        'real_end_dollars': repr(base.ending_balance_real),
        'fixed_successes': int(pairs) - len(failed['fixed']), 'fixed_failed': failed['fixed'],
        'flexible_successes': int(pairs) - len(failed['flexible']), 'flexible_failed': failed['flexible'],
        'outcomes_sha256': digest.hexdigest(),
    }


def main() -> None:
    """Print each stored case's year coverage, or write the Texas record once with ``--write-texas``."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write-texas', action='store_true', help='record the Texas example; never overwrites')
    if parser.parse_args().write_texas:
        with TEXAS_FILE.open('x') as stream:
            stream.write(json.dumps(texas_record(), indent=1) + '\n')
        return
    for case in baseline.CASES:
        print(case.name, *coverage(baseline.read(case)))


if __name__ == '__main__':
    main()
