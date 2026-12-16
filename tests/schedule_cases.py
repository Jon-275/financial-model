"""Give each recorded year's funding question: the tax rules, income and cash facts the engine asked.

The 43 households of the frozen record are run once and the arguments of each call to the
funding solver are kept, as ``python_baseline.run`` keeps its results. Nothing here is an
expectation: the frozen record holds those. All data is fictional.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, replace
from functools import cache
from math import ulp
from typing import Any
from unittest.mock import patch

import python_baseline
import python_baseline_model
from risk_engine import allocation, annual, quote_local
from risk_engine.allocation import AllocationFacts, plain_draws
from risk_engine.funding import FundingInputs, FundingResult, solve_funding
from risk_engine.quote import QuoteFacts, quote_facts
from risk_engine.quote_local import LocalQuote
from risk_engine.schedule import Local, Trace, max2, min2, sub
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


def _variant(name: str, source: Year, income: TaxInputs, cash: FundingInputs) -> Year:
    """Return a fictional year made from a recorded one, solved by the engine as it stands."""
    return Year(name, source.year, source.tax, income, cash, False, solve_funding(source.tax, income, cash))


@cache
def constructed() -> tuple[Year, ...]:
    """Return fictional years that reach rules no recorded year does. They carry no recorded expectation.

    Each changes a few facts of a recorded Texas year: brokerage sold at a loss with a loss
    carried in, a small Marketplace premium that caps the credit, benefits with little other
    income, and a year with nothing to draw.
    """
    credit = next(year for year in years('x-tx-single-aca') if year.result.premium_credit > 0)
    plain = years('texas-example')[-1]
    low = replace(credit.income, ordinary_income=0.0, investment_interest=300.0, qualified_dividends=200.0)
    return (
        _variant('c-loss-sale', credit, replace(low, opening_federal_loss=9000.0),
                 replace(credit.cash, basis_ratio=1.6, taxable_available=40000.0, opening_brokerage_basis=64000.0)),
        _variant('c-loss-carried-into-gains', credit,
                 replace(credit.income, ordinary_income=40000.0, investment_interest=300.0, qualified_dividends=200.0,
                         opening_federal_loss=5000.0),
                 replace(credit.cash, basis_ratio=0.2, taxable_available=60000.0, opening_brokerage_basis=12000.0)),
        _variant('c-small-premium', credit, credit.income, replace(credit.cash, aca_actual=300.0)),
        _variant('c-low-income-credit', credit, low, replace(credit.cash, traditional_available=90000.0,
                                                             opening_traditional=90000.0)),
        _variant('c-benefits-only', plain, replace(plain.income, ordinary_income=0.0, social_security=30000.0),
                 replace(plain.cash, taxable_available=20000.0, traditional_available=150000.0, roth_available=5000.0,
                         mandatory=0.0, opening_traditional=150000.0, basis_ratio=0.5)),
        _variant('c-nothing-to-draw', plain, plain.income,
                 replace(plain.cash, taxable_available=0.0, traditional_available=0.0, roth_available=0.0,
                         mandatory=0.0, opening_traditional=0.0)),
    )


def all_years() -> Iterator[Year]:
    """Yield every recorded year of every household."""
    for name in names():
        yield from years(name)


def year_facts(name: str) -> Iterator[QuoteFacts]:
    """Yield the quote facts of each year of one household."""
    for year in years(name):
        yield year.facts


def passes(facts: QuoteFacts) -> tuple[bool, ...]:
    """Return the conversion passes a year can take: without, and with when a conversion can apply."""
    return (False, True) if facts.conversion else (False,)


def tolerance(facts: QuoteFacts) -> float:
    """Return the check tolerance for a traced value: a billionth, or eight last places of the year's scale.

    The scale is the largest of capacity, cash income and required spending. This is a
    tolerance for comparing two ways of computing one number; no rule pays by it.
    """
    cash = facts.cash
    scale = max(facts.allocation.capacity, abs(float(cash.cash_income)), abs(float(cash.required_spending)))
    return max(1e-9, 8.0 * ulp(scale))



def _valued(value: float, local: Local) -> Local:
    """Return a local value with its slopes kept and its value replaced."""
    return value, local[1], local[2]


def _stand_in_local_draws(tr: Trace, a: AllocationFacts, d: Local, convert: bool) -> tuple[Local, Local, Local, Local]:
    """Give the account draws as local values while the allocation unit's own function is a shell.

    The shapes are the released split's, written with the larger and smaller of two values,
    and the values are ``plain_draws`` itself. The rule names are the allocation unit's.
    """
    def const(value: float) -> Local:
        """Return a local value that does not move."""
        return (float(value), 0.0, 0.0)

    zero = const(0.0)
    plain = plain_draws(a, d[0], convert)
    brokerage = min2(tr, 'Brokerage draw', const(a.taxable),
                     max2(tr, 'Brokerage draw', zero, sub(d, const(a.broker_low))))
    early = min2(tr, 'Traditional draw', max2(tr, 'Traditional draw', d, const(a.mandatory)), const(a.broker_low))
    traditional = min2(tr, 'Traditional draw', const(a.traditional),
                       max2(tr, 'Traditional draw', early, sub(d, const(a.taxable))))
    roth = min2(tr, 'Roth draw', const(a.roth), max2(tr, 'Roth draw', zero, sub(d, const(a.traditional_high))))
    conversion = zero
    if convert:
        left = max2(tr, 'Conversion balance cap', zero, sub(const(a.opening_traditional), traditional))
        conversion = min2(tr, 'Conversion request cap', left, const(a.requested_conversion))
        if a.order == 2:
            unused = max2(tr, 'Conversion headroom cap', zero,
                          sub(const(a.headroom), sub(traditional, const(a.mandatory))))
            conversion = min2(tr, 'Conversion headroom cap', conversion, unused)
    return (_valued(plain[0], brokerage), _valued(plain[1], traditional), _valued(plain[2], roth),
            _valued(plain[3], conversion))


def allocation_is_a_shell() -> bool:
    """Say whether the allocation unit's local draws are still the interface shell."""
    facts = AllocationFacts(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1, 0.0, 0.0, 0.0, 0.0)
    try:
        allocation.local_draws(Trace(), facts, (0.0, 1.0, 0.0), False)
    except NotImplementedError:
        return True
    return False


class Tracing:
    """Run local quotes with every trace kept, and with the stand-in draws while they are needed.

    ``names`` collects each rule name any trace noted, whether or not it was the nearest.
    ``waiting`` counts, by state quote, the years whose state schedules are still a shell.
    """

    def __init__(self) -> None:
        """Start with nothing seen."""
        self.names: Counter[str] = Counter()
        self.waiting: Counter[str] = Counter()
        self.stand_in = allocation_is_a_shell()
        self._kept: list[Trace] = []
        self._patches = ExitStack()

    def __enter__(self) -> Tracing:
        """Keep each trace the local quote makes; use the stand-in draws if the real ones are a shell."""
        def kept(side: int = 1) -> Trace:
            """Make a trace and remember it."""
            trace = Trace(side=side)
            self._kept.append(trace)
            return trace

        self._patches.enter_context(patch.object(quote_local, 'Trace', kept))
        if self.stand_in:
            self._patches.enter_context(patch.object(quote_local, 'local_draws', _stand_in_local_draws))
        return self

    def __exit__(self, *unused: object) -> None:
        """Put the local quote's own names back."""
        self._patches.close()

    def local(self, year: Year, facts: QuoteFacts, pos: float, convert: bool, side: int = 1) -> LocalQuote | None:
        """Return the local quote, or ``None`` (counted) while the year's state schedules are a shell."""
        try:
            found = quote_local.local_quote(facts, pos, convert, side)
        except NotImplementedError:
            self.waiting[type(year.tax.state).__name__] += 1
            self._kept.clear()
            return None
        for trace in self._kept:
            for change in trace.changes:
                self.names[change.rule] += 1
        self._kept.clear()
        return found
