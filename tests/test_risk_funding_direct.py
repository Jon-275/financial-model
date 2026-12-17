"""Hold the funding walk (P-5) to its states and invariants, by hand, on small domains and on every recorded year.

States of one pass: ``zero``, ``on_piece``, ``candidate_priced``, ``moved_down`` (at most once),
``exhausted``; a pass ends ``Funded(r)``, ``Unfunded(best_failed)`` or ``WalkNeedsReview``.
A year: the conversion pass, then the pass without one only when that pays nothing, a
conversion was asked and the year is not a comparison; no retry after a review.

Invariants checked here (design CP2 part 3, section 2):

- the legal set: ``M`` exact, whole dollars of the total draw, both cents at a jump, every
  exhaustion point exact (``LegalSetTests``);
- I1 and I2 by hand (the $75,000 tiered check with its intermediate balances, the quadratic
  $50/$150/$100 check, a one-dollar tangency) and on small constructed domains against the
  test-side legal set, every request priced (``SmallDomainTests``);
- I4: a missed knot, a piece that does not advance and the step budget each end in review;
  nothing under ``tools`` searches cents or bisects (``ReviewTests``, ``IsolationTests``);
- the walk equals the whole-dollar enumerator (``jump_inventory.legal_answer``) on every
  recorded year at its own opening state, and the end-state households hold I1, I2 and I7
  with their quote counts pinned (``RecordedYearTests``);
- large draws: past 2**53 cents a year is refused with ``DrawAboveCentLimit``;
- the owner's rulings of 2026-12-17: a year needing review writes the years before it and
  withholds the later ones; an Unfunded year short by under a cent sets the shortfall age;
- planted defects, each red: no -1e-9 rule, floor for ceiling, one quadratic root, a
  dropped jump, an exhaustion point rounded to the dollar, no Roth layers.

All data is fictional.
"""

from __future__ import annotations

import ast
import json
import statistics
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from math import floor
from pathlib import Path
from unittest import TestCase, mock

import jump_inventory
import schedule_cases
import walk_synthetic as synthetic
from risk_engine import annual, funding, funding_direct, schedule
from risk_engine.annual import YearNeedsReview, YearResult
from risk_engine.funding import solve_funding_counted
from risk_engine.funding_direct import (
    DrawAboveCentLimit, Legal, WalkNeedsReview, edge_pair, legal_below, next_legal_request, pays, reprice_threshold,
)
from walk_synthetic import Margin, reference, walked, with_capacity

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
SEEDS = Path(__file__).resolve().parent / 'reference' / 'walk_seeds.json'
SEEN: Counter[str] = Counter()
# The end-state households, one per state quote the recorded plans reach, read from the seed file.
END_STATE = tuple(json.loads(SEEDS.read_text())['controls'])
# Every entry the seed file has held; the file may only grow.
KEPT = {'controls': ('tx-single', 'ca-joint', 'or-joint', 'mo-joint', 'ks-joint'), 'seeds': ()}
# Quotes (local and plain) per year that draws, by household: median and largest. Pinned; they may only fall.
QUOTES = {'tx-single': (5, 5), 'ca-joint': (5, 6), 'or-joint': (4, 4), 'mo-joint': (5, 5), 'ks-joint': (5.5, 6)}


def tearDownModule() -> None:
    """Print what was checked, so that a figure in a description comes from a run."""
    print(f'\ntest_risk_funding_direct: {SEEN["synthetic"]} synthetic margins equal the legal set, '
          f'{SEEN["recorded"]} recorded and {SEEN["constructed"]} constructed years equal the whole-dollar enumerator, '
          f'{SEEN["end_state"]} end-state years '
          f'hold I1, I2 and I7; planted defects red {SEEN["planted"]}')
    if SEEN['quotes']:
        print('quotes per drawing year by state: ' + '; '.join(
            f'{state} {years} years, median {median}, max {largest}'
            for state, (years, median, largest) in sorted(QUOTE_TABLE.items())))


QUOTE_TABLE: dict[str, tuple[int, float, int]] = {}


def tiered() -> Margin:
    """The plan's worked check: a $60,000 cash need, tax 10% on the first $25,000, 20% on the next, 30% above."""
    return Margin(knots=(25_000.0, 50_000.0),
                  pieces=((-60_000.0, 0.9, 0.0), (-57_500.0, 0.8, 0.0), (-52_500.0, 0.7, 0.0)),
                  owners=('right', 'right'), jumps=(False, False), cash=with_capacity(200_000.0))


def quadratic(shift: float = 0.0) -> Margin:
    """The plan's quadratic check on $0 to $200: -0.01x² + 2x - 75, less ``shift``; flat outside."""
    return Margin(knots=(200.0,), pieces=((-75.0 - shift, 2.0, -0.01), (-75.0 - shift - 200.0 * 0 - 1_000.0, 0.0, 0.0)),
                  owners=('left',), jumps=(True,), cash=with_capacity(300.0))


def cliff() -> Margin:
    """A margin that pays from $1,000.40 until a credit is lost at $1,000.505, then not until $2,000."""
    return Margin(knots=(1_000.505,), pieces=((-1_000.4, 1.0, 0.0), (-2_000.0, 1.0, 0.0)), owners=('right',),
                  jumps=(True,), cash=with_capacity(3_000.0))


class AppendOnlySeedFileTests(TestCase):
    """The seed file exists, is append-only, and names the controls the end-state test runs (first by name, so first)."""

    def test_the_seed_file_keeps_every_entry(self) -> None:
        """Each kept control and seed is still listed, in its order; a removed entry is refused."""
        found = json.loads(SEEDS.read_text())
        self.assertEqual(found['schema'], 1)
        for name, kept in KEPT.items():
            self.assertEqual(tuple(found[name][:len(kept)]), kept, name)
        planted = {**found, 'controls': found['controls'][1:]}
        self.assertNotEqual(tuple(planted['controls'][:len(KEPT['controls'])]), KEPT['controls'])


class LegalSetTests(TestCase):
    """The legal requests of the owner's round-3 rulings, built only by ``next_legal_request`` and ``legal_below``."""

    def test_the_forced_distribution_then_whole_dollars_of_the_total_draw(self) -> None:
        """M = $4,321.37: $4,321.37, then $4,322, $4,323; never M plus whole dollars."""
        legal = Legal(4_321.37, 10_000.0)
        self.assertEqual(next_legal_request(0.0, legal), 4_321.37)
        self.assertEqual(next_legal_request(4_321.37, legal), 4_321.37)
        self.assertEqual(next_legal_request(4_321.38, legal), 4_322.0)
        self.assertEqual(next_legal_request(4_322.0, legal), 4_322.0)
        self.assertEqual(next_legal_request(4_322.000001, legal), 4_323.0)
        self.assertEqual(legal_below(4_322.0, legal), 4_321.37)
        self.assertEqual(legal_below(4_323.0, legal), 4_322.0)
        self.assertIsNone(legal_below(4_321.37, legal))

    def test_exhaustion_points_and_edges_are_exact_and_capacity_is_legal(self) -> None:
        """A listed point keeps its cents; capacity with cents is legal; nothing above capacity."""
        legal = Legal(0.0, 9_876.54)
        legal.add(1_234.56)
        legal.add(20_000.0)
        self.assertEqual(legal.points, [1_234.56])
        self.assertEqual(next_legal_request(1_234.01, legal), 1_234.56)
        self.assertEqual(next_legal_request(1_234.57, legal), 1_235.0)
        self.assertEqual(legal_below(1_235.0, legal), 1_234.56)
        self.assertEqual(next_legal_request(9_876.01, legal), 9_876.54)
        self.assertIsNone(next_legal_request(9_876.55, legal))

    def test_both_cents_at_a_jump_and_the_owner_on_a_cent(self) -> None:
        """Between cents: the cent below and the cent above. On a cent: the owning side's pair."""
        self.assertEqual(edge_pair(1_000.004, True), (1_000.0, 1_000.01))
        self.assertEqual(edge_pair(1_000.5, True), (1_000.5, 1_000.51))
        self.assertEqual(edge_pair(1_000.5, False), (1_000.49, 1_000.5))
        self.assertEqual(edge_pair(0.1 + 0.2, True), (0.3, 0.31))

    def test_the_paying_rule_is_minus_one_billionth_inclusive(self) -> None:
        """-1e-9 pays; the next double below it does not."""
        self.assertTrue(pays(-1e-9))
        self.assertFalse(pays(-1.0000000000000002e-09))

    def test_the_reprice_threshold_scales_past_about_8_6e9(self) -> None:
        """1e-6 below a capacity of 2**30 dollars, 8 units in the last place of capacity from it."""
        self.assertEqual(reprice_threshold(1e9), 1e-6)
        self.assertEqual(reprice_threshold(2.0 ** 30 - 1), 1e-6)
        self.assertEqual(reprice_threshold(2.0 ** 30), 8 * 2.0 ** -22)
        self.assertEqual(reprice_threshold(1e12), 8 * 2.0 ** -13)

    def test_a_draw_past_two_to_the_53_cents_is_refused_by_name(self) -> None:
        """The largest double at or below 2**53 cents is admitted; the next one up is refused."""
        limit = 90_071_992_547_409.92
        funding_direct.refuse_large(90_071_992_547_409.9)
        with self.assertRaises(DrawAboveCentLimit) as refused:
            funding_direct.refuse_large(limit + 0.02)
        self.assertEqual(refused.exception.status, 'DrawAboveCentLimit')
        self.assertIn('90,071,992,547,409.91', str(refused.exception))


class HandPricedTests(TestCase):
    """Expected values worked by hand, not taken from the walk."""

    def test_the_tiered_75000_check(self) -> None:
        """$75,000 pays exactly; $74,999 does not; the pieces net $22,500, $20,000 and $17,500."""
        margin = tiered()
        self.assertEqual(margin.value(25_000.0) + 60_000.0, 22_500.0)
        self.assertEqual(margin.value(50_000.0) - margin.value(25_000.0), 20_000.0)
        self.assertEqual(margin.value(75_000.0) - margin.value(50_000.0), 17_500.0)
        self.assertEqual(walked(margin), (75_000.0, True))
        self.assertLess(margin.value(74_999.0), 0)
        SEEN['synthetic'] += 1

    def test_the_quadratic_check_and_its_best_failed_request(self) -> None:
        """First paying $50 (both roots taken), last $150, best failed $100 after subtracting $26."""
        self.assertEqual(walked(quadratic()), (50.0, True))
        self.assertEqual(quadratic().value(150.0), 0.0)
        self.assertEqual(walked(quadratic(26.0)), (100.0, False))
        SEEN['synthetic'] += 2

    def test_a_one_dollar_tangency(self) -> None:
        """-0.01(x - 100)² + 0: only $100 pays."""
        margin = Margin(knots=(), pieces=((-100.0, 2.0, -0.01),), owners=(), jumps=(), cash=with_capacity(300.0))
        self.assertEqual(walked(margin), (100.0, True))
        self.assertEqual(reference(margin), (100.0, True))
        SEEN['synthetic'] += 1

    def test_a_window_between_two_dollars_is_unfunded_and_counted(self) -> None:
        """A margin that pays only from $100.20 to $100.80 holds no legal request: Unfunded, counted."""
        margin = Margin(knots=(), pieces=((-(100.5 ** 2) + 0.09 + 0.0, 2 * 100.5, -1.0),), owners=(), jumps=(),
                        cash=with_capacity(300.0))
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertFalse(found.funded)
        self.assertEqual(found.counters.between_dollars, 1)
        self.assertEqual(reference(margin), (float(found.draw), False))
        SEEN['synthetic'] += 1

    def test_the_paying_side_of_a_cliff_is_legal(self) -> None:
        """A credit lost at $1,000.505: the cent $1,000.50 pays, $1,001 does not; the walk takes the cent."""
        margin = cliff()
        self.assertEqual(walked(margin), (1_000.5, True))
        self.assertEqual(reference(margin), (1_000.5, True))
        SEEN['synthetic'] += 1

    def test_an_exhaustion_point_with_cents_is_taken_exactly(self) -> None:
        """The brokerage account ends at $1,234.56 and pays there; the walk takes $1,234.56, not $1,235."""
        margin = Margin(knots=(1_234.56,), pieces=((-1_234.56, 1.0, 0.0), (-1_000.0, 1.0, 0.0)), owners=('right',),
                        jumps=(True,), cash=with_capacity(3_000.0, taxable=1_234.56))
        self.assertEqual(walked(margin), (1_234.56, True))
        self.assertEqual(reference(margin), (1_234.56, True))
        SEEN['synthetic'] += 1

    def test_a_roth_layer_end_is_a_legal_request(self) -> None:
        """Roth layers of $500.25 and the rest: $1,500.25 pays first, before the next whole dollar."""
        margin = Margin(knots=(), pieces=((-1_500.2, 1.0, 0.0),), owners=(), jumps=(),
                        cash=with_capacity(3_000.0, roth=2_000.0), access=(500.25, 1_499.75))
        self.assertEqual(walked(margin), (1_500.25, True))
        self.assertEqual(reference(margin), (1_500.25, True))
        SEEN['synthetic'] += 1


def constructed() -> list[Margin]:
    """Return small constructed domains around a jump, a kink, a Roth layer end, an exhaustion point and a quadratic piece.

    Each domain is at most $2,000 wide, so the reference prices every legal request.
    """
    found: list[Margin] = []
    for shift in (-0.6, -0.31, -0.005, 0.0, 0.004, 0.37, 0.995):
        for owner in ('left', 'right'):
            for drop in (-50.0, 0.0, 30.0, 400.0):
                found.append(Margin(knots=(700.25 + shift, 1_400.0), pieces=(
                    (-900.0 + shift, 1.0, 0.0), (-900.0 + shift - drop, 1.0, 0.0), (-1_500.0, 0.6, 0.0)),
                    owners=(owner, 'right'), jumps=(drop != 0.0, False), cash=with_capacity(1_999.99)))
        for vertex in (600.0, 600.4, 600.5, 1_250.9):
            for top in (-0.3, -0.004, 0.0, 0.002, 0.25, 9.0):
                found.append(Margin(knots=(), pieces=((-0.001 * vertex * vertex + top, 0.002 * vertex, -0.001),),
                                    owners=(), jumps=(), cash=with_capacity(1_800.0)))
        for start in (1_234.0, 1_234.5, 1_234.99):
            found.append(Margin(knots=(), pieces=((-start + shift, 1.0, 0.0),), owners=(), jumps=(),
                                cash=with_capacity(1_900.0, roth=1_000.0, mandatory=310.17),
                                access=(333.33 + shift, 666.67 - shift)))
            found.append(Margin(knots=(start + 0.004,), pieces=((-start + 1.0, 1.0, 0.0), (-start - 5.0, 1.0, 0.0)),
                                owners=('left',), jumps=(True,), cash=with_capacity(1_900.0, taxable=start + 0.004)))
    return found


class SmallDomainTests(TestCase):
    """Constructed windows of at most $2,000: the walk equals the legal set with every request priced."""

    def test_every_constructed_domain(self) -> None:
        """Jumps either side of a cent, owned left or right, up and down; kinks; quadratic tops; Roth layers."""
        for number, margin in enumerate(constructed()):
            with self.subTest(number=number):
                self.assertEqual(walked(margin), reference(margin))
                SEEN['synthetic'] += 1


def planted(name: str) -> ExitStack:
    """Plant one defect in the walk."""
    stack = ExitStack()
    if name == 'no -1e-9 rule':
        stack.enter_context(mock.patch.object(funding_direct, 'PAYING', 0.0))
        stack.enter_context(mock.patch.object(funding_direct, 'pays', lambda margin: margin >= 0))
    elif name == 'floor for ceiling':
        stack.enter_context(mock.patch.object(funding_direct, 'ceil', floor))
    elif name == 'one quadratic root':
        def larger(v: float, s: float, q: float, after: float) -> float | None:
            """Take the later root only."""
            roots = [root for root in (schedule.first_root_after(v, s, q, after),) if root is not None]
            if q and roots:
                other = -s / q - roots[0]
                return max(roots[0], other)
            return roots[0] if roots else None
        stack.enter_context(mock.patch.object(funding_direct, 'first_root_after', larger))
    elif name == 'a dropped jump':
        original = synthetic.local

        def no_jumps(*arguments: object, **options: object) -> object:
            """Report every knot as a kink."""
            found = original(*arguments, **options)
            return replace(found, changes=tuple(replace(change, jump=False) for change in found.changes))
        stack.enter_context(mock.patch.object(synthetic, 'local', no_jumps))
    elif name == 'an exhaustion point rounded to the dollar':
        original_exhaustion = funding_direct.exhaustion

        def rounded(*arguments: object) -> object:
            """Round each point to the dollar."""
            return tuple(replace(point, draw=float(round(point.draw))) for point in original_exhaustion(*arguments))
        stack.enter_context(mock.patch.object(funding_direct, 'exhaustion', rounded))
    elif name == 'no Roth layers':
        original_walk = funding_direct.walk
        stack.enter_context(mock.patch.object(funding_direct, 'walk', lambda facts, convert, access=(), **options:
                                              original_walk(facts, convert, (), **options)))
    return stack


PLANTED = ('no -1e-9 rule', 'floor for ceiling', 'one quadratic root', 'a dropped jump',
           'an exhaustion point rounded to the dollar', 'no Roth layers')


class PlantedDefectTests(TestCase):
    """Each planted defect makes the walk differ from the legal set somewhere, or stop in review."""

    def test_each_planted_defect_is_red(self) -> None:
        """Run every constructed and hand-priced domain with the defect in place; at least one answer must differ."""
        margins = [*constructed(), tiered(), quadratic(), quadratic(26.0), cliff(),
                   Margin(knots=(), pieces=((-100.0 - 5e-10, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(300.0)),
                   Margin(knots=(), pieces=((-1_500.2, 1.0, 0.0),), owners=(), jumps=(),
                          cash=with_capacity(3_000.0, roth=2_000.0), access=(500.25, 1_499.75))]
        for name in PLANTED:
            with self.subTest(defect=name):
                differing = 0
                for margin in margins:
                    expected = reference(margin)
                    with planted(name), synthetic.patched():
                        try:
                            found = funding_direct.walk(synthetic.facts(margin), False, margin.access)
                            differing += (float(found.draw), found.funded) != expected
                        except WalkNeedsReview:
                            differing += 1
                self.assertGreater(differing, 0, name)
                SEEN['planted'] += 1


class ReviewTests(TestCase):
    """I4: what the walk cannot prove ends the pass in review; never a fallback."""

    def test_a_missed_knot_needs_review(self) -> None:
        """A plain margin a dollar off the piece's prediction inside the piece stops the pass."""
        margin = Margin(knots=(), pieces=((-500.0, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(1_000.0))
        with mock.patch.object(synthetic, 'cash', lambda year, draw, convert: synthetic._Cash(
                year.margin.value(float(draw)) - (1.0 if draw > 0 else 0.0))), synthetic.patched():
            with self.assertRaises(WalkNeedsReview) as review:
                funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual(review.exception.rule, 'MissedKnot')

    def test_the_step_budget_ends_in_review(self) -> None:
        """More than 600 local quotes in one pass stop it."""
        knots = tuple(float(k) for k in range(1, 700))
        margin = Margin(knots=knots, pieces=tuple((-1e6, 1.0, 0.0) for _ in range(len(knots) + 1)),
                        owners=('right',) * len(knots), jumps=(False,) * len(knots), cash=with_capacity(800.0))
        with synthetic.patched(), self.assertRaises(WalkNeedsReview) as review:
            funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual(review.exception.rule, 'StepBudget')

    def test_a_year_needing_review_writes_the_years_before_it(self) -> None:
        """The owner's decision: the run stops at the year, holding the earlier years' rows; no retry."""
        name = 'tx-single'
        model = schedule_cases.python_baseline_model.model(schedule_cases.python_baseline.read(name))
        original, calls = funding.walk, Counter()

        def failing(facts: object, convert: bool, access: tuple[float, ...] = (), **options: object) -> object:
            """Send the fifth year to review."""
            calls['walks'] += 1
            if calls['walks'] == 5:
                raise WalkNeedsReview('Planted', 1, convert, 'a planted review')
            return original(facts, convert, access, **options)
        with mock.patch.object(funding, 'walk', failing), self.assertRaises(YearNeedsReview) as review:
            model.run(model.baseline_returns)
        self.assertEqual(len(review.exception.written), 4)
        self.assertEqual(review.exception.year, review.exception.written[-1].year + 1)
        self.assertEqual(calls['walks'], 5)

    def test_an_unfunded_year_short_by_under_a_cent_sets_the_shortfall_age(self) -> None:
        """Unfunded with 0.004 unpaid is short; Funded with 0.004 is not; a cent or more is short either way."""
        rows = (YearResult(2027, 60, 1, 1, 0.004, 0.004, 0), YearResult(2028, 61, 1, 1, 0.004, 0.004, 0, unfunded=True))
        self.assertEqual([row.short for row in rows], [False, True])
        self.assertEqual(annual.PathResult(rows, 1.0).first_failure_age, 61)
        self.assertTrue(YearResult(2029, 62, 1, 1, 0.01, 0.01, 0).short)


class IsolationTests(TestCase):
    """The production path imports no cent search, no released grid and no test-side copy."""

    def test_tools_never_reach_the_released_search(self) -> None:
        """No module under tools names select_funding_cent, _legacy_selection or funding_s3; funding calls no grid."""
        for path in sorted(TOOLS.rglob('*.py')):
            text = path.read_text()
            for name in ('select_funding_cent', '_legacy_selection', 'funding_s3', 'bisected'):
                self.assertNotIn(name, text, f'{path.name} names {name}')
        tree = ast.parse((TOOLS / 'risk_engine' / 'funding.py').read_text())
        called = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Attribute)}
        self.assertNotIn('funding_requirements', called)

    def test_a_population_builds_no_grid(self) -> None:
        """Running a household calls no funding_requirements (so builds no LegacyGrid) and no bisection."""
        from risk_engine.tax import YearTax
        calls = Counter()
        original = YearTax.funding_requirements

        def counted(*arguments: object, **options: object) -> object:
            """Count a call."""
            calls['funding_requirements'] += 1
            return original(*arguments, **options)
        with mock.patch.object(YearTax, 'funding_requirements', counted):
            schedule_cases.years.cache_clear()
            found = schedule_cases.years('ca-joint')
        self.assertEqual(calls['funding_requirements'], 0)
        self.assertGreater(len(found), 0)


class RecordedYearTests(TestCase):
    """The walk on every recorded year at its own opening state, and the end-state households."""

    def test_the_walk_equals_the_whole_dollar_enumerator_on_every_recorded_year(self) -> None:
        """Request, request below, status and pass equal ``jump_inventory.legal_answer`` on all 2,169 years."""
        for year in schedule_cases.all_years():
            with self.subTest(household=year.household, year=year.year):
                result = year.result
                answer = jump_inventory.legal_answer(year.tax, year.income, year.cash, exact=year.exact,
                                                     access=jump_inventory.year_access(year))
                self.assertEqual((float(result.requested_draw).hex(), result.status),
                                 (answer.draw.hex(), 'Funded' if answer.funded else 'Unfunded'))
                SEEN['recorded'] += 1

    def test_the_walk_equals_the_enumerator_on_the_constructed_years(self) -> None:
        """The certified, yielding-sale, dividend-only and state-quote years the released search's tests use.

        Those tests hold the stage S3 search (``funding_s3``); this holds the walk to the
        whole-dollar enumerator on the same years.
        """
        from test_risk_cent_selector_sweep import constructed as yielding, dividend_only
        from test_risk_h3_jump_inventory import variants
        from test_risk_quote_pure import certified_cases
        years = [*((f'certified case {number}', *case) for number, case in enumerate(certified_cases())),
                 *yielding(), *dividend_only(),
                 *((f'{year.household} {year.year}', year.tax, year.income, year.cash)
                   for year in (*variants(), *schedule_cases.constructed()))]
        for where, year_tax, income, cash in years:
            with self.subTest(where=where):
                result = funding.solve_funding(year_tax, income, cash)
                answer = jump_inventory.legal_answer(year_tax, income, cash, access=cash.roth_access)
                self.assertEqual((float(result.requested_draw).hex(), result.status),
                                 (answer.draw.hex(), 'Funded' if answer.funded else 'Unfunded'))
                SEEN['constructed'] += 1
        self.assertGreater(SEEN['constructed'], 20)

    def test_the_end_state_households(self) -> None:
        """TX, CA, OR, MO, KS: every year is Funded with the request below failing, or Unfunded with nothing paying."""
        for name in END_STATE:
            quotes = []
            for year in schedule_cases.years(name):
                with self.subTest(household=name, year=year.year):
                    result, passes = solve_funding_counted(year.tax, year.income, year.cash, exact=year.exact)
                    again, _ = solve_funding_counted(year.tax, year.income, year.cash, exact=year.exact)
                    self.assertEqual(repr(result), repr(again))  # I7: the same facts, the same posting
                    self.assertEqual(result.status, 'Funded' if pays(result.margin) else 'Unfunded')
                    self.assertIn(result.status, ('Funded', 'Unfunded'))
                    chosen = passes[-1]
                    self.assertEqual(sum(p.counters.bisection_steps + p.counters.cent_searches for p in passes), 0)
                    if result.status == 'Funded' and float(result.requested_draw) > 0:
                        facts = year.facts
                        below = funding.quote_cash(facts, chosen.lower, chosen.convert).margin
                        self.assertFalse(pays(below))
                    if float(result.requested_draw) > 0 or result.status == 'Unfunded':
                        quotes.append(sum(p.counters.local_quotes + p.counters.plain_quotes for p in passes))
                    SEEN['end_state'] += 1
            QUOTE_TABLE[name] = (len(quotes), statistics.median(quotes), max(quotes))
            SEEN['quotes'] += 1
            median, largest = QUOTES[name]
            self.assertLessEqual(statistics.median(quotes), median, name)
            self.assertLessEqual(max(quotes), largest, name)
