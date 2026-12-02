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


if __name__ == '__main__':
    unittest.main()
