"""Recalculate the shared Oregon quote in LibreOffice and compare it with the Python rules and engine."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import oregon_shared_quote
from risk_engine.oregon_shared_quote import EXEMPTION_CREDIT, OregonYearFacts, amounts, price
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)
from shared_state_baseline import SOFFICE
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
    case(2027, False, (66, 0), 60_000, 10_000),                   # 2.5%: the credit tie 266.5 and the deduction 2,970
    case(2027, True, (60, 60), 60_000, 10_000),                   # 2.5%: the Joint deduction knife edge 5,945
    case(2027, False, (66, 0), 60_000, 10_000),                   # credit just above 267.50: index set below
    case(2027, False, (66, 0), 60_000, 10_000),                   # credit just below 266.50: index set below
    case(2105, True, (95, 95), 2_000_000, 60_000, 500_000, 0, .05),  # high inflation: both lower breaks reach the top
)
HIGH_INFLATION_ROW = len(CASES) + 1
# The credit rounds a half up, after the guard: 266.5 -> 267, 267.50001 -> 268 and 266.49999 -> 266.
TIE_ROW, KNIFE_ROW = len(CASES) - 3, len(CASES) - 2
ABOVE = replace(CASES[-3], tax_index=267.50001 / EXEMPTION_CREDIT)
BELOW = replace(CASES[-2], tax_index=266.49999 / EXEMPTION_CREDIT)
CASES = (*CASES[:-3], ABOVE, BELOW, CASES[-1])
BOUNDARY_ROW = len(CASES) - 1
CREDITS = {TIE_ROW: 267, BOUNDARY_ROW: 268, BOUNDARY_ROW + 1: 266}
# Unit OR-2: a cent below, at and a cent above each indexed chart floor, where the tax steps by the rounding of the
# band below (whole-dollar bases), in 2026 and in 2040 at 2.5%; ages 60, so no age addition and no subtraction.
FLOOR_STEPS = (-0.01, 0.0, 0.01)
FLOOR_CASES = tuple(
    case(year, joint, (60, 60), floor_ * filers + deduction * filers + step)
    for year in (2026, 2040)
    for joint, filers in ((False, 1), (True, 2))
    for deduction, floors in ((amounts((1 + INFLATION) ** (year - 2026)).single_deduction,
                               amounts((1 + INFLATION) ** (year - 2026)).single_floors),)
    for floor_ in floors
    for step in FLOOR_STEPS)
FIRST_FLOOR_ROW = len(CASES) + 2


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
    """Price a 2026 year with the reference Oregon engine on the Department of Revenue basis (OR-ESTIMATE 2026)."""
    inputs = OregonIncomeInputs(
        federal_agi=facts.federal_agi, federally_taxable_social_security=facts.taxable_social_security,
        federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=facts.federal_tax,
                                           allowable_aca_premium_credit=facts.premium_credit),
        primary_age=facts.primary_age, spouse_age=facts.spouse_age if facts.joint else None)
    return estimate_oregon_income_tax(facts.year, 'MFJ' if facts.joint else 'Single', inputs,
                                      basis=OregonIncomeBasis.OR_ESTIMATE_2026).income_tax


class OregonSharedQuoteCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the Oregon quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once, plus one row dated 2025."""
        rows = tuple(enumerate((*CASES, *FLOOR_CASES), 2))
        cells = quote_cells(rows)
        early = len(CASES) + len(FLOOR_CASES) + 2
        early_facts = (('F', 'Single'), ('B', 2025), ('C', 63), ('D', 0), ('H', 1), ('AK', 72_500), ('AI', 18_000),
                       ('AN', 4_100), ('PremiumCredit', 0), ('AO', 0), ('AQ', 0))
        for key, value in early_facts:
            cells[f'{COLUMNS[key]}{early}'] = value
        formulas = oregon_shared_quote.quote_fields(lambda key: f'({COLUMNS[key]}{early})',
                                                    f'({COLUMNS["F"]}{early})="Single"')
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{early}'] = '=' + formulas[key]
        # The host check: the Joint deduction at 2.5% in 2027 with no guard and with it, from a typed index, in
        # the twin's FLOOR form and in the form the workbook ships (state_rules._rounded, mode 2 = down).
        host = early + 1
        cells[f'A{host}'], cells[f'B{host}'] = 1.025, 0.000000001
        cells[f'C{host}'] = f'=FLOOR(5800*A{host},5)'
        cells[f'D{host}'] = f'=FLOOR(5800*A{host}+B{host},5)'
        cells[f'E{host}'] = f'=MAX(1,5)*ROUNDDOWN((5800*A{host}+0)/MAX(1,5)+(2=1)/2,(2=0)*100)'
        cells[f'F{host}'] = f'=MAX(1,5)*ROUNDDOWN((5800*A{host}+B{host})/MAX(1,5)+(2=1)/2,(2=0)*100)'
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
                cls.host = tuple(sheet[f'{column}{host}'].value for column in 'CDEF')
        cls.early = early

    def test_workbook_matches_the_python_rules(self) -> None:
        """Oregon AGI, taxable income and tax agree with the Python quote to a millionth of a dollar."""
        for row, facts in enumerate((*CASES, *FLOOR_CASES), 2):
            quote = price(facts)
            expected = {'CaAgi': quote.oregon_agi, 'AS': quote.taxable_income, 'AT': quote.income_tax}
            for key in OUTPUTS:
                with self.subTest(row=row, key=key):
                    self.assertAlmostEqual(self.values[row, key], expected[key], delta=1e-6)

    def test_workbook_matches_the_oregon_engine(self) -> None:
        """The 2026 rows equal the full Oregon engine on the Department of Revenue basis, to a millionth of a dollar.

        Since OR-1 the planner indexes from the Department of Revenue's 2026 figures, not from a CPI, so the
        engine's CPI forecast (statutory base amounts at an assumed CPI) is no longer the planner's oracle after
        2026: the comparison of the later rows with it was retired, and those rows are held by the Python quote.
        Since OR-2 the chart's bases are whole dollars, as the engine's, so the 0.50 allowance for them is gone.
        """
        rows = [(row, facts) for row, facts in enumerate((*CASES, *FLOOR_CASES), 2) if facts.year == 2026]
        self.assertEqual(len(rows), 3 + 12)
        for row, facts in rows:
            with self.subTest(row=row):
                self.assertAlmostEqual(self.values[row, 'AT'], engine_tax(facts), delta=1e-6)

    def test_the_tax_steps_at_each_floor_by_the_band_below(self) -> None:
        """At a floor the tax is the band below's; a cent above, the next band's whole-dollar base plus a cent's tax.

        In 2026 the steps are -0.125 and -0.375 Single, -0.25 and +0.25 Joint. The workbook steps where Python does.
        """
        for index in range(0, len(FLOOR_CASES), 3):
            below, at, above = (self.values[FIRST_FLOOR_ROW + index + offset, 'AT'] for offset in range(3))
            facts = FLOOR_CASES[index + 1]
            quotes = [price(FLOOR_CASES[index + offset]).income_tax for offset in range(3)]
            with self.subTest(year=facts.year, joint=facts.joint, agi=facts.federal_agi):
                self.assertAlmostEqual(above - at, quotes[2] - quotes[1], delta=1e-6)
                self.assertAlmostEqual(at - below, quotes[1] - quotes[0], delta=1e-6)

    def test_published_2026_figures(self) -> None:
        """2026: $47,500 taxable and $3,576.75 tax from the Department of Revenue deduction, chart and credit."""
        # 72,500 - 18,000 Social Security - 2,900 deduction - 4,100 federal tax = 47,500.
        # 678 (216 + 462, the whole-dollar bases of OR-2) + 8.75% x (47,500 - 11,400) = 3,836.75, less the 260
        # credit = 3,576.75. On OR-1's exact bases (216.125 + 462.375) it was 3,577.25; on the v1.7.0 basis
        # (deduction 2,910) 47,490 and 3,573.375.
        self.assertAlmostEqual(self.values[2, 'AS'], 47_500, delta=1e-6)
        self.assertAlmostEqual(self.values[2, 'AT'], 3_576.75, delta=1e-6)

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
        """The tie 266.5 rounds up to 267; 267.50001 to 268 and 266.49999 to 266, in the workbook and in Python."""
        for row, credit in CREDITS.items():
            with self.subTest(row=row):
                quote = price(CASES[row - 2])
                self.assertEqual(quote.exemption_credit, credit)
                self.assertAlmostEqual(self.values[row, 'AT'], quote.income_tax, delta=1e-6)

    def test_the_knife_edges_are_the_decimal_amounts(self) -> None:
        """At 2.5% in 2027 the Joint deduction is 5,945 and the Single 2,970 (5,940 and 2,965 with no guard)."""
        self.assertEqual(CASES[KNIFE_ROW - 2].tax_index, 1.025)
        year = amounts(1.025)
        self.assertEqual((year.joint_deduction, year.single_deduction), (5_945, 2_970))
        for row in (TIE_ROW, KNIFE_ROW):
            quote = price(CASES[row - 2])
            with self.subTest(row=row):
                self.assertAlmostEqual(self.values[row, 'AS'], quote.taxable_income, delta=1e-6)

    def test_the_guard_gives_the_decimal_deduction_on_this_host(self) -> None:
        """5,800 x 1.025 is 5,945 in decimals; with the guard Calc gives 5,945 in both forms; the run records each without.

        The forms are the twin's ``FLOOR(x+g,5)`` and the shipped ``m*ROUNDDOWN((x+g)/m+(mode=1)/2,digits)``.
        """
        floor_bare, floor_guarded, shipped_bare, shipped_guarded = self.host
        print(f'\nOregon guard host check (LibreOffice Calc): FLOOR(5800*1.025,5) = {floor_bare}, with the 1e-9 guard '
              f'{floor_guarded}; shipped 5*ROUNDDOWN((5800*1.025+g)/5,0) = {shipped_bare} with g = 0, '
              f'{shipped_guarded} with g = 1e-9')
        self.assertEqual((floor_guarded, shipped_guarded), (5_945, 5_945))
        self.assertIn(floor_bare, (5_940, 5_945))
        self.assertIn(shipped_bare, (5_940, 5_945))

    def test_a_year_before_the_published_schedule_is_not_priced(self) -> None:
        """2025 is #N/A in every Oregon figure of the workbook and refused by the Python quote."""
        for key in OUTPUTS:
            with self.subTest(key=key):
                self.assertEqual(self.values[self.early, key], '#N/A')
        with self.assertRaises(ValueError):
            case(2025, False, (63, 0), 72_500, 18_000)
