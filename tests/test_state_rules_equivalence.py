"""The generic state rules reproduce today's Kansas, Oregon, Missouri, California, Florida and Texas quotes.

One LibreOffice recalculation holds the shared table and, for every case, today's state
formulas next to the generic ones read from that state's table column. Each case's year
amounts fill their own column, one amount per row, as on the funding sheets.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import kansas_state_quote
from risk_engine import kansas_shared_quote, oregon_shared_quote as oregon_twin
from risk_engine.missouri_tax import _PRIVATE_PENSION_COMBINED_LIMIT, _PRIVATE_PENSION_SINGLE_LIMIT
from risk_engine.oregon_indexed_forecast import _SINGLE_LOWER, _SINGLE_MIDDLE
import missouri_state_quote
import oregon_shared_quote
import published_tax
import state_rules
import state_tax_table as table
from state_quote_baseline import tax_cells
from tax_policy import CA_CREDIT_MFJ_THRESHOLD, CA_CREDIT_SINGLE_THRESHOLD, StateQuoteInputs, state_quote_v1
import test_risk_kansas_state_quote_calc as kansas_cases
import test_risk_missouri_state_quote_calc as missouri_cases
import test_risk_oregon_shared_quote_calc as oregon_cases
import test_risk_state_quote_dispatch_calc as dispatch_cases
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
INFLATION = 0.025  # Missouri's cases index by 2.5% a year; the other states' rules do not read it.
INPUTS = ('F', 'B', 'C', 'D', 'H', 'AK', 'AI', 'AN', 'AO', 'AQ', 'PremiumCredit', 'AL', 'W', 'AA', 'O', 'AC',
          'AF', 'I', 'BT', 'J', 'K', 'FedCapitalIncome', 'AD', 'AE', 'OpeningCaLoss', 'Owner')
STEPS = ('StateDeduction', 'FederalTaxSubtraction', 'TaxBeforeCredit')
TODAY = ('CaAgi', 'AS', 'AT', 'CaCapitalIncome', 'ClosingCaLoss', 'CaExemptionCredit', *STEPS)
GENERIC = ('CaAgi', 'AS', 'AT', 'Share', *STEPS)
# Taxable income and tax written as one formula each, with every step inline, as before the split.
INLINE = ('AS', 'AT')
# California's credit per exemption and phase-out start as its own quote indexes them.
LEGACY = ('CaUnit', 'CaStart')
COLUMNS = {key: get_column_letter(n) for n, key in
           enumerate((*INPUTS, *TODAY, *(f'Generic{key}' for key in GENERIC), *(f'Inline{key}' for key in INLINE),
                      *LEGACY), 1)}
BLOCK = len(COLUMNS) + 1  # Case row r keeps its year amounts in column BLOCK + r, from row 2.
# Generic AGI is compared where it is generic; California and Missouri keep their own AGI helpers.
COMPARED = {'CA': ('AS', 'AT', *STEPS), 'MO': ('AS', 'AT'), 'KS': ('CaAgi', 'AS', 'AT'), 'OR': ('CaAgi', 'AS', 'AT'),
            'FL': ('CaAgi', 'AS', 'AT'), 'TX': ('CaAgi', 'AS', 'AT')}
ALLOWED_LITERALS = {0.0, 1.0, 2.0, 100.0}


def _kansas() -> list[tuple[str, dict[str, object]]]:
    """Kansas cases, plus a year before the published schedule."""
    rows = [{'F': 'MFJ' if facts.joint else 'Single', 'B': facts.year, 'C': facts.primary_age, 'D': facts.spouse_age,
             'AK': facts.federal_agi, 'AI': facts.taxable_social_security} for facts in kansas_cases.CASES]
    rows.append({'F': 'Single', 'B': 2025, 'C': 63, 'AK': 72_500, 'AI': 18_000})
    return [('KS', row | {'H': (1 + INFLATION) ** (row['B'] - 2026)}) for row in rows]


def _oregon() -> list[tuple[str, dict[str, object]]]:
    """Oregon cases, plus a year before the published schedule."""
    rows = [{'F': 'MFJ' if facts.joint else 'Single'} | {key: getattr(facts, field)
                                                        for key, field in oregon_cases.KEYS.items()}
            for facts in oregon_cases.CASES]
    rows.append({'F': 'Single', 'B': 2025, 'C': 63, 'H': 1, 'AK': 72_500, 'AI': 18_000, 'AN': 4_100})
    return [('OR', row) for row in rows]


def _missouri() -> list[tuple[str, dict[str, object]]]:
    """Missouri cases; their inflation is the workbook's."""
    rows = []
    for facts in missouri_cases.CASES:
        assert facts['inflation'] == INFLATION
        rows.append({'F': 'MFJ' if facts['joint'] else 'Single'} | {
            key: facts[field] for key, field in missouri_cases.KEYS.items() if key != 'Inflation'})
    return [('MO', row) for row in rows]


def _dispatched() -> list[tuple[str, dict[str, object]]]:
    """California, Florida and Texas cases of the dispatch test, plus California credit and baseline years."""
    extra = (('CA', 'Single', 70, 0, 2030, 40_000, 2_000, 0, 42_000),     # credit, no phase-out
             ('CA', 'MFJ', 66, 67, 2028, 280_000, 10_000, 0, 545_000),  # credit phased out in steps
             ('CA', 'MFJ', 66, 67, 2025, 90_000, 4_000, 1_000, 95_000),  # before 2026: the 2025 baseline
             ('CA', 'Single', 64, 0, 2060, 30_000, 0, -12_000, 15_000))  # capital loss carry
    rows = []
    for state, filing, primary, spouse, year, ordinary, dividends, gain, agi in (*dispatch_cases.CASES, *extra):
        if state in ('CA', 'FL', 'TX'):
            rows.append((state, {'F': filing, 'C': primary, 'D': spouse, 'B': year, 'H': 1.03 ** (year - 2026),
                                 'AD': ordinary, 'AF': dividends, 'AE': gain, 'AK': agi, 'OpeningCaLoss': 5_000}))
    return rows


CASES = (*_kansas(), *_oregon(), *_missouri(), *_dispatched())


def _today(state: str, p: state_rules.Resolve, single: str) -> dict[str, str]:
    """Return today's formulas for the state."""
    if state == 'KS':
        return kansas_state_quote.quote_fields(p, single)
    if state == 'OR':
        return oregon_shared_quote.quote_fields(p, single)
    if state == 'MO':
        return missouri_state_quote.quote_fields(p, single, account_owner=p('Owner'))
    if state == 'CA':
        return state_quote_v1(StateQuoteInputs(lambda key: p(key)[1:-1]))
    return {'CaAgi': '0', 'AS': '0', 'AT': '0'}


def _amounts(row: int) -> state_rules.YearAmounts:
    """Return where case row ``row`` keeps its year amounts."""
    return state_rules.YearAmounts(get_column_letter(BLOCK + row), 2)


def _generic(state: str, p: state_rules.Resolve, single: str, y: state_rules.YearAmounts) -> dict[str, str]:
    """Return the generic formulas, read from the state's own table column and the case's year amounts."""
    col = state_rules.column(table.STATE_COLUMNS[state])
    agi = {'CA': state_rules.california_agi(p),
           'MO': missouri_state_quote.state_agi(p, single, p('Owner'))}.get(state)
    return {'CaAgi': agi or state_rules.state_agi(p, y), 'AS': state_rules.taxable_income(p, y),
            'AT': state_rules.income_tax(p, col, y),
            'Share': missouri_state_quote.owner_share(p, single, p('Owner')),
            'StateDeduction': state_rules.state_deduction(p, col, y),
            'FederalTaxSubtraction': state_rules.federal_tax_step(p, col, y),
            'TaxBeforeCredit': state_rules.tax_before_credit(p, col, y, p('Share'))}


def _inline(state: str, p: state_rules.Resolve, single: str, y: state_rules.YearAmounts) -> dict[str, str]:
    """Return taxable income and tax with each step's formula written in place of its cell."""
    def inline(key: str) -> str:
        """Resolve a step key to its own formula, and any other key to its cell."""
        return f'({steps[key]})' if key in STEPS else p(key)

    steps = _generic(state, p, single, y)
    generic = _generic(state, inline, single, y)
    return {key: generic[key] for key in INLINE}


def _legacy(p: state_rules.Resolve, single: str) -> dict[str, str]:
    """Return California's credit per exemption and phase-out start, indexed as its own quote does."""
    old = f'IF({single},{CA_CREDIT_SINGLE_THRESHOLD},{CA_CREDIT_MFJ_THRESHOLD})'
    growth = f'ROUND({old}*{published_tax.CALIFORNIA_CREDIT_THRESHOLD_GROWTH_2026},0)'
    return {'CaUnit': f'ROUND({published_tax.indexed("Tax_Tables!$B$179", "Tax_Tables!$B$244", p("B"), p("H"), 2026)},0)',
            'CaStart': f'ROUND({published_tax.indexed(old, growth, p("B"), p("H"), 2026)},0)'}


def quote_cells() -> dict[str, object]:
    """Write every case's inputs, today's formulas and the generic formulas."""
    cells: dict[str, object] = {}
    for row, (state, values) in enumerate(CASES, 2):
        cells.update({f'{COLUMNS[key]}{row}': values.get(key, 1 if key == 'Owner' else 0) for key in INPUTS})

        def today(key: str) -> str:
            """Resolve a key to this row's input or today's output."""
            return f'({COLUMNS[key]}{row})'

        def generic(key: str) -> str:
            """Resolve a key to this row's generic output where there is one."""
            return f'({COLUMNS["Generic" + key]}{row})' if key in GENERIC else today(key)

        for key, formula in _today(state, today, f'{today("F")}="Single"').items():
            cells[f'{COLUMNS[key]}{row}'] = '=' + formula
        single, y = f'{generic("F")}="Single"', _amounts(row)
        for key, formula in _generic(state, generic, single, y).items():
            cells[f'{COLUMNS["Generic" + key]}{row}'] = '=' + formula
        for key, formula in _inline(state, generic, single, y).items():
            cells[f'{COLUMNS["Inline" + key]}{row}'] = '=' + formula
        for key, formula in _legacy(today, single).items():
            cells[f'{COLUMNS[key]}{row}'] = '=' + formula
        col = state_rules.column(table.STATE_COLUMNS[state])
        for name, formula in state_rules.year_amounts(generic, single, col, y).items():
            cells[f'{y.column}{y.row(name)}'] = '=' + formula
    return cells


def table_cells() -> dict[str, object]:
    """Return Tax_Tables: the saved workbook's values with published amounts on, then the shared table."""
    cells = tax_cells()

    def put(sheet: str, address: str, value: object, style: str) -> None:
        """Keep one table cell."""
        del sheet, style
        cells[address] = value

    table.configure(put)
    return cells


@skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the state rules')
class StateRulesEquivalenceTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Recalculate every case once."""
        plan = {'order': ['Inputs', table.SHEET, SHEET],
                'cells': {'Inputs': {'B14': INFLATION, 'B97': 1, 'B136': 'CA'}, table.SHEET: table_cells(),
                          SHEET: quote_cells()}}
        with TemporaryDirectory(prefix='state-rules-') as folder:
            directory = Path(folder)
            source, output = directory / 'rules.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 180)
            with Workbook(saved) as book:
                sheet = book[SHEET]
                cls.values = {(row, key): sheet[f'{COLUMNS[key]}{row}'].value
                              for row in range(2, len(CASES) + 2) for key in COLUMNS if key not in INPUTS}
                cls.amounts = {(row, name): sheet[f'{_amounts(row).column}{_amounts(row).row(name)}'].value
                               for row in range(2, len(CASES) + 2) for name in state_rules.AMOUNTS}

    def test_generic_rules_match_todays_formulas(self) -> None:
        """Every compared figure agrees to a millionth of a dollar, and an unpriced year is #N/A in both."""
        largest: dict[str, float] = {}
        for row, (state, _) in enumerate(CASES, 2):
            for key in COMPARED[state]:
                today, generic = self.values[row, key], self.values[row, f'Generic{key}']
                with self.subTest(row=row, state=state, key=key):
                    if isinstance(today, str):
                        self.assertEqual(generic, today)
                        continue
                    self.assertIsInstance(generic, float | int)
                    self.assertAlmostEqual(generic, today, delta=1e-6)
                    largest[state] = max(largest.get(state, 0.0), abs(generic - today))
        self.assertEqual(set(largest), set(COMPARED))

    def test_step_columns_keep_every_bit(self) -> None:
        """Taxable income and tax read from the step columns equal the formulas with every step inline."""
        for row, (state, _) in enumerate(CASES, 2):
            for key in INLINE:
                stepped, inline = self.values[row, f'Generic{key}'], self.values[row, f'Inline{key}']
                with self.subTest(row=row, state=state, key=key):
                    if isinstance(inline, str):
                        self.assertEqual(stepped, inline)
                    else:
                        self.assertEqual(float(stepped).hex(), float(inline).hex())

    def test_step_columns_add_up(self) -> None:
        """Each state's steps price its return: taxable income and tax follow from them, and FL and TX are 0."""
        seen: set[str] = set()
        for row, (state, _) in enumerate(CASES, 2):
            agi, deduction, subtraction, taxable, before, tax = (self.values[row, f'Generic{key}'] for key in (
                'CaAgi', 'StateDeduction', 'FederalTaxSubtraction', 'AS', 'TaxBeforeCredit', 'AT'))
            if isinstance(taxable, str):
                continue
            with self.subTest(row=row, state=state):
                expected = max(0.0, agi - (deduction + subtraction)) if state not in ('FL', 'TX') else 0
                self.assertAlmostEqual(taxable, expected, delta=1e-6)
                self.assertLessEqual(tax, before)
                if state in ('FL', 'TX'):
                    self.assertEqual((deduction, subtraction, before), (0, 0, 0))
                elif before > 0:
                    seen.add(state)
        self.assertEqual(seen, {'CA', 'KS', 'OR', 'MO'})

    def test_year_amounts_match_the_twins(self) -> None:
        """Each priced year's amounts equal the Python twins (KS, OR, MO) and California's own indexing."""
        y, seen = state_rules, set()
        for row, (state, values) in enumerate(CASES, 2):
            amount = {name: self.amounts[row, name] for name in state_rules.AMOUNTS}
            if isinstance(amount[y.PRICED], str):
                self.assertEqual(amount[y.PRICED], '#N/A')
                continue
            joint, index, filers = values['F'] == 'MFJ', values.get('H', 0), 2 if values['F'] == 'MFJ' else 1
            expected: dict[str, float] = {y.PRICED: 0 if state in ('FL', 'TX') else 1}
            if state == 'KS':
                quote = kansas_shared_quote.price(kansas_shared_quote.KansasYearFacts(
                    year=values['B'], joint=joint, primary_age=values['C'], spouse_age=values.get('D', 0),
                    federal_agi=values['AK'], taxable_social_security=values['AI']))
                expected |= {y.DEDUCTION: quote.standard_deduction, y.EXEMPTION: quote.personal_exemption}
            elif state == 'OR':
                aged = int(values['C'] >= oregon_twin.AGE) + int(joint and values.get('D', 0) >= oregon_twin.AGE)
                scale = max(1.0, index * oregon_twin.BRACKET_FACTOR)
                standard = oregon_twin.JOINT_DEDUCTION if joint else oregon_twin.SINGLE_DEDUCTION
                addition = oregon_twin.JOINT_AGE_ADDITION if joint else oregon_twin.SINGLE_AGE_ADDITION
                expected |= {y.DEDUCTION: oregon_twin._floor(standard * index, 5) + addition * aged,
                             y.UNIT: math.floor(oregon_twin.EXEMPTION_CREDIT * index + .5),
                             y.CLIFF: oregon_twin.EXEMPTION_LIMIT * filers,
                             f'{y.FLOOR} 2': oregon_twin._floor(_SINGLE_LOWER * scale, 50),
                             f'{y.FLOOR} 3': oregon_twin._floor(_SINGLE_MIDDLE * scale, 50)}
                expected |= {f'{y.TIER_FLOOR} {n}': limit * filers for n, limit in enumerate(oregon_twin.CAP_TIERS, 2)}
                expected |= {f'{y.CAP} {n}': oregon_twin._floor(step * oregon_twin.CAP_FACTOR * index, 50)
                             for n, step in enumerate(oregon_twin.CAP_STEPS, 1)}
            elif state == 'MO':
                expected |= {y.FACTOR: index / (1 + INFLATION), y.DEDUCTION: values.get('AL', 0),
                             y.PENSION_LIMIT: _PRIVATE_PENSION_COMBINED_LIMIT if joint else _PRIVATE_PENSION_SINGLE_LIMIT}
            elif state == 'CA':
                expected |= {y.DEDUCTION: self.values[row, 'StateDeduction'], y.UNIT: self.values[row, 'CaUnit'],
                             y.START: self.values[row, 'CaStart']}
            for name, value in expected.items():
                with self.subTest(row=row, state=state, name=name):
                    self.assertAlmostEqual(amount[name], value, delta=1e-6)
            seen.add(state)
        self.assertEqual(seen, set(COMPARED))

    def test_cases_price_real_tax(self) -> None:
        """Each taxing state has cases with tax, so the comparison is not of zeros."""
        for state in ('CA', 'KS', 'OR', 'MO'):
            with self.subTest(state=state):
                taxes = [self.values[row, 'AT'] for row, (code, _) in enumerate(CASES, 2) if code == state]
                self.assertGreaterEqual(sum(isinstance(tax, float | int) and tax > 100 for tax in taxes), 3)


class StateRulesLiteralTests(TestCase):
    def test_formulas_hold_no_state_amounts(self) -> None:
        """Every generic formula holds only 0, 1, 2, 100 and years besides references."""
        p, single, col = (lambda key: f'({key})'), '(F)="Single"', state_rules.column()
        y = state_rules.YearAmounts('CD', 2)
        formulas = {'state_agi': state_rules.state_agi(p, y),
                    'taxable_income': state_rules.taxable_income(p, y),
                    'income_tax': state_rules.income_tax(p, col, y),
                    'state_deduction': state_rules.state_deduction(p, col, y),
                    'federal_tax_step': state_rules.federal_tax_step(p, col, y),
                    'tax_before_credit': state_rules.tax_before_credit(p, col, y, p('Share')),
                    'california_agi': state_rules.california_agi(p),
                    **state_rules.year_amounts(p, single, col, y)}
        reference = re.compile(r"([A-Za-z_]+!)?\$[A-Z]{1,3}\$\d+(:\$[A-Z]{1,3}\$\d+)?")
        number = re.compile(r'(?<![A-Za-z_$\d.])\d+(\.\d+)?([Ee][+-]?\d+)?')
        for name, formula in formulas.items():
            for match in number.finditer(reference.sub('', formula)):
                value = float(match[0])
                with self.subTest(name=name, literal=match[0]):
                    self.assertTrue(value in ALLOWED_LITERALS or (value.is_integer() and 2000 <= value <= 2200))

    def test_structural_rules_hold_in_every_column(self) -> None:
        """Brackets start at 0, and only a state on the Single chart rounds its chart base tax."""
        rows = {row.name: row for row in table.rows()}
        for state in table.STATES:
            with self.subTest(state=state):
                first = rows['Bracket floor 1'].value(state)
                self.assertIn(first, (0, '=$E$160'))
                if rows['Chart base tax rounded to the nearest dollar'].value(state):
                    self.assertEqual(rows['Joint bracket multiplier'].value(state), 1)
        self.assertEqual(published_tax.CALIFORNIA[160][0], 0)

    def test_selected_column_is_column_h(self) -> None:
        """The default column is the selected state's column H."""
        self.assertEqual(state_rules.column()('Surtax rate'),
                         f'{table.SHEET}!$H${table.row_numbers()["Surtax rate"]}')
