"""Exact transport and fixture text files for the engine parity harness.

A number travels as four integers, ``sign high low exponent`` (parity rule 6 of
``docs/decisions/engine-architecture.md``): the value is
``(-1)^sign * (high * 2^26 + low) * 2^exponent``. Neither side prints or parses decimal
text. This module fixes one text per double, so text equality is bit equality:

- zero is ``0 0 0 0`` and negative zero is ``1 0 0 0``;
- a normal number has ``2^52 <= high * 2^26 + low < 2^53``;
- a subnormal number has exponent -1074 and a smaller mantissa;
- infinity and NaN have no text: the encoder refuses them (port rule 12: the engine
  never produces infinity), and ``refused`` counts them for a caller that must report.

Fixture files are written in the job that reads them and are never committed: every
writer here refuses a folder inside the repository.

Invariants (each has a test in ``tests/test_engine_fixture.py``):

1. ``decode(encode(x))`` has the bits of ``x`` for every finite double.
2. ``encode(decode(t)) == t`` for every text the decoder accepts; any other text is refused.
3. A fixture folder is never inside the repository.
4. A manifest names its field list by digest; a reader with another list refuses it.

The facts fixture (mode ``facts``) is one folder a household under the fixture folder:

- ``inputs.txt``          the eight input blocks, in load order: ``Plan``, ``Law``, ``Mix``,
                          ``OneOffs``, ``Rules``, ``Market``, ``View``, ``Samples``; a household
                          with confirmed payroll has a ninth, ``Payroll``, one row a confirmed year;
- ``identity.txt``        what only Python needs to give the same ``PlanInputs`` back: the
                          input digest and the state policy. The VBA engine never reads it;
- ``expected_facts.txt``  every value the VBA facts must equal, as ledger lines
                          ``path 0 year field`` and the number: path 0 is the entered
                          inflation rate and path 1 the rates in ``Samples``; the year is the
                          calendar year, or 0 for a value of the whole plan. A confirmed
                          year also has its payroll values (the group ``payroll``).

``households.txt`` lists the folders in order and ``manifest.txt`` holds the counts. The
folder ``refusals`` holds the inputs both engines must refuse (``export_refusals``): the
input files, ``cases.txt`` and the answer Python gives for each case, ``expected.txt``.
Invariants of the facts fixture (each has a test in ``tests/test_engine_facts_export.py``):

5. The blocks give the same ``PlanInputs`` back, and the facts computed from the reloaded
   blocks equal the facts computed from the inputs bit for bit.
6. A number is a double in a block: a whole number entered as ``62`` comes back as ``62.0``.
7. An absent ``Inputs`` row and a row that holds ``None`` are both a blank cell. Only the
   four entry rows of the dated Medicare return history may hold ``None``, and the rule
   ``dated_history`` says whether those rows exist: that is the one thing the facts read
   from the presence of a blank row.
8. Every fact is exported under one name with one kind, and the export can be read back
   into the same facts: text as a code, a flag as 0 or 1, a tuple as one value a part.

Invariants of confirmed payroll (each has a test in ``tests/test_engine_payroll_facts.py``):

9. The ``Payroll`` block holds everything ``AnnualPay.from_quote`` reads of a receipt, and
   nothing else decides a payroll value: receipts read back from the block alone give the
   same ``AnnualPay`` for every confirmed year.
10. Payroll values exist under a confirmed year only, 14 a year and path; a household
    without the block has the files it had before the block existed, byte for byte.
11. A money cell of the block is whole cents below 10^15 (15 digits), so every sum of cents
    is exact in a double and ``cents / 100`` is one correctly rounded division in both engines.
"""

from __future__ import annotations

import math
import re
import struct
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote

from parity_fields import FACT_FIELDS, FIELDS, RESULT_FIELDS, SHEETS, fields_digest
from risk_engine import fact_fields
from risk_engine.money_cap import EXPENSE_TOTAL_CAP, MONEY_CAP

if TYPE_CHECKING:
    from payroll_policy import PayrollReturnQuote
    from risk_engine.annual_payroll import AnnualPay
    from risk_engine.facts import PlanFacts, YearFacts
    from risk_engine.plan_inputs import PlanInputs
    from risk_engine.tax import TaxTables

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
HIGH_LIMIT = 1 << 27
LOW_LIMIT = 1 << 26
NORMAL = 1 << 52
MIN_EXPONENT = -1074
MAX_EXPONENT = 971
MODES = ('codec', 'transform', 'loader', 'facts', 'base', 'audit', 'paths', 'full')

Key = tuple[int, int, int, int]            # trial, policy, year, 1-based field index
CellValue = float | int | str | bool | None


class TransportError(ValueError):
    """A value or a text that the exact transport does not carry."""


def bits(value: float) -> int:
    """The 64 bits of a double as an unsigned integer."""
    return struct.unpack('<Q', struct.pack('<d', value))[0]


def encode(value: float) -> str:
    """One finite double as ``sign high low exponent``; infinity and NaN are refused."""
    value = float(value)
    if not math.isfinite(value):
        raise TransportError(f'The exact transport does not carry {value!r}.')
    raw = bits(value)
    sign, biased, fraction = raw >> 63, (raw >> 52) & 0x7FF, raw & (NORMAL - 1)
    if biased == 0:
        mantissa, exponent = fraction, MIN_EXPONENT if fraction else 0
    else:
        mantissa, exponent = fraction | NORMAL, biased - 1075
    return f'{sign} {mantissa >> 26} {mantissa & (LOW_LIMIT - 1)} {exponent}'


def decode(tokens: Sequence[str]) -> float:
    """The double for four integer tokens; any text ``encode`` does not write is refused."""
    if len(tokens) != 4:
        raise TransportError(f'A number is four integers, not {len(tokens)} tokens.')
    try:
        sign, high, low, exponent = (_whole(token) for token in tokens)
    except ValueError:
        raise TransportError(f'Not four plain integers: {" ".join(tokens)!r}.') from None
    mantissa = high * LOW_LIMIT + low
    if sign not in (0, 1) or not 0 <= high < HIGH_LIMIT or not 0 <= low < LOW_LIMIT:
        raise TransportError(f'Out of range: {" ".join(tokens)!r}.')
    if mantissa == 0:
        allowed = exponent == 0
    elif mantissa < NORMAL:
        allowed = exponent == MIN_EXPONENT
    else:
        allowed = MIN_EXPONENT <= exponent <= MAX_EXPONENT
    if not allowed:
        raise TransportError(f'Not the one text of a double: {" ".join(tokens)!r}.')
    return math.ldexp(-mantissa if sign else mantissa, exponent) if mantissa else (-0.0 if sign else 0.0)


def _whole(token: str) -> int:
    """A plain decimal integer: ASCII digits with an optional minus sign, no other form."""
    digits = token[1:] if token.startswith('-') else token
    if not (digits.isascii() and digits.isdigit()) or (len(digits) > 1 and digits[0] == '0') or token == '-0':
        raise ValueError(token)
    return int(token)


def refused(values: Iterable[float]) -> dict[str, int]:
    """Count the values the transport refuses, by kind: ``inf``, ``-inf`` and ``nan``."""
    counts = {'inf': 0, '-inf': 0, 'nan': 0}
    for value in values:
        if math.isnan(value):
            counts['nan'] += 1
        elif math.isinf(value):
            counts['inf' if value > 0 else '-inf'] += 1
    return counts


def encode_cell(value: CellValue) -> str:
    """One cell as a token: ``n s h l e``, ``t <percent-encoded ASCII>``, ``b`` or ``l 0|1``."""
    if value is None:
        return 'b'
    if isinstance(value, bool):
        return f'l {int(value)}'
    if isinstance(value, str):
        return f't {quote(value, safe="")}'
    return f'n {encode(value)}'


def decode_cell(token: str) -> CellValue:
    """The cell for one token written by ``encode_cell``."""
    kind, _, rest = token.partition(' ')
    if kind == 'b' and not rest:
        return None
    if kind == 'l' and rest in ('0', '1'):
        return rest == '1'
    if kind == 't' and rest.isascii():  # A space, like any other unquoted character, fails the check below.
        try:
            text = unquote(rest, errors='strict')
        except UnicodeDecodeError:
            raise TransportError(f'Not a cell token: {token!r}.') from None
        if quote(text, safe='') == rest:
            return text
    if kind == 'n':
        return decode(rest.split(' '))
    raise TransportError(f'Not a cell token: {token!r}.')


@dataclass(frozen=True)
class Manifest:
    """What a fixture folder holds: the mode to run, the field list by digest, and counts."""

    mode: str
    fields_digest: str
    counts: Mapping[str, int] = field(default_factory=dict)
    schema: int = SCHEMA

    def text(self) -> str:
        """The manifest file: one ``key value`` line each, counts in name order."""
        rows = [f'schema {self.schema}', f'mode {self.mode}', f'fields_digest {self.fields_digest}',
                *(f'count_{name} {count}' for name, count in sorted(self.counts.items()))]
        return ''.join(f'{row}\n' for row in rows)


def in_repository(out: Path) -> bool:
    """True when the folder is the repository or inside it, however its path is spelled.

    The folder itself and each folder above it that exists is compared with the
    repository as a file, not as text. So a symbolic link, or another casing of the path
    on a file system that ignores case, is still the repository.
    """
    out = out.resolve()
    return any(candidate.exists() and candidate.samefile(ROOT) for candidate in (out, *out.parents))


def fixture_folder(out: Path) -> Path:
    """Create and return a fixture folder; a folder inside the repository is refused."""
    out = out.resolve()
    if in_repository(out):
        raise ValueError(f'Fixture files are written in the job and never committed: {out} is in the repository.')
    out.mkdir(parents=True, exist_ok=True)
    return out


def write_manifest(out: Path, manifest: Manifest) -> None:
    """Write ``manifest.txt`` for a known mode."""
    if manifest.mode not in MODES:
        raise ValueError(f'Unknown parity mode {manifest.mode!r}.')
    (fixture_folder(out) / 'manifest.txt').write_text(manifest.text(), encoding='ascii')


def read_manifest(folder: Path, fields: Sequence[str]) -> Manifest:
    """Read ``manifest.txt``; a schema or a field digest that is not this code's is refused."""
    rows = dict(row.split(' ', 1) for row in (folder / 'manifest.txt').read_text(encoding='ascii').splitlines())
    counts = {key[len('count_'):]: int(value) for key, value in rows.items() if key.startswith('count_')}
    manifest = Manifest(rows['mode'], rows['fields_digest'], counts, int(rows['schema']))
    if manifest.schema != SCHEMA:
        raise ValueError(f'Fixture schema {manifest.schema}, expected {SCHEMA}.')
    if manifest.fields_digest != fields_digest(fields):
        raise ValueError('The fixture was written for another field list: its digest does not match.')
    return manifest


def write_values(path: Path, values: Sequence[float]) -> None:
    """Write a list of numbers: a ``count`` line, then one number per line."""
    fixture_folder(path.parent)
    path.write_text(f'count {len(values)}\n' + ''.join(f'{encode(value)}\n' for value in values), encoding='ascii')


def read_values(path: Path) -> list[float]:
    """Read a file written by ``write_values``; a wrong count is refused."""
    head, *rows = path.read_text(encoding='ascii').splitlines()
    values = [decode(row.split(' ')) for row in rows]
    if head != f'count {len(values)}':
        raise TransportError(f'{path.name}: {head!r} does not match its {len(values)} numbers.')
    return values


def ledger_line(key: Key, value: float) -> str:
    """One ledger value: ``trial policy year field`` then the number."""
    return f'{key[0]} {key[1]} {key[2]} {key[3]} {encode(value)}\n'


def write_ledger(path: Path, rows: Mapping[Key, float]) -> None:
    """Write ledger values in the order given."""
    fixture_folder(path.parent)
    path.write_text(''.join(ledger_line(key, value) for key, value in rows.items()), encoding='ascii')


def read_ledger(path: Path, fields: Sequence[str]) -> tuple[dict[Key, float], list[Key]]:
    """Read ledger values and the keys written more than once (the first value is kept)."""
    rows: dict[Key, float] = {}
    repeated: list[Key] = []
    for number, row in enumerate(path.read_text(encoding='ascii').splitlines(), start=1):
        tokens = row.split(' ')
        try:
            trial, policy, year, index = (_whole(token) for token in tokens[:4])
            value = decode(tokens[4:])
        except ValueError as error:
            raise TransportError(f'{path.name} line {number}: {error}') from None
        if not 1 <= index <= len(fields):
            raise TransportError(f'{path.name} line {number}: field {index} is not in the list of {len(fields)}.')
        key = (trial, policy, year, index)
        if key in rows:
            repeated.append(key)
        else:
            rows[key] = value
    return rows, repeated


def write_blocks(path: Path, blocks: Mapping[str, Sequence[Sequence[CellValue]]]) -> None:
    """Write named cell blocks: ``block <name> <rows> <cols>``, then one cell token per line."""
    fixture_folder(path.parent)
    lines: list[str] = []
    for name, rows in blocks.items():
        width = len(rows[0]) if rows else 0
        if not name.isascii() or ' ' in name or any(len(row) != width for row in rows):
            raise ValueError(f'Block {name!r} needs an ASCII name without spaces and rows of equal length.')
        lines.append(f'block {name} {len(rows)} {width}')
        lines.extend(encode_cell(cell) for row in rows for cell in row)
    path.write_text(''.join(f'{line}\n' for line in lines), encoding='ascii')


def read_blocks(path: Path) -> dict[str, list[list[CellValue]]]:
    """Read a file written by ``write_blocks``."""
    lines = path.read_text(encoding='ascii').splitlines()
    blocks: dict[str, list[list[CellValue]]] = {}
    at = 0
    while at < len(lines):
        word, name, rows, width = lines[at].split(' ')
        if word != 'block' or name in blocks:
            raise TransportError(f'{path.name} line {at + 1}: not a new block header.')
        size = int(rows) * int(width)
        cells = [decode_cell(token) for token in lines[at + 1:at + 1 + size]]
        if len(cells) != size:
            raise TransportError(f'{path.name}: block {name} is cut short.')
        blocks[name] = [cells[row * int(width):(row + 1) * int(width)] for row in range(int(rows))]
        at += 1 + size
    return blocks


def workbook_block(workbook: Path, sheet: str, first: str, last: str) -> list[list[CellValue]]:
    """The saved cells of one rectangle, as the reader's ``Range.Value2`` block would hold them."""
    from xlsx_read import Workbook, address_parts

    top, left = address_parts(first)
    bottom, right = address_parts(last)
    with Workbook(workbook) as book:
        cells = book[sheet].rows
    block: list[list[CellValue]] = []
    for row in range(top, bottom + 1):
        saved = cells.get(row, {})
        block.append([saved[column].value if column in saved else None for column in range(left, right + 1)])
    return block


def ledger_by_name(year: object) -> dict[str, float]:
    """One year's audited ledger and result fields by field name: the only adapter to the Python engine.

    ``year`` is a ``risk_engine.annual.YearResult`` run with ``audit=True``. A field the
    list does not name is refused, so no value is dropped without a count.
    """
    audit: Mapping[str, Mapping[str, float]] = getattr(year, 'audit')
    values = {f'{sheet}!{column}': float(value) for sheet in SHEETS for column, value in audit[sheet].items()}
    for name in RESULT_FIELDS:
        values[name] = float(getattr(year, name.split('!')[1]))
    unknown = sorted(set(values) - set(FIELDS)) + sorted(set(audit) - set(SHEETS))
    if unknown:
        raise ValueError(f'{len(unknown)} ledger fields are not in the parity field list: {", ".join(unknown)}.')
    return values


def export_values(out: Path, values: Sequence[float], *, mode: str, fields: Sequence[str]) -> Manifest:
    """Write a fixture that holds only a list of numbers (the ``codec`` and ``transform`` modes)."""
    manifest = Manifest(mode, fields_digest(fields), {'values': len(values)})
    write_manifest(out, manifest)
    write_values(out / 'values.txt', values)
    return manifest


def export_fixture(workbook: Path, out: Path, *, trials: Sequence[int]) -> Manifest:
    """Write the base-plan fixture for a workbook: the manifest and the expected base ledger.

    The expected ledger is today's Python engine run with ``audit=True``. The input blocks,
    the facts and policy, and the market paths wait for CP2 (P-2, P-3 and P-7), so a
    request for market trials is refused rather than answered with a partial file.
    """
    if trials:
        raise ValueError('Market-trial fixtures wait for the path export of CP2 (P-7).')
    from risk_engine.native_annual import NativeAnnualModel
    from risk_engine.scenario import load_state_runtime_scenario

    plan = NativeAnnualModel(load_state_runtime_scenario(workbook))
    base = plan.run(plan.baseline_returns, audit=True)
    index = {name: number for number, name in enumerate(FIELDS, start=1)}
    rows: dict[Key, float] = {}
    for year in base.years:
        for name, value in ledger_by_name(year).items():
            rows[(0, 0, int(getattr(year, 'year')), index[name])] = value
    manifest = Manifest('base', fields_digest(FIELDS), {'years': len(base.years), 'expected_base': len(rows)})
    write_manifest(out, manifest)
    write_ledger(out / 'expected_base.txt', rows)
    return manifest


# --- The facts fixture: input blocks, the expected facts and the loader that reads the blocks back. ---

Block = list[list[CellValue]]
LAW_COLUMNS = 'ABCDEFGH'
HISTORY_ENTRY_ROWS = (138, 139, 140, 141)   # irmaa_history.HISTORY_ENTRY_ROWS; a test holds the two equal
ENTERED_PATH, VARYING_PATH = 0, 1
# The varying price path: each plan year's rate is the entered rate plus the next shift, in turn.
# Two shifts are zero, so the path also has years at the entered rate.
PATH_SHIFTS = (0.011, -0.007, 0.0, 0.019, -0.013, 0.004, 0.0, -0.002)
WHOLE_LIMIT = float(1 << 53)
OLDER_PLANS_ROUTE = 'facts.scenario_inputs over the frozen older-layout record'


def _text(value: object, place: str) -> str:
    """A text the transport carries: ASCII, or the fixture is refused."""
    if not isinstance(value, str) or not value.isascii():
        raise TransportError(f'{place} must be ASCII text, not {value!r}.')
    return value


def _double(value: object, place: str) -> float:
    """A finite number as a double; text, a logical value, a blank, infinity and NaN are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise TransportError(f'{place} must be a finite number, not {value!r}.')
    if isinstance(value, int) and abs(value) > WHOLE_LIMIT:
        raise TransportError(f'{place} is a whole number a double does not hold exactly: {value!r}.')
    return float(value)


def _cell(value: object, place: str) -> CellValue:
    """One input cell as the typed store holds it: a number as a double, a text or a logical value as itself."""
    if value is None or isinstance(value, bool):
        return value
    return _text(value, place) if isinstance(value, str) else _double(value, place)


def one_off_rows(entries: Iterable[tuple[int, float]]) -> Block:
    """The ``OneOffs`` block: one ``year amount`` row an expense, by year; a year given twice is refused.

    A block has at least one row, so no expense at all is one row of two blank cells.
    """
    rows: Block = []
    seen: set[int] = set()
    for year, amount in sorted(entries, key=lambda entry: entry[0]):
        if type(year) is not int or year in seen:
            raise ValueError(f'One-time expenses need one whole year each: {year!r} is given twice or is not a year.')
        seen.add(year)
        rows.append([float(year), _double(amount, f'The one-time expense of {year}')])
    return rows or [[None, None]]


def varying_path(inputs: PlanInputs) -> tuple[float, ...]:
    """The fixture's varying price path of a plan: one inflation rate a plan year, not all alike."""
    values = inputs.values
    base, years = _double(values.get(14), 'Inputs row 14'), int(_double(values.get(53), 'Inputs row 53')) - int(
        _double(values.get(8), 'Inputs row 8'))
    rates = tuple(base + PATH_SHIFTS[step % len(PATH_SHIFTS)] for step in range(years))
    if len(set(rates)) < 2 or min(rates) <= -1:
        raise ValueError('The varying price path needs at least two plan years and rates above -100%.')
    return rates


def plan_blocks(inputs: PlanInputs, inflation: Sequence[float]) -> dict[str, Block]:
    """The eight input blocks of a plan, in load order, for its entered inputs and one price path.

    ``Plan`` is the ``Inputs`` rows 1 to 141, one cell a row; ``Law`` is the tax table's
    numeric literals, rows 1 to 265 by columns A to H, with a formula cell and a label
    blank (the labels travel in ``identity_blocks``). ``Mix``, ``Rules`` and
    ``Market`` follow the layouts of the registry. ``View`` names the path ``Samples`` holds,
    and ``Samples`` is that path's inflation rate for each plan year. A value the blocks
    cannot give back is refused: a row or cell outside the block, a ``None`` anywhere but in
    the four history entry rows, or history entry rows of which only some exist.
    """
    values, mix, risk = inputs.values, inputs.allocation, inputs.risk
    outside = sorted(row for row in values if type(row) is not int or not 1 <= row <= fact_fields.PLAN_ROW_TOTAL)
    blank = sorted(row for row, value in values.items() if value is None and row not in HISTORY_ENTRY_ROWS)
    history = [row in values for row in HISTORY_ENTRY_ROWS]
    if outside or blank or len(set(history)) != 1:
        raise ValueError(f'The Plan block cannot hold these inputs: rows outside 1 to {fact_fields.PLAN_ROW_TOTAL} '
                         f'{outside}, None outside the history entry rows {blank}, history entry rows present {history}.')
    plan: Block = [[_cell(values.get(row), f'Inputs row {row}')] for row in range(1, fact_fields.PLAN_ROW_TOTAL + 1)]
    places = {f'{column}{row}' for row in range(1, fact_fields.LAW_ROW_TOTAL + 1) for column in LAW_COLUMNS}
    unplaced = sorted(set(inputs.law) - places) + sorted(place for place, value in inputs.law.items() if value in (None, ''))
    if unplaced:
        raise ValueError(f'The Law block cannot hold these cells: {", ".join(map(str, unplaced))}.')
    if any(isinstance(value, bool) for value in inputs.law.values()):
        raise ValueError('The Law block holds numbers; a logical value is not a law literal.')
    law: Block = [[None if isinstance(inputs.law.get(f'{column}{row}'), (str, type(None)))
                   else _double(inputs.law[f'{column}{row}'], f'Tax_Tables!{column}{row}') for column in LAW_COLUMNS]
                  for row in range(1, fact_fields.LAW_ROW_TOTAL + 1)]
    assets = len(mix.asset_names)
    tables = (mix.means, mix.volatilities, mix.ordinary_yields, mix.qualified_yields, *mix.correlation, *mix.working,
              *mix.retirement)
    if assets < 1 or len(tables) != fact_fields.MIX_FIXED_ROWS - 1 + assets or any(len(row) != assets for row in tables):
        raise ValueError('The Mix block needs one column an asset and four account rows in each phase.')
    names: list[CellValue] = [_text(name, 'An asset name') for name in mix.asset_names]
    numbers: Block = [[_double(value, 'An allocation value') for value in row] for row in tables]
    market = [risk.stress_years, *risk.guardrail, risk.return_basis, risk.pairs, risk.seed, risk.volatility,
              risk.vary_inflation, risk.inflation_sd, risk.persistence, risk.inflation_lower, risk.inflation_upper,
              *risk.stress_returns]
    rules = (inputs.conventions.real_wage_growth, inputs.conventions.benefit_floor, inputs.conventions.retained_basis,
             history[0])
    if type(risk.vary_inflation) is not bool or not all(type(rule) is bool for rule in rules) or not inflation:
        raise ValueError('The rules and the inflation switch are logical values, and a price path has at least one year.')
    return {
        'Plan': plan, 'Law': law, 'Mix': [names, *numbers],
        'OneOffs': one_off_rows(inputs.one_offs.items()),
        'Rules': [[rule] for rule in rules],
        'Market': [[_cell(value, 'A market setting')] for value in market],
        'View': [[float(VARYING_PATH)]],
        'Samples': [[_double(rate, 'An inflation rate')] for rate in inflation],
    }


def identity_blocks(inputs: PlanInputs) -> dict[str, Block]:
    """What the blocks do not carry and only Python needs: the digest, the state policy and the law labels.

    ``Identity`` is the input digest and the six fields of the state policy. ``LawText`` has
    the shape of the ``Law`` block and holds the tax table's text literals, which no fact
    reads and which need not be ASCII.
    """
    policy = inputs.state_policy
    cells = (inputs.digest, policy.jurisdiction, policy.version, policy.published_income_year,
             policy.published_sdi_year, policy.income_source, policy.sdi_source)
    labels: Block = [[value if isinstance(value := inputs.law.get(f'{column}{row}'), str) else None
                      for column in LAW_COLUMNS] for row in range(1, fact_fields.LAW_ROW_TOTAL + 1)]
    return {'Identity': [[_cell(value, 'The plan identity')] for value in cells], 'LawText': labels}


def _column(block: Block, name: str, rows: int | None = None) -> list[CellValue]:
    """The cells of a block that is one column wide; another shape is refused."""
    if any(len(row) != 1 for row in block) or (rows is not None and len(block) != rows):
        raise TransportError(f'Block {name} must be one column' + (f' of {rows} rows.' if rows is not None else '.'))
    return [row[0] for row in block]


def _numbers(cells: Sequence[CellValue], place: str) -> tuple[float, ...]:
    """Cells that must all hold numbers."""
    return tuple(_double(cell, place) for cell in cells)


def _whole_cell(cell: CellValue, place: str) -> int:
    """A cell that must hold a whole number."""
    number = _double(cell, place)
    if not number.is_integer():
        raise TransportError(f'{place} must be a whole number, not {number!r}.')
    return int(number)


def load_blocks(blocks: Mapping[str, Block],
                identity: Mapping[str, Block] | None = None) -> tuple[PlanInputs, tuple[float, ...]]:
    """Read the eight blocks back into plan inputs and the price path: the inverse of ``plan_blocks``.

    A ninth block, ``Payroll``, is allowed and not read here: ``payroll_quotes`` reads it.

    Every number is a double. A blank ``Plan`` cell is an absent row, except that the four
    history entry rows hold ``None`` when the rule ``dated_history`` is set. Without
    ``identity`` the digest is empty and the state policy is one with no state income tax:
    no fact and no federal policy value depends on either.
    """
    from risk_engine.plan_inputs import Conventions, PlanInputs, RiskSettings
    from risk_engine.scenario import Allocation
    from state_policy import FLORIDA_POLICY, StatePolicy

    if tuple(blocks) not in (fact_fields.BLOCKS, fact_fields.BLOCKS + fact_fields.OPTIONAL_BLOCKS):
        raise TransportError(f'The blocks must be {", ".join(fact_fields.BLOCKS)} in that order, then '
                             f'{", ".join(fact_fields.OPTIONAL_BLOCKS)} or nothing, not {", ".join(blocks)}.')
    rules = _column(blocks['Rules'], 'Rules', fact_fields.RULE_TOTAL)
    if not all(type(rule) is bool for rule in rules):
        raise TransportError('Every rule is a logical value.')
    real_wage_growth, benefit_floor, retained_basis, dated = (rule is True for rule in rules)
    values: dict[int, CellValue] = {}
    for row, cell in enumerate(_column(blocks['Plan'], 'Plan', fact_fields.PLAN_ROW_TOTAL), start=1):
        if cell is not None or (dated and row in HISTORY_ENTRY_ROWS):
            values[row] = cell
    if not dated and any(row in values for row in HISTORY_ENTRY_ROWS):
        raise TransportError('A plan without the dated return history holds a history entry row.')
    table = blocks['Law']
    if len(table) != fact_fields.LAW_ROW_TOTAL or any(len(row) != len(LAW_COLUMNS) for row in table):
        raise TransportError(f'Block Law must be {fact_fields.LAW_ROW_TOTAL} rows by {len(LAW_COLUMNS)} columns.')
    law: dict[str, CellValue] = {}
    for labels in ((identity or {}).get('LawText', ()), table):
        for number, row in enumerate(labels, start=1):
            law.update({f'{column}{number}': cell for column, cell in zip(LAW_COLUMNS, row) if cell is not None})
    if any(type(cell) is not float for row in table for cell in row if cell is not None):
        raise TransportError('Block Law holds numbers and blanks only.')
    mix = blocks['Mix']
    assets = len(mix[0])
    if len(mix) != fact_fields.MIX_FIXED_ROWS + assets:
        raise TransportError('Block Mix must be 13 rows and one more for each asset.')
    names = tuple(_text(cell, 'An asset name') for cell in mix[0])
    means, volatilities, ordinary, qualified, *matrices = (_numbers(row, 'An allocation value') for row in mix[1:])
    one_offs: dict[int, float] = {}
    for year, amount in blocks['OneOffs']:
        if year is None and amount is None and len(blocks['OneOffs']) == 1:
            break
        number = _whole_cell(year, 'A one-time expense year')
        if one_offs and number <= max(one_offs):
            raise TransportError('One-time expenses must be in year order with no year twice.')
        one_offs[number] = _double(amount, 'A one-time expense')
    market = _column(blocks['Market'], 'Market')
    fixed = fact_fields.MARKET_FIXED_ROWS
    if len(market) < fixed or type(market[8]) is not bool:
        raise TransportError(f'Block Market must hold its {fixed} settings, the inflation switch as a logical value.')
    settings = [_double(cell, 'A market setting') for place, cell in enumerate(market) if place != 8]
    risk = RiskSettings(
        _whole_cell(market[0], 'Stress years'), (settings[1], settings[2], settings[3]),
        _whole_cell(market[4], 'Return basis'), tuple(settings[fixed - 1:]), _whole_cell(market[5], 'Pairs'),
        _whole_cell(market[6], 'Seed'), settings[7], market[8] is True, settings[8], settings[9], settings[10],
        settings[11])
    if _column(blocks['View'], 'View', 1) != [float(VARYING_PATH)]:
        raise TransportError('Block View must name path 1, the path the Samples block holds.')
    inflation = _numbers(_column(blocks['Samples'], 'Samples'), 'An inflation rate')
    digest, policy = '', FLORIDA_POLICY
    if identity is not None:
        text, jurisdiction, version, income_year, sdi_year, income_source, sdi_source = _column(
            identity['Identity'], 'Identity', 7)
        digest = _text(text, 'The input digest')
        policy = StatePolicy(
            _text(jurisdiction, 'The jurisdiction'), _text(version, 'The policy version'),
            None if income_year is None else _whole_cell(income_year, 'The published income year'),
            None if sdi_year is None else _whole_cell(sdi_year, 'The published year of the state charge'),
            _text(income_source, 'The income source'), _text(sdi_source, 'The source of the state charge'))
    allocation = Allocation(names, means, volatilities, ordinary, qualified, tuple(matrices[:assets]),
                            tuple(matrices[assets:assets + 4]), tuple(matrices[assets + 4:]))
    inputs = PlanInputs(MappingProxyType(values), MappingProxyType(one_offs), allocation, MappingProxyType(law), risk,
                        policy, Conventions(real_wage_growth, benefit_floor, retained_basis), digest)
    return inputs, inflation


def fact_number(kind: str, codes: str, value: object, place: str) -> float:
    """One fact as the double it travels as, by its registry kind; a value of another type is refused.

    A ``number`` may be a whole number or a float in Python and is a double here. A ``whole``
    must be an ``int``, a ``flag`` a ``bool`` and a ``code`` a text of its code table.
    """
    if kind == 'flag':
        if type(value) is not bool:
            raise TransportError(f'{place} is a flag and must be True or False, not {value!r}.')
        return 1.0 if value else 0.0
    if kind == 'code':
        table = fact_fields.CODES[codes]
        if not isinstance(value, str) or value not in table:
            raise TransportError(f'{place} must be one of {", ".join(table)}, not {value!r}.')
        return float(table[value])
    if kind == 'whole' and type(value) is not int:
        raise TransportError(f'{place} is a whole number and must be an int, not {value!r}.')
    return _double(value, place)


def fact_value(kind: str, codes: str, number: float, place: str) -> float | int | bool | str:
    """The Python value of one exported fact: the inverse of ``fact_number``."""
    if kind == 'number':
        return number
    if not number.is_integer() or bits(number) == bits(-0.0):
        raise TransportError(f'{place} must be a whole value, not {number!r}.')
    if kind == 'whole':
        return int(number)
    if kind == 'flag':
        if number not in (0.0, 1.0):
            raise TransportError(f'{place} is a flag and must be 0 or 1, not {number!r}.')
        return number == 1.0
    names = {code: text for text, code in fact_fields.CODES[codes].items()}
    if int(number) not in names:
        raise TransportError(f'{place} holds {number!r}, which is no code of {codes}.')
    return names[int(number)]


def group_values(group: str, record: object) -> list[float]:
    """Every value of one facts record, in registry order: ``year``, ``opening`` or ``assumptions``.

    A tuple gives one value a part. An optional tuple gives its present flag first; when it
    is ``None`` the flag is 0 and each part is zero.
    """
    numbers: list[float] = []
    for name, kind, _, parts, optional, codes in fact_fields.SPECS[group]:
        held, place = getattr(record, name), f'{group}.{name}'
        if not parts:
            numbers.append(fact_number(kind, codes, held, place))
            continue
        if optional:
            numbers.append(0.0 if held is None else 1.0)
            if held is None:
                numbers += [0.0] * len(parts)
                continue
        if not isinstance(held, tuple) or len(held) != len(parts):
            raise TransportError(f'{place} must be a tuple of {len(parts)} parts, not {held!r}.')
        numbers += [fact_number(kind, codes, part, place) for part in held]
    return numbers


def group_record(group: str, numbers: Sequence[float]) -> Any:
    """The facts record for one group's exported values: the inverse of ``group_values``."""
    from risk_engine import facts

    owner = {'year': facts.YearFacts, 'opening': facts.OpeningFacts, 'assumptions': facts.Assumptions}[group]
    if len(numbers) != len(fact_fields.VALUES[group]):
        raise TransportError(f'Group {group} has {len(fact_fields.VALUES[group])} values, not {len(numbers)}.')
    at, found = 0, {}
    for name, kind, _, parts, optional, codes in fact_fields.SPECS[group]:
        place = f'{group}.{name}'
        if not parts:
            found[name] = fact_value(kind, codes, numbers[at], place)
            at += 1
            continue
        present = True
        if optional:
            present = fact_value('flag', '', numbers[at], place) is True
            at += 1
        held = tuple(fact_value(kind, codes, number, place) for number in numbers[at:at + len(parts)])
        if not present and any(bits(float(part)) for part in held):
            raise TransportError(f'{place} is absent, so each of its parts must be zero.')
        found[name] = held if present else None
        at += len(parts)
    return owner(**found)


def law_values(cells: Mapping[str, object]) -> list[float]:
    """The 44 computed law cells of ``facts.law_cells``, in registry order."""
    return [_double(cells.get(name), f'Tax_Tables!{name}') for name in fact_fields.VALUES['law']]


def federal_policy(tables: TaxTables, year: YearFacts) -> list[float]:
    """One year's federal policy values, in registry order: the one adapter over ``TaxTables.for_year``.

    The year is priced exactly as ``AnnualModel`` prices it, from the year's own facts. Only
    the federal amounts are read: the indexed and literal scalars, the count of senior
    deductions, the floors of the ordinary and capital gains brackets, and the six premium
    contribution bands. The state quote, and the rates and bases that follow from the
    floors, belong to the quote unit (K-4).
    """
    quote_of = tables.for_year(year.year, year.dating_rate, year.tax_index, year.filing_status, year.age,
                               year.spouse_age)
    found: dict[str, object] = {'federal_deduction': quote_of.federal_deduction, 'loss_limit': quote_of.loss_limit,
                                'senior_deduction_count': quote_of.senior_deduction_count}
    for name in (spec[0] for spec in fact_fields.SPECS['policy'] if spec[0] not in found):
        if name.endswith('_floor'):
            found[name] = getattr(quote_of, f'_{name.removesuffix("_floor")}').floors
        elif name.startswith('aca_band_'):
            found[name] = quote_of._aca_bands[int(name.removeprefix('aca_band_')) - 1]
        else:
            found[name] = getattr(quote_of, f'_{name}')
    numbers: list[float] = []
    for name, kind, _, parts, _, codes in fact_fields.SPECS['policy']:
        held = found[name] if parts else (found[name],)
        if not isinstance(held, tuple) or len(held) != max(1, len(parts)):
            raise TransportError(f'policy.{name} must have {max(1, len(parts))} values, not {held!r}.')
        numbers += [fact_number(kind, codes, part, f'policy.{name}') for part in held]
    return numbers


def expected_facts(inputs: PlanInputs, inflation: Sequence[float],
                   payroll: Mapping[int, PayrollReturnQuote] | None = None) -> dict[Key, float]:
    """Every value the VBA facts of one plan must equal, by ledger key, for both price paths.

    Path 0 is the entered inflation rate and path 1 is ``inflation``. Each year gives its
    facts and its federal policy values under its calendar year; the opening facts, the
    assumptions and the computed law cells are given once a path under year 0. With
    ``payroll``, each confirmed year also gives its payroll values, as ``AnnualModel`` binds
    the receipts to that path's facts.
    """
    from risk_engine.facts import law_cells, plan_facts
    from risk_engine.tax import TaxTables

    cells = law_cells(inputs)
    tables = TaxTables.from_cells(cells, state_policy=inputs.state_policy)
    bases = fact_fields.BASES
    rows: dict[Key, float] = {}
    for path, rates in ((ENTERED_PATH, None), (VARYING_PATH, tuple(inflation))):
        facts = plan_facts(inputs, rates)
        for year in facts.years:
            for group, numbers in (('year', group_values('year', year)), ('policy', federal_policy(tables, year))):
                for place, number in enumerate(numbers, start=1):
                    rows[(path, 0, year.year, bases[group] + place)] = number
        for calendar_year, numbers in (expected_payroll(inputs, facts, payroll) if payroll else {}).items():
            for place, number in enumerate(numbers, start=1):
                rows[(path, 0, calendar_year, bases['payroll'] + place)] = number
        whole = (('opening', group_values('opening', facts.opening)),
                 ('assumptions', group_values('assumptions', facts.assumptions)), ('law', law_values(cells)))
        for group, numbers in whole:
            for place, number in enumerate(numbers, start=1):
                rows[(path, 0, 0, bases[group] + place)] = number
    return rows


def facts_of(rows: Mapping[Key, float], path: int) -> PlanFacts:
    """The plan facts one path of an expected or actual facts file holds: the inverse of the export."""
    from risk_engine.facts import PlanFacts

    bases, totals = fact_fields.BASES, {group: len(names) for group, names in fact_fields.VALUES.items()}

    def group(name: str, year: int) -> list[float]:
        """The values of one group under one year."""
        return [rows[(path, 0, year, bases[name] + place)] for place in range(1, totals[name] + 1)]

    years = sorted({key[2] for key in rows if key[0] == path and key[2] != 0})
    return PlanFacts(group_record('assumptions', group('assumptions', 0)), group_record('opening', group('opening', 0)),
                     tuple(group_record('year', group('year', year)) for year in years))


def value_counts(inputs: PlanInputs, inflation: Sequence[float], confirmed: int = 0) -> dict[str, int]:
    """How many values one plan's expected facts hold, from its length, its confirmed years and the registry alone."""
    years = len(inflation)
    totals = {group: len(names) for group, names in fact_fields.VALUES.items()}
    whole = totals['opening'] + totals['assumptions'] + totals['law']
    return {'years': years, 'fact_values': 2 * (years * totals['year'] + whole),
            'policy_values': 2 * years * totals['policy'], 'payroll_values': 2 * confirmed * totals['payroll']}


def export_facts_household(folder: Path, inputs: PlanInputs) -> dict[str, int]:
    """Write one household's blocks, identity and expected facts; return its counts.

    The price path is the household's own (``price_path``, by its folder name). The count of
    expected values must equal the count the plan's length gives, so a value dropped or
    added by the export is refused here.
    """
    inflation = price_path(folder.name, inputs)
    blocks = plan_blocks(inputs, inflation)
    payroll = confirmed_payroll(folder.name, inputs)
    if payroll is not None:
        blocks['Payroll'] = payroll_block(inputs.state_policy.jurisdiction, payroll)
    rows = expected_facts(inputs, inflation, payroll)
    counts = value_counts(inputs, inflation, len(payroll or ()))
    counts['values'] = counts['fact_values'] + counts['policy_values'] + counts['payroll_values']
    counts['cells'] = sum(len(row) for block in blocks.values() for row in block)
    if len(rows) != counts['values']:
        raise ValueError(f'{folder.name}: {len(rows)} expected values, but the plan length gives {counts["values"]}.')
    write_blocks(folder / 'inputs.txt', blocks)
    write_blocks(folder / 'identity.txt', identity_blocks(inputs))
    write_ledger(folder / 'expected_facts.txt', rows)
    return counts


def export_facts(out: Path, households: Mapping[str, PlanInputs]) -> Manifest:
    """Write the facts fixture of every household and its manifest; return the manifest.

    The manifest counts the households, plan years, input cells, fact values, policy values,
    payroll values and all expected values. ``households.txt`` lists the household folders in order. When
    the set holds ``REFUSAL_HOUSEHOLD`` the refusal cases are written from it and counted
    (``export_refusals``); otherwise the count is zero and the host runs none.
    """
    out = fixture_folder(out)
    totals = {'households': 0, 'years': 0, 'cells': 0, 'fact_values': 0, 'policy_values': 0, 'payroll_values': 0,
              'values': 0, 'refusals': 0}
    for name, inputs in households.items():
        if not name.isascii() or not name.replace('-', '').isalnum():
            raise ValueError(f'A household folder is named with ASCII letters, digits and hyphens, not {name!r}.')
        for key, count in export_facts_household(out / name, inputs).items():
            totals[key] += count
        totals['households'] += 1
    (out / 'households.txt').write_text(''.join(f'{name}\n' for name in households), encoding='ascii')
    if REFUSAL_HOUSEHOLD in households:
        totals['refusals'] = export_refusals(out / REFUSALS, households[REFUSAL_HOUSEHOLD])
    manifest = Manifest('facts', fields_digest(FACT_FIELDS), totals)
    write_manifest(out, manifest)
    return manifest


def load_household(folder: Path, *, identity: bool = True) -> tuple[PlanInputs, tuple[float, ...]]:
    """Read one exported household back from its files: the plan inputs and its price path."""
    return load_blocks(read_blocks(folder / 'inputs.txt'), read_blocks(folder / 'identity.txt') if identity else None)


OTHER_LAW = 'constructed-other-rules'
# The Medicare surcharge literals times this are not exact in binary, so (C + D) * 12 and
# C * 12 + D * 12 differ for three of the five tiers above zero: the grouping shows.
SURCHARGE_FACTOR = 1.2
# One bracket rate set equal to the rate below it: its rate step is a zero, whose sign shows
# whether the step is ``rate - prior`` or ``-(prior - rate)``.
OTHER_LAW_TIE = ('B10', 'B9')
# Law literals the constructed household changes, by rule: (rows, columns, factor).
OTHER_LAW_RULES: tuple[tuple[tuple[int, ...], str, float], ...] = (
    ((*range(6, 13), *range(17, 20), *range(30, 39), *range(144, 151), *range(154, 157), *range(160, 169)), 'B', 0.75),
    (tuple(range(89, 95)), 'CD', SURCHARGE_FACTOR),
    ((50, 52, 53, 74, 82, 83, 84, 137, 138, 190), 'B', 0.5),
    (tuple(range(221, 227)), 'ABCD', 1.5),
)
OTHER_LAW_REMOVED = ('B254',)


def other_law(inputs: PlanInputs) -> PlanInputs:
    """A constructed plan: the given inputs under other law literals and the other wage convention.

    Every recorded household uses the release's one tax table, so the computed law cells
    and the literal federal rates would be the same number in every fixture. Here the
    bracket rates are three quarters, ten federal rates and the loss limit a half, and the
    premium contribution bands one and a half times the release's; the direct Roth
    contribution table is absent, so the year's phase-out is ``None``. Those factors are
    exact in binary. The Medicare surcharges are ``SURCHARGE_FACTOR`` times the release's,
    which is not: the annual surcharge then depends on how ``(C + D) * 12`` is grouped. One
    joint bracket rate equals the rate below it (``OTHER_LAW_TIE``), so one rate step is
    zero. The numbers are fictional law.

    Every recorded household also has the convention that pay grows at the entered rate
    alone. Here pay also follows prices (``real_wage_growth``), as in the oldest layouts.
    """
    law = {place: value for place, value in inputs.law.items() if place not in OTHER_LAW_REMOVED}
    for rows, columns, factor in OTHER_LAW_RULES:
        for place in (f'{column}{row}' for row in rows for column in columns):
            law[place] = _double(law[place], f'Tax_Tables!{place}') * factor
    law[OTHER_LAW_TIE[0]] = law[OTHER_LAW_TIE[1]]
    conventions = replace(inputs.conventions, real_wage_growth=True)
    return replace(inputs, law=MappingProxyType(law), conventions=conventions, digest=OTHER_LAW)


ABSENT_ROWS = 'constructed-absent-rows'
LATE_MARKETPLACE = 'constructed-late-marketplace'
OWNER_DIES = 'constructed-owner-dies'
CONSTANT_PATH = 'constructed-constant-path'
SIGNED_ZERO = 'constructed-signed-zero'
CARE_AND_FIXED = 'constructed-care-and-fixed'
SEPP_AT_60 = 'constructed-sepp-at-60'
SEPP_FROM_57 = 'constructed-sepp-from-57'
UNPUBLISHED_SINGLE = 'constructed-unpublished-single'
UNPUBLISHED_JOINT = 'constructed-unpublished-joint'
UNEVEN_MIX = 'constructed-uneven-mix'
CONSTRUCTED = (OTHER_LAW, ABSENT_ROWS, LATE_MARKETPLACE, OWNER_DIES, CONSTANT_PATH, SIGNED_ZERO, CARE_AND_FIXED,
               SEPP_AT_60, SEPP_FROM_57, UNPUBLISHED_SINGLE, UNPUBLISHED_JOINT, UNEVEN_MIX)
# The constant price path's one rate is the entered rate plus this shift.
CONSTANT_PATH_SHIFT = 0.005
# The smallest double, and the largest amounts the money-input cap admits: one entry, and a year's one-time expenses.
SMALLEST, LARGEST, LARGEST_EXPENSES = 5e-324, MONEY_CAP, EXPENSE_TOTAL_CAP


def changed_plan(inputs: PlanInputs, name: str, values: Mapping[int, CellValue], *, dropped: Sequence[int] = (),
                 law: Mapping[str, CellValue] | None = None,
                 one_offs: Mapping[int, float] | None = None) -> PlanInputs:
    """A constructed plan: the given inputs with some ``Inputs`` rows changed or dropped, named by its digest."""
    held = {row: value for row, value in inputs.values.items() if row not in dropped}
    return replace(inputs, values=MappingProxyType({**held, **values}), digest=name,
                   law=inputs.law if law is None else MappingProxyType({**inputs.law, **law}),
                   one_offs=inputs.one_offs if one_offs is None else MappingProxyType(dict(one_offs)))


def sum_product(weights: Sequence[float], amounts: Sequence[float], *, reverse: bool = False) -> float:
    """The products added from zero in sheet order, as ``facts._sum_product`` adds them, or from the last asset."""
    pairs = list(zip(weights, amounts, strict=True))
    total = 0.0
    for weight, amount in (reversed(pairs) if reverse else pairs):
        total += weight * amount
    return total


def mix_sums(inputs: PlanInputs, *, reverse: bool = False) -> list[float]:
    """The twelve facts a plan's asset mix gives, each phase in turn: four account returns, then two yields.

    They are computed as ``facts.input_rows`` computes them, with every sum of products added
    in sheet order, or from the last asset when ``reverse`` is set.
    """
    mix = inputs.allocation
    fee = _double(inputs.values.get(131, 0), 'Inputs row 131')
    found: list[float] = []
    for weights in (mix.working, mix.retirement):
        found += [(1 + sum_product(account, mix.means, reverse=reverse)) * (1 - fee) - 1 for account in weights]
        found += [sum_product(weights[0], amounts, reverse=reverse)
                  for amounts in (mix.qualified_yields, mix.ordinary_yields)]
    return found


def uneven_mix(inputs: PlanInputs) -> PlanInputs:
    """The plan with an asset mix every fact of which depends on the order its products are added in.

    A sum of five products rounds after each addition, so for most mixes the sum from the
    first asset and the sum from the last differ in the last place. That difference often
    disappears again in an account return, ``(1 + sum) * (1 - fee) - 1``. This search takes
    whole-percent mixes in a fixed order (the first four assets from 10% to 39% each, the
    last at least 5%) and keeps the first eight that fit: for a brokerage account, a mix
    whose return and both yields differ in reverse order; for another account, a mix whose
    return differs. The means and yields are the plan's own. A plan with no such mixes is
    refused, so the property cannot leave the fixture unnoticed.
    """
    from itertools import product

    mix = inputs.allocation
    fee = _double(inputs.values.get(131, 0), 'Inputs row 131')
    if len(mix.asset_names) != 5:
        raise ValueError('The uneven mix is searched over five assets.')

    def differs(weights: Sequence[float], amounts: Sequence[float], *, as_return: bool) -> bool:
        """True when the fact from this sum of products changes with the order of the sum."""
        forward, backward = sum_product(weights, amounts), sum_product(weights, amounts, reverse=True)
        if as_return:
            return (1 + forward) * (1 - fee) - 1 != (1 + backward) * (1 - fee) - 1
        return forward != backward

    brokerage: list[tuple[float, ...]] = []
    others: list[tuple[float, ...]] = []
    for first in product(range(10, 40), repeat=4):
        last = 100 - sum(first)
        if last < 5:
            continue
        weights = tuple(part / 100 for part in (*first, last))
        if not differs(weights, mix.means, as_return=True):
            continue
        if differs(weights, mix.qualified_yields, as_return=False) and differs(weights, mix.ordinary_yields,
                                                                              as_return=False):
            if len(brokerage) < 2:
                brokerage.append(weights)
        elif len(others) < 6:
            others.append(weights)
        if len(brokerage) == 2 and len(others) == 6:
            allocation = replace(mix, working=(brokerage[0], *others[:3]), retirement=(brokerage[1], *others[3:]))
            return replace(inputs, allocation=allocation, digest=UNEVEN_MIX)
    raise ValueError('No whole-percent mix of this plan rounds differently in reverse order.')


def constructed_households(found: Mapping[str, PlanInputs]) -> dict[str, PlanInputs]:
    """The constructed households, each built from a recorded one to take branches no recorded household takes.

    All values are fictional. ``facts.py`` names each branch; the test of the fixture's
    coverage names the ones that stay untaken.

    - ``other_law``: other law literals and the other wage convention (see ``other_law``).
    - ``ABSENT_ROWS``: a joint plan with the simple budget whose workbook predates the opening
      year, the fee and the healthcare inflation rate (Inputs rows 130 to 132 absent): the plan
      opens in 2026, pays no fee and prices healthcare at the entered rate.
    - ``LATE_MARKETPLACE``: a couple on the detailed budget who stay on the Marketplace past 65
      and never enroll in Medicare (start age 126). The primary entered coverage choice 4
      (Marketplace, kept from 65); the spouse entered choice 1, so the spouse's Marketplace
      from 65 on prices no exchange plan, and the spouse joins the exchange only from age 60.
      The benchmark for the primary alone is zero beside a premium, and the guideline table's
      year (``A214``) is 2030, so some plan years come at or before it.
    - ``OWNER_DIES``: a couple on the detailed budget whose Medicare owner is the spouse (row
      121 is 2) and who never enrolls; the primary outlives the spouse from age 61, still
      working, plans early withdrawals (row 68) from a retirement at 62, and lives to 125, so
      the required distributions start at 72 and read every divisor of the table, 27.4 first.
      The spouse entered coverage choice 4 (Marketplace, kept from 65).
    - ``CONSTANT_PATH``: the varying path replaced by one rate in every year that is not the
      entered rate (``price_path``).
    - ``SIGNED_ZERO``: negative zero, the smallest double and the largest amounts the
      money-input cap admits (``risk_engine.money_cap``: 10^12 dollars an entry, 8 x 10^12 for
      a year's one-time expenses) where a fact passes them on: balances of negative zero (so the opening balances
      total zero), a first Roth year of -0.5 and -1.5 (``int()`` rounds toward zero), pay,
      deferral and health savings limits of negative zero in working years (so ``max(0, -0.0)``
      and ``min(0, -0.0)`` meet a tie and keep the first argument), working spending and a
      benefit of 10^12, a loss carried and a dated Medicare income of 10^12 in size, subnormal
      income and a dental premium, and one-time expenses of negative zero, 8 x 10^12 and the
      smallest double. The spouse entered coverage choice 2.
    - ``CARE_AND_FIXED``: a couple on the detailed budget with long-term care from 70 for six
      years, part of it a qualified expense (row 124), and a fixed expense of 9,362.46 that
      ends in 2031 after 7 months. Retirement spending (9,000) is below the fixed expense, so
      the year's spending is the fixed amount alone, and ``9362.46 * 7 / 12`` is one unit in
      the last place above ``9362.46 * (7 / 12)``: both groupings ``facts.py`` writes show in
      the facts. No recorded household has care on the detailed budget, and only one ends a
      fixed expense inside its plan.

    - ``SEPP_AT_60`` and ``SEPP_FROM_57``: the Example plan with early withdrawals (row 68).
      In the first the owner retires at exactly 60, the age the early-withdrawal test compares
      with, so no year has the window. In the second the owner retires at 57, so the window
      runs for five years, to 62, past the age of 60 the other bound of the test names.
    - ``UNPUBLISHED_SINGLE`` and ``UNPUBLISHED_JOINT``: a single and a joint plan with the
      switch ``Tax_Tables!B219`` at 0, so every federal amount is indexed from the table's
      older rows and columns, by the tax index alone. Every other household has it at 1.
    - ``UNEVEN_MIX``: the Example plan with eight asset mixes chosen so that every account
      return and brokerage yield depends on the order its products are added in
      (``uneven_mix``).

    With these the entered coverage choices 0 to 4 each appear for the primary and the spouse.
    """
    built = {OTHER_LAW: other_law(found['texas-example'])}
    built[ABSENT_ROWS] = changed_plan(found['tx-joint'], ABSENT_ROWS, {}, dropped=(130, 131, 132))
    built[LATE_MARKETPLACE] = changed_plan(
        found['x-mo-joint-o2-conv-aca'], LATE_MARKETPLACE,
        {72: 60, 102: 4, 104: 126, 105: 126, 119: 0}, law={'A214': 2030})
    built[OWNER_DIES] = changed_plan(
        found['x-ks-joint-survivor-health'], OWNER_DIES,
        {8: 55, 9: 50, 10: 62, 11: 0, 12: 90000, 13: 0.01, 32: 20000, 33: 3000, 34: 4000, 53: 125, 54: 60, 67: 72,
         68: 1, 103: 4, 105: 126, 121: 2, 126: 0.6})
    built[CONSTANT_PATH] = changed_plan(found['ca-joint'], CONSTANT_PATH, {})
    built[SIGNED_ZERO] = changed_plan(
        found['or-joint'], SIGNED_ZERO,
        {10: 65, 12: -0.0, 25: -0.0, 26: -0.0, 27: -0.0, 29: -0.5, 30: -0.0, 31: -0.0, 32: -0.0, 33: -0.0,
         34: -0.0, 35: -0.0, 36: LARGEST, 44: LARGEST, 46: SMALLEST, 51: SMALLEST, 52: -0.0, 88: 66, 92: -1.5,
         103: 2, 106: -0.0, 112: SMALLEST, 122: -LARGEST, 123: -0.0, 127: LARGEST, 128: -0.0},
        one_offs={2030: -0.0, 2031: LARGEST_EXPENSES, 2032: SMALLEST})
    built[CARE_AND_FIXED] = changed_plan(
        found['x-ks-joint-survivor-health'], CARE_AND_FIXED,
        {37: 9000, 38: 9362.46, 39: 2031, 40: 7, 58: 70, 59: 43210.99, 60: 6, 124: 0.83})
    built[SEPP_AT_60] = changed_plan(found['texas-example'], SEPP_AT_60, {68: 1})
    built[SEPP_FROM_57] = changed_plan(found['texas-example'], SEPP_FROM_57, {10: 57, 68: 1})
    built[UNPUBLISHED_SINGLE] = changed_plan(found['texas-example'], UNPUBLISHED_SINGLE, {}, law={'B219': 0})
    built[UNPUBLISHED_JOINT] = changed_plan(found['tx-joint'], UNPUBLISHED_JOINT, {}, law={'B219': 0})
    built[UNEVEN_MIX] = uneven_mix(found['texas-example'])
    return built


PAYROLL_CA, PAYROLL_KS, PAYROLL_FIXED = 'payroll-ca-single', 'payroll-ks-joint', 'payroll-fl-joint-fixed'
PAYROLL_CA_JOINT = 'payroll-ca-joint'
PAYROLL = (PAYROLL_CA, PAYROLL_KS, PAYROLL_FIXED, PAYROLL_CA_JOINT)
# A money cell of the Payroll block is whole cents below this: 15 digits, and exact in a double.
CENTS_LIMIT = 10 ** 15
# A wage whose shortest decimal text ends in half a cent while its double lies below it: the rule
# rounds the text up to 41,800.01, and rounding the double's product by 100 gives 41,800.00.
HALF_CENT_WAGE = 41800.005
OWNER_CELLS = len(fact_fields.LAYOUT_PAYROLL[fact_fields.PAYROLL_COLUMN_PRIMARY_AGE - 1:]) // 2


def payroll_households(found: Mapping[str, PlanInputs]) -> dict[str, PlanInputs]:
    """The households with confirmed payroll, each a recorded plan whose every working year has a receipt.

    All values are fictional; ``confirmed_payroll`` builds the receipts.

    - ``PAYROLL_CA``: a single Californian with 24 working years, a traditional and a Roth
      deferral, a match, and a health savings account paid by the employer, by payroll and directly.
    - ``PAYROLL_KS``: a Kansas couple with 5 working years, each with a health savings account;
      the primary defers and is matched and the spouse makes Roth deferrals. In the last year
      the spouse has no workplace plan and no health savings account.
    - ``PAYROLL_FIXED``: a Florida couple with one working year, 2027, each paid
      ``HALF_CENT_WAGE``, each with a confirmed fixed employer deposit.
    - ``PAYROLL_CA_JOINT``: a Californian couple with 3 working years, each with a workplace plan
      and California wages of their own. In the last year the spouse's receipt holds no
      California wages, which Python counts as zero.
    """
    built = {PAYROLL_CA: changed_plan(found['ca-single'], PAYROLL_CA, {}),
             PAYROLL_KS: changed_plan(found['x-ks-joint-save-cobra-sell'], PAYROLL_KS, {})}
    built[PAYROLL_FIXED] = changed_plan(found['fl-joint'], PAYROLL_FIXED, {10: 37, 12: 2 * HALF_CENT_WAGE, 13: 0})
    built[PAYROLL_CA_JOINT] = changed_plan(found['ca-joint'], PAYROLL_CA_JOINT, {10: 39})
    return built


def _later_receipt(first: PayrollReturnQuote, step: int, wages: tuple[int, int]) -> PayrollReturnQuote:
    """A fictional receipt ``step`` years after the first: each owner older, the year's own pay, no amount as before."""
    from dataclasses import replace

    def earner(one: Any, gross: int, k: int) -> Any:
        """One owner's receipt, each amount moved by a multiple of the step that is the owner's own."""
        move = 101 * k * step
        workplace = one.workplace and replace(
            one.workplace, regular_traditional_cents=one.workplace.regular_traditional_cents + move,
            regular_roth_cents=one.workplace.regular_roth_cents + 3 * move,
            employer_match_cents=one.workplace.employer_match_cents + 5 * move)
        pit = one.california_pit_wages_cents
        return replace(one, gross_cash_wages_cents=gross, age_at_year_end=one.age_at_year_end + step,
                       federal_income_wages_cents=one.federal_income_wages_cents + 7 * move,
                       california_pit_wages_cents=None if pit is None else pit + 11 * move, workplace=workplace,
                       hsa=one.hsa and replace(one.hsa, employer_cents=one.hsa.employer_cents + 13 * move))

    return replace(
        first, year=first.year + step, primary=earner(first.primary, wages[0], 1),
        spouse=first.spouse and earner(first.spouse, wages[1], 2),
        social_security_cents=first.social_security_cents + 17 * step, medicare_cents=first.medicare_cents + 19 * step,
        additional_medicare_cents=first.additional_medicare_cents + 23 * step,
        california_sdi_cents=first.california_sdi_cents + (29 * step if first.california_sdi_cents else 0),
        net_cash_before_income_taxes_cents=first.net_cash_before_income_taxes_cents + 31 * step,
        federal_direct_hsa_deduction_cents=first.federal_direct_hsa_deduction_cents + (
            37 * step if first.federal_direct_hsa_deduction_cents else 0))


def confirmed_payroll(name: str, inputs: PlanInputs) -> dict[int, PayrollReturnQuote] | None:
    """The confirmed payroll of a household by calendar year, in year order; ``None`` for every other household.

    The first working year, 2027, has the receipt ``payroll_policy.quote_payroll_return``
    prices for the year's projected pay. No payroll amounts are published for a later year,
    so a later year's receipt is the first one changed by ``_later_receipt``.
    """
    if name not in PAYROLL:
        return None
    from dataclasses import replace

    from contribution_policy import HSAContributionRequest, HSACoverage, HSAMonth, WorkplaceContributionRequest
    from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, quote_payroll_return
    from risk_engine.annual_payroll import _cents
    from risk_engine.facts import plan_facts

    working = [year for year in plan_facts(inputs).years if year.working]
    pay = [(_cents(year.primary_wages), _cents(year.spouse_wages)) for year in working]
    start, (gross, other) = working[0], pay[0]

    def plan(age: int, wages: int, **more: Any) -> WorkplaceContributionRequest:
        """A workplace request on the whole of one owner's pay."""
        return WorkplaceContributionRequest(age_at_year_end=age, compensation_cents=wages, available_pay_cents=wages, **more)

    def savings(age: int, wages: int, **asked: int) -> HSAContributionRequest:
        """A health savings request of one owner covered alone all year."""
        return HSAContributionRequest(age_at_year_end=age, months=(HSAMonth(coverage=HSACoverage.SELF_ONLY),) * 12,
                                      eligible_payroll_cents=wages, **asked)

    if name == PAYROLL_CA:
        hsa = savings(start.age, gross, employer_requested_cents=90_000, payroll_requested_cents=300_000,
                      direct_requested_cents=100_000)
        workplace = plan(start.age, gross, traditional_requested_cents=2_000_000, roth_requested_cents=800_000,
                         roth_permitted=True, match_rate_bps=5_000, match_pay_share_bps=400)
        first = quote_payroll_return(start.year, 'Single', PayrollEarnerRequest(
            gross_cash_wages_cents=gross, workplace=workplace, hsa=hsa,
            california_match_sdi=CaliforniaMatchSDI.EXCLUDED), california=True)
    elif name == PAYROLL_KS:
        workplace = plan(start.age, gross, traditional_requested_cents=1_800_000, match_rate_bps=5_000,
                         match_pay_share_bps=600)
        first = quote_payroll_return(
            start.year, 'MFJ', PayrollEarnerRequest(
                gross_cash_wages_cents=gross, workplace=workplace,
                hsa=savings(start.age, gross, payroll_requested_cents=120_000)),
            spouse=PayrollEarnerRequest(
                gross_cash_wages_cents=other, hsa=savings(start.spouse_age, other, employer_requested_cents=60_000),
                workplace=plan(start.spouse_age, other, roth_requested_cents=450_000, roth_permitted=True)))
    elif name == PAYROLL_CA_JOINT:
        first = quote_payroll_return(
            start.year, 'MFJ', PayrollEarnerRequest(
                gross_cash_wages_cents=gross, california_match_sdi=CaliforniaMatchSDI.EXCLUDED, workplace=plan(
                    start.age, gross, traditional_requested_cents=900_000, match_rate_bps=5_000, match_pay_share_bps=400)),
            spouse=PayrollEarnerRequest(
                gross_cash_wages_cents=other, workplace=plan(start.spouse_age, other, traditional_requested_cents=350_000)),
            california=True)
    else:
        first = quote_payroll_return(
            start.year, 'MFJ', PayrollEarnerRequest(gross_cash_wages_cents=gross, workplace=plan(
                start.age, gross, traditional_requested_cents=612_000, fixed_employer_traditional_cents=204_000)),
            spouse=PayrollEarnerRequest(gross_cash_wages_cents=other, workplace=plan(
                start.spouse_age, other, traditional_requested_cents=306_000, fixed_employer_traditional_cents=150_050)))
    found = {year.year: _later_receipt(first, step, wages) if step else first
             for step, (year, wages) in enumerate(zip(working, pay))}
    if name == PAYROLL_KS:
        # In the last year the spouse has left the workplace plan and the health savings account.
        last = found[working[-1].year]
        found[last.year] = replace(last, spouse=replace(last.spouse, workplace=None, hsa=None))
    if name == PAYROLL_CA_JOINT:
        # In the last year the spouse's receipt holds no California wages.
        last = found[working[-1].year]
        found[last.year] = replace(last, spouse=replace(last.spouse, california_pit_wages_cents=None))
    return found


def _payroll_cell(value: object, place: str) -> CellValue:
    """One cell of the Payroll block: a blank, a logical value, a text, or whole cents (or a year, or an age)."""
    if value is None or isinstance(value, (bool, str)):
        return _cell(value, place)
    if type(value) is not int or abs(value) >= CENTS_LIMIT:
        raise TransportError(f'{place} must be a whole number below 10^15, not {value!r}.')
    return float(value)


def payroll_block(state: str, quotes: Mapping[int, Any]) -> Block:
    """The ``Payroll`` block: one row a confirmed year in year order, in the registry's layout.

    A row holds what ``AnnualPay.from_quote`` reads of the year's receipt and no more: the
    plan's state, the year it is confirmed for, the receipt's own year and filing status,
    six amounts of the return, whether there is a spouse, and twelve cells an owner. A value
    the receipt holds as ``None`` is a blank cell, and so is every cell of an absent spouse,
    workplace plan or health savings account. At least one year must be confirmed: the block
    cannot say "confirmed, for no year".
    """
    if not quotes:
        raise TransportError('The Payroll block needs at least one confirmed year.')
    rows: Block = []
    for year, quote in sorted(quotes.items()):
        row: list[object] = [state, year, quote.year, quote.filing_status, quote.net_cash_before_income_taxes_cents,
                             quote.social_security_cents, quote.medicare_cents, quote.additional_medicare_cents,
                             quote.california_sdi_cents, quote.federal_direct_hsa_deduction_cents,
                             quote.spouse is not None]
        for earner in (quote.primary, quote.spouse):
            if earner is None:
                row += [None] * OWNER_CELLS
                continue
            plan, hsa = earner.workplace, earner.hsa
            row += [earner.age_at_year_end, earner.gross_cash_wages_cents, earner.federal_income_wages_cents,
                    earner.california_pit_wages_cents, plan is not None,
                    *((None,) * 5 if plan is None else (
                        plan.committed_additions_cents, plan.fixed_employer_traditional_cents,
                        plan.employee_roth_cents, plan.employee_traditional_cents, plan.employer_match_cents)),
                    hsa is not None, None if hsa is None else hsa.account_contribution_cents]
        rows.append([_payroll_cell(value, f'Payroll {year} {name}') for name, value in
                     zip(fact_fields.LAYOUT_PAYROLL, row, strict=True)])
    return rows


def payroll_quotes(block: Block) -> tuple[str, dict[int, Any]]:
    """The plan's state and a stand-in receipt for each confirmed year, from the ``Payroll`` block alone.

    A stand-in has the attributes ``AnnualPay.from_quote`` reads and no others, so a value
    the block does not carry cannot reach a payroll value computed from it.
    """
    from types import SimpleNamespace

    def whole(cell: CellValue, place: str) -> int | None:
        """A blank as ``None``, any other cell as a whole number."""
        return None if cell is None else _whole_cell(cell, place)

    def earner(cells: Sequence[CellValue]) -> Any:
        """One owner's stand-in from the owner's twelve cells."""
        age, gross, federal, pit, has_plan, committed, fixed, roth, traditional, match, has_hsa, deposit = cells
        plan = SimpleNamespace(
            committed_additions_cents=whole(committed, 'committed'), fixed_employer_traditional_cents=whole(fixed, 'fixed'),
            employee_roth_cents=whole(roth, 'roth'), employee_traditional_cents=whole(traditional, 'traditional'),
            employer_match_cents=whole(match, 'match')) if has_plan is True else None
        return SimpleNamespace(
            age_at_year_end=whole(age, 'age'), gross_cash_wages_cents=whole(gross, 'gross'),
            federal_income_wages_cents=whole(federal, 'federal wages'), california_pit_wages_cents=whole(pit, 'pit'),
            workplace=plan,
            hsa=SimpleNamespace(account_contribution_cents=whole(deposit, 'deposit')) if has_hsa is True else None)

    found: dict[int, Any] = {}
    states: set[str] = set()
    first = fact_fields.PAYROLL_COLUMN_PRIMARY_AGE - 1
    for row in block:
        if len(row) != fact_fields.PAYROLL_COLUMN_TOTAL:
            raise TransportError(f'Block Payroll must be {fact_fields.PAYROLL_COLUMN_TOTAL} columns.')
        state, year, quote_year, status, net, social, medicare, additional, sdi, direct, spouse = row[:first]
        numbers = [_whole_cell(cell, 'A payroll amount') for cell in (year, quote_year, net, social, medicare,
                                                                     additional, sdi, direct)]
        if found and numbers[0] <= max(found):
            raise TransportError('The Payroll block must list its years in order, no year twice.')
        states.add(_text(state, 'The state'))
        found[numbers[0]] = SimpleNamespace(
            year=numbers[1], filing_status=_text(status, 'The filing status'), net_cash_before_income_taxes_cents=numbers[2],
            federal_payroll_tax_cents=numbers[3] + numbers[4] + numbers[5], california_sdi_cents=numbers[6],
            federal_direct_hsa_deduction_cents=numbers[7], primary=earner(row[first:first + OWNER_CELLS]),
            spouse=earner(row[first + OWNER_CELLS:]) if spouse is True else None)
    if len(states) != 1:
        raise TransportError('The Payroll block must name one state.')
    return states.pop(), found


def payroll_values(pay: AnnualPay) -> list[float]:
    """The values of one confirmed year in registry order: the fields of ``AnnualPay``.

    The fixed employer deposits are a tuple of one amount an owner, or empty when no deposit
    is confirmed: here they are a present flag and two amounts, zero for an owner the tuple
    does not reach.
    """
    from dataclasses import asdict
    from types import SimpleNamespace

    fixed = pay.fixed_employer_cents_by_owner
    record = SimpleNamespace(**{**asdict(pay), 'fixed_employer_cents_by_owner': (*fixed, 0)[:2] if fixed else None})
    return group_values('payroll', record)


def block_payroll(block: Block, facts: PlanFacts) -> dict[int, list[float]]:
    """Each confirmed year's payroll values from the ``Payroll`` block and one path's facts alone.

    The receipts are the block's stand-ins and the state is the block's: nothing else of the
    household is read, as in the VBA engine. The years are bound as ``AnnualModel._bind``
    binds them, and each receipt is checked and priced by ``AnnualPay.from_quote`` itself.
    """
    from types import SimpleNamespace

    from risk_engine.annual_payroll import AnnualPay

    state, quotes = payroll_quotes(block)
    working = {year.year: year for year in facts.years if year.working}
    if quotes.keys() != working.keys():
        raise ValueError('Confirm dated payroll for every working year.')
    found: dict[int, list[float]] = {}
    for calendar_year, quote in quotes.items():
        year = working[calendar_year]
        period: Any = SimpleNamespace(sheet=SimpleNamespace(year=year.year), filing_status=year.filing_status,
                                      age=year.age, spouse_age=year.spouse_age)
        found[calendar_year] = payroll_values(AnnualPay.from_quote(quote, period, state,
                                                                    (year.primary_wages, year.spouse_wages)))
    return found


def expected_payroll(inputs: PlanInputs, facts: PlanFacts, quotes: Mapping[int, Any]) -> dict[int, list[float]]:
    """Each confirmed year's payroll values on one path's facts, as ``AnnualModel`` binds the receipts."""
    from risk_engine.annual import AnnualModel

    model = AnnualModel.from_facts(inputs, facts, confirmed_payroll=quotes)
    return {year: payroll_values(pay) for year, pay in model.confirmed_payroll.items()}


def price_path(name: str, inputs: PlanInputs) -> tuple[float, ...]:
    """The price path a household's ``Samples`` block holds: the varying path, or one constant rate.

    ``CONSTANT_PATH`` has one rate in every plan year that is not the entered rate, so its
    facts take the constant branch of the calendar off the entered rate.
    """
    if name != CONSTANT_PATH:
        return varying_path(inputs)
    values = inputs.values
    years = int(_double(values.get(53), 'Inputs row 53')) - int(_double(values.get(8), 'Inputs row 8'))
    return (_double(values.get(14), 'Inputs row 14') + CONSTANT_PATH_SHIFT,) * years


def fixture_households() -> dict[str, PlanInputs]:
    """The households of the facts fixture: the frozen record's, the older-layout plans, the constructed, the payroll.

    A recorded household is its entered inputs, read from the tracked workbook's formula
    view with the record's overrides. An older-layout plan has no such workbook: it enters
    through ``facts.scenario_inputs`` over its frozen record, as the engine admits it. The
    constructed households (``constructed_households``) follow, in the order ``CONSTRUCTED``
    names them, then the households with confirmed payroll (``payroll_households``).
    """
    import older_layout_baseline as older
    import python_baseline as baseline
    import saved_ledger
    from risk_engine.facts import scenario_inputs
    from risk_engine.plan_inputs import load_plan_inputs

    found = {}
    for household in baseline.households():
        entered = baseline.read(household.name)['entered']['overrides']
        found[household.name] = load_plan_inputs(baseline.WORKBOOK, overrides=entered)
    for name in older.PLANS:
        found[name] = scenario_inputs(saved_ledger.scenario(baseline.read(name, older.GOLDEN)))
    built = constructed_households(found)
    return {**found, **{name: built[name] for name in CONSTRUCTED}, **payroll_households(found)}


# --- The refusals: inputs both engines must refuse with one reason, written beside the households. ---

REFUSALS = 'refusals'
# The household the refusal cases change: a couple on the detailed budget with Marketplace years before Medicare.
REFUSAL_HOUSEHOLD = 'x-mo-joint-o2-conv-aca'
# The number the VBA engine raises for every refusal (ENGINE_ERROR of EngineTypes); a test holds the two equal.
ENGINE_ERROR = 20810
PLAN_BLOCK, SAMPLES_BLOCK = 1, 8     # the places of the two blocks a case may change, in load order
# The reasons the two engines word differently: Python names the row or cell; the VBA kernel may turn no
# number into text (port rule 16), so it has one reason for any row and one for any law cell.
WORDED_DIFFERENTLY: tuple[tuple[str, str], ...] = (
    (r'Inputs row \d+ needs a number\.', 'An Inputs row that must be a number is not one.'),
    (r'Tax_Tables![A-H]\d+ needs a number\.', 'A law cell that must be a number is not one.'),
)


@dataclass(frozen=True)
class RefusalCase:
    """One input the facts must refuse, or must accept: a file of blocks, and one number put into it.

    ``file`` names the blocks to load. ``block`` is 0 for no change, or the place of the
    block (``PLAN_BLOCK`` or ``SAMPLES_BLOCK``) whose row ``row`` gets ``value``; row 0 is
    the block's last row. ``samples`` says which path the facts are built on. The number
    reaches the VBA engine as the top 32 bits of the double, so its low 32 bits must be zero;
    infinity and NaN, which the exact transport does not carry, travel that way too.
    """

    label: str
    samples: bool
    file: str = 'inputs.txt'
    block: int = 0
    row: int = 0
    value: float = 0.0

    def line(self) -> str:
        """The case as the VBA harness reads it: ``label file samples block row top-bits``."""
        raw = bits(self.value)
        if raw & 0xFFFFFFFF or ' ' in self.label or not self.label.isascii():
            raise ValueError(f'{self.label}: a label without spaces and a number whose low 32 bits are zero.')
        top = raw >> 32
        return f'{self.label} {self.file} {int(self.samples)} {self.block} {self.row} {top - (1 << 32) if top >> 31 else top}'


def _on(block: int, row: int, cases: Iterable[tuple[str, float]], *, samples: bool) -> tuple[RefusalCase, ...]:
    """Cases that put one number each into one cell of the household's own blocks."""
    return tuple(RefusalCase(label, samples, 'inputs.txt', block, row, value) for label, value in cases)


REFUSAL_CASES: tuple[RefusalCase, ...] = (
    # The last rate of the Samples path.
    *_on(SAMPLES_BLOCK, 0, (('rate-plus-infinity', math.inf), ('rate-minus-infinity', -math.inf),
                            ('rate-nan', math.nan), ('rate-minus-100-percent', -1.0), ('rate-zero', 0.0)), samples=True),
    # The entered rate (Inputs row 14), on the Samples path and on its own.
    *_on(PLAN_BLOCK, 14, (('entered-rate-minus-100-percent-on-samples', -1.0), ('entered-rate-minus-200-percent-on-samples', -2.0),
                          ('entered-rate-plus-infinity-on-samples', math.inf), ('entered-rate-nan-on-samples', math.nan),
                          ('entered-rate-zero-on-samples', 0.0)), samples=True),
    *_on(PLAN_BLOCK, 14, (('entered-rate-minus-100-percent', -1.0), ('entered-rate-minus-infinity', -math.inf)),
         samples=False),
    # The primary's entered coverage choice (row 102).
    *_on(PLAN_BLOCK, 102, (('choice-minus-1', -1.0), ('choice-2.5', 2.5), ('choice-5', 5.0), ('choice-2', 2.0)),
         samples=False),
    # The account owner (row 97).
    *_on(PLAN_BLOCK, 97, (('owner-0', 0.0), ('owner-minus-1', -1.0), ('owner-3', 3.0), ('owner-1.5', 1.5),
                          ('owner-nan', math.nan), ('owner-2', 2.0)), samples=False),
    # The opening year (row 130): a price index compounded a negative number of times.
    *_on(PLAN_BLOCK, 130, (('opening-year-2025', 2025.0), ('opening-year-2026', 2026.0)), samples=False),
    # Files the exporter changes: the Samples block one rate short or long, and a cell that holds no number.
    RefusalCase('samples-one-short', True, 'short.txt'),
    RefusalCase('samples-one-long', True, 'long.txt'),
    RefusalCase('blank-inputs-row', False, 'blank_row.txt'),
    RefusalCase('text-in-inputs-row', False, 'text_row.txt'),
    RefusalCase('blank-law-cell', False, 'blank_law.txt'),
)
BLANK_ROW, TEXT_ROW, BLANK_LAW = 44, 53, (6, 'B')
REFUSAL_INPUT_FILES = ('inputs.txt', 'short.txt', 'long.txt', 'blank_row.txt', 'text_row.txt', 'blank_law.txt')
# The files of the refusals folder that decide what is compared. The host's answers (actual.txt) are not among them.
REFUSAL_FILES = (*REFUSAL_INPUT_FILES, 'cases.txt', 'python.txt', 'expected.txt')


def refusal_files(blocks: Mapping[str, Block]) -> dict[str, dict[str, Block]]:
    """The input files of the refusal cases, by name: the household's blocks and five changed copies."""
    def changed(name: str, rows: Block) -> dict[str, Block]:
        """The blocks with one block replaced."""
        return {**blocks, name: rows}

    plan, law, samples = blocks['Plan'], blocks['Law'], blocks['Samples']
    column = LAW_COLUMNS.index(BLANK_LAW[1])
    found = {
        'inputs.txt': dict(blocks),
        'short.txt': changed('Samples', samples[:-1]),
        'long.txt': changed('Samples', [*samples, samples[-1]]),
        'blank_row.txt': changed('Plan', [[None] if row == BLANK_ROW else cells for row, cells in enumerate(plan, start=1)]),
        'text_row.txt': changed('Plan', [['ninety'] if row == TEXT_ROW else cells for row, cells in enumerate(plan, start=1)]),
        'blank_law.txt': changed('Law', [[None if (row, place) == (BLANK_LAW[0], column) else cell
                                          for place, cell in enumerate(cells)] for row, cells in enumerate(law, start=1)]),
    }
    if tuple(found) != REFUSAL_INPUT_FILES:
        raise ValueError('The refusal input files are not the ones REFUSAL_INPUT_FILES names.')
    return found


def refusal_answer(case: RefusalCase, files: Mapping[str, Mapping[str, Block]],
                   identity: Mapping[str, Block]) -> str:
    """What Python's facts say to one case: ``none``, or the engine's error number and Python's own reason.

    Only a ``ValueError`` is a refusal. Any other exception leaves this function: an input
    that stops Python some other way is a defect, not a refusal.
    """
    from risk_engine.facts import plan_facts

    inputs, path = load_blocks(files[case.file], identity)
    if case.block == PLAN_BLOCK:
        inputs = replace(inputs, values=MappingProxyType({**inputs.values, case.row: case.value}))
    elif case.block == SAMPLES_BLOCK:
        path = (*path[:-1], case.value) if case.row == 0 else (*path[:case.row - 1], case.value, *path[case.row:])
    elif case.block:
        raise ValueError(f'{case.label}: a case changes the Plan block or the Samples block.')
    try:
        plan_facts(inputs, path if case.samples else None)
    except TransportError:
        raise
    except ValueError as error:
        return f'Error {ENGINE_ERROR}: {error}'
    return 'none'


def vba_wording(answer: str) -> str:
    """An answer of Python's in the words the VBA engine gives it: the same but for ``WORDED_DIFFERENTLY``."""
    for pattern, reason in WORDED_DIFFERENTLY:
        if re.fullmatch(f'Error {ENGINE_ERROR}: {pattern}', answer):
            return f'Error {ENGINE_ERROR}: {reason}'
    return answer


def export_refusals(folder: Path, inputs: PlanInputs) -> int:
    """Write the refusal cases of one household into a folder; return how many there are.

    The folder gets each input file of ``refusal_files``, ``cases.txt`` (one case a line, as
    ``RefusalCase.line`` writes it), ``python.txt`` (Python's own answer to each case) and
    ``expected.txt`` (the same answers in the VBA engine's words). The host writes
    ``actual.txt`` beside them, one ``label: answer`` line a case.
    """
    folder = fixture_folder(folder)
    files = refusal_files(plan_blocks(inputs, price_path(REFUSAL_HOUSEHOLD, inputs)))
    identity = identity_blocks(inputs)
    for name, blocks in files.items():
        write_blocks(folder / name, blocks)
    answers = [(case.label, refusal_answer(case, files, identity)) for case in REFUSAL_CASES]
    if len({label for label, _ in answers}) != len(answers):
        raise ValueError('Two refusal cases share a label.')
    (folder / 'cases.txt').write_text(''.join(f'{case.line()}\n' for case in REFUSAL_CASES), encoding='ascii')
    (folder / 'python.txt').write_text(''.join(f'{label}: {answer}\n' for label, answer in answers), encoding='ascii')
    (folder / 'expected.txt').write_text(''.join(f'{label}: {vba_wording(answer)}\n' for label, answer in answers),
                                         encoding='ascii')
    return len(answers)


def compare_refusals(folder: Path, counted: int) -> tuple[int, list[str]]:
    """How many refusal cases a fixture holds, and each line of the host's answers that differs from Python's.

    ``counted`` is the count the fixture's manifest gives; a fixture that counts none holds
    no refusals folder. A count that is not the number of expected answers, a missing
    ``actual.txt``, a missing line and an extra line each count as a difference.
    """
    if not counted and not (folder / REFUSALS).exists():
        return 0, []
    expected_file = folder / REFUSALS / 'expected.txt'
    expected = expected_file.read_text(encoding='ascii').splitlines() if expected_file.exists() else []
    if len(expected) != counted:
        return len(expected), [f'the manifest counts {counted} refusal cases and expected.txt holds {len(expected)}']
    actual_file = folder / REFUSALS / 'actual.txt'
    actual = actual_file.read_text(encoding='ascii').splitlines() if actual_file.exists() else []
    differing = [f'expected {one!r}, got {other!r}' for one, other in zip(expected, actual) if one != other]
    differing += [f'expected {one!r}, got nothing' for one in expected[len(actual):]]
    differing += [f'expected nothing, got {other!r}' for other in actual[len(expected):]]
    return len(expected), differing
