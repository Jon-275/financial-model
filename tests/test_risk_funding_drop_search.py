"""The withdrawal search funds a year that only a draw just below a state tax step can fund.

California's exemption credit falls in steps and Oregon's ends at a cliff, so the cash
margin drops where AGI crosses them. These tests emit one year's withdrawal search into a
small workbook with fixed facts, recalculate it in LibreOffice, and price every cent from
zero to full capacity with the same candidate formulas. The search must report the year
funded at the earliest funded cent even though zero and full capacity both leave it short.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import shutil
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

import funding_search
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.state_quote import SharedHousehold
from risk_engine.tax import TaxInputs, TaxTables, YearTax
from state_policy import TABLE_POLICIES
import healthcare
import state_quote_slots
import state_tax_table as table
import tax_policy
from workbook_recalc import recalculate


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / 'workbook' / 'retirement-model.xlsm'
SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')
SOLVER = 'Funding_Calc'
FIRST = 2
YEAR = 6  # The annual row of the facts; the opening year is the row above.
ORACLE = FIRST + funding_search.ROWS + 5
Cells = dict[str, dict[str, object]]


def _emit() -> tuple[Cells, dict[str, str], int]:
    """Emit one year's search reading the facts sheets, and return its cells, columns and final row."""
    cells: Cells = defaultdict(dict)
    shared: dict[str, dict[str, str]] = defaultdict(dict)

    def put(sheet: str, address: str, value: object, _style: str | None = None) -> None:
        """Record one authored cell."""
        cells[sheet][address] = value

    model = SimpleNamespace(put=put, shared=shared, source_cache=SimpleNamespace(
        localize=lambda _sheet, formula, _scope=None: formula))
    context = {
        'p': lambda col: f'P!${col}${YEAR}',
        'prev': lambda col: f'P!${col}${YEAR - 1}',
        'cash': lambda col: f'K!${col}${YEAR}',
        'health': lambda col: f'H!${col}${YEAR}',
        'active': 'TRUE()',
        'fed_loss': f'P!$BW${YEAR - 1}',
        'ca_loss': f'P!$BY${YEAR - 1}',
    }
    # The workbook replaces fact references with its cached source cells before checking
    # Excel's length limits; these direct references are longer, so the limits are lifted.
    with patch.multiple(state_quote_slots, MAX_AMOUNT_LENGTH=10**6, MAX_STEP_LENGTH=10**6, MAX_FORMULA_LENGTH=10**6):
        final, columns = funding_search.emit(model, SOLVER, FIRST, context, None, tax_policy, healthcare,
                                             quote=tax_policy.StateQuoteBuild(True))
    for origin, span in shared[SOLVER].items():
        top, bottom = (coordinate_from_string(end)[1] for end in span.split(':'))
        column = coordinate_from_string(origin)[0]
        formula = cells[SOLVER][origin]
        for row in range(top + 1, bottom + 1):
            cells[SOLVER][f'{column}{row}'] = Translator(formula, origin=origin).translate_formula(f'{column}{row}')
    # Price each requested cent below the search with its own candidate formulas.
    draw = funding_search.detail_column('A')
    candidates = [origin for origin, span in shared[SOLVER].items()
                  if span.endswith(f'{final}') and coordinate_from_string(origin)[1] == FIRST
                  and coordinate_from_string(origin)[0] not in (draw, funding_search.detail_column('D'))]
    return cells, {'draw': draw, 'candidates': ','.join(candidates),
                   **{key: funding_search.detail_column(letter) for key, letter in columns.items()}}, final


def _copy_values(name: str, target: Workbook, release: Workbook) -> None:
    """Copy one release sheet's calculated values."""
    sheet = target.create_sheet(name)
    for row in release[name].iter_rows():
        for cell in row:
            if cell.value is not None:
                sheet[cell.coordinate] = cell.value


class DropSearchTests(unittest.TestCase):
    """A state tax step under full capacity no longer hides an earlier funded draw."""

    @classmethod
    def setUpClass(cls) -> None:
        """Emit the search once and read the release's calculated tables."""
        if SOFFICE is None:
            raise unittest.SkipTest('LibreOffice Calc is required: install it or set SOFFICE_BIN.')
        cls.cells, cls.columns, cls.final = _emit()
        cls.release = load_workbook(RELEASE, read_only=True, data_only=True, keep_vba=False)
        cls.directory = TemporaryDirectory(prefix='drop-search-')
        cls.tables = {cell.coordinate: cell.value for row in cls.release[table.SHEET].iter_rows()
                      for cell in row if type(cell.value) in (int, float)}
        cls.inflation = next(row[1].value for row in cls.release['Inputs'].iter_rows(min_row=14, max_row=14))
        cls.runs = 0

    @classmethod
    def tearDownClass(cls) -> None:
        """Close the release workbook and remove the scratch files."""
        cls.release.close()
        cls.directory.cleanup()

    def calculate(self, state: str, income: float, traditional: float, spending: float,
                  draws: tuple[float, ...] = (), social: float = 0.0,
                  marketplace: tuple[float, float, float] = (0.0, 0.0, 0.0), single: bool = False,
                  index: float = 1.0) -> dict[str, dict[str, object]]:
        """Build, recalculate and read the year for a retired household aged 66 in 2027, the first year every state prices.

        ``income`` is other taxable income and ``social`` gross Social Security; both are cash.
        The household is Joint unless ``single``; ``index`` is the year's inflation and tax index.
        """
        book = Workbook()
        book.remove(book.active)
        for name in ('Inputs', table.SHEET):
            _copy_values(name, book, self.release)
        tables = book[table.SHEET]
        source = table.STATE_COLUMNS[state]
        for row in table.row_numbers().values():
            tables[f'{table.SELECTED}{row}'] = tables[f'{source}{row}'].value
        tables[table.INDEX_CELL] = state_quote_slots.DISPATCH_ORDER.index(state) + 1
        book['Inputs']['B47'] = 0  # No conversion request.
        projection = book.create_sheet('P')
        for column, value in {'B': 2027, 'C': 66, 'D': 0 if single else 66, 'E': 'Retired',
                              'F': 'Single' if single else 'Joint', 'G': index, 'H': index,
                              'N': social, 'O': income, 'AB': 1,
                              'AL': self.year_tax(state, single, index).federal_deduction}.items():
            projection[f'{column}{YEAR}'] = value
        projection[f'BE{YEAR - 1}'] = traditional
        cash = book.create_sheet('K')
        for column, value in {'C': income + social, 'D': spending, 'I': traditional, 'K': traditional}.items():
            cash[f'{column}{YEAR}'] = value
        health = book.create_sheet('H')
        health[f'B{YEAR}'] = 66
        for column, value in zip('MNO', marketplace):
            health[f'{column}{YEAR}'] = value
        solver = book.create_sheet(SOLVER)
        for address, value in self.cells[SOLVER].items():
            solver[address] = value
        for offset, amount in enumerate(draws):
            row = ORACLE + offset
            solver[f'{self.columns["draw"]}{row}'] = amount
            solver[f'{funding_search.detail_column("D")}{row}'] = 0
            for origin in self.columns['candidates'].split(','):
                column = coordinate_from_string(origin)[0]
                solver[f'{column}{row}'] = Translator(self.cells[SOLVER][origin], origin=origin).translate_formula(
                    f'{column}{row}')
        type(self).runs += 1
        work = Path(self.directory.name) / f'run-{self.runs}'
        work.mkdir()
        source_path = work / 'year.xlsx'
        book.save(source_path)
        saved = work / 'saved'
        saved.mkdir()
        calculated = recalculate(source_path, saved, work / 'profile', SOFFICE, 600)
        result = load_workbook(calculated, data_only=True)
        return {name: {cell.coordinate: cell.value for row in result[name].iter_rows() for cell in row
                       if cell.value is not None} for name in (SOLVER,)}

    def year_tax(self, state: str, single: bool = False, index: float = 1.0) -> YearTax:
        """Return the annual model's tax year for the same household."""
        policy = next(policy for policy in TABLE_POLICIES if policy.jurisdiction == state)
        return TaxTables.from_cells(self.tables, state_policy=policy).for_year(
            2027, self.inflation, index, 'Single' if single else 'MFJ', 66, 0 if single else 66)

    def python_result(self, state: str, income: float, social: float, spending: float,
                      marketplace: tuple[float, float, float], traditional: float = 5.0, single: bool = False,
                      index: float = 1.0) -> tuple[str, float]:
        """Solve the same year with the annual model, the workbook's independent twin."""
        household = SharedHousehold(wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0,
                                    other_income=income, account_owner=1, marketplace=marketplace)
        cash = FundingInputs(cash_income=income + social, required_spending=spending, hsa_paid=0, opening_tax_payable=0,
                             taxable_available=0, traditional_available=traditional, roth_available=0, mandatory=0,
                             headroom=0, opening_traditional=traditional, basis_ratio=1, requested_conversion=0, order=1,
                             conversion_allowed=False, aca_actual=marketplace[0],
                             aca_benchmark=marketplace[1], aca_fpl=marketplace[2])
        result = solve_funding(self.year_tax(state, single, index), TaxInputs(income, social_security=social, household=household), cash)
        return result.status, float(result.requested_draw)

    def amounts(self, values: dict[str, object]) -> dict[str, float]:
        """Return the year's state amounts by label."""
        label = funding_search.YEAR_LABEL_COLUMN
        value = funding_search.YEAR_VALUE_COLUMN
        return {values[f'{label}{row}']: values.get(f'{value}{row}') for row in range(FIRST, FIRST + 80)
                if isinstance(values.get(f'{label}{row}'), str)}

    def check_step(self, state: str, income: float, social: float = 0.0,
                   marketplace: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
        """With full capacity of $5 past a tax step, require the earliest funded cent, or the best draw when none funds."""
        traditional = 5.0
        draws = tuple(cent / 100 for cent in range(round(traditional * 100) + 1))
        margins = self.calculate(state, income, traditional, 0, draws, social, marketplace)[SOLVER]
        margin = self.columns['FundingMargin']
        free = [margins[f'{margin}{ORACLE + offset}'] for offset in range(len(draws))]
        self.assertLess(free[-1], max(free) - 5, 'Full capacity should sit past a step of more than $5.')
        spending = round((free[0] + max(free)) / 2, 2)
        earliest = next(draw for draw, value in zip(draws, free) if value - spending >= 0)
        self.assertLess(free[0] - spending, 0)
        self.assertLess(free[-1] - spending, 0)
        values = self.calculate(state, income, traditional, spending, social=social, marketplace=marketplace)[SOLVER]
        final = self.final
        self.assertEqual(values[f'{self.columns["FundingStatus"]}{final}'], 'Funded')
        selected = values[f'{self.columns["draw"]}{final}']
        self.assertGreater(selected, earliest - .01)
        self.assertLessEqual(selected, earliest + 1e-6)
        self.assertGreaterEqual(values[f'{margin}{final}'], -.005)
        twin = self.python_result(state, income, social, spending, marketplace)
        self.assertEqual(twin[0], 'Funded')
        self.assertAlmostEqual(twin[1], selected, delta=1e-9)
        # One dollar more than any draw leaves: the year is short, by no more than the best draw leaves it.
        short = self.calculate(state, income, traditional, max(free) + 1, social=social,
                               marketplace=marketplace)[SOLVER]
        self.assertEqual(short[f'{self.columns["FundingStatus"]}{final}'], 'Unfunded')
        self.assertGreaterEqual(short[f'{margin}{final}'], -1 - 1e-3)

    def test_california_credit_step_below_capacity(self) -> None:
        """A Joint California household whose full draw crosses a credit phase-out step."""
        amounts = self.amounts(self.calculate('CA', 600_000, 5.0, 0)[SOLVER])
        start = amounts['Credit phase-out start']
        row = table.row_numbers()['Credit phase-out step of AGI']
        step = self.release[table.SHEET][f'{table.STATE_COLUMNS["CA"]}{row}'].value
        self.check_step('CA', start + 3 * step + .5 - 3)

    def test_oregon_credit_cliff_below_capacity(self) -> None:
        """A Joint Oregon household whose full draw crosses the exemption credit cliff."""
        amounts = self.amounts(self.calculate('OR', 150_000, 5.0, 0)[SOLVER])
        self.check_step('OR', amounts['Credit ends above federal AGI'] - 3)

    def test_marketplace_coverage_keeps_the_drop_search(self) -> None:
        """With Marketplace coverage the structural and Marketplace probes run first, then the drop rows."""
        amounts = self.amounts(self.calculate('OR', 150_000, 5.0, 0)[SOLVER])
        self.check_step('OR', amounts['Credit ends above federal AGI'] - 3, marketplace=(14_000.0, 12_000.0, 21_150.0))

    def test_missouri_tier_floor_on_state_agi(self) -> None:
        """A Joint Missouri household whose full draw crosses the last federal tax subtraction tier floor."""
        amounts = self.amounts(self.calculate('MO', 150_000, 5.0, 0)[SOLVER])
        floor = amounts['Federal tax subtraction tier floor for the filers 5']
        self.check_step('MO', floor - 3)

    def test_taxable_social_security_bends_agi_before_the_cliff(self) -> None:
        """Taxable benefits reach their cap at a $1 draw, so AGI bends before the $3 cliff draw.

        The structural bracket's straight line misses the cliff; halving the bracket finds it.
        """
        cliff = self.amounts(self.calculate('OR', 150_000, 5.0, 0)[SOLVER])['Credit ends above federal AGI']
        tables = self.release[table.SHEET]
        low, high, half, most = (tables[f'B{row}'].value for row in (135, 136, 137, 138))
        # Above the upper base, taxable benefits are half the band plus most of the excess,
        # up to most of the benefits. They reach that cap where AGI is the cliff less $2.
        band = half * (high - low)
        social = (cliff - 2 - high + band / most) / (1 + most - half)
        provisional = high + (most * social - band) / most
        self.check_step('OR', provisional - half * social - 1, social)

    def test_bisection_reaches_the_cliff_past_a_benefit_kink_in_a_wide_bracket(self) -> None:
        """A Single Oregon household with $1,100 of capacity whose taxable benefits reach their cap inside the bracket.

        AGI bends inside the structural bracket, so straight-line steps from its ends crept toward
        the cliff and stopped 6 cents short of the funded draws just below it. Halving the
        bracket on AGI reaches them whatever the bend.
        """
        facts = {'state': 'OR', 'income': 54_311.11477777778, 'traditional': 1_100.0, 'social': 52_810.464849673204,
                 'marketplace': (0.0, 0.0, 0.0), 'single': True, 'index': 1.025}
        spending = 92_417.72
        draws = (0.0, 1_100.0, *(cent / 100 for cent in range(79_950, 80_011)))
        margins = self.calculate(spending=0, draws=draws, **facts)[SOLVER]
        margin = self.columns['FundingMargin']
        free = [margins[f'{margin}{ORACLE + offset}'] for offset in range(len(draws))]
        self.assertLess(free[0] - spending, 0)
        self.assertLess(free[1] - spending, 0)
        self.assertLess(free[2] - spending, 0)
        earliest = next(draw for draw, value in zip(draws[2:], free[2:]) if value - spending >= 0)
        values = self.calculate(spending=spending, **facts)[SOLVER]
        final = self.final
        self.assertEqual(values[f'{self.columns["FundingStatus"]}{final}'], 'Funded')
        selected = values[f'{self.columns["draw"]}{final}']
        self.assertGreater(selected, earliest - .01)
        self.assertLessEqual(selected, earliest + 1e-6)
        twin = self.python_result(facts['state'], facts['income'], facts['social'], spending, facts['marketplace'],
                                  facts['traditional'], True, 1.025)
        self.assertEqual(twin[0], 'Funded')
        self.assertAlmostEqual(twin[1], selected, delta=1e-9)


if __name__ == '__main__':
    unittest.main()
