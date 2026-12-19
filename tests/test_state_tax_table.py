"""The shared state tax table: layout, values from the state quotes' constants, and the selected column."""

from __future__ import annotations

import json
import re
from hashlib import sha256
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from author_model import author
import kansas_state_quote
import published_tax
import state_quote_slots
import state_tax_table as table
import tax_policy
from missouri_state_quote import SOCIAL_SECURITY_AGE, _JOINT_DEDUCTION_CAP, _SINGLE_DEDUCTION_CAP
from risk_engine import oregon_shared_quote as oregon
from risk_engine.kansas_tax import KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE
from risk_engine.missouri_bracket_forecast import MISSOURI_PLAN_CHART
from risk_engine.oregon_indexed_forecast import _RATES as OREGON_RATES, _SINGLE_TOP
from risk_engine.missouri_tax import _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP
from state_policy import CALIFORNIA_POLICY, MISSOURI_POLICY
from shared_state_baseline import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


ROOT = Path(__file__).resolve().parents[1]
ROWS_BEFORE_THE_GUARD = '8c5af792fe3adff32c91abddc3fddaf1da7eab35b4d155853ed60f20c268d854'
TEMPLATE = ROOT / 'workbook' / 'build-template.xlsx'
ROWS = {row.name: row for row in table.rows()}
REFERENCE = re.compile(r'(?<!!)\$([A-Z]+)\$(\d+)')


def written_cells() -> dict[str, tuple[object, str]]:
    """Return the table's Tax_Tables cells and styles as configure writes them."""
    cells: dict[str, tuple[object, str]] = {}

    def put(sheet: str, address: str, value: object, style: str) -> None:
        """Record one Tax_Tables cell."""
        if sheet != table.SHEET:
            raise AssertionError(f'The table wrote to {sheet}.')
        cells[address] = (value, style)

    table.configure(put)
    return cells


def tax_table_sources() -> dict[str, object]:
    """Return the Tax_Tables values California cells point at: template, then the cells the build writes."""
    book = load_workbook(TEMPLATE)
    values = {cell.coordinate: cell.value for row in book[table.SHEET].iter_rows() for cell in row
              if cell.value is not None}

    def put(sheet: str, address: str, value: object, style: str | None = None) -> None:
        """Keep the Tax_Tables cells the build writes."""
        if sheet == table.SHEET:
            values[address] = value

    model = SimpleNamespace(put=put, END=130, active=lambda row, formula: formula)
    published_tax.configure(model)
    tax_policy.configure(model, None)
    return values


def resolve(value: object, sources: dict[str, object]) -> object:
    """Evaluate a California cell: a plain reference or the rounded phase-out threshold."""
    if not isinstance(value, str) or not value.startswith('='):
        return value
    if match := re.fullmatch(r'=\$([A-Z])\$(\d+)', value):
        return sources[''.join(match.groups())]
    match = re.fullmatch(r'=ROUND\(\$B\$(\d+)\*([\d.]+),0\)', value)
    assert match is not None, value
    amount = float(str(sources[f'B{match[1]}'])) * float(match[2])
    return int(amount + .5)


class StateTaxTableLayoutTests(TestCase):
    def test_columns_follow_the_dispatch_order(self) -> None:
        """B to G are CA, FL, TX, KS, OR and MO, then the selected state, unit and source."""
        cells = written_cells()
        header = [cells[f'{column}{table.HEADER_ROW}'][0] for column in 'ABCDEFGHIJ']
        self.assertEqual(header, ['Parameter', *state_quote_slots.DISPATCH_ORDER, 'Selected state', 'Unit', 'Source'])
        self.assertEqual(table.FIRST_ROW, 280)
        self.assertEqual(cells['A280'][0], 'STATE TAX PARAMETERS')

    def test_rows_in_order(self) -> None:
        """Every parameter has one row, in the designed order, with no gaps."""
        names = [row.name for row in table.rows()]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[:3], ['Policy version', 'First priced year (0 = every year)', 'Bracket floor 1'])
        self.assertEqual(names[names.index('Published amounts in use (0 = 2025 baseline)') + 1], 'State name')
        self.assertEqual(names[-3:], ['Report tax tables, Annual Detail', table.GUARD, table.CHART_ROUNDED])
        for first, last in (('Bracket floor 1', 'Bracket rate 10'),
                            ('Federal tax subtraction tier floor 1', 'Federal tax subtraction cap, Single 6')):
            self.assertEqual(names.index(last) - names.index(first), 19 if 'Bracket' in first else 17)
        numbers = table.row_numbers()
        self.assertEqual(numbers['Policy version'], 283)
        self.assertEqual(sorted(numbers.values()), list(range(283, 283 + len(names))))
        cells = written_cells()
        self.assertEqual(max(int(address[1:]) for address in cells if address[0] in 'ABCDEFGHIJ'),
                         282 + len(names))

    def test_selected_column_indexes_the_state(self) -> None:
        """H reads the row at the state index, which Inputs B136 gives through the dispatch rule."""
        cells = written_cells()
        self.assertEqual(cells[table.INDEX_CELL][0],
                         '=' + state_quote_slots.jurisdiction_index('Inputs!$B$136'))
        for name, number in table.row_numbers().items():
            with self.subTest(name=name):
                self.assertEqual(cells[f'H{number}'][0], f'=INDEX($B{number}:$G{number},1,$B$281)')
                self.assertTrue(cells[f'I{number}'][0])
                self.assertTrue(cells[f'J{number}'][0])

    def test_styles_are_existing_workbook_styles(self) -> None:
        """The table uses only styles the packager already defines."""
        known = {'band', 'header', 'label', 'note', 'money', 'whole', 'decimal', 'published_percent'}
        self.assertLessEqual({style for _, style in written_cells().values()}, known)


class StateTaxTableValueTests(TestCase):
    def value(self, name: str, state: str) -> object:
        """Return one cell's value."""
        return ROWS[name].value(state)

    def test_oregon_holds_the_department_of_revenue_2026_figures_as_integers(self) -> None:
        """O1: 2,900, 5,800, 260, floors 4,550 / 11,400 / 125,000 and caps 8,750 to 0, multipliers 1, sourced to DoR."""
        expected = {'Standard deduction, Single': 2_900, 'Standard deduction, Joint': 5_800,
                    'Exemption credit per exemption': 260, 'Bracket floor 2': 4_550, 'Bracket floor 3': 11_400,
                    'Bracket floor 4': 125_000,
                    **{f'Federal tax subtraction cap, Single {n}': cap
                       for n, cap in enumerate((8_750, 7_000, 5_250, 3_500, 1_750, 0), 1)},
                    'Indexing, brackets: CPI multiplier onto that year': 1,
                    'Indexing, federal tax subtraction caps: CPI multiplier onto that year': 1}
        for name, value in expected.items():
            with self.subTest(name=name):
                found = self.value(name, 'OR')
                self.assertEqual((type(found), found), (int, value))
        sources = {ROWS[name].source for name in ('Standard deduction, Joint', 'Exemption credit per exemption',
                                                  'Bracket floor 2', 'Federal tax subtraction cap, Single 1')}
        for source in sources:
            with self.subTest(source=source):
                self.assertIn('OR: DoR estimated 2026 figure (OR-ESTIMATE 2026)', table._SOURCES[source])
        self.assertEqual((oregon.SINGLE_DEDUCTION, oregon.JOINT_DEDUCTION, oregon.EXEMPTION_CREDIT,
                          oregon.SINGLE_FLOORS, oregon.CAP_STEPS),
                         (2_900, 5_800, 260, (4_550, 11_400), (8_750, 7_000, 5_250, 3_500, 1_750, 0)))

    def test_the_indexing_guard_is_oregon_alone_and_moves_no_row(self) -> None:
        """Row 406 holds the guard, 1e-9 for Oregon and 0 elsewhere; rows 283 to 405 keep their names and numbers."""
        numbers = table.row_numbers()
        self.assertEqual(numbers[table.GUARD], 406)
        self.assertEqual({state: ROWS[table.GUARD].value(state) for state in table.STATES},
                         {'CA': 0, 'FL': 0, 'TX': 0, 'KS': 0, 'OR': 1e-9, 'MO': 0})
        self.assertEqual(oregon.INDEX_GUARD, 1e-9)
        earlier = ''.join(f'{number} {name}\n' for name, number in sorted(numbers.items(), key=lambda item: item[1])
                          if number < 406)
        # The digest of the name-to-row map of rows 283 to 405, as it was before the guard was added (B0).
        self.assertEqual(sha256(earlier.encode()).hexdigest(), ROWS_BEFORE_THE_GUARD)

    def test_brackets_come_from_the_state_constants(self) -> None:
        """Floors and rates are the quotes' own schedules; unused floors are 1E+15 with the last rate."""
        expected: dict[str, tuple[tuple[float, ...], tuple[float, ...]]] = {
            'KS': ((0, KANSAS_SINGLE_AMOUNTS.lower_band_limit), (KANSAS_LOWER_RATE, KANSAS_UPPER_RATE)),
            'OR': ((0, 4_550, 11_400, _SINGLE_TOP), tuple(float(rate) for rate in OREGON_RATES)),
            'MO': ((0, *MISSOURI_PLAN_CHART.upper_bounds), tuple(float(rate) for rate in MISSOURI_PLAN_CHART.rates)),
        }
        for state, (floors, rates) in expected.items():
            for n in range(1, table.BRACKETS + 1):
                with self.subTest(state=state, bracket=n):
                    floor = floors[n - 1] if n <= len(floors) else table.UNUSED_FLOOR
                    rate = rates[min(n, len(rates)) - 1]
                    self.assertEqual(self.value(f'Bracket floor {n}', state), floor)
                    self.assertEqual(self.value(f'Bracket rate {n}', state), rate)
        self.assertEqual(self.value('Bracket floor cap before the joint multiplier', 'OR'), _SINGLE_TOP)
        self.assertEqual(self.value('Joint bracket multiplier', 'KS'),
                         KANSAS_JOINT_AMOUNTS.lower_band_limit / KANSAS_SINGLE_AMOUNTS.lower_band_limit)
        self.assertEqual(self.value('Joint bracket multiplier', 'MO'), 1)

    def test_deductions_credits_and_subtractions(self) -> None:
        """Every Kansas, Oregon and Missouri amount equals the constant its quote prices with."""
        checks = {
            ('Policy version', 'MO'): MISSOURI_POLICY.version,
            ('First priced year (0 = every year)', 'MO'): MISSOURI_PLAN_CHART.year,
            ('First priced year (0 = every year)', 'OR'): oregon.FIRST_YEAR,
            ('Standard deduction, Single', 'KS'): KANSAS_SINGLE_AMOUNTS.standard_deduction,
            ('Standard deduction, Joint', 'KS'): KANSAS_JOINT_AMOUNTS.standard_deduction,
            ('Standard deduction, Single', 'OR'): oregon.SINGLE_DEDUCTION,
            ('Standard deduction, Joint', 'OR'): oregon.JOINT_DEDUCTION,
            ('Age addition per aged filer, Single', 'KS'): KANSAS_SINGLE_AMOUNTS.age_addition,
            ('Age addition per aged filer, Joint', 'OR'): oregon.JOINT_AGE_ADDITION,
            ('Age at which a filer counts as aged', 'KS'): kansas_state_quote.AGE,
            ('Personal exemption, Joint', 'KS'): KANSAS_JOINT_AMOUNTS.personal_exemption,
            ('Exemption credit per exemption', 'OR'): oregon.EXEMPTION_CREDIT,
            ('Credit ends above federal AGI per filer', 'OR'): oregon.EXEMPTION_LIMIT,
            ('Social Security subtraction minimum age', 'MO'): SOCIAL_SECURITY_AGE,
            ('Federal tax subtraction cap joint multiplier', 'MO'): _JOINT_DEDUCTION_CAP / _SINGLE_DEDUCTION_CAP,
            ('Private pension subtraction cap per owner', 'MO'): _PRIVATE_PENSION_CAP,
            ('Indexing, brackets: CPI multiplier onto that year', 'OR'): 1,
            ('Indexing, federal tax subtraction caps: CPI multiplier onto that year', 'OR'): 1,
            ('Indexing, brackets: index from year (0 = not indexed)', 'MO'): MISSOURI_PLAN_CHART.year,
            ('Indexing, brackets: index from year (0 = not indexed)', 'KS'): 0,
        }
        for (name, state), expected in checks.items():
            with self.subTest(name=name, state=state):
                self.assertEqual(self.value(name, state), expected)
        tiers = {'MO': ((0, *_FEDERAL_DEDUCTION_BOUNDS), _FEDERAL_DEDUCTION_RATES, (_SINGLE_DEDUCTION_CAP,)),
                 'OR': ((0, *oregon.CAP_TIERS), (1,), oregon.CAP_STEPS)}
        for state, (floors, rates, caps) in tiers.items():
            for n in range(1, table.TIERS + 1):
                with self.subTest(state=state, tier=n):
                    self.assertEqual(self.value(f'Federal tax subtraction tier floor {n}', state),
                                     floors[n - 1] if n <= len(floors) else table.UNUSED_FLOOR)
                    self.assertEqual(self.value(f'Federal tax subtraction rate {n}', state),
                                     rates[min(n, len(rates)) - 1])
                    self.assertEqual(self.value(f'Federal tax subtraction cap, Single {n}', state),
                                     caps[min(n, len(caps)) - 1])

    def test_california_points_at_its_existing_cells(self) -> None:
        """California cells are formulas on the existing rows, so Tax_Tables stays its one source."""
        growth = published_tax.CALIFORNIA_CREDIT_THRESHOLD_GROWTH_2026
        expected = {
            'Policy version': CALIFORNIA_POLICY.version,
            'Bracket floor 1': '=$E$160', 'Bracket floor 9': '=$E$168', 'Bracket floor 10': table.UNUSED_FLOOR,
            'Bracket rate 1': '=$B$160', 'Bracket rate 9': '=$B$168', 'Bracket rate 10': '=$B$168',
            'Standard deduction, Single': '=$B$242', 'Standard deduction, Joint': '=$B$241',
            'Exemption credit per exemption': '=$B$244',
            'Credit phase-out start, Single': f'=ROUND($B$193*{growth},0)',
            'Credit phase-out start, Joint': f'=ROUND($B$192*{growth},0)',
            'Credit phase-out step of AGI': '=$B$194', 'Credit reduction per exemption and step': '=$B$195',
            'Surtax rate': '=$B$44', 'Surtax threshold': '=$B$45',
            'Disability insurance employee rate, 2026': '=$B$46',
            'Disability insurance employee rate, 2027 on': '=$B$251',
            '2025 baseline standard deduction, Joint': '=$B$42', '2025 baseline bracket floor 9': '=$C$168',
        }
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.value(name, 'CA'), value)
        sources = tax_table_sources()
        for n, floor in enumerate(published_tax.CALIFORNIA[160], 1):
            self.assertEqual(resolve(self.value(f'Bracket floor {n}', 'CA'), sources), floor)
        joint = published_tax.CALIFORNIA[30]
        multiplier = self.value('Joint bracket multiplier', 'CA')
        self.assertEqual([floor * multiplier for floor in published_tax.CALIFORNIA[160]], list(joint))
        self.assertEqual(resolve(self.value('Standard deduction, Joint', 'CA'), sources),
                         published_tax.SCALARS[241][1])
        self.assertEqual(resolve(self.value('Exemption credit per exemption', 'CA'), sources),
                         published_tax.SCALARS[244][1])

    def test_florida_and_texas_owe_no_income_tax(self) -> None:
        """Florida and Texas rows are zero, apart from their versions and the unused floors."""
        for state in ('FL', 'TX'):
            for row in table.rows():
                with self.subTest(state=state, name=row.name):
                    value = row.value(state)
                    if row.name in REPORT_TEXT_ROWS:
                        continue
                    if row.name == 'Policy version':
                        self.assertRegex(str(value), r'^(fl|tx)-individual-v1$')
                    elif row.name.startswith('Bracket floor ') and row.name != 'Bracket floor 1' \
                            or row.name == 'Bracket floor cap before the joint multiplier':
                        self.assertEqual(value, table.UNUSED_FLOOR)
                    else:
                        self.assertEqual(value, 0)


REPORT_TEXT = {
    'CA': ('California', 'US federal and California taxes', 'Published tables (2026 income / 2027 SDI)',
           'Published California tables'),
    'FL': ('Florida', 'US federal taxes • Florida resident', 'No Florida individual income tax', 'Federal tables'),
    'TX': ('Texas', 'US federal taxes • Texas resident', 'No Texas individual income tax', 'Federal tables'),
    'KS': ('Kansas', 'US federal and Kansas taxes', 'Kansas 2026 amounts, not indexed in later years',
           'Kansas 2026 amounts, not indexed in later years'),
    'OR': ('Oregon', 'US federal and Oregon taxes', 'Oregon 2026 amounts, indexed in later years',
           'Oregon 2026 amounts, indexed in later years'),
    'MO': ('Missouri', 'US federal and Missouri taxes', 'Missouri 2027 chart forecast, indexed in later years',
           'Missouri 2027 chart forecast, indexed in later years'),
}
REPORT_TEXT_ROWS = ('State name', 'Report tax scope', 'Report tax tables, Summary', 'Report tax tables, Annual Detail')


class StateTaxTableReportTextTests(TestCase):
    def test_each_state_has_its_report_text(self) -> None:
        """Every state names itself; CA, FL and TX keep the report's earlier wording exactly."""
        for state, expected in REPORT_TEXT.items():
            with self.subTest(state=state):
                self.assertEqual(tuple(ROWS[name].value(state) for name in REPORT_TEXT_ROWS), expected)

    def test_captions_state_the_table_facts(self) -> None:
        """Each priced state's captions name its first priced year and whether its brackets are indexed."""
        first = ROWS[table.FIRST_PRICED_YEAR]
        indexing = [ROWS[f'Indexing, {part}: index from year (0 = not indexed)']
                    for part in ('brackets', 'standard deduction')]
        stale = re.compile(r'forecasts|Dated|nominal|income forecast', re.IGNORECASE)
        for state in ('KS', 'OR', 'MO'):
            year = first.value(state)
            from_years = {row.value(state) for row in indexing} - {0}
            self.assertLessEqual(from_years, {year})
            expected = f'{year} chart forecast, indexed' if state == 'MO' else (
                f'{year} amounts, indexed' if from_years else f'{year} amounts, not indexed')
            for name in ('Report tax tables, Summary', 'Report tax tables, Annual Detail'):
                caption = str(ROWS[name].value(state))
                with self.subTest(state=state, row=name):
                    self.assertIn(f'{ROWS["State name"].value(state)} {expected} in later years', caption)
                    if state != 'MO':
                        self.assertNotRegex(caption, stale)

    def test_text_rows_follow_the_rule_rows(self) -> None:
        """The text rows are appended, so every earlier row keeps its number."""
        numbers = table.row_numbers()
        self.assertEqual(numbers['Published amounts in use (0 = 2025 baseline)'], 401)
        self.assertEqual([numbers[name] for name in REPORT_TEXT_ROWS], [402, 403, 404, 405])
        self.assertEqual(table.selected('State name'), 'Tax_Tables!$H$402')


class StateTaxTablePlanTests(TestCase):
    def test_rows_280_on_hold_only_the_table(self) -> None:
        """The template ends before row 280, and a six-state build writes nothing else there."""
        self.assertLess(load_workbook(TEMPLATE)[table.SHEET].max_row, table.FIRST_ROW)
        with TemporaryDirectory(prefix='state-tax-table-') as folder:
            plan_path = Path(folder) / 'plan.json'
            subprocess.run([sys.executable, '-W', 'ignore', 'tools/model_plan.py', '--test-ordered-state-catalog-runtime',
                            str(TEMPLATE), str(plan_path)], cwd=ROOT, check=True, capture_output=True,
                           env={'PYTHONPATH': 'tools', 'PATH': '/usr/bin:/bin'})
            plan = json.loads(plan_path.read_text())
        tables = plan['cells'][table.SHEET]
        later = {address: value for address, value in tables.items() if int(address.lstrip('ABCDEFGHIJ')) >= 280}
        self.assertEqual(later, {address: value for address, (value, _) in written_cells().items()})
        self.assertEqual(tables['A2'], table.CAPTION)


@skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the selected-state column')
class StateTaxTableCalcTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Recalculate one copy of the table per state, plus one with an unknown code."""
        sources = tax_table_sources()
        cells = written_cells()
        cls.codes = (*state_quote_slots.DISPATCH_ORDER, 'ca')
        inputs = {f'B{n}': code for n, code in enumerate(cls.codes, 1)}
        sheets: dict[str, dict[str, object]] = {'Inputs': inputs}
        referenced = {''.join(match) for value, _ in cells.values() if isinstance(value, str)
                      for match in REFERENCE.findall(value) if int(match[1]) < table.FIRST_ROW}
        for n, code in enumerate(cls.codes, 1):
            sheet = {address: value.replace('Inputs!$B$136', f'Inputs!$B${n}') if isinstance(value, str) else value
                     for address, (value, _) in cells.items()}
            sheet |= {address: sources[address] for address in referenced}
            sheets[f'T{n}'] = sheet
        plan = {'order': list(sheets), 'cells': sheets}
        with TemporaryDirectory(prefix='state-tax-table-') as folder:
            directory = Path(folder)
            source, output = directory / 'table.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as book:
                cls.selected = {n: {name: book[f'T{n}'][f'H{number}'].value
                                    for name, number in table.row_numbers().items()}
                                for n in range(1, len(cls.codes) + 1)}
        cls.sources = sources

    def test_selected_column_matches_each_state(self) -> None:
        """Column H shows the selected state's value, with California resolved from its cells."""
        for n, code in enumerate(state_quote_slots.DISPATCH_ORDER, 1):
            for name, row in ROWS.items():
                with self.subTest(state=code, name=name):
                    expected = resolve(row.value(code), self.sources)
                    actual = self.selected[n][name]
                    if isinstance(expected, str):
                        self.assertEqual(actual, expected)
                    else:
                        self.assertAlmostEqual(float(actual), float(expected), delta=1e-9 * max(1, abs(expected)))

    def test_unknown_state_selects_nothing(self) -> None:
        """A code outside the dispatch list, such as lower-case ca, gives #N/A, never a value."""
        self.assertEqual(set(self.selected[len(self.codes)].values()), {'#N/A'})
