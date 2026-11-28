"""Check the isolated separate-return workbook and its saved reconciliation."""

from decimal import Context, localcontext
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook

from check_workbook_commit import audit_sample_workbook
from mfs_workbook import write_mfs_workbook
from package_macro import package_macro
from risk_engine.mfs_allocation import UnsupportedMfsCase
from risk_engine.scenario import load_scenario
from workbook_recalc import recalculate


SHEETS = ['MFS Diagnostic', 'MFS Inputs', 'MFS Returns', 'MFS Audit']
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
FIXTURE = Path(__file__).parent / 'fixtures' / 'mfs_funding_2026.json'


def at_limit(limit: int) -> bytes:
    """Vary the policy cap on the independently verified fictional case."""
    return json.dumps({**json.loads(FIXTURE.read_bytes()), 'max_draw': limit}).encode('utf-8')


class MfsWorkbookTests(unittest.TestCase):
    def test_read_only_layout_and_visible_cash_witness(self) -> None:
        """Trace qualified inputs through two returns and a single cash ledger."""
        source = FIXTURE.read_bytes()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'case.xlsx'
            with localcontext(Context(prec=8)):
                write_mfs_workbook(source, path)
            with ZipFile(path) as archive:
                self.assertFalse(any('vba' in part.lower() or 'externallinks' in part.lower()
                                     for part in archive.namelist()))
            book = load_workbook(path)
            self.addCleanup(book.close)
            self.assertEqual(book.sheetnames, SHEETS)
            self.assertEqual(book.defined_names['_MFS_DIAGNOSTIC_V1'].attr_text, "'MFS Diagnostic'!$B$2")
            self.assertTrue(book.security.lockStructure)
            self.assertTrue(all(sheet.protection.sheet for sheet in book))
            self.assertEqual(book[SHEETS[0]]['B2'].value, 'mfs-2026-one-year-v1')
            self.assertEqual(book[SHEETS[1]]['B2'].value, sha256(source).hexdigest())
            self.assertEqual(book[SHEETS[0]]['B5'].value, 'Covered')
            self.assertEqual(book[SHEETS[0]]['B7'].value, 25001)
            self.assertEqual(book[SHEETS[0]]['B13'].value, '=B6+B7-B8-B12')
            self.assertIn('0.0000', book[SHEETS[0]]['B13'].number_format)
            self.assertEqual(book[SHEETS[2]]['B19'].value, '=SUM(B14:B15,B17:B18)')
            self.assertEqual(book[SHEETS[3]]['B19'].value, 25000)
            self.assertAlmostEqual(book[SHEETS[3]]['B20'].value, -0.718, places=9)

    def test_workbook_stays_outside_native_market_and_release_paths(self) -> None:
        """Deny the actual generated snapshot through all product entry points."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'case.xlsx'
            write_mfs_workbook(FIXTURE.read_bytes(), path)
            with self.assertRaisesRegex(ValueError, 'one-year MFS diagnostic'):
                package_macro(path, path.with_suffix('.xlsm'))
            with self.assertRaisesRegex(ValueError, 'Phase 2 workbook sheets'):
                load_scenario(path)
            for state_candidate in (False, True):
                with self.subTest(state_candidate=state_candidate), self.assertRaises(AssertionError):
                    audit_sample_workbook(path, california_candidate=state_candidate)
            self.assertFalse(path.with_suffix('.xlsm').exists())

    def test_unsupported_case_preserves_existing_output(self) -> None:
        """Avoid publishing an unsupported case or replacing prior evidence."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'case.xlsx'
            with self.assertRaises(UnsupportedMfsCase) as error:
                write_mfs_workbook(at_limit(100_000), path)
            self.assertEqual(error.exception.reason, 'income_range')
            self.assertFalse(path.exists())
            path.write_bytes(b'prior evidence')
            with self.assertRaises(FileExistsError):
                write_mfs_workbook(FIXTURE.read_bytes(), path)
            self.assertEqual(path.read_bytes(), b'prior evidence')

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_calc_recalculates_covered_and_capped_cases(self) -> None:
        """Open, recalculate and save both decisions in an isolated Calc profile."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'recalculated'
            output.mkdir()
            cases = ((60000, 'Covered', 25001, 0.0572), (25000, 'Shortfall at draw limit', 25000, -0.718))
            for limit, status, draw, margin in cases:
                with self.subTest(limit=limit):
                    path = root / f'case-{limit}.xlsx'
                    write_mfs_workbook(at_limit(limit), path)
                    saved = recalculate(path, output, root / 'profile', str(SOFFICE), 45)
                    book = load_workbook(saved, data_only=True)
                    self.addCleanup(book.close)
                    decision, audit = book[SHEETS[0]], book[SHEETS[3]]
                    self.assertEqual((decision['B5'].value, decision['B7'].value), (status, draw))
                    self.assertAlmostEqual(decision['B13'].value, margin, places=7)
                    self.assertEqual(decision['B15'].value, 100000 - draw)
                    self.assertTrue(all(audit[f'D{row}'].value == 'Matches' for row in range(3, 17)))
                    self.assertEqual(audit['B21'].value, 'Pass')
