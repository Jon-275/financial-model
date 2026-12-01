"""Verify private worksheets for every year of the guarded Missouri calendar."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_ordered_horizon import MissouriOrderedHorizon
from missouri_ordered_horizon_workbook import build_missouri_ordered_horizon_workbook
from missouri_ordered_two_years import DETAILS, _year_tabs
import test_risk_missouri_ordered_horizon as fixtures
import test_risk_missouri_ordered_inputs as ordered
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')


class MissouriOrderedHorizonWorkbookTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Share the explicitly dated private adapter fixtures."""
        cls.fixtures = fixtures.MissouriOrderedHorizonTests
        cls.fixtures.setUpClass()
        cls.single = replace(cls.fixtures.seeds.single, year_end_ages=(60,), accessible_traditional=Decimal(70_000))
        cls.joint = replace(cls.fixtures.seeds.joint, year_end_ages=(60, 60))
        cls.single_edits = {**ordered._SINGLE, **cls.fixtures.data['single']['edits']}
        cls.joint_edits = {**ordered._JOINT, **cls.fixtures.data['joint']['edits']}

    def test_refuses_scope_drift_without_writing_a_workbook(self) -> None:
        """Leave the source and output path intact when a date or owner is unconfirmed."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / 'source.xlsm', root / 'case.xlsx'
            self.fixtures.seeds().write(source, self.single_edits)
            digest = sha256(source.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'ages 60 to 64'):
                build_missouri_ordered_horizon_workbook(
                    source, output, self.fixtures.calendar, replace(self.single, year_end_ages=(61,)),
                    access_limits=self.fixtures.limits,
                )
            limits = {year: cap for year, cap in self.fixtures.limits.items() if year != 2031}
            with self.assertRaisesRegex(ValueError, 'every forecast year'):
                build_missouri_ordered_horizon_workbook(
                    source, output, self.fixtures.calendar, self.single, access_limits=limits,
                )
            self.assertFalse(output.exists())
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)

    def assert_cash_horizon(self, path: Path, horizon: MissouriOrderedHorizon) -> None:
        """Reconcile dated links, exact cents and fractional tax and cash independently."""
        with Workbook(path) as workbook:
            scan_errors(workbook)
            self.assertTrue(workbook[DETAILS]['B3'].value)
            self.assertIn('Ages 60–64', workbook[DETAILS]['A11'].value)
            self.assertEqual(workbook[input_order.SHEET]['A3'].value, 'Ready')
            for row in horizon.years:
                with self.subTest(year=row.year):
                    annual = row.settlement
                    quote = annual.funding.quote
                    opening, closing = annual.opening, annual.next_opening
                    sheet = workbook[_year_tabs(row.year)[0]]
                    self.assertEqual(sheet['B22'].value, 'Ready')
                    self.assertEqual(sheet['B4'].value, row.year)
                    self.assertEqual(sheet['B7'].value, horizon.traditional_owner)
                    self.assertEqual(sheet['B31'].value, closing.year)
                    if row.year > 2027:
                        self.assertEqual(Decimal(str(sheet['B15'].value)), row.federal_index)
                    for cell, expected in (
                        ('B16', quote.federal_payroll_tax), ('B17', opening.cash),
                        ('B18', opening.tax_payable), ('B19', opening.bills_payable),
                        ('B20', Decimal(annual.bills_due_cents).scaleb(-2)),
                        ('B24', quote.federal.federal_ordinary), ('B25', quote.missouri.tax.total_tax),
                        ('B26', quote.cash_tax_due), ('B27', annual.prior_tax_paid), ('B28', annual.current_tax_paid),
                        ('B29', annual.prior_bills_paid), ('B30', annual.current_bills_paid),
                        ('B34', closing.cash), ('B35', closing.tax_payable), ('B36', closing.bills_payable),
                    ):
                        self.assertAlmostEqual(sheet[cell].value, float(expected), delta=1e-8, msg=cell)
                    for col, start, end, draw, proposal in zip(
                        'BC'[:len(opening.owners)], opening.owners, closing.owners, annual.funding.owner_draw_cents,
                        quote.draws, strict=True,
                    ):
                        self.assertEqual(sheet[f'{col}10'].value, start.age)
                        self.assertEqual(sheet[f'{col}32'].value, end.age)
                        for cell, expected in ((12, start.balance), (13, proposal.accessible_balance),
                                               (14, Decimal(draw).scaleb(-2)), (33, end.balance)):
                            self.assertEqual(Decimal(str(sheet[f'{col}{cell}'].value)), Decimal(str(expected)))

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for live Missouri horizon reconciliation')
    def test_calc_recalculates_every_year_and_withholds_invalid_cases(self) -> None:
        """Check each five-year case, a live budget change and stale-date or carry refusal."""
        cases = {
            'single': (self.single_edits, self.single, self.fixtures.limits),
            'joint-retirement': (self.joint_edits, self.joint, self.fixtures.limits),
            'joint-working': ({**self.joint_edits, 'E10': 65}, self.joint, self.fixtures.limits),
            'carry-bills': (self.single_edits, self.single, {**self.fixtures.limits, 2030: Decimal(0)}),
            'budget': ({**self.single_edits, 'D37': 15_800}, self.single, self.fixtures.limits),
        }
        edits = {
            'budget': {input_order.SHEET: input_order.fixture_entries({'D37': 15_800})},
            'state-off': {input_order.SHEET: input_order.fixture_entries({'D136': 'FL'})},
            'profile-edit': {input_order.SHEET: input_order.fixture_entries({'D137': 'Joint'})},
            'index-edit': {DETAILS: {'F8': 1.09}},
            'cap-edit': {DETAILS: {'E9': 1}},
            'cash-year-edit': {DETAILS: {'F5': 2032}},
            'fractional-budget': {input_order.SHEET: input_order.fixture_entries({'D37': 16_000.001})},
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            horizons = {}
            for name, (values, facts, limits) in cases.items():
                source = root / f'{name}-source.xlsm'
                self.fixtures.seeds().write(source, values)
                digest = sha256(source.read_bytes()).hexdigest()
                horizons[name] = build_missouri_ordered_horizon_workbook(
                    source, root / f'{name}-build.xlsx', self.fixtures.calendar, facts, access_limits=limits,
                )
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
            original = root / 'single-build.xlsx'
            for name, values in edits.items():
                write_values(original, root / f'{name}.xlsx', values)
            write_values(root / 'state-off.xlsx', root / 'restored.xlsx',
                         {input_order.SHEET: input_order.fixture_entries({'D136': 'MO'})})
            self.fixtures.seeds().mutate(original, root / 'replace-carry.xlsx', 'Missouri 2030', 'B12', 22_000)
            self.fixtures.seeds().mutate(original, root / 'replace-bills-formula.xlsx', 'Missouri 2030', 'B20', '=0')
            calculated = root / 'calc'
            calculated.mkdir()
            inputs = [
                *(f'{name}-build' for name in cases if name != 'budget'), *edits, 'restored',
                'replace-carry', 'replace-bills-formula',
            ]
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless', '--convert-to', 'xlsx',
                 '--outdir', str(calculated), *(str(root / f'{name}.xlsx') for name in inputs)],
                check=True, capture_output=True, text=True, timeout=90,
            )
            for name, horizon in {**horizons, 'restored': horizons['single']}.items():
                suffix = '' if name in ('budget', 'restored') else '-build'
                with self.subTest(case=name):
                    self.assert_cash_horizon(calculated / f'{name}{suffix}.xlsx', horizon)
            with Workbook(calculated / 'budget.xlsx') as workbook:
                self.assertEqual(workbook['Missouri 2031']['B36'].value, 9_300)
            for name in edits.keys() - {'budget'}:
                with self.subTest(refused=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    for year in range(2027, 2032):
                        sheet = workbook[_year_tabs(year)[0]]
                        self.assertNotEqual(sheet['B22'].value, 'Ready')
                        self.assertIsNone(sheet['B33'].value)
                        self.assertIsNone(sheet['B36'].value)
            for name in ('replace-carry', 'replace-bills-formula'):
                with self.subTest(refused=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertEqual(workbook['Missouri 2029']['B22'].value, 'Ready')
                    self.assertEqual(workbook['Missouri 2030']['B22'].value, 'Restore the reviewed input links')
                    self.assertIsNone(workbook['Missouri 2030']['B33'].value)
                    self.assertEqual(workbook['Missouri 2031']['B22'].value, 'Complete the 2030 review first')
                    self.assertIsNone(workbook['Missouri 2031']['B33'].value)
