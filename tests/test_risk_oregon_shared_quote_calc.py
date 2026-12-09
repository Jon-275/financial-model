"""Recalculate the shared Oregon quote in LibreOffice and compare it with the Python rules and engine."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import oregon_shared_quote
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_shared_quote import CPI_2026, EXEMPTION_CREDIT, OregonYearFacts, price
from risk_engine.oregon_tax import OregonFederalTaxInputs, OregonIncomeInputs, estimate_oregon_income_tax
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
# Workbook key -> OregonYearFacts field. Filing (F) stays separate.
KEYS = {'B': 'year', 'C': 'primary_age', 'D': 'spouse_age', 'H': 'tax_index', 'AK': 'federal_agi',
        'AI': 'taxable_social_security', 'AN': 'federal_tax', 'PremiumCredit': 'premium_credit'}
ZERO_KEYS = ('AO', 'AQ')  # capital gain and other federal tax: folded into AN in these cases
OUTPUTS = ('CaAgi', 'AS', 'AT')
COLUMNS = {key: get_column_letter(i) for i, key in enumerate(('F', *KEYS, *ZERO_KEYS, *OUTPUTS), 1)}
INFLATION = 0.025


def case(year: int, joint: bool, ages: tuple[int, int], federal_agi: float, social: float = 0.0,
         federal_tax: float = 0.0, premium_credit: float = 0.0, inflation: float = INFLATION) -> OregonYearFacts:
    """Build one household year, with the tax index grown from 1 in 2026."""
    return OregonYearFacts(year=year, joint=joint, primary_age=ages[0], spouse_age=ages[1] if joint else 0,
                           tax_index=(1 + inflation) ** (year - 2026), federal_agi=federal_agi,
                           taxable_social_security=social, federal_tax=federal_tax, premium_credit=premium_credit)


CASES = (
    case(2026, False, (63, 0), 72_500, 18_000, 4_100),           # published 2026 schedule
    case(2026, True, (66, 64), 150_000, 40_000, 14_000),          # subtraction at the full cap; no credit
    case(2026, False, (64, 0), 101_000, 0, 12_000),               # just over the exemption credit limit
    case(2027, False, (66, 0), 30_000, 25_000),                   # the credit wipes the tax
    case(2031, True, (60, 58), 157_000, 0, 15_500),               # working couple
    case(2031, False, (60, 0), 132_000, 0, 20_000),               # a reduced subtraction cap tier
    case(2035, True, (66, 66), 90_000, 20_000, 6_000, 4_000),     # premium tax credit reduces the subtraction
    case(2040, True, (75, 64), 117_000, 45_000, 9_000),           # one spouse aged
    case(2045, True, (80, 78), 30_000, 30_000),                   # Social Security only: no Oregon tax
    case(2060, True, (95, 93), 660_000, 80_000, 150_000),         # large retiree household, top rate
    case(2033, False, (70, 0), -3_000),                           # capital loss year: zero tax
    case(2028, True, (65, 65), 80_000, 20_000, 3_000),            # both filers turn 65: two age additions
    case(2027, False, (66, 0), 60_000, 10_000),                   # credit rounding boundary: index set below
    case(2105, True, (95, 95), 2_000_000, 60_000, 500_000, 0, .05),  # high inflation: both lower breaks reach the top
)
HIGH_INFLATION_ROW = len(CASES) + 1
# Put the 2027 credit just above $270.50 so it rounds to $271: four-decimal factors would give $270.
BOUNDARY = replace(CASES[-2], tax_index=270.50001 / EXEMPTION_CREDIT)
CASES = (*CASES[:-2], BOUNDARY, CASES[-1])
BOUNDARY_ROW = len(CASES)


def quote_cells(rows: tuple[tuple[int, OregonYearFacts], ...]) -> dict[str, object]:
    """Write each case's facts and the authored Oregon quote formulas."""
    cells: dict[str, object] = {}
    for row, facts in rows:
        def ref(key: str) -> str:
            """Resolve a candidate or projection key to this row."""
            return f'({COLUMNS[key]}{row})'

        cells[f'{COLUMNS["F"]}{row}'] = 'MFJ' if facts.joint else 'Single'
        for key, field in KEYS.items():
            cells[f'{COLUMNS[key]}{row}'] = getattr(facts, field)
        for key in ZERO_KEYS:
            cells[f'{COLUMNS[key]}{row}'] = 0
        formulas = oregon_shared_quote.quote_fields(ref, f'{ref("F")}="Single"')
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{row}'] = '=' + formulas[key]
    return cells


def engine_tax(facts: OregonYearFacts) -> float:
    """Price the year with the reference Oregon engine at the CPI the tax index implies."""
    forecast = OregonIndexedIncomeForecast(year=facts.year, observed_through_year=facts.year - 1,
                                           cpi_u_average=Decimal(CPI_2026.numerator) / Decimal(CPI_2026.denominator) * Decimal(repr(facts.tax_index)))
    inputs = OregonIncomeInputs(
        federal_agi=facts.federal_agi, federally_taxable_social_security=facts.taxable_social_security,
        federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=facts.federal_tax,
                                           allowable_aca_premium_credit=facts.premium_credit),
        primary_age=facts.primary_age, spouse_age=facts.spouse_age if facts.joint else None)
    return estimate_oregon_income_tax(facts.year, 'MFJ' if facts.joint else 'Single', inputs,
                                      forecast=forecast).income_tax


class OregonSharedQuoteCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the Oregon quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once, plus one row dated 2025."""
        rows = tuple(enumerate(CASES, 2))
        cells = quote_cells(rows)
        early = len(CASES) + 2
        early_facts = (('F', 'Single'), ('B', 2025), ('C', 63), ('D', 0), ('H', 1), ('AK', 72_500), ('AI', 18_000),
                       ('AN', 4_100), ('PremiumCredit', 0), ('AO', 0), ('AQ', 0))
        for key, value in early_facts:
            cells[f'{COLUMNS[key]}{early}'] = value
        formulas = oregon_shared_quote.quote_fields(lambda key: f'({COLUMNS[key]}{early})',
                                                    f'({COLUMNS["F"]}{early})="Single"')
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{early}'] = '=' + formulas[key]
        plan = {'order': [SHEET], 'cells': {SHEET: cells}}
        with TemporaryDirectory(prefix='oregon-shared-quote-') as folder:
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
        """Oregon AGI, taxable income and tax agree with the Python quote to a millionth of a dollar."""
        for row, facts in enumerate(CASES, 2):
            quote = price(facts)
            expected = {'CaAgi': quote.oregon_agi, 'AS': quote.taxable_income, 'AT': quote.income_tax}
            for key in OUTPUTS:
                with self.subTest(row=row, key=key):
                    self.assertAlmostEqual(self.values[row, key], expected[key], delta=1e-6)

    def test_workbook_matches_the_oregon_engine(self) -> None:
        """Within the chart's rounding, the workbook equals the full Oregon engine at the implied CPI."""
        for row, facts in enumerate(CASES[:-1], 2):  # the engine refuses breaks past the top threshold
            with self.subTest(row=row):
                self.assertAlmostEqual(self.values[row, 'AT'], engine_tax(facts), delta=0.5)

    def test_published_2026_figures(self) -> None:
        """2026: $47,490 taxable and $3,573.375 tax from the published deduction, chart and credit."""
        # 72,500 - 18,000 Social Security - 2,910 deduction - 4,100 federal tax = 47,490.
        self.assertAlmostEqual(self.values[2, 'AS'], 47_490, delta=1e-6)
        self.assertAlmostEqual(self.values[2, 'AT'], 3_573.375, delta=1e-6)

    def test_retirees_with_income_owe_oregon_tax(self) -> None:
        """An Oregon plan never prices zero by omission: the large retiree case owes tax."""
        self.assertGreater(self.values[11, 'AT'], 50_000)

    def test_social_security_only_owes_nothing(self) -> None:
        """Oregon subtracts all taxable Social Security."""
        self.assertEqual(self.values[10, 'AS'], 0)
        self.assertEqual(self.values[10, 'AT'], 0)

    def test_high_inflation_caps_the_lower_breaks_at_the_top_threshold(self) -> None:
        """At a 5% path to 2105 the indexed lower breaks would pass $125,000 Single; they stop there."""
        quote = price(CASES[-1])
        self.assertAlmostEqual(self.values[HIGH_INFLATION_ROW, 'AT'], quote.income_tax, delta=1e-6)
        # Every break sits at $250,000 joint, so the chart is 4.75% below it and 9.9% above it.
        taxable = quote.taxable_income
        self.assertAlmostEqual(quote.income_tax, .0475 * 250_000 + .099 * (taxable - 250_000), delta=1e-6)

    def test_the_credit_rounds_where_the_python_rules_do(self) -> None:
        """At a credit of $270.50001 the workbook and the Python quote both round to $271."""
        quote = price(BOUNDARY)
        self.assertEqual(quote.exemption_credit, 271)
        self.assertAlmostEqual(self.values[BOUNDARY_ROW, 'AT'], quote.income_tax, delta=1e-6)

    def test_a_year_before_the_published_schedule_is_not_priced(self) -> None:
        """2025 is #N/A in every Oregon figure of the workbook and refused by the Python quote."""
        for key in OUTPUTS:
            with self.subTest(key=key):
                self.assertEqual(self.values[self.early, key], '#N/A')
        with self.assertRaises(ValueError):
            case(2025, False, (63, 0), 72_500, 18_000)
