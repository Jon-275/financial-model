"""Give each recorded year's funding question: the tax rules, income and cash facts the engine asked.

The 43 households of the frozen record are run once and the arguments of each call to the
funding solver are kept, as ``python_baseline.run`` keeps its results. Nothing here is an
expectation: the frozen record holds those. All data is fictional.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from math import ulp
from typing import Any

import python_baseline
import python_baseline_model
from risk_engine import annual
from risk_engine.funding import FundingInputs, FundingResult
from risk_engine.quote import QuoteFacts, quote_facts
from risk_engine.tax import TaxInputs, YearTax


@dataclass(frozen=True)
class Year:
    """One year's funding question and the result the engine posted for it."""

    household: str
    year: int
    tax: YearTax
    income: TaxInputs
    cash: FundingInputs
    exact: bool
    result: FundingResult

    @property
    def facts(self) -> QuoteFacts:
        """Build the year's quote facts afresh."""
        return quote_facts(self.tax, self.income, self.cash)


def names() -> tuple[str, ...]:
    """Return the 43 recorded households in recording order."""
    return tuple(household.name for household in python_baseline.households())


@cache
def years(name: str) -> tuple[Year, ...]:
    """Run one household's base plan and return each year's funding question, in year order."""
    asked: list[tuple[YearTax, TaxInputs, FundingInputs, bool, FundingResult]] = []
    original: Callable[..., FundingResult] = annual.solve_funding

    def solve(year_tax: YearTax, income: TaxInputs, cash: FundingInputs, **options: Any) -> FundingResult:
        """Call the engine's funding solver and keep what it was asked and what it returned."""
        result = original(year_tax, income, cash, **options)
        asked.append((year_tax, income, cash, bool(options.get('exact', False)), result))
        return result

    model = python_baseline_model.model(python_baseline.read(name))
    annual.solve_funding = solve
    try:
        plan = model.run(model.baseline_returns, audit=True)
    finally:
        annual.solve_funding = original
    if len(asked) != len(plan.years):
        raise ValueError('Expected one funding question for each plan year.')
    return tuple(Year(name, row.year, *question) for row, question in zip(plan.years, asked))


def all_years() -> Iterator[Year]:
    """Yield every recorded year of every household."""
    for name in names():
        yield from years(name)


def year_facts(name: str) -> Iterator[QuoteFacts]:
    """Yield the quote facts of each year of one household."""
    for year in years(name):
        yield year.facts


def tolerance(facts: QuoteFacts) -> float:
    """Return the check tolerance for a traced value: a billionth, or eight last places of the year's scale.

    The scale is the largest of capacity, cash income and required spending. This is a
    tolerance for comparing two ways of computing one number; no rule pays by it.
    """
    cash = facts.cash
    scale = max(facts.allocation.capacity, abs(float(cash.cash_income)), abs(float(cash.required_spending)))
    return max(1e-9, 8.0 * ulp(scale))
