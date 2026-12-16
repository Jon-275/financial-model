"""Build the fictional fixture workbook the engine skeleton is proven on.

The product workbook does not carry the engine until its cutover unit. This fixture has
the parts the Runner, the Writer and the sheet reader touch, and nothing else:

- ``Engine_Inputs``: typed inputs in named blocks ``Engine_In_<Block>``, and one context
  segment per driving input (the banner mechanism of ``tools/native_capture.py``), with a
  marker for each kind of cell the sheet reader tells apart (``SEGMENT_BRANCHES``);
- ``Engine_State``: the engine version, the live context, the two stored contexts, the two
  status formulas and the banner;
- eleven value-only ledger sheets, each with one named range ``Engine_Out_<Sheet>``.

Every sheet is protected by ``tools/workbook_protection.py``; only the typed inputs are
unlocked. The stub kernel (``tools/vba/engine/EngineKernel.bas``) fills each ledger with
whole numbers derived from the inputs. ``stub_*`` below is the same arithmetic in Python,
so every expected cell is known. All data is fictional.

Two variants are deliberately faulty workbooks, each for one state case (``VARIANTS``):
one whose base status formula never shows ``current``, so the Writer's check of its own
write must refuse it, and one with a formula inside a result range, which the Writer
must refuse before it changes anything.
"""

from __future__ import annotations

import math
from datetime import date
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl import Workbook
from openpyxl.utils.cell import get_column_letter
from openpyxl.workbook.defined_name import DefinedName

import workbook_protection
from package_macro import package_macro
from xlsx_read import Workbook as SavedWorkbook
from xlsx_values import X, sheet_parts

ENTRY_SHEET = 'Engine_Inputs'
STATE_SHEET = 'Engine_State'
CONTEXT_PREFIX = 'engine-context-v1|'
RUN_BASE, RUN_MARKET, RUN_VIEW = 1, 2, 3
PATH_FIELDS = 4
SAMPLE_ROWS = 2001

Input = float | int | str | bool | None
Cells = dict[tuple[str, str], tuple[object, str | None]]


@dataclass(frozen=True)
class Ledger:
    """One value-only ledger sheet: its 1-based index in the Writer, its size and who writes it."""

    index: int
    sheet: str
    rows: int
    columns: int
    run: int

    @property
    def name(self) -> str:
        """The named range the Writer assigns."""
        return 'Engine_Out_' + self.sheet.replace(' ', '_')

    def addresses(self) -> list[list[str]]:
        """The cell addresses of the range, row by row. Row 1 and column A hold labels."""
        return [[f'{get_column_letter(column + 1)}{row + 1}' for column in range(1, self.columns + 1)]
                for row in range(1, self.rows + 1)]

    @property
    def reference(self) -> str:
        """The range as an absolute reference."""
        cells = self.addresses()
        first, last = cells[0][0], cells[-1][-1]
        return f"'{self.sheet}'!${first[0]}${first[1:]}:${last[0]}${last[1:]}"


LEDGERS: tuple[Ledger, ...] = (
    Ledger(1, 'Projection', 6, 4, RUN_BASE), Ledger(2, 'Cash_Flow', 6, 3, RUN_BASE),
    Ledger(3, 'Healthcare', 6, 2, RUN_BASE), Ledger(4, 'Roth_Access', 6, 3, RUN_BASE),
    Ledger(5, 'Checks', 2, 2, RUN_BASE), Ledger(6, 'Year_Policy', 6, 2, RUN_BASE),
    Ledger(7, 'Funding_Detail', 6, 5, RUN_BASE), Ledger(8, 'Conversion Detail', 6, 2, RUN_BASE),
    Ledger(9, 'Risk_Data', 8, PATH_FIELDS, RUN_MARKET), Ledger(10, 'Funding_Path_Data', 3, 3, RUN_MARKET),
    Ledger(11, 'Path_Ledger', 6, 3, RUN_VIEW),
)
PLAN: tuple[tuple[str, Input], ...] = (
    ('Current age', 62), ('Annual spending', 48250.75), ('Growth rate', 0.045), ('Opening balance', 400000),
    ('Plan label', 'Fictional example'), ('Second owner', None), ('Roth conversions', True),
    ('Retirement year', 2031),
)
MARKET: tuple[tuple[str, Input], ...] = (('Market paths', 5), ('Random seed', 2026))
VIEW: tuple[tuple[str, Input], ...] = (('Path to view', 2),)
PLAN_ROW, MARKET_ROW, VIEW_ROW, SAMPLE_ROW = 2, 12, 16, 2
BLOCKS: dict[str, str] = {
    'Plan': f'$B${PLAN_ROW}:$B${PLAN_ROW + len(PLAN) - 1}',
    'Market': f'$B${MARKET_ROW}:$B${MARKET_ROW + len(MARKET) - 1}',
    'View': f'$B${VIEW_ROW}',
    'Samples': f'$E${SAMPLE_ROW}:$E${SAMPLE_ROW + SAMPLE_ROWS - 1}',
}
STATE_CELLS: dict[str, str] = {
    'Engine_Version': 'B1', 'Engine_LiveContext': 'B2', 'Engine_BaseContext': 'B3', 'Engine_MarketContext': 'B4',
    'Engine_BaseStatus': 'B5', 'Engine_MarketStatus': 'B6', 'Engine_Banner': 'B7',
}
STORED_CONTEXTS = ('Engine_BaseContext', 'Engine_MarketContext')
BANNER_NONE = 'Calculate the plan.'
BANNER_STALE = 'Results are out of date. Calculate.'
BASE_STATUS = '=IF(B3="","none",IF(EXACT(B3,B2),"current","stale"))'
MARKET_STATUS = '=IF(B4="","none",IF(AND(B5="current",EXACT(B4,B3)),"current","stale"))'
BANNER = f'=IF(B5="none","{BANNER_NONE}",IF(B5="stale","{BANNER_STALE}",""))'
# The context segment of one driving input. The sheet reader tells four kinds of cell apart
# (``ENGINE_CELL_*`` in ``EngineTypes.bas``; ``LoadCell`` in ``EngineSheetRead.bas``), and a result is
# current only for the inputs the reader loaded, so each kind has a branch and a marker of its own:
# the worksheet test, the kind, the marker and what follows the marker. A logical value never shares
# a segment with the text or the number that looks like it, and a blank cell never shares one with
# an empty text. The logical test comes before the number test because LibreOffice holds a logical
# value as a number. A text carries its length, so no text can pass for the end of its segment and
# the start of the next. A cell of no kind, which is a calculation error, makes the segment an
# error: the live context is then an error, and nothing shows as current.
SEGMENT_BRANCHES: tuple[tuple[str, str, str, str], ...] = (
    ('ISBLANK', 'ENGINE_CELL_BLANK', 'b', ''),
    ('ISLOGICAL', 'ENGINE_CELL_FLAG', 'l', '&IF({cell},1,0)'),
    ('ISNUMBER', 'ENGINE_CELL_NUMBER', 'n', '&TEXT({cell},"0.00000000000000E+00")'),
    ('ISTEXT', 'ENGINE_CELL_TEXT', 't', '&LEN({cell})&":"&{cell}'),
)
SEGMENT_ERROR, SEGMENT_END = 'NA()', '|'
STANDARD, NEVER_CURRENT, FORMULA_IN_LEDGER = '', 'status-never-current', 'formula-in-ledger'
VARIANTS = (STANDARD, NEVER_CURRENT, FORMULA_IN_LEDGER)
NEVER_CURRENT_STATUS = '=IF(B3="","none","stale")'
FORMULA_LEDGER, FORMULA_CELL, FORMULA_TEXT = 8, 'C3', '=1+1'


def segment_formula(cell: str) -> str:
    """The context segment of one input cell: one branch for each kind of cell, in ``SEGMENT_BRANCHES`` order."""
    text = SEGMENT_ERROR
    for test, _, marker, rest in reversed(SEGMENT_BRANCHES):
        text = f'IF({test}({cell}),"{marker}"{rest.format(cell=cell)},{text})'
    return f'={text}&"{SEGMENT_END}"'


def segment(value: Input) -> str:
    """What ``segment_formula`` shows for one cell value: the same branches, in Python.

    ``None`` is a blank cell and ``''`` a cell that holds an empty text. The Calc test compares
    this with what the workbook itself shows for a cell of every kind.
    """
    marker = {kind: mark for _, kind, mark, _ in SEGMENT_BRANCHES}
    if value is None:
        return f'{marker["ENGINE_CELL_BLANK"]}{SEGMENT_END}'
    if isinstance(value, bool):
        return f'{marker["ENGINE_CELL_FLAG"]}{int(value)}{SEGMENT_END}'
    if isinstance(value, str):
        return f'{marker["ENGINE_CELL_TEXT"]}{len(value)}:{value}{SEGMENT_END}'
    return f'{marker["ENGINE_CELL_NUMBER"]}{value:.14E}{SEGMENT_END}'


def engine_version() -> str:
    """The version constant declared in ``EngineTypes.bas``."""
    from vba_modules import ENGINE

    source = ENGINE[0].path.read_text(encoding='ascii')
    marker = 'Public Const ENGINE_VERSION As String = "'
    return source.split(marker, maxsplit=1)[1].split('"', maxsplit=1)[0]


def input_cells() -> dict[str, Input]:
    """Each typed input by its address on the entry sheet."""
    cells: dict[str, Input] = {}
    for first, block in ((PLAN_ROW, PLAN), (MARKET_ROW, MARKET), (VIEW_ROW, VIEW)):
        cells.update({f'B{first + offset}': value for offset, (_, value) in enumerate(block)})
    return cells


def _context_rows() -> list[int]:
    """The entry rows that drive a result: the plan and the market settings, not the path to view."""
    return [*range(PLAN_ROW, PLAN_ROW + len(PLAN)), *range(MARKET_ROW, MARKET_ROW + len(MARKET))]


def build_calculation_workbook(path: Path, *, version: str | None = None, variant: str = STANDARD,
                               inputs: Mapping[str, Input | date] | None = None) -> Path:
    """Write the unprotected fixture as an ordinary ``.xlsx`` with no stored result.

    ``inputs`` replaces typed inputs by address, each as the kind of cell its value is: a
    number, a text, a logical value, a blank or a date.
    """
    if variant not in VARIANTS:
        raise ValueError(f'Unknown fixture variant {variant!r}.')
    if inputs is not None and inputs.keys() - input_cells().keys():
        raise ValueError('Only a typed input can be replaced.')
    if any(isinstance(value, str) and value.startswith('=') for value in (inputs or {}).values()):
        raise ValueError('A replaced input is a value, not a formula.')
    book = Workbook()
    entry = book.active
    entry.title = ENTRY_SHEET
    entry.append(['Input', 'Value', 'Context segment', None, 'Sample numbers'])
    for first, block in ((PLAN_ROW, PLAN), (MARKET_ROW, MARKET), (VIEW_ROW, VIEW)):
        for offset, (label, value) in enumerate(block):
            entry[f'A{first + offset}'], entry[f'B{first + offset}'] = label, value
    for address, value in (inputs or {}).items():
        entry[address] = value
    for row in _context_rows():
        entry[f'C{row}'] = segment_formula(f'B{row}')
    state = book.create_sheet(STATE_SHEET)
    segments = '&'.join(f'{ENTRY_SHEET}!C{row}' for row in _context_rows())
    rows = (('Engine version', version or engine_version()), ('Live context', f'="{CONTEXT_PREFIX}"&B1&"|"&{segments}'),
            ('Stored base context', None), ('Stored market context', None),
            ('Base status', NEVER_CURRENT_STATUS if variant == NEVER_CURRENT else BASE_STATUS),
            ('Market status', MARKET_STATUS), ('Banner', BANNER), ('Projection total', '=SUM(Projection!B2:E7)'))
    for label, value in rows:
        state.append([label, value])
    for ledger in LEDGERS:
        sheet = book.create_sheet(ledger.sheet)
        sheet.append(['Row', *(f'Field {column}' for column in range(1, ledger.columns + 1))])
        for row in range(1, ledger.rows + 1):
            sheet[f'A{row + 1}'] = row
        if variant == FORMULA_IN_LEDGER and ledger.index == FORMULA_LEDGER:
            sheet[FORMULA_CELL] = FORMULA_TEXT
        book.defined_names[ledger.name] = DefinedName(ledger.name, attr_text=ledger.reference)
    for name, reference in BLOCKS.items():
        book.defined_names[f'Engine_In_{name}'] = DefinedName(f'Engine_In_{name}',
                                                               attr_text=f'{ENTRY_SHEET}!{reference}')
    for name, cell in STATE_CELLS.items():
        book.defined_names[name] = DefinedName(name, attr_text=f'{STATE_SHEET}!${cell[0]}${cell[1:]}')
    book.save(path)
    book.close()
    return path


def protect(source: Path, destination: Path) -> Path:
    """Protect every sheet as the product build does, leaving only the typed inputs unlocked."""
    entries = set(input_cells())
    with ZipFile(source) as original, ZipFile(destination, 'x', ZIP_DEFLATED, compresslevel=5) as output:
        styles = etree.fromstring(original.read('xl/styles.xml'))
        guard = workbook_protection.WorksheetProtection(styles)
        parts = sheet_parts(original)
        changed: dict[str, bytes] = {}
        with patch.object(workbook_protection, '_entry_cells',
                          lambda name, root: set(entries) if name == ENTRY_SHEET else set()):
            for name, part in parts.items():
                root = etree.fromstring(original.read(part))
                guard.apply(name, root)
                changed[part] = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
        changed['xl/styles.xml'] = etree.tostring(styles, encoding='UTF-8', xml_declaration=True, standalone=True)
        for part in original.namelist():
            output.writestr(part, changed.get(part, original.read(part)))
    return destination


def build_fixture(folder: Path, *, version: str | None = None, variant: str = STANDARD,
                  inputs: Mapping[str, Input | date] | None = None) -> Path:
    """Build the protected fixture and package it with the engine modules; return the ``.xlsm``."""
    folder.mkdir(parents=True, exist_ok=True)
    plain = build_calculation_workbook(folder / 'engine-fixture-plain.xlsx', version=version, variant=variant,
                                       inputs=inputs)
    guarded = protect(plain, folder / 'engine-fixture.xlsx')
    packaged = folder / 'engine-fixture.xlsm'
    package_macro(guarded, packaged, engine=True)
    return packaged


def stub_seed(plan: Sequence[Input] | None = None) -> float:
    """The stub kernel's seed: each plan number rounded down, a true flag as one, added in block order."""
    values = [value for _, value in PLAN] if plan is None else plan
    total = 0.0
    for value in values:
        if isinstance(value, bool):
            total += 1.0 if value else 0.0
        elif isinstance(value, (int, float)):
            total += math.floor(value)
    return total


def stub_ledger(ledger: Ledger, path: int = 0, *, seed: float | None = None, rows: int | None = None) -> list[list[float]]:
    """The values ``EngineKernel_FillLedger`` writes for one ledger and one path."""
    base = (stub_seed() if seed is None else seed) + ledger.index * 100000.0 + path * 1000.0
    return [[base + row * 10.0 + column for column in range(1, ledger.columns + 1)]
            for row in range(1, (ledger.rows if rows is None else rows) + 1)]


def stub_expected(run: int, *, seed: float | None = None, paths: int = 5, market_seed: float = 2026.0,
                  view: int = 2) -> dict[tuple[str, str], float | None]:
    """Every cell one successful run writes, by sheet and address. ``None`` is a blank cell."""
    seed = stub_seed() if seed is None else seed
    expected: dict[tuple[str, str], float | None] = {}
    for ledger in LEDGERS:
        if ledger.run != run:
            continue
        if ledger.sheet == 'Risk_Data':
            values: list[list[float | None]] = [
                [float(path), seed + market_seed + path * 7.0, 0.0, float(paths)] if path <= paths
                else [None] * PATH_FIELDS for path in range(1, ledger.rows + 1)]
        elif ledger.sheet == 'Funding_Path_Data':
            values = [stub_ledger(ledger, shown, seed=seed, rows=1)[0] for shown in (1, (paths + 1) // 2, paths)]
        else:
            values = stub_ledger(ledger, view if run == RUN_VIEW else 0, seed=seed)
        for addresses, row in zip(ledger.addresses(), values, strict=True):
            expected.update({(ledger.sheet, address): value for address, value in zip(addresses, row, strict=True)})
    return expected


def read_cells(workbook: Path) -> Cells:
    """Every saved cell of every sheet: its value and its formula, by sheet and address."""
    cells: Cells = {}
    with SavedWorkbook(workbook) as book:
        for sheet in book:
            for row in sheet.rows.values():
                for cell in row.values():
                    cells[(sheet.title, cell.coordinate)] = (cell.value, cell.formula)
    return cells


def read_protection(workbook: Path) -> dict[str, dict[str, str]]:
    """The ``sheetProtection`` attributes of every sheet; an unprotected sheet has none."""
    with ZipFile(workbook) as archive:
        found: dict[str, dict[str, str]] = {}
        for name, part in sheet_parts(archive).items():
            node = etree.fromstring(archive.read(part)).find(X + 'sheetProtection')
            found[name] = dict(node.attrib) if node is not None else {}
    return found


def differing(before: Mapping[tuple[str, str], object], after: Mapping[tuple[str, str], object]) -> list[tuple[str, str]]:
    """The cells that differ between two readings, a cell on one side only included."""
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def state_of(cells: Cells) -> dict[str, object]:
    """The state cells of one reading, by their range name."""
    return {name: cells.get((STATE_SHEET, cell), (None, None))[0] for name, cell in STATE_CELLS.items()}
