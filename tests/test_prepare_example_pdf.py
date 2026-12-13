"""Cover the chart age labels and table cells in the tagged example PDF."""

from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lxml import etree
from pypdf import PdfWriter

from prepare_example_pdf import attach, data_table, element, kids, verify_age_axis
from prepare_report_print import CHART, DRAWING, sparse_age_labels, verify_report_source


AGES = ('35', '50', '65', '80', '95')


class ExamplePdfTests(unittest.TestCase):
    def check_axis(self, labels: tuple[str, ...], *, wrapped: bool = False) -> None:
        """Supply the glyph geometry reported by the PDF parser."""
        glyphs = []
        for marker, label in enumerate(labels):
            for offset, digit in enumerate(label):
                glyphs.append({'text': digit, 'mcid': marker,
                               'top': 405 + (10 * offset if wrapped else 0),
                               'x0': 105 + 60 * marker + (0 if wrapped else 4 * offset)})
        page = SimpleNamespace(width=612, lines=[{'width': 400, 'height': 0, 'top': 400}], chars=glyphs)
        with patch('prepare_example_pdf.pdfplumber.open', return_value=nullcontext(SimpleNamespace(pages=[page]))):
            verify_age_axis(Path('example.pdf'), AGES)

    def test_readable_age_labels(self) -> None:
        """Accept whole labels at the expected chart ages."""
        self.check_axis(AGES)

    def test_dense_age_labels(self) -> None:
        """Reject the extra categories emitted by a dense chart."""
        with self.assertRaisesRegex(ValueError, 'unexpected age labels'):
            self.check_axis(('35', '36', *AGES[1:]))

    def test_wrapped_age_labels(self) -> None:
        """Reject whole label text when its digits are stacked vertically."""
        with self.assertRaisesRegex(ValueError, 'wrapped age label'):
            self.check_axis(AGES, wrapped=True)

    def test_single_mac_chart_keeps_readable_ages_and_saved_series(self) -> None:
        """Convert Excel's numeric age cache without changing cached dollar values."""
        chart = etree.Element(CHART + 'plotArea')
        axis = etree.SubElement(chart, CHART + 'catAx')
        etree.SubElement(etree.SubElement(axis, CHART + 'txPr'), DRAWING + 'bodyPr', rot='-2700000')
        etree.SubElement(chart, CHART + 'legend')
        for index in range(4):
            series = etree.SubElement(chart, CHART + 'ser')
            etree.SubElement(series, CHART + 'idx', val=str(index))
            for field, start in (('cat', 62), ('val', 500)):
                reference = etree.SubElement(etree.SubElement(series, CHART + field), CHART + 'numRef')
                etree.SubElement(reference, CHART + 'f').text = 'Report_Data!RMChartPortfolioAge'
                cache = etree.SubElement(reference, CHART + 'numCache')
                etree.SubElement(cache, CHART + 'formatCode').text = 'General'
                for index in range(34):
                    point = etree.SubElement(cache, CHART + 'pt', idx=str(index))
                    etree.SubElement(point, CHART + 'v').text = str(start + index)

        for horizontal in (True, False):
            with self.subTest(horizontal=horizontal):
                print_chart = deepcopy(chart)
                sparse_age_labels(print_chart, numeric_age=True, horizontal_ages=horizontal)
                body = print_chart.find(f'{CHART}catAx/{CHART}txPr/{DRAWING}bodyPr')
                self.assertEqual(body.get('rot'), '0' if horizontal else '-2700000')
                self.assertEqual(body.get('vert'), 'horz' if horizontal else None)
                band = print_chart.find(f'{CHART}legend/{CHART}legendEntry/{CHART}delete')
                self.assertEqual(band.get('val'), '1')
                for series in print_chart.findall(CHART + 'ser'):
                    labels = series.findall(f'.//{CHART}strLit/{CHART}pt/{CHART}v')
                    self.assertEqual([label.text for label in labels if label.text.strip()], ['62', '77', '92', '95'])
                    values = series.findall(f'.//{CHART}numLit/{CHART}pt/{CHART}v')
                    self.assertEqual([int(value.text) for value in values], list(range(500, 534)))

    def test_single_report_rejects_unqualified_bytes(self) -> None:
        """Keep the Single option bound to the audited workbook and reference."""
        with TemporaryDirectory() as folder:
            workbook, reference = (Path(folder, filename) for filename in ('other.xlsm', 'other.json'))
            workbook.write_bytes(b'other workbook')
            reference.write_bytes(b'other reference')
            with self.assertRaisesRegex(ValueError, 'qualified Single Mac save'):
                verify_report_source(workbook, single_reference=reference)
            with self.assertRaisesRegex(ValueError, 'Choose one'):
                verify_report_source(workbook, single_reference=reference, florida_candidate=True)

    def test_missing_trailing_risk_table_cell(self) -> None:
        """Restore an empty unpaid amount without shifting existing cells."""
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792).indirect_reference
        for columns in (4, 5):
            with self.subTest(columns=columns):
                header = element(writer, '/TR', page)
                attach(header, [element(writer, '/TD', page).indirect_reference for _ in range(columns)])
                row = element(writer, '/TR', page)
                existing = [element(writer, '/TD', page).indirect_reference for _ in range(columns - 1)]
                attach(row, existing)

                table = data_table(writer, page, [header.indirect_reference, row.indirect_reference], columns)

                cells = kids(row)
                self.assertEqual(len(cells), columns)
                self.assertEqual(cells[:-1], existing)
                blank = cells[-1].get_object()
                self.assertEqual(blank['/S'], '/TD')
                self.assertEqual(blank.raw_get('/P'), row.indirect_reference)
                self.assertNotIn('/K', blank)
                self.assertEqual(row.raw_get('/P'), table)
                self.assertTrue(all(ref.get_object()['/S'] == '/TH' and
                                    ref.get_object()['/A']['/Scope'] == '/Column' for ref in kids(header)))


class ReleasePdfTieTests(unittest.TestCase):
    """The PDF's plan content comes from the empty release and its market content from a run of it (R1)."""

    RECORD = 'native-risk-v6|n1|tTX|'

    def book(self, folder: Path, name: str, *, status: str, run: bool, plan: object = 1_234_567,
             prepared: str = 'Prepared Dec 12, 2026', note: str = '', seed: int = 2026, record: str = RECORD) -> Path:
        """Write a small workbook with the cells the tie reads."""
        from openpyxl import Workbook

        book = Workbook()
        book.remove(book.active)
        summary = book.create_sheet('Summary')
        summary['B6'] = f'Retire at age 60 • {prepared}'
        summary['B8'] = plan
        summary['B31'] = note
        book.create_sheet('Report_Data')['AE2'] = 43_000
        results = book.create_sheet('Risk_Data')
        results['Z1'] = status
        if run:
            for address, value in {'Z6': 'complete', 'Z8': record, 'Z10': 1000, 'Z11': seed}.items():
                results[address] = value
        book.create_sheet('Market_Paths')['BB3'] = self.RECORD
        settings = book.create_sheet('Risk_Settings')
        settings['B29'], settings['B30'] = 1000, 2026
        path = folder / f'{name}.xlsx'
        book.save(path)
        return path

    def test_run_must_be_a_run_of_the_release_with_its_plan_figures(self) -> None:
        """Only market cells may differ; the run must use the release's assumptions, count and seed."""
        from example_pdf_acceptance import check_run_of_release

        with TemporaryDirectory() as directory, patch('example_pdf_acceptance.market_cells',
                                                      return_value={('Summary', 'B31')}):
            folder = Path(directory)
            release = self.book(folder, 'release', status='missing', run=False, note='Market risk has not been run.')
            run = self.book(folder, 'run', status='current', run=True, prepared='Prepared Dec 14, 2026',
                            note='Risk results are current. Run 2026-12-14 08:00')
            self.assertGreater(check_run_of_release(release, run), 0)
            for name, options, error in (
                ('moved-plan', {'plan': 1_234_568}, 'Summary!B8 differs'),
                ('other-seed', {'seed': 7}, 'pair count or seed'),
                ('other-inputs', {'record': 'native-risk-v6|n1|tOR|'}, 'different assumptions'),
                ('not-run', {'status': 'stale'}, 'not complete'),
            ):
                with self.subTest(case=name):
                    changed = self.book(folder, name, **{'status': 'current', 'run': True, **options})
                    with self.assertRaisesRegex(AssertionError, error):
                        check_run_of_release(release, changed)
            shipped_run = self.book(folder, 'shipped-run', status='current', run=True)
            with self.assertRaisesRegex(AssertionError, 'empty market results'):
                check_run_of_release(shipped_run, run)

    def test_volatile_dates_are_masked_only_when_asked(self) -> None:
        """Run times and the preparation date may differ between two runs of one release."""
        from example_pdf_acceptance import words

        first, second = 'Run 2026-12-12 12:29 • Prepared Dec 12, 2026', 'Run 2026-12-14 08:00 • Prepared Dec 14, 2026'
        self.assertEqual(words(first, volatile=True), words(second, volatile=True))
        self.assertNotEqual(words(first), words(second))


if __name__ == '__main__':
    unittest.main()
