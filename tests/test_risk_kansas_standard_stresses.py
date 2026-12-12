"""Reconcile the guarded Kansas stress preview with independent market and tax calculations."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from io import StringIO
from json import loads
import os
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from typing import NamedTuple
import unittest
from zipfile import ZipFile

from model_plan import _arguments
from openpyxl import Workbook as RawWorkbook
from package_macro import _require_compatible_layout
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from state_policy import KANSAS_PLANNING_POLICY
import test_risk_kansas_dated_settlement as dated
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


FLAG = '--test-kansas-standard-stresses'
SCHEMA = 'workbook-kansas-stress-preview-v1'
SHEET = 'Kansas_Market_Receipt'
MEANS = (0., .07, .03, .02, .03)
VOLATILITIES = (.20, .15, .06, .01, .13)
IDENTITY = tuple(tuple(int(i == j) for j in range(5)) for i in range(5))
MIX = ((1, 0, 0, 0, 0), (.7, 0, .3, 0, 0), (.6, .4, 0, 0, 0), (.3, 0, .7, 0, 0))
SETTINGS = {'B5': 2, 'B6': .98, 'B7': .25, 'B8': .8, 'B9': 1, 'B29': 2, 'B30': 2026, 'B31': 1, 'B32': 0}
STOCK_SHOCKS = (-.20, -.18, -.16, -.14, -.12, -.10, -.08, -.06, -.04, -.02, 0., .03, .06)
INPUTS = {**dated.BASE, 'D8': 95, 'D9': 93, 'D10': 96, 'D12': 0, 'D14': .02, 'D15': 1, 'D16': 1,
          'D25': 8_000, 'D26': 175_000, 'D37': 49_000, 'D51': 8_000, 'D52': 28_000,
          'D53': 98, 'D67': 73, 'D87': 96, 'D88': 101, 'D149': 8_000}
ALLOCATION = {
    **dated.COMMON['Asset_Allocation'],
    **{f'{column}{row}': value for column, rates in (('B', MEANS), ('C', VOLATILITIES))
       for row, value in enumerate(rates, 6)},
    **{f'{column}{row}': weight for column, mix in zip('BCDE', MIX, strict=True)
       for row, weight in enumerate(mix, 26)},
    **{f'{column}{row}': value for column, values in zip('BCDEF', IDENTITY, strict=True)
       for row, value in enumerate(values, 16)},
}
STRESS_CODES = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
REPRESENTATIVE = (2001, 2101, 2202, 2203, 2204, 2205, 2206, 2207)


class CashYear(NamedTuple):
    """Expected closing portfolio and the source cells it reconciles."""

    closing_balance: float
    cells: tuple[tuple[str, str, float, float], ...]


def annual_rates(code: int, ages: tuple[int, ...], retirement_age: int = 96) -> tuple[tuple[float, ...], ...]:
    """Price account shocks independently from the worksheet."""
    model = NativeReturnModel(RiskInputs(MEANS, VOLATILITIES, IDENTITY, MIX, MIX))
    if 1 <= code <= 2000:
        return model.market_path(ages, retirement_age, 2026, (code - 1) % 1000).returns
    if 2001 <= code <= 2113:
        return model.sequence_path(ages, retirement_age, 2, STOCK_SHOCKS[(code - 1) % 100])
    if code == 2205:
        reduced = tuple(sum(weight * (mean - .02) for weight, mean in zip(mix, MEANS, strict=True)) for mix in MIX)
        return (reduced,) * len(ages)
    return model.baseline_path(ages, retirement_age)


class KansasStressTests(unittest.TestCase):
    def test_last_pair_uses_its_own_common_market_stream(self) -> None:
        """Use the same seeded returns for both variants of the highest paired ID."""
        ages = (96, 97, 98)
        self.assertEqual(annual_rates(1000, ages), annual_rates(2000, ages))
        self.assertNotEqual(annual_rates(1000, ages), annual_rates(1, ages))

    def test_dedicated_mode_and_macro_rejection(self) -> None:
        """Require a separate preview and reject either of its macro layout markers."""
        paths = ['source.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_standard_stresses)
        self.assertFalse(_arguments(paths).test_kansas_standard_stresses)
        for previous in ('--test-kansas-market-receipt', '--test-oregon-native-market', '--test-single-native-profile'):
            with self.subTest(previous=previous), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, previous, *paths])
        for sheet, address in (('Tax_Tables', 'B266'), ('Risk_Data', 'Z2')):
            with self.subTest(sheet=sheet), closing(RawWorkbook()) as raw:
                raw.active.title = sheet
                raw.active[address] = SCHEMA
                with self.assertRaisesRegex(ValueError, 'macro-free'):
                    _require_compatible_layout(raw, multi_state_preflight=False, state_catalog_preflight=True)

    @unittest.skipUnless(dated.SOFFICE, 'LibreOffice is required for Kansas market path parity')
    def test_packaged_stresses_and_fixed_inflation_scope(self) -> None:
        """Exercise the shared trial model with market volatility and withheld invalid selectors."""
        with (TemporaryDirectory(dir=os.environ.get('KANSAS_STRESS_SCRATCH')) as directory,
              Workbook(fresh_risk_workbook()) as approved):
            fiscal = {cell.coordinate: cell.value for row in approved['Tax_Tables'].iter_rows()
                      for cell in row if type(cell.value) in (int, float)}
            tables = TaxTables.from_cells(fiscal, state_policy=KANSAS_PLANNING_POLICY)
            divisors = {age: fiscal[f'B{99 + age - 73}'] for age in range(93, 106)}
            root = Path(directory)
            plan, author, workbook = (root / name for name in ('plan.json', 'author.xlsx', 'stress.xlsx'))
            template = dated.ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, workbook))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            plans = loads(plan.read_text())
            self.assertEqual(plans['cells']['Tax_Tables']['B266'], SCHEMA)
            names = plans['native_names'][SHEET]
            self.assertEqual(names['KansasLiveReceipt'], '$E$9:$H$121')
            self.assertEqual(names['KansasSavedReceipt'], '$J$9:$M$121')
            with ZipFile(workbook) as package:
                self.assertNotIn('xl/vbaProject.bin', package.namelist())
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(workbook)

            saved = root / 'saved'
            saved.mkdir()
            codes = STRESS_CODES if os.environ.get('KANSAS_STRESS_MATRIX') == 'all' else REPRESENTATIVE
            active = [(f'single-{code}', code, INPUTS, {}) for code in (1, 1001, *codes)]
            active.append(('joint-owner', 2205, {**INPUTS, 'D137': 'Joint', 'D97': 2}, {}))
            invalid = [('variable-inflation', 1, INPUTS, {'B32': 1}), ('out-of-pair', 3, INPUTS, {}),
                       ('invalid-stress', 2208, INPUTS, {}), ('negative-selector', -1, INPUTS, {}),
                       ('wrong-basis', 1, {**INPUTS, 'D51': 4000}, {})]

            def save(case: tuple[str, int, dict, dict]) -> Path:
                """Recalculate one independently scoped workbook copy."""
                name, code, inputs, risk = case
                source = root / f'{name}.xlsx'
                prepare_xlsx(workbook, source, {'Inputs': inputs, 'Risk_Settings': {**SETTINGS, **risk},
                                                'Asset_Allocation': ALLOCATION, 'Risk_Trials': {'B3': code}},
                             compact=True)
                return recalculate(source, saved, root / f'{name}-profile', str(dated.SOFFICE), 360)

            withheld = {case[0] for case in invalid}
            with ThreadPoolExecutor(max_workers=int(os.environ.get('KANSAS_STRESS_WORKERS', '2'))) as pool:
                cases = active + invalid
                jobs = [pool.submit(save, case) for case in cases]
                base = self.reference(tables, divisors, INPUTS, 0)
                comparisons = {}
                for (name, code, inputs, _), job in zip(cases, jobs, strict=True):
                    with self.subTest(case=name), Workbook(job.result()) as book:
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                        if name in withheld:
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                            self.assertIn(book['Trial_Projection']['AT6'].value, ('', None))
                            self.assertIs(book[SHEET]['B5'].value, False)
                            if name == 'variable-inflation':
                                self.assertIs(book[SHEET]['B4'].value, False)
                            continue
                        self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                        self.assertIs(book[SHEET]['B5'].value, True)
                        self.assertEqual(book[SHEET]['B6'].value, 'missing')
                        receipt = book[SHEET]
                        self.assertEqual(tuple(receipt[cell].value for cell in ('H1', 'G15', 'H15', 'E16')),
                                         ('kansas-market-receipt-v1', 'tcash brokerage at cost', 0, 2027))
                        spouse = inputs['D9'] if inputs['D137'] == 'Joint' else 'b'
                        self.assertEqual(tuple(receipt[f'{col}121'].value for col in 'EFGH'),
                                         (spouse, inputs['D52'], inputs['D87'], inputs['D88']))
                        rows = self.reference(tables, divisors, inputs, code, base)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, len(rows) + 1)
                        for i, targets in enumerate(rows, 6):
                            for sheet, column, expected, tolerance in targets.cells:
                                self.assertAlmostEqual(book[sheet][f'{column}{i + (sheet == "Market_Paths")}'].value,
                                                       expected, delta=tolerance, msg=f'{sheet}!{column} year {i - 5}')
                            self.assertEqual(book['Trial_Projection'][f'CL{i}'].value,
                                             'Published' if i == 6 else 'Nominal forecast')
                        self.assertIn(book['Trial_Projection'][f'AT{6+len(rows)}'].value, ('', None))
                        comparisons[code] = (book['Market_Paths']['AB7'].value, book['Market_Paths']['AE8'].value,
                                             book['Trial_Cash_Flow'][f'Q{5+len(rows)}'].value)
                self.assertNotEqual(comparisons[1][0], comparisons[2001][0])
                self.assertGreater(comparisons[2101][1], 0)
                self.assertEqual(comparisons[2001][1], 0)
                self.assertGreater(comparisons[2205][2], 0)

    def reference(self, tables: TaxTables, divisors: dict[int, float], inputs: dict, code: int,
                  base: list[CashYear] | None = None, *, market_settings: dict | None = None) -> list[CashYear]:
        """Roll forward the fictional at-par sleeve without using workbook outcomes."""
        opening, end = inputs['D8'], {2203: 100, 2204: 105, 2205: 105}.get(code, inputs['D53'])
        ages = tuple(range(opening + 1, end + 1))
        inflation = {2201: .04, 2202: .05, 2205: .05}.get(code, inputs['D14'])
        variable = bool(market_settings and market_settings['B32'] == 1 and 1 <= code <= 2000)
        if variable:
            model = NativeReturnModel(RiskInputs(MEANS, VOLATILITIES, IDENTITY, MIX, MIX))
            path = model.market_path(
                ages, inputs['D10'], market_settings['B30'], (code - 1) % 1000,
                market_settings['B31'], market_settings['B9'], inflation=inflation, vary_inflation=True,
                inflation_sd=market_settings['B33'], persistence=market_settings['B34'],
                lower=market_settings['B35'], upper=market_settings['B36'],
            )
            rates_by_year, price_rates = path.returns, path.inflation
        else:
            rates_by_year, price_rates = annual_rates(code, ages, inputs['D10']), (inflation,) * len(ages)
        federal_basis = price_rates[0]
        floor = {2206: 18_000, 2207: 25_000}.get(code, 0)
        guardrail = Guardrail(SETTINGS['B6'], SETTINGS['B7'], SETTINGS['B8'])
        flexible = 1001 <= code <= 2000 or 2101 <= code <= 2113
        filing = 'Single' if inputs['D137'] == 'Single' else 'MFJ'
        broker, traditional, unpaid = inputs['D25'], inputs['D26'], 0.
        rows = []
        factor = 1.
        social_index = 0.
        for step, (age, rates, price_rate) in enumerate(zip(ages, rates_by_year, price_rates, strict=True), 1):
            year = 2026 + step
            factor = factor * (1 + price_rate) if variable else (1 + inflation) ** step
            spouse = inputs['D9'] + step if filing == 'MFJ' else 0
            pension, exempt = ((inputs['D52'] * factor, inputs['D149'] * factor)
                               if inputs['D87'] <= age <= inputs['D88'] else (0, 0))
            social = 0.
            if inputs['D44'] and age >= inputs['D45']:
                social_index = max(social_index, factor)
                social = inputs['D44'] * social_index
            spending = inputs['D37'] * factor
            cut = 0.
            if flexible:
                planned = (inputs['D25'] + inputs['D26'] if step == 1 or base is None
                           else base[step - 2].closing_balance)
                cut = guardrail.reduction(True, broker + traditional, planned, spending)
            medical = floor * (1 + inputs['B132']) ** step
            income = KansasTaxInputs(ordinary_income=pension, social_security=social, full_year_kansas_resident=True,
                                     standard_deduction=True, matches_federal_capital_basis=True, unsupported_items=(),
                                     federal_taxable_kansas_exempt_retirement=exempt,
                                     federal_taxable_us_obligation_interest=0,
                                     federal_exempt_non_kansas_municipal_interest=0,
                                     federal_excluded_kpers_contributions=0)
            owner_age = spouse if inputs['D97'] == 2 else age
            rmd = traditional / divisors[owner_age] if owner_age >= max(72, inputs['D67']) else 0.
            facts = FundingInputs(pension + social, spending + medical - cut + unpaid, 0, 0, broker, traditional, 0,
                                  rmd, 0, traditional, 1, 0, 1, False)
            tax_year = tables.for_year(year, federal_basis, factor, filing, age, spouse)
            priced = solve_funding(tax_year, income, facts)
            quote = priced.tax.kansas
            self.assertIsNotNone(quote)
            unpaid = max(0, -priced.margin)
            broker = broker + max(0, priced.margin) - priced.taxable_draw
            traditional = (traditional - priced.traditional_draw) * (1 + rates[1])
            balance = broker + traditional
            cells = (('Market_Paths', 'F', price_rate, 1e-12), ('Market_Paths', 'AA', 0., 0.),
                     ('Market_Paths', 'AB', rates[1], 1e-12),
                         ('Market_Paths', 'AC', rates[2], 1e-12), ('Market_Paths', 'AD', rates[3], 1e-12),
                         ('Market_Paths', 'AE', cut, .011), ('Trial_Healthcare', 'AH', medical, .011),
                         ('Trial_Projection', 'B', year, 0), ('Trial_Projection', 'C', age, 0),
                         ('Trial_Projection', 'H', factor, 1e-12), ('Trial_Projection', 'CM', 2027, 0),
                         ('Trial_Projection', 'N', social, .011), ('Trial_Projection', 'O', pension, .011),
                         ('Trial_Projection', 'AI', priced.tax.taxable_ss, .011),
                         ('Trial_Projection', 'AL', tax_year.federal_deduction, .011),
                         ('Trial_Projection', 'S', rmd, .011), ('Trial_Projection', 'AT', quote.income_tax, .011),
                         ('Trial_Projection', 'AV', priced.tax.total_tax, .011),
                         ('Trial_Projection', 'V', priced.taxable_draw, .011),
                         ('Trial_Projection', 'W', priced.traditional_draw, .011),
                         ('Trial_Projection', 'BC', broker, .011), ('Trial_Projection', 'BD', broker, .011),
                         ('Trial_Projection', 'BE', traditional, .011), ('Trial_Cash_Flow', 'Q', unpaid, .011),
                         ('Trial_Projection', 'BH', balance, .011))
            rows.append(CashYear(balance, cells))
        return rows


if __name__ == '__main__':
    unittest.main()
