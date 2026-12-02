"""Verify portable practical-width Missouri selections against their dated close."""

from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from missouri_interval_worksheet import RECEIPT, build_missouri_interval_worksheet
from missouri_worksheet import CALC, CASE, _FINE
import test_risk_missouri_2027_funding as funding_cases
from xlsx_read import Workbook, q, scan_errors, sheet_parts
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')
_CASH = {'B16': 0, 'B17': 0, 'B18': 0, 'B19': 0}
_SINGLE = {**_CASH, 'B11': 49_999.98, 'B12': 35_000, 'B13': 20_000, 'B20': 44_908.93}
_JOINT = {**_CASH, 'B5': 'Joint', 'B10': 59, 'C10': 63, 'B11': 33_879.98, 'C11': 22_120,
          'B12': 19_000, 'C12': 22_000, 'B13': 8_000, 'C13': 8_000, 'B20': 64_000}


def _shift_payment(source: Path, output: Path) -> None:
    """Move one dollar from prior tax paid into current tax without changing total cash."""
    with ZipFile(source) as original, ZipFile(output, 'x', ZIP_DEFLATED) as edited:
        target = sheet_parts(original)[CALC]
        for part in original.namelist():
            content = original.read(part)
            if part == target:
                root = ET.fromstring(content)
                formula = root.find(f'.//{q("c")}[@r="B30"]/{q("f")}')
                assert formula is not None and formula.text is not None
                formula.text = f'({formula.text})-{_FINE}'
                content = ET.tostring(root)
            edited.writestr(part, content)


class MissouriIntervalExportTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the validated 2027 federal schedule for the forecast comparisons."""
        cls.case = funding_cases.Missouri2027FundingTests
        cls.case.setUpClass()

    def test_refuses_unsupported_facts_before_creating_a_workbook(self) -> None:
        """Reject mismatched years, unknown input controls and over-width closing ledgers."""
        refuses = (
            ({**_SINGLE, 'B4': 2028}, 'Use 2027'),
            ({**_SINGLE, 'B6': 0}, 'confirm'),
            ({**_SINGLE, 'B11': '=49999.98'}, 'literal'),
            ({**_SINGLE, 'B14': 1}, 'selects the draws'),
            ({**_SINGLE, 'C11': 1}, 'second owner'),
            ({**_SINGLE, 'B11': 76_000, 'B20': 100}, '75,000 worksheet'),
            ({**_CASH, 'B11': 30_000, 'B13': 0, 'B18': 40_000, 'B20': 40_000}, '75,000 worksheet total'),
            ({**_SINGLE, 'B13': 160_000, 'B12': 200_000}, '200,000'),
            ({**_JOINT, 'B7': 2, 'C13': 22_000.01}, 'accessible and opening balance'),
        )
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / 'refused.xlsx'
            for inputs, message in refuses:
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    build_missouri_interval_worksheet(target, self.case.brackets, self.case.tables, edits=inputs)
                self.assertFalse(target.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
    def test_reprices_practical_width_selections_and_withholds_stale_receipts(self) -> None:
        """Check the boundaries, both draw orders, the unfunded answer and edit refusal."""
        cases = {
            'single-cliff': (_SINGLE, (2_118,), (Decimal('34978.82'),), 'Cash left'),
            'primary-first': ({**_JOINT, 'B7': 1}, (800_000, 507_995),
                              (Decimal('11000'), Decimal('16920.05')), 'Cash left'),
            'spouse-first': ({**_JOINT, 'B7': 2}, (507_995, 800_000),
                             (Decimal('13920.05'), Decimal('14000')), 'Cash left'),
            'unfunded': ({**_CASH, 'B11': 30_000, 'B12': 15_000, 'B13': 10_000, 'B20': 70_000},
                         (1_000_000,), (Decimal('5000'),), 'Shortfall'),
            'prior-tax-first': ({**_CASH, 'B11': 30_000, 'B12': 15_000, 'B13': 0, 'B18': 40_000, 'B20': 20_000},
                                (0,), (Decimal('15000'),), 'Shortfall'),
        }
        edits = {
            'reallocated-wages': {CASE: {'B11': 33_879.99, 'C11': 22_119.99}},
            'changed-draw': {CASE: {'B14': 7_999.99}},
            'changed-order': {CASE: {'B7': 2}},
            'changed-basis-label': {CASE: {'B8': 'Official 2027 chart'}},
            'overwritten-rate-base': {CALC: {'F54': 100_000_000_000}},
            'changed-payment-order': {},
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            calculated = root / 'calc'
            calculated.mkdir()
            receipts = {}
            for label, (facts, _, _, _) in cases.items():
                receipts[label] = build_missouri_interval_worksheet(
                    root / f'{label}.xlsx', self.case.brackets, self.case.tables, edits=facts,
                )
            for label, changed in edits.items():
                if label == 'changed-payment-order':
                    _shift_payment(root / 'prior-tax-first.xlsx', root / f'{label}.xlsx')
                else:
                    write_values(root / 'primary-first.xlsx', root / f'{label}.xlsx', changed)
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*cases, *edits))],
                check=True, capture_output=True, text=True, timeout=45,
            )
            for label, (_, draws, balances, direction) in cases.items():
                with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                    scan_errors(workbook)
                    expected = receipts[label]
                    sheet, proof = workbook[CASE], workbook[RECEIPT]
                    self.assertEqual((sheet['B22'].value, sheet['B23'].value), ('Ready', direction))
                    self.assertEqual(sheet['B39'].value, 'Least unpaid amount' if direction == 'Shortfall' else 'First funded draw')
                    self.assertEqual((proof['B3'].value, proof['B4'].value), (True, True))
                    self.assertEqual(sheet['B31'].value, 2028)
                    if label == 'prior-tax-first':
                        self.assertEqual(proof['B5'].value, 0)
                        self.assertEqual((proof['L8'].value, proof['L9'].value), (30_000, 0))
                    else:
                        self.assertGreater(proof['B5'].value, 1_000_000 - 1)
                    self.assertLess(proof['B6'].value, 350)
                    for col, cents, balance in zip('BC'[:len(draws)], draws, balances, strict=True):
                        self.assertEqual(Decimal(str(sheet[f'{col}14'].value)), Decimal(cents).scaleb(-2))
                        self.assertEqual(Decimal(str(sheet[f'{col}33'].value)), balance)
                    if len(draws) == 2:
                        self.assertEqual((sheet['B32'].value, sheet['C32'].value), (60, 64))
                    for row, amount in ((34, expected.next_opening.cash), (35, expected.next_opening.tax_payable),
                                        (36, expected.next_opening.bills_payable)):
                        self.assertAlmostEqual(sheet[f'B{row}'].value, float(amount), delta=1e-8)
                    if direction == 'Cash left':
                        self.assertLess(Decimal(proof['B18'].value), 0)
                    if label == 'single-cliff':
                        self.assertEqual((proof['G21'].value, proof['F22'].value), (2, 3))
                        self.assertEqual(Decimal(proof['I21'].value), Decimal('-.005'))
                        self.assertLess(Decimal(proof['H22'].value), Decimal('-17.63'))
                    if label == 'unfunded':
                        self.assertEqual(expected.funding.intervals[-1].last_cent, 1_000_000)
                        self.assertEqual(Decimal(proof['B17'].value), Decimal('-33435.175'))
            for label in edits:
                with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                    scan_errors(workbook)
                    sheet, proof = workbook[CASE], workbook[RECEIPT]
                    changed_calculation = label in ('overwritten-rate-base', 'changed-payment-order')
                    self.assertEqual(proof['B3'].value, changed_calculation)
                    self.assertFalse(proof['B4'].value)
                    self.assertEqual(sheet['B22'].value, 'Prepared closing differs' if changed_calculation else
                                     'Inputs changed. Rebuild the interval receipt')
                    if label == 'changed-payment-order':
                        self.assertEqual(workbook[CALC]['B31'].value, _FINE)
                        with Workbook(calculated / 'prior-tax-first.xlsx') as before:
                            for address in ('B34', 'B35', 'C35'):
                                self.assertEqual(workbook[CALC][address].value, before[CALC][address].value)
                    for address in ('B23', 'B26', 'B31', 'B33', 'C33', 'B34', 'B35', 'B36', 'B39'):
                        self.assertIsNone(sheet[address].value)
