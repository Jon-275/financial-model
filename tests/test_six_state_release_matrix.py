"""Check that partial or mismatched runs cannot qualify the six-state release."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from lxml import etree

from prepare_report_print import freeze_saved_print_cells
from six_state_release_matrix import (
    CASES, equal_package, independent_result, observations, validate_spec,
)
from xlsx_read import q


def specification() -> dict:
    """Return a complete synthetic input map without running desktop Excel."""
    return {'candidate_sha256': 'a' * 64, 'seed': 2026,
            'cases': {name: {'slot': 1, 'verify': ['verified-comparator.py', '{saved}']}
                      for name in CASES}}


class SixStateMatrixEvidenceTests(TestCase):
    def test_requires_all_twelve_and_literal_slots(self) -> None:
        """Reject a missing profile or a Boolean masquerading as a scenario."""
        spec = specification()
        validate_spec(spec)
        spec['cases']['ks-single']['slot'] = True
        with self.assertRaisesRegex(ValueError, 'ks-single'):
            validate_spec(spec)
        del spec['cases']['or-joint']
        with self.assertRaisesRegex(ValueError, '12'):
            validate_spec(spec)

    def test_case_copy_ignores_zip_container_but_detects_formula_part_changes(self) -> None:
        """Accept a container rewrite only when every original package member matches."""
        with TemporaryDirectory() as directory:
            original = Path(directory) / 'original.xlsm'
            rerun = Path(directory) / 'rerun.xlsm'
            changed = Path(directory) / 'changed.xlsm'
            for path, calculation in ((original, 'same'), (rerun, 'same'), (changed, 'changed')):
                with ZipFile(path, 'x') as package:
                    package.writestr('xl/vbaProject.bin', 'macros')
                    package.writestr('xl/worksheets/sheet1.xml', calculation)
            self.assertTrue(equal_package(original, rerun))
            self.assertFalse(equal_package(original, changed))

    def test_reopen_records_a_current_capture_for_the_same_slot(self) -> None:
        """Reject stale or shortened reports and physical reopen differences."""
        fields = ['1', 'MO', 'Joint', '1000', '2026', 'current',
                  'complete', '2033', '10', '50', '90']
        line = '\n'.join(fields) + '\n'
        observations(line, line, 'mo-joint', 1, 2026, (10, 50, 90))
        with self.assertRaisesRegex(ValueError, 'reopen'):
            observations(line, line.replace('complete', 'stale'), 'mo-joint', 1, 2026, (10, 50, 90))
        with self.assertRaisesRegex(ValueError, 'requested'):
            observations(line, line, 'mo-single', 1, 2026, (10, 50, 90))

    def test_financial_comparison_must_cover_the_complete_batch(self) -> None:
        """Require the verifier to report actual compared paths and positive field counts."""
        full = '{"outcomes":2033,"ranked_histories":3,"compared_fields":50000}'
        self.assertEqual(independent_result(full)['compared_fields'], 50000)
        for incomplete in (full.replace('2033', '2032'), full.replace(':3,', ':2,'), 'Passed'):
            with self.assertRaisesRegex(ValueError, 'Independent'):
                independent_result(incomplete)

    def test_disposable_report_retains_format_and_exact_caches(self) -> None:
        """Only the print copy discards formulas, leaving caches and styles intact."""
        sheet = etree.Element(q('worksheet'))
        value = etree.SubElement(sheet, q('c'), r='B4', s='2')
        etree.SubElement(value, q('f')).text = 'A1/3'
        etree.SubElement(value, q('v')).text = '326.64'
        quote = etree.SubElement(sheet, q('c'), r='B5', t='str')
        etree.SubElement(quote, q('f')).text = '"Reviewed"'
        etree.SubElement(quote, q('v')).text = 'Reviewed'
        freeze_saved_print_cells(sheet)
        self.assertIsNone(value.find(q('f')))
        self.assertIsNone(quote.find(q('f')))
        self.assertEqual((value.findtext(q('v')), value.get('s')), ('326.64', '2'))
        self.assertEqual((quote.findtext(q('v')), quote.get('t')), ('Reviewed', 'str'))
