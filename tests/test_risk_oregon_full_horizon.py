"""Reconcile guarded Oregon age-105 trial and base cash settlement in Calc."""

import json
from math import ceil
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from fixtures import COMMON
from funding_search import ROWS
from model_plan import _arguments
from oregon_dated_settlement import CALENDAR_ID_ADDRESS, DATED_SCHEDULE, full_horizon_calendar
from openpyxl.utils.cell import column_index_from_string
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_real_funding import solve_oregon_funding_real
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


def example() -> dict[str, dict[str, int | float | str]]:
    """Supply a fictional retiree fixture for Calc and Mac Excel replays."""
    return {
        'Inputs': {
            **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 74, 'D9': 72, 'D10': 74,
            'D25': 5_000, 'D26': 1_000_000, 'D51': 5_000, 'D53': 95, 'D98': 0, 'D101': 0,
            'D116': 0, 'D117': 0, 'D127': 0, 'D136': 'OR', 'D137': 'Single',
            'D139': 'Single', 'D141': 2026, 'D14': .02,
            'A75': 'Fictional major repair', 'B75': 2027, 'C75': 57_000,
        },
        'Asset_Allocation': COMMON['Asset_Allocation'], 'Risk_Settings': {'B31': 1, 'B32': 1},
        'Risk_Trials': {'B3': 2205},
    }


class OregonFullHorizonTests(unittest.TestCase):
    """Verify date constraints and preserve the earlier two-year preview."""

    def assert_inactive_funding_is_blank(self, book: Workbook, years: int) -> None:
        """Match the Excel runner's guard for idle or shortened withdrawals."""
        width = column_index_from_string('AO')
        first_inactive = 2 + max(0, years - 1) * ROWS
        for row, cells in book.iter_sheet_rows('Trial_Funding_Calc'):
            if row >= first_inactive:
                for column, cell in cells.items():
                    if column <= width:
                        self.assertIn(cell.value, (None, ''), cell.coordinate)

    def test_full_horizon_mode_is_opt_in(self) -> None:
        """Keep full-horizon and two-year flags mutually exclusive."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments(['--test-oregon-full-horizon', *paths]).test_oregon_full_horizon)
        self.assertFalse(_arguments(['--test-oregon-dated-settlement', *paths]).test_oregon_full_horizon)

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Oregon workbook parity')
    def test_full_horizon_applies_dated_state_tax_and_exact_rmd(self) -> None:
        """Verify late base and stress rows from independent dated tax and balances."""
        fixtures = example()
        calendar = full_horizon_calendar()
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            plan, authored, preview, source = (out / name for name in (
                'plan.json', 'authored.xlsx', 'preview.xlsx', 'full-horizon.xlsx',
            ))
            template = ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (
                ('model_plan', ('--test-oregon-full-horizon', template, plan)),
                ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, preview)),
            ):
                run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)], check=True, capture_output=True)
            formulas = json.loads(plan.read_text())['cells']
            self.assertEqual(formulas['Funding_Calc']['BE2'], "='Inputs'!$B$70")
            self.assertEqual(formulas['Trial_Funding_Calc']['BE2'], '=Trial_Inputs!$B$70')
            for sheet in ('Funding_Calc', 'Trial_Funding_Calc', 'Inputs', 'Oregon_Dated_Schedule'):
                address, formula = max(formulas[sheet].items(), key=lambda item: len(str(item[1])))
                self.assertLessEqual(len(str(formula)), 8192, f'{sheet}!{address}')
            target = out / 'saved'
            target.mkdir()
            prepare_xlsx(preview, source, fixtures)
            saved = recalculate(source, target, out / 'profile', str(SOFFICE), 540)
            with Workbook(saved) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Trial_Inputs']['B70'].value, 32)
                self.assert_inactive_funding_is_blank(book, years=32)
                self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                self.assertEqual(book[DATED_SCHEDULE][CALENDAR_ID_ADDRESS].value, calendar.identity)
                self.assertEqual(book['Market_Paths']['AA7'].value, 0)
                self.assertAlmostEqual(book['Market_Paths']['AB7'].value, -.02, places=6)
                tax = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                       for cell in row if type(cell.value) in (int, float)}
                tables = TaxTables.from_cells(tax, state_policy=FLORIDA_POLICY)
                for name, age in (('Projection', 95), ('Trial_Projection', 105)):
                    row = 5 + age - 74
                    year = 2026 + age - 74
                    sheet = book[name]
                    self.assertEqual((sheet[f'B{row}'].value, sheet[f'C{row}'].value), (year, age))
                    divisor = book['Tax_Tables'][f'B{99+age-73}'].value
                    required = sheet[f'BE{row-1}'].value / divisor
                    self.assertGreater(required, 0)
                    self.assertAlmostEqual(sheet[f'S{row}'].value, required, places=6)
                    self.assertAlmostEqual(sheet[f'W{row}'].value, required, places=6)
                    self.assertAlmostEqual(sheet[f'BC{row-1}'].value, sheet[f'BD{row-1}'].value, places=6)
                    prefix = 'Trial_' if name.startswith('Trial') else ''
                    inflation = book[prefix+'Inputs']['B14'].value
                    federal = tables.for_year(year, inflation, sheet[f'H{row}'].value, 'Single', age, 0)
                    prices = OregonCandidatePricer(
                        year=year, filing_status='Single', federal_tax=federal, income=TaxInputs(0),
                        primary_age=age, aca_actual=0, aca_benchmark=0, aca_fpl=0,
                        income_forecast=calendar.years[year - 2027].income_forecast,
                    )
                    due = prices.price(traditional_draw=required, conversion=0, realized_gain=0)
                    self.assertAlmostEqual(sheet[f'AT{row}'].value, due.oregon.income_tax, places=6)

                    fiscal = tables.for_year(2027, inflation, sheet['H6'].value, 'Single', 75, 0)
                    first_year = OregonCandidatePricer(year=2027, filing_status='Single', federal_tax=fiscal,
                        income=TaxInputs(0), primary_age=75, aca_actual=0, aca_benchmark=0, aca_fpl=0)
                    spending = book[prefix+'Cash_Flow']['D6'].value
                    cash = FundingInputs(cash_income=0, required_spending=spending, hsa_paid=0, opening_tax_payable=0,
                        taxable_available=5_000, traditional_available=1_000_000, roth_available=0,
                        mandatory=1_000_000 / 24.6, headroom=0, opening_traditional=1_000_000, basis_ratio=1,
                        requested_conversion=0, order=1, conversion_allowed=False)
                    exact = solve_oregon_funding_real(first_year, cash)
                    gross = ceil(exact.requested_draw * 100) / 100
                    self.assertGreater(gross, cash.mandatory + 5_000)
                    self.assertAlmostEqual(sheet['V6'].value, 5_000, places=6)
                    self.assertAlmostEqual(sheet['W6'].value, gross - 5_000, places=6)

            idle = out / 'idle.xlsx'
            prepare_xlsx(preview, idle, {**fixtures, 'Risk_Trials': {'B3': 0}})
            idle_saved = recalculate(idle, target, out / 'idle-profile', str(SOFFICE), 540)
            with Workbook(idle_saved) as book:
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assert_inactive_funding_is_blank(book, years=0)

            wrong = out / 'wrong-year.xlsx'
            prepare_xlsx(preview, wrong, {**fixtures, DATED_SCHEDULE: {'A31': 2057}})
            refused = recalculate(wrong, target, out / 'wrong-profile', str(SOFFICE), 540)
            with Workbook(refused) as book:
                self.assertIn('Oregon', book['Inputs']['B147'].value)
                self.assertEqual(book['Inputs']['B70'].value, 0)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertIn(book['Trial_Projection']['AT36'].value, (None, ''))
