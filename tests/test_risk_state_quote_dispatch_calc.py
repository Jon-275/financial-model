"""Recalculate the dispatched state quote in LibreOffice: inactive states never reach a result.

Each case is priced three ways: through the dispatch with Kansas worksheet facts, through
the shared state tax table selected by the row's own index, and as the plain California quote.
The table pricing reads its year amounts from the case's own column and its owner share
from its own cell, as the funding sheets do.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl.utils import get_column_letter

from author_model import author
import missouri_state_quote
import state_rules
from state_quote_baseline import tax_cells
from state_quote_slots import SLOTS, jurisdiction_index
import state_tax_table
from tax_policy import KansasWorksheetInputs, StateQuoteBuild, StateQuoteInputs, state_quote_v1, year_amounts
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
# Candidate inputs: filing, ages, year, index, ordinary before SS, HSA, dividends,
# realized gain, federal AGI and taxable Social Security, opening CA loss.
INPUTS = {'F': 'B', 'C': 'C', 'D': 'D', 'B': 'E', 'H': 'F', 'AD': 'G', 'K': 'H', 'AF': 'I',
          'AE': 'J', 'AK': 'K', 'AI': 'L', 'OpeningCaLoss': 'M'}
# Each pricing gets one column per slot: dispatched from N, the plain quote, then the table quote.
DISPATCHED, REFERENCE, TABLE = (
    {key: get_column_letter(start + offset) for offset, key in enumerate(SLOTS.values())}
    for start in (14, 14 + len(SLOTS) + 1, 14 + 2 * len(SLOTS) + 2))
INDEX = get_column_letter(14 + 3 * len(SLOTS) + 2)
SHARE = get_column_letter(14 + 3 * len(SLOTS) + 3)
BLOCK = 14 + 3 * len(SLOTS) + 3  # Case row r keeps its year amounts in column BLOCK + r, from row 2.
STEPS = ('StateDeduction', 'FederalTaxSubtraction', 'TaxBeforeCredit')
CASES = (
    # Jurisdiction, filing, primary age, spouse age, year, ordinary, dividends, gain, AGI.
    ('CA', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
    ('CA', 'MFJ', 67, 64, 2031, 420_000, 25_000, -9_000, 436_000),
    ('CA', 'MFJ', 70, 70, 2045, 1_300_000, 40_000, 200_000, 1_540_000),
    ('FL', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
    ('TX', 'MFJ', 67, 64, 2031, 420_000, 25_000, -9_000, 436_000),
    ('MO', 'MFJ', 67, 64, 2031, 420_000, 25_000, -9_000, 436_000),
    ('OR', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
    ('ca', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
    ('', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
    ('NY', 'Single', 62, 0, 2027, 140_000, 6_000, 30_000, 176_000),
)

# Constants live in their own column, past the year-amount block (the last generated output),
# so no output overwrites them. The owner-share column SHARE is BLOCK itself.
CONSTANTS = get_column_letter(BLOCK + len(CASES) + 2)
BROKEN = f'${CONSTANTS}$1'
ZERO = f'{CONSTANTS}2'


def broken_kansas(row: int) -> KansasWorksheetInputs:
    """Kansas facts that are all errors, so any evaluation of them would surface."""
    return KansasWorksheetInputs(
        jurisdiction=f'A{row}', policy_version=BROKEN, full_year_residence=BROKEN,
        standard_deduction=BROKEN, matching_capital_basis=BROKEN, supported_items=BROKEN,
        exempt_retirement=BROKEN, us_obligation_interest=BROKEN, non_kansas_municipal_interest=BROKEN,
        kpers_contributions=BROKEN, planning_year=2027, with_state_columns=True,
    )


def quote_cells() -> dict[str, object]:
    """Author each case twice: through the dispatch and as the plain California quote."""
    cells: dict[str, object] = {f'{CONSTANTS}1': '=1/0', ZERO: 0}
    for row, (state, filing, primary, spouse, year, ordinary, dividends, gain, agi) in enumerate(CASES, 2):
        values = {'F': filing, 'C': primary, 'D': spouse, 'B': year, 'H': 1.03 ** (year - 2026),
                  'AD': ordinary, 'K': 0, 'AF': dividends, 'AE': gain, 'AK': agi, 'AI': 0, 'OpeningCaLoss': 5_000}
        cells[f'A{row}'] = state
        cells.update({f'{INPUTS[key]}{row}': value for key, value in values.items()})

        def resolve(outputs: dict[str, str]) -> object:
            """Resolve inputs to this row and outputs to the chosen columns."""
            def ref(key: str) -> str:
                """One candidate's cell for the key; Missouri's other household amounts are zero."""
                if key not in outputs and key not in INPUTS:
                    return f'${CONSTANTS}$2'
                return f'{outputs.get(key) or INPUTS[key]}{row}'
            return ref

        dispatched = state_quote_v1(StateQuoteInputs(resolve(DISPATCHED), StateQuoteBuild(
            True, kansas=broken_kansas(row), index=jurisdiction_index(f'A{row}'))))
        reference = state_quote_v1(StateQuoteInputs(resolve(REFERENCE)))
        cells[f'{INDEX}{row}'] = '=' + jurisdiction_index(f'A{row}')
        amounts = state_rules.YearAmounts(get_column_letter(BLOCK + row), 2)
        build, ref = StateQuoteBuild(True, index=f'${INDEX}${row}', amounts=amounts), resolve(TABLE | {'StateOwnerShare': SHARE})
        table = state_quote_v1(StateQuoteInputs(ref, build))
        cells[f'{SHARE}{row}'] = '=' + missouri_state_quote.owner_share(lambda key: f'({ref(key)})', f'({ref("F")})="Single"')
        for name, formula in year_amounts(ref, build, amounts).items():
            cells[f'{amounts.column}{amounts.row(name)}'] = '=' + formula
        for key in SLOTS.values():
            cells[f'{DISPATCHED[key]}{row}'] = '=' + dispatched[key]
            cells[f'{REFERENCE[key]}{row}'] = '=' + reference[key]
            cells[f'{TABLE[key]}{row}'] = '=' + table[key]
    return cells


def table_cells() -> dict[str, object]:
    """Return Tax_Tables: the saved workbook's values, then the shared state tax table."""
    cells = tax_cells()

    def put(sheet: str, address: str, value: object, style: str) -> None:
        """Keep one table cell."""
        del sheet, style
        cells[address] = value

    state_tax_table.configure(put)
    return cells


class StateQuoteDispatchCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the dispatched quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once."""
        plan = {'order': ['Inputs', 'Tax_Tables', SHEET],
                'cells': {'Inputs': {'B14': 0.03, 'B97': 1, 'B136': 'CA'}, 'Tax_Tables': table_cells(),
                          SHEET: quote_cells()}}
        with TemporaryDirectory(prefix='state-quote-dispatch-') as folder:
            directory = Path(folder)
            source, output = directory / 'quote.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as book:
                sheet = book[SHEET]
                cls.values = {(row, key): (sheet[f'{DISPATCHED[key]}{row}'].value, sheet[f'{REFERENCE[key]}{row}'].value)
                              for row in range(2, len(CASES) + 2) for key in SLOTS.values()}
                cls.table = {(row, key): sheet[f'{TABLE[key]}{row}'].value
                             for row in range(2, len(CASES) + 2) for key in SLOTS.values()}
                cls.zero = sheet[ZERO].value

    def test_the_zero_input_stays_zero(self) -> None:
        """Missing inputs read a literal zero: no generated output column covers the constants."""
        outputs = {*DISPATCHED.values(), *REFERENCE.values(), *TABLE.values(), INDEX, *INPUTS.values(), 'A',
                   SHARE, *(get_column_letter(BLOCK + row) for row in range(2, len(CASES) + 2))}
        self.assertNotIn(CONSTANTS, outputs)
        self.assertEqual(self.zero, 0)

    def cases(self, *states: str) -> list[int]:
        """Rows of the named jurisdictions."""
        return [row for row, case in enumerate(CASES, 2) if case[0] in states]

    def test_california_is_bit_equal_with_kansas_facts_broken(self) -> None:
        """Erroring Kansas inputs never reach a California quote, and the amounts match exactly."""
        for row in self.cases('CA'):
            for key in SLOTS.values():
                dispatched, reference = self.values[row, key]
                with self.subTest(row=row, key=key):
                    self.assertIsInstance(reference, float | int)
                    self.assertEqual(float(dispatched).hex(), float(reference).hex())
        self.assertGreater(self.values[self.cases('CA')[0], 'AT'][0], 0)

    def test_states_without_income_tax_are_declared_zeros(self) -> None:
        """FL and TX owe nothing."""
        for row in self.cases('FL', 'TX'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.values[row, key][0], 0)

    def test_missouri_and_oregon_price_their_own_tax(self) -> None:
        """A Missouri or Oregon row prices its own income tax; only its unused slots, the steps among them, are zeros."""
        for row in self.cases('MO', 'OR'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    value = self.values[row, key][0]
                    if key in ('AT', 'AS', 'CaAgi'):
                        self.assertGreater(value, 0)
                    else:
                        self.assertEqual(value, 0)

    def test_unknown_or_blank_jurisdictions_are_errors(self) -> None:
        """A lower-case, blank or unlisted state gives #N/A, never a zero tax."""
        for row in self.cases('ca', '', 'NY'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.values[row, key][0], '#N/A')

    def test_the_table_quote_prices_california_as_today(self) -> None:
        """Read from California's table column, every California slot matches the plain quote."""
        for row in self.cases('CA'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertAlmostEqual(self.table[row, key], self.values[row, key][1], delta=1e-6)

    def test_the_table_quote_gives_florida_and_texas_zeros(self) -> None:
        """FL and TX owe nothing: their table column levies no income tax."""
        for row in self.cases('FL', 'TX'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.table[row, key], 0)

    def test_the_table_quote_prices_missouri_and_oregon(self) -> None:
        """A Missouri or Oregon row prices its AGI, taxable income and tax; the carry slots are zeros."""
        for row in self.cases('MO', 'OR'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    value = self.table[row, key]
                    if key in ('AT', 'AS', 'CaAgi', 'TaxBeforeCredit'):
                        self.assertGreater(value, 0)
                    elif key not in ('CaExemptionCredit', *STEPS):
                        self.assertEqual(value, 0)

    def test_taxable_income_and_tax_follow_the_step_columns(self) -> None:
        """In every priced row and pricing, taxable income and tax follow from their steps."""
        pricings = {'table': lambda row, key: self.table[row, key],
                    'plain': lambda row, key: self.values[row, key][1]}
        rows = self.cases('CA', 'FL', 'TX', 'MO', 'OR')
        for name, value in pricings.items():
            for row in rows if name == 'table' else self.cases('CA'):
                agi, deduction, subtraction, taxable, before, credit, tax = (value(row, key) for key in (
                    'CaAgi', 'StateDeduction', 'FederalTaxSubtraction', 'AS', 'TaxBeforeCredit', 'CaExemptionCredit', 'AT'))
                with self.subTest(pricing=name, row=row):
                    self.assertAlmostEqual(taxable, max(0.0, agi - (deduction + subtraction)), delta=1e-6)
                    self.assertAlmostEqual(tax, max(0.0, before - credit), delta=1e-6)
        self.assertGreater(self.table[self.cases('CA')[0], 'StateDeduction'], 0)

    def test_the_table_quote_refuses_unknown_jurisdictions(self) -> None:
        """A lower-case, blank or unlisted state gives #N/A in every table-read slot."""
        for row in self.cases('ca', '', 'NY'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.table[row, key], '#N/A')
