"""The registry of annual ledger fields: one owner for every sheet, column and header.

``contracts/ledger_fields.json`` names each field of the annual sheets once. This module
loads and checks that file and writes ``tools/risk_engine/ledger.py``, the constants the
engine uses in place of column letters. ``python tools/ledger_fields.py --check`` fails when
the committed constants differ from a fresh write.

Names follow one convention. A name is ``<sheet>.<field>``: the sheet name in lower case, then
the row-4 header in lower snake case with its abbreviations spelled out (``Fed`` is
``federal``, ``a/c`` is ``account``), symbols dropped, the person first (``primary_age``,
``spouse_age``) and a ratio joined by ``to``. A name starts with a letter, so a header that
starts with a number puts the noun first (``401(k) deferrals`` is ``deferrals_401k``, ``72(t)
SEPP payment`` is ``sepp_72t_payment``). ``Yr`` is ``plan_year_number``: the count of plan
years from the opening year, not a price index. A name never changes once a release uses
it; the header and the column may.

The same file gives the VBA engine its constants (``emit_vba``) and report authors their
cell references (``ref``). ``coordinate_census`` counts the sheet and column coordinates
still written by hand, so that a test can stop new ones.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'contracts' / 'ledger_fields.json'
GENERATED = ROOT / 'tools' / 'risk_engine' / 'ledger.py'
SHEETS = ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access', 'Checks')
UNITS = ('usd_nominal', 'usd_real', 'index', 'rate', 'age', 'year', 'count', 'flag', 'text')
TYPES = ('number', 'integer', 'text')
WRITERS = ('facts', 'policy', 'funding', 'settle', 'identity')
SCHEMA = 1
HEADER_ROW, FIRST_ROW, LAST_ROW = 4, 5, 130
CENSUS = ROOT / 'tests' / 'ledger_coordinate_census.json'
CENSUS_FOLDERS = ('tools', 'tests')
CENSUS_RULE = (
    'Each count is the number of places in the file that name a ledger sheet and a column letter by hand: '
    "Sheet!Column text (with or without Trial_, quotes or $) and VBA Worksheets(\"Sheet\").Range(\"Column...\"). "
    'This is a ratchet. "files" holds the most each file may have: what it had when the census began, or less. '
    'A count may fall and its number here may be lowered; it is never raised. A file that needs more, or a file '
    'not listed, fails tests/test_risk_ledger_fields.py unless "raised" gives it a count and a reason.'
)
_NAME = re.compile(r'[a-z][a-z0-9]*(_[a-z0-9]+)*')
_COLUMN = re.compile(r'[A-Z]{1,3}')
_SHEET = f'(?:Trial_)?(?:{"|".join(SHEETS)})'
_COORDINATES = (
    re.compile(_SHEET + r"'?!\$?[A-Z]{1,3}(?![A-Za-z_(])"),
    re.compile(r'Worksheets\("' + _SHEET + r'"\)\.Range\("\$?[A-Z]{1,3}(?![A-Za-z_])'),
)


@dataclass(frozen=True, slots=True)
class Field:
    """One ledger field.

    ``name`` is ``<sheet>.<snake_case>``, unique and ASCII. ``column`` is where the field is
    in the current workbook and ``index`` its position from 1. ``v170_column`` is where it
    was in v1.7.0 and never changes, so a v1.7.0 record can always be read; it is empty for
    a field added later. ``header`` is the row-4 text. ``written_by`` names the step that
    computes the field.
    """

    name: str
    sheet: str
    column: str
    v170_column: str
    index: int
    header: str
    unit: str
    type: str
    written_by: str


def column_index(column: str) -> int:
    """Return a column letter's position from 1 (``A`` is 1, ``AA`` is 27)."""
    if not _COLUMN.fullmatch(column):
        raise ValueError(f'{column!r} is not a column letter.')
    index = 0
    for letter in column:
        index = 26 * index + ord(letter) - 64
    return index


def constant(name: str) -> str:
    """Return the Python and VBA constant for a field name (``PROJECTION_GROSS_WAGES``)."""
    return name.replace('.', '_').upper()


def load(path: Path = REGISTRY) -> tuple[Field, ...]:
    """Read the registry file and return its fields in sheet and column order.

    Raises ``ValueError`` naming every problem ``problems`` finds.
    """
    record = json.loads(path.read_text(encoding='ascii'))
    found = []
    expected = {'schema': SCHEMA, 'header_row': HEADER_ROW, 'first_row': FIRST_ROW, 'last_row': LAST_ROW}
    for key, value in expected.items():
        if record.get(key) != value:
            found.append(f'{key} is {record.get(key)!r}, not {value!r}')
    keys = {'name', 'sheet', 'column', 'v170_column', 'header', 'unit', 'type', 'written_by'}
    fields = []
    for position, entry in enumerate(record.get('fields', ()), start=1):
        if not isinstance(entry, dict) or set(entry) != keys or not all(isinstance(value, str) for value in entry.values()):
            found.append(f'field {position} must hold exactly the text keys {", ".join(sorted(keys))}')
        elif not _COLUMN.fullmatch(entry['column']):
            found.append(f'{entry["name"]}: column {entry["column"]!r} is not a column letter')
        else:
            fields.append(Field(entry['name'], entry['sheet'], entry['column'], entry['v170_column'],
                                column_index(entry['column']), entry['header'], entry['unit'], entry['type'],
                                entry['written_by']))
    found += problems(fields)
    if found:
        raise ValueError(f'{path.name}: ' + '; '.join(found))
    return tuple(sorted(fields, key=lambda field: (SHEETS.index(field.sheet), field.index)))


def problems(fields: Sequence[Field]) -> list[str]:
    """Name every way the fields break the registry's rules; an empty list passes.

    The rules: unique names of the stated form, a known sheet, unit, type and writer, one
    field a column on each sheet, and a ``v170_column`` that no two fields of a sheet share.
    A header is also unique on its sheet, because row 4 is how a saved workbook is matched.
    """
    found = []
    for field in fields:
        sheet, _, rest = field.name.partition('.')
        if not field.name.isascii() or sheet != field.sheet.lower() or not _NAME.fullmatch(rest):
            found.append(f'{field.name}: a name is the sheet in lower case, a dot, then lower snake case that starts with a letter')
        for label, value, allowed in (('sheet', field.sheet, SHEETS), ('unit', field.unit, UNITS),
                                      ('type', field.type, TYPES), ('writer', field.written_by, WRITERS)):
            if value not in allowed:
                found.append(f'{field.name}: unknown {label} {value!r}')
        if not _COLUMN.fullmatch(field.column) or column_index(field.column) != field.index:
            found.append(f'{field.name}: column {field.column!r} and index {field.index} disagree')
        if field.v170_column and not _COLUMN.fullmatch(field.v170_column):
            found.append(f'{field.name}: v1.7.0 column {field.v170_column!r} is not a column letter')
        if not field.header or not field.header.isascii():
            found.append(f'{field.name}: the header must be ASCII text')
        if (field.type == 'text') != (field.unit == 'text'):
            found.append(f'{field.name}: unit and type must both be text or neither')
    for label, keys in (
        ('name', [field.name for field in fields]),
        ('constant', [constant(field.name) for field in fields]),
        ('column', [f'{field.sheet}!{field.column}' for field in fields]),
        ('v1.7.0 column', [f'{field.sheet}!{field.v170_column}' for field in fields if field.v170_column]),
        ('header', [f'{field.sheet}: {field.header}' for field in fields]),
    ):
        found += [f'{label} {key} is used {count} times' for key, count in Counter(keys).items() if count > 1]
    return found


def emit(fields: Sequence[Field]) -> str:
    """Return the text of ``tools/risk_engine/ledger.py`` for these fields."""
    lines = [
        '"""Ledger field constants, written by ``tools/ledger_fields.py``; do not edit by hand.',
        '',
        'Change ``contracts/ledger_fields.json`` and run ``python tools/ledger_fields.py``. There is one',
        'constant a field (``PROJECTION_GROSS_WAGES`` for ``projection.gross_wages``), ``BY_NAME`` finds a',
        'field by its name and ``COLUMNS`` lists each sheet\'s fields from the left.',
        '"""',
        '',
        'from __future__ import annotations',
        '',
        'from ledger_fields import Field',
        '',
        f'HEADER_ROW, FIRST_ROW, LAST_ROW = {HEADER_ROW}, {FIRST_ROW}, {LAST_ROW}',
        '',
    ]
    for field in fields:
        values = (field.name, field.sheet, field.column, field.v170_column, field.index, field.header,
                  field.unit, field.type, field.written_by)
        lines.append(f'{constant(field.name)} = Field({", ".join(map(repr, values))})')
    lines.append('')
    lines.append('COLUMNS: dict[str, tuple[Field, ...]] = {')
    for sheet in SHEETS:
        names = [constant(field.name) for field in fields if field.sheet == sheet]
        lines.append(f'    {sheet!r}: (')
        lines += [f'        {name},' for name in names]
        lines.append('    ),')
    lines.append('}')
    lines.append('BY_NAME: dict[str, Field] = {field.name: field for fields in COLUMNS.values() for field in fields}')
    return '\n'.join(lines) + '\n'


def emit_vba(fields: Sequence[Field]) -> str:
    """Return the source of the VBA module ``LedgerFields``: each field's column number.

    A constant has the same name as in Python. The engine unit that first reads a ledger
    from VBA adds the module to the workbook; until then this text is checked by tests only.
    """
    lines = [
        'Attribute VB_Name = "LedgerFields"',
        'Option Explicit',
        '',
        "' Ledger field columns, written by tools/ledger_fields.py from contracts/ledger_fields.json.",
        "' Do not edit by hand.",
        f'Public Const LEDGER_HEADER_ROW As Long = {HEADER_ROW}',
        f'Public Const LEDGER_FIRST_ROW As Long = {FIRST_ROW}',
        f'Public Const LEDGER_LAST_ROW As Long = {LAST_ROW}',
    ]
    for sheet in SHEETS:
        lines += ['', f"' {sheet}"]
        lines += [f'Public Const {constant(field.name)} As Long = {field.index}'
                  for field in fields if field.sheet == sheet]
    return '\n'.join(lines) + '\n'


@cache
def _by_name(path: Path) -> Mapping[str, Field]:
    """Load a registry file once and index its fields by name."""
    return {field.name: field for field in load(path)}


def ref(name: str, row: int, path: Path = REGISTRY) -> str:
    """Return the absolute cell reference of a field in a row, in the form ``Sheet!$I$6``."""
    if isinstance(row, bool) or not isinstance(row, int) or not HEADER_ROW <= row <= LAST_ROW:
        raise ValueError(f'Row {row!r} is outside the ledger rows {HEADER_ROW} to {LAST_ROW}.')
    fields = _by_name(path)
    if name not in fields:
        raise KeyError(f'{name!r} is not a ledger field in {path.name}.')
    field = fields[name]
    return f'{field.sheet}!${field.column}${row}'


def header_problems(fields: Sequence[Field], rows: Mapping[str, Mapping[str, str]], *, v170: bool,
                    source: str) -> list[str]:
    """Name every difference between the registry and the header rows of one workbook.

    ``rows`` maps each sheet to its row-4 text by column letter. With ``v170`` the registry's
    ``v170_column`` is compared (fields added later are left out), otherwise its current
    ``column``. A header the registry lacks and a field the workbook lacks are both named,
    and so is a sheet of the registry that ``rows`` does not hold.
    """
    found = []
    for sheet in SHEETS:
        registered = {(field.v170_column if v170 else field.column): field
                      for field in fields if field.sheet == sheet and (field.v170_column or not v170)}
        if sheet not in rows:
            if registered:
                found.append(f'{source}: no {sheet} sheet for {len(registered)} registered fields')
            continue
        saved = rows[sheet]
        for column in sorted(set(registered) | set(saved), key=column_index):
            if column not in saved:
                found.append(f'{source}: {registered[column].name} has no header at {sheet}!{column}{HEADER_ROW}')
            elif column not in registered:
                found.append(f'{source}: {sheet}!{column}{HEADER_ROW} {saved[column]!r} is not in the registry')
            elif registered[column].header != saved[column]:
                found.append(f'{source}: {sheet}!{column}{HEADER_ROW} is {saved[column]!r}, '
                             f'not {registered[column].header!r} ({registered[column].name})')
    return found


def coordinate_census(root: Path = ROOT, *, pin: Path = CENSUS) -> dict[str, object]:
    """Count the hand-written ledger coordinates in every text file under ``tools`` and ``tests``.

    The result holds the count for each file that has any, the total, and the files that could
    not be read as text, counted by suffix. The pin file itself, hidden folders and
    ``__pycache__`` are not read.
    """
    files: dict[str, int] = {}
    unread: Counter[str] = Counter()
    for folder in CENSUS_FOLDERS:
        for path in sorted((root / folder).rglob('*')):
            parts = path.relative_to(root).parts
            if not path.is_file() or path == pin or any(part.startswith('.') or part == '__pycache__' for part in parts):
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                unread[path.suffix or path.name] += 1
                continue
            count = sum(len(pattern.findall(text)) for pattern in _COORDINATES)
            if count:
                files['/'.join(parts)] = count
    return {'total': sum(files.values()), 'files_with_coordinates': len(files),
            'not_text_by_suffix': dict(sorted(unread.items())), 'files': files}


def census_allowance(pinned: Mapping[str, Any]) -> dict[str, int]:
    """Return the most coordinates each file may hold: its pinned count plus any rise given with a reason."""
    allowed = dict(pinned['files'])
    for name, rise in pinned['raised'].items():
        allowed[name] = allowed.get(name, 0) + rise['count']
    return allowed


def census_problems(found: Mapping[str, int], pinned: Mapping[str, Any]) -> list[str]:
    """Name every way the counted files break the ratchet; an empty list passes.

    A file's count may fall. A count above the file's allowance, a file that is not listed,
    and a rise with no reason or no whole count above zero are each a problem.
    """
    problems = [f'{name}: "raised" needs a whole count above zero and a reason'
                for name, rise in pinned['raised'].items()
                if type(rise.get('count')) is not int or rise['count'] < 1 or len(str(rise.get('reason', '')).strip()) < 20]
    allowed = census_allowance(pinned)
    for name, count in found.items():
        if name not in allowed:
            problems.append(f'{name}: {count} hand-written ledger coordinates in a file the census does not list')
        elif count > allowed[name]:
            problems.append(f'{name}: {count} hand-written ledger coordinates, {allowed[name]} allowed')
    return problems


def census_report(found: Mapping[str, Any], pinned: Mapping[str, Any]) -> str:
    """Describe the count: the totals, each file below its allowance, the files not read and every problem."""
    allowed = census_allowance(pinned)
    below = {name: (found['files'].get(name, 0), most) for name, most in allowed.items()
             if found['files'].get(name, 0) < most}
    lines = [f'{found["total"]} hand-written ledger coordinates in {found["files_with_coordinates"]} files; '
             f'{sum(allowed.values())} allowed, {sum(rise["count"] for rise in pinned["raised"].values())} of them raised '
             f'with a reason in {len(pinned["raised"])} files',
             f'not read as text, by suffix: {found["not_text_by_suffix"] or "none"}']
    lines += [f'below its allowance, which may be lowered: {name} has {count} of {most}'
              for name, (count, most) in below.items()]
    return '\n'.join(lines + census_problems(found['files'], pinned))


def stale(path: Path = REGISTRY, generated: Path = GENERATED) -> bool:
    """Say whether the committed constants differ from a fresh write of the registry."""
    return not generated.is_file() or generated.read_text(encoding='ascii') != emit(load(path))


def main(arguments: Sequence[str] | None = None) -> int:
    """Write the constants, or with ``--check`` fail when the committed file is stale.

    ``--vba`` prints the VBA module and ``--names`` the field names. ``--census`` counts the
    hand-written coordinates, prints the count against its pin file and fails when a file
    breaks the ratchet. None of the three writes a file: the pin is edited by hand.
    """
    chosen = list(sys.argv[1:] if arguments is None else arguments)
    if len(chosen) > 1 or (chosen and chosen[0] not in ('--check', '--vba', '--names', '--census')):
        print('usage: ledger_fields.py [--check | --vba | --names | --census]', file=sys.stderr)
        return 2
    if chosen == ['--census']:
        found, pinned = coordinate_census(), json.loads(CENSUS.read_text())
        print(census_report(found, pinned))
        return 1 if census_problems(found['files'], pinned) else 0
    fields = load()
    if chosen == ['--vba']:
        print(emit_vba(fields), end='')
    elif chosen == ['--names']:
        print('\n'.join(f'{field.name}\t{field.sheet}!{field.column}\t{field.header}' for field in fields))
    elif chosen == ['--check']:
        if stale(REGISTRY, GENERATED):
            print(f'{GENERATED} is stale: run python tools/ledger_fields.py', file=sys.stderr)
            return 1
    else:
        GENERATED.write_text(emit(fields), encoding='ascii')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
