"""Hold the tracked workbook to its size and formula budget."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from workbook_budget import LONG_FORMULA, findings, load_budget, measure, measure_sheet


ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
BUDGET = ROOT / 'tests' / 'workbook_budget.json'
FRESH = os.environ.get('RISK_FRESH_WORKBOOK', '')
MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RELATIONSHIPS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
LONG = '1+' * 300 + '1'


def sheet(*cells: str) -> bytes:
    """Return a worksheet part holding the given cell elements."""
    return f'<worksheet xmlns="{MAIN}"><sheetData><row r="1">{"".join(cells)}</row></sheetData></worksheet>'.encode()


def workbook(folder: Path, sheets: dict[str, bytes], *, target: str = 'worksheets') -> Path:
    """Write a minimal workbook with the named worksheet parts."""
    path = folder / 'book.xlsx'
    names = ''.join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1))
    links = ''.join(f'<Relationship Id="rId{i}" Target="{target}/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('xl/workbook.xml',
                         f'<workbook xmlns="{MAIN}" xmlns:r="{RELATIONSHIPS}"><sheets>{names}</sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', f'<Relationships>{links}</Relationships>')
        for i, xml in enumerate(sheets.values(), 1):
            archive.writestr(f'xl/worksheets/sheet{i}.xml', xml)
    return path


class MeasureTests(TestCase):
    """Formula cells and formula lengths are counted as documented."""

    def test_a_shared_formula_counts_every_cell_and_its_text_once(self) -> None:
        xml = sheet('<c r="A1"><f t="shared" ref="A1:C1" si="0">B1+1</f><v>1</v></c>',
                    '<c r="B1"><f t="shared" si="0"/><v>2</v></c>', '<c r="C1"><f t="shared" si="0"/></c>',
                    '<c r="D1"><v>4</v></c>')
        measured = measure_sheet(xml, 10)
        self.assertEqual((measured.formula_cells, measured.longest_formula, measured.longest_cell), (3, 4, 'A1'))
        self.assertEqual((measured.xml_bytes, measured.compressed_bytes, measured.long_formulas), (len(xml), 10, 0))

    def test_length_is_the_formula_text_not_its_xml_escapes(self) -> None:
        measured = measure_sheet(sheet('<c r="B2"><f>IF(A1&lt;&gt;&quot;&quot;,1,0)</f></c>'), 0)
        self.assertEqual(measured.longest_formula, len('IF(A1<>"",1,0)'))

    def test_a_long_formula_is_counted_and_located(self) -> None:
        measured = measure_sheet(sheet('<c r="A1"><f>1</f></c>', f'<c r="Z9" s="3"><f>{LONG}</f><v>301</v></c>'), 0)
        self.assertGreater(len(LONG), LONG_FORMULA)
        self.assertEqual((measured.long_formulas, measured.longest_cell), (1, 'Z9'))

    def test_a_formula_is_long_only_past_the_threshold(self) -> None:
        at, past = '1' * LONG_FORMULA, '1' * (LONG_FORMULA + 1)
        self.assertEqual(measure_sheet(sheet(f'<c r="A1"><f>{at}</f></c>'), 0).long_formulas, 0)
        self.assertEqual(measure_sheet(sheet(f'<c r="A1"><f>{past}</f></c>'), 0).long_formulas, 1)

    def test_array_and_volatile_formulas_are_counted_apart(self) -> None:
        measured = measure_sheet(sheet('<c r="A1"><f t="array" ref="A1:A9">B1:B9*2</f></c>',
                                       '<c r="C1"><f t="dataTable" ref="C1:D4" dt2D="1" r1="A1" r2="A2"/></c>',
                                       '<c r="E1"><f>today()+1</f></c>', '<c r="F1"><f>INFORM(1)</f></c>'), 0)
        self.assertEqual((measured.formula_cells, measured.array_formulas, measured.volatile_formulas), (4, 2, 1))
        self.assertEqual(measured.formula_characters, len('B1:B9*2') + len('today()+1') + len('INFORM(1)'))

    def test_an_array_formula_is_counted_with_either_quote_style(self) -> None:
        measured = measure_sheet(sheet("""<c r="A1"><f t='array' ref="A1:A2">B1:B2*2</f></c>""",
                                       """<c r="C1"><f ref="C1:D4" t='dataTable' r1="A1"/></c>"""), 0)
        self.assertEqual((measured.formula_cells, measured.array_formulas), (2, 2))

    def test_a_volatile_name_inside_text_or_a_sheet_name_is_not_a_call(self) -> None:
        measured = measure_sheet(sheet('<c r="A1"><f>IF(A1=&quot;NOW()&quot;,1,0)</f></c>',
                                       "<c r=\"B1\"><f>'RAND('!A1+1</f></c>",
                                       '<c r="C1"><f>IF(A1=&quot;a&quot;&quot;b&quot;,RAND(),&quot;x&quot;)</f></c>'), 0)
        self.assertEqual((measured.formula_cells, measured.volatile_formulas), (3, 1))

    def test_a_formula_the_measure_cannot_read_is_refused(self) -> None:
        for cell in (f'<c s="3" r="A1"><f>{LONG}</f></c>', f'<x:c r="A1"><x:f>{LONG}</x:f></x:c>',
                     f"<c r='A1'><f>{LONG}</f></c>", f'<c r="A1"><v>1</v><f>{LONG}</f></c>',
                     f'<c r="A1"><f><![CDATA[{LONG}]]></f></c>'):
            with self.subTest(cell=cell[:20]), self.assertRaisesRegex(ValueError, 'cannot read'):
                measure_sheet(sheet(cell), 0)

    def test_a_workbook_is_measured_by_sheet_name(self) -> None:
        with TemporaryDirectory() as folder:
            path = workbook(Path(folder), {'Inputs': sheet('<c r="A1"><f>1+1</f></c>', '<c r="B1"><f>NOW()</f></c>'),
                                           'Summary': sheet(f'<c r="A1"><f>{LONG}</f></c>'),
                                           'Notes': sheet('<c r="A1"><v>2</v></c>')})
            measured = measure(path)
            self.assertEqual(measured.totals, {
                'file_bytes': path.stat().st_size, 'formula_cells': 3, 'longest_formula': 601, 'long_formulas': 1,
                'formula_characters': 609, 'array_formulas': 0, 'volatile_formulas': 1,
                'sheets': 3, 'sheet_xml_bytes': sum(item.xml_bytes for item in measured.sheets.values())})
            self.assertEqual(measured.longest(), ['Summary!A1 (601 characters)', 'Inputs!B1 (5 characters)'])

    def test_a_sheet_stored_outside_the_worksheet_folders_is_refused(self) -> None:
        with TemporaryDirectory() as folder:
            path = workbook(Path(folder), {'Inputs': sheet('<c r="A1"><f>1+1</f></c>')}, target='./worksheets')
            with self.assertRaisesRegex(ValueError, 'Inputs'):
                measure(path)


class BudgetTests(TestCase):
    """A figure over its ceiling, or without one, is a named finding."""

    def setUp(self) -> None:
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.measured = measure(workbook(Path(self.folder.name), {'Funding': sheet(
            f'<c r="C3"><f>{LONG}</f></c>', '<c r="D3"><f t="array" ref="D3:D4">NOW()+A1:A2</f></c>')}))

    def test_a_workbook_at_its_ceilings_passes(self) -> None:
        self.assertEqual(findings(self.measured, self.measured.totals), [])

    def test_each_figure_over_its_ceiling_is_named(self) -> None:
        for name, value in self.measured.totals.items():
            with self.subTest(name=name):
                found = findings(self.measured, {**self.measured.totals, name: value - 1})
                self.assertEqual(len(found), 1)
                self.assertIn(f'{name} is {value:,}, over the budget of {value - 1:,}', found[0])

    def test_a_formula_finding_names_the_longest_formula(self) -> None:
        found = findings(self.measured, {**self.measured.totals, 'longest_formula': 500})
        self.assertIn('Funding!C3 (601 characters)', found[0])

    def test_a_figure_well_under_its_ceiling_must_lower_it(self) -> None:
        totals = self.measured.totals
        self.assertEqual(findings(self.measured, {**totals, 'file_bytes': totals['file_bytes'] * 50 // 49}), [])
        for name, value in totals.items():
            with self.subTest(name=name):
                found = findings(self.measured, {**totals, name: value * 2 + 100})
                self.assertEqual(len(found), 1)
                self.assertIn(f'{name} is {value:,}, more than 2% under the budget', found[0])

    def test_a_missing_or_unknown_ceiling_is_a_finding(self) -> None:
        for missing in self.measured.totals:
            with self.subTest(missing=missing):
                budget = {name: value for name, value in self.measured.totals.items() if name != missing}
                self.assertEqual(findings(self.measured, budget), [f'the budget has no ceiling for {missing}'])
        for unknown in ('charts', 'Sheets'):
            with self.subTest(unknown=unknown):
                self.assertEqual(findings(self.measured, {**self.measured.totals, unknown: 3}),
                                 [f'the budget limits {unknown}, which is not measured'])

    def test_a_ceiling_that_is_not_a_whole_number_is_a_finding(self) -> None:
        for ceiling in (float('inf'), float('nan'), 1.5, -1, '9', None, True):
            with self.subTest(ceiling=ceiling):
                found = findings(self.measured, {**self.measured.totals, 'sheets': ceiling})
                self.assertEqual(len(found), 1)
                self.assertIn('the ceiling for sheets must be a whole number', found[0])

    def test_a_budget_file_with_a_repeated_name_or_no_number_is_refused(self) -> None:
        path = Path(self.folder.name) / 'budget.json'
        for text in ('{"sheets": 1, "sheets": 99}', '{"sheets": Infinity}', '{"sheets": NaN}', '[1]'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                path.write_text('{"build": %s}' % text)
                load_budget(path, 'build')
        path.write_text('{"build": {"sheets": 1}}')
        self.assertEqual(load_budget(path, 'build'), {'sheets': 1})
        with self.assertRaisesRegex(ValueError, 'no budget named tracked'):
            load_budget(path, 'tracked')

    def test_an_exempt_figure_is_neither_limited_nor_required(self) -> None:
        budget = {name: value for name, value in self.measured.totals.items() if name != 'file_bytes'}
        self.assertEqual(findings(self.measured, budget, exempt=('file_bytes',)), [])
        self.assertEqual(findings(self.measured, self.measured.totals, exempt=('file_bytes',)),
                         ['the budget limits file_bytes, which is not measured'])


class TrackedWorkbookTests(TestCase):
    """The released workbook and a fresh build each stay within their budget."""

    def test_the_tracked_workbook_is_within_budget(self) -> None:
        self.assertEqual(findings(measure(WORKBOOK), load_budget(BUDGET, 'tracked')), [])

    @skipUnless(FRESH, 'set RISK_FRESH_WORKBOOK to a workbook built from this source')
    def test_a_fresh_build_is_within_budget(self) -> None:
        self.assertEqual(findings(measure(FRESH), load_budget(BUDGET, 'build'), exempt=('file_bytes',)), [])
