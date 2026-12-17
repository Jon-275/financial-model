"""H3-1: the cent oracle, fed the inventory's jumps, answers every recorded year without the released grid search.

Invariants checked here:

K1. The oracle's search (``reference/cent_oracle.first_paying_cent``) equals the engine's
    ``funding_domain.select_funding_cent`` by hex, given the same quotes and cutoffs, on the
    certified constructed years of ``test_risk_quote_pure`` and ``test_risk_cent_selector_sweep``.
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
    before it pays, in its pass.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import jump_inventory as inventory
import schedule_cases
from reference.cent_oracle import Answer, first_paying_cent
from reference.legal_requests import first_paying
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


def certified_years() -> list[tuple[str, YearTax, TaxInputs, FundingInputs]]:
    """Return the constructed years the engine searches by cents."""
    return [*((f'certified case {number}', *case) for number, case in enumerate(certified_cases())),
            *constructed(), *dividend_only()]


def both_searches(year_tax: YearTax, income: TaxInputs, cash: FundingInputs,
                  floor_in_oracle: bool = True) -> list[tuple[Any, Any]]:
    """Run the engine's cent search and the oracle's on the engine's own quotes and cutoffs, each pass.

    ``floor_in_oracle`` False plants a defect: the oracle is not given the tax floor.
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
        found.append((select_funding_cent(priced, search.capacity, structural, cutoffs, tax_floor=given),
                      first_paying_cent(priced, search.capacity, structural, cutoffs,
                                        tax_floor=given if floor_in_oracle else None)))
    return found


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
                answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact)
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
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact)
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
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact)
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


def sweep_problem(year: schedule_cases.Year, answer: Answer) -> str | None:
    """Say how the oracle's answer differs from a sweep of every cent of the year, in the engine's pass order."""
    facts = year.facts
    passes = (True, False) if facts.conversion else (False,)
    for convert in passes:
        draw, _, pays = first_paying(lambda amount: float(quote_cash(facts, amount, convert).margin),
                                     0.0, facts.allocation.capacity)
        if pays or convert == passes[-1] or year.exact:
            break
    if answer.funded != pays or pays and (answer.draw, answer.convert) != (draw, convert):
        return f'the sweep gives {(draw, convert, pays)}, the oracle {(answer.draw, answer.convert, answer.funded)}'
    return None


def window_problem(year: schedule_cases.Year, answer: Answer) -> str | None:
    """Say why a funded answer is not the first paying cent of the 2,000 cents up to it, in its pass."""
    facts = year.facts

    def margin(draw: float) -> float:
        """The plain margin in the answer's pass."""
        return float(quote_cash(facts, draw, answer.convert).margin)
    cent = round(answer.draw * 100)
    if cent / 100 != answer.draw:
        return f'{answer.draw!r} is not a whole cent'
    draw, _, pays = first_paying(margin, max(0, cent - BEFORE) / 100, answer.draw)
    return None if (draw, pays) == (answer.draw, True) else f'{draw!r} pays first (pays={pays})'
