"""Compare the standalone return-calibration formulas with an independent model."""

from math import isclose, log1p, sqrt
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as WorkbookAuthor

from native_return_precision import authored_cells
from workbook_recalc import recalculate
from xlsx_read import Workbook


_CALC = environ.get('SOFFICE_BIN') or which('soffice')
_LOG_INPUTS = (0, 1e-15, .124999999, .125000001, 1)


@skipUnless(_CALC, 'LibreOffice tests the standalone return formulas')
class NativeReturnPrecisionFormulaTests(TestCase):
    def test_calibration_matches_log1p_for_both_return_bases(self) -> None:
        """Match zero, tiny and ordinary values across the formula branch boundary."""
        mean = .1
        configurations = ((1, 1), (2, 1), (1, 0), (2, 0))
        with TemporaryDirectory(prefix='stable-return-formulas-') as directory:
            root = Path(directory)
            for basis, variation in configurations:
                with self.subTest(basis=basis, variation=variation):
                    case = root / f'{basis}-{variation}'
                    saves = case / 'saved'
                    saves.mkdir(parents=True)
                    source = case / 'calibration.xlsx'
                    book = WorkbookAuthor()
                    market = book.active
                    market.title = 'Market_Paths'
                    assets = book.create_sheet('Asset_Allocation')
                    settings = book.create_sheet('Risk_Settings')
                    settings['B9'], settings['B31'] = basis, variation
                    for address, value in authored_cells().items():
                        market[address] = value
                    deviations = []
                    for row, target in enumerate(_LOG_INPUTS, 6):
                        variance = target * (1 + target) if basis == 1 else target
                        deviation = sqrt(variance) * (1 + mean)
                        deviations.append(deviation)
                        assets[f'B{row}'], assets[f'C{row}'] = mean, deviation
                    book.save(source)
                    book.close()
                    saved = recalculate(source, saves, case / 'profile', str(_CALC), 120)
                    with Workbook(saved) as workbook:
                        for row, deviation in enumerate(deviations, 18):
                            variance = (deviation / (1 + mean) * variation) ** 2
                            log_input = variance / (.5 + sqrt(.25 + variance)) if basis == 1 else variance
                            stable_log = log1p(log_input)
                            expected = (log_input, stable_log, sqrt(stable_log), 0 if basis == 1 else -stable_log / 2)
                            for column, value in zip(('AT', 'AV', 'AR', 'AS'), expected, strict=True):
                                address = f'{column}{row}'
                                observed = workbook['Market_Paths'][address].value
                                self.assertTrue(isclose(observed, value, rel_tol=3e-14, abs_tol=0),
                                                (address, observed, value))
