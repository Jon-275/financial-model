"""Verify a dated third Missouri cash year and the live certified owner handoff."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_ordered_two_years import CASE_2029, DETAILS, build_missouri_ordered_three_years
from missouri_two_year_worksheet import CASE_2028
from missouri_worksheet import CASE
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast, Missouri2029PolicyForecast
import test_risk_missouri_ordered_inputs as ordered
import test_risk_missouri_ordered_large_range as large
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')
SINGLE = {**large.SINGLE, 'D53': 64, 'D37': 16_000, 'A75': 'Gutter repair', 'B75': 2029, 'C75': 300}
JOINT = {**large.JOINT, 'E10': 64}


class MissouriOrderedThirdYearTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Keep the original 2028 assumptions and name the cumulative 2029 index."""
        cls.seeds = ordered.MissouriOrderedInputTests
        cls.seeds.setUpClass()
        prior = Missouri2028PolicyForecast(state_chart=cls.seeds.policy, federal_index=Decimal('1.024'))
        cls.forecast = Missouri2029PolicyForecast(prior=prior, federal_index=Decimal('1.050'))
        cls.single = replace(cls.seeds.single, accessible_traditional=Decimal(70_000))
        cls.joint = cls.seeds.joint

    def test_refuses_a_gap_or_an_unqualified_third_year(self) -> None:
        """Refuse missing policy, a decreasing index, fractional floors and an unpriced age."""
        for index in (Decimal('1.022'), Decimal('1.12'), Decimal('NaN')):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, '2029 federal index'):
                Missouri2029PolicyForecast(prior=self.forecast.prior, federal_index=index)
        with self.assertRaisesRegex(ValueError, 'explicit 2028 policy'):
            Missouri2029PolicyForecast(prior=None, federal_index=Decimal('1.050'))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'source.xlsm', root / 'refused.xlsx'
            self.seeds().write(source, SINGLE)
            with self.assertRaisesRegex(ValueError, '2029 federal index.*whole cents'):
                odd = replace(self.forecast, federal_index=Decimal('1.051'))
                build_missouri_ordered_three_years(
                    source, target, odd, self.single, access_2028=Decimal(70_000), access_2029=Decimal(70_000),
                )
            older = root / 'older.xlsm'
            self.seeds().write(older, {**SINGLE, 'D8': 62, 'D53': 65})
            with self.assertRaisesRegex(ValueError, 'ages 60 to 64'):
                build_missouri_ordered_three_years(
                    older, target, self.forecast, replace(self.single, year_end_ages=(63,)),
                    access_2028=Decimal(70_000), access_2029=Decimal(70_000),
                )
            self.assertFalse(target.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for ordered workbook reconciliation')
    def test_third_year_reconciles_live_closure_dated_forecast_and_state_gate(self) -> None:
        """Prove the carried owner, actual cash, dated costs and independently indexed tax."""
        cases = {'single': (SINGLE, self.single), 'retire': (JOINT, self.joint),
                 'workers': ({**JOINT, 'E10': 65}, self.joint),
                 'second-year-short': ({**SINGLE, 'D37': 40_000}, self.single)}
        edits = {
            'budget': {input_order.SHEET: input_order.fixture_entries({'D37': 22_000})},
            'state-off': {input_order.SHEET: input_order.fixture_entries({'D136': 'FL'})},
            'profile-edit': {input_order.SHEET: input_order.fixture_entries({'D137': 'Joint'})},
            'index-edit': {DETAILS: {'D8': 1.06}},
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            refs = {}
            for name, (values, facts) in {**cases, 'budget': ({**SINGLE, 'D37': 22_000}, self.single)}.items():
                source = root / f'{name}-source.xlsm'
                self.seeds().write(source, values)
                digest = sha256(source.read_bytes()).hexdigest()
                first, second, third = build_missouri_ordered_three_years(
                    source, root / f'{name}-build.xlsx', self.forecast, facts,
                    access_2028=Decimal(70_000), access_2029=Decimal(70_000),
                )
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
                self.assertIs(third.opening, second.next_opening)
                self.assertEqual(third.funding.quote.missouri.tax_year, 2029)
                self.assertIs(third.funding.quote.missouri.forecast.state_chart, self.forecast.state_chart)
                refs[name] = (first.settlement, second, third)
            for name, values in edits.items():
                write_values(root / 'single-build.xlsx', root / f'{name}.xlsx', values)
            write_values(root / 'state-off.xlsx', root / 'restored.xlsx',
                         {input_order.SHEET: input_order.fixture_entries({'D136': 'MO'})})
            self.seeds().mutate(root / 'single-build.xlsx', root / 'overwrite.xlsx', CASE_2029, 'B12', 38_000)
            calculated = root / 'calc'
            calculated.mkdir()
            inputs = [*(f'{name}-build' for name in cases), *edits, 'overwrite', 'restored']
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless', '--convert-to', 'xlsx',
                 '--outdir', str(calculated), *(str(root / f'{name}.xlsx') for name in inputs)],
                check=True, capture_output=True, text=True, timeout=85,
            )
            for name, annuals in {**refs, 'restored': refs['single']}.items():
                suffix = '' if name in ('budget', 'restored') else '-build'
                with self.subTest(case=name), Workbook(calculated / f'{name}{suffix}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertTrue(workbook[DETAILS]['B3'].value)
                    for tab, expected in zip((CASE, CASE_2028, CASE_2029), annuals, strict=True):
                        sheet = workbook[tab]
                        self.assertEqual(sheet['B22'].value, 'Ready')
                        self.assertEqual(sheet['B31'].value, expected.next_opening.year)
                        for cell, amount in (
                            ('B17', expected.opening.cash), ('B18', expected.opening.tax_payable),
                            ('B19', expected.opening.bills_payable), ('B26', expected.funding.quote.cash_tax_due),
                            ('B34', expected.next_opening.cash), ('B36', expected.next_opening.bills_payable),
                        ):
                            self.assertAlmostEqual(sheet[cell].value, float(amount), delta=1e-8)
                        for col, owner, cents in zip('BC'[:len(expected.opening.owners)], expected.next_opening.owners,
                                                     expected.funding.owner_draw_cents, strict=True):
                            self.assertEqual(sheet[f'{col}14'].value, cents / 100)
                            self.assertEqual(Decimal(str(sheet[f'{col}33'].value)), owner.balance)
            with Workbook(calculated / 'single-build.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2029]['B20'].value, 16_300)
                self.assertEqual(workbook[CASE_2029]['B33'].value, 21_700)
            with Workbook(calculated / 'workers-build.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2029]['B24'].value, 514)
                self.assertEqual(workbook[CASE_2029]['B15'].value, 1.05)
            for name in ('state-off', 'profile-edit', 'index-edit'):
                with Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    for tab in (CASE, CASE_2028, CASE_2029):
                        self.assertNotEqual(workbook[tab]['B22'].value, 'Ready')
                        self.assertIsNone(workbook[tab]['B33'].value)
            with Workbook(calculated / 'overwrite.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2028]['B22'].value, 'Ready')
                self.assertEqual(workbook[CASE_2029]['B22'].value, 'Restore the reviewed input links')
