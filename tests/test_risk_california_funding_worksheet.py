"""Reconcile the live California comparison with independent annual funding."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal, ROUND_CEILING
from os import environ
from pathlib import Path
from shutil import which
from subprocess import run
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from author_model import author
from california_funding_worksheet import CHECK, QUOTES, CaliforniaFundingCase, candidate_plan, read_tax_values
from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.funding import FundingInputs, _FundingSearch, solve_funding
from risk_engine.tax import TaxInputs, TaxTables, YearTax


SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')
SOURCE = Path(__file__).parents[1] / 'workbook' / 'retirement-model.xlsm'


def _tax(case: CaliforniaFundingCase, tables: dict[str, int | float]) -> YearTax:
    """Bind the independent candidate to the worksheet's exact inputs."""
    return TaxTables.from_cells(tables).for_year(
        case.policy.year, case.inflation, case.tax_index, case.policy.filing_status,
        case.primary_age, case.spouse_age, california_exemption=case.policy,
    )


def _case(filing: str, *, conversion: bool = False, retain: bool = False, year: int = 2026) -> CaliforniaFundingCase:
    """Put a credit step at draw $10.50 before the $11 capacity."""
    joint = filing == 'MFJ'
    policy = CaliforniaExemptionPolicy(year, filing, personal=2 if joint else 1, senior=1, dependents=1)
    income = policy.threshold - 10
    return CaliforniaFundingCase(
        policy, TaxInputs(income), FundingInputs(
            cash_income=income, required_spending=0, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=11, roth_available=0,
            mandatory=0, headroom=100, opening_traditional=100, basis_ratio=0,
            requested_conversion=25, order=2 if joint else 1, conversion_allowed=conversion,
        ),
        primary_age=66, spouse_age=62 if joint else 0, retain_conversion=retain,
    )


@unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
class CaliforniaFundingWorksheetTests(unittest.TestCase):
    """Verify saved formulas, refusal modes and same-quote parity in headless Calc."""

    def test_funding_uses_the_same_tax_quote_and_refuses_changed_provenance(self) -> None:
        """Compare both orders and conversion policies, then edit protected scope facts."""
        assert SOFFICE is not None
        tables = read_tax_values(SOURCE)
        cases: dict[str, CaliforniaFundingCase] = {}
        joint_marketplace = _case('MFJ')
        joint_marketplace = replace(joint_marketplace, cash=replace(
            joint_marketplace.cash, aca_fpl=(joint_marketplace.policy.threshold + .5) / 4,
            aca_actual=65000, aca_benchmark=100000,
        ))
        for name, base in (
            ('single', _case('Single')), ('joint-retry', _case('MFJ', conversion=True)),
            ('joint-keep', _case('MFJ', conversion=True, retain=True)), ('prior-year', _case('Single', year=2025)),
            ('joint-marketplace', joint_marketplace),
        ):
            search = _FundingSearch(_tax(base, tables), base.income, base.cash)
            spending = round(search._quote(10.49, False)[0] - .3, 2)
            cases[name] = replace(base, cash=replace(base.cash, required_spending=spending))
        single = cases['single']
        cases['fractional'] = replace(single, income=TaxInputs(0), cash=replace(
            single.cash, cash_income=0, required_spending=.002, traditional_available=.006,
        ))

        with TemporaryDirectory() as scratch:
            directory = Path(scratch)
            target = directory / 'output'
            target.mkdir()
            sources = []
            for name, case in cases.items():
                plan = candidate_plan(case, tables)
                source = directory / f'{name}.xlsx'
                author(plan, source)
                sources.append(str(source))
            refusal = cases['joint-retry']
            refusal = replace(refusal, cash=replace(refusal.cash, traditional_available=.03))
            for name, sheet, address, value in (
                ('wrong-year', 'Inputs', 'B3', 2027), ('wrong-filing', 'Inputs', 'B4', 'Single'),
                ('wrong-state', 'Inputs', 'B5', 'TX'),
                ('wrong-version', 'Inputs', 'B6', 'ca-planning-forecast'),
                ('changed-rate', 'Tax_Tables', 'B219', 0), ('too-wide', 'Inputs', 'B36', .04),
            ):
                plan = candidate_plan(refusal, tables)
                plan['cells'][sheet][address] = value
                source = directory / f'{name}.xlsx'
                author(plan, source)
                sources.append(str(source))
            calc = run([
                str(SOFFICE), f'-env:UserInstallation={(directory / "profile").as_uri()}', '--headless',
                '--convert-to', 'xlsx', '--outdir', str(target), *sources,
            ], capture_output=True, text=True, check=True, timeout=120)
            self.assertEqual(len(list(target.glob('*.xlsx'))), len(sources), calc.stdout + calc.stderr)
            for name, case in cases.items():
                with self.subTest(case=name):
                    self._assert_result(target / f'{name}.xlsx', case, tables)
            for path in (target / Path(source).name for source in sources if Path(source).stem not in cases):
                with self.subTest(rejected=path.name), closing(load_workbook(path, data_only=True)) as book:
                    sheet = book[CHECK]
                    self.assertEqual(sheet['B10'].value, 'Outside candidate scope')
                    self.assertIn(sheet['B11'].value, (None, ''))
                    self.assertIn(book[QUOTES]['A2'].value, (None, ''))

    def _assert_result(self, output: Path, case: CaliforniaFundingCase, tables: dict[str, int | float]) -> None:
        """Compare the selected taxes, income and request with the independent ticket."""
        year = _tax(case, tables)
        expected = solve_funding(year, case.income, case.cash, exact=case.retain_conversion)
        search = _FundingSearch(year, case.income, case.cash)
        with closing(load_workbook(output, data_only=True)) as book:
            sheet = book[CHECK]
            self.assertEqual(sheet['B10'].value, expected.status)
            self.assertIs(sheet['B4'].value, True)
            self.assertIs(sheet['B5'].value, True)
            for row, value in (
                (11, expected.requested_draw), (12, expected.taxable_draw), (13, expected.traditional_draw),
                (14, expected.roth_draw), (15, expected.conversion), (16, expected.tax.agi),
                (17, expected.tax.california_exemption_credit), (18, expected.tax.california_tax),
                (19, expected.tax.total_tax), (20, expected.margin),
                (22, expected.tax.aca_magi), (23, expected.premium_credit),
            ):
                self.assertAlmostEqual(sheet[f'B{row}'].value, value, places=7)
            if expected.requested_draw > 0:
                row = sheet['B9'].value
                convert = search.conversion and book[QUOTES][f'D{row}'].value == 1
                cents = (Decimal(str(expected.requested_draw)) * 100).to_integral_value(rounding=ROUND_CEILING)
                preceding = float((cents - 1) / 100)
                self.assertAlmostEqual(sheet['B21'].value, search._quote(preceding, convert)[0], places=7)
