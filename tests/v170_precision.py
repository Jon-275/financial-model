"""Put back the arithmetic of the v1.7.0 engine that the engine no longer has: a test-side oracle.

The v1.7.0 engine read its facts from the calculated cells of a saved workbook, and
LibreOffice Calc saves a calculated number as text with at most 15 significant digits. The
engine now computes every fact at full precision. This module is the only place the saved
rounding still exists. Nothing under ``tools/`` imports it, and a test holds that.

``reapplied()`` changes the running engine, for the length of a ``with`` block, back to the
arithmetic of v1.7.0 (stage S0):

- each calculated ``Inputs`` row, tax-table formula cell, opening cell and yearly cell is
  rounded to the double its saved cell held (``saved_precision``), a yearly cell only on the
  entered inflation rate, because v1.7.0 had saved cells at no other rate;
- a simple-budget year's healthcare cost is the one v1.7.0 read: its saved budget cell
  included the year's Medicare surcharge and the engine subtracted the saved surcharge
  again, so the last bits follow the surcharge tier (``saved_budget_by_tier``, ``settle``).

- a price index is the correctly rounded power of its rate (``exact_power``) and a total is
  Python's ``sum``, which Python 3.12 compensates; the engine now compounds by repeated
  multiplication and adds left to right;
- a market path is priced by the v1.7.0 route (``old_route``): the plan's facts at the
  entered rate, rescaled for the path's inflation by ``price_path`` with the host's power
  function (``v170_price_path``); the engine now prices each path from facts at its own prices.

- the brokerage income rule of v1.7.0 (``h2_undone``): a year taxes the income of the whole
  opening brokerage value, whatever a sale takes; the engine now taxes what a sale leaves
  invested (stage S2).

The engine with the oracle reapplied must equal the frozen v1.7.0 record by hex. That is
what shows each counted movement to be these changes and nothing else.
``h2_undone.undone()`` puts back the brokerage rule alone: the engine of stage S1c.
``old_route()`` puts back the price route alone, and ``one_rule_undone()`` the price route
and the one rule; with the brokerage rule put back too (``precision_moves.ENGINE``) they are
the engines of stages S1b and S1a.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from fractions import Fraction
from functools import lru_cache
from math import isfinite
from typing import Any
from unittest import mock

import h2_undone
import or1_undone
import v170_price_path
from risk_engine import annual, facts, market
from risk_engine.annual import AnnualModel
from risk_engine.facts import Cells, YearFacts
from risk_engine.plan_inputs import PlanInputs
from risk_engine.scenario import Cell

SIGNIFICANT_DIGITS = 15
_CELL_CONTEXT = Context(prec=40)
Tiers = Mapping[int, tuple[tuple[float, float], ...]]


def saved_precision(value: float) -> float:
    """Return the double a v1.7.0 workbook held for a calculated value.

    The saved text is the shortest decimal that reads back as ``value``, rounded half away
    from zero to 15 significant digits. Formatting with ``'%.15g'`` is not the same: it
    rounds the exact binary value, which sits just below or above a decimal tie that the
    shortest text lands on exactly.
    """
    if value == 0 or not isfinite(value):
        return value
    shortest = Decimal(repr(float(value)))
    last_kept = shortest.adjusted() - (SIGNIFICANT_DIGITS - 1)
    return float(shortest.quantize(Decimal(1).scaleb(last_kept), rounding=ROUND_HALF_UP))


def saved_cell(value: float) -> float:
    """Round a value as its saved cell held it, whatever decimal precision the caller has set.

    ``saved_precision`` works in the ambient decimal context, and a caller that prices owned
    accounts may have lowered that context's precision below the 15 digits a cell keeps.
    """
    with localcontext(_CELL_CONTEXT):
        return saved_precision(value)


@lru_cache(maxsize=8192)
def exact_power(base: float, exponent: int) -> float:
    """Return ``base ** exponent`` correctly rounded: the price index of the v1.7.0 facts."""
    return float(Fraction(base) ** exponent)


def _saved(cells: Cells) -> Cells:
    """Round each calculated number as its saved cell held it; whole numbers and text stay."""
    return {place: saved_cell(value) if type(value) is float else value for place, value in cells.items()}


def saved_budget_by_tier(inputs: PlanInputs, year: YearFacts) -> tuple[tuple[float, float], ...] | None:
    """Return a simple-budget year's healthcare cost as v1.7.0 read it, for each surcharge tier.

    Each tier gives the cost and the saved surcharge it was read with. ``None`` means the
    year has no such dependence: it has no surcharge, or its facts are not saved ones on the
    entered inflation rate.
    """
    if facts._number(inputs, 101) != 0 or year.working or not year.legacy_irmaa_count:
        return None
    index = exact_power(1 + facts._number(inputs, 14), year.year - facts.BASE_YEAR)
    budget = facts._budget(inputs, year.household, year.age, year.spouse_age, year.medical_index)
    care = facts._care(inputs, year.age, year.medical_index)
    if saved_cell(index) != year.tax_index or saved_cell(budget + 0 + care) != year.medical:
        return None
    costs = []
    for row in facts.SURCHARGE_ROWS:
        surcharge = ((facts._law(inputs, f'C{row}') + facts._law(inputs, f'D{row}')) * 12 * index
                     * year.legacy_irmaa_count)
        costs.append((saved_cell(budget + surcharge + care) - saved_cell(surcharge), saved_cell(surcharge)))
    return tuple(costs)


def settle(model: AnnualModel, tiers: Tiers) -> None:
    """Give each simple-budget year of a model the healthcare cost v1.7.0 read, on every market path.

    The cost's last bits follow the surcharge tier of the saved plan: the plan on its base
    returns. That tier comes from running the plan here, again until it no longer changes.
    """
    for _ in range(4):
        state, periods = model._opening_state(), []
        for position, (period, rates) in enumerate(zip(model.periods, model.baseline_returns), 1):
            if position == model.sepp_start:
                state.sepp_balance = state.traditional
            costs = tiers.get(period.sheet.year)
            if costs is not None:
                cost = costs[model._legacy_tier(state, period)][0]
                period = replace(period, medical=cost, qualified_medical=cost)
            periods.append(period)
            model._advance(state, period, rates, 0, False)
        if tuple(periods) == model.periods:
            return
        model.periods = tuple(periods)
    raise ValueError('The saved healthcare budget did not settle on one surcharge tier a year.')


def tiers_of(inputs: PlanInputs, years: Sequence[YearFacts]) -> dict[int, tuple[tuple[float, float], ...]]:
    """Return, by calendar year, the tiered costs of each year whose cost followed its surcharge tier."""
    return {year.year: costs for year in years if (costs := saved_budget_by_tier(inputs, year)) is not None}


@contextmanager
def old_route() -> Iterator[None]:
    """Run the engine with the v1.7.0 price route put back: stage S1b, for the length of the block.

    The v1.7.0 Oregon amounts of the stages before OR1 are put back too (``or1_undone.undone``).
    """
    with mock.patch.object(market, 'priced_model', v170_price_path.priced_model), or1_undone.undone():
        forget_priced_plans()
        try:
            yield
        finally:
            forget_priced_plans()


@contextmanager
def one_rule_undone() -> Iterator[None]:
    """Run the engine with the old route, the exact power and Python's ``sum`` put back: stage S1a."""
    with old_route(), mock.patch.object(facts, 'compound', exact_power), mock.patch.object(facts, '_total', sum):
        forget_priced_plans()
        try:
            yield
        finally:
            forget_priced_plans()


@contextmanager
def reapplied() -> Iterator[None]:
    """Run the engine with the saved rounding of v1.7.0 put back, for the length of the block."""
    input_rows, law_cells = facts.input_rows, facts.law_cells
    opening_cells, year_cells, calendar, set_up = facts._opening_cells, facts._year_cells, facts._calendar, AnnualModel._set_up
    entered_rate = [True]

    def saved_input_rows(inputs: PlanInputs) -> dict[int, float]:
        """Round each calculated ``Inputs`` row; the count of plan rows is a whole number and stays."""
        return {row: saved_cell(value) if type(value) is float else value for row, value in input_rows(inputs).items()}

    def saved_law_cells(inputs: PlanInputs) -> dict[str, Cell]:
        """Round the 44 formula cells; a table's first rate step is its literal and is not a formula's result."""
        cells = law_cells(inputs)
        for start, length in facts.BRACKET_TABLES:
            for row in range(start + 1, start + length):
                cells[f'D{row}'] = saved_cell(facts._real(cells[f'D{row}'], f'Tax_Tables!D{row}'))
        for row in facts.SURCHARGE_ROWS:
            cells[f'E{row}'] = saved_cell(facts._real(cells[f'E{row}'], f'Tax_Tables!E{row}'))
        return cells

    def watched_calendar(inputs: PlanInputs, inflation: Sequence[float] | None, end_age: int | None) -> Any:
        """Note whether the calendar is on the entered inflation rate: only then had v1.7.0 a saved cell."""
        entered_rate[0] = inflation is None or all(rate == facts._number(inputs, 14) for rate in inflation)
        return calendar(inputs, inflation, end_age)

    def saved_opening_cells(inputs: PlanInputs, first: Any) -> Cells:
        """Round the opening row."""
        return _saved(opening_cells(inputs, first))

    def saved_year_cells(inputs: PlanInputs, row: Any) -> Cells:
        """Round one year's cells when the calendar being built is on the entered rate."""
        cells: Cells = year_cells(inputs, row)
        return _saved(cells) if entered_rate[0] else cells

    def saved_set_up(model: AnnualModel, scenario: Any, inputs: PlanInputs, plan: Any, confirmed_payroll: Any) -> None:
        """Set the model up, then give its simple-budget years the cost v1.7.0 read."""
        set_up(model, scenario, inputs, plan, confirmed_payroll)
        tiers = tiers_of(inputs, plan.years)
        if tiers and scenario.brokerage_ownership is None:
            settle(model, tiers)

    changes: tuple[tuple[Any, str, Callable[..., Any]], ...] = (
        (facts, 'input_rows', saved_input_rows), (annual, 'input_rows', saved_input_rows),
        (facts, 'law_cells', saved_law_cells), (annual, 'law_cells', saved_law_cells),
        (facts, '_calendar', watched_calendar), (facts, '_opening_cells', saved_opening_cells),
        (facts, '_year_cells', saved_year_cells), (AnnualModel, '_set_up', saved_set_up),
    )
    with ExitStack() as stack:
        stack.enter_context(h2_undone.undone())
        stack.enter_context(one_rule_undone())
        for owner, name, replacement in changes:
            stack.enter_context(mock.patch.object(owner, name, replacement))
        stack.callback(forget_priced_plans)
        forget_priced_plans()
        yield


def forget_priced_plans() -> None:
    """Drop the plans ``market`` and the old route keep for reuse, so none built under one arithmetic is run under another."""
    market._last_priced.clear()
    v170_price_path.forget()
