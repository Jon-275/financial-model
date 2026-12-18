"""Check the 17-digit measurement up to the host: the sample, the files, the workbook, the scoring, the receipt.

No test here starts Excel or LibreOffice. A stand-in host (``StandIn``) does in Python what
the macros and the saves do, exactly, and each test then damages one thing and requires
the scoring to count it in that channel and class and ``verify`` to refuse it by name.
The invariants D1 to D10 are listed in ``tests/excel_digits.py``.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from collections.abc import Callable, Mapping
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main
from unittest.mock import patch
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_fixture
import excel_digits as digits
from engine_fixture import bits, encode
from xlsx_values import X, sheet_parts

SMALL = ('edge', 'sample')
UNREAD = 'A macro did not find full precision: set precision as displayed is on, or was not read.'
# The document modules every workbook has beside its standard modules: the workbook's and each sheet's.
DOCUMENT_MODULES = ['Sheet1', 'Sheet2', 'Sheet3', 'ThisWorkbook']


def set_cells(workbook: Path, texts: Mapping[str, Mapping[int, str | None]]) -> None:
    """Rewrite a workbook with the given raw ``<v>`` text in column A, by sheet and row; ``None`` empties a cell."""
    with ZipFile(workbook) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
        places = sheet_parts(archive)
    for sheet, cells in texts.items():
        root = etree.fromstring(parts[places[sheet]])
        data = root.find(X + 'sheetData')
        rows = {int(row.get('r')): row for row in data}
        for number, text in cells.items():
            row = rows.get(number)
            if row is None:
                row = rows[number] = etree.SubElement(data, X + 'row', r=str(number))
            for cell in row.findall(X + 'c'):
                if cell.get('r') == f'A{number}':
                    row.remove(cell)
            if text is not None:
                cell = etree.Element(X + 'c', r=f'A{number}')
                etree.SubElement(cell, X + 'v').text = text
                row.insert(0, cell)
        data[:] = [rows[number] for number in sorted(rows)]
        parts[places[sheet]] = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
    workbook.unlink()
    with ZipFile(workbook, 'x', ZIP_DEFLATED, compresslevel=1) as output:
        for name, content in parts.items():
            output.writestr(name, content)


class StandIn:
    """A host that does exactly what the macros and the saves are asked to do, in Python."""

    name = digits.EXCEL
    budgets = {'probe': 30.0, 'measure': 60.0, 'readback': 30.0}
    phase_names = ('probe', 'measure', 'readback')
    sources: tuple[Path, ...] = ()

    def __init__(self, *, refusal: str = '', saved: Callable[[float], str] = repr) -> None:
        self.refusal, self.saved = refusal, saved
        self.phases: list[tuple[str, float]] = []
        self.same_process = True

    def ready(self) -> None:
        """Nothing to refuse."""

    def session(self, out: Path) -> Path:
        """A folder in the output folder."""
        folder = out / 'work'
        folder.mkdir()
        return folder

    def probe(self, workbook: Path) -> str:
        """Open nothing; answer with the refusal the test asked for."""
        self.phases.append(('probe', 0.0))
        return self.refusal

    def column(self, workbook: Path, sheet: str, total: int) -> list[str]:
        """The back-file lines for column A of a sheet, read from its saved text."""
        held = digits.saved_text(workbook, sheet)
        read = {index: float(str(text)) for index, (_, text) in held.items()}
        return [f'{index} t 0' if index not in read else f'{index} r 6' if math.isinf(read[index])
                else f'{index} v {encode(read[index])}' for index in range(1, total + 1)]

    def measure(self, workbook: Path, folder: Path) -> None:
        """Write every file of phase 1 and save the workbook with the values in ``Scratch!A``."""
        values = engine_fixture.read_values(folder / 'values.txt')
        exact = [f'{index} v {encode(value)}' for index, value in enumerate(values, start=1)]
        words = [f'{index} v {struct.unpack("<q", struct.pack("<d", value))[0] >> 32}'
                 for index, value in enumerate(values, start=1)]
        ends = []
        for name in digits.LINE_ENDS:
            data = (folder / f'ends-{name}.txt').read_bytes()
            ends.extend(f'piece {name} {number} {len(piece)} {quote(piece.decode("ascii"), safe="")}'
                        for number, piece in enumerate(digits.model_pieces(data), start=1))
            ends.extend(f'line {name} {number} {quote(line.decode("ascii"), safe="")}'
                        for number, line in enumerate(digits.model_read_lines(data), start=1))
        files = {'back_transport.txt': exact, 'topword.txt': words, 'ends.txt': ends, 'back_cells.txt': exact,
                 'back_opened.txt': self.column(workbook, digits.WRITTEN, len(values)), 'back_val.txt': exact,
                 'back_cdbl.txt': exact, 'fallback.txt': [], 'measure-start.txt': ['PrecisionAsDisplayed 0'],
                 'measure-done.txt': ['done']}
        for name, lines in files.items():
            (folder / name).write_text(''.join(f'{line}\n' for line in lines), encoding='ascii')
        (folder / 'print-end.bin').write_bytes(
            engine_fixture.ledger_line(digits.PRINT_KEY, values[0]).rstrip('\n').encode('ascii') + b'\r')
        written = digits.saved_text(workbook, digits.WRITTEN)
        set_cells(workbook, {
            digits.WRITTEN: {index: self.saved(values[index - 1]) for index in written},
            digits.SCRATCH: {index: self.saved(value) for index, value in enumerate(values, start=1)}})
        self.phases.append(('measure', 0.0))

    def readback(self, workbook: Path, folder: Path) -> None:
        """Write both columns as reopened, then the marker cell, and save again."""
        total = len(engine_fixture.read_values(folder / 'values.txt'))
        for sheet in (digits.WRITTEN, digits.SCRATCH):
            (folder / f'back_reopened_{sheet.lower()}.txt').write_text(
                ''.join(f'{line}\n' for line in self.column(workbook, sheet, total)), encoding='ascii')
        (folder / 'readback-start.txt').write_text('PrecisionAsDisplayed 0\n', encoding='ascii')
        (folder / 'readback-done.txt').write_text('done\n', encoding='ascii')
        set_cells(workbook, {digits.MARKER_SHEET: {1: '1'}})
        self.phases.append(('readback', 0.0))

    def build(self) -> str:
        """A build that names the stand-in."""
        return 'stand-in'

    def discard(self, session: Path) -> None:
        """Leave the folder: the scratch folder of the test removes it."""


def checked(found: Mapping[str, Any], out: Path, classes: tuple[str, ...] = SMALL,
            host: str = digits.EXCEL) -> list[str]:
    """``verify`` for a stand-in receipt, against the stand-in's own phases and budgets."""
    return digits.verify(found, out, host=host, classes=classes,
                         budgets=digits.timed(StandIn.phase_names, StandIn.budgets))


def rescored(found: Mapping[str, Any], out: Path, classes: tuple[str, ...] = SMALL) -> dict[str, Any]:
    """The receipt as the run would have written it had its files been the ones now in ``out``."""
    return {**found, 'files': digits.saved_digests(out), 'macros': digits.phase_state(out / digits.SESSION),
            'channels': digits.score(digits.chosen(classes), out / digits.SESSION, out / digits.SAVE1,
                                     out / digits.SAVE2)}


def edit_line(path: Path, index: int, change: Callable[[str], list[str]]) -> None:
    """Replace the line of one index of a back file by what ``change`` gives for it."""
    lines = path.read_text(encoding='ascii').splitlines()
    path.write_text(''.join(f'{line}\n' for line in [*lines[:index - 1], *change(lines[index - 1]), *lines[index:]]),
                    encoding='ascii')


def totals(channel: Mapping[str, Any]) -> dict[str, int]:
    """The counts of one channel over its classes."""
    return {kind: sum(count[kind] for count in channel['classes'].values())
            for kind in ('exact', 'moved', 'refused', 'cent_flips', 'dollar_flips')}


class Sample(TestCase):
    """The fixed sample and the files Python writes."""

    def test_the_sample_is_pinned(self) -> None:
        rows = digits.sample()
        counts = {name: sum(label == name for label, _ in rows) for name in digits.CLASSES}
        self.assertEqual((len(rows), counts), (digits.TOTAL, digits.COUNTS))
        self.assertEqual(sum(digits.COUNTS.values()), 136_001)
        self.assertEqual(digits.sample_digest(rows), digits.SAMPLE_DIGEST)
        by_class = {name: [value for label, value in rows if label == name] for name in digits.CLASSES}
        self.assertTrue(all(math.isfinite(value) for _, value in rows))
        self.assertTrue(all(digits.needs_more_than(value, 15) and 1e-9 <= abs(value) < 1e12
                            for value in by_class['engine17']))
        random_grown, rounded_grown = by_class['grown'][:12_500], by_class['grown'][12_500:]
        self.assertTrue(all(digits.needs_more_than(value, 15) for value in random_grown))
        self.assertTrue(all(round(value, 2) == value for value in rounded_grown))
        self.assertTrue(all(1e12 <= abs(value) < 2 ** 53 for value in by_class['grown']))
        self.assertTrue(all(value == int(value) and abs(value) <= 8e12 for value in by_class['dollars']))
        self.assertTrue(all(round(value, 2) == value and abs(value) <= 1e10 for value in by_class['cents']))
        self.assertTrue(all(abs(value) <= 2 for value in by_class['unit']))
        self.assertTrue(all(digits.needs_more_than(value, 16) for value in by_class['unit'][:12_500]))
        centres = digits.tie_centres()
        self.assertEqual(len(centres), 1_000)
        for number, centre in enumerate(centres):
            self.assertEqual((abs(centre) * 1000) % 10, 5)
            self.assertTrue(10 ** 6 <= abs(centre) < 10 ** 14)
            near = [abs(digits.ordinal(value) - digits.ordinal(float(centre)))
                    for value in by_class['tie'][number * 9:number * 9 + 9]]
            self.assertEqual(sorted(near), [0, 1, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual([digits.chosen(SMALL)[index - 1][1].hex() for index in (2, 28)],
                         ['-0x0.0p+0', '0x1.0000000000001p+0'])

    def test_the_line_end_files_hold_the_stated_bytes(self) -> None:
        files = digits.line_end_files()
        self.assertEqual({name: len(data) for name, data in files.items()},
                         {'ends-lf.txt': 56, 'ends-cr.txt': 56, 'ends-crlf.txt': 64, 'ends-mixed.txt': 58,
                          'ends-nofinal.txt': 62})
        self.assertEqual(files['ends-mixed.txt'],
                         b'line-1\nline-2\nline-3\rline-4\rline-5\r\nline-6\r\nline-7\nline-8\r')
        self.assertTrue(files['ends-nofinal.txt'].endswith(b'line-7\r\nline-8'))
        self.assertEqual({name: [len(piece) for piece in digits.model_pieces(data)] for name, data in files.items()},
                         {'ends-lf.txt': [56], 'ends-cr.txt': [6] * 8, 'ends-crlf.txt': [6] * 8,
                          'ends-mixed.txt': [20, 6, 6, 6, 13], 'ends-nofinal.txt': [6] * 8})
        for name, data in files.items():
            self.assertEqual(digits.model_read_lines(data), [line.encode('ascii') for line in digits.LINES], name)

    def test_the_digit_histogram_and_shortest_text(self) -> None:
        shown = {text: (digits.significant_digits(text), digits.is_shortest(text, value)) for text, value in (
            ('0.30000000000000004', 0.1 + 0.2), ('0.10000000000000001', 0.1), ('0.1', 0.1), ('-0', -0.0),
            ('1E-3', 0.001), ('1500', 1500.0), ('0', -0.0))}
        self.assertEqual(shown, {'0.30000000000000004': (17, True), '0.10000000000000001': (17, False),
                                 '0.1': (1, True), '-0': (1, True), '1E-3': (1, True), '1500': (2, True),
                                 '0': (1, False)})
        with TemporaryDirectory() as scratch:
            rows = [('edge', 0.1 + 0.2), ('edge', 0.1), ('edge', -0.0), ('edge', 0.001), ('edge', 7.0), ('edge', 2.5)]
            book = digits.package(Path(scratch), rows)
            set_cells(book, {digits.WRITTEN: {1: '0.30000000000000004', 2: '0.10000000000000001', 3: '-0',
                                              4: '1E-3', 5: None, 6: '2.4999999999999999999'}})
            found = digits.score_saved(rows, book, digits.WRITTEN)
        self.assertEqual(found['digits'], {'1': 2, '17': 2, 'more': 1})
        self.assertEqual((found['shortest'], totals(found)['exact'], totals(found)['refused']), (3, 5, 1))
        self.assertEqual(found['refused'], [f'5 edge {bits(7.0):016x} no number in the cell (empty)'])

    def test_cent_and_dollar_flips_are_counted(self) -> None:
        centre = Fraction(104_857_600, 100) + Fraction(5, 1000)
        cent_tie = float(centre) if Fraction(float(centre)) < centre else math.nextafter(float(centre), -math.inf)
        dollar_tie, plain = 2_000_000.5, 1234.561
        self.assertLess(digits.rounded(cent_tie, '0.01'), digits.rounded(math.nextafter(cent_tie, math.inf), '0.01'))
        self.assertEqual(digits.rounded(cent_tie, '1'), digits.rounded(math.nextafter(cent_tie, math.inf), '1'))
        rows = [('tie', cent_tie), ('tie', dollar_tie), ('tie', plain), ('tie', 1.0)]
        back: dict[int, float | str] = {1: math.nextafter(cent_tie, math.inf), 2: math.nextafter(dollar_tie, math.inf),
                                        3: math.nextafter(plain, math.inf), 4: 1.0}
        found = digits.tally(rows, back, {'missing': 0, 'extra': 0, 'repeated': 0})
        self.assertEqual(found['classes']['tie'], {'n': 4, 'exact': 1, 'moved': 3, 'refused': 0, 'cent_flips': 1,
                                                   'dollar_flips': 1, 'max_ulp': 1})
        # One unit above x.5 the dollar flips and the cent does not: both values show x.50.
        self.assertEqual([row.split(' ')[4:] for row in found['moved']], [['cent'], ['dollar'], []])
        self.assertEqual(digits.rounded(2.5, '1'), digits.rounded(1.5, '1'))
        self.assertEqual(str(digits.rounded(-1.7976931348623157e308, '0.01'))[-3:], '.00')


class Workbook(TestCase):
    """The packaged test workbook (D3, D6)."""

    def test_the_packaged_workbook_holds_exact_text_and_both_modules(self) -> None:
        rows = digits.chosen()
        with TemporaryDirectory() as scratch:
            book = digits.package(Path(scratch), rows)
            held = digits.saved_text(book, digits.WRITTEN)
            self.assertEqual(len(held), digits.TOTAL)
            self.assertEqual([bits(float(str(held[index][1]))) for index in range(1, digits.TOTAL + 1)],
                             [bits(value) for _, value in rows])
            self.assertEqual((held[2], held[3]), (('n', '-0.0'), ('n', '5e-324')))
            packaged = digits.packaged_modules(book)
            self.assertEqual({name: packaged[name] for name in digits.module_texts()}, digits.module_texts())
            self.assertEqual(sorted(set(packaged) - set(digits.module_texts())), DOCUMENT_MODULES)
            self.assertEqual(sorted(digits.module_texts()), ['ExcelDigits', 'ParityCodec'])
            self.assertEqual((digits.saved_text(book, digits.SCRATCH), digits.saved_text(book, digits.MARKER_SHEET)),
                             ({}, {}))
            self.assertEqual(digits.check_packaged(book, rows), [])
            with self.assertRaisesRegex(ValueError, 'values written last'):
                digits.add_modules(book, Path(scratch) / 'again.xlsm')
            self.assertFalse((Path(scratch) / 'again.xlsm').exists())
            set_cells(book, {digits.WRITTEN: {7: '1.7976931348623157E+308', 11: '0.10000000000000001'}})
            self.assertEqual(digits.check_packaged(book, rows),
                             [f'2 cells of {digits.WRITTEN}!A do not hold the shortest exact text of their value, '
                              'the first at row 7.'])

    def test_precision_as_displayed_and_a_changed_module_are_refused(self) -> None:
        rows = digits.chosen(SMALL)
        with TemporaryDirectory() as scratch:
            book = digits.package(Path(scratch), rows)
            with ZipFile(book) as archive:
                parts = {name: archive.read(name) for name in archive.namelist()}
            self.assertNotIn(b'fullPrecision', parts['xl/workbook.xml'])
            root = etree.fromstring(parts['xl/workbook.xml'])
            calc = root.find(X + 'calcPr')
            (calc if calc is not None else etree.SubElement(root, X + 'calcPr')).set('fullPrecision', '0')
            parts['xl/workbook.xml'] = etree.tostring(root)
            book.unlink()
            with ZipFile(book, 'x') as output:
                for name, content in parts.items():
                    output.writestr(name, content)
            self.assertEqual(digits.check_packaged(book, rows),
                             ['The workbook sets precision as displayed (fullPrecision="0").'])
            macro = b'"application/vnd.ms-excel.sheet.macroEnabled.main+xml"'
            self.assertEqual(parts['[Content_Types].xml'].count(macro), 1)
            parts['[Content_Types].xml'] = parts['[Content_Types].xml'].replace(macro, b'"application/x"')
            book.unlink()
            with ZipFile(book, 'x') as output:
                for name, content in parts.items():
                    output.writestr(name, content)
            self.assertEqual(digits.check_packaged(book, rows),
                             ['The workbook is not typed as a macro workbook, so Excel would not open it as one.',
                              'The workbook sets precision as displayed (fullPrecision="0").'])

    def test_a_refused_probe_leaves_the_edges_out_and_counts_them_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'out'
            found = digits.run_route(out, StandIn(refusal='Excel could not open the file.'), classes=SMALL)
            self.assertEqual((found['probe'], found['left_out']), ('refused: Excel could not open the file.', 29))
            self.assertEqual(len(digits.saved_text(out / digits.WORKBOOK, digits.WRITTEN)), 1_972)
            for name in ('M3', 'M4-written', 'M5-written'):
                edge = found['channels'][name]['classes']['edge']
                self.assertEqual((edge['n'], edge['refused'], edge['exact']), (29, 29, 0), name)
                self.assertEqual(found['channels'][name]['classes']['sample']['exact'], 1_972, name)
            for name in ('M1', 'M2', 'M4-scratch', 'M5-scratch'):
                self.assertEqual(found['channels'][name]['classes']['edge']['exact'], 29, name)
            self.assertEqual(checked(found, out), [])


class Route(TestCase):
    """One exact stand-in run of the edges and the 1,972 sample doubles, and what damage does to it."""

    base: Path
    found: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='excel-digits-')
        cls.addClassCleanup(scratch.cleanup)
        cls.base = Path(scratch.name) / 'out'
        cls.found = digits.run_route(cls.base, StandIn(), classes=SMALL)

    def copy(self) -> Path:
        """A copy of the exact run's evidence folder that a test may damage."""
        scratch = TemporaryDirectory(prefix='excel-digits-copy-')
        self.addCleanup(scratch.cleanup)
        return copytree(self.base, Path(scratch.name) / 'out')

    def test_an_exact_stand_in_run_verifies(self) -> None:
        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'out'
            found = digits.run_route(out, StandIn())
            self.assertEqual(checked(found, out, digits.CLASSES), [])
            (out / 'receipt.json').write_text(json.dumps(found), encoding='utf-8')
            self.assertLess((out / 'receipt.json').stat().st_size, 100_000)
        self.assertEqual((found['outcome'], found['step'], found['values']), ('done', 'done', 136_001))
        self.assertEqual(list(found['channels']), list(digits.CHANNELS))
        for name in (*digits.VALUE_CHANNELS, 'M7', *digits.SAVED_CHANNELS):
            channel = found['channels'][name]
            self.assertEqual({label: (count['n'], count['exact']) for label, count in channel['classes'].items()},
                             {label: (total, total) for label, total in digits.COUNTS.items()}, name)
            self.assertEqual((channel['missing'], channel['extra'], channel['repeated'], channel['moved'],
                              channel['refused']), (0, 0, 0, [], []), name)
            self.assertEqual(len(channel['edges']), 29)
        self.assertEqual(found['channels']['M4-written']['shortest'], 136_001)
        self.assertEqual(found['channels']['M5-written']['own_text'], {'cells': 136_001,
                                                                       'read_as_float_of_text': 136_001})
        self.assertEqual(found['channels']['M4b'], {'rewritten': True, 'written_changed': 0, 'scratch_changed': 0})
        self.assertEqual(found['channels']['M6']['print_end'], 'CR')
        self.assertEqual([phase['name'] for phase in found['phases']],
                         ['probe', 'measure', 'readback', 'scoring', 'whole'])
        self.assertIn('M1: 136001 of 136001 exact, 0 moved', digits.table(found))

    def test_the_small_run_verifies_and_refuses_another_host_commit_or_class_list(self) -> None:
        self.assertEqual(checked(self.found, self.base), [])
        self.assertEqual(checked(self.found, self.base, digits.CLASSES),
                         ['The receipt is not for the 136001 values of the classes ' + ', '.join(digits.CLASSES) + '.',
                          *checked(self.found, self.base, digits.CLASSES)[1:]])
        for change, said in (({'host': 'LibreOffice'}, 'The receipt is from LibreOffice, not Excel for Mac.'),
                             ({'commit': '0' * 40}, f'The receipt is for commit {"0" * 40}, not this one.'),
                             ({'outcome': 'failed'}, 'The run did not finish done: failed at done: '),
                             ({'same_process': False}, 'The run did not stay in one host process.'),
                             ({'sources': {}}, 'The module, the scoring, the driver or its script differ from the '
                                               'ones the receipt was written for.')):
            self.assertEqual(checked({**self.found, **change}, self.base), [said])
        late = deepcopy(self.found)
        late['phases'][1]['seconds'] = 60.1
        self.assertEqual(checked(late, self.base), ['The phase measure took 60.1 s, over its budget of 60.0 s.'])

    def test_the_budgets_and_the_phases_come_from_the_host_table_not_from_the_receipt(self) -> None:
        self.assertEqual(digits.EXCEL_TIMED, {
            'probe': 30.0, 'open-1': 30.0, 'measure': 60.0, 'save-1': 30.0, 'close-1': 30.0, 'open-2': 30.0,
            'readback': 30.0, 'save-2': 30.0, 'close-2': 30.0, 'scoring': 30.0, 'whole': 300.0})
        edited = deepcopy(self.found)
        edited['phases'][1].update(seconds=500.0, budget=9999.0)
        self.assertEqual(checked(edited, self.base),
                         ['The receipt gives the phase measure a budget of 9999.0 s, not 60.0 s.'])
        named = 'probe, measure, readback, scoring, whole'
        cut = {**self.found, 'phases': self.found['phases'][:1]}
        self.assertEqual(checked(cut, self.base), [f'The receipt times the phases probe, not {named}.'])
        more = {**self.found, 'phases': [{'name': 'ready', 'seconds': 0.0, 'budget': None}, *self.found['phases']]}
        self.assertEqual(checked(more, self.base), [f'The receipt times the phases ready, {named}, not {named}.',
                                                    'The phase ready took 0.0 s, over its budget of None s.'])
        self.assertEqual(checked({**self.found, 'phases': []}, self.base), ['The receipt times no phase.'])
        # Against Excel's own table the stand-in's three phases are not the nine of an Excel run.
        self.assertEqual(digits.verify(self.found, self.base, classes=SMALL),
                         [f'The receipt times the phases {named}, not {", ".join(digits.EXCEL_TIMED)}.'])

    def test_a_repeated_line_or_a_cell_below_the_sample_does_not_verify(self) -> None:
        out = self.copy()
        edit_line(out / digits.SESSION / 'back_cells.txt', 70, lambda line: [line, line])
        found = rescored(self.found, out)
        self.assertEqual((found['channels']['M2']['repeated'], totals(found['channels']['M2'])['exact']), (1, 2_001))
        self.assertEqual(checked(found, out), ['M2: 1 values repeated.'])
        out = self.copy()
        set_cells(out / digits.SAVE1, {digits.SCRATCH: {2_002: '1'}})
        found = rescored(self.found, out)
        self.assertEqual((found['channels']['M4-scratch']['extra'], totals(found['channels']['M4-scratch'])['exact'],
                          found['channels']['M4-written']['extra']), (1, 2_001, 0))
        self.assertEqual(checked(found, out), ['M4-scratch: 1 values extra.'])

    def test_precision_as_displayed_that_was_not_read_verifies_only_outside_excel(self) -> None:
        for said, excel, other in (('PrecisionAsDisplayed unread 438', [UNREAD], []),
                                   ('PrecisionAsDisplayed 0', [], []),
                                   ('PrecisionAsDisplayed 1', [UNREAD], [UNREAD]),
                                   ('PrecisionAsDisplayed 0 or so', [UNREAD], [UNREAD]),
                                   ('PrecisionAsDisplayed unread', [UNREAD], [UNREAD]),
                                   ('', [UNREAD], [UNREAD])):
            for phase in digits.PHASES:
                with self.subTest(said=said, phase=phase):
                    out = self.copy()
                    (out / digits.SESSION / f'{phase}-start.txt').write_text(f'{said}\n', encoding='ascii')
                    found = rescored(self.found, out)
                    self.assertEqual(checked(found, out), excel)
                    self.assertEqual(checked({**found, 'host': 'LibreOffice'}, out, host='LibreOffice'), other)

    def test_each_kind_of_damage_is_counted_by_channel_and_class(self) -> None:
        rows = digits.chosen(SMALL)
        sent = rows[39][1]
        moved = math.nextafter(sent, math.inf)
        for name, file in digits.VALUE_CHANNELS.items():
            with self.subTest(name):
                out = self.copy()
                path = out / digits.SESSION / file
                edit_line(path, 40, lambda line: [f'40 v {encode(moved)}'])      # one bit moved, class sample
                edit_line(path, 2, lambda line: ['2 v 0 0 0 0'])                 # -0 becomes 0, class edge
                edit_line(path, 50, lambda line: ['50 r 6'])                     # refused with error 6
                edit_line(path, 60, lambda line: [])                             # a line dropped
                edit_line(path, 70, lambda line: [line, line, '9999 v 0 0 0 0'])  # a line repeated, one extra
                channels = rescored(self.found, out)['channels']
                channel = channels[name]
                self.assertEqual((channel['missing'], channel['repeated'], channel['extra']), (1, 1, 1))
                self.assertEqual(channel['classes']['edge'], {'n': 29, 'exact': 28, 'moved': 1, 'refused': 0,
                                                              'cent_flips': 0, 'dollar_flips': 0, 'max_ulp': 0})
                sample = channel['classes']['sample']
                self.assertEqual((sample['n'], sample['exact'], sample['moved'], sample['refused'], sample['max_ulp']),
                                 (1_972, 1_969, 1, 1, 1))
                self.assertEqual([row.split(' ')[:4] for row in channel['moved']],
                                 [['2', 'edge', f'{bits(-0.0):016x}', f'{bits(0.0):016x}'],
                                  ['40', 'sample', f'{bits(sent):016x}', f'{bits(moved):016x}']])
                self.assertEqual(channel['refused'], [f'50 sample {bits(rows[49][1]):016x} error 6'])
                self.assertEqual(channel['edges']['2 -0.0'], 'moved to 0.0')
                others = [other for other in (*digits.VALUE_CHANNELS, 'M7', *digits.SAVED_CHANNELS) if other != name]
                self.assertEqual([other for other in others if totals(channels[other])['moved']
                                  or totals(channels[other])['refused'] or channels[other]['missing']], [], name)
                self.assertEqual(channels['M11']['differs_from_val'], 4 if name in ('M10', 'M11') else 0)
                self.assertIn(f'{name}: 1 values missing.', checked(rescored(self.found, out), out))
        out = self.copy()
        set_cells(out / digits.SAVE1, {digits.SCRATCH: {40: repr(moved), 2: '0', 50: None}})
        channels = rescored(self.found, out)['channels']
        self.assertEqual((totals(channels['M4-scratch'])['moved'], totals(channels['M4-scratch'])['refused'],
                          totals(channels['M4-written'])['moved']), (2, 1, 0))
        self.assertEqual(channels['M4-scratch']['shortest'], 1_998)
        self.assertEqual(channels['M5-scratch']['own_text'], {'cells': 2_000, 'read_as_float_of_text': 1_998})
        self.assertEqual(channels['M4b'], {'rewritten': True, 'written_changed': 0, 'scratch_changed': 3})

    def test_verify_refuses_a_gated_channel_that_moved(self) -> None:
        moved = encode(math.nextafter(digits.chosen(SMALL)[39][1], math.inf))
        for name, file, said in (
                ('M1', 'back_transport.txt', 'M1 is gated: 1 values moved and 0 were refused.'),
                ('M7', 'topword.txt', 'M7 is gated: 0 values moved and 1 were refused.')):
            out = self.copy()
            edit_line(out / digits.SESSION / file, 40, lambda line: ['40 v 7' if name == 'M7' else f'40 v {moved}'])
            self.assertEqual(checked(rescored(self.found, out), out), [said])
        out = self.copy()
        ends = out / digits.SESSION / 'ends.txt'
        ends.write_text(ends.read_text(encoding='ascii').replace('line crlf 4 line-4', 'line crlf 4 line-4%0D'),
                        encoding='ascii')
        self.assertEqual(checked(rescored(self.found, out), out),
                         ['M6 is gated: ParityCodec_ReadLines did not return the eight lines of ends-crlf.txt '
                          '(1 of the 3 files with LF or CRLF line ends).'])
        out = self.copy()
        (out / digits.SESSION / 'print-end.bin').write_bytes(b'1 0 2026 1 0 0 0 0 0\r\n')
        self.assertEqual(checked(rescored(self.found, out), out),
                         ["M6 is gated: Python's ledger reader did not return the line Print # wrote."])
        out = self.copy()
        ends = out / digits.SESSION / 'ends.txt'
        ends.write_text(ends.read_text(encoding='ascii').replace('piece lf 1 56 ',
                                                                 'piece lf 1 6 line-1\npiece lf 2 49 '),
                        encoding='ascii')
        found = rescored(self.found, out)
        self.assertEqual(checked(found, out), [])
        self.assertEqual([name for name, entry in found['channels']['M6']['files'].items()
                          if not entry['pieces_as_expected']], ['lf'])
        for name, file in digits.VALUE_CHANNELS.items():
            if name == 'M1':
                continue
            out = self.copy()
            edit_line(out / digits.SESSION / file, 40, lambda line: [f'40 v {moved}'])
            found = rescored(self.found, out)
            self.assertEqual(checked(found, out), [], name)
            self.assertEqual(len(found['channels'][name]['moved']), 1, name)

    def test_a_line_ended_by_cr_alone_that_is_not_split_is_a_named_limit_and_not_a_gate(self) -> None:
        # What Excel for Mac 16.118 returned: Line Input ends a piece at LF only, so the file of CR ends is one
        # line and the mixed file is six.
        out = self.copy()
        ends = out / digits.SESSION / 'ends.txt'
        kept = [row for row in ends.read_text(encoding='ascii').splitlines()
                if not row.startswith(('line cr ', 'line mixed '))]
        one = quote('\r'.join(digits.LINES), safe='')
        six = ['line-1', 'line-2', 'line-3\rline-4\rline-5', 'line-6', 'line-7', 'line-8']
        kept.append(f'line cr 1 {one}')
        kept.extend(f'line mixed {number} {quote(line, safe="")}' for number, line in enumerate(six, start=1))
        ends.write_text(''.join(f'{row}\n' for row in kept), encoding='ascii')
        found = rescored(self.found, out)
        lines = found['channels']['M6']
        self.assertEqual(({name: entry['lines_exact'] for name, entry in lines['files'].items()}, lines['exact']),
                         ({'lf': True, 'cr': False, 'crlf': True, 'mixed': False, 'nofinal': True}, False))
        self.assertEqual(checked(found, out), [])
        limit = ('M6 limit, named and not gated: ParityCodec_ReadLines did not return the eight lines of '
                 'ends-cr.txt and ends-mixed.txt (2 of 2 files that end a line with CR alone). No writer of the '
                 'harness ends a line with CR alone.')
        self.assertEqual(digits.line_limits(lines), [limit])
        self.assertIn('M6: ReadLines exact for 3 of 5 files; ', digits.table(found))
        self.assertIn(limit + '\n', digits.table(found))
        self.assertEqual(digits.line_limits(self.found['channels']['M6']), [])
        self.assertNotIn('M6 limit', digits.table(self.found))
        self.assertEqual(digits.verify_summary(digits.summary(found), classes=SMALL,
                                               budgets=digits.timed(StandIn.phase_names, StandIn.budgets)), [])
        # The files this driver writes for the macros end no line with CR alone.
        for name in ('values.txt', 'decimal.txt', 'classes.txt', digits.MARKER):
            data = (self.base / digits.SESSION / name).read_bytes()
            self.assertEqual((data.count(b'\r'), data.endswith(b'\n')), (0, True), name)
        self.assertEqual([name for name, ends in digits.LINE_ENDS.items()
                          if any(end == digits.CR for end in ends)], list(digits.LONE_CR))
        # The modules of the product read no text file: only the harness opens one for input.
        vba = ROOT / 'tools' / 'vba'
        readers = sorted(path.relative_to(vba).as_posix() for path in vba.rglob('*') if path.is_file()
                         and any(word in path.read_text(encoding='ascii')
                                 for word in ('For Input', 'Line Input', 'For Binary')))
        self.assertEqual([name for name in readers if not name.startswith('harness/')], [], readers)

    def test_the_codec_and_the_decision_record_say_what_line_input_does_in_excel_for_mac(self) -> None:
        # Excel for Mac 16.118 ends a Line Input piece at LF and keeps a CR before it; a CR alone ends no piece
        # (docs/development/excel-digits.md, "Line ends"). Every text that describes the reader says so; none
        # keeps the design's model, under which Line Input stopped only at CR.
        said = 'Line Input ends a piece at LF and keeps a CR before it'
        paths = ('tools/vba/harness/ParityCodec.bas', 'docs/decisions/engine-architecture.md',
                 'tests/test_engine_parity.py', 'tests/README.md')
        texts = {path: (ROOT / path).read_text(encoding='utf-8') for path in paths}
        wrong = {path: phrase for path, text in texts.items()
                 for phrase in ('stops only at CR', 'whatever its line ends') if phrase in text}
        self.assertEqual(wrong, {})
        flat = {path: ' '.join(text.translate(str.maketrans("'#`", '   ')).split()) for path, text in texts.items()}
        self.assertEqual([path for path in paths[:3] if said not in flat[path]], [])

    def test_a_receipt_of_an_earlier_commit_verifies_only_when_the_host_ran_the_files_of_this_one(self) -> None:
        now = digits.source_hashes(digits.CORE_SOURCES)
        scoring, module = 'tests/excel_digits.py', 'tests/ExcelDigits.bas'
        self.assertEqual((sorted(now), digits.RESCORED), ([module, scoring], (scoring,)))
        early = 'a' * 40
        for then, ancestor, said in (
                ({**now, scoring: 'f' * 64}, True, []),
                (now, True, []),
                ({**now, scoring: 'f' * 64}, False, [f'The receipt is for commit {early}, not this one.']),
                ({**now, module: 'f' * 64}, True,
                 [f"The host ran another {module} at the receipt's commit aaaaaaaa than this one: run again."])):
            with patch.object(digits, 'is_ancestor', return_value=ancestor), \
                    patch.object(digits, 'hashes_at', return_value=then):
                self.assertEqual(checked({**self.found, 'commit': early, 'sources': then}, self.base), said)
        with patch.object(digits, 'is_ancestor', return_value=True), \
                patch.object(digits, 'hashes_at', return_value={**now, scoring: 'f' * 64}):
            self.assertEqual(checked({**self.found, 'commit': early}, self.base),
                             ['The module, the scoring, the driver or its script differ from the ones the receipt '
                              'was written for.'])
        self.assertEqual((digits.is_ancestor(self.found['commit']), digits.is_ancestor('0' * 40),
                          digits.is_ancestor('--help'), digits.hashes_at(self.found['commit'], ['no/such/file'])),
                         (True, False, False, {'no/such/file': ''}))
        self.assertEqual(digits.hashes_at(self.found['commit'], ['AGENTS.md'])['AGENTS.md'],
                         digits.digest(ROOT / 'AGENTS.md'))

    def test_the_summary_counts_every_moved_value_by_kind(self) -> None:
        timed = digits.timed(StandIn.phase_names, StandIn.budgets)
        with TemporaryDirectory() as scratch:
            flushed = digits.summary(digits.run_route(
                Path(scratch) / 'out', StandIn(saved=lambda value: '0' if digits.is_tiny(value) else repr(value)),
                classes=SMALL))
        self.assertEqual(digits.verify_summary(flushed, classes=SMALL, budgets=timed), [])
        self.assertEqual((flushed['tiny_values'], flushed['verified_at'], flushed['scoring']),
                         (497, self.found['commit'], digits.source_hashes([Path(digits.__file__)])))
        for name, like in (('M4-written', 'M4-written'), ('M4-scratch', 'M4-written'), ('M5-written', 'M4-written'),
                           ('M5-scratch', 'M4-written')):
            channel = flushed['channels'][name]
            self.assertEqual((channel['moved_total'], len(channel['moved']), channel['moved_kinds'],
                              channel['moved_is_every_tiny'], channel['moved_like']),
                             (497, digits.SHOWN, {'negative zero to zero': 1, 'subnormal to zero': 496, 'other': 0},
                              True, like), name)
        self.assertEqual((flushed['channels']['M2']['moved_kinds'], flushed['channels']['M2']['moved_is_every_tiny'],
                          flushed['channels']['M2']['moved_like']),
                         (dict.fromkeys(digits.TINY_KINDS, 0), False, 'M1'))
        self.assertEqual(digits.moved_kinds(['2 edge 8000000000000000 0000000000000000',
                                             '3 edge 0000000000000001 0000000000000000',
                                             '4 edge 8000000000000001 8000000000000000',
                                             '5 edge 3ff0000000000001 3ff0000000000000',
                                             '6 edge 0010000000000000 0000000000000000 cent']),
                         {'negative zero to zero': 1, 'subnormal to zero': 1, 'other': 3})
        short = deepcopy(flushed)
        short['channels']['M4-written']['moved_kinds']['other'] = 1
        self.assertEqual(digits.verify_summary(short, classes=SMALL, budgets=timed),
                         ['M4-written: the kinds of moved values do not add up to its count of moved values.'])

    def test_verify_recomputes_from_the_saved_files(self) -> None:
        differs = 'The saved files give other counts, lists, flips or digits than the receipt for: '
        edits: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
            ('M2', lambda found: found['channels']['M2']['classes']['sample'].update(exact=1_971, moved=1)),
            ('M3', lambda found: found['channels']['M3']['moved'].append('40 sample 0 1')),
            ('M5-written', lambda found: found['channels']['M5-written']['classes']['sample'].update(cent_flips=1)),
            ('M4-scratch', lambda found: found['channels']['M4-scratch']['digits'].update({'15': 2})),
            ('M6', lambda found: found['channels']['M6'].update(print_end='LF')),
            ('M4b', lambda found: found['channels']['M4b'].update(rewritten=False)),
        ]
        for name, edit in edits:
            found = deepcopy(self.found)
            edit(found)
            self.assertEqual(checked(found, self.base), [differs + name + '.'])
        out = self.copy()
        edit_line(out / digits.SESSION / 'back_cells.txt', 40, lambda line: ['40 v 0 0 0 0'])
        self.assertEqual(checked(self.found, out), [differs + 'M2.'])
        out = self.copy()
        set_cells(out / digits.SAVE1, {digits.WRITTEN: {40: '1'}})
        self.assertEqual(checked(self.found, out),
                         ['The packaged workbook or a saved copy is not the one the receipt names.',
                          differs + 'M4-written, M5-written, M4b.'])
        out = self.copy()
        (out / digits.SESSION / 'readback-done.txt').write_text('failed\n', encoding='ascii')
        self.assertEqual(checked(self.found, out),
                         ['The saved run files do not say both macros finished as the receipt says.'])
        out = self.copy()
        (out / digits.SESSION / 'measure-start.txt').write_text('PrecisionAsDisplayed 1\n', encoding='ascii')
        self.assertEqual(checked(rescored(self.found, out), out), [UNREAD])
        out = self.copy()
        (out / digits.SAVE2).write_bytes((out / digits.SAVE1).read_bytes())
        found = rescored(self.found, out)
        self.assertEqual(found['channels']['M4b'],
                         {'rewritten': False, 'reason': 'the second save has the bytes of the first'})
        self.assertEqual(checked(found, out), [])

    def test_a_macro_that_fails_gives_a_failed_receipt_that_names_the_step(self) -> None:
        class Failing(StandIn):
            """A stand-in whose second macro writes an error."""

            def readback(self, workbook: Path, folder: Path) -> None:
                (folder / 'readback-error.txt').write_text('Error 9: Subscript out of range\n', encoding='ascii')
                (folder / 'readback-done.txt').write_text('failed\n', encoding='ascii')

        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'out'
            found = digits.run_route(out, Failing(), classes=SMALL)
            self.assertEqual((found['outcome'], found['step'], found['detail']),
                             ('failed', 'readback', 'ValueError: The macro of the readback phase did not finish: '
                                                    'Error 9: Subscript out of range'))
            self.assertEqual(found['channels']['M5-written']['missing'], 2_001)
            self.assertIn('M5-written: 2001 values missing.', checked(found, out))
            with self.assertRaisesRegex(FileExistsError, 'Use a new evidence folder'):
                digits.run_route(out, StandIn(), classes=SMALL)
        with self.assertRaisesRegex(ValueError, 'never written into the repository'):
            digits.run_route(ROOT / 'tests' / 'no-such-evidence', StandIn(), classes=SMALL)
        self.assertFalse((ROOT / 'tests' / 'no-such-evidence').exists())

    def test_verify_summary(self) -> None:
        evidence = digits.summary(self.found)
        timed = digits.timed(StandIn.phase_names, StandIn.budgets)
        self.assertEqual(digits.verify_summary(evidence, classes=SMALL, budgets=timed), [])
        self.assertEqual(digits.verify_summary(json.loads(json.dumps(evidence)), classes=SMALL, budgets=timed), [])
        self.assertEqual(digits.verify_summary({'state': 'not measured'}), ['The evidence is not a measurement.'])
        self.assertEqual(digits.verify_summary(evidence, budgets=timed), ['The evidence is not for the classes '
                                                                          + ', '.join(digits.CLASSES) + '.'])
        edited = deepcopy(evidence)
        edited['phases'][1].update(seconds=500.0, budget=9999.0)
        self.assertEqual(digits.verify_summary(edited, classes=SMALL, budgets=timed),
                         ['The receipt gives the phase measure a budget of 9999.0 s, not 60.0 s.'])
        self.assertEqual(len(digits.verify_summary(evidence, classes=SMALL)), 1)
        self.assertEqual(digits.verify_summary({**evidence, 'host': 'LibreOffice'}, classes=SMALL, budgets=timed),
                         ['The evidence is not a done run in Excel for Mac.'])
        out = self.copy()
        path = out / digits.SESSION / 'back_opened.txt'
        path.write_text(''.join(f'{index} r 13\n' for index in range(1, 2_002)), encoding='ascii')
        edit_line(out / digits.SESSION / 'back_transport.txt', 40, lambda line: ['40 r 6'])
        moved = digits.summary(rescored(self.found, out))
        self.assertEqual((len(moved['channels']['M3']['refused']), moved['channels']['M3']['refused_total']),
                         (digits.SHOWN, 2_001))
        self.assertEqual(digits.verify_summary(moved, classes=SMALL, budgets=timed),
                         ['M1 is gated: 0 values moved and 1 were refused.'])
        hidden = deepcopy(evidence)
        hidden['channels']['M2']['classes']['sample'].update(exact=1_971, moved=1)
        self.assertEqual(digits.verify_summary(hidden, classes=SMALL, budgets=timed),
                         ['M2: the list of moved values does not match its count of 1.',
                          'M2: the kinds of moved values do not add up to its count of moved values.'])
        short = deepcopy(evidence)
        short['channels']['M2']['classes']['sample'].update(exact=1_971)
        self.assertEqual(digits.verify_summary(short, classes=SMALL, budgets=timed),
                         ['M2: exact, moved and refused do not add up to the 1972 values of sample.'])


if __name__ == '__main__':
    main()
