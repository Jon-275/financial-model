"""Validate the Oregon receipt and capture formulas with the installer's reader."""

from contextlib import closing
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from lxml.etree import fromstring, tostring
from openpyxl import load_workbook

from oregon_combined_native import BATCH_GUARD, CAPTURE_REF, adapt_runner, capture_formula, verify_contract
from oregon_sampled_cpi_common import CAPTURE_CELL
from oregon_sampled_cpi_comparison import AUTOMATIC_SHEET, BATCH_INPUTS_CELL
from package_macro import _runner_source
from test_risk_ordered_state_catalog_preflight import build
from xlsx_read import sheet_parts


OPTION = '--test-ordered-oregon-sampled-cpi-medicare'


class OregonCombinedNativeContractTests(TestCase):
    def test_batch_and_capture_remain_distinct(self) -> None:
        """Keep the neighbor capture intact and check batch controls before selecting a trial."""
        self.assertIn('$H$50', BATCH_GUARD)
        self.assertIn('$B$2', BATCH_GUARD)
        self.assertNotIn(CAPTURE_REF, BATCH_GUARD)
        self.assertNotIn('Risk_Trials!$B$3', BATCH_GUARD)
        formula = capture_formula('=IF(EXACT(Inputs!$B$136,"KS"),5,1)')
        self.assertTrue(formula.startswith('=IF(EXACT(Inputs!$B$136,"OR"),'))
        self.assertIn(CAPTURE_REF, formula)
        self.assertTrue(formula.endswith(',IF(EXACT(Inputs!$B$136,"KS"),5,1))'))

    def test_five_state_runner_cannot_bypass_private_route_guard(self) -> None:
        """Refuse the prior shared runner before adding any Oregon transaction code."""
        source = _runner_source(False, None, ordered=True, ordered_five_state_invested_preflight=True)
        self.assertIn('Public Sub RunMarketRisk()', source)
        with self.assertRaisesRegex(ValueError, 'Compose the guarded private six-state writer'):
            adapt_runner(source)

    def test_installer_reader_refuses_substituted_formula(self) -> None:
        """Require exact admission and capture formulas in the authored package."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = build(root / 'build', OPTION)
            with ZipFile(source) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
                xml = fromstring(archive.read('xl/workbook.xml'))
                receipt_part = sheet_parts(archive)[AUTOMATIC_SHEET]
                original = archive.read(receipt_part)
                with closing(load_workbook(source, read_only=True, keep_links=False)) as workbook:
                    verify_contract(workbook, xml)
                for cell in (CAPTURE_CELL, BATCH_INPUTS_CELL):
                    with self.subTest(cell=cell):
                        worksheet = fromstring(original)
                        formula = worksheet.find(f".//{{*}}c[@r='{cell}']/{{*}}f")
                        self.assertIsNotNone(formula)
                        formula.text = 'TRUE()'
                        edited = root / f'tampered-{cell}.xlsx'
                        with ZipFile(edited, 'w') as modified:
                            for item in archive.infolist():
                                payload = tostring(worksheet) if item.filename == receipt_part else archive.read(item)
                                modified.writestr(copy(item), payload)
                        with closing(load_workbook(edited, read_only=True, keep_links=False)) as workbook:
                            with self.assertRaisesRegex(ValueError, cell):
                                verify_contract(workbook, xml)
