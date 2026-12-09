"""Recalculate the shared Missouri quote in LibreOffice and compare it with the Python rules."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import missouri_state_quote
from risk_engine.missouri_shared_quote import MissouriYearFacts, price
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
# Workbook key -> MissouriYearFacts field. Filing (F) and the year index stay separate.
KEYS = {
    'B': 'year', 'C': 'primary_age', 'D': 'spouse_age', 'H': 'tax_index', 'Inflation': 'inflation',
    'AK': 'federal_agi', 'FedCapitalIncome': 'federal_capital_income', 'AI': 'taxable_social_security',
    'I': 'wages', 'BT': 'primary_wages', 'J': 'deferrals', 'K': 'hsa', 'Owner': 'account_owner',
    'W': 'traditional_draw', 'AA': 'conversion', 'O': 'other_income', 'AC': 'interest', 'AF': 'dividends',
    'AN': 'federal_income_tax', 'PremiumCredit': 'premium_credit', 'AL': 'standard_deduction',
}
FEDERAL_PARTS = ('AO', 'AQ')
OUTPUTS = ('CaAgi', 'AS', 'AT')
COLUMNS = {key: get_column_letter(i) for i, key in enumerate(('F', *KEYS, *FEDERAL_PARTS, *OUTPUTS), 1)}


def case(year: int, joint: bool, ages: tuple[int, int], agi_parts: dict[str, float], **extra: float) -> dict[str, object]:
    """Build one household year whose federal AGI is the sum of its parts."""
    inflation = 0.025
    values: dict[str, object] = {
        'year': year, 'joint': joint, 'primary_age': ages[0], 'spouse_age': ages[1] if joint else 0,
        'tax_index': (1 + inflation) ** (year - 2026), 'inflation': inflation,
        'wages': 0.0, 'primary_wages': 0.0, 'deferrals': 0.0, 'hsa': 0.0, 'account_owner': 1,
        'traditional_draw': 0.0, 'conversion': 0.0, 'other_income': 0.0, 'interest': 0.0, 'dividends': 0.0,
        'taxable_social_security': 0.0, 'federal_capital_income': 0.0, 'premium_credit': 0.0,
        'federal_income_tax': 0.0, 'standard_deduction': 32_200.0 if joint else 16_100.0,
    }
    values.update(agi_parts)
    values.update(extra)
    values['federal_agi'] = (values['wages'] - values['deferrals'] - values['hsa'] + values['traditional_draw']
                             + values['conversion'] + values['other_income'] + values['interest']
                             + values['dividends'] + values['taxable_social_security']
                             + values['federal_capital_income'])
    return values


CASES = (
    case(2027, False, (63, 0), {'traditional_draw': 40_000, 'taxable_social_security': 18_000, 'interest': 2_500},
         federal_income_tax=4_100),
    case(2027, True, (66, 64), {'traditional_draw': 90_000, 'conversion': 30_000, 'taxable_social_security': 40_000,
                                'dividends': 6_000, 'federal_capital_income': 25_000}, federal_income_tax=21_000),
    case(2031, True, (60, 58), {'wages': 180_000, 'primary_wages': 120_000, 'deferrals': 23_000, 'hsa': 8_000,
                                'interest': 3_000, 'federal_capital_income': -3_000}, federal_income_tax=19_500),
    case(2040, True, (75, 73), {'traditional_draw': 60_000, 'taxable_social_security': 45_000,
                                'federal_capital_income': 12_000}, account_owner=2, federal_income_tax=9_800,
         premium_credit=0),
    case(2045, False, (61, 0), {'traditional_draw': 22_000, 'other_income': 5_000}, federal_income_tax=1_200,
         premium_credit=2_000),
    case(2060, True, (95, 93), {'traditional_draw': 400_000, 'taxable_social_security': 80_000,
                                'dividends': 30_000, 'federal_capital_income': 150_000}, federal_income_tax=120_000),
    case(2033, True, (70, 0), {'traditional_draw': 0.0}, federal_income_tax=0),
)


def quote_cells() -> dict[str, object]:
    """Write each case's facts and the authored Missouri quote formulas."""
    cells: dict[str, object] = {}
    for row, facts in enumerate(CASES, 2):
        def ref(key: str) -> str:
            """Resolve a candidate or projection key to this row."""
            return f'({COLUMNS[key]}{row})'

        cells[f'{COLUMNS["F"]}{row}'] = 'MFJ' if facts['joint'] else 'Single'
        for key, field in KEYS.items():
            cells[f'{COLUMNS[key]}{row}'] = facts[field]
        # The workbook reads federal tax as ordinary + gain + AMT; put it all in the ordinary part.
        for key in FEDERAL_PARTS:
            cells[f'{COLUMNS[key]}{row}'] = 0
        formulas = missouri_state_quote.quote_fields(
            ref, f'{ref("F")}="Single"', inflation=ref('Inflation'), account_owner=ref('Owner'))
        for key in OUTPUTS:
            cells[f'{COLUMNS[key]}{row}'] = '=' + formulas[key]
    return cells


def python_quote(facts: dict[str, object]) -> dict[str, float]:
    """Price the case with the Python rules."""
    names = {field.name for field in fields(MissouriYearFacts)}
    quote = price(MissouriYearFacts(**{key: value for key, value in facts.items() if key in names}))
    agi = sum(quote.owner_adjusted_gross_income)
    return {'CaAgi': agi, 'AS': sum(quote.owner_taxable_income), 'AT': quote.total_tax}


class MissouriStateQuoteCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the Missouri quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once."""
        plan = {'order': [SHEET], 'cells': {SHEET: quote_cells()}}
        with TemporaryDirectory(prefix='missouri-state-quote-') as folder:
            directory = Path(folder)
            source, output = directory / 'quote.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as book:
                sheet = book[SHEET]
                cls.values = {(row, key): sheet[f'{COLUMNS[key]}{row}'].value
                              for row in range(2, len(CASES) + 2) for key in OUTPUTS}

    def test_workbook_matches_the_python_rules(self) -> None:
        """Missouri AGI, taxable income and tax agree with the Python quote to a millionth of a dollar."""
        for row, facts in enumerate(CASES, 2):
            expected = python_quote(facts)
            for key in OUTPUTS:
                with self.subTest(row=row, key=key):
                    self.assertAlmostEqual(self.values[row, key], expected[key], delta=1e-6)

    def test_retirees_with_income_owe_missouri_tax(self) -> None:
        """A Missouri plan never prices zero by omission: the large retiree case owes tax."""
        self.assertGreater(self.values[7, 'AT'], 10_000)

    def test_a_year_before_the_chart_is_an_error(self) -> None:
        """Funding rows start in 2027; an earlier year is not priced on a guessed chart."""
        with self.assertRaises(ValueError):
            MissouriYearFacts(**{key: value for key, value in CASES[0].items()
                                  if key in {field.name for field in fields(MissouriYearFacts)}} | {'year': 2026})
