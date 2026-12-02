"""Check live ordered Missouri searches and their dated cash handoff in Calc."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_ordered_two_years import DETAILS, build_missouri_ordered_two_years
from missouri_two_year_worksheet import CASE_2028
from missouri_worksheet import CASE
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
import test_risk_missouri_ordered_inputs as ordered
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')
SINGLE = {**ordered._SINGLE, 'D26': 20, 'D37': 10, 'D53': 63, 'A75': 'Gutter repair', 'B75': 2027, 'C75': 5}
JOINT = {**ordered._JOINT, 'E36': 36_167.68, 'E37': 15}


class MissouriOrderedTwoYearTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the genuine ordered workbook and exact original dated policy."""
        cls.seeds = ordered.MissouriOrderedInputTests
        cls.seeds.setUpClass()
        cls.forecast = Missouri2028PolicyForecast(state_chart=cls.seeds.policy, federal_index=Decimal('1.024'))
        cls.single = replace(cls.seeds.single, accessible_traditional=Decimal(10))
        cls.joint = cls.seeds.joint

    def test_refuses_unknown_policy_width_and_unmodeled_ages(self) -> None:
        """Decline a non-cent federal schedule or a household that turns 65."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / 'source.xlsm', root / 'refused.xlsx'
            self.seeds().write(source, SINGLE)
            with self.assertRaisesRegex(ValueError, r'up to \$25'):
                build_missouri_ordered_two_years(source, output, self.forecast, self.single, access_2028=Decimal(26))
            with self.assertRaisesRegex(ValueError, 'whole cents'):
                halfway = replace(self.forecast, federal_index=Decimal('1.025'))
                build_missouri_ordered_two_years(source, output, halfway, self.single, access_2028=Decimal(25))
            older = root / 'older.xlsm'
            self.seeds().write(older, {**SINGLE, 'D8': 63, 'D53': 65})
            with self.assertRaisesRegex(ValueError, 'ages 60 to 64'):
                build_missouri_ordered_two_years(
                    older, output, self.forecast, replace(self.single, year_end_ages=(64,)), access_2028=Decimal(25),
                )
            self.assertFalse(output.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for ordered workbook reconciliation')
    def test_reselects_live_budgets_and_reconciles_both_years(self) -> None:
        """Verify arrears, cash, owner access and the 2028 federal forecast."""
        cases = {'single': (SINGLE, self.single), 'retiring-joint': (JOINT, self.joint),
                 'working-joint': ({**JOINT, 'E10': 64}, self.joint)}
        edits = {
            'budget-change': {input_order.SHEET: input_order.fixture_entries({'D37': 7})},
            'state-off': {input_order.SHEET: input_order.fixture_entries({'D136': 'FL'})},
            'wrong-owner': {input_order.SHEET: input_order.fixture_entries({'D97': 2})},
            'bad-budget': {input_order.SHEET: input_order.fixture_entries({'D37': 'Draft'})},
            'above-limit': {input_order.SHEET: input_order.fixture_entries({'D37': 75_000})},
            'bad-index': {DETAILS: {'C8': 1.03}},
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            independent = {}
            for name, (entries, facts) in cases.items():
                source = root / f'{name}-source.xlsm'
                self.seeds().write(source, entries)
                digest = sha256(source.read_bytes()).hexdigest()
                first, later = build_missouri_ordered_two_years(
                    source, root / f'{name}.xlsx', self.forecast, facts, access_2028=Decimal(25),
                )
                independent[name] = (first.settlement, later)
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
            for name, change in edits.items():
                write_values(root / 'single.xlsx', root / f'{name}.xlsx', change)
            self.seeds().mutate(root / 'single.xlsx', root / 'opening-overwrite.xlsx', CASE_2028, 'B12', 10)
            for name, sheet in (('first-bills-formula', CASE), ('second-bills-formula', CASE_2028)):
                self.seeds().mutate(root / 'single.xlsx', root / f'{name}.xlsx', sheet, 'B20', '=0')
            write_values(root / 'state-off.xlsx', root / 'restored.xlsx',
                         {input_order.SHEET: input_order.fixture_entries({'D136': 'MO'})})
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless', '--convert-to', 'xlsx',
                 '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*cases, *edits, 'restored', 'opening-overwrite', 'first-bills-formula',
                                                       'second-bills-formula'))],
                check=True, capture_output=True, text=True, timeout=100,
            )
            for name in (*cases, 'restored'):
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as book:
                    scan_errors(book)
                    self.assertTrue(book[DETAILS]['B3'].value)
                    before, after = independent['single' if name == 'restored' else name]
                    for sheet, annual in ((book[CASE], before), (book[CASE_2028], after)):
                        self.assertEqual(sheet['B22'].value, 'Ready')
                        self.assertEqual(sheet['B31'].value, annual.next_opening.year)
                        self.assertAlmostEqual(sheet['B26'].value, float(annual.funding.quote.cash_tax_due), delta=1e-8)
                        self.assertAlmostEqual(sheet['B34'].value, float(annual.next_opening.cash), delta=1e-8)
                        self.assertAlmostEqual(sheet['B36'].value, float(annual.next_opening.bills_payable), delta=1e-8)
                        for col, owner, cents in zip('BC'[:len(annual.opening.owners)], annual.next_opening.owners,
                                                     annual.funding.owner_draw_cents, strict=True):
                            self.assertEqual(sheet[f'{col}14'].value, cents / 100)
                            self.assertEqual(sheet[f'{col}33'].value, owner.balance)
            with Workbook(calculated / 'budget-change.xlsx') as book:
                scan_errors(book)
                first, second = book[CASE], book[CASE_2028]
                self.assertEqual((first['B22'].value, second['B22'].value), ('Ready', 'Ready'))
                self.assertEqual((first['B20'].value, first['B14'].value, first['B36'].value), (12, 10, 2))
                self.assertEqual((second['B19'].value, second['B14'].value, second['B33'].value, second['B36'].value),
                                 (2, 9, 1, 0))
            with Workbook(calculated / 'opening-overwrite.xlsx') as book:
                scan_errors(book)
                self.assertEqual(book[CASE]['B22'].value, 'Ready')
                self.assertEqual(book[CASE_2028]['B22'].value, 'Restore the reviewed input links')
                self.assertIsNone(book[CASE_2028]['B33'].value)
            for name, sheet in (('first-bills-formula', CASE), ('second-bills-formula', CASE_2028)):
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as book:
                    scan_errors(book)
                    self.assertEqual(book[sheet]['B22'].value, 'Restore the reviewed input links')
                    self.assertIsNone(book[sheet]['B33'].value)
                    self.assertIsNone(book[CASE_2028]['B33'].value)
                    if sheet == CASE_2028:
                        self.assertEqual(book[CASE]['B22'].value, 'Ready')
            for name in edits.keys() - {'budget-change'}:
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as book:
                    scan_errors(book)
                    for sheet in (book[CASE], book[CASE_2028]):
                        self.assertNotEqual(sheet['B22'].value, 'Ready')
                        self.assertIsNone(sheet['B23'].value)
                        self.assertIsNone(sheet['B33'].value)
                    if name == 'state-off':
                        self.assertEqual(book[CASE]['B22'].value, 'Choose MO on Plan Inputs')
