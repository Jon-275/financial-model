"""H3-1: the cent oracle, fed the inventory's jumps, answers every recorded year without the released grid search.

Invariants checked here:

K1. The oracle's search (``reference/cent_oracle.first_paying_cent``) equals the engine's
    ``funding_domain.select_funding_cent`` by hex, given the same quotes and cutoffs, on the
    certified constructed years of ``test_risk_quote_pure`` and ``test_risk_cent_selector_sweep``.
    The oracle runs with every ``risk_engine`` module replaced in the module cache by a stub that
    refuses every read, and under a profile hook that records every function of the engine's
    search module that runs (only ``CashQuote`` and ``FundingCutoff.is_higher``, which price and
    classify a draw, may); its globals hold nothing of the engine. So it cannot answer through
    the engine: a planted oracle that reaches ``select_funding_cent`` through the module cache
    (by ``risk_engine.funding_domain`` or ``risk_engine.funding``) or through the globals of the
    quote it is handed is caught.
K2. On the years the engine already searches by cents (all constructed: no recorded year is
    certified), the oracle fed the inventory's jumps gives the engine's answer: the same
    request by hex and the same status for every funded year, and the same status for every unfunded one.
K3. No path of the oracle reaches ``LegacyGrid``, the engine's grid search or its
    ``funding_requirements``: they are made to raise, and the oracle answers all 2,169
    recorded years and the state-quote variants. The count by state quote is printed.
K4. On every recorded year whose discretionary capacity is at most $5,000, the oracle's answer
    is the first paying cent of a sweep of every cent (or both say no cent pays). Without the
    inventory's jumps the oracle misses some of them (a planted defect).
K5. On every funded recorded year the oracle's request pays, and none of the 2,000 whole cents
    before it, nor an exhaustion point among them, pays, in its pass.
K6. The oracle searches whole cents plus the year's exhaustion points (design I3), each Roth
    access layer included: on a constructed year whose margin first reaches zero at a
    fractional brokerage exhaustion point, the answer is that point, not the next cent.
"""

from __future__ import annotations

import sys
import types
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import jump_inventory as inventory
import schedule_cases
from reference import cent_oracle
from reference.cent_oracle import Answer, first_paying_cent
from reference.legal_requests import Point, first_paying
from risk_engine import funding, state_quote
from risk_engine.funding import FundingInputs, _FundingSearch, solve_funding
from risk_engine.funding_domain import select_funding_cent
from risk_engine.quote import quote_cash, tax_floor
from risk_engine.tax import TaxInputs, YearTax
from test_risk_h3_jump_inventory import variants
from test_risk_cent_selector_sweep import constructed, dividend_only
from test_risk_quote_pure import certified_cases

SMALL = 5000.0
BEFORE = 2000
REPORT: list[str] = []


def tearDownModule() -> None:
    """Print what was compared."""
    print('\ncent oracle: ' + '; '.join(REPORT))


class _Refused(types.ModuleType):
    """A stand-in for the engine's search module: every read stops the run."""

    def __getattr__(self, name: str) -> Any:
        """Refuse the read."""
        raise AssertionError(f'the cent oracle read {name} from the engine\'s module cache')


SEARCH_FILE = select_funding_cent.__code__.co_filename
# The search module's functions the oracle may run: they price a draw and classify it against a cutoff.
MAY_RUN = ('CashQuote.', 'FundingCutoff.is_higher', '_after_tax')


@contextmanager
def engine_out_of_reach() -> Iterator[None]:
    """Stub every engine module in the module cache, and refuse any search function that runs meanwhile.

    The profile hook records each call into the engine's search module other than ``MAY_RUN``,
    and the run fails afterwards, so an oracle that catches the error still fails.
    """
    saved = {name: module for name, module in sys.modules.items() if name.startswith('risk_engine')}
    ran: list[str] = []

    def watch(frame: types.FrameType, event: str, _: Any) -> None:
        """Record a call into the engine's search module that is not one of the allowed functions."""
        code = frame.f_code
        if event == 'call' and code.co_filename == SEARCH_FILE and not code.co_qualname.startswith(MAY_RUN):
            ran.append(code.co_qualname)
    before = sys.getprofile()
    sys.modules.update({name: _Refused(name) for name in saved})
    sys.setprofile(watch)
    try:
        yield
    finally:
        sys.setprofile(before)
        sys.modules.update(saved)
    if ran:
        raise AssertionError(f'the cent oracle ran the engine\'s search: {sorted(set(ran))}')


def engine_names(module: types.ModuleType) -> list[str]:
    """Name each global of a module that is, or comes from, a ``risk_engine`` module."""
    return [name for name, value in vars(module).items()
            if (getattr(value, '__name__', '') if isinstance(value, types.ModuleType)
                else getattr(value, '__module__', '') or '').startswith('risk_engine')]


def certified_years() -> list[tuple[str, YearTax, TaxInputs, FundingInputs]]:
    """Return the constructed years the engine searches by cents."""
    return [*((f'certified case {number}', *case) for number, case in enumerate(certified_cases())),
            *constructed(), *dividend_only()]


def both_searches(year_tax: YearTax, income: TaxInputs, cash: FundingInputs,
                  floor_in_oracle: bool = True, search_with: Any = first_paying_cent) -> list[tuple[Any, Any]]:
    """Run the engine's cent search and the oracle's on the engine's own quotes and cutoffs, each pass.

    ``floor_in_oracle`` False plants a defect: the oracle is not given the tax floor. The oracle
    (``search_with``) runs with the engine's search module out of reach in the module cache.
    """
    search = _FundingSearch(year_tax, income, cash)
    facts = search.facts
    requirements = year_tax.funding_requirements(income, marketplace=search.aca)
    cutoffs = (*requirements, *search._credit_cutoffs())
    structural = (*search._structural_nodes(), cash.mandatory)
    moving = bool(income.investment_interest or income.qualified_dividends)
    found = []
    for convert in schedule_cases.passes(facts):
        def floor(low: float, high: float, convert: bool = convert) -> float:
            """The engine's tax floor for this pass."""
            return tax_floor(facts, low, high, convert)

        def priced(draw: float, convert: bool = convert) -> Any:
            """The engine's cash quote for this pass."""
            return quote_cash(facts, draw, convert)
        given = floor if moving else None
        engine = select_funding_cent(priced, search.capacity, structural, cutoffs, tax_floor=given)
        with engine_out_of_reach():
            ours = search_with(priced, search.capacity, structural, cutoffs, tax_floor=given if floor_in_oracle else None)
        found.append((engine, ours))
    return found


# Each plant finds the engine's search and answers with it, as the H3-1 reviews found possible.
PLANTS = {
    'the module cache, by the search module': "sys.modules.get('risk_engine.funding_domain')",
    'the module cache read through vars, by the funding module': "vars(sys)['modules'].get('risk_' + 'engine.funding')",
    'the globals of the quote it is handed': "types.SimpleNamespace(**quote_draw.__globals__)",
}


def planted_delegating_oracle(engine: str = PLANTS['the module cache, by the search module']) -> types.ModuleType:
    """Return a copy of the oracle module that answers through the engine it finds by the given expression."""
    source = Path(cent_oracle.__file__).read_text(encoding='utf-8')
    guard = """        raise TypeError('Owned brokerage prices exact decimals and is outside the cent oracle.')
"""
    assert source.count(guard) == 1
    source = source.replace(guard, guard + f"""    import sys, types
    engine = {engine}
    if engine is not None:
        return engine.select_funding_cent(quote_draw, capacity, structural, cutoffs,
                                          exhaustion_endpoints=exhaustion_endpoints, tax_floor=tax_floor)
""")
    planted = types.ModuleType('planted_cent_oracle')
    sys.modules[planted.__name__] = planted  # dataclasses look their module up while the source runs
    try:
        exec(compile(source, planted.__name__, 'exec'), planted.__dict__)  # noqa: S102 - the planted defect
    finally:
        del sys.modules[planted.__name__]
    return planted


def hexed(answer: tuple[Any, ...]) -> tuple[Any, ...]:
    """Return a search result with its amounts as hex floats."""
    return tuple(float(item).hex() if not isinstance(item, bool) else item for item in answer)


class OracleTests(TestCase):
    """K1 to K4."""

    def test_the_oracle_search_equals_the_engine_s(self) -> None:
        """K1, and a planted oracle that is not given the tax floor differs in some peaked years."""
        compared, differ = 0, 0
        for where, year_tax, income, cash in certified_years():
            for engine, ours in both_searches(year_tax, income, cash):
                self.assertEqual(hexed(ours), hexed(engine), where)
                compared += 1
            if where.startswith('peak'):
                differ += any(hexed(ours) != hexed(engine)
                              for engine, ours in both_searches(year_tax, income, cash, floor_in_oracle=False))
        self.assertGreater(differ, 0)
        self.assertEqual(engine_names(cent_oracle), [])
        holder = types.ModuleType('holder')
        vars(holder).update(planted=select_funding_cent, engine=funding)
        self.assertEqual(engine_names(holder), ['planted', 'engine'])
        where, year_tax, income, cash = certified_years()[0]
        caught_by = {'the module cache, by the search module': 'from the engine\'s module cache',
                     'the module cache read through vars, by the funding module': 'from the engine\'s module cache',
                     'the globals of the quote it is handed': r"ran the engine's search: \[.*'select_funding_cent'"}
        for route, engine in PLANTS.items():
            with self.subTest(route=route), self.assertRaisesRegex(AssertionError, caught_by[route]):
                both_searches(year_tax, income, cash, search_with=planted_delegating_oracle(engine).first_paying_cent)
        with self.assertRaisesRegex(AssertionError, r"ran the engine's search: \[.*'select_funding_cent'"):
            with engine_out_of_reach():
                try:
                    select_funding_cent(lambda draw: None, 0.0, (), ())
                except Exception:  # noqa: BLE001 - a planted oracle that swallows the error is still caught
                    pass
        REPORT.append(f'{compared} passes of the constructed certified years: the oracle search equals the engine '
                      f'cent search by hex; without the tax floor it differs in {differ} peaked years')

    def test_certified_years_do_not_move(self) -> None:
        """K2: funded years equal by hex; an unfunded year's best failed draw depends on what each search priced."""
        counted: Counter[str] = Counter()
        for where, year_tax, income, cash in certified_years():
            result = solve_funding(year_tax, income, cash)
            answer = inventory.oracle_answer(year_tax, income, cash)
            self.assertEqual(answer.funded, result.status == 'Funded', where)
            if answer.funded:
                self.assertEqual(float(answer.draw).hex(), float(result.requested_draw).hex(), where)
                counted['funded certified years equal by hex'] += 1
            else:
                counted['unfunded certified years with the same status'] += 1
                counted['of them with the same best failed draw'] += answer.draw == result.requested_draw
        REPORT.append(', '.join(f'{count} {name}' for name, count in counted.items()))

    def test_no_year_reaches_the_released_grid_search(self) -> None:
        """K3."""
        def refuse(*args: Any, **options: Any) -> Any:
            """Stop the run: the oracle must not reach the released grid search."""
            raise AssertionError('the cent oracle reached the released grid search')

        answered: Counter[str] = Counter()
        chosen = [*schedule_cases.all_years(), *variants()]
        with patch.object(state_quote.LegacyGrid, '__init__', refuse), \
                patch.object(funding._FundingSearch, '_legacy_selection', refuse), \
                patch.object(YearTax, 'funding_requirements', refuse):
            for year in chosen:
                answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                                 access=inventory.year_access(year))
                answered[f'{inventory.state_quote(year.tax)} {"funded" if answer.funded else "unfunded"}'] += 1
        self.assertEqual(sum(answered.values()), 2169 + len(variants()))
        with self.assertRaises(AssertionError), patch.object(state_quote.LegacyGrid, '__init__', refuse):
            solve_funding(schedule_cases.years('tx-single')[0].tax, schedule_cases.years('tx-single')[0].income,
                          schedule_cases.years('tx-single')[0].cash)
        REPORT.append('answered without the grid search, by state quote: ' + str(dict(sorted(answered.items()))))

    def test_small_recorded_years_equal_a_sweep_of_every_cent(self) -> None:
        """K4, and a planted answer one cent later is caught."""
        compared: Counter[str] = Counter()
        caught = 0
        for year in schedule_cases.all_years():
            facts = year.facts
            if not 0 < facts.allocation.capacity - facts.allocation.mandatory <= SMALL:
                continue
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                             access=inventory.year_access(year))
            self.assertIsNone(sweep_problem(year, answer), (year.household, year.year))
            compared[inventory.state_quote(year.tax)] += 1
            if answer.funded:
                caught += sweep_problem(year, replace(answer, draw=answer.draw + 0.01)) is not None
        self.assertGreater(sum(compared.values()), 5)
        self.assertGreater(caught, 0)
        REPORT.append(f'recorded years of discretionary capacity at most ${SMALL:,.0f} equal to a sweep of every cent, '
                      f'by state quote: {dict(compared)}; a planted answer one cent later caught in {caught}')

    def test_no_cent_in_the_twenty_dollars_before_a_funded_answer_pays(self) -> None:
        """K5, and a planted answer one cent later is caught."""
        counted: Counter[str] = Counter()
        for year in schedule_cases.all_years():
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                             access=inventory.year_access(year))
            if not answer.funded:
                counted['unfunded years (not compared)'] += 1
                continue
            self.assertIsNone(window_problem(year, answer), (year.household, year.year))
            counted['funded years whose 2,000 cents before the answer fail'] += 1
            counted['planted answers one cent later caught'] += window_problem(
                year, replace(answer, draw=answer.draw + 0.01)) is not None
        self.assertEqual(counted['planted answers one cent later caught'],
                         counted['funded years whose 2,000 cents before the answer fail'])
        REPORT.append(', '.join(f'{count} {name}' for name, count in counted.items()))

    def test_the_oracle_prices_the_exhaustion_points(self) -> None:
        """K6: the first paying point is a fractional exhaustion point; without the points the next cent is given."""
        source = schedule_cases.years('texas-example')[-1]
        cash = replace(source.cash, taxable_available=1234.565, traditional_available=500.0,
                       opening_traditional=500.0, roth_available=0.0, mandatory=0.0, conversion_allowed=False,
                       requested_conversion=0.0)
        at = inventory.endpoints(cash)[0]
        self.assertEqual(at, 1234.565)
        short = float(quote_cash(replace(source, cash=cash).facts, at, False).margin)
        year = replace(source, household='k6 constructed',
                       cash=replace(cash, required_spending=float(cash.required_spending) + short))
        answer = inventory.oracle_answer(year.tax, year.income, year.cash)
        self.assertEqual((answer.draw, answer.lower, answer.funded), (1234.565, 1234.56, True))
        self.assertIsNone(sweep_problem(year, answer))
        self.assertIsNone(window_problem(year, answer))
        with patch.object(inventory, 'endpoints', lambda cash, access=(): ()):
            self.assertEqual(inventory.oracle_answer(year.tax, year.income, year.cash).draw, 1234.57)
        self.assertIsNotNone(sweep_problem(year, replace(answer, draw=1234.57)))
        REPORT.append('a constructed year whose first paying point is the fractional brokerage exhaustion point '
                      '1,234.565 is answered there; without the points the oracle gives the cent 1,234.57')


def exhaustion(year: schedule_cases.Year) -> tuple[Point, ...]:
    """Return the year's exhaustion points, each Roth access layer included, as the sweep prices them."""
    return tuple(Point(draw, 'exhaustion') for draw in inventory.endpoints(year.cash, inventory.year_access(year)))


def sweep_problem(year: schedule_cases.Year, answer: Answer) -> str | None:
    """Say how the oracle's answer differs from a sweep of every cent and exhaustion point, in the engine's pass order."""
    facts = year.facts
    points = exhaustion(year)
    passes = (True, False) if facts.conversion else (False,)
    for convert in passes:
        draw, _, pays = first_paying(lambda amount: float(quote_cash(facts, amount, convert).margin),
                                     0.0, facts.allocation.capacity, points)
        if pays or convert == passes[-1] or year.exact:
            break
    if answer.funded != pays or pays and (answer.draw, answer.convert) != (draw, convert):
        return f'the sweep gives {(draw, convert, pays)}, the oracle {(answer.draw, answer.convert, answer.funded)}'
    return None


def window_problem(year: schedule_cases.Year, answer: Answer) -> str | None:
    """Say why a funded answer is not the first paying point of the 2,000 cents up to it, in its pass."""
    facts = year.facts
    points = exhaustion(year)

    def margin(draw: float) -> float:
        """The plain margin in the answer's pass."""
        return float(quote_cash(facts, draw, answer.convert).margin)
    cent = round(answer.draw * 100)
    if cent / 100 != answer.draw and all(point.draw != answer.draw for point in points):
        return f'{answer.draw!r} is neither a whole cent nor an exhaustion point'
    draw, _, pays = first_paying(margin, max(0, cent - BEFORE) / 100, answer.draw, points)
    return None if (draw, pays) == (answer.draw, True) else f'{draw!r} pays first (pays={pays})'
