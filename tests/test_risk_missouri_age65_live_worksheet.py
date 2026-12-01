"""Check live 2028 age-65 selections against the dated independent certificate."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from missouri_age65_worksheet import AGE65_SEARCH, build_missouri_age65_live_worksheet
from missouri_two_year_worksheet import CASE_2028, RECEIPT
from missouri_worksheet import CASE
import test_risk_missouri_age65_worksheet as worksheet
import test_risk_missouri_ordered_age65 as fixtures
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')


class MissouriAge65LiveWorksheetTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Keep the approved source edits, dates and owner confirmations."""
        cls.cases = fixtures.MissouriOrderedAge65Tests
        cls.cases.setUpClass()

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for live age-65 withdrawal reconciliation')
    def test_live_calc_carries_actual_owner_and_cash_across_the_cliff(self) -> None:
        """Reconcile live funded and unfunded outcomes, and reject damaged facts or formulas."""
        case = self.cases
        dual = replace(case.joint_2028, owners=(
            replace(case.joint_2028.owners[0], confirmed_senior_deduction=True), case.joint_2028.owners[1],
        ))
        joint = {**fixtures.JOINT, 'E26': 70_000}
        inputs = (
            ('joint', joint, case.joint_2027, case.joint_2028, Decimal(60_000)),
            ('clipped', joint, case.joint_2027, case.joint_2028, Decimal('50000.01')),
            ('working', {**fixtures.SINGLE, 'D12': 30_000.01}, case.single_2027, case.single_2028, Decimal(0)),
            ('dual', {**joint, 'E8': 63, 'E10': 65}, replace(case.joint_2027, year_end_ages=(64, 64)), dual, Decimal(60_000)),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            certificates = {}
            for name, entries, before, after, cap in inputs:
                source = root / f'{name}-source.xlsm'
                case.seeds().write(source, entries)
                digest = sha256(source.read_bytes()).hexdigest()
                output = root / f'{name}.xlsx'
                certificates[name] = build_missouri_age65_live_worksheet(
                    source, output, case.forecast, before, after, access_2028=cap,
                )
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
                with ZipFile(output) as package:
                    self.assertNotIn('xl/vbaProject.bin', package.namelist())
            edits = (
                ('before-cliff', 'joint', Decimal('46699.77')),
                ('after-cliff', 'joint', Decimal('46699.78')),
                ('least-unpaid', 'clipped', Decimal('46699.78')),
                ('working-budget', 'working', Decimal(25_000)),
                ('dual-budget', 'dual', Decimal(47_000)),
            )
            expected = {}
            for name, authored, spending in edits:
                write_values(root / f'{authored}.xlsx', root / f'{name}.xlsx', {CASE_2028: {'B41': float(spending)}})
                certificate = certificates[authored]
                expected[name] = replace(certificate.review, second=certificate.settle(spending))
            rejected = {
                'eligibility': {CASE_2028: {'C40': 0}},
                'healthcare': {CASE_2028: {'B39': 0}},
                'interval-bound': {AGE65_SEARCH: {'U9': 1}},
                'fractional-budget': {CASE_2028: {'B41': 46_699.771}},
                'over-budget': {CASE_2028: {'B41': 75_000}},
            }
            source = root / 'before-cliff.xlsx'
            for name, values in rejected.items():
                write_values(source, root / f'{name}.xlsx', values)
            formulas = {
                'budget-formula': (CASE_2028, 'B41', '=46699.77'),
                'healthcare-link': (CASE_2028, 'B20', '=B41'),
                'prior-cash-link': (CASE_2028, 'B17', '=0'),
                'selected-owner-draw': (CASE_2028, 'C14', '=0'),
                'selected-tax': (AGE65_SEARCH, 'J4', '=0'),
            }
            for name, change in formulas.items():
                case.seeds().mutate(source, root / f'{name}.xlsx', *change)
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*expected, *rejected, *formulas))],
                check=True, capture_output=True, text=True, timeout=90,
            )
            check = worksheet.MissouriAge65WorksheetTests()
            for name, annuals in expected.items():
                with self.subTest(name=name):
                    check.assert_settlement(calculated / f'{name}.xlsx', annuals)
            for name in (*rejected, *formulas):
                with self.subTest(refused=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertNotEqual(workbook[CASE_2028]['B22'].value, 'Ready')
                    for cell in ('B23', 'B24', 'B33', 'C33', 'B36', 'B43', 'B45'):
                        self.assertIsNone(workbook[CASE_2028][cell].value)
                    if name in ('fractional-budget', 'over-budget', 'budget-formula', 'healthcare-link'):
                        self.assertEqual(workbook[CASE]['B22'].value, 'Ready')
            with Workbook(calculated / 'before-cliff.xlsx') as workbook:
                search = workbook[AGE65_SEARCH]
                self.assertEqual(workbook[CASE_2028]['C14'].value, 49_999.99)
                start = next(row for row in range(9, 90) if search[f'A{row}'].value == 5_000_000)
                end = next(row for row in range(9, 90) if search[f'A{row}'].value == 5_000_001)
                self.assertEqual(search[f'G{start}'].value, 8_262_400)
                self.assertGreater(search[f'S{start}'].value, 0)
                self.assertLess(search[f'S{end}'].value, 0)
            with Workbook(calculated / 'after-cliff.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2028]['C14'].value, 50_004.55)
                self.assertEqual(workbook[CASE_2028]['B45'].value, 'First funded draw')
            with Workbook(calculated / 'least-unpaid.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2028]['C14'].value, 50_000)
                self.assertEqual(workbook[CASE_2028]['B36'].value, .00048)
                self.assertEqual(workbook[CASE_2028]['B45'].value, 'Least unpaid amount')
            with Workbook(calculated / 'selected-tax.xlsx') as workbook:
                self.assertTrue(workbook[RECEIPT]['B5'].value)
                self.assertEqual(workbook[CASE_2028]['B22'].value, 'Selected taxes or cash differ')

    def test_build_refuses_a_full_authorized_range_above_the_cash_limit(self) -> None:
        """An admissible prepared result must not admit an oversized live range."""
        case = self.cases
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'wide.xlsm'
            output = source.with_suffix('.xlsx')
            case.seeds().write(source, {**fixtures.JOINT, 'E26': 80_000})
            with self.assertRaisesRegex(ValueError, 'full authorized draw and carried cash'):
                build_missouri_age65_live_worksheet(
                    source, output, case.forecast, case.joint_2027, case.joint_2028, access_2028=Decimal(75_000),
                )
            self.assertFalse(output.exists())
