"""Compare the engine's pooled brokerage year with the independent reference, exactly.

``tests/reference/brokerage.py`` prices one year of the account in exact fractions from the
design's equations. This helper gives it the binary inputs the engine used in a year, each
double as the exact fraction it is, and measures how far each engine amount is from the
exact answer. The distance is counted in units in the last place of the year's largest
operand, never in cents.

The bounds, ``BOUNDS`` units for each amount, and why they hold. The engine reaches each amount in a few
rounded steps. A rounded step is off by at most 2**-53 of its own result, and that is less
than one unit in the last place of any operand at least as large as the result. No step's
result is larger than the year's largest operand (an input or a closing amount), so an
amount reached in k steps is within k units:

- interest and dividends: yield x value, value - sale, the share kept, and the product: 4;
- gain: the basis ratio, one minus it, and the product with the sale: 3;
- basis sold: the basis ratio and the product with the sale: 2;
- closing value: value - sale, the sum with the deposit, 1 + return, and the product: 4;
- closing basis: the basis sold (2), the difference (1), the sum of the two incomes, the sum
  with the deposit and the final sum (3): 6. The incomes' own four steps count for less
  than one more step, because the incomes are a small part of the value;
- taxed gain and loss used: the gain (3) and the subtraction of the carried loss: 4;
- loss carried: the gain (3), its subtraction from the carried loss and that of the loss used: 5.

So no amount can be more than six units from the exact one; ``BOUND`` is the largest of the
bounds. The largest distance found for each amount is printed when the test runs.

What is compared and what is not:
- each year opens from the last: its value, basis and carried loss are the year before's
  closing value, closing basis and carried loss, by hex (``chain_breaks``);
- compared: basis sold, gain, interest, dividends, closing value, closing basis, taxed gain,
  loss used and, when the federal offset is not limited by taxable income, the loss carried;
- the engine limits the loss it uses by taxable income, which the reference leaves out by
  its own text. Those years are counted, and there the engine's carried loss must be the
  reference's plus the loss it could not use;
- the reference's ``retained`` and ``basis_dropped`` have no engine field. They enter
  through the closing value and through a closing basis of zero.

The reference is loaded by its file path under a private name, as
``test_audit_record_figures`` loads its siblings, so no reference module is importable by
name from the engine's tests. All data is fictional.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cache
from math import ulp
from pathlib import Path
from types import ModuleType
from typing import Any

import python_baseline
import python_baseline_model
from risk_engine import annual
from risk_engine.annual import AnnualModel, YearResult
from risk_engine import ledger as fields
from risk_engine.funding import FundingInputs, FundingResult
from risk_engine.quote import pooled_closing, pooled_sale
from risk_engine.tax import TaxInputs, YearTax

REFERENCE = Path(__file__).resolve().parent / 'reference' / 'brokerage.py'
BOUNDS = {'basis_sold': 2, 'realized_gain': 3, 'interest': 4, 'dividends': 4, 'closing_value': 4, 'closing_basis': 6,
          'taxed_gain': 4, 'loss_used': 4, 'loss_carried': 5}
BOUND = max(BOUNDS.values())
COMPARED = tuple(BOUNDS)


@cache
def reference() -> ModuleType:
    """Load the brokerage reference by path under a private name."""
    spec = importlib.util.spec_from_file_location('brokerage_reference_for_engine_check', REFERENCE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class EngineYear:
    """One year of the pooled account as the engine ran it: its binary inputs and its amounts."""

    household: str
    year: int
    inputs: Mapping[str, float]
    amounts: Mapping[str, float]
    loss_unused: Fraction


def _engine_losses(capital_income: float, closing_loss: float, agi: float, deduction: float) -> tuple[float, float, float, Fraction]:
    """Return taxed gain, loss allowed by the limit, loss carried, and the allowed loss that income could not absorb.

    The engine's tax result holds the year's capital income (a gain, or a loss of at most
    the limit) and the loss it carries forward. The federal rule the reference leaves out:
    a loss is used only against income above the deduction, so the unused part is carried
    as well. That part is worked out here, exactly, from the result's income and deduction.
    """
    claim = Fraction(max(0.0, -capital_income))
    absorbed = min(claim, max(Fraction(0), Fraction(agi) - Fraction(deduction) + claim))
    return max(0.0, capital_income), float(claim), closing_loss, claim - absorbed


@dataclass(frozen=True)
class Asked:
    """One plan year as the engine ran it: the audited row, the funding question and its answer."""

    row: YearResult
    working: bool
    rates: tuple[float, ...]
    tax: YearTax
    income: TaxInputs
    cash: FundingInputs
    result: FundingResult


@cache
def plan(name: str) -> tuple[AnnualModel, tuple[Asked, ...]]:
    """Run one recorded household's base plan and return its model and every year as the engine ran it."""
    asked: list[tuple[YearTax, TaxInputs, FundingInputs, FundingResult]] = []
    original: Callable[..., FundingResult] = annual.solve_funding

    def solve(year_tax: YearTax, income: TaxInputs, cash: FundingInputs, **options: Any) -> FundingResult:
        """Call the engine's funding solver and keep what it was asked and what it returned."""
        result = original(year_tax, income, cash, **options)
        asked.append((year_tax, income, cash, result))
        return result

    model = python_baseline_model.model(python_baseline.read(name))
    annual.solve_funding = solve
    try:
        ran = model.run(model.baseline_returns, audit=True)
    finally:
        annual.solve_funding = original
    return model, tuple(Asked(row, period.working, tuple(rates), *question) for row, period, rates, question in zip(
        ran.years, model.periods, model.baseline_returns, asked, strict=True))


@cache
def engine_years(name: str) -> tuple[EngineYear, ...]:
    """Return each year of one recorded household's brokerage account: its binary inputs and the engine's amounts."""
    model, years = plan(name)
    found = []
    for year in years:
        row, rates, year_tax, income, cash, result = year.row, year.rates, year.tax, year.income, year.cash, year.result
        offset = 0 if year.working else 1
        projection = row.audit['Projection']
        basis = cash.opening_brokerage_basis
        assert basis is not None
        inputs = {'value': cash.taxable_available, 'basis': basis, 'sale': result.taxable_draw,
                  'interest_yield': model.inputs[65 + offset], 'dividend_yield': model.inputs[63 + offset],
                  'total_return': rates[0], 'deposit': projection[fields.PROJECTION_TAXABLE_SAVINGS_DEPOSITED.column], 'loss_carry': income.opening_federal_loss,
                  'loss_limit': year_tax.loss_limit}
        taxed, used, carried, unused = _engine_losses(
            result.tax.federal_capital_income, result.tax.federal_loss, result.tax.agi, year_tax.federal_deduction)
        amounts = {'basis_sold': projection[fields.PROJECTION_TAXABLE_BASIS_REMOVED.column],
                   'realized_gain': projection[fields.PROJECTION_REALIZED_GAIN_OR_LOSS.column],
                   'interest': projection[fields.PROJECTION_TAXABLE_ACCOUNT_INTEREST.column],
                   'dividends': projection[fields.PROJECTION_QUALIFIED_DIVIDENDS.column],
                   'closing_value': projection[fields.PROJECTION_TAXABLE_BALANCE.column],
                   'closing_basis': projection[fields.PROJECTION_TAXABLE_COST_BASIS.column],
                   'taxed_gain': taxed, 'loss_used': used, 'loss_carried': carried}
        found.append(EngineYear(name, row.year, {key: float(value) for key, value in inputs.items()},
                                {key: float(value) for key, value in amounts.items()}, unused))
    return tuple(found)


def example_year(inputs: Mapping[str, float], year_tax: YearTax) -> EngineYear:
    """Price one set of inputs with the engine's own brokerage functions and its federal loss rule.

    The sale and the closing are ``quote.pooled_sale`` and ``quote.pooled_closing``, called as
    the annual step calls them. The loss figures come from ``year_tax.evaluate`` with the
    example's loss limit and with other income large enough that it does not limit the loss.
    """
    value, basis = inputs['value'], inputs['basis']
    ratio = basis / value if value > 0 else 0
    sold = pooled_sale(value, basis, ratio, inputs['sale'], value * inputs['interest_yield'], value * inputs['dividend_yield'])
    closing_value, closing_basis, _ = pooled_closing(
        sold.retained, basis, sold.basis_sold, inputs['deposit'], sold.interest, sold.dividends, inputs['total_return'])
    tax = replace(year_tax, loss_limit=inputs['loss_limit']).evaluate(
        TaxInputs(ordinary_income=1_000_000.0, opening_federal_loss=inputs['loss_carry']), 0.0, 0.0, sold.realized_gain)
    taxed, used, carried, unused = _engine_losses(
        tax.federal_capital_income, tax.federal_loss, tax.agi, year_tax.federal_deduction)
    amounts = {'basis_sold': sold.basis_sold, 'realized_gain': sold.realized_gain, 'interest': sold.interest,
               'dividends': sold.dividends, 'closing_value': closing_value, 'closing_basis': closing_basis,
               'taxed_gain': taxed, 'loss_used': used, 'loss_carried': carried}
    return EngineYear('example', 0, dict(inputs), {key: float(amount) for key, amount in amounts.items()}, unused)


# Each year's opening that must be the year before's closing, exactly: input name, closing amount.
CHAIN = (('value', 'closing_value'), ('basis', 'closing_basis'), ('loss_carry', 'loss_carried'))


def chain_breaks(years: tuple[EngineYear, ...]) -> list[str]:
    """Name each year whose opening value, basis or carried loss is not the year before's closing, by hex.

    The reference prices one year from the engine's own inputs, so it cannot see a year that
    opens from anything but the last year's close; this check carries the years together.
    """
    return [f'{later.household} {later.year} {opening}: {later.inputs[opening].hex()} opens, '
            f'{earlier.amounts[closing].hex()} closed {earlier.year}'
            for earlier, later in zip(years, years[1:]) for opening, closing in CHAIN
            if later.inputs[opening].hex() != earlier.amounts[closing].hex()]


def exact_result(year: EngineYear) -> Any:
    """Price the year's binary inputs with the reference, each double as the exact fraction it is."""
    return reference().year(**{name: Fraction(value) for name, value in year.inputs.items()})


def unit(year: EngineYear) -> float:
    """Return one unit in the last place of the year's largest operand: an input or a closing amount."""
    largest = max(abs(year.inputs[name]) for name in ('value', 'basis', 'sale', 'deposit', 'loss_carry'))
    return ulp(max(largest, abs(year.amounts['closing_value']), abs(year.amounts['closing_basis'])))


def outside(year: EngineYear) -> list[str]:
    """Name each amount of a year that is further from the exact one than its bound allows."""
    return [f'{name}: {float(distance):.3f} units, {BOUNDS[name]} allowed'
            for name, distance in distances(year).items() if distance > BOUNDS[name]]


def distances(year: EngineYear) -> dict[str, Fraction]:
    """Return how far each engine amount is from the exact one, in units in the last place of the largest operand.

    Where taxable income limited the loss the engine used, its carried loss is compared
    with the reference's plus the unused part.
    """
    exact, one = exact_result(year), Fraction(unit(year))
    found = {}
    for name in COMPARED:
        expected = getattr(exact, name)
        if name == 'loss_carried':
            expected += year.loss_unused
        found[name] = abs(Fraction(year.amounts[name]) - expected) / one
    return found
