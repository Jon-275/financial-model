"""Protect the Florida report path without changing published-workbook admissions."""

from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lxml import etree

from check_workbook_commit import audit_sample_workbook
from prepare_example_pdf import verify_florida_footers
from prepare_report_print import FLORIDA_REPORT_TAX_SCOPE, apply_view
from test_california_release_audit import RECORD as CALIFORNIA_RECORD, fixture, put
from xlsx_read import Sheet, address_parts, q


FLORIDA_RECORD = ('native-risk-v4|n1.00000000000000E+00|tExample plan|tFL|'
                  'tworkbook-state-policy-v2|tca-individual-v1|tfl-individual-v1|')
FLORIDA_SCOPE = 'Opening year 2026 • State tax FL • fl-individual-v1 • No Florida individual income tax'
CONTEXT = 'Retire at age 94 • Plan through age 95 • US federal taxes • Florida resident • Prepared Nov 28, 2026'


class FloridaAuditWorkbook(dict[str, Sheet]):
    @property
    def parts(self):
        return self.keys()


def florida_fixture() -> dict[str, Sheet]:
    """Build a compact fictional v4 batch for the audit unit tests."""
    book = FloridaAuditWorkbook(fixture())
    for name in ('Risk_Data', 'Risk_Trials', 'Funding_Path_Data'):
        for cells in book[name].rows.values():
            for column, cell in cells.items():
                if cell.value == CALIFORNIA_RECORD:
                    cells[column] = replace(cell, value=FLORIDA_RECORD)
    for name, address, value, formula in (
        ('Inputs', 'D10', 94, None), ('Inputs', 'D136', 'FL', None),
        ('Inputs', 'G136', 'Use CA for California or FL for Florida. The household must live there all year.', None),
        ('Inputs', 'B136', 'FL', book['Inputs']['B136'].formula),
        ('Inputs', 'B128', 0, 'IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)'),
        ('Inputs', 'B129', 'OK', 'IF(EXACT($B$136,"FL"),"OK","Check state tax jurisdiction")'),
        ('Tax_Tables', 'B266', 'workbook-state-policy-v2', None),
        ('Tax_Tables', 'A269', 'Florida state tax policy version', None),
        ('Tax_Tables', 'B269', 'fl-individual-v1', None),
        ('Risk_Data', 'Z2', 'retirement-risk-native-v4', None),
        ('Market_Paths', 'BB3', FLORIDA_RECORD, '"native-risk-v4|"&BD5'),
        ('Market_Paths', 'AL3', 'OK', 'Inputs!B129'),
        ('Summary', 'B6', CONTEXT, 'PreparationCaption'),
        ('Summary', 'B7', FLORIDA_SCOPE, 'PolicyCaption'),
        ('Annual Detail', 'B3', FLORIDA_SCOPE + ' • Scenario: Example plan', 'PolicyCaption'),
        ('Risk Results', 'B9', FLORIDA_SCOPE, 'PolicyCaption'),
    ):
        put(book[name], address, value, formula)
    return book


def audit(book: dict[str, Sheet], *, florida: bool = False, california: bool = False) -> str:
    """Isolate archive checks while exercising the exact saved Florida audit."""
    with (patch('check_workbook_commit.Workbook') as workbook,
          patch('check_workbook_commit.check_release_package'),
          patch('check_workbook_commit.check_native_package'),
          patch('check_workbook_commit.audit_package'),
          patch('check_workbook_commit.audit_fixture') as synthetic):
        workbook.return_value.__enter__.return_value = book
        result = audit_sample_workbook(Path('candidate.xlsm'), florida_candidate=florida, california_candidate=california)
        synthetic.assert_called_once_with(book)
        return result


class FloridaReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the complete compact batch once for the policy checks."""
        cls.workbook = florida_fixture()

    def test_fl_candidate_requires_its_own_mode(self) -> None:
        """Keep the Florida batch outside the frozen and California paths."""
        self.assertRegex(audit(self.workbook, florida=True), '^[0-9a-f]{64}$')
        with self.assertRaisesRegex(ValueError, '1,000-pair run'):
            audit(self.workbook)
        with self.assertRaisesRegex(ValueError, 'California candidate policy markers'):
            audit(self.workbook, california=True)
        with self.assertRaisesRegex(ValueError, 'only one'):
            audit(self.workbook, california=True, florida=True)

    def test_fl_candidate_rejects_mixed_state_outputs(self) -> None:
        """Reject a changed state, policy marker, caption, scope, or saved capture."""
        for sheet, address, value, formula, error in (
            ('Inputs', 'E136', 'FL', None, 'policy markers'),
            ('Inputs', 'B128', 12000, self.workbook['Inputs']['B128'].formula, 'state selection'),
            ('Tax_Tables', 'B268', 'mixed-filing-version', None, 'unexpected state policy data'),
            ('Tax_Tables', 'B269', 'unverified-policy', None, 'policy markers'),
            ('Risk_Data', 'Z8', CALIFORNIA_RECORD, None, 'assumption record'),
            ('Summary', 'B7', 'California', 'PolicyCaption', 'policy caption'),
            ('Summary', 'B6', 'Retire at age 94 • Prepared Nov 28, 2026', 'PreparationCaption', 'preparation caption'),
            ('Risk_Trials', 'JZ8', CALIFORNIA_RECORD, None, r'Risk_Trials!JZ8'),
        ):
            with self.subTest(sheet=sheet, address=address):
                row, _ = address_parts(address)
                rows = self.workbook[sheet].rows
                with patch.dict(rows, {row: dict(rows.get(row, {}))}):
                    put(self.workbook[sheet], address, value, formula)
                    with self.assertRaisesRegex(ValueError, error):
                        audit(self.workbook, florida=True)

    def test_print_projection_writes_only_the_selected_footer_scope(self) -> None:
        """Preserve California footer wording in ordinary reports."""
        for options, expected in (({}, 'US federal and California taxes'),
                                  ({'tax_scope': FLORIDA_REPORT_TAX_SCOPE}, FLORIDA_REPORT_TAX_SCOPE)):
            with self.subTest(expected=expected):
                sheet = etree.Element(q('worksheet'))
                etree.SubElement(sheet, q('pageSetup'))
                footer = etree.SubElement(etree.SubElement(sheet, q('headerFooter')), q('oddFooter'))
                apply_view(sheet, 'Annual Detail', 'Annual Detail', 'a4', None, (CONTEXT, 'November 28, 2026'), **options)
                self.assertEqual(footer.text, f'&L&"Arial,Regular"&9Fictional example · November 28, 2026 · {expected}.'
                                 '&R&"Arial,Regular"&9Page &P of &N')

    def test_pdf_tagging_requires_florida_footer_on_each_page(self) -> None:
        """Catch a California footer even if the rest of the tagged document is Florida."""
        date = 'November 28, 2026'

        def document(*, wrong_scope: str | None = None) -> SimpleNamespace:
            pages = []
            for number in range(1, 7):
                scope = wrong_scope if number == 3 and wrong_scope is not None else FLORIDA_REPORT_TAX_SCOPE
                footer = f'Fictional example · {date} · {scope}. Page {number} of 6'
                pages.append(SimpleNamespace(extract_text=lambda x_tolerance, footer=footer: footer))
            return SimpleNamespace(pages=pages)

        with patch('prepare_example_pdf.pdfplumber.open', return_value=nullcontext(document())):
            verify_florida_footers(Path('report.pdf'), date)
        wrong = document(wrong_scope='US federal and California taxes')
        with (patch('prepare_example_pdf.pdfplumber.open', return_value=nullcontext(wrong)),
              self.assertRaisesRegex(ValueError, 'page 3')):
            verify_florida_footers(Path('report.pdf'), date)


if __name__ == '__main__':
    unittest.main()
