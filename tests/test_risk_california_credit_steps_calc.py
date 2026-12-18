"""Recalculate the California exemption credit in LibreOffice and compare it with Python at every step edge."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from author_model import author
import state_plain
from risk_engine.state_quote import CaliforniaQuote, StateQuoteRequest
from risk_engine.tax import TaxTables
from state_policy import CALIFORNIA_POLICY
from state_quote_baseline import tax_cells
from tax_policy import StateQuoteInputs, state_quote_v1
from shared_state_baseline import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


SHEET = 'Credit'
INPUTS = {'F': 'A', 'C': 'B', 'D': 'C', 'B': 'D', 'H': 'E', 'AK': 'F'}
RESULT = 'G'
# Filing, primary age, spouse age, year, inflation.
YEARS = (
    ('Single', 62, 0, 2027, .03),
    ('MFJ', 67, 66, 2027, .03),
    ('MFJ', 70, 60, 2040, .025),
    ('Single', 80, 0, 2060, .04),
)
REQUEST = StateQuoteRequest(
    ordinary_before_ss=0.0, hsa_contribution=0.0, qualified_dividends=0.0, realized_gain=0.0, loss_limit=3_000.0,
    federal_agi=0.0, federal_taxable_social_security=0.0, federal_income_tax=0.0, sdi=0.0, opening_state_loss=0.0,
    traditional_draw=0.0, conversion=0.0,
)


def quote(filing: str, primary: int, spouse: int, year: int, inflation: float) -> CaliforniaQuote:
    """The Python quote for one year, from the tracked tables."""
    index = (1 + inflation) ** (year - 2026)
    state = TaxTables.from_cells(tax_cells(), state_policy=CALIFORNIA_POLICY).for_year(
        year, inflation, index, filing, primary, spouse).state
    assert isinstance(state, CaliforniaQuote)
    return state


def edges(state: CaliforniaQuote) -> tuple[float, ...]:
    """AGIs on both sides of the threshold, the first steps, the last step and beyond."""
    threshold, step = state.credit_threshold, state.credit_step
    last = threshold + step * (state.credit // 6)
    return (threshold - 1, threshold, threshold + .49, threshold + .5, threshold + 1, threshold + step,
            threshold + step + .5, threshold + 7 * step + 3, last, last + .5, last + 1, last + 50_000)


def cases() -> list[tuple[tuple[str, int, int, int, float], float]]:
    """Every year paired with each of its edges."""
    return [(year, agi) for year in YEARS for agi in edges(quote(*year))]


class CaliforniaCreditStepCalcTests(TestCase):
    @classmethod
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to recalculate the credit')
    def setUpClass(cls) -> None:
        """Author the workbook credit for every case and recalculate once."""
        cells: dict[str, object] = {}
        for row, ((filing, primary, spouse, year, inflation), agi) in enumerate(cases(), 2):
            values = {'F': 'Single' if filing == 'Single' else 'Joint', 'C': primary, 'D': spouse, 'B': year,
                      'H': (1 + inflation) ** (year - 2026), 'AK': agi}
            cells.update({f'{INPUTS[key]}{row}': value for key, value in values.items()})

            def ref(key: str, row: int = row) -> str:
                return f'{INPUTS[key]}{row}' if key in INPUTS else '$Z$1'

            cells[f'{RESULT}{row}'] = '=' + state_quote_v1(StateQuoteInputs(ref))['CaExemptionCredit']
        cells['Z1'] = 0
        plan = {'order': ['Inputs', 'Tax_Tables', SHEET],
                'cells': {'Inputs': {'B14': .03}, 'Tax_Tables': tax_cells(), SHEET: cells}}
        with TemporaryDirectory(prefix='california-credit-') as folder:
            directory = Path(folder)
            source, output = directory / 'credit.xlsx', directory / 'saved'
            output.mkdir()
            author(plan, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as book:
                cls.values = [book[SHEET][f'{RESULT}{row}'].value for row in range(2, len(cases()) + 2)]

    def test_workbook_and_python_credit_agree_at_every_edge(self) -> None:
        """The same whole-dollar credit on both sides of every step, in every year."""
        for (year, agi), value in zip(cases(), self.values, strict=True):
            with self.subTest(year=year, agi=agi):
                expected = state_plain.price(quote(*year), replace(REQUEST, federal_agi=agi), detail=False).exemption_credit
                self.assertEqual(value, expected)

    def test_the_credit_falls_by_six_per_exemption_at_each_step(self) -> None:
        """Half a dollar over the threshold already takes a full step; the credit ends at zero."""
        for year in YEARS:
            state = quote(*year)
            n = state.credit_count
            price = [state_plain.price(state, replace(REQUEST, federal_agi=agi), detail=False).exemption_credit
                     for agi in edges(state)]
            with self.subTest(year=year):
                self.assertEqual(price[:4], [n * state.credit] * 3 + [n * (state.credit - 6)])
                self.assertEqual(price[-2:], [0.0, 0.0])
                self.assertEqual(sorted(price, reverse=True), price)
