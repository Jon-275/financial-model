"""Each packaged runner refreshes exactly the funding source rows its workbook writes."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import json
from pathlib import Path
import re
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from formula_sources import LocalSources, SourceBank, source_bank
from funding_search import ROWS
from package_macro import _runner_source
from state_policy_runner import FIRST_YEAR_SOURCES, workbook_source_bank

ROOT = Path(__file__).resolve().parents[1]
# Build modes whose runner keeps the released per-year refresh, with the package options that select it.
STAGED_RUNNERS: dict[str, dict[str, bool]] = {
    'none': {},
    '--test-california-policy': {'state_policy_preflight': True},
    '--test-single-native-candidate': {'filing_candidate': True},
    '--test-multi-state-runtime': {'multi_state_preflight': True},
    '--test-state-filing-runtime': {'state_filing_preflight': True},
    '--test-state-catalog-runtime': {'state_catalog_preflight': True},
    '--test-ordered-inputs-runtime': {'state_filing_preflight': True, 'ordered': True},
    '--test-ordered-state-catalog-runtime': {'state_catalog_preflight': True, 'ordered': True},
}
# The other runners calculate whole trials, so they hold no fixed source rows.
FULL_CALCULATION_RUNNERS: tuple[dict[str, bool], ...] = (
    {'kansas_market_preflight': True}, {'kansas_variable_cpi_preflight': True}, {'kansas_invested_preflight': True},
    {'oregon_market_preflight': True}, {'oregon_market_preflight': True, 'ordered': True},
    {'ordered_catalog_preflight': True, 'ordered': True}, {'ordered_catalog_marketplace': True, 'ordered': True},
    {'ordered_five_state_invested_preflight': True, 'ordered': True},
)
LINK = re.compile(r'\$BE\$(\d+)(?::\$[A-Z]+\$(\d+))?')


def compile_plan(mode: str, directory: Path) -> dict[str, object]:
    """Compile one build mode's plan and return its trial solver cells."""
    output = directory / f'{mode.strip("-") or "none"}.json'
    arguments = [] if mode == 'none' else [mode]
    run([sys.executable, '-W', 'ignore', str(ROOT / 'tools/model_plan.py'), *arguments,
         str(ROOT / 'workbook/build-template.xlsx'), str(output)],
        cwd=ROOT, env={'PYTHONPATH': str(ROOT / 'tools')}, check=True, capture_output=True)
    cells: dict[str, object] = json.loads(output.read_text())['cells']['Trial_Funding_Calc']
    return cells


@cache
def staged_plans() -> dict[str, dict[str, object]]:
    """Compile every staged runner's build mode once and return its trial solver cells."""
    with TemporaryDirectory() as temporary, ThreadPoolExecutor(4) as pool:
        return dict(zip(STAGED_RUNNERS, pool.map(lambda mode: compile_plan(mode, Path(temporary)), STAGED_RUNNERS)))


def calculated_columns(runner: str) -> set[int]:
    """Return the trial solver columns the runner calculates in each cash year: its year ranges and the source bank."""
    columns = {column_index_from_string('BE')}
    for first, last in re.findall(r'solver\.Range\("([A-Z]+)" & firstSolverRow & ":([A-Z]+)"', runner):
        columns.update(range(column_index_from_string(first), column_index_from_string(last) + 1))
    return columns


def rows_read_first_by_year(cells: dict[str, object]) -> tuple[dict[int, set[int]], set[int]]:
    """Group the written BE rows by the first cash year whose search formulas read them."""
    first: dict[int, int] = {}
    written = set()
    for address, formula in cells.items():
        column, row = coordinate_from_string(address)
        if column == 'BE' and row > 1:
            written.add(row)
        if not isinstance(formula, str):
            continue
        for top, bottom in LINK.findall(formula):
            for linked in range(int(top), int(bottom or top) + 1):
                first[linked] = min(first.get(linked, row), row)
    years: dict[int, set[int]] = defaultdict(set)
    for linked, row in first.items():
        years[(row - 2) // ROWS].add(linked)
    return years, written


def refreshed_by_year(runner: str, years: int) -> dict[int, set[int]]:
    """Read the BE rows the runner recalculates before each cash year's search."""
    first = set(re.findall(r'solver\.Range\("BE2:BE(\d+)"\)\.Calculate', runner))
    start, stride = map(int, re.search(r'firstSourceRow = (\d+) \+ \(yearRow - 7\) \* (\d+)', runner).groups())
    width = int(re.search(r'\(firstSourceRow \+ (\d+)\)\)\.Calculate', runner)[1]) + 1
    assert len(first) == 1, first
    refreshed = {0: set(range(2, int(first.pop()) + 1))}
    for year in range(1, years):
        begin = start + (year - 1) * stride
        refreshed[year] = set(range(begin, begin + width))
    return refreshed


class RunnerSourceBankTests(unittest.TestCase):
    def test_every_staged_runner_refreshes_exactly_its_written_source_rows(self) -> None:
        """Fail when a fixed refresh schedule misses or mistimes a linked value in any build."""
        plans = staged_plans()
        for mode, options in STAGED_RUNNERS.items():
            with self.subTest(mode=mode):
                cells = plans[mode]
                needed, written = rows_read_first_by_year(cells)
                self.assertEqual(set().union(*needed.values()), written)
                selection = {name: value for name, value in options.items() if name != 'state_policy_preflight'}
                runner = _runner_source(options.get('state_policy_preflight', False), None,
                                        source_bank=lambda: source_bank(cells.items(), ROWS), **selection)
                self.assertEqual(refreshed_by_year(runner, len(needed)), dict(needed))

    def test_every_solver_formula_column_is_calculated_each_year(self) -> None:
        """Fail when a trial solver formula, such as a year's state amount, sits outside the runner's year ranges."""
        for mode, options in STAGED_RUNNERS.items():
            cells = staged_plans()[mode]
            formulas = {column_index_from_string(coordinate_from_string(address)[0])
                        for address, value in cells.items()
                        if isinstance(value, str) and value.startswith('=') and coordinate_from_string(address)[1] > 1}
            selection = {name: value for name, value in options.items() if name != 'state_policy_preflight'}
            runner = _runner_source(options.get('state_policy_preflight', False), None, **selection)
            with self.subTest(mode=mode):
                self.assertLessEqual(formulas, calculated_columns(runner))
        self.assertIn(column_index_from_string('CD'), formulas)  # The last mode reads the state tax table.

    def test_full_calculation_runners_hold_no_source_rows(self) -> None:
        """Need no workbook bank where the runner recalculates the whole trial."""
        for options in FULL_CALCULATION_RUNNERS:
            with self.subTest(**options):
                runner = _runner_source(False, None, **options)
                self.assertNotIn(FIRST_YEAR_SOURCES, runner)
                self.assertNotIn('firstSourceRow', runner)

    def test_packaging_reads_the_bank_from_the_workbook_formulas(self) -> None:
        """Read the same bank from a saved workbook as from the plan's cells."""
        cells = {'BE2': '=X!A1', 'BE3': '=X!A2', 'BE4': '=X!A3', 'BE5': '=X!A4',
                 'A2': '=$BE$2+$BE$3', f'A{2 + ROWS}': '=$BE$4', f'C{3 + 2 * ROWS}': '=SUM($BE$5:$BF$5)'}
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'bank.xlsx'
            book = Workbook()
            book.active.title = 'Trial_Funding_Calc'
            for address, formula in cells.items():
                book.active[address] = formula
            book.save(path)
            self.assertEqual(workbook_source_bank(path), source_bank(cells.items(), ROWS))
        self.assertEqual(source_bank(cells.items(), ROWS), SourceBank(3, 4, 1))

    def test_uneven_or_unread_source_rows_have_no_fixed_schedule(self) -> None:
        """Reject a bank that one opening block and equal later blocks cannot refresh."""
        even = {'BE2': '=X!A1', 'BE3': '=X!A2', 'BE4': '=X!A3', 'A2': '=$BE$2+$BE$3', f'A{2 + ROWS}': '=$BE$4'}
        self.assertEqual(source_bank(even.items(), ROWS), SourceBank(3, 4, 1))
        for name, cells in (('unread', {**even, 'BE5': '=X!A4'}),
                            ('uneven', {**even, 'BE5': '=X!A4', 'BE6': '=X!A5', f'A{2 + 2 * ROWS}': '=$BE$5:$BF$6'})):
            with self.subTest(name), self.assertRaises(ValueError):
                source_bank(cells.items(), ROWS)

    def test_later_years_share_only_the_opening_links(self) -> None:
        """Give each later year its own link to a value first read after the opening year."""
        cells: dict[str, object] = {}
        sources = LocalSources(lambda _sheet, address, value, _style=None: cells.__setitem__(address, value))
        for year in range(4):
            first = 2 + year * ROWS
            # Every year reads the same Tax_Tables cell; only the opening year reads the rate.
            reads = '=Tax_Tables!$H$284+Projection!$B$' + str(6 + year)
            if year == 0:
                reads += '+Tax_Tables!$B$10'
            cells[f'A{first}'] = sources.localize('Trial_Funding_Calc', reads, first)
        self.assertEqual([cells.get(f'BE{row}') for row in range(2, 9)],
                         ["='Tax_Tables'!$H$284", "='Projection'!$B$6", "='Tax_Tables'!$B$10",
                          "='Projection'!$B$7", "='Projection'!$B$8", "='Projection'!$B$9", None])
        self.assertEqual(cells[f'A{2 + 3 * ROWS}'], '=$BE$2+$BE$7')
        self.assertEqual(source_bank(cells.items(), ROWS), SourceBank(4, 5, 1))
        cells.clear()
        sources = LocalSources(lambda _sheet, address, value, _style=None: cells.__setitem__(address, value))
        for year in range(4):
            first = 2 + year * ROWS
            reads = '=Projection!$B$' + str(6 + year) + ('+Tax_Tables!$H$284' if year else '')
            cells[f'A{first}'] = sources.localize('Trial_Funding_Calc', reads, first)
        # A value first read in the second year is linked again by each later year.
        self.assertEqual(cells[f'A{2 + 3 * ROWS}'], '=$BE$7+$BE$8')
        self.assertEqual(source_bank(cells.items(), ROWS), SourceBank(2, 3, 2))


if __name__ == '__main__':
    unittest.main()
