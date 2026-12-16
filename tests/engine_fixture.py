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
"""

from __future__ import annotations

import math
import struct
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote

from parity_fields import FIELDS, RESULT_FIELDS, SHEETS, fields_digest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
HIGH_LIMIT = 1 << 27
LOW_LIMIT = 1 << 26
NORMAL = 1 << 52
MIN_EXPONENT = -1074
MAX_EXPONENT = 971
MODES = ('codec', 'transform', 'loader', 'base', 'audit', 'paths', 'full')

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
