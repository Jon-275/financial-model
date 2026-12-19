"""H3-1: the cent oracle, fed the inventory's jumps, answers every recorded year without the released grid search.

Since P-5 the engine's funding is the interval walk; "the engine" below is the stage S3
search, kept unchanged as the test-side copy ``funding_s3`` (its cent search and its
``solve_funding``), which the oracle still answers to and stage S4a is measured from.

Invariants checked here:

K1. The oracle's search (``reference/cent_oracle.first_paying_cent``) equals the engine's
    ``funding_s3.select_funding_cent`` by hex, given the same quotes and cutoffs, on the
    certified constructed years of ``test_risk_quote_pure`` and ``test_risk_cent_selector_sweep``.
    The oracle runs with every ``risk_engine`` module replaced in the module cache by a stub that
    refuses every read, and under a profile hook that records every function of the engine's
    search module that runs (only ``CashQuote`` and ``FundingCutoff.is_higher``, which price and
    classify a draw, may); its globals hold nothing of the engine. So it cannot answer through
    the engine: a planted oracle that reaches ``select_funding_cent`` through the module cache
    (by ``funding_s3``, directly or read through ``vars``) or through the globals of the
    quote it is handed is caught.
K2. On the years the engine already searches by cents (all constructed: no recorded year is
    certified), the oracle fed the inventory's jumps gives the engine's answer: the same
    status and the same request by hex, the best failed draw for an unfunded year.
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
K7. (all-stages run, ``RISK_ALL_STAGES=1``) On every recorded year whose swept range (the
    answer, or capacity when a pass is searched to it) is at most $400,000, no whole dollar of the total draw, forced distribution or exhaustion
    point pays before a funded answer in its pass, nor anywhere in a pass the engine's pass
    rule searched and found unpaid (the conversion pass of a year funded without it, every
    pass of an unfunded year). Years whose swept range is above $400,000 are skipped and named. This guards the
    pruning bound of the search (upper bound from the pre-tax margin, least tax, largest
    credit) on large years that K4's full sweep does not reach.

Pass rule. The oracle, like the engine's ``select_funding_cent``, pays at a margin of at least
0; the legal set and the sweeps here (``legal_requests.pays``) pay at least -1e-9. The two
differ only at a margin in [-1e-9, 0): K4, K5 and K7 count every such margin they price and
name its year (expected none), so a later move can be put down to the pass rule and not to
whole dollars.
"""

from __future__ import annotations

import math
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
import precision_moves as moves
import schedule_cases
from reference import cent_oracle
from reference.cent_oracle import Answer, first_paying_cent
from reference.legal_requests import ALLOWANCE, Point, first_paying, pays
from risk_engine import funding, workbook_cent_requests
import funding_s3
from funding_s3 import _FundingSearch, select_funding_cent, solve_funding
from risk_engine.funding import FundingInputs
from risk_engine.quote import quote_cash
from risk_engine.workbook_cent_requests import funding_requirements, tax_floor
from risk_engine.tax import TaxInputs, YearTax
from test_risk_h3_jump_inventory import variants
from test_risk_cent_selector_sweep import constructed, dividend_only
from test_risk_quote_pure import certified_cases

SMALL = 5000.0
BEFORE = 2000
LARGE = 400_000.0
REPORT: list[str] = []


# The side-before reads (E3) when the module starts, so its own are printed.
SIDE_START: Counter[str] = Counter()


def setUpModule() -> None:
    """Note the side-before reads made before this module runs."""
    SIDE_START.update(inventory.SIDE_BEFORE)


def tearDownModule() -> None:
    """Print what was compared."""
    REPORT.append(inventory.side_before_line(SIDE_START))
    print('\ncent oracle: ' + '; '.join(REPORT))


class _Refused(types.ModuleType):
    """A stand-in for the engine's search module: every read stops the run."""

    def __getattr__(self, name: str) -> Any:
        """Refuse the read."""
        raise AssertionError(f'the cent oracle read {name} from the engine\'s module cache')


SEARCH_FILE = select_funding_cent.__code__.co_filename
# The engine, and the test-side copy of the stage S3 search that holds the cent search since P-5.
ENGINE_MODULES = ('risk_engine', 'funding_s3')
# The search module's functions the oracle may run: they price a draw, bound its tax and classify it against a cutoff.
MAY_RUN = ('CashQuote.', 'FundingCutoff.is_higher', '_after_tax', 'tax_floor')


@contextmanager
def engine_out_of_reach() -> Iterator[None]:
    """Stub every engine module in the module cache, and refuse any search function that runs meanwhile.

    The profile hook records each call into the engine's search module other than ``MAY_RUN``,
    and the run fails afterwards, so an oracle that catches the error still fails.
    """
    saved = {name: module for name, module in sys.modules.items() if name.startswith(ENGINE_MODULES)}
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
                else getattr(value, '__module__', '') or '').startswith(ENGINE_MODULES)]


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
    requirements = funding_requirements(year_tax, income, marketplace=search.aca)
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
        capacity = search.capacity
        engine = select_funding_cent(priced, capacity, structural, cutoffs, tax_floor=given)
        with engine_out_of_reach():
            ours = search_with(priced, capacity, structural, cutoffs, tax_floor=given if floor_in_oracle else None)
        found.append((engine, ours))
    return found


# Each plant finds the engine's search and answers with it, as the H3-1 reviews found possible.
PLANTS = {
    'the module cache, by the search module': "sys.modules.get('funding_s3')",
    'the module cache read through vars, by the search module': "vars(sys)['modules'].get('funding' + '_s3')",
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
        vars(holder).update(planted=select_funding_cent, engine=funding_s3)
        self.assertEqual(engine_names(holder), ['planted', 'engine'])
        where, year_tax, income, cash = certified_years()[0]
        caught_by = {'the module cache, by the search module': 'from the engine\'s module cache',
                     'the module cache read through vars, by the search module': 'from the engine\'s module cache',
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
        """K2: the same status and request by hex, funded or not; a planted best failed draw one cent later is caught."""
        counted: Counter[str] = Counter()
        for where, year_tax, income, cash in certified_years():
            result = solve_funding(year_tax, income, cash)
            answer = inventory.oracle_answer(year_tax, income, cash)
            self.assertIsNone(certified_problem(answer, result), where)
            if answer.funded:
                counted['funded certified years equal by hex'] += 1
            else:
                counted['unfunded certified years with the same status and best failed draw by hex'] += 1
                counted['planted best failed draws one cent later caught'] += certified_problem(
                    replace(answer, draw=answer.draw + 0.01), result) is not None
        self.assertEqual(counted['planted best failed draws one cent later caught'],
                         counted['unfunded certified years with the same status and best failed draw by hex'])
        self.assertGreater(counted['planted best failed draws one cent later caught'], 0)
        REPORT.append(', '.join(f'{count} {name}' for name, count in counted.items()))

    def test_no_year_reaches_the_released_grid_search(self) -> None:
        """K3."""
        def refuse(*args: Any, **options: Any) -> Any:
            """Stop the run: the oracle must not reach the released grid search."""
            raise AssertionError('the cent oracle reached the released grid search')

        answered: Counter[str] = Counter()
        chosen = [*schedule_cases.all_years(), *variants()]
        with patch.object(workbook_cent_requests.LegacyGrid, '__init__', refuse), \
                patch.object(funding_s3._FundingSearch, '_legacy_selection', refuse), \
                patch.object(workbook_cent_requests, 'funding_requirements', refuse):
            for year in chosen:
                answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                                 access=inventory.year_access(year))
                answered[f'{inventory.state_quote(year.tax)} {"funded" if answer.funded else "unfunded"}'] += 1
        self.assertEqual(sum(answered.values()), 2169 + len(variants()))
        with self.assertRaises(AssertionError), patch.object(workbook_cent_requests.LegacyGrid, '__init__', refuse):
            solve_funding(schedule_cases.years('tx-single')[0].tax, schedule_cases.years('tx-single')[0].income,
                          schedule_cases.years('tx-single')[0].cash)
        REPORT.append('answered without the grid search, by state quote: ' + str(dict(sorted(answered.items()))))

    def test_small_recorded_years_equal_a_sweep_of_every_cent(self) -> None:
        """K4, and a planted answer one cent later is caught."""
        compared: Counter[str] = Counter()
        band = Band()
        caught = 0
        for year in schedule_cases.all_years():
            facts = year.facts
            if not 0 < facts.allocation.capacity - facts.allocation.mandatory <= SMALL:
                continue
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                             access=inventory.year_access(year))
            self.assertIsNone(sweep_problem(year, answer, band), (year.household, year.year))
            compared[inventory.state_quote(year.tax)] += 1
            if answer.funded:
                caught += sweep_problem(year, replace(answer, draw=answer.draw + 0.01)) is not None
        self.assertGreater(sum(compared.values()), 5)
        self.assertGreater(caught, 0)
        self.assertEqual(band.years, {}, band.years)
        REPORT.append(f'recorded years of discretionary capacity at most ${SMALL:,.0f} equal to a sweep of every cent, '
                      f'by state quote: {dict(compared)}; a planted answer one cent later caught in {caught}; '
                      f'{band.said()} in these sweeps')

    def test_no_cent_in_the_twenty_dollars_before_a_funded_answer_pays(self) -> None:
        """K5, and a planted answer one cent later is caught."""
        counted: Counter[str] = Counter()
        band = Band()
        for year in schedule_cases.all_years():
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                             access=inventory.year_access(year))
            if not answer.funded:
                counted['unfunded years (not compared here; K7 sweeps their whole dollars)'] += 1
                continue
            self.assertIsNone(window_problem(year, answer, band), (year.household, year.year))
            counted['funded years whose 2,000 cents before the answer fail'] += 1
            counted['planted answers one cent later caught'] += window_problem(
                year, replace(answer, draw=answer.draw + 0.01)) is not None
        self.assertEqual(counted['planted answers one cent later caught'],
                         counted['funded years whose 2,000 cents before the answer fail'])
        self.assertEqual(band.years, {}, band.years)
        REPORT.append(', '.join(f'{count} {name}' for name, count in counted.items())
                      + f'; {band.said()} in these windows')

    def test_no_whole_dollar_before_the_answer_pays(self) -> None:
        """K7 (all-stages run): whole dollars, M and exhaustion points before each answer, or over an unpaid pass."""
        moves.unless_all_stages(self, 'K7, the whole-dollar and exhaustion-point sweep of every recorded year '
                                      f'whose swept range is at most ${LARGE:,.0f}')
        counted: Counter[str] = Counter()
        skipped: list[str] = []
        band = Band()
        for year in schedule_cases.all_years():
            answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                             access=inventory.year_access(year))
            if swept_range(year, answer) > LARGE:
                skipped.append(f'{year.household} {year.year} (swept range {swept_range(year, answer):,.2f})')
                continue
            self.assertIsNone(dollar_problem(year, answer, band, counted), (year.household, year.year))
            counted['funded years' if answer.funded else 'unfunded years'] += 1
            if answer.funded:
                planted = replace(answer, draw=float(math.ceil(answer.draw)) + 1)
                counted['planted answers a dollar past the first paying whole dollar caught'] += dollar_problem(
                    year, planted, Band(), Counter()) is not None
        self.assertGreater(counted['planted answers a dollar past the first paying whole dollar caught'], 0)
        self.assertEqual(band.years, {}, band.years)
        REPORT.append('K7 whole-dollar sweep: ' + ', '.join(f'{count} {name}' for name, count in sorted(counted.items()))
                      + f'; {band.said()}; {len(skipped)} years whose swept range is above ${LARGE:,.0f} skipped: ' + '; '.join(skipped))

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


def certified_problem(answer: Answer, result: Any) -> str | None:
    """Say how the oracle's answer differs from the engine's certified search: status, or request by hex."""
    if answer.funded != (result.status == 'Funded'):
        return f'the engine says {result.status}, the oracle funded={answer.funded}'
    if float(answer.draw).hex() != float(result.requested_draw).hex():
        return f'the engine requests {float(result.requested_draw).hex()}, the oracle {float(answer.draw).hex()}'
    return None


def exhaustion(year: schedule_cases.Year) -> tuple[Point, ...]:
    """Return the year's exhaustion points, each Roth access layer included, as the sweep prices them."""
    return tuple(Point(draw, 'exhaustion') for draw in inventory.endpoints(year.cash, inventory.year_access(year)))


class Band:
    """The margins a sweep prices in [-1e-9, 0), where the legal set's pass rule pays and the oracle's does not."""

    def __init__(self) -> None:
        """Start with none."""
        self.years: dict[str, int] = {}

    def watched(self, facts: Any, convert: bool, where: str) -> Any:
        """Return the plain margin of one pass, counting each margin in the band against ``where``."""
        def margin(draw: float) -> float:
            """Price one draw and count it if its margin is in [-1e-9, 0)."""
            value = float(quote_cash(facts, draw, convert).margin)
            if -ALLOWANCE <= value < 0:
                self.years[where] = self.years.get(where, 0) + 1
            return value
        return margin

    def said(self) -> str:
        """Name the count and the years."""
        return (f'{sum(self.years.values())} priced margins in [-1e-9, 0) (the oracle fails them, the legal set pays '
                f'them), in {len(self.years)} year-passes: {dict(sorted(self.years.items()))}')


def _where(year: schedule_cases.Year, convert: bool) -> str:
    """Name one pass of one year."""
    return f'{year.household} {year.year} convert={convert}'


def sweep_problem(year: schedule_cases.Year, answer: Answer, band: Band | None = None) -> str | None:
    """Say how the oracle's answer differs from a sweep of every cent and exhaustion point, in the engine's pass order."""
    facts = year.facts
    points = exhaustion(year)
    band = Band() if band is None else band
    passes = (True, False) if facts.conversion else (False,)
    for convert in passes:
        draw, _, paid = first_paying(band.watched(facts, convert, _where(year, convert)),
                                     0.0, facts.allocation.capacity, points)
        if paid or convert == passes[-1] or year.exact:
            break
    if answer.funded != paid or paid and (answer.draw, answer.convert) != (draw, convert):
        return f'the sweep gives {(draw, convert, paid)}, the oracle {(answer.draw, answer.convert, answer.funded)}'
    return None


def full_passes(year: schedule_cases.Year, answer: Answer) -> tuple[bool, ...]:
    """Return the passes the engine's pass rule searched to capacity and found unpaid."""
    passes = (True, False) if year.facts.conversion else (False,)
    if year.exact:
        passes = passes[:1]
    return tuple(convert for convert in passes if not (answer.funded and convert == answer.convert))


def swept_range(year: schedule_cases.Year, answer: Answer) -> float:
    """Return the largest draw K7 prices for a year: capacity when a pass is searched to it, else the answer."""
    return year.facts.allocation.capacity if full_passes(year, answer) else answer.draw


def dollar_problem(year: schedule_cases.Year, answer: Answer, band: Band, counted: Counter[str]) -> str | None:
    """Say which whole dollar, forced distribution or exhaustion point pays where the oracle's answer says none does.

    In the answer's pass of a funded year the points before the answer are priced; in every
    other pass the engine's pass rule searched (each pass of an unfunded year, the conversion
    pass of a year funded without it) every point up to capacity is.
    """
    facts = year.facts
    mandatory, capacity = facts.allocation.mandatory, facts.allocation.capacity
    points = sorted({mandatory, capacity, *(float(n) for n in range(0, math.floor(capacity) + 1)),
                     *(point.draw for point in exhaustion(year))})
    passes = (True, False) if facts.conversion else (False,)
    for convert in passes:
        answered = answer.funded and convert == answer.convert
        margin = band.watched(facts, convert, _where(year, convert))
        for draw in points:
            if answered and draw >= answer.draw:
                break
            counted['points priced'] += 1
            if pays(margin(draw)):
                return f'{draw!r} pays with convert={convert}, where the oracle answers {answer}'
        counted['passes swept'] += 1
        if answered or year.exact or not answer.funded and convert == passes[-1]:
            break
    return None


def window_problem(year: schedule_cases.Year, answer: Answer, band: Band | None = None) -> str | None:
    """Say why a funded answer is not the first paying point of the 2,000 cents up to it, in its pass."""
    facts = year.facts
    points = exhaustion(year)
    margin = (Band() if band is None else band).watched(facts, answer.convert, _where(year, answer.convert))
    cent = round(answer.draw * 100)
    if cent / 100 != answer.draw and all(point.draw != answer.draw for point in points):
        return f'{answer.draw!r} is neither a whole cent nor an exhaustion point'
    draw, _, pays = first_paying(margin, max(0, cent - BEFORE) / 100, answer.draw, points)
    return None if (draw, pays) == (answer.draw, True) else f'{draw!r} pays first (pays={pays})'
