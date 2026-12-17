"""Compare the published PDF's six pages and vector chart with the release workbook.

The release ships with empty market results (R1), so the PDF is checked against two workbooks:
the shipped release for the plan content, and a run of that same release with the independent
runner for the market content. The run is tied to the release by its saved assumption record.

The independent runner's engine taxes brokerage income by the H2 rule; the workbook's VBA engine
and formulas keep the rule before H2 until they are ported (owner ruling A). So the PDF's market
content is held to the run with H2 undone (``release_example_run.py --h2-undone``), which is what
the workbook computes, and every market figure where the run with H2 differs is printed by name
with both values. Any other difference from the run with H2 undone fails.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from typing import Any
from pathlib import Path
import re
from unicodedata import normalize

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
import pdfplumber
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, TextStringObject

from xlsx_read import Workbook


# The run time and the TODAY() preparation date differ between any two runs of one workbook.
VOLATILE = re.compile(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}|Prepared [A-Z][a-z]{2} \d{1,2}, \d{4}')
SUMMARY_ROWS, SUMMARY_COLUMNS = (1, 190), (2, 9)
PRIVATE_TEXT = re.compile(r'(?:/users/|/home/|[a-z]:[\\/]|macintosh hd|[\w.+-]+@[\w.-]+\.[a-z]{2,})', re.I)
CHART_LABELS = 'Portfolio balance by age Age Middle 80% of balances Base projection Simulated median'


def words(text, volatile=False):
    """Split text into the tokens compared with the PDF; optionally mask run and preparation dates."""
    text = normalize('NFKC', text)
    if volatile:
        text = VOLATILE.sub('VOLATILEDATE', text)
    return re.findall(r'[\w$%]+|[^\w\s]', text)


def printed_value(cell):
    value = cell.value
    if isinstance(value, str):
        return value
    formats = {'"$"#,##0': '${:,.0f}', '0.00%': '{:.2%}', '0': '{:.0f}', 'General': '{:g}'}
    if cell.number_format not in formats:
        raise AssertionError(f'Unrecognized Summary number format at {cell.coordinate}')
    return formats[cell.number_format].format(value)


def check_document(reader):
    assert len(reader.pages) == 6 and set(reader.metadata) == {'/Title', '/Subject', '/Producer'}
    assert reader.root_object.get('/Lang') == 'en-US' and reader.root_object['/MarkInfo'].get('/Marked')
    assert '/StructTreeRoot' in reader.root_object and len(reader.outline) == 6
    assert not PRIVATE_TEXT.search(str(reader.metadata)), 'Private text in document properties'
    visited, queue = set(), [reader.trailer]
    while queue:
        obj = queue.pop()
        if isinstance(obj, IndirectObject):
            key = obj.idnum, obj.generation
            if key not in visited:
                visited.add(key)
                queue.append(obj.get_object())
        elif isinstance(obj, DictionaryObject):
            assert not set(obj) & {'/URI', '/JS', '/EmbeddedFiles', '/EF', '/AA', '/OpenAction', '/AcroForm'}
            assert obj.get('/S') not in ('/Launch', '/GoToR', '/JavaScript', '/SubmitForm')
            assert obj.get('/Type') != '/EmbeddedFile'
            if obj.get('/S') == '/Figure':
                assert obj.get('/Alt'), 'The portfolio chart needs a text description'
            queue.extend(obj.values())
        elif isinstance(obj, ArrayObject):
            queue.extend(obj)
        elif isinstance(obj, TextStringObject):
            assert not PRIVATE_TEXT.search(obj), 'Private text in a PDF property'


def check_chart(page, data):
    """Use the printed dollar axis to convert each cached balance to its PDF height."""
    count = int(data['Q2'].value)
    values = data.iter_rows(min_row=2, max_row=count + 1, min_col=31, max_col=34, values_only=True)
    lines = [line for line in page.lines if line['width'] > page.width / 2 and line['height'] < .01]
    left = min(line['x0'] for line in lines)
    grid = sorted({round(line['top'], 3) for line in lines})
    ticks = sorted(int(w['text'][1:].replace(',', '')) for w in page.extract_words()
                   if re.fullmatch(r'\$[\d,]+', w['text']) and w['x1'] <= left
                   and grid[0] - 10 <= w['top'] <= grid[-1])
    assert len(ticks) == len(grid) >= 2 and ticks[0] == 0 and ticks[-1] > 0
    assert ticks == list(range(0, ticks[-1] + 1, ticks[1])), 'Unexpected chart axis intervals'
    zero = grid[-1]
    scale = (grid[0] - zero) / ticks[-1]
    paths = [curve['pts'] for curve in page.curves if len(curve['pts']) >= count]
    assert [len(path) for path in paths] == [2 * count, count, count], 'Expected the band and both vector lines'
    band, base, median = paths
    high = band[:count]
    low = list(reversed(band[count:]))
    max_delta = 0.
    for index, (baseline, floor, width, middle) in enumerate(values):
        for path, value in ((base, baseline), (median, middle), (low, floor), (high, floor + width)):
            delta = abs(path[index][1] - (zero + value * scale))
            max_delta = max(max_delta, delta)
    assert max_delta < .25, f'Chart differs from Report_Data by {max_delta:.3f} points'
    return 4 * count, max_delta


def check(workbook, pdf, volatile=False):
    """Compare every page with the Summary saved in the workbook that has the market run."""
    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        summary = book['Summary']
        rows = list(summary.iter_rows(min_row=SUMMARY_ROWS[0], max_row=SUMMARY_ROWS[1],
                                      min_col=SUMMARY_COLUMNS[0], max_col=SUMMARY_COLUMNS[1]))
        reader = PdfReader(pdf)
        check_document(reader)
        cell_count = 0
        with pdfplumber.open(pdf) as document:
            for number, page in enumerate(document.pages, 1):
                assert (round(page.width), round(page.height)) in ((612,792), (595,842)), 'Expected Letter or A4'
                lines = page.extract_text(x_tolerance=1).splitlines()
                assert lines[-1].startswith('Fictional example · ') and lines[-1].endswith(f'Page {number} of 6')
                content = '\n'.join(lines[:-1])
                assert not PRIVATE_TEXT.search(content) and '#' not in content
                start = (number - 1) * 32
                cells = [cell for row in rows[start:start + 32] for cell in row if cell.value not in (None,'')]
                expected = Counter(token for cell in cells for token in words(printed_value(cell), volatile))
                actual = Counter(words(content, volatile))
                assert not expected - actual, f'Page {number} omits saved Summary content'
                if number == 1:
                    chart = check_chart(page, book['Report_Data'])
                    extras = actual - expected
                    allowed = set(words(CHART_LABELS))
                    assert all(t in allowed or re.fullmatch(r'\$?\d+|,', t) for t in extras), 'Unexpected chart text'
                else:
                    assert actual == expected, f'Page {number} contains unexpected content'
                for row in {2: range(41,54), 3: range(71,74)}.get(number, ()):
                    row_text = ' '.join(printed_value(c) for c in rows[row - 1] if c.value not in (None,''))
                    row_text = ' '.join(row_text.split())
                    if volatile:
                        row_text, content = VOLATILE.sub('VOLATILEDATE', row_text), VOLATILE.sub('VOLATILEDATE', content)
                    assert row_text in content, f'Values differ on Summary row {row}'
                cell_count += len(cells)
        print(f'PASS six pages, {cell_count} Summary cells, {chart[0]} chart values. '
              f'Largest chart difference {chart[1]:.3f} PDF points.')
    finally:
        book.close()


def market_cells(release):
    """Name the Summary and chart cells whose formulas read the market run on Risk_Data."""
    with Workbook(release) as book:
        cells = {('Summary', cell.coordinate) for row in book['Summary'].rows.values() for cell in row.values()
                 if cell.formula and 'Risk_Data!' in cell.formula}
        cells |= {('Report_Data', cell.coordinate) for row in book['Report_Data'].rows.values()
                  for cell in row.values() if cell.formula and 'Risk_Data!' in cell.formula}
    return cells


def check_run_of_release(release, run):
    """Require the run to be a complete run of the release's own inputs, with the same plan figures.

    Returns the number of plan cells compared. Only cells whose formulas read the market run may
    differ, and the release itself must show no stored run.
    """
    market = market_cells(release)
    shipped = load_workbook(release, read_only=True, data_only=True)
    example = load_workbook(run, read_only=True, data_only=True)
    try:
        status, results = shipped['Risk_Data']['Z1'].value, example['Risk_Data']
        assert status == 'missing', f'The release must ship with empty market results, not {status!r}'
        assert results['Z1'].value == 'current' and results['Z6'].value == 'complete', 'The run is not complete'
        live = shipped['Market_Paths']['BB3'].value
        assert isinstance(live, str) and live and results['Z8'].value == live, \
            'The run used different assumptions from the release'
        settings = shipped['Risk_Settings']
        assert (results['Z10'].value, results['Z11'].value) == (settings['B29'].value, settings['B30'].value), \
            'The run used a different pair count or seed from the release'
        compared = 0
        for name, first, last, columns in (('Summary', *SUMMARY_ROWS, SUMMARY_COLUMNS),
                                           ('Report_Data', 1, 127, (31, 34))):
            pairs = zip(shipped[name].iter_rows(min_row=first, max_row=last, min_col=columns[0], max_col=columns[1],
                                                values_only=True),
                        example[name].iter_rows(min_row=first, max_row=last, min_col=columns[0], max_col=columns[1],
                                                values_only=True), strict=True)
            for number, (plan_row, run_row) in enumerate(pairs, first):
                for column, (plan, ran) in enumerate(zip(plan_row, run_row, strict=True), columns[0]):
                    coordinate = f'{get_column_letter(column)}{number}'
                    if (name, coordinate) in market:
                        continue
                    plan_text = VOLATILE.sub('VOLATILEDATE', str(plan))
                    assert plan_text == VOLATILE.sub('VOLATILEDATE', str(ran)), \
                        f'{name}!{coordinate} differs between the release and its run'
                    compared += 1
        return compared
    finally:
        shipped.close()
        example.close()


def h2_moved_figures(run: Path, undone: Path) -> list[tuple[str, str, str, str]]:
    """Name each Summary and chart figure that differs between the run with H2 and the run with H2 undone.

    Values are compared as saved, with the run and preparation dates masked: they differ between
    any two runs. Returns (sheet, cell, value with H2, value with H2 undone) in sheet, row and
    column order, a Summary value as printed and a chart value to the cent.
    """
    def shown(sheet: str, cell: Any) -> str:
        """Show a value as the Summary prints it, or a chart value to the cent."""
        value = cell.value
        if isinstance(value, str) or value is None:
            return VOLATILE.sub('VOLATILEDATE', str(value))
        return printed_value(cell) if sheet == 'Summary' else f'{value:,.2f}'

    h2_book = load_workbook(run, read_only=True, data_only=True)
    undone_book = load_workbook(undone, read_only=True, data_only=True)
    try:
        moved = []
        for name, first, last, columns in (('Summary', *SUMMARY_ROWS, SUMMARY_COLUMNS),
                                           ('Report_Data', 1, 127, (31, 34))):
            pairs = zip(h2_book[name].iter_rows(min_row=first, max_row=last, min_col=columns[0], max_col=columns[1]),
                        undone_book[name].iter_rows(min_row=first, max_row=last, min_col=columns[0],
                                                    max_col=columns[1]), strict=True)
            for number, (h2_row, undone_row) in enumerate(pairs, first):
                for column, (h2, kept) in enumerate(zip(h2_row, undone_row, strict=True), columns[0]):
                    saved = [VOLATILE.sub('VOLATILEDATE', cell.value) if isinstance(cell.value, str) else cell.value
                             for cell in (h2, kept)]
                    if saved[0] != saved[1]:
                        moved.append((name, f'{get_column_letter(column)}{number}', shown(name, h2), shown(name, kept)))
        return moved
    finally:
        h2_book.close()
        undone_book.close()


def main(argv: Sequence[str] | None = None) -> None:
    """Tie both runs to the release, name the figures H2 moves, and hold the PDF to the run with H2 undone."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path, help='The shipped release workbook, with empty market results')
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--run', type=Path, required=True,
                        help='The release with the independent market run of its inputs (tests/release_example_run.py)')
    parser.add_argument('--run-h2-undone', type=Path, required=True,
                        help='The same run with H2 undone, as the workbook computes it '
                             '(tests/release_example_run.py --h2-undone)')
    args = parser.parse_args(argv)
    for label, run in (('run', args.run), ('run with H2 undone', args.run_h2_undone)):
        plan = check_run_of_release(args.release, run)
        print(f'PASS the {label} matches the release on {plan} plan cells and uses its assumption record.')
    moved = h2_moved_figures(args.run, args.run_h2_undone)
    if not moved:
        raise AssertionError('The run with H2 and the run with H2 undone agree: no market figure differs, so --run '
                             'is not the run with H2. Pass the run from tests/release_example_run.py without --h2-undone.')
    print(f'{len(moved)} market figure{" differs" if len(moved) == 1 else "s differ"} between the run with H2 and the '
          'workbook (the run with H2 undone); the PDF is held to the workbook until the VBA engine carries H2:')
    for name, cell, h2, kept in moved:
        print(f'  {name}!{cell} {h2} with H2, {kept} in the workbook')
    check(args.run_h2_undone, args.pdf, volatile=True)


if __name__ == '__main__':
    main()
