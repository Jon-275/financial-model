"""Verify the private Oregon IRA credit at the worksheet's selected draw."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from fixtures import COMMON
from funding_search import ROWS, detail_column
from model_plan import _arguments
from oregon_dated_settlement import full_horizon_calendar
from oregon_ira_credit_worksheet import CREDIT_COLUMN, candidate_credit
from oregon_ordered_reader import read_catalog_ira_credit_facts
from package_macro import package_macro
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_read import Workbook


OPTION = '--test-ordered-state-catalog-ira-credit-preview'


@dataclass(frozen=True, slots=True)
class AnnualCase:
    """Hold exact inputs for a fictional taxable IRA quote in a selected year."""

    filing: str
    year: int
    primary_age: int
    spouse_age: int | None
    owner: int
    pension_balance: float
    brokerage: float
    spending: float
    ordinary: float = 0

    def inputs(self) -> dict[str, dict]:
        """Author a deterministic base and trial from the same raw case."""
        elapsed = self.year-2026
        opened = self.primary_age-elapsed
        spouse_opened = self.spouse_age-elapsed if self.spouse_age is not None else 0
        policy = 'MFJ' if self.filing == 'Joint' else 'Single'
        inputs = {
            **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': opened, 'D9': spouse_opened,
            'D10': opened+1, 'D25': self.brokerage, 'D26': self.pension_balance, 'D37': 0,
            'D51': self.brokerage, 'D52': self.ordinary, 'D53': self.primary_age,
            'D87': self.primary_age, 'D88': self.primary_age, 'D97': self.owner,
            'D98': 0, 'D101': 0, 'D116': 0, 'D117': 0, 'D127': 0,
            'D132': 0, 'D136': 'OR', 'D137': self.filing, 'D139': policy, 'D141': 2026,
            'A75': 'Fictional one-time expense', 'B75': self.year, 'C75': self.spending,
        }
        fields = {'D17': 1, 'D18': opened+1}
        if self.spouse_age is not None:
            fields['D19'] = spouse_opened+1
        if self.ordinary:
            fields['D20'] = 1
        return {'Inputs': inputs, 'State Details': fields, 'Tax_Tables': {'B219': 1},
                'Asset_Allocation': COMMON['Asset_Allocation'], 'Risk_Settings': {'B31': 0, 'B32': 0},
                'Risk_Trials': {'B3': 1}}


SINGLE = AnnualCase('Single', 2027, 63, None, 1, 35_000, 100, 17_400)
JOINT = AnnualCase('Joint', 2027, 61, 62, 2, 50_000, 225, 35_000)
CHART = AnnualCase('Single', 2028, 64, None, 1, 2_000.03, 0, 14_554.76, 12_805)
CHART_FUNDED = replace(CHART, spending=14_554.74)


class OregonIraCreditWorksheetTests(TestCase):
    def test_compiler_has_a_distinct_macro_free_mode(self) -> None:
        """Keep the new Oregon IRA mode separate from native and guard identities."""
        options = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(options.test_ordered_state_catalog_ira_credit_preview)
        self.assertFalse(options.test_ordered_state_catalog_marketplace_native)
        self.assertFalse(options.test_ordered_state_catalog_retirement_credit_guard)

    def test_candidate_uses_actual_owner_draw_and_liability(self) -> None:
        """Price explicit owner ages and cap the credit against state tax."""
        formula = candidate_credit(2028, lambda field: f'[{field}]', '[state tax]')
        for expected in ('164', '165', '166', '97', '[W]', '[AK]', '[state tax]', '7500', '15000', '30000'):
            with self.subTest(expected=expected):
                self.assertIn(expected, formula)
        self.assertEqual(candidate_credit(2032, lambda field: f'[{field}]', '[state tax]'), '0')

    def compare_annual(self, book: Workbook, case: AnnualCase) -> float:
        """Match the awarded credit, tax, withdrawals, cash and retained balances."""
        tax = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
               for cell in row if type(cell.value) in (int, float)}
        tables = TaxTables.from_cells(tax, state_policy=FLORIDA_POLICY)
        filing = 'MFJ' if case.filing == 'Joint' else 'Single'
        federal = tables.for_year(case.year, 0, 1, filing, case.primary_age, case.spouse_age or 0)
        fiscal = full_horizon_calendar().for_year(case.year, federal_tax=federal)
        pricer = OregonCandidatePricer(year=case.year, filing_status=filing, federal_tax=federal,
            income=TaxInputs(case.ordinary), primary_age=case.primary_age, spouse_age=case.spouse_age,
            income_forecast=fiscal.income_forecast, aca_actual=0, aca_benchmark=0, aca_fpl=0)
        cash = FundingInputs(cash_income=case.ordinary, required_spending=case.spending, hsa_paid=0, opening_tax_payable=0,
            taxable_available=case.brokerage, traditional_available=case.pension_balance,
            roth_available=0, mandatory=0, headroom=0, opening_traditional=case.pension_balance, basis_ratio=1,
            requested_conversion=0, order=1, conversion_allowed=False)
        facts = OregonIraFundingFacts(traditional_owner=case.owner, primary_year_end_age=case.primary_age,
                                     spouse_year_end_age=case.spouse_age, nonpension_household_income=case.ordinary)
        actual = solve_oregon_ira_credit_funding(pricer, cash, facts)
        funded = actual.funding
        line = 5+case.year-2026
        credit = detail_column(CREDIT_COLUMN) + str(1 + ROWS*(case.year-2026))
        self.assertEqual(book['Inputs']['B147'].value, 'OK')
        self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
        self.assertEqual(book['Risk_Trials']['C7'].value, 1)
        for prefix in ('', 'Trial_'):
            for sheet, field, expected in (
                ('Projection', 'V', funded.taxable_draw), ('Projection', 'W', funded.traditional_draw),
                ('Projection', 'AT', funded.tax.oregon.income_tax), ('Projection', 'AV', funded.tax.tax_due),
                ('Projection', 'BE', case.pension_balance-funded.traditional_draw),
                ('Cash_Flow', 'O', 0), ('Cash_Flow', 'Q', max(0, -funded.margin)),
            ):
                self.assertAlmostEqual(book[prefix+sheet][f'{field}{line}'].value, expected, places=6)
            self.assertAlmostEqual(book[prefix+'Funding_Calc'][credit].value, actual.retirement_credit.credit, places=6)
        self.assertGreater(actual.retirement_credit.credit, 0)
        return funded.requested_draw

    @skipUnless(SOFFICE, 'LibreOffice is needed for the Oregon IRA credit worksheet')
    def test_scoped_worksheet_uses_the_same_credit_in_base_and_trial(self) -> None:
        """Verify both filings, the chart jump, and out-of-scope facts."""
        with TemporaryDirectory(prefix='oregon-ira-credit-preview-') as directory:
            root = Path(directory)
            workbook = build(root/'draft', OPTION)
            with closing(load_workbook(workbook, read_only=True)) as source:
                self.assertFalse(source['State Details']['D17'].protection.locked)
                self.assertTrue(source['State Details']['A18'].protection.locked)
            for flags in ({'ordered_catalog_preflight': True}, {'ordered_catalog_marketplace': True}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    package_macro(workbook, root/'invalid.xlsm', **flags)
            chart = CHART.inputs()
            invalid_income = chart | {'State Details': chart['State Details'] | {'D20': None}}
            single = SINGLE.inputs()
            invalid_aca = single | {'Inputs': single['Inputs'] | {'D116': 1, 'D102': 1, 'D106': 1_000, 'D119': 2_000}}
            scenarios = {'single': single, 'joint': JOINT.inputs(), 'chart': chart, 'chart-funded': CHART_FUNDED.inputs(),
                         'income-refusal': invalid_income, 'aca-refusal': invalid_aca}
            with ThreadPoolExecutor(max_workers=2) as pool:
                pending = {name: pool.submit(calculate, workbook, root, name, inputs, compact=False)
                           for name, inputs in scenarios.items()}
                results = {name: job.result() for name, job in pending.items()}
            for name, case in (('single', SINGLE), ('joint', JOINT), ('chart', CHART), ('chart-funded', CHART_FUNDED)):
                output = results[name]
                with self.subTest(name=name), Workbook(output) as book:
                    selected = self.compare_annual(book, case)
                    if name in ('chart', 'chart-funded'):
                        self.assertEqual(selected, 2_000)
                        self.assertAlmostEqual(book['Projection']['AT7'].value, 250.25)
                        self.assertAlmostEqual(book['Cash_Flow']['Q7'].value, .01 if name == 'chart' else 0)
                    with (closing(load_workbook(output, read_only=True)) as raw,
                          closing(load_workbook(output, read_only=True, data_only=True)) as cached):
                        facts = read_catalog_ira_credit_facts(raw, cached)
                        self.assertEqual(facts.ira_literals[0], 1)
            for name, message in (('income-refusal', 'nonpension cash'), ('aca-refusal', 'Marketplace')):
                with self.subTest(name=name), Workbook(results[name]) as refused:
                    self.assertIn(message, refused['Inputs']['B147'].value)
                    self.assertEqual(refused['Inputs']['B70'].value, 0)
                    self.assertEqual(refused['Trial_Inputs']['B70'].value, 0)
                    self.assertEqual(refused['Risk_Trials']['C7'].value, 0)
            forged = root/'fake-age.xlsx'
            edit_state_cell(results['single'], forged, 'D18', formula='63')
            with closing(load_workbook(forged, read_only=True)) as raw:
                with self.assertRaisesRegex(ValueError, 'December 31, 2027 age'):
                    read_catalog_ira_credit_facts(raw, None)
