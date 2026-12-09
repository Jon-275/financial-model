"""Recalculate the shared Kansas quote in LibreOffice and compare it with the Python rules."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import kansas_state_quote
from risk_engine.kansas_shared_quote import KansasYearFacts, price
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
# Workbook key -> KansasYearFacts field. Filing (F) stays separate.
KEYS = {'B': 'year', 'C': 'primary_age', 'D': 'spouse_age', 'AK': 'federal_agi', 'AI': 'taxable_social_security'}
OUTPUTS = ('CaAgi', 'AS', 'AT')
COLUMNS = {key: get_column_letter(i) for i, key in enumerate(('F', *KEYS, *OUTPUTS), 1)}


def case(year: int, joint: bool, ages: tuple[int, int], federal_agi: float, social: float = 0.0) -> KansasYearFacts:
    """Build one household year."""
    return KansasYearFacts(year=year, joint=joint, primary_age=ages[0], spouse_age=ages[1] if joint else 0,
                           federal_agi=federal_agi, taxable_social_security=social)


CASES = (
    case(2027, False, (63, 0), 72_500, 18_000),        # retiree under 65, both bands
    case(2030, False, (66, 0), 30_000, 25_000),        # age addition, income below the deductions
    case(2031, True, (60, 58), 157_000),               # working couple, wages net of deferrals
    case(2040, True, (75, 64), 117_000, 45_000),       # one spouse aged
    case(2045, True, (80, 78), 30_000, 30_000),        # Social Security only: no Kansas tax
    case(2060, True, (95, 93), 660_000, 80_000),       # large retiree household
    case(2033, False, (70, 0), -3_000),                # capital loss year: negative AGI, zero tax
    case(2030, False, (62, 0), 70_000, 30_000),        # T1: $40k IRA draw and $30k taxable Social Security
    case(2030, False, (62, 0), 80_000, 40_000),        # T1 with $10k more taxable Social Security
    case(2027, True, (70, 70), 150_000, 50_000),       # both aged, 2027
    case(2040, True, (70, 70), 150_000, 50_000),       # the same household in 2040: amounts are not indexed
    case(2026, False, (65, 0), 20_000, 15_000),        # 2026 prices a computed zero
)


def quote_cells() -> dict[str, object]:
    """Write each case's facts and the authored Kansas quote formulas."""
    cells: dict[str, object] = {}
    for row, facts in enumerate(CASES, 2):
        def ref(key: str) -> str:
            """Resolve a candidate or projection key to this row."""
            return f'({COLUMNS[key]}{row})'

        cells[f'{COLUMNS["F"]}{row}'] = 'MFJ' if facts.joint else 'Single'
        for key, field in KEYS.items():
            cells[f'{COLUMNS[key]}{row}'] = getattr(facts, field)
        formulas = kansas_state_quote.quote_fields(ref, f'{ref("F")}="Single"')
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{row}'] = '=' + formulas[key]
    return cells


class KansasStateQuoteCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the Kansas quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once, plus one row dated 2025."""
        cells = quote_cells()
        early = len(CASES) + 2
        for column, value in zip(COLUMNS.values(), ('Single', 2025, 63, 0, 72_500, 18_000), strict=False):
            cells[f'{column}{early}'] = value
        formulas = kansas_state_quote.quote_fields(lambda key: f'({COLUMNS[key]}{early})',
                                                   f'({COLUMNS["F"]}{early})="Single"')
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{early}'] = '=' + formulas[key]
        plan = {'order': [SHEET], 'cells': {SHEET: cells}}
        with TemporaryDirectory(prefix='kansas-state-quote-') as folder:
            directory = Path(folder)
            source, output = directory / 'quote.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as book:
                sheet = book[SHEET]
                cls.values = {(row, key): sheet[f'{COLUMNS[key]}{row}'].value
                              for row in range(2, early + 1) for key in OUTPUTS}
        cls.early = early

    def test_workbook_matches_the_python_rules(self) -> None:
        """Kansas AGI, taxable income and tax agree with the Python quote to a millionth of a dollar."""
        for row, facts in enumerate(CASES, 2):
            quote = price(facts)
            expected = {'CaAgi': quote.kansas_agi, 'AS': quote.taxable_income, 'AT': quote.income_tax}
            for key in OUTPUTS:
                with self.subTest(row=row, key=key):
                    self.assertAlmostEqual(self.values[row, key], expected[key], delta=1e-6)

    def test_published_figures(self) -> None:
        """The first case prices from the published schedule: $41,735 taxable, $2,241.41 tax."""
        # 72,500 - 18,000 Social Security - 3,605 deduction - 9,160 exemption = 41,735 taxable.
        self.assertAlmostEqual(self.values[2, 'AS'], 41_735, delta=1e-6)
        self.assertAlmostEqual(self.values[2, 'AT'], 0.052 * 23_000 + 0.0558 * 18_735, delta=1e-6)

    def test_retirees_with_income_owe_kansas_tax(self) -> None:
        """A Kansas plan never prices zero by omission: the large retiree case owes tax."""
        self.assertGreater(self.values[7, 'AT'], 25_000)

    def test_social_security_is_exempt(self) -> None:
        """Raising federal AGI and taxable Social Security together leaves Kansas tax unchanged ($1,432.31)."""
        self.assertAlmostEqual(self.values[9, 'AT'], 1_432.31, delta=0.005)
        self.assertAlmostEqual(self.values[10, 'AT'], self.values[9, 'AT'], delta=1e-9)

    def test_later_years_keep_the_2027_amounts(self) -> None:
        """Kansas does not index: the same household owes $3,845.03 in 2027 and in 2040."""
        self.assertAlmostEqual(self.values[11, 'AT'], 3_845.03, delta=0.005)
        self.assertAlmostEqual(self.values[12, 'AT'], self.values[11, 'AT'], delta=1e-9)

    def test_2026_prices_a_number(self) -> None:
        """2026 has a published schedule: a low-income year owes a computed zero, not #N/A."""
        self.assertEqual(self.values[13, 'AT'], 0)

    def test_a_year_before_the_published_schedule_is_not_priced(self) -> None:
        """2025 is #N/A in every Kansas figure of the workbook and refused by the Python quote."""
        for key in OUTPUTS:
            with self.subTest(key=key):
                self.assertEqual(self.values[self.early, key], '#N/A')
        with self.assertRaises(ValueError):
            case(2025, False, (63, 0), 72_500, 18_000)
