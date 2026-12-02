"""Reconcile tax-first annual settlement and exact next-year opening balances."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from model_plan import _arguments
from oregon_combined_credit_search import SHEET as SEARCH
from oregon_combined_credit_settlement import SCHEMA, SHEET
from package_macro import package_macro
import test_risk_oregon_combined_credit_quote as quote_cases
import test_risk_oregon_combined_credit_search as search_cases
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_ordered_state_catalog_preflight import build, calculate
from xlsx_read import Workbook


OPTION = '--test-oregon-combined-credit-settlement'
decimal = search_cases.decimal


@dataclass(frozen=True, slots=True)
class AnnualCase:
    """Distinguish current bills, opening obligations, and full/eligible IRA balances."""

    cash: search_cases.Cash
    opening_spending: Decimal
    full_ira: Decimal

    def overrides(self) -> dict[str, dict]:
        """Supply explicit opening balances alongside the current year's facts."""
        values = self.cash.overrides()
        values[SEARCH].update(B20=float(self.opening_spending), B21=float(self.full_ira))
        return values


class OregonCreditSettlementTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Initialize the independent candidate replay used by the annual ledger."""
        cls.reference = search_cases.OregonCombinedCreditSearchTests()
        cls.reference.setUpClass()

    def test_settlement_uses_its_own_build_option(self) -> None:
        """Require a different workbook identity for settlement."""
        args = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(args.test_oregon_combined_credit_settlement)
        self.assertFalse(args.test_oregon_combined_credit_funding)
        self.assertFalse(args.test_ordered_state_catalog_marketplace_native)

    def reference_settlement(self, case: AnnualCase) -> tuple[Decimal, dict[int, Decimal]]:
        """Replay each candidate, then pay verified tax, old bills and current expenses."""
        cash = case.cash
        total_spending = cash.spending + case.opening_spending
        requested, (margin, brokerage, ira, taxes) = self.reference.direct(replace(cash, spending=total_spending))
        premium, retirement, current_tax = map(decimal, (taxes['B7'], taxes['B8'], taxes['B11']))
        available = cash.income + premium + brokerage + ira
        outstanding = current_tax + cash.prior_tax
        tax_paid = min(available, outstanding)
        old_bills_paid = min(available-tax_paid, case.opening_spending)
        current_paid = min(available-tax_paid-old_bills_paid, cash.spending)
        cash_to_brokerage = available-tax_paid-old_bills_paid-current_paid
        closing_spending = total_spending-old_bills_paid-current_paid
        closing_tax = outstanding-tax_paid
        shortfall = closing_tax+closing_spending
        closing_brokerage = cash.brokerage-brokerage+cash_to_brokerage
        self.assertAlmostEqual(cash_to_brokerage-shortfall, margin, places=8)
        return requested, {
            12: available, 13: premium, 14: retirement, 15: current_tax, 16: cash.prior_tax, 17: tax_paid,
            18: case.opening_spending, 19: old_bills_paid, 20: cash.spending, 21: current_paid,
            22: closing_tax, 23: closing_spending, 24: cash_to_brokerage, 25: shortfall,
            28: decimal(cash.quote.year+1), 29: cash.brokerage, 30: brokerage, 31: closing_brokerage,
            32: closing_brokerage, 33: case.full_ira, 34: ira, 35: case.full_ira-ira,
        }

    def cases(self) -> dict[str, AnnualCase]:
        """Make a 2027–28 rollover and a separate cash-limited joint-obligation refusal witness."""
        chart = search_cases.Cash(replace(quote_cases.JOINT, ordinary=26_620), decimal('1999.97'), decimal('2000.03'))
        old_bills = decimal('20.125')
        old_cash = self.reference.around(chart, '2000', '.001')
        first = AnnualCase(replace(old_cash, spending=old_cash.spending-old_bills), old_bills, decimal('3000.0075'))
        _, closing = self.reference_settlement(first)
        self.assertEqual((closing[22], closing[23],closing[32],closing[35]),
                         (0, decimal('.001'), 0, decimal('1000.0075')))
        following = replace(chart, quote=replace(chart.quote, year=2028, primary=62, spouse=63, inflation=250),
                            mandatory=decimal('.0025'), ira=closing[35], brokerage=closing[32], prior_tax=closing[22],
                            spending=decimal(24_000), income=decimal(32_000))
        second = AnnualCase(following, closing[23], closing[35])
        tax_limited = search_cases.Cash(replace(quote_cases.PROJECTED_SINGLE, ordinary=108_000),
            mandatory=decimal('999.98'), ira=decimal('1000.0125'), brokerage=decimal('100.0125'),
            spending=decimal(12_000), income=decimal(1), prior_tax=decimal('5000.0315'))
        third = AnnualCase(tax_limited, decimal('100.235'), decimal('1050.014'))
        return {'2027-spending-carry': first, '2028-opening-rollover': second, '2028-tax-limited': third}

    def compare(self, book: Workbook, name: str, case: AnnualCase) -> dict[int, Decimal]:
        """Check certified state, annual policy labels, and all cash and account outputs."""
        requested, expected = self.reference_settlement(case)
        ledger = book[SHEET]
        forecast = case.cash.quote.year == 2028
        self.assertEqual(ledger['B5'].value, 'Funded' if expected[25] == 0 else 'Unfunded')
        self.assertEqual(ledger['B6'].value, case.cash.quote.year)
        self.assertIn('2028 forecast' if forecast else 'Published 2027', ledger['B7'].value)
        self.assertIn('2028 forecast' if forecast else '2027 coverage', ledger['B8'].value)
        self.assertIn('2028 CPI-U forecast' if forecast else '2027 nominal estimate', ledger['B9'].value)
        self.assertAlmostEqual(book[SEARCH]['B6'].value, float(requested), places=8)
        self.assertEqual((book['Inputs']['B70'].value, book['Trial_Inputs']['B70'].value), (0,0))
        self.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
        for row, amount in expected.items():
            self.assertAlmostEqual(ledger[f'B{row}'].value, float(amount), places=7, msg=f'{name}!B{row}')
        return expected

    @skipUnless(SOFFICE, 'LibreOffice is needed for the Oregon annual settlement preview')
    def test_exact_annual_settlement_and_rollover(self) -> None:
        """Exercise both calendar years, existing debts, fractional basis, and a refused intake."""
        samples = self.cases()
        with TemporaryDirectory(prefix='oregon-credit-settlement-') as directory:
            root = Path(directory)
            workbook = build(root/'draft', OPTION)
            with ZipFile(workbook) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with closing(load_workbook(workbook, read_only=True)) as raw:
                self.assertFalse(raw[SEARCH]['B20'].protection.locked)
                self.assertFalse(raw[SEARCH]['B21'].protection.locked)
                self.assertTrue(raw[SHEET]['B32'].protection.locked)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, root/'refused.xlsm')
            refused = samples['2028-tax-limited'].overrides()
            refused[SEARCH]['B21'] = 999.98
            short_budget = samples['2028-tax-limited'].overrides()
            short_budget[SEARCH]['B15'] = 11_999.9999
            overrides = {key: item.overrides() for key,item in samples.items()} | {
                'inaccessible-ira': refused, 'incomplete-premium-budget': short_budget,
            }
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {key: pool.submit(calculate,workbook,root,key,values) for key,values in overrides.items()}
                results = {key: job.result() for key,job in jobs.items()}
            for name, case in samples.items():
                with self.subTest(name=name), Workbook(results[name]) as book:
                    expected = self.compare(book,name,case)
                    if name == '2027-spending-carry':
                        self.assertGreater(min(expected[13],expected[14]), 0)
                        self.assertEqual(expected[19], case.opening_spending)
                        self.assertEqual(expected[23], decimal('.001'))
                    elif name == '2028-opening-rollover':
                        self.assertGreater(expected[24], 0)
                        self.assertEqual(expected[19], decimal('.001'))
                    else:
                        self.assertGreater(expected[22], 0)
                        self.assertEqual((expected[19],expected[21],expected[32]), (0,0,0))
                        self.assertEqual(expected[30], decimal('100.0125'))
                        self.assertEqual(expected[35], decimal('50.0015'))
            with (Workbook(results['2027-spending-carry']) as first,
                  Workbook(results['2028-opening-rollover']) as second):
                for close_row, open_row in ((22, 16), (23, 20), (32, 17), (35, 21)):
                    self.assertAlmostEqual(first[SHEET][f'B{close_row}'].value, second[SEARCH][f'B{open_row}'].value, places=8)
            for name in ('inaccessible-ira','incomplete-premium-budget'):
                with self.subTest(name=name), Workbook(results[name]) as book:
                    self.assertIn('cash and account', book[SHEET]['B5'].value)
                    self.assertIsNone(book[SHEET]['B17'].value)
                    self.assertIsNone(book[SHEET]['B32'].value)
