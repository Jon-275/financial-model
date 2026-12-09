"""Recalculate the dispatched state quote in LibreOffice: inactive states never reach a result."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from author_model import author
from state_quote_baseline import tax_cells
from state_quote_slots import SLOTS, jurisdiction_index
from tax_policy import KansasWorksheetInputs, StateQuoteBuild, StateQuoteInputs, state_quote_v1
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Quote'
# Candidate inputs: filing, ages, year, index, ordinary before SS, HSA, dividends,
# realized gain, federal AGI and taxable Social Security, opening CA loss.
INPUTS = {'F': 'B', 'C': 'C', 'D': 'D', 'B': 'E', 'H': 'F', 'AD': 'G', 'K': 'H', 'AF': 'I',
          'AE': 'J', 'AK': 'K', 'AI': 'L', 'OpeningCaLoss': 'M'}
DISPATCHED = dict(zip(SLOTS.values(), ('N', 'O', 'P', 'Q', 'R', 'S'), strict=True))
REFERENCE = dict(zip(SLOTS.values(), ('T', 'U', 'V', 'W', 'X', 'Y'), strict=True))
BROKEN = '$Z$1'
ZERO = 'Z2'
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
    cells: dict[str, object] = {'Z1': '=1/0', ZERO: 0}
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
                    return f'${ZERO[0]}${ZERO[1:]}'
                return f'{outputs.get(key) or INPUTS[key]}{row}'
            return ref

        dispatched = state_quote_v1(StateQuoteInputs(resolve(DISPATCHED), StateQuoteBuild(
            True, kansas=broken_kansas(row), index=jurisdiction_index(f'A{row}'))))
        reference = state_quote_v1(StateQuoteInputs(resolve(REFERENCE)))
        for key in SLOTS.values():
            cells[f'{DISPATCHED[key]}{row}'] = '=' + dispatched[key]
            cells[f'{REFERENCE[key]}{row}'] = '=' + reference[key]
    return cells


class StateQuoteDispatchCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the dispatched quote')
    def setUpClass(cls) -> None:
        """Recalculate every case once."""
        plan = {'order': ['Inputs', 'Tax_Tables', SHEET],
                'cells': {'Inputs': {'B14': 0.03, 'B97': 1}, 'Tax_Tables': tax_cells(), SHEET: quote_cells()}}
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

    def test_missouri_prices_its_own_tax(self) -> None:
        """A Missouri row prices its own income tax; only its unused slots are zeros."""
        for row in self.cases('MO'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    value = self.values[row, key][0]
                    if key in ('AT', 'AS', 'CaAgi'):
                        self.assertGreater(value, 0)
                    else:
                        self.assertEqual(value, 0)

    def test_a_state_without_a_quote_in_this_build_is_an_error(self) -> None:
        """Oregon has no quote in this build, so its plan gives #N/A, never a zero tax."""
        for row in self.cases('OR'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.values[row, key][0], '#N/A')

    def test_unknown_or_blank_jurisdictions_are_errors(self) -> None:
        """A lower-case, blank or unlisted state gives #N/A, never a zero tax."""
        for row in self.cases('ca', '', 'NY'):
            for key in SLOTS.values():
                with self.subTest(row=row, key=key):
                    self.assertEqual(self.values[row, key][0], '#N/A')
