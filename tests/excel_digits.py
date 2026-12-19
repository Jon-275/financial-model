"""Measure which doubles a spreadsheet host keeps: the sample, the files, the scoring and the receipt.

The question (``docs/development/excel-digits.md``): which doubles survive Excel for Mac's
cells, its saved text and its reopening, and does the exact transport of the parity
harness hold there. ``tests/excel_digits_mac.py`` runs the route in Excel, or in
LibreOffice in Excel's place; this module holds everything that needs no host.

States of one run (one output folder): ``absent`` (the folder must not exist and must be
outside the repository), ``prepared`` (the session files are written), ``probed`` (the
host opened the edge doubles alone), ``packaged`` (the test workbook holds the modules and,
written last, the exact text of every double), ``measured``, ``saved``, ``reopened``,
``done`` or ``failed`` (a receipt says which, with the step and the message) and
``timed-out`` (``timeout.json``; nothing is closed or removed).

Invariants, each with a test in ``tests/test_excel_digits.py``:

D1  For every channel and class, exact + moved + refused = the class count, and a done run
    has no missing, extra or repeated line. Every moved and refused value is listed.
D2  Every channel is compared with the sample double by its bits. Saved text is scored by
    ``float(text)``. No tolerance exists; ``-0`` and ``0`` differ.
D2a Every moved value is also counted as a cent flip or a dollar flip when the exact
    binary value rounds half-even to another cent or another dollar.
D3  Before the host starts, every ``Written!A`` cell holds the shortest exact text of its
    double. The modules are packaged first and the values written last.
D4  The transport channels M1, M7 and M6 are gated: one moved or refused value, or one
    wrong line of ``ParityCodec_ReadLines`` in a file whose lines end with LF or CRLF, and
    the receipt does not verify. A file with a line that ends with CR alone (``LONE_CR``) is
    measured and named, not gated: no writer of the harness ends a line that way, and Excel
    for Mac 16.118 does not split one (``line_limits`` says so in every table).
D5  The other channels are measured, not gated.
D7  ``verify`` recomputes every count, list, flip and digit histogram from the files saved
    beside the receipt. A receipt of an earlier commit verifies only when that commit is an
    ancestor of this one, its source digests are that commit's, and of those sources only
    this module (``RESCORED``) has changed since: the host then ran the files of this commit.
D6  A receipt from Excel verifies only when both macros read ``PrecisionAsDisplayed`` as
    off. Another host, which has no such property, may say it was not read.
D10 A phase over its budget does not verify. The budgets and the names of the phases come
    from the host's table (``timed``), never from the receipt.
"""

from __future__ import annotations

import math
import platform
import random
import struct
import sys
import time
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from fractions import Fraction
from functools import cache
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, copytree, ignore_patterns
from subprocess import SubprocessError, run
from typing import Any, Protocol
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import engine_fixture
import engine_parity as parity
from engine_fixture import bits, in_repository
from engine_state_mac import commit, digest, macos_build
from exact_cells import ExactCells
from xlsx_values import X, sheet_parts, write_values

EXCEL = 'Excel for Mac'
CLASSES = ('edge', 'sample', 'dollars', 'cents', 'engine17', 'grown', 'unit', 'tie')
COUNTS = {'edge': 29, 'sample': 1_972, 'dollars': 25_000, 'cents': 25_000, 'engine17': 25_000, 'grown': 25_000,
          'unit': 25_000, 'tie': 9_000}
TOTAL = 136_001
# The digest of the whole sample (``sample_digest``): a test holds it.
SAMPLE_DIGEST = 'b76312911b15fef3683ff135165b727179b25de54d9510d356d56443722f50f6'
# The largest yearly total of one-time expenses both engines admit (the owner's input-cap ruling).
EXPENSE_TOTAL_CAP = 8_000_000_000_000
INPUT_CAP = 1e12
WHOLE_LIMIT = float(1 << 53)
TIE_CENTRES = 1_000
TIE_REACH = 4
WORKBOOK = 'excel-digits.xlsm'
PROBE = 'edges-probe.xlsx'
SAVE1, SAVE2 = 'save1.xlsm', 'save2.xlsm'
SESSION = 'session'
MARKER = 'excel-digits-session.txt'
WRITTEN, SCRATCH, MARKER_SHEET = 'Written', 'Scratch', 'Marker'
MODULE = Path(__file__).with_name('ExcelDigits.bas')
CORE_SOURCES = (MODULE, Path(__file__))
# Recorded in a receipt by digest; neither digest is compared later. ParityCodec.bas is still compared, through the
# workbook: check_packaged requires the module the run's workbook holds to be the one this commit writes, comments
# included, so any edit to it makes the receipt stale until Excel runs again.
SHOWN_SOURCES = (ROOT / 'tools' / 'xlsx_values.py', ROOT / 'tools' / 'vba' / 'harness' / 'ParityCodec.bas')
LINES = tuple(f'line-{number}' for number in range(1, 9))
LF, CR, CRLF = b'\n', b'\r', b'\r\n'
LINE_ENDS = {'lf': (LF,) * 8, 'cr': (CR,) * 8, 'crlf': (CRLF,) * 8,
             'mixed': (LF, LF, CR, CR, CRLF, CRLF, LF, CR), 'nofinal': (*(CRLF,) * 7, b'')}
# The line-end files with a line that ends with CR alone: measured and named, never gated (D4).
LONE_CR = ('cr', 'mixed')
# The pinned source a later commit may change under a receipt: every figure it gives is recomputed (D7).
RESCORED = ('tests/excel_digits.py',)
TINY_KINDS = ('negative zero to zero', 'subnormal to zero', 'other')
PRINT_KEY = (1, 0, 2026, 1)
VALUE_CHANNELS = {'M1': 'back_transport.txt', 'M2': 'back_cells.txt', 'M3': 'back_opened.txt',
                  'M10': 'back_val.txt', 'M11': 'back_cdbl.txt', 'M5-written': 'back_reopened_written.txt',
                  'M5-scratch': 'back_reopened_scratch.txt'}
SAVED_CHANNELS = {'M4-written': WRITTEN, 'M4-scratch': SCRATCH}
GATED = ('M1', 'M7')
CHANNELS = ('M1', 'M7', 'M6', 'M2', 'M3', 'M10', 'M11', 'M4-written', 'M4-scratch', 'M5-written', 'M5-scratch', 'M4b')
PHASES = ('measure', 'readback')
SCORING_BUDGET = 30.0
WHOLE_BUDGET = 300.0
# Seconds a phase of an Excel run may take in a receipt that verifies (D10), by the phase's name before its number.
EXCEL_BUDGETS = {'probe': 30.0, 'open': 30.0, 'measure': 60.0, 'save': 30.0, 'close': 30.0, 'readback': 30.0}
EXCEL_PHASES = ('probe', 'open-1', 'measure', 'save-1', 'close-1', 'open-2', 'readback', 'save-2', 'close-2')
FULL_PRECISION = 'PrecisionAsDisplayed 0'
SHOWN = 200

Row = tuple[str, float]


def timed(names: Sequence[str], budgets: Mapping[str, float]) -> dict[str, float]:
    """The phases a done run times, in order, each with the seconds it may take (D10)."""
    return {**{name: budgets[name.split('-')[0]] for name in names}, 'scoring': SCORING_BUDGET, 'whole': WHOLE_BUDGET}


EXCEL_TIMED = timed(EXCEL_PHASES, EXCEL_BUDGETS)


class TimedOut(Exception):
    """An Apple event passed its limit: the host may still be working, so nothing is closed or removed."""

    def __init__(self, phase: str, seconds: float, pid: str | None) -> None:
        super().__init__(f'{phase} did not answer within its limit ({seconds:.0f} s).')
        self.phase, self.seconds, self.pid = phase, seconds, pid


class Host(Protocol):
    """Where the measurement runs: Excel for Mac, LibreOffice in its place, or a test's stand-in."""

    name: str
    budgets: Mapping[str, float]
    phase_names: tuple[str, ...]
    sources: tuple[Path, ...]
    phases: list[tuple[str, float]]
    same_process: bool

    def ready(self) -> None:
        """Refuse before anything is written when the host is not as a run needs it."""

    def session(self, out: Path) -> Path:
        """A new, empty folder the host can open files in."""

    def probe(self, workbook: Path) -> str:
        """Open and close the edge doubles alone; return the host's refusal, or nothing when it opened them."""

    def measure(self, workbook: Path, folder: Path) -> None:
        """Open the workbook, run ``ExcelDigits_Measure`` on the folder, save and close."""

    def readback(self, workbook: Path, folder: Path) -> None:
        """Open the saved workbook, run ``ExcelDigits_ReadBack`` on the folder, save again and close."""

    def build(self) -> str:
        """The host's build."""

    def discard(self, session: Path) -> None:
        """Remove the session folder."""


def needs_more_than(value: float, digits: int) -> bool:
    """True when no text of that many significant digits reads back as the value."""
    return float(f'{value:.{digits}g}') != value


def _random_bits(draw: random.Random, low: float, high: float) -> float:
    """A double of random mantissa bits and random sign with ``low <= |x| < high``."""
    while True:
        value = math.ldexp(1 + draw.getrandbits(52) / (1 << 52), draw.randint(math.frexp(low)[1] - 1,
                                                                             math.frexp(high)[1]))
        if low <= value < high:
            return value if draw.random() < 0.5 else -value


def _drawn(draw: random.Random, count: int, low: float, high: float, digits: int) -> list[float]:
    """``count`` random-bit doubles in the range that each need more than ``digits`` significant digits."""
    found: list[float] = []
    while len(found) < count:
        value = _random_bits(draw, low, high)
        if needs_more_than(value, digits):
            found.append(value)
    return found


@cache
def tie_centres() -> tuple[Fraction, ...]:
    """The centres of the ``tie`` class: a whole number of cents plus half a cent, from $1e6 to $1e14."""
    draw = random.Random(2028)
    centres = []
    for _ in range(TIE_CENTRES):
        size = draw.uniform(1.0, 10.0) * 10 ** draw.randint(6, 13)
        centre = Fraction(int(size * 100), 100) + Fraction(5, 1000)
        centres.append(centre if draw.random() < 0.5 else -centre)
    return tuple(centres)


@cache
def sample() -> tuple[Row, ...]:
    """The fixed, fictional test doubles, each with its class, in the order every file holds them.

    No value passes through the host's ``exp``, ``log`` or ``pow``: every step is a seeded
    draw, a correctly rounded product or an exact scaling, so the digest is the same on every machine.
    """
    first = parity.sample_values(COUNTS['edge'] + COUNTS['sample'], 2026)
    rows: list[Row] = [('edge', value) for value in first[:COUNTS['edge']]]
    rows.extend(('sample', value) for value in first[COUNTS['edge']:])
    draw = random.Random(2027)
    rows.extend(('dollars', float(draw.randint(-EXPENSE_TOTAL_CAP, EXPENSE_TOTAL_CAP)))
                for _ in range(COUNTS['dollars']))
    rows.extend(('cents', round(draw.uniform(-1e10, 1e10), 2)) for _ in range(COUNTS['cents']))
    rows.extend(('engine17', value) for value in _drawn(draw, COUNTS['engine17'], 1e-9, INPUT_CAP, 15))
    half = COUNTS['grown'] // 2
    rows.extend(('grown', value) for value in _drawn(draw, half, INPUT_CAP, WHOLE_LIMIT, 15))
    grown = 0
    while grown < half:
        value = round(draw.uniform(1.0, 10.0) * 10 ** draw.randint(12, 15), 2)
        if INPUT_CAP <= value < WHOLE_LIMIT:
            rows.append(('grown', value if draw.random() < 0.5 else -value))
            grown += 1
    half = COUNTS['unit'] // 2
    rows.extend(('unit', value) for value in _drawn(draw, half, math.ldexp(1.0, -40), 2.0, 16))
    rows.extend(('unit', draw.uniform(-2.0, 2.0)) for _ in range(half))
    for centre in tie_centres():
        nearest = float(centre)
        for step in range(-TIE_REACH, TIE_REACH + 1):
            value = nearest
            for _ in range(abs(step)):
                value = math.nextafter(value, math.copysign(math.inf, step))
            rows.append(('tie', value))
    return tuple(rows)


def chosen(classes: Sequence[str] = CLASSES) -> list[Row]:
    """The sample rows of the named classes, in sample order. A value's index is its place here, from 1."""
    unknown = [name for name in classes if name not in CLASSES]
    if unknown or not classes:
        raise ValueError(f'Name classes from {", ".join(CLASSES)}: {", ".join(unknown) or "none given"}.')
    rows = [row for row in sample() if row[0] in classes]
    if len(rows) < 2:
        raise ValueError('A run needs at least two values.')
    return rows


def sample_digest(rows: Sequence[Row]) -> str:
    """One SHA-256 over the class and the bits of every row."""
    return sha256(''.join(f'{name} {bits(value):016x}\n' for name, value in rows).encode('ascii')).hexdigest()


def line_end_files() -> dict[str, bytes]:
    """The five line-end files: the same eight lines, each file with its own bytes after each line."""
    return {f'ends-{name}.txt': b''.join(line.encode('ascii') + end for line, end in zip(LINES, ends, strict=True))
            for name, ends in LINE_ENDS.items()}


def model_pieces(data: bytes) -> list[bytes]:
    """What Excel's ``Line Input`` is expected to return: it stops at CR only, and CRLF is one end."""
    pieces, start, at = [], 0, 0
    while at < len(data):
        if data[at:at + 1] == CR:
            pieces.append(data[start:at])
            at += 2 if data[at + 1:at + 2] == LF else 1
            start = at
        else:
            at += 1
    return [*pieces, data[start:]] if start < len(data) else pieces


def model_read_lines(data: bytes) -> list[bytes]:
    """What ``ParityCodec_ReadLines`` returns for those pieces: each split at LF, a CR at a line's end dropped."""
    lines: list[bytes] = []
    for piece in model_pieces(data):
        parts = piece.split(LF)
        if len(parts) > 1 and piece.endswith(LF):
            parts.pop()
        lines.extend(part[:-1] if part.endswith(CR) else part for part in parts)
    return lines


def class_ranges(rows: Sequence[Row]) -> list[tuple[str, int, int]]:
    """Each class of the rows with its first and last index."""
    ranges: list[tuple[str, int, int]] = []
    for index, (name, _) in enumerate(rows, start=1):
        if ranges and ranges[-1][0] == name:
            ranges[-1] = (name, ranges[-1][1], index)
        else:
            ranges.append((name, index, index))
    return ranges


def write_session(folder: Path, rows: Sequence[Row]) -> None:
    """Write the files the macros read: the values, their decimal text, the classes and the line-end files."""
    (folder / MARKER).write_text('tests/excel_digits_mac.py\n', encoding='ascii')
    engine_fixture.write_values(folder / 'values.txt', [value for _, value in rows])
    (folder / 'decimal.txt').write_text(''.join(f'{value!r}\n' for _, value in rows), encoding='ascii')
    (folder / 'classes.txt').write_text(''.join(f'class {name} {first} {last}\n'
                                                for name, first, last in class_ranges(rows)), encoding='ascii')
    for name, data in line_end_files().items():
        (folder / name).write_bytes(data)


def module_texts() -> dict[str, str]:
    """The two modules of the test workbook as reviewed: the exact codec and the measurement."""
    from vba_modules import HARNESS, sources

    return {'ParityCodec': sources(HARNESS)['ParityCodec'], 'ExcelDigits': MODULE.read_text(encoding='ascii')}


def saved_text(workbook: Path, sheet: str) -> dict[int, tuple[str, str | None]]:
    """The raw column A of a sheet as saved: by row, the cell's type (``n`` for a number) and its ``<v>`` text."""
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=True)
    with ZipFile(workbook) as archive:
        root = etree.fromstring(archive.read(sheet_parts(archive)[sheet]), parser)
    found: dict[int, tuple[str, str | None]] = {}
    for cell in root.iter(X + 'c'):
        address = cell.get('r', '')
        if address[:1] == 'A' and address[1:].isdigit():
            found[int(address[1:])] = (cell.get('t', 'n'), cell.findtext(X + 'v'))
    return found


def add_modules(source: Path, destination: Path) -> Path:
    """Copy an ``.xlsx`` as a macro workbook holding the two modules. Refused once the values are written."""
    from pyopenvba import ExcelFile
    from vba_installation import MACRO_TYPE, WORKBOOK_TYPE

    if saved_text(source, WRITTEN):
        raise ValueError('The modules are packaged first and the values written last: this workbook holds values.')
    with ZipFile(source) as original, ZipFile(destination, 'x', ZIP_DEFLATED, compresslevel=5) as output:
        for part in original.namelist():
            content = original.read(part)
            if part == '[Content_Types].xml':
                if content.count(WORKBOOK_TYPE.encode('ascii')) != 1:
                    raise ValueError('Expected an ordinary Excel workbook.')
                content = content.replace(WORKBOOK_TYPE.encode('ascii'), MACRO_TYPE.encode('ascii'))
            output.writestr(part, content)
    with ExcelFile(destination) as book:
        project = book.add_vba_project()
        for name, text in module_texts().items():
            project.add_module(name, f'Attribute VB_Name = "{name}"\n{text}'.replace('\n', '\r\n'))
        book.save()
    return destination


def package(folder: Path, rows: Sequence[Row], *, left_out: Collection[int] = ()) -> Path:
    """Build the test workbook: three sheets, the modules, and last the exact text of every value in ``Written!A``."""
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = WRITTEN
    book.create_sheet(SCRATCH)
    book.create_sheet(MARKER_SHEET)
    book.save(folder / 'shell.xlsx')
    book.close()
    shell = add_modules(folder / 'shell.xlsx', folder / 'shell.xlsm')
    write_values(shell, folder / WORKBOOK, {WRITTEN: {f'A{index}': value for index, (_, value)
                                                      in enumerate(rows, start=1) if index not in left_out}},
                 numbers=ExactCells())
    (folder / 'shell.xlsx').unlink()
    shell.unlink()
    return folder / WORKBOOK


def probe_workbook(folder: Path, rows: Sequence[Row]) -> Path:
    """A workbook without macros that holds the edge doubles alone (or, with none chosen, the first value)."""
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = WRITTEN
    book.save(folder / 'probe-shell.xlsx')
    book.close()
    edges = edge_indexes(rows) or [1]
    write_values(folder / 'probe-shell.xlsx', folder / PROBE, {WRITTEN: {f'A{index}': rows[index - 1][1]
                                                                          for index in edges}}, numbers=ExactCells())
    (folder / 'probe-shell.xlsx').unlink()
    return folder / PROBE


def edge_indexes(rows: Sequence[Row]) -> list[int]:
    """The indexes of the edge doubles."""
    return [index for index, (name, _) in enumerate(rows, start=1) if name == 'edge']


def packaged_modules(workbook: Path) -> dict[str, str]:
    """The standard modules a workbook holds, as source text with LF line ends and no name line."""
    from engine_facts_mac import packaged_sources

    return packaged_sources(workbook)


def check_packaged(workbook: Path, rows: Sequence[Row], left_out: Collection[int] = ()) -> list[str]:
    """What is wrong with a packaged workbook before a host opens it; an empty list when nothing is (D3, D6)."""
    problems: list[str] = []
    held = saved_text(workbook, WRITTEN)
    wanted = {index: ('n', repr(value)) for index, (_, value) in enumerate(rows, start=1) if index not in left_out}
    if held != wanted:
        wrong = sorted(index for index in held.keys() | wanted.keys() if held.get(index) != wanted.get(index))
        problems.append(f'{len(wrong)} cells of {WRITTEN}!A do not hold the shortest exact text of their value, '
                        f'the first at row {wrong[0]}.')
    from vba_installation import MACRO_TYPE

    with ZipFile(workbook) as archive:
        book = etree.fromstring(archive.read('xl/workbook.xml'))
        types = etree.fromstring(archive.read('[Content_Types].xml'))
    main = types.find("{*}Override[@PartName='/xl/workbook.xml']")
    if main is None or main.get('ContentType') != MACRO_TYPE:
        problems.append('The workbook is not typed as a macro workbook, so Excel would not open it as one.')
    if any(calc.get('fullPrecision') in ('0', 'false') for calc in book.iter(X + 'calcPr')):
        problems.append('The workbook sets precision as displayed (fullPrecision="0").')
    packaged = packaged_modules(workbook)
    for name, text in module_texts().items():
        if packaged.get(name) != text:
            problems.append(f'The workbook does not hold the module {name} as this commit writes it.')
    return problems


def ordinal(value: float) -> int:
    """A double's place among the doubles, so the distance of two is a count of units in the last place."""
    raw = bits(value)
    return raw if raw < 1 << 63 else (1 << 63) - raw


def rounded(value: float, step: str) -> Decimal:
    """The exact binary value rounded half-even to the step: ``0.01`` for cents, ``1`` for dollars."""
    with localcontext() as context:
        context.prec = 400
        return Decimal(value).quantize(Decimal(step), rounding=ROUND_HALF_EVEN)


def significant_digits(text: str) -> int:
    """How many significant digits a decimal text shows: trailing zeros and the exponent do not count."""
    digits = ''.join(str(digit) for digit in Decimal(text).as_tuple().digits).strip('0')
    return len(digits) or 1


def is_shortest(text: str, value: float) -> bool:
    """True when the text reads back as the value and shows no more digits than the shortest text that does."""
    return bits(float(text)) == bits(value) and significant_digits(text) == significant_digits(repr(value))


def read_back(path: Path, total: int) -> tuple[dict[int, float | str], dict[str, int]]:
    """A back file as the value (or the refusal) of each index, and how many lines are missing, extra or repeated.

    A line is ``index v sign high low exponent`` for a number, ``index r number`` for an
    error the host raised and ``index t type`` for a cell that held no number. The first
    line of an index counts; a line that cannot be read is a refusal.
    """
    found: dict[int, float | str] = {}
    lost = {'missing': 0, 'extra': 0, 'repeated': 0}
    for row in path.read_text(encoding='ascii').splitlines() if path.is_file() else []:
        tokens = row.split(' ')
        if not tokens[0].isdigit() or not 1 <= int(tokens[0]) <= total:
            lost['extra'] += 1
        elif int(tokens[0]) in found:
            lost['repeated'] += 1
        elif tokens[1:2] == ['v']:
            try:
                found[int(tokens[0])] = engine_fixture.decode(tokens[2:])
            except ValueError:
                found[int(tokens[0])] = 'unreadable line'
        elif len(tokens) == 3 and tokens[1] in ('r', 't'):
            found[int(tokens[0])] = f'{"error" if tokens[1] == "r" else "cell type"} {tokens[2]}'
        else:
            found[int(tokens[0])] = 'unreadable line'
    lost['missing'] = total - len(found)
    return found, lost


def tally(rows: Sequence[Row], back: Mapping[int, float | str], lost: Mapping[str, int]) -> dict[str, Any]:
    """One value channel: the counts of each class, every moved and refused value, and each edge by itself."""
    classes = {name: {'n': 0, 'exact': 0, 'moved': 0, 'refused': 0, 'cent_flips': 0, 'dollar_flips': 0, 'max_ulp': 0}
               for name in dict.fromkeys(name for name, _ in rows)}
    moved: list[str] = []
    refused: list[str] = []
    edges: dict[str, str] = {}
    for index, (name, value) in enumerate(rows, start=1):
        count = classes[name]
        count['n'] += 1
        got = back.get(index)
        if got is None:
            state = 'missing'
        elif isinstance(got, str):
            count['refused'] += 1
            refused.append(f'{index} {name} {bits(value):016x} {got}')
            state = f'refused: {got}'
        elif bits(got) == bits(value):
            count['exact'] += 1
            state = 'exact'
        else:
            count['moved'] += 1
            cent, dollar = rounded(got, '0.01') != rounded(value, '0.01'), rounded(got, '1') != rounded(value, '1')
            count['cent_flips'] += cent
            count['dollar_flips'] += dollar
            count['max_ulp'] = max(count['max_ulp'], abs(ordinal(got) - ordinal(value)))
            moved.append(f'{index} {name} {bits(value):016x} {bits(got):016x}'
                         + (' cent' if cent else '') + (' dollar' if dollar else ''))
            state = f'moved to {got!r}'
        if name == 'edge':
            edges[f'{index} {value!r}'] = state
    return {'n': len(rows), **lost, 'classes': classes, 'moved': moved, 'refused': refused, 'edges': edges}


def score_top_words(rows: Sequence[Row], path: Path) -> dict[str, Any]:
    """M7: the top 32 bits VBA read for each value against Python's, as a signed 32-bit integer."""
    back: dict[int, float | str] = {}
    lost = {'missing': 0, 'extra': 0, 'repeated': 0}
    for row in path.read_text(encoding='ascii').splitlines() if path.is_file() else []:
        tokens = row.split(' ')
        if not tokens[0].isdigit() or not 1 <= int(tokens[0]) <= len(rows):
            lost['extra'] += 1
        elif int(tokens[0]) in back:
            lost['repeated'] += 1
        else:
            index = int(tokens[0])
            want = struct.unpack('<q', struct.pack('<d', rows[index - 1][1]))[0] >> 32
            back[index] = rows[index - 1][1] if tokens[1:] == ['v', str(want)] else f'top word {" ".join(tokens[1:])}'
    lost['missing'] = len(rows) - len(back)
    return tally(rows, back, lost)


def score_saved(rows: Sequence[Row], workbook: Path | None, sheet: str) -> dict[str, Any]:
    """M4: the text a save left in column A, scored by ``float(text)``, with its digits counted."""
    held = saved_text(workbook, sheet) if workbook is not None and workbook.is_file() else {}
    back: dict[int, float | str] = {}
    digits: Counter[str] = Counter()
    shortest = 0
    for index, (_, value) in enumerate(rows, start=1):
        kind, text = held.get(index, ('empty', None))
        try:
            number = float(text) if kind == 'n' and text is not None else None
            shown = significant_digits(text) if number is not None and text is not None else 0
        except (ValueError, InvalidOperation):
            number = None
        if number is None or text is None:
            back[index] = f'no number in the cell ({kind})'
            continue
        if not math.isfinite(number):
            back[index] = 'the text reads as no finite number'
            continue
        back[index] = number
        digits['more' if shown > 17 else str(shown)] += 1
        shortest += is_shortest(text, value)
    extra = sum(index > len(rows) for index in held)
    found = tally(rows, back, {'missing': 0, 'extra': extra, 'repeated': 0})
    return {**found, 'digits': {key: digits[key] for key in sorted(digits, key=lambda key: (len(key), key))},
            'shortest': shortest}


def score_lines(rows: Sequence[Row], folder: Path) -> dict[str, Any]:
    """M6: what ``ParityCodec_ReadLines`` returned for each line-end file, the raw pieces, and ``Print #``'s end."""
    pieces: dict[str, list[list[object]]] = {name: [] for name in LINE_ENDS}
    lines: dict[str, list[str]] = {name: [] for name in LINE_ENDS}
    ends = folder / 'ends.txt'
    for row in ends.read_text(encoding='ascii').splitlines() if ends.is_file() else []:
        tokens = row.split(' ')
        if tokens[0] == 'piece' and len(tokens) in (4, 5) and tokens[1] in pieces:
            pieces[tokens[1]].append([int(tokens[3]), unquote(tokens[4] if len(tokens) == 5 else '')])
        elif tokens[0] == 'line' and len(tokens) in (3, 4) and tokens[1] in lines:
            lines[tokens[1]].append(unquote(tokens[3] if len(tokens) == 4 else ''))
    files = {}
    for name, data in ((name, line_end_files()[f'ends-{name}.txt']) for name in LINE_ENDS):
        expected = [[len(piece), piece.decode('ascii')] for piece in model_pieces(data)]
        files[name] = {'lines_exact': lines[name] == list(LINES), 'lines': lines[name], 'pieces': pieces[name],
                       'pieces_as_expected': pieces[name] == expected, 'pieces_expected': len(expected)}
    printed = folder / 'print-end.bin'
    data = printed.read_bytes() if printed.is_file() else b''
    line = engine_fixture.ledger_line(PRINT_KEY, rows[0][1]).rstrip('\n').encode('ascii')
    end = data[len(line):] if data.startswith(line) else data
    names = {LF: 'LF', CR: 'CR', CRLF: 'CRLF'}
    try:
        read = engine_fixture.read_ledger(printed, ['one'])[0] if printed.is_file() else {}
        read_exact = list(read) == [PRINT_KEY] and bits(read[PRINT_KEY]) == bits(rows[0][1])
    except (ValueError, UnicodeDecodeError):
        read_exact = False
    return {'files': files, 'print_end': names.get(end, 'bytes ' + (data.hex() or 'none')),
            'print_line_read': read_exact,
            'exact': read_exact and all(entry['lines_exact'] for entry in files.values())}


def score(rows: Sequence[Row], folder: Path, save1: Path | None, save2: Path | None) -> dict[str, Any]:
    """Every channel of one run, from the files the macros and the saves left."""
    channels: dict[str, Any] = {}
    backs = {}
    for name, file in VALUE_CHANNELS.items():
        backs[name], lost = read_back(folder / file, len(rows))
        channels[name] = tally(rows, backs[name], lost)
    channels['M7'] = score_top_words(rows, folder / 'topword.txt')
    channels['M6'] = score_lines(rows, folder)
    channels['M11']['differs_from_val'] = sum(
        (bits(one) if isinstance(one, float) else one) != (bits(other) if isinstance(other, float) else other)
        for one, other in ((backs['M10'].get(index), backs['M11'].get(index)) for index in range(1, len(rows) + 1)))
    texts = {}
    for name, sheet in SAVED_CHANNELS.items():
        channels[name] = score_saved(rows, save1, sheet)
        texts[sheet] = saved_text(save1, sheet) if save1 is not None and save1.is_file() else {}
    for name, sheet in (('M5-written', WRITTEN), ('M5-scratch', SCRATCH)):
        own = with_text = 0
        for index, got in backs[name].items():
            kind, text = texts[sheet].get(index, ('empty', None))
            if kind == 'n' and text is not None and isinstance(got, float):
                with_text += 1
                own += bits(float(text)) == bits(got)
        channels[name]['own_text'] = {'cells': with_text, 'read_as_float_of_text': own}
    if save1 is None or save2 is None or not save1.is_file() or not save2.is_file():
        channels['M4b'] = {'rewritten': False, 'reason': 'no second save'}
    elif digest(save1) == digest(save2):
        channels['M4b'] = {'rewritten': False, 'reason': 'the second save has the bytes of the first'}
    else:
        channels['M4b'] = {'rewritten': True, **{f'{sheet.lower()}_changed': sum(
            texts[sheet].get(index) != after.get(index) for index in texts[sheet].keys() | after.keys())
            for sheet, after in ((sheet, saved_text(save2, sheet)) for sheet in (WRITTEN, SCRATCH))}}
    return {name: channels[name] for name in CHANNELS}


def read_line(path: Path) -> str:
    """A file's text without its line end, or empty when there is no file."""
    return path.read_text(encoding='ascii', errors='replace').strip() if path.is_file() else ''


def user_locale() -> str:
    """The user's locale as macOS holds it, or ``unknown``."""
    try:
        return run(['/usr/bin/defaults', 'read', '-g', 'AppleLocale'], capture_output=True, text=True, timeout=10,
                   check=True).stdout.strip() or 'unknown'
    except (OSError, SubprocessError):
        return 'unknown'


def source_hashes(paths: Sequence[Path]) -> dict[str, str]:
    """The SHA-256 of each file, by its path in the repository."""
    return {path.resolve().relative_to(ROOT).as_posix(): digest(path) for path in paths}


def phase_state(folder: Path) -> dict[str, str]:
    """How each macro phase ended (``done``, ``failed`` or ``not run``), its error and what it read first."""
    state = {}
    for phase in PHASES:
        state[phase] = read_line(folder / f'{phase}-done.txt') or 'not run'
        state[f'{phase}_error'] = read_line(folder / f'{phase}-error.txt')
        state[f'{phase}_start'] = read_line(folder / f'{phase}-start.txt')
    return state


def refuse_out(out: Path) -> None:
    """Refuse an output folder that exists or lies in the repository, before anything is written."""
    if out.exists() or out.is_symlink():
        raise FileExistsError(f'Use a new evidence folder: {out} exists.')
    if in_repository(out):
        raise ValueError(f'Evidence is never written into the repository: {out}.')


def run_route(out: Path, host: Host, *, classes: Sequence[str] = CLASSES) -> dict[str, Any]:
    """Take one run from ``absent`` to ``done`` or ``failed`` on the host and return its receipt.

    A ``TimedOut`` is passed on after ``OUT/timeout.json`` is written: the session is then
    left as it is, because the host may still write there.
    """
    refuse_out(out)
    rows = chosen(classes)
    host.ready()
    began = time.monotonic()
    out.mkdir(parents=True)
    session = host.session(out)
    step, detail, refusal = 'prepare', '', ''
    left_out: list[int] = []
    try:
        write_session(session, rows)
        step = 'probe'
        refusal = host.probe(probe_workbook(session, rows))
        left_out = edge_indexes(rows) if refusal else []
        step = 'package'
        workbook = package(session, rows, left_out=left_out)
        problems = check_packaged(workbook, rows, left_out)
        if problems:
            raise ValueError(' '.join(problems))
        copyfile(workbook, out / WORKBOOK)
        for step, action, kept in (('measure', host.measure, SAVE1), ('readback', host.readback, SAVE2)):
            action(workbook, session)
            copyfile(workbook, out / kept)
            if read_line(session / f'{step}-done.txt') != 'done':
                raise ValueError(f'The macro of the {step} phase did not finish: '
                                 f'{read_line(session / f"{step}-error.txt") or "no done-file"}')
        step = 'done'
    except TimedOut as late:
        import json
        (out / 'timeout.json').write_text(json.dumps({
            'phase': late.phase, 'session': str(session), 'pid': late.pid, 'seconds': round(late.seconds, 1),
            'next': 'Quit Excel, then run --clear-stale on this folder and start again with a new folder.',
        }, indent=2) + '\n', encoding='utf-8')
        raise
    except (SubprocessError, OSError, ValueError) as error:
        detail = f'{type(error).__name__}: {error}'
    copytree(session, out / SESSION, ignore=ignore_patterns('*.xlsm', '*.xlsx'))
    host.discard(session)
    scoring = time.monotonic()
    channels = score(rows, out / SESSION, out / SAVE1, out / SAVE2)
    now = time.monotonic()
    phases = [*host.phases, ('scoring', now - scoring), ('whole', now - began)]
    budgets = timed(host.phase_names, host.budgets)
    return {
        'commit': commit(), 'host': host.name, 'host_build': host.build() if step != 'prepare' else '',
        'macos_build': macos_build(), 'architecture': platform.machine(), 'locale': user_locale(),
        'classes': list(classes), 'values': len(rows), 'sample': sample_digest(rows),
        'sources': source_hashes((*CORE_SOURCES, *host.sources)), 'shown': source_hashes(SHOWN_SOURCES),
        'probe': f'refused: {refusal}' if refusal else 'opened', 'left_out': len(left_out),
        'same_process': host.same_process, 'files': saved_digests(out),
        'outcome': 'done' if step == 'done' else 'failed', 'step': step, 'detail': detail,
        'macros': phase_state(out / SESSION), 'fallbacks': read_line(out / SESSION / 'fallback.txt').splitlines(),
        'phases': [{'name': name, 'seconds': round(seconds, 1), 'budget': budgets.get(name)}
                   for name, seconds in phases],
        'channels': channels,
    }


def saved_digests(out: Path) -> dict[str, str]:
    """The SHA-256 of the packaged workbook and of each saved copy beside a receipt; empty for one not there."""
    return {name: digest(out / name) if (out / name).is_file() else '' for name in (WORKBOOK, SAVE1, SAVE2)}


def identity_problems(name: str, channel: Mapping[str, Any]) -> list[str]:
    """Where one value channel breaks the completeness identity D1; an empty list when it holds."""
    problems = [f'{name}: {channel[count]} values {count}.' for count in ('missing', 'extra', 'repeated')
                if channel.get(count) != 0]
    classes = channel.get('classes', {})
    for label, count in classes.items():
        if count['exact'] + count['moved'] + count['refused'] != count['n']:
            problems.append(f'{name}: exact, moved and refused do not add up to the {count["n"]} values of {label}.')
    if sum(count['n'] for count in classes.values()) != channel.get('n'):
        problems.append(f'{name}: the classes do not add up to the {channel.get("n")} values of the channel.')
    return problems


def line_limits(lines: Mapping[str, Any]) -> list[str]:
    """The named limit of M6, not gated: the files ending a line with CR alone that came back as other lines."""
    wrong = [f'ends-{name}.txt' for name in LONE_CR if not lines['files'][name]['lines_exact']]
    if not wrong:
        return []
    return [f'M6 limit, named and not gated: ParityCodec_ReadLines did not return the eight lines of '
            f'{" and ".join(wrong)} ({len(wrong)} of {len(LONE_CR)} files that end a line with CR alone). No writer '
            'of the harness ends a line with CR alone.']


def gate_problems(channels: Mapping[str, Any]) -> list[str]:
    """What the gated transport channels break (D4); an empty list when M1, M7 and M6 are exact.

    M6 gates the files whose lines end with LF or CRLF; ``line_limits`` names the others.
    """
    problems = []
    for name in GATED:
        classes = channels[name]['classes'].values()
        moved, refused = (sum(count[kind] for count in classes) for kind in ('moved', 'refused'))
        if moved or refused:
            problems.append(f'{name} is gated: {moved} values moved and {refused} were refused.')
    lines = channels['M6']
    gated = [name for name in lines['files'] if name not in LONE_CR]
    wrong = [name for name in gated if not lines['files'][name]['lines_exact']]
    if wrong:
        problems.append(f'M6 is gated: ParityCodec_ReadLines did not return the eight lines of ends-{wrong[0]}.txt '
                        f'({len(wrong)} of the {len(gated)} files with LF or CRLF line ends).')
    if not lines['print_line_read']:
        problems.append("M6 is gated: Python's ledger reader did not return the line Print # wrote.")
    return problems


def budget_problems(phases: object, budgets: Mapping[str, float]) -> list[str]:
    """Where the timed phases are not the host's, state another budget than the host's table, or pass it (D10)."""
    if not isinstance(phases, list) or not phases or not all(isinstance(phase, dict) for phase in phases):
        return ['The receipt times no phase.']
    names = [str(phase.get('name')) for phase in phases]
    problems = []
    if names != list(budgets):
        problems.append(f'The receipt times the phases {", ".join(names)}, not {", ".join(budgets)}.')
    for phase in phases:
        name, seconds, budget = phase.get('name'), phase.get('seconds'), budgets.get(str(phase.get('name')))
        if name in budgets and phase.get('budget') != budget:
            problems.append(f'The receipt gives the phase {name} a budget of {phase.get("budget")} s, not {budget} s.')
        elif budget is None or not isinstance(seconds, (int, float)) or seconds > budget:
            problems.append(f'The phase {name} took {seconds} s, over its budget of {budget} s.')
    return problems


def full_precision(start: str, host: str) -> bool:
    """True when a macro's start line says it found full precision (D6).

    Excel has to say ``PrecisionAsDisplayed 0``. Another host has no such property, so there
    the line may also say it was not read, with the error number the host raised.
    """
    words = start.split(' ')
    return start == FULL_PRECISION or (host != EXCEL and len(words) == 3 and words[2].isdigit()
                                       and words[:2] == ['PrecisionAsDisplayed', 'unread'])


def is_ancestor(revision: str) -> bool:
    """True when the named commit is this checkout's commit or one before it."""
    return len(revision) == 40 and set(revision) <= set('0123456789abcdef') and run(
        ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', revision, 'HEAD'], capture_output=True,
        check=False).returncode == 0


def hashes_at(revision: str, paths: Sequence[str]) -> dict[str, str]:
    """The SHA-256 each file had at a commit, by its path in the repository; empty for a file not there."""
    found = {}
    for path in paths:
        shown = run(['git', '-C', str(ROOT), 'show', f'{revision}:{path}'], capture_output=True, check=False)
        found[path] = sha256(shown.stdout).hexdigest() if shown.returncode == 0 else ''
    return found


def source_problems(found: Mapping[str, Any], sources: Sequence[Path]) -> list[str]:
    """Why a receipt is not for the files of this commit; an empty list when it is (D7).

    A receipt of this commit names this checkout's files. A receipt of an earlier commit
    names that commit's files, and of them only ``RESCORED`` may have changed since.
    """
    now = source_hashes((*CORE_SOURCES, *sources))
    said = found.get('commit')
    differ = ['The module, the scoring, the driver or its script differ from the ones the receipt was written for.']
    if said == commit():
        return [] if found.get('sources') == now else differ
    if not isinstance(said, str) or not is_ancestor(said):
        return [f'The receipt is for commit {said}, not this one.']
    then = hashes_at(said, list(now))
    if found.get('sources') != then:
        return differ
    changed = [path for path in now if now[path] != then[path] and path not in RESCORED]
    return [f'The host ran another {", ".join(changed)} at the receipt\'s commit {said[:8]} than this one: run '
            'again.'] if changed else []


def verify(found: Mapping[str, Any], out: Path, *, host: str = EXCEL, classes: Sequence[str] = CLASSES,
           sources: Sequence[Path] = (), budgets: Mapping[str, float] = EXCEL_TIMED) -> list[str]:
    """What is wrong with a receipt and the files beside it, for this commit; an empty list when nothing is.

    ``budgets`` is the host's own table of timed phases (``timed``): Excel's unless another is given.
    """
    problems: list[str] = []
    rows = chosen(classes)
    if found.get('host') != host:
        problems.append(f'The receipt is from {found.get("host")}, not {host}.')
    problems.extend(source_problems(found, sources))
    if (found.get('classes'), found.get('values'), found.get('sample')) != (list(classes), len(rows),
                                                                             sample_digest(rows)):
        problems.append(f'The receipt is not for the {len(rows)} values of the classes {", ".join(classes)}.')
    if found.get('outcome') != 'done' or found.get('detail') != '':
        problems.append(f'The run did not finish done: {found.get("outcome")} at {found.get("step")}: '
                        f'{found.get("detail")}')
    if found.get('same_process') is not True:
        problems.append('The run did not stay in one host process.')
    for name in ('host_build', 'macos_build', 'architecture', 'locale'):
        if not found.get(name):
            problems.append(f'The receipt names no {name}.')
    problems.extend(budget_problems(found.get('phases'), budgets))
    if not (out / SESSION).is_dir():
        return [*problems, f'The evidence folder holds no {SESSION} folder beside the receipt.']
    if found.get('files') != saved_digests(out) or not all(saved_digests(out).values()):
        problems.append('The packaged workbook or a saved copy is not the one the receipt names.')
    macros = phase_state(out / SESSION)
    if found.get('macros') != macros or any(macros[phase] != 'done' for phase in PHASES):
        problems.append('The saved run files do not say both macros finished as the receipt says.')
    elif not all(full_precision(macros[f'{phase}_start'], host) for phase in PHASES):
        problems.append('A macro did not find full precision: set precision as displayed is on, or was not read.')
    left_out = edge_indexes(rows) if str(found.get('probe')).startswith('refused') else []
    if found.get('left_out') != len(left_out):
        problems.append('The receipt does not leave out the edges its probe refused.')
    if (out / WORKBOOK).is_file():
        problems.extend(check_packaged(out / WORKBOOK, rows, left_out))
    recomputed = score(rows, out / SESSION, out / SAVE1, out / SAVE2)
    stated = found.get('channels') if isinstance(found.get('channels'), dict) else {}
    differing = [name for name in CHANNELS if stated.get(name) != recomputed[name]]
    if differing:
        problems.append('The saved files give other counts, lists, flips or digits than the receipt for: '
                        + ', '.join(differing) + '.')
    if found.get('fallbacks') != read_line(out / SESSION / 'fallback.txt').splitlines():
        problems.append('The saved files name other block-write fallbacks than the receipt.')
    for name in (*VALUE_CHANNELS, 'M7', *SAVED_CHANNELS):
        problems.extend(identity_problems(name, recomputed[name]))
    problems.extend(gate_problems(recomputed))
    return problems


def is_tiny(value: float) -> bool:
    """True for negative zero and for a subnormal number: what a host may hold as zero."""
    return bits(value) == 1 << 63 or 0 < abs(value) < sys.float_info.min


def moved_kinds(moved: Sequence[str]) -> dict[str, int]:
    """Every row of a moved list as one of ``TINY_KINDS``, counted: what moved, and whether it moved to zero."""
    kinds = dict.fromkeys(TINY_KINDS, 0)
    for row in moved:
        want, got = (int(word, 16) for word in row.split(' ')[2:4])
        tiny = want == 1 << 63 or (want & 0x7FF0000000000000 == 0 and want & 0x000FFFFFFFFFFFFF != 0)
        kinds['other' if got != 0 or not tiny else TINY_KINDS[want != 1 << 63]] += 1
    return kinds


def summary(found: Mapping[str, Any]) -> dict[str, Any]:
    """A receipt as the evidence the record is held to: every count, and at most ``SHOWN`` of each list.

    Each moved list is also counted whole by kind (``moved_kinds``), with whether it is
    exactly the sample's negative zero and subnormal numbers (``moved_is_every_tiny``) and
    the first channel that moved the same values (``moved_like``), so a list cut to
    ``SHOWN`` rows hides nothing. ``verified_at`` and ``scoring`` name the commit and the
    copy of this module that made the summary.
    """
    channels: dict[str, Any] = {}
    tiny = {index for index, (_, value) in enumerate(chosen(found['classes']), start=1) if is_tiny(value)}
    for name, channel in found['channels'].items():
        channels[name] = dict(channel)
        for kind in ('moved', 'refused'):
            if kind in channel:
                channels[name][kind] = channel[kind][:SHOWN]
                channels[name][f'{kind}_total'] = len(channel[kind])
        if 'moved' in channel:
            channels[name]['moved_kinds'] = moved_kinds(channel['moved'])
            channels[name]['moved_is_every_tiny'] = {int(row.split(' ')[0]) for row in channel['moved']} == tiny
            channels[name]['moved_like'] = next(other for other, earlier in found['channels'].items()
                                                if earlier.get('moved') == channel['moved'])
    return {**{key: value for key, value in found.items() if key != 'channels'}, 'state': 'measured',
            'verified_at': commit(), 'scoring': source_hashes([Path(__file__)]), 'tiny_values': len(tiny),
            'channels': channels}


def verify_summary(evidence: Mapping[str, Any], *, host: str = EXCEL, classes: Sequence[str] = CLASSES,
                   budgets: Mapping[str, float] = EXCEL_TIMED) -> list[str]:
    """What is wrong with a summary as evidence of a verified run; an empty list when nothing is."""
    problems: list[str] = []
    if evidence.get('state') != 'measured':
        return ['The evidence is not a measurement.']
    if evidence.get('host') != host or evidence.get('outcome') != 'done' or evidence.get('detail') != '':
        problems.append(f'The evidence is not a done run in {host}.')
    if evidence.get('classes') != list(classes):
        problems.append(f'The evidence is not for the classes {", ".join(classes)}.')
    problems.extend(budget_problems(evidence.get('phases'), budgets))
    channels = evidence.get('channels')
    if not isinstance(channels, dict) or list(channels) != list(CHANNELS):
        return [*problems, f'The evidence does not hold the {len(CHANNELS)} channels in order.']
    for name in (*VALUE_CHANNELS, 'M7', *SAVED_CHANNELS):
        channel = channels[name]
        problems.extend(identity_problems(name, channel))
        for kind in ('moved', 'refused'):
            total = sum(count[kind] for count in channel['classes'].values())
            if channel.get(f'{kind}_total') != total or len(channel.get(kind, ())) != min(total, SHOWN):
                problems.append(f'{name}: the list of {kind} values does not match its count of {total}.')
        kinds = channel.get('moved_kinds')
        if not isinstance(kinds, dict) or list(kinds) != list(TINY_KINDS) or sum(kinds.values()) != sum(
                count['moved'] for count in channel['classes'].values()):
            problems.append(f'{name}: the kinds of moved values do not add up to its count of moved values.')
    return [*problems, *gate_problems(channels)]


def table(found: Mapping[str, Any]) -> str:
    """A receipt or its summary as the lines for the pull request: one line a channel, no figure left out."""
    rows = [f'Commit `{found["commit"]}`, {found["host"]} {found["host_build"]}, macOS {found["macos_build"]}, '
            f'{found["architecture"]}, locale {found["locale"]}. Run: {found["outcome"]}'
            f'{" at " + found["step"] + " (" + found["detail"] + ")" if found["detail"] else ""}. Probe: '
            f'{found["probe"]}. {found["values"]} values of {len(found["classes"])} classes.']
    for name, channel in found['channels'].items():
        if 'classes' in channel:
            counts = channel['classes'].values()
            total = {kind: sum(count[kind] for count in counts)
                     for kind in ('exact', 'moved', 'refused', 'cent_flips', 'dollar_flips')}
            rows.append(f'{name}: {total["exact"]} of {channel["n"]} exact, {total["moved"]} moved '
                        f'({total["cent_flips"]} cent flips, {total["dollar_flips"]} dollar flips), '
                        f'{total["refused"]} refused, {channel["missing"]} missing, {channel["extra"]} extra, '
                        f'{channel["repeated"]} repeated.'
                        + (f' Digits: {channel["digits"]}; shortest text: {channel["shortest"]}.'
                           if 'digits' in channel else ''))
        elif name == 'M6':
            wrong = sum(not entry['lines_exact'] for entry in channel['files'].values())
            pieces = sum(not entry['pieces_as_expected'] for entry in channel['files'].values())
            rows.append(f'M6: ReadLines exact for {len(channel["files"]) - wrong} of {len(channel["files"])} files; '
                        f'raw pieces as expected for {len(channel["files"]) - pieces}; Print # ends a line with '
                        f'{channel["print_end"]}; Python read it back: {channel["print_line_read"]}.')
            rows.extend(line_limits(channel))
        else:
            rows.append(f'M4b: {channel}.')
    rows.append('Phases: ' + ', '.join(f'{phase["name"]} {phase["seconds"]} s of {phase["budget"]} s'
                                       for phase in found['phases']) + '.')
    return '\n'.join(rows) + '\n'
