"""Compare bounded worksheet selection with the independent California cent solver."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from author_model import author
from california_funding_worksheet import CHECK, QUOTES, CaliforniaFundingCase, read_tax_values
from california_interval_worksheet import DEFAULT_BUDGET, INTERVALS, interval_plan
from risk_engine.funding import _FundingSearch, solve_funding
from risk_engine.tax import TaxInputs
from test_risk_california_funding_worksheet import SOFFICE, SOURCE, _case, _tax


def _cases(tables: dict[str, int | float]) -> dict[str, CaliforniaFundingCase]:
    """Cover both income directions, both conversion policies and large balances."""
    single, joint = _case('Single'), _case('MFJ')
    money = joint.cash
    marketplace = replace(
        joint, cash=replace(money, aca_fpl=(joint.policy.threshold + .5) / 4,
                            aca_actual=65000, aca_benchmark=100000),
    )
    broad = replace(
        joint, income=TaxInputs(230000, investment_interest=500, qualified_dividends=1700,
                                social_security=45000, tax_exempt_interest=500),
        cash=replace(money, cash_income=277000, taxable_available=300000, traditional_available=600000,
                     roth_available=100000, basis_ratio=.60, headroom=60000, opening_traditional=600000),
    )
    loss = replace(
        joint, income=TaxInputs(joint.policy.threshold + 3),
        cash=replace(money, cash_income=joint.policy.threshold + 3, order=1, taxable_available=8, basis_ratio=1.75,
                            traditional_available=3, opening_traditional=100, headroom=5),
    )
    cases = {}
    for name, case, draw in (
        ('single', single, 10.49), ('2025', _case('Single', year=2025), 10.49),
        ('joint-retry', _case('MFJ', conversion=True), 10.49),
        ('joint-retained', _case('MFJ', conversion=True, retain=True), 10.49),
        ('marketplace', marketplace, 10.49), ('broad', broad, 520000), ('loss-from-sale', loss, 3.34),
    ):
        quote = _FundingSearch(_tax(case, tables), case.income, case.cash)
        spending = round(quote._quote(draw, False)[0] - .26, 2)
        cases[name] = replace(case, cash=replace(case.cash, required_spending=spending))
    cases['fractional'] = replace(single, income=TaxInputs(0), cash=replace(
        single.cash, cash_income=0, required_spending=.002, traditional_available=.006,
    ))
    return cases


@unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
class CaliforniaIntervalWorksheetTests(unittest.TestCase):
    """Recalculate complete funding proofs and deliberate refusal states."""

    def test_interval_search_matches_cent_solver_and_withholds_unproved_work(self) -> None:
        """Compare outcomes, predecessor, and the bounded proof using saved worksheet values."""
        assert SOFFICE is not None
        tables = read_tax_values(SOURCE)
        cases = _cases(tables)
        with TemporaryDirectory() as scratch:
            directory = Path(scratch)
            target = directory / 'output'
            target.mkdir()
            for name, case in cases.items():
                author(interval_plan(case, tables), directory / f'{name}.xlsx')
            author(interval_plan(cases['broad'], tables, budget=1), directory / 'exhausted.xlsx')
            changed = interval_plan(cases['single'], tables, budget=3)
            changed['cells']['Inputs']['B3'] = 2027
            author(changed, directory / 'future.xlsx')
            missing = interval_plan(cases['single'], tables, budget=3)
            missing['cells'][QUOTES]['W2'] = 'Missing candidate cash'
            author(missing, directory / 'quote-missing.xlsx')
            recalculated = run([
                str(SOFFICE), f'-env:UserInstallation={(directory / "profile").as_uri()}', '--headless',
                '--convert-to', 'xlsx', '--outdir', str(target), *(str(path) for path in directory.glob('*.xlsx')),
            ], capture_output=True, text=True, check=True, timeout=120)
            self.assertEqual(len(list(target.glob('*.xlsx'))), len(cases) + 3, recalculated.stdout + recalculated.stderr)
            for name, case in cases.items():
                with self.subTest(case=name):
                    self._compare(target / f'{name}.xlsx', case, tables)
            for name, status in (('exhausted', 'Search limit reached'), ('future', 'Outside candidate scope'),
                                 ('quote-missing', 'Check quotes')):
                with closing(load_workbook(target / f'{name}.xlsx', data_only=True)) as book:
                    self.assertEqual(book[CHECK]['B10'].value, status)
                    self.assertIn(book[CHECK]['B9'].value, ('', None))
                    self.assertIn(book[CHECK]['B11'].value, ('', None))

    def _compare(self, output: Path, case: CaliforniaFundingCase, tables: dict[str, int | float]) -> None:
        """Reconcile the live quote and predecessor against the dated independent settlement."""
        tax = _tax(case, tables)
        search = _FundingSearch(tax, case.income, case.cash)
        expected = solve_funding(tax, case.income, case.cash, exact=case.retain_conversion)
        with closing(load_workbook(output, data_only=True)) as book:
            result = book[CHECK]
            self.assertEqual(result['B10'].value, expected.status)
            self.assertIs(result['B7'].value, True)
            self.assertLessEqual(max(result['E25'].value, result['E26'].value), DEFAULT_BUDGET)
            for row, value in (
                (11, expected.requested_draw), (12, expected.taxable_draw), (13, expected.traditional_draw),
                (14, expected.roth_draw), (15, expected.conversion), (16, expected.tax.agi),
                (17, expected.tax.california_exemption_credit), (18, expected.tax.california_tax),
                (19, expected.tax.total_tax), (20, expected.margin),
                (22, expected.tax.aca_magi), (23, expected.premium_credit),
            ):
                self.assertAlmostEqual(result[f'B{row}'].value, value, places=7)
            quote_row = result['B9'].value
            if expected.requested_draw > 0:
                convert = search.conversion and book[QUOTES][f'D{quote_row}'].value == 1
                cents = (Decimal(str(expected.requested_draw)) * 100).to_integral_value(rounding=ROUND_CEILING)
                self.assertAlmostEqual(result['B21'].value, search._quote(float((cents - 1) / 100), convert)[0], places=7)
            if case.cash.traditional_available >= 600000:
                self.assertLess(result['E25'].value, DEFAULT_BUDGET)
                self.assertIsNotNone(book[INTERVALS]['N6'].value)
