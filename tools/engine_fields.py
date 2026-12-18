"""The registry of engine facts: one owner for every fact's name, kind, unit and index.

``contracts/engine_facts.json`` names, in order, every field of ``YearFacts``,
``OpeningFacts`` and ``Assumptions`` in ``risk_engine.facts``, the federal policy values of a
year, the 44 computed law cells, the confirmed payroll of a year (``AnnualPay`` in
``risk_engine.annual_payroll``), the codes that stand for text, and the input blocks a
plan is loaded from: eight every plan has, then ``Payroll``, which only a plan with
confirmed payroll has. This module loads and checks that file and writes two files of
constants from it:

- ``tools/risk_engine/fact_fields.py`` for the Python side;
- ``tools/vba/engine/EngineFactFields.bas`` for the VBA engine, constants only.

``python tools/engine_fields.py --check`` fails when either committed file differs from a
fresh write.

A field has one of four kinds. All four travel as a double:

- ``number``  an amount, rate or index; a whole value is still a number;
- ``whole``   a whole number (a year, an age, a count);
- ``flag``    0 or 1;
- ``code``    a text that stands as a whole number from its code table; 0 is never a code.

A field with ``parts`` is a tuple in Python and one value a part here, named
``<field>_<part>``. A field marked ``optional`` may be ``None`` in Python: it gains a flag
``<field>_present`` before its parts, and its parts are zero when it is absent.

The constant of a value is its group's prefix and its name in upper case (``FACT_CPI``,
``OPENING_ROTH_IRA_PRIMARY``, ``POLICY_ORDINARY_FLOOR_1``, ``LAW_D6``), numbered from 1 within
the group. The facts field list of the parity harness is every group's values in registry
order, each named ``<List>!<name>`` (``Year!cpi``); a value's index in that list is its
group's base (``FACTS_BASE_YEAR``) plus its constant.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields as dataclass_fields
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'contracts' / 'engine_facts.json'
GENERATED = ROOT / 'tools' / 'risk_engine' / 'fact_fields.py'
GENERATED_VBA = ROOT / 'tools' / 'vba' / 'engine' / 'EngineFactFields.bas'
VBA_MODULE = 'EngineFactFields'
SCHEMA = 1
KINDS = ('number', 'whole', 'flag', 'code')
UNITS = ('usd_nominal', 'usd_cents', 'index', 'rate', 'share', 'age', 'year', 'years', 'count', 'flag', 'code')
GROUPS = (('year', 'Year', 'FACT'), ('policy', 'Policy', 'POLICY'), ('opening', 'Opening', 'OPENING'),
          ('assumptions', 'Assume', 'ASSUME'), ('law', 'Law', 'LAW'), ('payroll', 'Pay', 'PAY'))
BLOCKS = ('Plan', 'Law', 'Mix', 'OneOffs', 'Rules', 'Market', 'View', 'Samples')
# A block only some plans have, after the eight: the confirmed payroll, one row a confirmed year.
OPTIONAL_BLOCKS = ('Payroll',)
# The payroll block's columns for one owner; the spouse's follow the primary's under the same names.
PAYROLL_OWNERS = ('primary', 'spouse')
# The Python type a dataclass field is declared with, and the kind and part count it must have here.
DECLARED: dict[str, tuple[str, int]] = {
    'int': ('whole', 0), 'bool': ('flag', 0), 'str': ('code', 0), 'float': ('number', 0),
    'AccountReturns': ('number', 4), 'tuple[float, float]': ('number', 2), 'tuple[float, float, float]': ('number', 3),
    'tuple[float, float, float, float]': ('number', 4), 'tuple[int, int]': ('whole', 2),
}
_NAME = re.compile(r'[a-z][a-z0-9]*(_[a-z0-9]+)*')
_LAW_NAME = re.compile(r'[A-H][1-9][0-9]*')
_PART = re.compile(r'[a-z0-9]+(_[a-z0-9]+)*')


@dataclass(frozen=True, slots=True)
class Field:
    """One registry field: a dataclass field of the facts, a policy value or a law cell.

    ``parts`` is empty for a single value. ``codes`` names the code table of a ``code`` field.
    """

    name: str
    kind: str
    unit: str
    parts: tuple[str, ...] = ()
    optional: bool = False
    codes: str = ''

    def values(self) -> tuple[tuple[str, str], ...]:
        """Return the name and kind of each value this field travels as, in order."""
        if not self.parts:
            return ((self.name, self.kind),)
        present = ((f'{self.name}_present', 'flag'),) if self.optional else ()
        return (*present, *((f'{self.name}_{part}', self.kind) for part in self.parts))


@dataclass(frozen=True, slots=True)
class Group:
    """One group of fields: its registry name, its name in the field list and its constant prefix."""

    name: str
    list: str
    prefix: str
    source: str
    fields: tuple[Field, ...]

    def values(self) -> tuple[tuple[str, str], ...]:
        """Return the name and kind of every value of the group, in order."""
        return tuple(value for field in self.fields for value in field.values())


@dataclass(frozen=True, slots=True)
class Registry:
    """The whole file: code tables, the input blocks with their layouts, and the groups."""

    codes: Mapping[str, Mapping[str, int]]
    blocks: tuple[Mapping[str, Any], ...]
    groups: tuple[Group, ...]

    def group(self, name: str) -> Group:
        """Return a group by its registry name."""
        return next(group for group in self.groups if group.name == name)

    def layout(self, block: str) -> tuple[str, ...]:
        """Return the named rows or columns of one input block."""
        return tuple(next(entry for entry in self.blocks if entry['name'] == block).get('layout', ()))

    def field_list(self) -> tuple[str, ...]:
        """Return the facts field list: every value of every group as ``<List>!<name>``."""
        return tuple(f'{group.list}!{name}' for group in self.groups for name, _ in group.values())

    def kinds(self) -> dict[str, str]:
        """Return the kind of every value of the facts field list, by its name there."""
        return {f'{group.list}!{name}': kind for group in self.groups for name, kind in group.values()}

    def bases(self) -> dict[str, int]:
        """Return how many values of the field list come before each group."""
        found, before = {}, 0
        for group in self.groups:
            found[group.name] = before
            before += len(group.values())
        return found


def constant(prefix: str, name: str) -> str:
    """Return the constant of a value (``FACT_CPI``) or of a code (``CODE_PHASE_PRE_MEDICARE``)."""
    return f'{prefix}_{re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")}'.upper()


def _field(entry: Mapping[str, Any]) -> Field:
    """Build one field from its registry entry; a key the registry does not define is refused."""
    unknown = sorted(set(entry) - {'name', 'kind', 'unit', 'parts', 'optional', 'codes'})
    if unknown or not all(isinstance(entry.get(key), str) for key in ('name', 'kind', 'unit')):
        raise ValueError(f'field {entry.get("name")!r} must hold name, kind and unit as text and no key but '
                         f'parts, optional and codes (found {", ".join(unknown) or "a missing key"})')
    return Field(entry['name'], entry['kind'], entry['unit'], tuple(entry.get('parts', ())),
                 bool(entry.get('optional', False)), entry.get('codes', ''))


def load(path: Path = REGISTRY) -> Registry:
    """Read the registry file; raises ``ValueError`` naming every problem ``problems`` finds."""
    record = json.loads(path.read_text(encoding='ascii'))
    if record.get('schema') != SCHEMA:
        raise ValueError(f'{path.name}: schema is {record.get("schema")!r}, not {SCHEMA}')
    try:
        groups = tuple(Group(entry['name'], entry['list'], entry['prefix'], entry['source'],
                             tuple(_field(field) for field in entry['fields'])) for entry in record['groups'])
        registry = Registry(record['codes'], tuple(record['blocks']), groups)
    except (KeyError, TypeError) as error:
        raise ValueError(f'{path.name}: a group needs name, list, prefix, source and fields ({error!r})') from None
    found = problems(registry)
    if found:
        raise ValueError(f'{path.name}: ' + '; '.join(found))
    return registry


def _declared(owner: type) -> list[tuple[str, str, int, bool]]:
    """Return each field of a facts dataclass as name, kind, part count and whether it may be ``None``."""
    found = []
    for field in dataclass_fields(owner):
        text = str(field.type)
        optional = text.endswith(' | None')
        kind, parts = DECLARED[text.removesuffix(' | None')]
        found.append((field.name, kind, parts, optional))
    return found


def _engine_problems(registry: Registry) -> list[str]:
    """Name every difference between the registry and the facts the engine declares."""
    from risk_engine import facts

    found = []
    for name, owner in (('year', facts.YearFacts), ('opening', facts.OpeningFacts), ('assumptions', facts.Assumptions)):
        listed = [(field.name, field.kind, len(field.parts), field.optional) for field in registry.group(name).fields]
        declared = _declared(owner)
        if listed != declared:
            differing = [f'{ours[0]} is {ours[1:]}, the engine declares {theirs[0]} {theirs[1:]}'
                         for ours, theirs in zip(listed, declared) if ours != theirs]
            found.append(f'group {name} does not list the fields of {owner.__name__} in order with their kinds: '
                         f'{len(listed)} listed, {len(declared)} declared; ' + '; '.join(differing))
    cells = [f'D{row}' for start, length in facts.BRACKET_TABLES for row in range(start, start + length)]
    cells += [f'E{row}' for row in facts.SURCHARGE_ROWS]
    if [field.name for field in registry.group('law').fields] != cells:
        found.append(f'group law must list the {len(cells)} computed law cells in the order law_cells computes them')
    from risk_engine.annual_payroll import AnnualPay

    pay = [field.name for field in dataclass_fields(AnnualPay)]
    if [field.name for field in registry.group('payroll').fields] != pay:
        found.append(f'group payroll must list the {len(pay)} fields of AnnualPay in order')
    return found


def problems(registry: Registry) -> list[str]:
    """Name every way the registry breaks its rules; an empty list passes.

    The rules: the six groups and the nine blocks in their fixed order, the payroll block's
    columns of the spouse under the names of the primary's; a known kind and
    unit; a ``flag`` unit only for a flag and a ``code`` unit only for a code; a code field
    names a code table and no other field does; ``optional`` only with parts; names in lower
    snake case (a law cell by its address); codes numbered from 1 with no gap; no two
    constants alike; and the year, opening and assumptions groups equal to the engine's
    dataclasses field for field, the law group to the engine's computed cells and the payroll
    group to the fields of ``AnnualPay``.
    """
    found = []
    if [(group.name, group.list, group.prefix) for group in registry.groups] != list(GROUPS):
        return [f'the groups must be {", ".join(name for name, _, _ in GROUPS)} in that order with their list names '
                'and prefixes']
    if [block.get('name') for block in registry.blocks] != [*BLOCKS, *OPTIONAL_BLOCKS]:
        return [f'the blocks must be {", ".join((*BLOCKS, *OPTIONAL_BLOCKS))} in that order']
    first, second = (_owner_columns(registry, owner) for owner in PAYROLL_OWNERS)
    if not first or [name for name, _ in first] != [name for name, _ in second]:
        found.append('the Payroll block must give the spouse the columns of the primary, in the same order')
    for table, codes in registry.codes.items():
        if not _NAME.fullmatch(table) or sorted(codes.values()) != list(range(1, len(codes) + 1)):
            found.append(f'code table {table}: a lower snake case name and codes numbered from 1 with no gap')
        if not all(text.isascii() and text for text in codes):
            found.append(f'code table {table}: every text must be ASCII and not empty')
    for group in registry.groups:
        for field in group.fields:
            where = f'{group.name}.{field.name}'
            pattern = _LAW_NAME if group.name == 'law' else _NAME
            if not pattern.fullmatch(field.name) or not all(_PART.fullmatch(part) for part in field.parts):
                found.append(f'{where}: a name is lower snake case that starts with a letter (a law cell is its address)')
            if field.kind not in KINDS or field.unit not in UNITS:
                found.append(f'{where}: unknown kind {field.kind!r} or unit {field.unit!r}')
            if (field.kind == 'flag') != (field.unit == 'flag') or (field.kind == 'code') != (field.unit == 'code'):
                found.append(f'{where}: the units flag and code belong to the kinds flag and code, and only to them')
            if (field.kind == 'code') != (field.codes in registry.codes) or (field.codes and field.kind != 'code'):
                found.append(f'{where}: a code field names its code table, and no other field names one')
            if field.optional and not field.parts:
                found.append(f'{where}: only a field with parts may be optional')
    names = [constant(group.prefix, name) for group in registry.groups for name, _ in group.values()]
    names += [constant(f'CODE_{table}', text) for table, codes in registry.codes.items() for text in codes]
    names += list(_layout_constants(registry))
    found += [f'constant {name} is used {count} times' for name, count in Counter(names).items() if count > 1]
    return found or _engine_problems(registry)


def _owner_columns(registry: Registry, owner: str) -> list[tuple[str, int]]:
    """Return the name (without the owner) and the column of each payroll column of one owner."""
    return [(name.removeprefix(f'{owner}_'), column)
            for column, name in enumerate(registry.layout('Payroll'), start=1) if name.startswith(f'{owner}_')]


def _layout_constants(registry: Registry) -> dict[str, int]:
    """Return the constants that say where each input block holds what, by name."""
    plan, law = registry.blocks[0], registry.blocks[1]
    mix, rules, market = registry.layout('Mix'), registry.layout('Rules'), registry.layout('Market')
    found = {'PLAN_ROW_TOTAL': plan['rows'], 'LAW_ROW_TOTAL': law['rows'], 'LAW_COLUMN_TOTAL': law['columns']}
    found |= {constant('MIX_ROW', name): row for row, name in enumerate(mix[:6], start=1)}
    # The correlation rows are one an asset; the two account tables follow, four rows each.
    found |= {'MIX_ACCOUNT_TOTAL': 4, 'MIX_FIXED_ROWS': 13}
    found |= {constant('ONEOFF_COLUMN', name): column for column, name in enumerate(registry.layout('OneOffs'), start=1)}
    found |= {constant('RULE', name): row for row, name in enumerate(rules, start=1)}
    found |= {'RULE_TOTAL': len(rules)}
    found |= {constant('MARKET_ROW', name): row for row, name in enumerate(market, start=1)}
    found |= {'MARKET_FIXED_ROWS': len(market) - 1}
    # A spouse's payroll column is the primary's plus PAYROLL_OWNER_COLUMNS.
    payroll = registry.layout('Payroll')
    found |= {constant('PAYROLL_COLUMN', name): column for column, name in enumerate(payroll, start=1)
              if not name.startswith('spouse_')}
    found |= {'PAYROLL_OWNER_COLUMNS': len(_owner_columns(registry, 'spouse')), 'PAYROLL_COLUMN_TOTAL': len(payroll)}
    return found


def _spec(group: Group) -> str:
    """Return the Python literal of one group's fields."""
    rows = [f'    ({field.name!r}, {field.kind!r}, {field.unit!r}, {field.parts!r}, {field.optional!r}, {field.codes!r}),'
            for field in group.fields]
    return '\n'.join(rows)


def emit(registry: Registry) -> str:
    """Return the text of ``tools/risk_engine/fact_fields.py`` for this registry."""
    bases = registry.bases()
    lines = [
        '"""Facts field constants, written by ``tools/engine_fields.py``; do not edit by hand.',
        '',
        'Change ``contracts/engine_facts.json`` and run ``python tools/engine_fields.py``. ``SPECS`` holds',
        'each group\'s fields as (name, kind, unit, parts, optional, code table). ``VALUES`` holds the',
        'names of the values each group travels as, and a constant (``FACT_CPI``) is a value\'s place in',
        'its group from 1. ``FIELDS`` is the facts field list of the parity harness, ``KINDS`` the kind',
        'of each of its names, and ``BASES`` how many of its names come before each group.',
        '"""',
        '',
        'from __future__ import annotations',
        '',
        'Spec = tuple[str, str, str, tuple[str, ...], bool, str]',
        '',
        f'CODES: dict[str, dict[str, int]] = {{',
        *(f'    {table!r}: {dict(codes)!r},' for table, codes in registry.codes.items()),
        '}',
        f'BLOCKS: tuple[str, ...] = {BLOCKS!r}',
        f'OPTIONAL_BLOCKS: tuple[str, ...] = {OPTIONAL_BLOCKS!r}',
        *(f'{name} = {value}' for name, value in _layout_constants(registry).items()),
        *(f'{constant("LAYOUT", block)}: tuple[str, ...] = {registry.layout(block)!r}'
          for block in ('Mix', 'OneOffs', 'Rules', 'Market', 'Payroll')),
        '',
        'SPECS: dict[str, tuple[Spec, ...]] = {',
    ]
    for group in registry.groups:
        lines += [f'    {group.name!r}: (', *(f'    {row}' for row in _spec(group).splitlines()), '    ),']
    lines += ['}', 'VALUES: dict[str, tuple[str, ...]] = {']
    for group in registry.groups:
        lines.append(f'    {group.name!r}: (')
        lines += [f'        {name!r},' for name, _ in group.values()]
        lines.append('    ),')
    lines += ['}', f'LISTS: dict[str, str] = {{{", ".join(f"{g.name!r}: {g.list!r}" for g in registry.groups)}}}',
              f'BASES: dict[str, int] = {bases!r}',
              'FIELDS: tuple[str, ...] = tuple(f\'{LISTS[group]}!{name}\' for group, names in VALUES.items() '
              'for name in names)',
              'KINDS: dict[str, str] = {']
    lines += [f'    {name!r}: {kind!r},' for name, kind in registry.kinds().items()]
    lines.append('}')
    for group in registry.groups:
        lines += ['', f'# {group.list}: {group.source}']
        lines += [f'{constant(group.prefix, name)} = {index}' for index, (name, _) in enumerate(group.values(), start=1)]
        lines.append(f'{group.prefix}_TOTAL = {len(group.values())}')
    return '\n'.join(lines) + '\n'


def emit_vba(registry: Registry) -> str:
    """Return the source of the VBA module ``EngineFactFields``: constants only, no code.

    A constant has the same name and value as in Python. ``FACTS_BASE_<GROUP>`` is how many
    values of the facts field list come before a group, so the harness writes a value's
    field index as the base plus the constant.
    """
    lines = [
        f'Attribute VB_Name = "{VBA_MODULE}"',
        'Option Explicit',
        '',
        "' Facts field indexes, text codes and input block layouts. Written by tools/engine_fields.py",
        "' from contracts/engine_facts.json: do not edit by hand. This module holds constants only.",
        "'",
        "' A fact travels as a Double. A whole number, a flag (0 or 1) and a code are whole values.",
        "' Zero is never a code. A constant is a value's place in its group, from 1. Its index in the",
        "' facts field list of the parity harness is the group's FACTS_BASE constant plus its own.",
        "'",
        f"' The input blocks load in this order: {', '.join(BLOCKS)}.",
        f"' A plan with confirmed payroll has one more after them: {', '.join(OPTIONAL_BLOCKS)}.",
    ]
    for table, codes in registry.codes.items():
        lines += ['', f"' Codes: {table}"]
        lines += [f'Public Const {constant(f"CODE_{table}", text)} As Long = {code}' for text, code in codes.items()]
    lines += ['', "' Input block layouts"]
    lines += [f'Public Const {name} As Long = {value}' for name, value in _layout_constants(registry).items()]
    lines += ['', "' Where each group starts in the facts field list"]
    lines += [f'Public Const FACTS_BASE_{group.name.upper()} As Long = {registry.bases()[group.name]}'
              for group in registry.groups]
    lines.append(f'Public Const FACTS_FIELD_TOTAL As Long = {len(registry.field_list())}')
    for group in registry.groups:
        lines += ['', f"' {group.list}: {group.source}"]
        lines += [f'Public Const {constant(group.prefix, name)} As Long = {index}'
                  for index, (name, _) in enumerate(group.values(), start=1)]
        lines.append(f'Public Const {group.prefix}_TOTAL As Long = {len(group.values())}')
    return '\n'.join(lines) + '\n'


def stale(path: Path = REGISTRY, generated: Path = GENERATED, generated_vba: Path = GENERATED_VBA) -> list[str]:
    """Name each committed file that differs from a fresh write of the registry."""
    registry = load(path)
    return [str(target) for target, text in ((generated, emit(registry)), (generated_vba, emit_vba(registry)))
            if not target.is_file() or target.read_text(encoding='ascii') != text]


def main(arguments: Sequence[str] | None = None) -> int:
    """Write both files of constants, or with ``--check`` fail when a committed one is stale.

    ``--names`` prints the facts field list with each value's kind and writes nothing.
    """
    chosen = list(sys.argv[1:] if arguments is None else arguments)
    if len(chosen) > 1 or (chosen and chosen[0] not in ('--check', '--names')):
        print('usage: engine_fields.py [--check | --names]', file=sys.stderr)
        return 2
    registry = load()
    if chosen == ['--names']:
        print('\n'.join(f'{index}\t{name}\t{kind}' for index, (name, kind) in enumerate(registry.kinds().items(), 1)))
    elif chosen == ['--check']:
        found = stale()
        for target in found:
            print(f'{target} is stale: run python tools/engine_fields.py', file=sys.stderr)
        return 1 if found else 0
    else:
        GENERATED.write_text(emit(registry), encoding='ascii')
        GENERATED_VBA.write_text(emit_vba(registry), encoding='ascii')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
