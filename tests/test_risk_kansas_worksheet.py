"""Run the shared one-year funding compiler against fictional Kansas facts."""

from collections import defaultdict
from dataclasses import replace
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import unittest

from openpyxl.formula.translate import Translator
from openpyxl.utils.cell import get_column_letter, range_boundaries

from author_model import author
from formula_sources import LocalSources
import funding_search
import healthcare
from oregon_dated_settlement import Year as OregonYear
from risk_engine.funding import FundingInputs, FundingResult, solve_funding
from risk_engine.tax import KansasTaxInputs, TaxTables
from state_policy import KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY
import tax_policy
from test_risk_kansas_candidate import WAGES
from workbook_recalc import recalculate
from xlsx_read import Workbook


SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
MODE = tax_policy.KansasWorksheetInputs(
    jurisdiction='Inputs!$B$136', policy_version='Inputs!$B$137',
    full_year_residence='Inputs!$B$138', standard_deduction='Inputs!$B$139',
    matching_capital_basis='Inputs!$B$140', supported_items='Inputs!$B$141',
    exempt_retirement='Inputs!$B$142', us_obligation_interest='Inputs!$B$143',
    non_kansas_municipal_interest='Inputs!$B$144', kpers_contributions='Inputs!$B$145',
)


class FixtureAuthor:
    """Use the production formula sources and expand disposable shared ranges."""

    END = 6

    def __init__(self) -> None:
        self.cells = defaultdict(dict)
        self.shared = defaultdict(dict)
        self.source_cache = LocalSources(self.put)

    def put(self, sheet: str, address: str, value: object, style: str | None = None) -> None:
        """Record one compiled cell without applying workbook styles."""
        self.cells[sheet][address] = value

    def row(self, sheet: str, row: int, values: list[str], style: str | None = None) -> None:
        """Record headings in the compiler's column order."""
        for column, value in enumerate(values, 1):
            self.put(sheet, f'{get_column_letter(column)}{row}', value, style)

    def active(self, row: int, formula: str) -> str:
        """Author an active year without the long projection guard."""
        return '=' + formula

    def save(self, path: Path) -> None:
        """Expand shared formulas and pass the plan to the workbook author."""
        for sheet, masters in self.shared.items():
            cells = self.cells[sheet]
            for origin, area in masters.items():
                left, top, right, bottom = range_boundaries(area)
                assert left == right
                column = get_column_letter(left)
                translate = Translator(cells[origin], origin=origin)
                for row in range(top + 1, bottom + 1):
                    address = f'{column}{row}'
                    cells[address] = translate.translate_formula(address)
        author({'order': list(self.cells), 'cells': self.cells}, path)


def make_fixture(path: Path, tables: dict[str, float], *, filing: str, age: int, spouse: int,
                 income: KansasTaxInputs, cash: FundingInputs, wages: float, exact: bool = False,
                 year: int = 2027, edits: dict[str, object] | None = None,
                 shared: bool = False, kansas_mode: tax_policy.KansasWorksheetInputs | None = MODE) -> dict[str, str]:
    """Compile the candidate into the same funding rows used by the planner."""
    model = FixtureAuthor()
    model.cells['Tax_Tables'].update(tables)
    tax_policy.configure(model, None, with_multi_state_policy=True)
    inputs = model.cells['Inputs']
    inputs.update({
        'B14': .02, 'B47': cash.requested_conversion, 'B48': cash.order, 'B50': 125, 'B97': 1,
        'B11': 1 if filing == 'Single' else 2, 'B126': .5,
        'B136': 'KS', 'B137': KANSAS_CANDIDATE_POLICY.version,
        'B138': True, 'B139': True, 'B140': True, 'B141': True,
        'B142': income.federal_taxable_kansas_exempt_retirement,
        'B143': income.federal_taxable_us_obligation_interest,
        'B144': income.federal_exempt_non_kansas_municipal_interest,
        'B145': income.federal_excluded_kpers_contributions,
    })
    inputs.update(edits or {})
    deferral = max(0, wages - income.ordinary_income - income.hsa_contribution)
    projection = model.cells['Projection']
    # The tax compiler authors federal payroll and state employee tax above.
    # Keep those formulas in the fixture while supplying the wage inputs.
    for address in ('AR6', 'AU6'):
        formula = projection.get(address)
        if not isinstance(formula, str) or not formula.startswith('='):
            raise AssertionError(f'Expected compiled payroll formula at Projection!{address}.')
    projection.update({
        'B6': year, 'C6': age, 'D6': spouse, 'E6': 'Working' if wages else 'Retired',
        'F6': filing, 'G6': 1, 'H6': 1.02, 'I6': wages, 'J6': deferral, 'K6': income.hsa_contribution,
        'N6': income.social_security, 'O6': income.ordinary_income - wages + deferral + income.hsa_contribution,
        'R6': 0, 'T6': cash.mandatory, 'U6': cash.headroom,
        'AC6': income.investment_interest, 'AF6': income.qualified_dividends,
        'AG6': income.tax_exempt_interest, 'BC5': cash.taxable_available,
        'BD5': cash.taxable_available * cash.basis_ratio, 'BE5': cash.opening_traditional,
        'BW5': income.opening_federal_loss, 'BY5': income.opening_ca_loss,
    })
    model.cells['Cash_Flow'].update({
        'AB6': cash.cash_income, 'D6': cash.required_spending, 'E6': cash.hsa_paid,
        'F6': cash.opening_tax_payable, 'H6': cash.taxable_available, 'I6': cash.traditional_available,
        'J6': cash.roth_available,
        'K6': cash.taxable_available + cash.traditional_available + cash.roth_available,
    })
    model.cells['Healthcare'].update({'M6': cash.aca_actual, 'N6': cash.aca_benchmark, 'O6': cash.aca_fpl})
    context = {
        'p': lambda column: f'Projection!${column}$6',
        'prev': lambda column: f'Projection!${column}$5',
        'cash': lambda column: f'Cash_Flow!${"AB" if column == "C" else column}$6',
        'health': lambda column: f'Healthcare!${column}$6',
        'active': 'TRUE()',
        'fed_loss': 'Projection!$BW$5',
        'ca_loss': 'Projection!$BY$5',
    }
    request = str(cash.requested_conversion) if exact else None
    funding_search.headers(model, 'Funding_Calc', tax_policy,
                           kansas_2027=kansas_mode is not None and not kansas_mode.with_state_columns,
                           with_oregon_preview=shared)
    end, columns = funding_search.emit(
        model, 'Funding_Calc', 2, context, request, tax_policy, healthcare,
        quote=tax_policy.StateQuoteBuild(shared, kansas_mode),
    )
    model.save(path)
    return {key: funding_search.detail_address(f'{column}{end}') for key, column in columns.items()}


class KansasWorksheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the published federal table used by both engines."""
        source = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(source) as workbook:
            cls.cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cls.cells, state_policy=KANSAS_CANDIDATE_POLICY)

    def test_kansas_stage_does_not_change_legacy_columns(self) -> None:
        """The existing workbook builder retains its candidate layout."""
        original = funding_search.columns(tax_policy)
        self.assertNotIn('KansasIncomeTax', original)
        self.assertEqual(original['AV'], 'V')
        self.assertEqual(funding_search.columns(tax_policy, kansas_2027=True)['KansasIncomeTax'], 'AN')
        with self.assertRaisesRegex(ValueError, 'one funding year'):
            funding_search.emit(None, 'Funding_Calc', 2 + funding_search.ROWS, {}, None, tax_policy, healthcare,
                                quote=tax_policy.StateQuoteBuild(kansas=MODE))
        for multi_state, other_mode in ((True, {}), (False, {'with_oregon_preview': True}),
                                        (False, {'oregon_year': OregonYear(2027, {})})):
            with self.subTest(other_mode=other_mode), self.assertRaisesRegex(ValueError, 'separate worksheet mode'):
                funding_search.emit(None, 'Funding_Calc', 2, {}, None, tax_policy, healthcare,
                                    quote=tax_policy.StateQuoteBuild(multi_state, MODE), **other_mode)

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_calc_uses_dated_kansas_only_for_the_selected_state(self) -> None:
        """Exercise actual shared withdrawal and tax formulas with active and dormant facts."""
        cash = FundingInputs(
            cash_income=50000, required_spending=42000, hsa_paid=0, opening_tax_payable=500,
            taxable_available=8000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        wages = replace(WAGES, payroll_tax=3825)
        policy = replace(MODE, planning_year=2027, with_state_columns=True)
        tables = TaxTables.from_cells(self.cells, state_policy=KANSAS_PLANNING_POLICY)
        result = solve_funding(tables.for_year(2027, .02, 1.02, 'Single', 45, 0), wages, cash)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'saved'
            output.mkdir()

            def calculate(label: str, state: str, mode: tax_policy.KansasWorksheetInputs | None,
                          resident: bool | None) -> tuple[Path, dict[str, str]]:
                """Price the same cash facts with a distinct package and profile."""
                path = root / f'{label}.xlsx'
                addresses = make_fixture(path, self.cells, filing='Single', age=45, spouse=0, income=wages,
                                         cash=cash, wages=50000, shared=True, kansas_mode=mode, edits={
                                             'B136': state, 'B137': KANSAS_PLANNING_POLICY.version, 'B138': resident,
                                         })
                return recalculate(path, output, root / f'{label}-profile', str(SOFFICE), 45), addresses

            scope = funding_search.detail_address(f'{funding_search.SHARED_KANSAS_SCOPE_COLUMN}2')
            path, addresses = calculate('kansas', 'KS', policy, True)
            with Workbook(path) as saved:
                funding = saved['Funding_Calc']
                self.assertEqual(funding[scope].value, tax_policy.KANSAS_READY)
                self.assertAlmostEqual(funding[addresses['AT']].value, result.tax.state_income_tax, places=6)
                self.assertAlmostEqual(funding[addresses['AV']].value, result.tax.total_tax, places=6)
                self.assertAlmostEqual(funding[addresses['V']].value, result.taxable_draw, places=6)
                self.assertEqual(funding[addresses['ClosingCaLoss']].value, 0)

            path, addresses = calculate('kansas-incomplete', 'KS', policy, None)
            with Workbook(path) as saved:
                funding = saved['Funding_Calc']
                self.assertEqual(funding[scope].value, tax_policy.KANSAS_NEEDS_FACTS)
                for field in ('AT', 'AV', 'FundingStatus'):
                    self.assertIn(funding[addresses[field]].value, ('', None))

            for state in ('CA', 'FL', 'TX'):
                with self.subTest(state=state):
                    base, original = calculate(f'{state}-existing', state, None, None)
                    path, addresses = calculate(f'{state}-dormant', state, policy, None)
                    with Workbook(base) as expected, Workbook(path) as saved:
                        self.assertIn(saved['Funding_Calc'][scope].value, ('', None))
                        for field in ('V', 'W', 'AS', 'AT', 'AV', 'FundingMargin', 'FundingStatus', 'ClosingCaLoss'):
                            self.assertEqual(saved['Funding_Calc'][addresses[field]].value,
                                             expected['Funding_Calc'][original[field]].value)

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_calc_blocks_unsupported_state_year_and_missing_facts(self) -> None:
        """Invalid worksheet inputs must leave the Kansas liability unpriced."""
        cash = FundingInputs(
            cash_income=50000, required_spending=42000, hsa_paid=0, opening_tax_payable=500,
            taxable_available=8000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        cases = (
            ('wrong-state', 2027, {'B136': 'FL'}),
            ('forecast-year', 2028, {}),
            ('missing-municipal-interest', 2027, {'B144': None}),
            ('numeric-residency', 2027, {'B138': 1}),
            ('interest-exceeds-federal-category', 2027, {'B143': 10}),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'saved'
            output.mkdir()
            for label, year, edits in cases:
                with self.subTest(case=label):
                    source = root / f'{label}.xlsx'
                    references = make_fixture(source, self.cells, filing='Single', age=45, spouse=0, income=WAGES,
                                              cash=cash, wages=50000, year=year, edits=edits)
                    saved = recalculate(source, output, root / 'profile', str(SOFFICE), 45)
                    with Workbook(saved) as workbook:
                        funding = workbook['Funding_Calc']
                        self.assertEqual(funding['BA1'].value, tax_policy.KANSAS_NEEDS_FACTS)
                        for key in ('AV', 'KansasIncomeTax', 'FundingStatus'):
                            self.assertIn(funding[references[key]].value, ('', None))

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_calc_reconciles_selected_funding_and_classified_income(self) -> None:
        """Save genuinely recalculated figures for Single, Joint and signed losses."""
        first = FundingInputs(
            cash_income=50000, required_spending=42000, hsa_paid=0, opening_tax_payable=500,
            taxable_available=8000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        joint = replace(
            WAGES, social_security=20000, qualified_dividends=500, investment_interest=1500,
            tax_exempt_interest=2000, opening_federal_loss=1000, federal_taxable_kansas_exempt_retirement=4000,
            federal_taxable_us_obligation_interest=1200, federal_exempt_non_kansas_municipal_interest=2000,
        )
        joint_cash = replace(
            first, cash_income=72000, required_spending=150000, taxable_available=3000, basis_ratio=0,
            traditional_available=10000, opening_traditional=20000, requested_conversion=4000,
            conversion_allowed=True,
        )
        loss = replace(WAGES, ordinary_income=17000, payroll_tax=1300.5)
        loss_cash = replace(first, cash_income=17000, required_spending=50000, taxable_available=6000, basis_ratio=2)
        pension_contribution = replace(
            WAGES, ordinary_income=49500, payroll_tax=3825, federal_excluded_kpers_contributions=500,
        )
        cases = (
            ('single', 'Single', 45, 0, 50000, replace(WAGES, payroll_tax=3825), first, False, 1990.313, 2067.313),
            ('joint', 'MFJ', 67, 64, 0, joint, joint_cash, True, 1952.08, 13000),
            ('loss', 'Single', 45, 0, 17000, loss, loss_cash, False, 64.22, 6000),
            ('kpers', 'Single', 45, 0, 50000, pension_contribution,
             replace(first, cash_income=49500), False, 1990.313, 2507.313),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'saved'
            output.mkdir()
            for label, filing, age, spouse, wages, income, cash, exact, expected_tax, expected_draw in cases:
                with self.subTest(case=label):
                    source = root / f'{label}.xlsx'
                    references = make_fixture(source, self.cells, filing=filing, age=age, spouse=spouse,
                                              income=income, cash=cash, wages=wages, exact=exact)
                    saved = recalculate(source, output, root / 'profile', str(SOFFICE), 45)
                    year = self.tables.for_year(2027, .02, 1.02, filing, age, spouse)
                    expected = solve_funding(year, income, cash, exact=exact)
                    self.assertAlmostEqual(expected.tax.state_income_tax, expected_tax)
                    self.assertAlmostEqual(expected.requested_draw, expected_draw)
                    with Workbook(saved) as workbook:
                        projection = workbook['Projection']
                        self.assertAlmostEqual(projection['AR6'].value, income.payroll_tax, places=6)
                        self.assertEqual(projection['AU6'].value, 0)
                        self.check_funding(workbook, references, expected)

    def check_funding(self, workbook: Workbook, references: dict[str, str], expected: FundingResult) -> None:
        """Compare each required formula result with the independent candidate."""
        tax = expected.tax
        assert tax.kansas is not None
        fields = {
            'AK': tax.agi, 'AI': tax.taxable_ss, 'FedCapitalIncome': tax.federal_capital_income,
            'ClosingFedLoss': tax.federal_loss, 'AT': 0, 'AV': tax.total_tax,
            'KansasAgi': tax.kansas.kansas_agi, 'KansasStandardDeduction': tax.kansas.standard_deduction,
            'KansasPersonalExemption': tax.kansas.personal_exemption, 'KansasTaxable': tax.kansas.taxable_income,
            'KansasIncomeTax': tax.state_income_tax, 'AcaMagi': tax.aca_magi,
            'FundingMargin': expected.margin, 'V': expected.taxable_draw, 'W': expected.traditional_draw,
            'AA': expected.conversion,
        }
        funding = workbook['Funding_Calc']
        self.assertEqual(funding['BA1'].value, tax_policy.KANSAS_READY)
        for key, value in fields.items():
            with self.subTest(field=key):
                self.assertAlmostEqual(funding[references[key]].value, value, places=6)
        self.assertEqual(funding[references['FundingStatus']].value, expected.status)
