"""Measure a workbook's size and formulas, and compare them with a budget.

Run ``python3 tools/workbook_budget.py workbook/retirement-model.xlsm`` to print the
per-sheet figures. ``tests/workbook_budget.json`` holds two sets of ceilings: ``tracked``
for the released workbook in the repository and ``build`` for a workbook built from the
current source. A workbook that exceeds one fails ``tests/test_workbook_budget.py``. So does one more than 2%
under one: lower the ceiling in the same change, so the gain cannot be lost later.

A formula cell is any cell with a formula element, including each cell that repeats a
shared formula. A formula's length is the text Excel stores for it, counted once on the
cell that holds the text. An array or data-table formula is one formula cell whatever
range it fills, so those are counted separately, as are formulas that call a function
Excel recalculates on every change. Only cell formulas are measured: names, conditional
formats and validations show up in the byte figures alone.

The measure refuses a worksheet it cannot read in full, because a missed formula would
lower the figures and pass.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from html import unescape
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from xlsx_values import sheet_parts


LONG_FORMULA = 500
SLACK = 50  # A figure more than one part in SLACK under its ceiling is a finding.
SHEET_FOLDERS = ('xl/worksheets/', 'xl/chartsheets/')
_FORMULA = re.compile(rb'<f[\s>/]')
_EMPTY = re.compile(rb'<f(?:\s[^>]*)?(?:/>|>\s*</f>)')
_TEXT = re.compile(rb'<c r="([A-Z]+[0-9]+)"[^>]*>\s*<f(?:\s[^>]*)?>([^<]+)</f>')
_ARRAY = re.compile(rb'<f\s[^>]*\bt=["\'](?:array|dataTable)["\']')
_PREFIXED = re.compile(rb'<\w+:[cf][\s>/]')
_QUOTED = re.compile(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'')  # Text and quoted sheet names.
_VOLATILE = re.compile(r'\b(?:NOW|TODAY|RAND|RANDBETWEEN|RANDARRAY|OFFSET|INDIRECT|CELL|INFO)\(', re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SheetMeasure:
    """One worksheet's stored size and formulas."""

    xml_bytes: int
    compressed_bytes: int
    formula_cells: int
    longest_formula: int
    longest_cell: str
    long_formulas: int
    formula_characters: int
    array_formulas: int
    volatile_formulas: int


@dataclass(frozen=True, slots=True)
class WorkbookMeasure:
    """A workbook file's size and each worksheet's measure, by sheet name."""

    file_bytes: int
    sheets: Mapping[str, SheetMeasure]

    @property
    def totals(self) -> dict[str, int]:
        """Return the figures a budget limits."""
        sheets = self.sheets.values()
        return {
            'file_bytes': self.file_bytes,
            'sheet_xml_bytes': sum(sheet.xml_bytes for sheet in sheets),
            'formula_cells': sum(sheet.formula_cells for sheet in sheets),
            'longest_formula': max((sheet.longest_formula for sheet in sheets), default=0),
            'long_formulas': sum(sheet.long_formulas for sheet in sheets),
            'formula_characters': sum(sheet.formula_characters for sheet in sheets),
            'array_formulas': sum(sheet.array_formulas for sheet in sheets),
            'volatile_formulas': sum(sheet.volatile_formulas for sheet in sheets),
            'sheets': len(self.sheets),
        }

    def longest(self, count: int = 5) -> list[str]:
        """Name the sheets with the longest formulas, longest first."""
        ranked = sorted(self.sheets.items(), key=lambda item: -item[1].longest_formula)
        return [f'{name}!{sheet.longest_cell} ({sheet.longest_formula} characters)'
                for name, sheet in ranked[:count] if sheet.longest_formula]


def measure_sheet(xml: bytes, compressed_bytes: int) -> SheetMeasure:
    """Measure one worksheet part from its XML, or refuse it if a formula cannot be read."""
    longest, cell, long_formulas, characters, volatile, texts = 0, '', 0, 0, 0, 0
    for match in _TEXT.finditer(xml):
        text = unescape(match[2].decode())
        texts += 1
        characters += len(text)
        long_formulas += len(text) > LONG_FORMULA
        volatile += _VOLATILE.search(_QUOTED.sub('', text)) is not None
        if len(text) > longest:
            longest, cell = len(text), match[1].decode()
    formula_cells = len(_FORMULA.findall(xml))
    if _PREFIXED.search(xml) or texts + len(_EMPTY.findall(xml)) != formula_cells:
        raise ValueError('a worksheet stores formulas in a form this measure cannot read')
    return SheetMeasure(len(xml), compressed_bytes, formula_cells, longest, cell, long_formulas, characters,
                        len(_ARRAY.findall(xml)), volatile)


def measure(path: str | Path) -> WorkbookMeasure:
    """Measure every sheet of a workbook file, or refuse a sheet stored somewhere unexpected."""
    path = Path(path)
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        strays = [name for name, part in parts.items() if not part.startswith(SHEET_FOLDERS)]
        if strays:
            raise ValueError(f'cannot measure sheets stored outside the worksheet folders: {", ".join(strays)}')
        sheets = {name: measure_sheet(archive.read(part), archive.getinfo(part).compress_size)
                  for name, part in parts.items()}
    return WorkbookMeasure(path.stat().st_size, sheets)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build a JSON object, refusing a name given twice."""
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError('the budget names a figure twice')
    return dict(pairs)


def _no_constant(name: str) -> float:
    """Refuse NaN and Infinity, which would switch a ceiling off."""
    raise ValueError(f'the budget holds {name}, which is not a ceiling')


def load_budget(path: str | Path, name: str) -> dict[str, object]:
    """Read the named budget from a budget file, refusing repeated names and non-finite numbers."""
    budgets = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=_unique, parse_constant=_no_constant)
    if not isinstance(budgets, dict) or not isinstance(budgets.get(name), dict):
        raise ValueError(f'the budget file has no budget named {name}')
    return budgets[name]


def findings(measured: WorkbookMeasure, budget: Mapping[str, object], *, exempt: tuple[str, ...] = ()) -> list[str]:
    """Return each figure over its ceiling, well under it, or without a usable ceiling.

    A fresh build names ``file_bytes`` in ``exempt``: its compressed size depends on the
    machine that built it, so the budget for builds must not limit it either.
    """
    totals = {name: value for name, value in measured.totals.items() if name not in exempt}
    problems = [f'the budget has no ceiling for {name}' for name in totals if name not in budget]
    for name, ceiling in budget.items():
        if name not in totals:
            problems.append(f'the budget limits {name}, which is not measured')
        elif type(ceiling) is not int or ceiling < 0:
            problems.append(f'the ceiling for {name} must be a whole number of zero or more, not {ceiling!r}')
        elif totals[name] > ceiling:
            detail = '; longest: ' + ', '.join(measured.longest()) if 'formula' in name else ''
            problems.append(f'{name} is {totals[name]:,}, over the budget of {ceiling:,}{detail}')
        elif totals[name] * SLACK < ceiling * (SLACK - 1):
            problems.append(f'{name} is {totals[name]:,}, more than 2% under the budget of {ceiling:,}: '
                            'lower the ceiling')
    return problems


def report(measured: WorkbookMeasure) -> str:
    """Return the per-sheet table and the totals as text."""
    lines = [f'{"Sheet":<24}{"XML bytes":>14}{"Compressed":>12}{"Formulas":>11}{"Longest":>9}{"Over 500":>10}'
             f'{"Characters":>13}']
    for name, sheet in sorted(measured.sheets.items(), key=lambda item: -item[1].xml_bytes):
        lines.append(f'{name:<24}{sheet.xml_bytes:>14,}{sheet.compressed_bytes:>12,}{sheet.formula_cells:>11,}'
                     f'{sheet.longest_formula:>9,}{sheet.long_formulas:>10,}{sheet.formula_characters:>13,}')
    lines.append(json.dumps(measured.totals, indent=2))
    return '\n'.join(lines)


def main(arguments: list[str]) -> int:
    """Print the measure of the workbook named on the command line."""
    if len(arguments) != 1:
        print('usage: python3 tools/workbook_budget.py WORKBOOK', file=sys.stderr)
        return 2
    print(report(measure(arguments[0])))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
