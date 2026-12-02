"""Verify live large-range Missouri draws and the source-bound interval certificate."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_ordered_two_years import DETAILS, SEARCH_2028, build_missouri_ordered_two_years
from missouri_two_year_worksheet import CASE_2028
from missouri_worksheet import CASE, SEARCH
import test_risk_missouri_ordered_two_years as small
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')
SINGLE = {**small.SINGLE, 'D26': 70_000, 'D37': 44_908.92, 'A75': None, 'B75': None, 'C75': None}
JOINT = {**small.JOINT, 'E26': 70_000, 'E37': 35_000}


class MissouriOrderedLargeRangeTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the same ordered source and held 2028 forecast as the exhaustive review."""
        cls.seed = small.MissouriOrderedTwoYearTests
        cls.seed.setUpClass()

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for ordered workbook reconciliation')
    def test_certified_and_exhaustive_modes_match_after_the_same_budget_edit(self) -> None:
        """Keep the complete $25 diagnostic and use it as a separate workbook search oracle."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.xlsm'
            self.seed.seeds().write(source, small.SINGLE)
            for name, large in (('exhaustive', False), ('certified', True)):
                build_missouri_ordered_two_years(
                    source, root / f'{name}.xlsx', self.seed.forecast, self.seed.single,
                    access_2028=Decimal(25), large_range=large,
                )
                write_values(root / f'{name}.xlsx', root / f'{name}-edit.xlsx',
                             {input_order.SHEET: input_order.fixture_entries({'D37': 7})})
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless', '--convert-to', 'xlsx',
                 '--outdir', str(calculated), str(root / 'exhaustive-edit.xlsx'), str(root / 'certified-edit.xlsx')],
                check=True, capture_output=True, text=True, timeout=65,
            )
            with (Workbook(calculated / 'exhaustive-edit.xlsx') as exhaustive,
                  Workbook(calculated / 'certified-edit.xlsx') as certified):
                for tab in (CASE, CASE_2028):
                    fields = ('B14', 'B22', 'B23', 'B26', 'B29', 'B33', 'B34', 'B35', 'B36', 'B39')
                    self.assertEqual([exhaustive[tab][cell].value for cell in fields],
                                     [certified[tab][cell].value for cell in fields])
                    self.assertEqual(certified[tab]['B22'].value, 'Ready')

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for ordered workbook reconciliation')
    def test_large_draws_clip_the_second_year_and_reselect_across_a_tax_cliff(self) -> None:
        """Reconcile changed budgets, least unpaid and a spouse draw with independent tax."""
        cases = {
            'single': (SINGLE, replace(self.seed.single, accessible_traditional=Decimal(70_000)), Decimal(70_000)),
            'joint': (JOINT, self.seed.joint, Decimal(60_000)),
            'least-unpaid': ({**SINGLE, 'D37': 44_908.93},
                             replace(self.seed.single, accessible_traditional=Decimal('50000.1')), Decimal(70_000)),
        }
        edits = {
            'budget': ({'D37': 44_908.93}, 'single'),
            'joint-budget': ({'E37': 36_000}, 'joint'),
            'state-off': ({'D136': 'CA'}, 'single'),
            'profile': ({'D137': 'Joint'}, 'single'),
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            refs = {}
            for name, (raw, facts, access) in cases.items():
                source = root / f'{name}-source.xlsm'
                self.seed.seeds().write(source, raw)
                digest = sha256(source.read_bytes()).hexdigest()
                first, second = build_missouri_ordered_two_years(
                    source, root / f'{name}.xlsx', self.seed.forecast, facts, access_2028=access, large_range=True,
                )
                refs[name] = (first.settlement, second)
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
            for name, (changes, fixture) in edits.items():
                write_values(root / f'{fixture}.xlsx', root / f'{name}.xlsx',
                             {input_order.SHEET: input_order.fixture_entries(changes)})
                if name in ('budget', 'joint-budget'):
                    seed, facts, access = cases[fixture]
                    source = root / f'{name}-source.xlsm'
                    self.seed.seeds().write(source, {**seed, **changes})
                    first, second = build_missouri_ordered_two_years(
                        source, root / f'{name}-fresh.xlsx', self.seed.forecast, facts, access_2028=access, large_range=True,
                    )
                    refs[name] = (first.settlement, second)
            write_values(root / 'single.xlsx', root / 'certificate-edit.xlsx', {SEARCH_2028: {'U9': 1}})
            write_values(root / 'state-off.xlsx', root / 'restored.xlsx',
                         {input_order.SHEET: input_order.fixture_entries({'D136': 'MO'})})
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless', '--convert-to', 'xlsx',
                 '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*cases, *edits, 'certificate-edit', 'restored'))],
                check=True, capture_output=True, text=True, timeout=65,
            )
            for name in (*refs, 'restored'):
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as book:
                    scan_errors(book)
                    self.assertTrue(book[DETAILS]['B3'].value)
                    for tab, annual in zip((CASE, CASE_2028), refs['single' if name == 'restored' else name], strict=True):
                        sheet = book[tab]
                        self.assertEqual(sheet['B22'].value, 'Ready')
                        self.assertAlmostEqual(sheet['B26'].value, float(annual.funding.quote.cash_tax_due), delta=1e-8)
                        self.assertAlmostEqual(sheet['B34'].value, float(annual.next_opening.cash), delta=1e-8)
                        self.assertAlmostEqual(sheet['B36'].value, float(annual.next_opening.bills_payable), delta=1e-8)
                        for col, owner, cents in zip('BC'[:len(annual.opening.owners)], annual.next_opening.owners,
                                                     annual.funding.owner_draw_cents, strict=True):
                            self.assertEqual(sheet[f'{col}14'].value, cents / 100)
                            self.assertEqual(Decimal(str(sheet[f'{col}33'].value)), owner.balance)
                    self.assertEqual(book[SEARCH]['A1'].value, 'Certified withdrawal intervals')
                    self.assertEqual(book[SEARCH_2028]['A1'].value, 'Certified withdrawal intervals')
            with Workbook(calculated / 'single.xlsx') as book:
                self.assertEqual(book[CASE]['B14'].value, 50_000)
                self.assertEqual(book[CASE_2028]['B13'].value, 20_000)
            with Workbook(calculated / 'budget.xlsx') as book:
                self.assertEqual(book[CASE]['B14'].value, 50_021.16)
                self.assertEqual(book[CASE_2028]['B13'].value, 19_978.84)
            with Workbook(calculated / 'least-unpaid.xlsx') as book:
                self.assertEqual(book[CASE]['B14'].value, 50_000)
                self.assertEqual(book[CASE]['B39'].value, 'Least unpaid amount')
                self.assertAlmostEqual(book[CASE]['B36'].value, .005, delta=1e-8)
            for name in ('state-off', 'profile', 'certificate-edit'):
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as book:
                    scan_errors(book)
                    for tab in (CASE, CASE_2028):
                        self.assertNotEqual(book[tab]['B22'].value, 'Ready')
                        self.assertIsNone(book[tab]['B14'].value)
                        self.assertIsNone(book[tab]['B33'].value)
