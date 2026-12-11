"""Reconcile two actual Kansas cash years against the independent funding solver."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from json import loads
import os
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from fixtures import COMMON
from model_plan import _arguments
from openpyxl import load_workbook
from package_macro import _require_compatible_layout
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.scenario import ScenarioError, load_scenario, load_state_runtime_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from state_policy import KANSAS_PLANNING_POLICY
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


ROOT = Path(__file__).resolve().parents[1]
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
OPTION = '--test-kansas-dated-settlement'
BASE = {**COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'B132': 0,
        'D8': 62, 'D9': 0, 'D10': 64, 'D12': 50_000, 'D14': .04,
        'D25': 5000, 'D26': 100_000, 'D36': 60_000, 'D37': 40_000,
        'D51': 5000, 'D52': 30_000, 'D53': 64, 'D87': 64,
        'D98': 0, 'D101': 0, 'D116': 0, 'D117': 0, 'D127': 0, 'D128': 0,
        'D136': 'KS', 'D137': 'Single', 'D148': 'Yes', 'D149': 5000}
JOINT = {**BASE, 'D8': 66, 'D9': 63, 'D10': 67, 'D12': 0, 'D14': .02,
         'D25': 0, 'D26': 60_000, 'D37': 62_000, 'D51': 0, 'D52': 65_000,
         'D53': 68, 'D87': 0, 'D137': 'Joint'}


class KansasDatedSettlementTests(unittest.TestCase):
    def test_mode_is_opt_in_and_exclusive(self) -> None:
        """Keep the existing mode and require an explicit dated settlement request."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([OPTION, *paths]).test_kansas_dated_settlement)
        self.assertFalse(_arguments(paths).test_kansas_dated_settlement)
        for other in ('--test-kansas-annual-preview', '--test-state-catalog-runtime', '--test-single-filing-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([OPTION, other, *paths])

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Kansas worksheet parity')
    def test_packaged_kansas_years_settle_independently(self) -> None:
        """Match real annual rows, verify carryover, and reject unsupported workbook facts."""
        with (TemporaryDirectory() as directory,
              Workbook(fresh_risk_workbook()) as approved):
            federal = {cell.coordinate: cell.value for row in approved['Tax_Tables'].iter_rows()
                       for cell in row if type(cell.value) in (int, float)}
            taxes = TaxTables.from_cells(federal, state_policy=KANSAS_PLANNING_POLICY)
            out = Path(directory)
            template = ROOT / 'workbook' / 'build-template.xlsx'
            plan, authored, workbook = (out / file for file in ('plan.json', 'authored.xlsx', 'preview.xlsx'))
            for tool, arguments in (
                ('model_plan', (OPTION, template, plan)), ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, workbook)),
            ):
                completed = run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, arguments)],
                                check=False, capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr)
            candidates = loads(plan.read_text(encoding='utf-8'))['cells']['Funding_Calc']
            for year, row, first in ((2027, 6, 2), (2028, 7, 125)):
                self.assertIn(f'Projection!$B${row}={year}', candidates[f'BA{first}'])
                self.assertIn(f'EXACT($BA${first},"Kansas case ready")', candidates[f'D{first}'])
            with ZipFile(workbook) as package:
                self.assertNotIn('xl/vbaProject.bin', package.namelist())
            for reader in (load_scenario, load_state_runtime_scenario):
                with self.subTest(reader=reader.__name__), self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                    reader(workbook)
            raw = load_workbook(workbook, read_only=True, keep_links=False)
            try:
                with self.assertRaisesRegex(ValueError, 'macro-free'):
                    _require_compatible_layout(raw, multi_state_preflight=False, state_catalog_preflight=True)
            finally:
                raw.close()

            saved = out / 'saved'
            saved.mkdir()
            scenarios = (
                ('single', BASE, {}, ''), ('joint', JOINT, {}, ''),
                ('default', None, {}, ''),
                ('no-residence', {**BASE, 'D148': 'No'}, {}, 'residence'),
                ('wrong-year', {**BASE, 'B130': 2027}, {}, 'opening year'),
                ('wrong-basis', BASE, {'B275': 'unverified-schedule'}, 'Kansas tax table'),
                ('noncash-brokerage', {**BASE, 'B131': .0025, 'D25': 0, 'D51': 0}, {}, 'brokerage at cost basis'),
            )
            def recalc(name: str, inputs: dict | None, tables: dict) -> Path:
                """Keep each disposable workbook and Calc profile isolated."""
                case = out / f'{name}.xlsx'
                edits = {} if inputs is None else {
                    'Inputs': inputs, 'Asset_Allocation': COMMON['Asset_Allocation'], 'Tax_Tables': tables,
                }
                prepare_xlsx(workbook, case, edits, compact=True)
                return recalculate(case, saved, out / f'{name}-profile', str(SOFFICE), 360)

            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(recalc, name, inputs, tables) for name, inputs, tables, _ in scenarios]
                for (name, inputs, _, reason), job in zip(scenarios, jobs, strict=True):
                    with self.subTest(name=name), Workbook(job.result()) as book:
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                        self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                        if reason:
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertIn(reason, book['Inputs']['B129'].value)
                            for row in (6, 7):
                                self.assertIn(book['Projection'][f'AT{row}'].value, (None, ''))
                                self.assertIn(book['Cash_Flow'][f'N{row}'].value, (None, ''))
                        elif inputs is None:
                            self.assertEqual(book['Inputs']['B70'].value, 3, book['Inputs']['B129'].value)
                            self.assertIn('2027 published', book['Summary']['B6'].value)
                            self.assertIn('2028 forecast', book['Summary']['B6'].value)
                        else:
                            self.check_settlement(book, taxes, inputs)

    def check_settlement(self, book: Workbook, taxes: TaxTables, inputs: dict[str, object], *,
                         divisors: dict[int, float] | None = None, trial: bool = False) -> None:
        """Price each year without using the workbook’s draws, balances or tax outputs."""
        cash_years = inputs['D53'] - inputs['D8']
        prefix = 'Trial_' if trial else ''
        basis, source_year = ('CL', 'CM') if trial else ('CI', 'CJ')
        self.assertEqual(book[prefix + 'Inputs']['B70'].value, cash_years + 1)
        projection, cash = (book[prefix + sheet] for sheet in ('Projection', 'Cash_Flow'))
        broker, traditional, unpaid = inputs['D25'], inputs['D26'], 0.0
        filing = 'MFJ' if inputs['D137'] == 'Joint' else 'Single'
        distributions = []
        for row, year in enumerate(range(2027, 2027 + cash_years), 6):
            step = year - 2026
            age = inputs['D8'] + step
            spouse = inputs['D9'] + step if filing == 'MFJ' else 0
            inflation = inputs['D14']
            factor = (1 + inflation) ** step
            working = age < inputs['D10']
            wages = inputs['D12'] if working else 0
            in_window = inputs['D87'] <= age <= inputs['D88']
            pension = inputs['D52'] * factor if in_window else 0
            exempt = inputs['D149'] * factor if in_window else 0
            spending = inputs['D36' if working else 'D37'] * factor + unpaid
            annual = taxes.for_year(year, inflation, factor, filing, age, spouse)
            payroll, _ = annual.payroll_taxes(wages, 0)
            income = KansasTaxInputs(ordinary_income=wages + pension, payroll_tax=payroll,
                                     full_year_kansas_resident=True, standard_deduction=True,
                                     matches_federal_capital_basis=True, unsupported_items=(),
                                     federal_taxable_kansas_exempt_retirement=exempt,
                                     federal_taxable_us_obligation_interest=0,
                                     federal_exempt_non_kansas_municipal_interest=0,
                                     federal_excluded_kpers_contributions=0)
            owner_age = spouse if inputs['D97'] == 2 else age
            rmd = traditional / divisors[owner_age] if divisors and owner_age >= max(72, inputs['D67']) else 0
            if rmd > 0:
                distributions.append(owner_age)
            available = rmd if working or owner_age < 60 else traditional
            facts = FundingInputs(wages + pension, spending, 0, 0, broker, available,
                                  0, rmd, 0, traditional, 1, 0, 1, False)
            settled = solve_funding(annual, income, facts)
            quote = settled.tax.kansas
            assert quote is not None
            self.assertEqual((quote.tax_year, quote.source_year, quote.projected), (year, 2027, year > 2027))
            self.assertEqual(projection[f'B{row}'].value, year)
            self.assertEqual(projection[f'{source_year}{row}'].value, 2027)
            self.assertEqual(projection[f'{basis}{row}'].value, 'Published' if year == 2027 else 'Nominal forecast')
            self.assertEqual(cash[f'AM{row}'].value, 'OK')
            next_unpaid = max(0, -settled.margin)
            broker += max(0, settled.margin) - settled.taxable_draw
            traditional -= settled.traditional_draw
            for sheet, checks in (
                (projection, {'AS': quote.taxable_income, 'AT': quote.income_tax, 'AL': annual.federal_deduction,
                              'AR': payroll, 'AV': settled.tax.total_tax, 'S': rmd, 'V': settled.taxable_draw,
                              'W': settled.traditional_draw, 'BC': broker, 'BE': traditional}),
                (cash, {'F': 0, 'M': settled.tax.total_tax, 'N': settled.tax.total_tax, 'O': 0,
                        'Q': next_unpaid, 'AR': unpaid}),
            ):
                for column, expected in checks.items():
                    with self.subTest(year=year, sheet=sheet.title, column=column):
                        self.assertAlmostEqual(sheet[f'{column}{row}'].value, expected, delta=.011)
            unpaid = next_unpaid
        inactive = 6 + cash_years
        self.assertIn(projection[f'AT{inactive}'].value, (None, ''))
        self.assertIn(cash[f'N{inactive}'].value, (None, ''))
        if divisors:
            if owner_age >= max(72, inputs['D67']):
                self.assertEqual(distributions[0], max(72, inputs['D67']))
            else:
                self.assertEqual(distributions, [])
            self.assertEqual(projection[f'C{inactive - 1}'].value, inputs['D53'])
        elif filing == 'Single':
            self.assertGreater(cash['Q6'].value, 10_000)
            self.assertEqual(cash['Q7'].value, 0)
        else:
            self.assertEqual((projection['D6'].value, projection['D7'].value), (64, 65))
            self.assertGreater(projection['W7'].value, 0)
