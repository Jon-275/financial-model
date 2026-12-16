"""Count what the brokerage income fix (H2) moves between two engines' ledgers.

The fix taxes interest and dividends only on what a year keeps invested. So nothing may
move in a household before its first year with both a brokerage sale and a yield, and from
that year the taxed income falls. ``compare`` takes the two engines' results for the same
households and returns, for each household, what stayed, what moved and in which direction.

Each side is a mapping from household name to ``{'ledger': ..., 'funding': ...}`` in the
stored form of ``python_baseline.computed``: every number a hex float, so two values are
equal only when every bit is. Nothing here has a tolerance. ``commit_results`` runs the
engine of one commit (``BASE_COMMIT``, the engine without the fix), read from git with its
workbook, in its own process, so ``compare(commit_results(), <this engine>)`` measures the fix.

Words used:
- first sale year: the first year whose brokerage draw (the ledger's taxable withdrawal) is
  above zero while the account pays interest or dividends (the ledger's taxable account
  interest or qualified dividends of the engine without the fix, which hold the income of a
  year with no sale). ``None`` when there is none.
- contrary year: a year whose tax (the ledger's current-year tax) is higher with the fix, or
  a first shortfall that comes at an earlier age. The fix lowers taxed income in the year of a sale,
  so each contrary year is named with what can be said of its cause.
- cause: the amounts of the year that rose with the fix and are taxed (traditional draw, Roth
  conversion, brokerage interest and dividends, realized gain, taxable Social Security) and a
  premium credit that fell, each named; and whether the year opens from the same state. A
  year where none of these moved that way is 'not identified', even when its opening state
  differs: a different opening state alone explains nothing.
- last year of an account: the last year that opens with a balance in it, for the brokerage
  and the traditional account; it tells a larger account from one kept longer.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from ledger_fields import Field
from risk_engine import ledger as fields

Entry = Mapping[str, Any]

# The engine without the fix: full-precision facts, before the brokerage transaction (H2-1).
BASE_COMMIT = '9a51a12b'
ROOT = Path(__file__).resolve().parent.parent
_DUMP = (
    'import json, sys\n'
    'import python_baseline as baseline, python_baseline_model\n'
    'out = {}\n'
    'for household in baseline.households():\n'
    '    ledger, funding = baseline.computed(python_baseline_model.model(baseline.read(household.name)))\n'
    '    out[household.name] = {"ledger": ledger, "funding": funding}\n'
    'json.dump(out, sys.stdout, sort_keys=True)\n'
)


def audited(field: Field) -> str:
    """Return the name a ledger field has in ``year_fields``."""
    return f'ledger.{field.sheet}.{field.column}'


TAX, SALE = audited(fields.PROJECTION_CURRENT_YEAR_TAX), audited(fields.PROJECTION_TAXABLE_WITHDRAWAL)
INTEREST, DIVIDENDS = audited(fields.PROJECTION_TAXABLE_ACCOUNT_INTEREST), audited(fields.PROJECTION_QUALIFIED_DIVIDENDS)
CREDIT, MAGI = audited(fields.CASH_FLOW_ACA_PREMIUM_CREDIT), audited(fields.PROJECTION_ACA_MAGI)
# Taxed amounts of a year, each named as a cause when it is larger with the fix.
TAXED = (
    ('larger traditional draw', (audited(fields.PROJECTION_TRADITIONAL_WITHDRAWAL),)),
    ('larger Roth conversion', (audited(fields.PROJECTION_ROTH_CONVERSION),)),
    ('more brokerage interest and dividends', (INTEREST, DIVIDENDS)),
    ('larger realized gain', (audited(fields.PROJECTION_REALIZED_GAIN_OR_LOSS),)),
    ('more taxable Social Security', (audited(fields.PROJECTION_TAXABLE_SOCIAL_SECURITY),)),
)
# What a year opens with: when any differs, the year no longer prices the same household state.
OPENING = tuple(audited(field) for field in (
    fields.CASH_FLOW_TAXABLE_AVAILABLE, fields.CASH_FLOW_TRADITIONAL_AVAILABLE, fields.CASH_FLOW_ROTH_AVAILABLE,
    fields.CASH_FLOW_OPENING_TAX_PAYABLE, fields.CASH_FLOW_OPENING_UNPAID_SPENDING))


@dataclass(frozen=True)
class Contrary:
    """One year whose tax rose with the fix, or the plan's first shortfall coming earlier."""

    year: int
    kind: str
    before: float
    after: float
    cause: str


@dataclass(frozen=True)
class Movement:
    """What moved in one household between the two engines."""

    household: str
    years: int
    first_sale_year: int | None
    years_unchanged: int
    first_moved_year: int | None
    moved_before_first_sale: tuple[tuple[int, str], ...]
    fields_moved: Mapping[str, int]
    fields_added: tuple[str, ...]
    fields_removed: tuple[str, ...]
    tax_before: float
    tax_after: float
    shortfall_age_before: int | None
    shortfall_age_after: int | None
    contrary: tuple[Contrary, ...]
    last_brokerage_year: tuple[int | None, int | None] = (None, None)
    last_traditional_year: tuple[int | None, int | None] = (None, None)
    tax_changes: tuple[float, ...] = ()

    @property
    def tax_direction(self) -> str:
        """Say whether the plan's total nominal tax is lower, higher or the same with the fix."""
        return _direction(self.tax_before, self.tax_after, ('lower', 'higher', 'same'))

    @property
    def shortfall_direction(self) -> str:
        """Say how the age of the first shortfall moved: none, same, later, cured, earlier or new."""
        before, after = self.shortfall_age_before, self.shortfall_age_after
        if before is None:
            return 'none' if after is None else 'new'
        if after is None:
            return 'cured'
        return _direction(before, after, ('earlier', 'later', 'same'))


@dataclass(frozen=True)
class Report:
    """Every household's movement and the totals a record or a pull request quotes."""

    households: tuple[Movement, ...] = field(default_factory=tuple)

    def totals(self) -> dict[str, Any]:
        """Count households and years by what happened to them; every figure is a count of named things."""
        moved = [item for item in self.households if item.first_moved_year is not None]
        return {
            'households': len(self.households),
            'households_with_a_sale_and_a_yield': sum(item.first_sale_year is not None for item in self.households),
            'households_moved': len(moved),
            'years': sum(item.years for item in self.households),
            'years_unchanged': sum(item.years_unchanged for item in self.households),
            'years_moved': sum(item.years - item.years_unchanged for item in self.households),
            'moved_before_first_sale': sum(len(item.moved_before_first_sale) for item in self.households),
            'tax': dict(sorted(Counter(item.tax_direction for item in self.households).items())),
            'shortfall_age': dict(sorted(Counter(item.shortfall_direction for item in self.households).items())),
            'contrary_tax_years': sum(1 for item in self.households for found in item.contrary if found.kind == 'tax'),
            'contrary_tax_years_by_cause': dict(sorted(Counter(
                found.cause for item in self.households for found in item.contrary if found.kind == 'tax').items())),
            'households_with_a_contrary_year': sorted(item.household for item in self.households if item.contrary),
            'fields_moved': dict(sorted(sum((Counter(item.fields_moved) for item in self.households), Counter()).items())),
            'fields_added': sorted({name for item in self.households for name in item.fields_added}),
            'fields_removed': sorted({name for item in self.households for name in item.fields_removed}),
        }


def _direction(before: float, after: float, names: tuple[str, str, str]) -> str:
    """Name a change: the first name when the value fell, the second when it rose, the third when it stayed."""
    return names[0] if after < before else names[1] if after > before else names[2]


def _flat(value: Any, name: str, into: dict[str, Any]) -> None:
    """Spread a stored structure into dotted names; a list keeps its positions."""
    if isinstance(value, Mapping):
        for key in value:
            _flat(value[key], f'{name}.{key}', into)
    elif isinstance(value, list):
        for position, item in enumerate(value):
            _flat(item, f'{name}[{position}]', into)
    else:
        into[name] = value


def year_fields(entry: Entry, position: int) -> dict[str, Any]:
    """Return every stored value of one plan year by name: ``ledger.<field>``, ``ledger.<sheet>.<column>``, ``funding.<field>``."""
    found: dict[str, Any] = {}
    row = entry['ledger']['years'][position]
    for key, value in row.items():
        _flat(value, 'ledger' if key == 'audit' else f'ledger.{key}', found)
    _flat(entry['funding'][position], 'funding', found)
    return found


def amount(value: Any) -> float:
    """Return a stored number; an absent or empty value counts as zero."""
    if isinstance(value, str) and value.lstrip('-').startswith('0x'):
        return float.fromhex(value)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def first_sale_position(without_fix: Entry) -> int | None:
    """Return the position of the first year with a brokerage sale and a yield, read from the engine without the fix."""
    for position in range(len(without_fix['ledger']['years'])):
        fields = year_fields(without_fix, position)
        if amount(fields.get(SALE)) > 0 and (amount(fields.get(INTEREST)) != 0 or amount(fields.get(DIVIDENDS)) != 0):
            return position
    return None


def _cause(before: Mapping[str, Any], after: Mapping[str, Any]) -> str:
    """Name the taxed amounts that rose, and a premium credit that fell, in a year whose tax rose with the fix."""
    drivers = [name for name, parts in TAXED
               if sum(amount(after.get(part)) for part in parts) > sum(amount(before.get(part)) for part in parts)]
    if amount(after.get(CREDIT)) < amount(before.get(CREDIT)):
        drivers.append('lower premium credit')
    opening = ('another opening state' if any(before.get(name) != after.get(name) for name in OPENING)
               else 'same opening state')
    if not drivers:
        return f'not identified: {opening}, no taxed amount larger and no premium credit lower'
    return f'{" and ".join(drivers)} ({opening})'


def last_year(entry: Entry, name: str) -> int | None:
    """Return the last plan year that opens with a balance in the account ``name``, or ``None``."""
    found = None
    for position, row in enumerate(entry['ledger']['years']):
        if amount(year_fields(entry, position).get(name)) > 0:
            found = row['year']
    return found


def movement(household: str, before: Entry, after: Entry) -> Movement:
    """Compare one household's two results year by year and field by field."""
    count = len(before['ledger']['years'])
    if count != len(after['ledger']['years']) or count != len(before['funding']) or count != len(after['funding']):
        raise ValueError(f'{household}: the two engines do not hold the same plan years.')
    first = first_sale_position(before)
    moved: Counter[str] = Counter()
    added: set[str] = set()
    removed: set[str] = set()
    early: list[tuple[int, str]] = []
    contrary: list[Contrary] = []
    unchanged, first_moved, tax_before, tax_after = 0, None, 0.0, 0.0
    changes: list[float] = []
    for position in range(count):
        old, new = year_fields(before, position), year_fields(after, position)
        year = before['ledger']['years'][position]['year']
        added |= new.keys() - old.keys()
        removed |= old.keys() - new.keys()
        differing = sorted(name for name in old.keys() & new.keys() if old[name] != new[name])
        moved.update(differing)
        if not differing:
            unchanged += 1
        elif first_moved is None:
            first_moved = year
        if first is None or position < first:
            early += [(year, name) for name in differing]
        old_tax, new_tax = amount(old.get(TAX)), amount(new.get(TAX))
        tax_before += old_tax
        tax_after += new_tax
        changes.append(new_tax - old_tax)
        if new_tax > old_tax:
            contrary.append(Contrary(year, 'tax', old_tax, new_tax, _cause(old, new)))
    ages = before['ledger']['first_failure_age'], after['ledger']['first_failure_age']
    if ages[1] is not None and (ages[0] is None or ages[1] < ages[0]):
        position = next(index for index, row in enumerate(after['ledger']['years']) if row['age'] == ages[1])
        contrary.append(Contrary(after['ledger']['years'][position]['year'], 'shortfall age',
                                 float('nan') if ages[0] is None else float(ages[0]), float(ages[1]),
                                 _cause(year_fields(before, position), year_fields(after, position))))
    return Movement(
        household, count, None if first is None else before['ledger']['years'][first]['year'], unchanged, first_moved,
        tuple(early), dict(sorted(moved.items())), tuple(sorted(added)), tuple(sorted(removed)),
        tax_before, tax_after, ages[0], ages[1], tuple(contrary),
        (last_year(before, OPENING[0]), last_year(after, OPENING[0])),
        (last_year(before, OPENING[1]), last_year(after, OPENING[1])), tuple(changes))


def compare(before: Mapping[str, Entry], after: Mapping[str, Entry], households: Sequence[str] | None = None) -> Report:
    """Compare two engines' results for the same households; ``before`` is the engine without the fix."""
    names = list(before) if households is None else list(households)
    if set(names) - before.keys() or set(names) - after.keys() or (households is None and before.keys() != after.keys()):
        raise ValueError('The two engines must hold the same households.')
    return Report(tuple(movement(name, before[name], after[name]) for name in names))


def engine_results(tree: Path) -> dict[str, Entry]:
    """Run every recorded household on the engine in ``tree`` (its ``tools`` and ``tests``) in a fresh process.

    The result is the stored form of ``python_baseline.computed`` for each household. A fresh
    process keeps the two engines' modules apart.
    """
    path = f'{tree / "tools"}:{tree / "tests"}'
    done = subprocess.run([sys.executable, '-W', 'ignore', '-c', _DUMP], capture_output=True, text=True, check=True,
                          cwd=tree, env={'PYTHONPATH': path, 'PATH': '/usr/bin:/bin'})
    found: dict[str, Entry] = json.loads(done.stdout)
    return found


def commit_results(commit: str = BASE_COMMIT) -> dict[str, Entry]:
    """Run every recorded household on the engine of one commit of this repository, read from git with its workbook."""
    archive = subprocess.run(['git', 'archive', '--format=tar', commit, 'tools', 'tests', 'workbook'], cwd=ROOT,
                             capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(fileobj=BytesIO(archive)) as tar:
            tar.extractall(folder, filter='data')
        return engine_results(Path(folder))
