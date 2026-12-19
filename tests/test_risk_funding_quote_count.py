"""Hold the cent selection to pricing each quote when asked, with no memory of earlier ones.

``select_funding_cent`` used to remember the quote of each cent for one selection. A quote
is a pure function of its draw, so the memory changed no result and is gone. Invariants:

1. A selection is the same whether or not its quotes are remembered: the draw, the lower
   bound and the funded flag.
2. The number of quotes a selection asks for is pinned, beside the number it asked for with
   the memory (the distinct draws), so a change in search cost is seen.
3. No recorded year of the 52 households selects through this function: since P-5 each is
   solved by the funding walk, and with the v1.7.0 arithmetic put back (which puts back the
   stage S3 search, ``funding_s3``) each uses the workbook's grid search. That count is
   pinned at zero and named. A plan is solved once a
   year. With the v1.7.0 arithmetic put back the count is higher, because that arithmetic
   runs a simple-budget plan again to find each year's Medicare surcharge tier.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import python_baseline as baseline
import python_baseline_model
import v170_precision
import funding_s3
from funding_s3 import select_funding_cent
from test_risk_quote_pure import certified_cases
from risk_engine import funding
from risk_engine import workbook_cent_requests
from risk_engine.funding_domain import CashQuote, Money
from risk_engine.workbook_cent_requests import FundingCutoff

Quote = Callable[[Money], CashQuote]
# Name: quote, balance, structural draws, income cutoffs; then the selection, the quotes asked for
# now and the quotes asked for with the memory.
CASES: dict[str, tuple[Quote, float, tuple[float, ...], tuple[FundingCutoff, ...], tuple[float, float, bool], int, int]] = {
    'funded inside a smooth interval': (
        lambda draw: CashQuote(draw - 300, draw ** 2 / 2000, 0, float(draw), float(draw)),
        2000, (), (), (367.55, 367.54, True), 81, 39),
    'funded well into a large balance': (
        lambda draw: CashQuote(draw - 300000, draw * .4, 0, float(draw), float(draw)),
        1000000, (), (), (500000, 499999.99, True), 105, 51),
    'tax steps at three structural draws': (
        lambda draw: CashQuote(draw - 5000, .1 * draw + (400 if draw >= 2000 else 0) + (900 if draw >= 6000 else 0),
                               0, float(draw), float(draw)),
        20000, (2000, 6000, 12000), (), (7000.0, 6999.99, True), 1171, 552),
    'credit lost above an income cutoff': (
        lambda draw: CashQuote(draw - 4000, .2 * draw, 1500 if draw <= 3000 else 0, float(draw), float(draw)),
        9000, (), (FundingCutoff(3000, 3000, 'marketplace_magi', inclusive=False),), (5000.0, 4999.99, True), 157, 81),
    'never funded': (
        lambda draw: CashQuote(draw - 50000, .3 * draw, 0, float(draw), float(draw)),
        10000, (2500,), (), (10000, 0.0, False), 149, 73),
}


def counted(quote: Quote) -> tuple[Quote, list[Money]]:
    """Return a quote that remembers every draw it was asked to price."""
    asked: list[Money] = []

    def priced(draw: Money) -> CashQuote:
        """Record the draw and price it."""
        asked.append(draw)
        return quote(draw)

    return priced, asked


class QuoteCountTests(TestCase):
    """The selection and its cost on constructed quotes."""

    def test_a_selection_does_not_depend_on_remembering_quotes(self) -> None:
        """Each case selects the same cent with remembered quotes, and asks for the pinned number of quotes."""
        total = [0, 0]
        for name, (quote, balance, structural, cutoffs, expected, now, before) in CASES.items():
            with self.subTest(case=name):
                priced, asked = counted(quote)
                selected = select_funding_cent(priced, balance, structural, cutoffs)
                remembered, distinct = counted(quote)
                self.assertEqual(select_funding_cent(cache(remembered), balance, structural, cutoffs), selected)
                self.assertEqual(selected, expected)
                self.assertEqual((len(asked), len(distinct), len(set(asked))), (now, before, before))
                total[0] += len(asked)
                total[1] += len(distinct)
        self.assertEqual(total, [1663, 796])
        print(f'\nfunding quotes: {len(CASES)} constructed selections ask for {total[0]} quotes; '
              f'with the memory they asked for {total[1]}')

    def test_no_recorded_year_selects_through_the_cent_search(self) -> None:
        """All 2,169 funding solves, one a recorded year, use the walk; under v1.7.0 the grid search: 0 cent selections."""
        calls: list[int] = []
        solves = [0]
        original, solve = workbook_cent_requests.select_funding_cent, funding_s3._FundingSearch.solve

        def selecting(*arguments: Any, **options: Any) -> tuple[Money, Money, bool]:
            """Count a selection and make it."""
            calls.append(1)
            return original(*arguments, **options)

        def solving(search: funding_s3._FundingSearch, exact: bool) -> funding.FundingResult:
            """Count a funding solve and make it."""
            solves[0] += 1
            return solve(search, exact)

        walked = [0]
        counted = funding.solve_funding_counted

        def walking(*arguments: Any, **options: Any) -> Any:
            """Count a solve by the walk and make it."""
            walked[0] += 1
            return counted(*arguments, **options)

        def run_all() -> int:
            """Build and run every household's plan and return the funding solves so far, by either search."""
            for household in baseline.households():
                model = python_baseline_model.model(baseline.read(household.name))
                model.run(model.baseline_returns)
            return solves[0] + walked[0]

        years = sum(len(baseline.read(household.name)['ledger']['years']) for household in baseline.households())
        with patch.object(workbook_cent_requests, 'select_funding_cent', selecting), \
                patch.object(funding_s3._FundingSearch, 'solve', solving), \
                patch.object(funding, 'solve_funding_counted', walking):
            plain = run_all()
            self.assertEqual(walked[0], plain)
            with v170_precision.reapplied():
                as_v170 = run_all() - plain
            self.assertEqual(walked[0], plain)
        self.assertEqual((plain, years, as_v170, len(calls)), (2169, 2169, 4431, 0))
        recorded = len(calls)
        # The two counters do count where the search runs: under the workbook's own request rule each plan
        # year is one solve by the search, and a constructed certified year is one cent selection a pass.
        with patch.object(workbook_cent_requests, 'select_funding_cent', selecting), \
                patch.object(funding_s3._FundingSearch, 'solve', solving):
            before = solves[0]
            model = python_baseline_model.model(baseline.read('ca-joint'))
            workbook_cent_requests.run(model, model.baseline_returns)
            self.assertEqual(solves[0] - before, len(model.periods))
            funding_s3.solve_funding(*certified_cases()[0])
        self.assertGreater(len(calls), recorded)
        print(f'\nfunding quotes: {plain} funding solves in 52 households, one a recorded year ({as_v170} with the '
              f'v1.7.0 arithmetic, which runs simple-budget plans again), {recorded} through the cent selection '
              f'(each uses the grid search), so 0 quotes there before and after')
