"""Verify the Oregon audit's evidence rules without a saved desktop fixture."""

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

import oregon_combined_batch_acceptance as acceptance
from xlsx_read import Cell


class NativeOregonSavedBatchAuditTests(TestCase):
    def test_requires_the_pinned_reference_before_loading_tools(self) -> None:
        root = Path('reviewed-oracle')
        for output, expected in ((['another-ref\n'], 'Use the Oregon reference'),
                                 ([acceptance.REFERENCE + '\n', ' M tools/example.py\n'], 'Use a clean')):
            with (self.subTest(output=output), patch.object(acceptance.sys, 'path', []),
                  patch.object(acceptance, 'check_output', side_effect=output)):
                with self.assertRaisesRegex(ValueError, expected):
                    acceptance._load_reference(root)
                self.assertEqual(acceptance.sys.path, [])
        with (patch.object(acceptance.sys, 'path', []),
              patch.object(acceptance, 'check_output', side_effect=[acceptance.REFERENCE + '\n', ''])):
            acceptance._load_reference(root)
            self.assertEqual(acceptance.sys.path, [str(root / 'tools')])

    def test_confirms_literal_identity_and_money_tolerance(self) -> None:
        check = acceptance.Comparison()
        check.equals(Cell('A1', 1, 'n'), 1)
        check.equals(Cell('A2', True, 'b'), True)
        check.equals(Cell('A3', 10.004, 'n'), Fraction(10), tolerance=.005)
        check.equals(Cell('A4', None, 'n'), None)
        for cell, expected in ((Cell('A5', True, 'b'), 1), (Cell('A6', 1, 'n'), True),
                               (Cell('A7', 10.006, 'n'), 10), (Cell('A8', 10, 'n', '10'), 10),
                               (Cell('A9', 0, 'n'), None)):
            with self.subTest(cell=cell), self.assertRaisesRegex(ValueError, cell.coordinate):
                check.equals(cell, expected, tolerance=.005)
        self.assertEqual(check.fields, 4)

    def test_prices_first_gap_and_preserves_ranked_obligations(self) -> None:
        row = acceptance.CashYear(**{
            key: value if key == 'year' else Fraction(value)
            for key, value in dict(year=2027, price='1.25', living=25, medical=12, qualified_medical=5,
                                   income=25, opening_brokerage=50, opening_ira=100, brokerage_draw=10, ira_draw=20,
                                   brokerage=40, ira=80, current_tax=17, tax_due=20, tax_paid=15, bill_due=46,
                                   bill_paid=44, opening_bill=9, unpaid_tax=5, unpaid_bill=2, cut='12.5').items()
        })
        trial = acceptance._trial_fields((row,), 'record')
        self.assertEqual({key: trial[key] for key in (2, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 29, 30, 33)}, {
            2: 'record', 4: 0, 5: 63, 6: Fraction('5.6'), 7: 96, 8: 120, 9: 1, 10: 10,
            11: 2027, 13: Fraction('5.6'), 14: Fraction('1.6'), 15: 4, 29: 4, 30: Fraction('1.6'), 33: 63,
        })
        self.assertEqual((trial[34], trial[35], trial[160], trial[161], trial[286]), (96, None, 120, None, 'record'))
        funding = acceptance._funding_fields(row, Fraction(6))
        self.assertEqual({key: funding[key] for key in (12, 13, 27, 28, 29, 30, 31, 32, 33, 37)}, {
            12: 15, 13: 44, 27: 120, 28: 5, 29: 2, 30: 2, 31: 9, 32: 6, 33: Fraction('12.5'), 37: 17,
        })

    def test_refuses_missing_runner_incomplete_batch_and_stale_context(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'saved.xlsm'
            workbook = Workbook()
            risk = workbook.active
            risk.title = 'Risk_Data'
            workbook.create_sheet('Risk_Trials')
            workbook.create_sheet('Funding_Path_Data')
            paths = workbook.create_sheet('Market_Paths')
            risk['Z1'], risk['Z6'], risk['Z10'], risk['AB3'] = 'current', 'partial', 3, 39
            risk['Z8'], paths['BB3'] = 'saved-record', 'changed-record'

            workbook.save(path)
            with self.assertRaisesRegex(ValueError, 'no native Excel runner'):
                acceptance.audit(path, pairs=3)

            def save_unit_fixture() -> None:
                workbook.save(path)
                # This sentinel isolates the metadata checks before the financial replay starts.
                with ZipFile(path, 'a') as archive:
                    archive.writestr('xl/vbaProject.bin', b'unit fixture only')

            save_unit_fixture()
            with self.assertRaisesRegex(ValueError, 'current batch of 39 outcomes'):
                acceptance.audit(path, pairs=3)
            risk['Z6'] = 'complete'
            save_unit_fixture()
            with self.assertRaisesRegex(ValueError, 'capture context is no longer current'):
                acceptance.audit(path, pairs=3)
