"""Validate the common fixed trial's cached dates, rates and source identity."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from openpyxl import Workbook

from missouri_market_path import MissouriMarketIdentity
from missouri_trial1_proof import CALIBRATION, CONTEXT, _formula_identity, _rate, read_common_missouri_trial1


class MissouriTrial1ProofTests(TestCase):
    def test_common_rates_round_to_the_explicit_decimal_grid(self) -> None:
        """Use Excel's ties-away-from-zero convention and reject invalid values."""
        self.assertEqual(_rate(-.0106181012601932), Decimal('-.010618101260'))
        self.assertEqual(_rate(.0000000000005), Decimal('.000000000001'))
        self.assertEqual(_rate(-.0000000000005), Decimal('-.000000000001'))
        for invalid in (True, '0.01', float('nan'), 1.1, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _rate(invalid)

    def test_capture_rejects_wrong_case_selector_or_shifted_year(self) -> None:
        """Read all five cached rows only on the calibrated generator-only context."""
        case = SimpleNamespace(identity=MissouriMarketIdentity('a' * 64, 2, 'MFJ', 'b' * 64))
        aged = 'c' * 64
        with TemporaryDirectory() as directory:
            out = Path(directory) / 'calibration.xlsx'
            with_book = Workbook()
            market = with_book.active
            market.title = 'Market_Paths'
            for sheet, cells in (
                (CONTEXT, {'B2': case.identity.source_sha256, 'B3': aged, 'B4': CALIBRATION,
                           'B5': True, 'B6': 2, 'B7': 'Joint', 'B8': 1}),
                ('Risk_Data', {'Z2': CALIBRATION}),
                ('Risk_Trials', {'C7': 0}), ('Trial_Inputs', {'B70': 0}),
            ):
                tab = with_book.create_sheet(sheet)
                for cell, value in cells.items():
                    tab[cell] = value
            for cell, value in {'B3': 1, 'D3': 6, 'J3': 'OK', 'A6': 2026}.items():
                market[cell] = value
            for row in range(7, 12):
                market[f'A{row}'] = 2020 + row
                market[f'F{row}'] = 0
                market[f'AB{row}'] = -.5
            with_book.save(out)
            selected = read_common_missouri_trial1(case, out, aged)
            self.assertEqual([item.year for item in selected.years], list(range(2027, 2032)))
            self.assertEqual(selected.years[-1].traditional_return, Decimal('-.5'))
            for tab, cell, wrong, message in (
                (market, 'B3', 1001, 'exact approved'),
                (with_book[CONTEXT], 'B3', 'd' * 64, 'exact approved'),
                (market, 'A8', 2029, '2027 through 2031'),
            ):
                with self.subTest(cell=cell), self.assertRaisesRegex(ValueError, message):
                    before = tab[cell].value
                    tab[cell] = wrong
                    with_book.save(out)
                    tab[cell] = before
                    read_common_missouri_trial1(case, out, aged)
            with_book.close()

    def test_rate_guard_keeps_structural_reference_through_locale_conversion(self) -> None:
        """Use formula identity in addition to numeric equality in the emitted check."""
        guard = _formula_identity('Market_Paths!AB7', 'H12', scalar_index=True)
        self.assertIn('FORMULATEXT(Market_Paths!AB7)', guard)
        self.assertIn('"$ASSET_ALLOCATION.","ASSET_ALLOCATION!"', guard)
        self.assertIn('"@INDEX(","INDEX("', guard)
        self.assertTrue(guard.endswith(',H12)'))
        for reference, stored in (('Market_Paths!A7', 'F12'), ('Market_Paths!F7', 'G12')):
            self.assertNotIn('"@INDEX("', _formula_identity(reference, stored))
