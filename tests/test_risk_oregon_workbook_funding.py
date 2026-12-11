"""Verify the Oregon worksheet uses the same dated facts as the annual model."""

from dataclasses import replace
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import unittest

from author_model import author
from risk_engine.funding import FundingInputs
from risk_engine.oregon_guarded_search import solve_oregon_funding_2027
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from workbook_recalc import recalculate
from xlsx_read import Workbook

import oregon_workbook
from state_catalog import OREGON_STATUS
from fresh_risk_fixture import fresh_risk_workbook

SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
ROOT = Path(__file__).resolve().parents[1]


class Author:
    """Implement the same workbook author interface against a small fixture."""

    def __init__(self) -> None:
        self.MODULES = []
        self.cells = {}

    def put(self, sheet: str, address: str, value, _style=None) -> None:
        """Store a workbook cell for the authoring command."""
        self.cells.setdefault(sheet, {})[address] = value


class OregonWorkbookFundingTests(unittest.TestCase):
    """Check the real annual compiler's Oregon contract."""

    def test_scope_and_calculation_use_distinct_inputs(self):
        """The plan can enter the computation without a circular readiness link."""
        scope = oregon_workbook.scope_formula()
        self.assertNotIn('Projection!', scope)
        self.assertNotIn('Cash_Flow!', scope)
        self.assertIn('Tax_Tables!$B$219=1', scope)
        self.assertIn('B53=B8+1', scope)
        self.assertIn('B47=0', scope)

    def test_workbook_selection_and_price_have_separate_outputs(self):
        """The selected annual draw and its Oregon price come from the same row."""
        model = Author()
        oregon_workbook.configure(model)
        self.assertIn(oregon_workbook.SHEET, model.MODULES)
        sheet = model.cells[oregon_workbook.SHEET]
        self.assertIn(f'Inputs!{OREGON_STATUS}', sheet['B2'])
        self.assertRegex(sheet['B12'], r',A\d+/100,')
        selected_row = sheet['B12'].split(',A')[1].split('/')[0]
        for address, column in (('B13', 'N'), ('B14', 'Q'), ('B17', 'S')):
            self.assertIn(f',{column}{selected_row},', sheet[address])
        self.assertIn('Cash_Flow!$AB$6', sheet['B10'])
        self.assertIn('Healthcare!$O$6', sheet['B11'])

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Oregon formula parity')
    def test_calc_matches_independent_candidate_search(self) -> None:
        """Match the first feasible cent, or the earliest best shortfall."""
        with Workbook(fresh_risk_workbook()) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cells['B219'] = 1
        tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        empty = FundingInputs(
            cash_income=0, required_spending=0, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        cases = (
            ('exemption', 'Single', 95_000, 79_957.25, 12_000, {}),
            ('exact-exemption', 'Single', 95_000, 79_962.25, 5_001, {}),
            ('chart-jump', 'Single', 14_300, 13_894.64, 10.20, {}),
            ('joint-subtraction', 'MFJ', 249_990, 249_980, 10.20, {}),
            ('at-par-first', 'Single', 0, 125.10, 100, {'taxable_available': 70, 'headroom': 40, 'order': 2}),
            ('aca-plateau', 'Single', 55_990, 55_400, 50,
             {'taxable_available': 30, 'headroom': 10, 'order': 2, 'aca_actual': 9_000,
              'aca_benchmark': 9_500, 'aca_fpl': 14_000}),
            ('aca-fractional-band', 'Single', 23_175.89, 30_836.152, 60,
             {'taxable_available': 30, 'headroom': 10, 'order': 2, 'aca_actual': 10_000,
              'aca_benchmark': 10_000, 'aca_fpl': 17_433}),
            # 22,623.30 / 17,010 lands below 1.33 in binary64. The credit drops
            # only once another cent of traditional money follows the brokerage.
            ('aca-delayed-plateau', 'Single', 22_613.30, 30_421.15, 60,
             {'taxable_available': 30, 'headroom': 10, 'order': 2, 'aca_actual': 10_000,
              'aca_benchmark': 10_000, 'aca_fpl': 17_010}),
            ('aca-withdrawal', 'MFJ', 24_800, 34_000, 10_000,
             {'aca_actual': 10_000, 'aca_benchmark': 10_000, 'aca_fpl': 21_640}),
        )
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            target = directory / 'calculated'
            target.mkdir()
            for name, filing, wages, spend, capacity, overrides in cases:
                with self.subTest(name=name):
                    cash = replace(empty, cash_income=wages, required_spending=spend,
                                   traditional_available=capacity, opening_traditional=capacity, **overrides)
                    payroll = 0
                    year = tables.for_year(2027, 0, 1, filing, 62, 61 if filing == 'MFJ' else 0)
                    eligible = bool(cash.aca_fpl)
                    expected = solve_oregon_funding_2027(
                        tables, TaxInputs(wages, payroll_tax=payroll), cash, filing_status=filing,
                        primary_age=62, spouse_age=61 if filing == 'MFJ' else None, aca_eligible=eligible,
                    )
                    model = Author()
                    oregon_workbook.configure(model)
                    model.cells['Inputs'].update({'B4': 1, 'B14': 0, 'B48': cash.order, 'B70': 2,
                                                 'B121': 1, 'B136': 'OR', 'B147': 'OK'})
                    model.cells.update({
                        'Tax_Tables': cells,
                        'Projection': {'B6': 2027, 'C6': 62, 'D6': 61, 'F6': filing, 'H6': 1, 'I6': wages,
                                       'J6': 0, 'K6': 0, 'T6': cash.mandatory, 'U6': cash.headroom,
                                       'AL6': year.federal_deduction, 'AR6': payroll, 'BT6': wages, 'BU6': 0},
                        'Cash_Flow': {'AB6': cash.cash_income, 'D6': cash.required_spending,
                                      'E6': cash.hsa_paid, 'F6': cash.opening_tax_payable,
                                      'H6': cash.taxable_available, 'I6': cash.traditional_available,
                                      'J6': cash.roth_available},
                        'Healthcare': {'M6': cash.aca_actual, 'N6': cash.aca_benchmark, 'O6': cash.aca_fpl},
                    })
                    source = directory / f'{name}.xlsx'
                    author({'order': list(model.cells), 'cells': model.cells}, source)
                    saved = recalculate(source, target, directory / f'{name}-profile', str(SOFFICE), 45)
                    with Workbook(saved) as book:
                        calculated = book[oregon_workbook.SHEET]
                        self.assertEqual(calculated['B12'].value, expected.requested_draw)
                        self.assertAlmostEqual(calculated['B13'].value, expected.tax.oregon.taxable_income, places=7)
                        self.assertAlmostEqual(calculated['B14'].value, expected.tax.oregon.income_tax, places=7)
                        self.assertEqual(calculated['B16'].value, 'Funded' if expected.funded else 'Unfunded')
                        self.assertAlmostEqual(calculated['B17'].value, expected.margin, places=7)
