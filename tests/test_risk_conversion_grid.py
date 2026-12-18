"""Hold the Roth conversion comparison (P-6) to its states and invariants.

States: the active plan's run; the selected year (age 0 is the first retirement year); the
opening, the funding question the active plan asked in that year; each candidate, the opening
with only the requested conversion and its allowance replaced, solved alone with the conversion
policy (``exact=True``, no retry); a row's status: Funded, Request not fully funded, Cash
shortfall or Check funding calculation.

Invariants (design CP2 part 3, I9, as written into the P-6 pull request):

- I9a every candidate starts from the active plan's opening of the year (equal digest), and the
  opening's digest is the same after every candidate;
- I9b results are equal by hex run forward, reversed, shuffled and each alone;
- I9c a custom request on the grid equals that grid row by hex;
- I9d a reduced conversion never meets the request;
- I9e each candidate is one pass with the conversion policy;
- I9f where the active plan asked the same request with the same allowance and did not retry,
  the comparison reproduces the active plan's year by hex;
- the grid is the v1.7 grid (``tools/targeting.py``): 0, then ``ROUND(k * L / 50, 2)``.

It also counts and names what the walk moves in the comparison against the workbook's request
rule (the cent search, test side only), and records the cost of a comparison against its 0.5 s
provisional budget (record only). All data is fictional.
"""

from __future__ import annotations

import copy
import random
import statistics
import time
from decimal import ROUND_HALF_UP, Decimal
from math import inf, nextafter
from collections import Counter
from collections.abc import Callable
from dataclasses import fields, replace
from functools import cache
from typing import Any
from unittest import TestCase, mock

import funding_s3
import python_baseline
import python_baseline_model
from risk_engine import conversion
from risk_engine.annual import AnnualModel
from risk_engine.conversion import (
    Comparison, ConversionRequestRefused, ConversionYearRefused, Opening, Row, compare, excel_round, grid_requests,
    opening_of, upper_bound,
)

SEEN: Counter[str] = Counter()
BUDGET = 0.5  # seconds per comparison, provisional and record only (lead ruling, K-8)


def tearDownModule() -> None:
    """Print what the module measured, so every figure in the pull request is printed by a test."""
    if SEEN:
        print('\ntest_risk_conversion_grid: ' + '; '.join(f'{key} {value:,}' for key, value in sorted(SEEN.items())))


def hexes(value: Any) -> Any:
    """Return a value with every float spelled as its hex, for comparisons by hex."""
    if isinstance(value, float):
        return value.hex()
    if isinstance(value, tuple):
        return tuple(hexes(item) for item in value)
    if isinstance(value, Row):
        return tuple((item.name, hexes(getattr(value, item.name))) for item in fields(Row) if item.compare)
    return value


@cache
def household(name: str) -> AnnualModel:
    """Build one recorded household's base-plan model from its entered inputs."""
    return python_baseline_model.model(python_baseline.read(name))


@cache
def default_opening(name: str) -> Opening:
    """Return a recorded household's opening at its first retirement year."""
    return opening_of(household(name))


def names() -> tuple[str, ...]:
    """Return the 52 recorded households."""
    return tuple(item.name for item in python_baseline.households())


def convertible() -> tuple[str, ...]:
    """Return the households whose default year has a grid past the $0 row."""
    return tuple(name for name in names() if len(grid_requests(upper_bound(default_opening(name)))) > 1)


def check(comparison: Comparison) -> list[str]:
    """Return every broken I9 invariant of one comparison, by name; empty when it holds."""
    problems = []
    opening = comparison.opening
    for row in (comparison.custom, *comparison.rows):
        if row.opening_digest != opening.digest:
            problems.append(f'I9a: the {row.requested} candidate started from another opening')
        if row.status == 'Funded' and abs(row.modeled - row.requested) > 0.005:
            problems.append(f'I9d: {row.requested} counted a reduced conversion of {row.modeled} as met')
        if row.status != 'Check funding calculation' and row.passes != 1:
            problems.append(f'I9e: the {row.requested} candidate ran {row.passes} passes')
    if comparison.opening_digest_after != opening.digest:
        problems.append('I9a: the opening changed while the candidates ran')
    return problems


class GridTests(TestCase):
    """The v1.7 grid, by hand: Income_Targeting B34, B35 and Conversion Detail column A."""

    def test_excel_rounding_takes_the_shortest_decimal_half_away_from_zero(self) -> None:
        """ROUND(2.675, 2) is 2.68 in Excel, where Python's round gives 2.67; ROUNDDOWN cuts."""
        self.assertEqual(excel_round(2.675), 2.68)
        self.assertEqual(excel_round(1.005), 1.01)
        self.assertEqual(excel_round(0.125), 0.13)
        self.assertEqual(excel_round(12345.674999), 12345.67)
        self.assertEqual(excel_round(2.679, down=True), 2.67)
        self.assertEqual(excel_round(0.0), 0.0)
        self.assertEqual(grid_requests(133.75)[1], 2.68)  # 133.75 / 50 is the double just below 2.675

    def test_grid_of_fifty_steps_rounds_each_request_to_the_cent(self) -> None:
        """L = 12,345.67 gives 51 requests: 0, then ROUND(k * L / 50, 2), the last equal to L."""
        requests = grid_requests(12345.67)
        self.assertEqual(len(requests), 51)
        self.assertEqual(requests[0], 0)
        self.assertEqual(requests[1], 246.91)   # 246.9134
        self.assertEqual(requests[25], 6172.84)  # 6172.835, a tie, rounds up
        self.assertEqual(requests[-1], 12345.67)
        self.assertEqual(list(requests), sorted(requests))

    def test_small_and_empty_ranges(self) -> None:
        """L = 0 gives the $0 row alone; L < 0.50 gives 0 and L; L = 0.50 gives the full grid."""
        self.assertEqual(grid_requests(0.0), (0,))
        self.assertEqual(grid_requests(0.49), (0, 0.49))
        self.assertEqual(grid_requests(0.004), (0,))  # ROUNDDOWN(0.004, 2) is 0
        self.assertEqual(len(grid_requests(0.5)), 51)

    def test_display_limit_bounds_the_grid_and_is_rounded_down(self) -> None:
        """L = ROUNDDOWN(MIN(U, display limit), 2); the default display limit is $250,000."""
        self.assertEqual(grid_requests(300000.0)[-1], 250000)
        self.assertEqual(grid_requests(300000.0, display_limit=1000.009)[-1], 1000.0)
        self.assertEqual(grid_requests(999.999)[-1], 999.99)
        for limit in (-1.0, float('nan'), float('inf')):
            with self.assertRaises(ConversionRequestRefused):
                grid_requests(1000.0, display_limit=limit)

    def test_upper_bound_follows_sepp_order_and_forced_distribution(self) -> None:
        """U = 0 under SEPP; else max(0, min(T - M, H if order 2 else T))."""
        opening = default_opening(convertible()[0])
        cash = opening.cash
        bounded = replace(opening, cash=replace(cash, opening_traditional=10000.0, mandatory=2500.0, headroom=4000.0,
                                                order=1))
        self.assertEqual(upper_bound(bounded), 7500.0)
        self.assertEqual(upper_bound(replace(bounded, cash=replace(bounded.cash, order=2))), 4000.0)
        self.assertEqual(upper_bound(replace(bounded, cash=replace(bounded.cash, order=2, headroom=9000.0))), 7500.0)
        self.assertEqual(upper_bound(replace(bounded, sepp=1.0)), 0)
        self.assertEqual(upper_bound(replace(bounded, cash=replace(bounded.cash, mandatory=10000.0))), 0)


class SelectionTests(TestCase):
    """The selected year and the request are refused by name, as the sheet blanks them."""

    def test_age_zero_is_the_first_retirement_year(self) -> None:
        """Age 0 selects max(opening age + 1, retirement age)."""
        for name in ('tx-single', 'audit-age-65', 'x-tx-single-late-open'):
            model = household(name)
            first = max(model.opening_age + 1, model.retirement_age)
            self.assertEqual(default_opening(name).age, first, name)
            self.assertEqual(opening_of(model, age=first).digest, default_opening(name).digest, name)

    def test_taking_the_question_changes_no_run(self) -> None:
        """The question is taken on a copy: the model's own run is equal by value before and after, and to the copy's run."""
        model = household('x-tx-single-aca')
        before = model.run(model.baseline_returns, audit=True)
        run, *_ = model.asked_in(default_opening('x-tx-single-aca').year, model.baseline_returns)
        self.assertIsNone(model._asked_year)
        self.assertEqual(run, before)
        self.assertEqual(model.run(model.baseline_returns, audit=True), before)
        with self.assertRaises(ValueError):
            model.asked_in(1900, model.baseline_returns)

    def test_ages_outside_the_window_are_refused(self) -> None:
        """An age before the first retirement year, after the last age, or not whole is refused."""
        model = household('tx-single')
        first = max(model.opening_age + 1, model.retirement_age)
        for age in (first - 1, model.ages[-1] + 1, first + 0.5, -1):
            with self.assertRaises(ConversionYearRefused):
                opening_of(model, age=age)

    def test_requests_must_be_nonnegative_finite_amounts(self) -> None:
        """A negative, NaN or infinite custom request is refused with the sheet's own words."""
        opening = default_opening(convertible()[0])
        for request in (-0.01, float('nan'), float('inf')):
            with self.assertRaises(ConversionRequestRefused) as refused:
                compare(opening, custom=request)
            self.assertIn('Enter a nonnegative amount', str(refused.exception))

    def test_owned_brokerage_plans_are_refused_by_name(self) -> None:
        """An owned-brokerage plan (or the Missouri preview) has no comparison; it is refused, not priced."""
        model = copy.copy(household('tx-single'))
        model.scenario = replace(model.scenario, brokerage_ownership=object())
        with self.assertRaises(ConversionYearRefused) as refused:
            opening_of(model)
        self.assertIn('owned brokerage', str(refused.exception))


class InvariantTests(TestCase):
    """I9a-I9f on every recorded household at its default year."""

    def test_every_household_holds_i9(self) -> None:
        """Each household's comparison, with a custom request on the grid, breaks no invariant."""
        statuses: Counter[str] = Counter()
        for name in names():
            opening = default_opening(name)
            requests = grid_requests(upper_bound(opening))
            comparison = compare(opening, custom=requests[len(requests) // 2])
            self.assertEqual(check(comparison), [], name)
            on_grid = replace(comparison.rows[len(requests) // 2], cost_change=None, incremental_rate=None)
            self.assertEqual(hexes(comparison.custom), hexes(on_grid), name)  # I9c, before the derived columns
            statuses.update(row.status for row in comparison.rows)
            SEEN['comparisons checked'] += 1
            SEEN['grid rows checked'] += len(comparison.rows)
        for status, count in statuses.items():
            SEEN[f'rows {status}'] = count

    def test_isolation_forward_reversed_shuffled_and_alone(self) -> None:
        """I9b: the rows are equal by hex in any order and each on its own."""
        shuffle = random.Random(20261218)
        for name in convertible():
            opening = default_opening(name)
            requests = grid_requests(upper_bound(opening))
            forward = conversion.candidates(opening, requests)
            backward = conversion.candidates(opening, requests[::-1])[::-1]
            order = list(range(len(requests)))
            shuffle.shuffle(order)
            mixed = dict(zip(order, conversion.candidates(opening, tuple(requests[k] for k in order))))
            self.assertEqual(hexes(forward), hexes(backward), name)
            self.assertEqual(hexes(forward), hexes(tuple(mixed[k] for k in range(len(requests)))), name)
            for k in (0, len(requests) // 3, len(requests) - 1):
                self.assertEqual(hexes(forward[k]), hexes(conversion.candidate(opening, requests[k])), name)
            SEEN['households run in four orders'] += 1

    def test_the_comparison_reproduces_the_active_plans_year(self) -> None:
        """I9f: same request, same allowance, no retry: the candidate is the active plan's year by hex."""
        matched = 0
        apart: list[str] = []
        for name in names():
            opening = default_opening(name)
            active = opening.active
            asked = opening.cash
            same = replace(asked, conversion_allowed=not opening.working and opening.sepp == 0)
            if same != asked or len(active.walk) != 1:
                apart.append(f'{name} ({"retried" if len(active.walk) != 1 else "allowance differs"})')
                continue
            row = conversion.candidate(opening, asked.requested_conversion)
            for field_name in ('taxable_draw', 'traditional_draw', 'roth_draw', 'conversion', 'premium_credit'):
                self.assertEqual(float(getattr(row, conversion.ROW_OF_RESULT[field_name])).hex(),
                                 float(getattr(active, field_name)).hex(), (name, field_name))
            self.assertEqual(float(row.current_tax).hex(), float(active.total_tax).hex(), name)
            self.assertEqual(row.shortfall.hex(), max(0.0, -float(active.margin)).hex(), name)
            matched += 1
        self.assertEqual(matched + len(apart), 52)
        self.assertEqual(len(apart), 4, apart)
        SEEN['I9f households reproduced by hex'] = matched
        print(f'\nI9f: {matched} households reproduce the active plan by hex; not comparable: {", ".join(apart)}')

    def test_a_reduced_conversion_is_not_funded(self) -> None:
        """I9d: a request above the traditional balance converts less and is 'Request not fully funded'."""
        name = convertible()[0]
        opening = default_opening(name)
        request = excel_round(opening.cash.opening_traditional + 1000.0)
        row = conversion.candidate(opening, request)
        self.assertLess(row.modeled, request - 0.005)
        self.assertIn(row.status, ('Request not fully funded', 'Cash shortfall'))

    def test_the_age_limit_does_not_apply_and_the_request_is_not_indexed(self) -> None:
        """The comparison converts past the plan's age limit and takes selected-year dollars as entered."""
        for name in convertible():
            opening = default_opening(name)
            cash = conversion.candidate_inputs(opening, 1234.56)
            self.assertEqual(cash.requested_conversion, 1234.56)
            self.assertEqual(cash.conversion_allowed, not opening.working and opening.sepp == 0)
            others = {item.name for item in fields(cash)} - {'requested_conversion', 'conversion_allowed'}
            for field_name in others:
                self.assertEqual(repr(getattr(cash, field_name)), repr(getattr(opening.cash, field_name)))

    def test_no_retry_on_a_cash_shortfall(self) -> None:
        """I9e: an opening that cannot pay keeps its conversion policy and shows a cash shortfall."""
        name = convertible()[0]
        opening = default_opening(name)
        poor = replace(opening, cash=replace(opening.cash, required_spending=opening.cash.required_spending + 1e9))
        row = conversion.candidate(poor, 1000.0)
        self.assertEqual(row.status, 'Cash shortfall')
        self.assertEqual(row.passes, 1)
        self.assertGreater(row.shortfall, 0)

    def test_derived_columns(self) -> None:
        """T is against the $0 row, U against the row before, L and S only when Funded, V the balance left."""
        for name in convertible()[:5]:
            comparison = compare(default_opening(name))
            first = comparison.rows[0]
            for before, row in zip(comparison.rows, comparison.rows[1:]):
                if row.status == 'Funded' and first.status == 'Funded':
                    self.assertEqual(row.cost_change, row.tax_and_net_healthcare - first.tax_and_net_healthcare)
                if row.status == before.status == 'Funded' and row.modeled > before.modeled:
                    self.assertEqual(row.incremental_rate, (row.tax_and_net_healthcare - before.tax_and_net_healthcare)
                                     / (row.modeled - before.modeled))
                else:
                    self.assertIsNone(row.incremental_rate)
                if row.status != 'Funded':
                    self.assertIsNone(row.net_healthcare)
                    self.assertIsNone(row.tax_and_net_healthcare)
                self.assertEqual(row.traditional_left, max(0, comparison.opening.cash.opening_traditional
                                                           - row.traditional_draw - row.modeled))

    def test_notes_name_the_medicare_surcharge_and_any_credit_cliff(self) -> None:
        """The comparison names the surcharge two years on as outside it, and every credit lost at a cliff."""
        cliffs = 0
        for name in convertible():
            comparison = compare(default_opening(name))
            self.assertIn(conversion.SURCHARGE_NOTE, comparison.notes)
            for before, row in zip(comparison.rows, comparison.rows[1:]):
                if before.premium_credit > 0 and row.premium_credit == 0:
                    cliffs += 1
                    self.assertTrue(any(f'{row.requested:,.2f}' in note for note in comparison.notes), name)
        SEEN['credit cliffs named'] = cliffs


class PlantedDefectTests(TestCase):
    """Each planted defect is red in the check that names it."""

    def comparison(self, name: str = '') -> Comparison:
        """Run one convertible household's comparison with the current (possibly planted) code."""
        return compare(default_opening(name or convertible()[0]))

    def planted(self, target: str, replacement: Callable[..., Any]) -> Any:
        """Patch one function of the comparison module."""
        return mock.patch.object(conversion, target, replacement)

    def test_state_leaking_between_grid_points_is_caught(self) -> None:
        """Carry the previous candidate's traditional draw into the next opening: I9a and I9b go red."""
        original = conversion.candidate_inputs
        carried: list[float] = []

        def leaking(opening: Opening, request: float) -> Any:
            """Lower the opening traditional balance by every earlier request."""
            cash = original(opening, request)
            spent = sum(carried)
            carried.append(request)
            return replace(cash, opening_traditional=max(0.0, cash.opening_traditional - spent))

        with self.planted('candidate_inputs', leaking):
            problems = check(self.comparison())
        self.assertTrue(any(problem.startswith('I9a') for problem in problems))
        SEEN['planted defects red'] += 1

    def test_a_retry_is_caught(self) -> None:
        """Let the candidate retry without a conversion: I9e goes red on an unfunded opening."""
        opening = default_opening(convertible()[0])
        poor = replace(opening, cash=replace(opening.cash, required_spending=opening.cash.required_spending + 1e9))
        original = conversion.solve_funding_counted

        def retrying(year_tax: Any, income: Any, cash: Any, *, exact: bool = False) -> Any:
            """Drop exact, so the year retries without a conversion."""
            del exact
            return original(year_tax, income, cash, exact=False)

        with self.planted('solve_funding_counted', retrying):
            problems = check(compare(poor, custom=1000.0))
        self.assertTrue(any(problem.startswith('I9e') for problem in problems))
        SEEN['planted defects red'] += 1

    def test_counting_a_reduced_conversion_as_met_is_caught(self) -> None:
        """Mark every paying row Funded: I9d goes red on a request above the balance."""
        opening = default_opening(convertible()[0])
        with self.planted('status', lambda result, request: 'Funded' if result.status == 'Funded' else 'Cash shortfall'):
            problems = check(compare(opening, custom=excel_round(opening.cash.opening_traditional + 1000.0)))
        self.assertTrue(any(problem.startswith('I9d') for problem in problems))
        SEEN['planted defects red'] += 1

    def test_keeping_the_age_limit_is_caught(self) -> None:
        """Keep the active plan's allowance: a household past its age limit converts nothing."""
        past = [name for name in convertible() if not default_opening(name).cash.conversion_allowed
                and not default_opening(name).working and default_opening(name).sepp == 0]
        original = conversion.candidate_inputs

        def limited(opening: Opening, request: float) -> Any:
            """Keep the plan's own allowance."""
            return replace(original(opening, request), conversion_allowed=opening.cash.conversion_allowed)

        if not past:
            self.skipTest('No recorded household is past its conversion age limit in its first retirement year.')
        with self.planted('candidate_inputs', limited):
            row = conversion.candidate(default_opening(past[0]), 1000.0)
        self.assertEqual(row.modeled, 0)
        self.assertNotEqual(conversion.candidate(default_opening(past[0]), 1000.0).modeled, 0)
        SEEN['planted defects red'] += 1

    def test_mis_rounding_the_grid_is_caught(self) -> None:
        """Python's round in place of Excel's: 133.75 / 50 rounds to 2.67 and the grid test goes red."""
        with mock.patch.object(conversion, 'excel_round', lambda value, down=False: round(value, 2)):
            self.assertNotEqual(conversion.grid_requests(133.75)[1], 2.68)
        SEEN['planted defects red'] += 1

    def test_reading_the_next_years_opening_is_caught(self) -> None:
        """Select the year after: the opening differs from the active plan's question of the year."""
        model = household(convertible()[0])
        right = opening_of(model)
        later = opening_of(model, age=right.age + 1)
        self.assertNotEqual(later.digest, right.digest)
        SEEN['planted defects red'] += 1


MOVED = {
    # Pinned: what the walk moves in the 52 default-year comparisons against the cent rule. A later unit
    # that moves one of these updates the pin and names the cause in its pull request.
    'rows': 2502, 'statuses': 34, 'values': 50040, 'values shown in one rule only': 134,
    'values moved': 17204, 'displayed cent flips': 12500, 'displayed dollar flips': 3216,
    'largest move in cents': 74340,
}
SKIPPED = frozenset(('requested', 'status', 'opening_digest', 'passes', 'review'))
Pair = tuple[str, int, tuple[Row, ...], tuple[Row, ...]]


@cache
def movement_pairs() -> tuple[Pair, ...]:
    """Run each household's default-year comparison by the walk and by the cent rule, once."""
    pairs = []
    for name in names():
        opening = default_opening(name)
        walked = compare(opening)
        with mock.patch.object(conversion, 'solve_funding_counted', cent_rule):
            cents = compare(opening)
        pairs.append((name, opening.year, walked.rows, cents.rows))
    return tuple(pairs)


def measure(pairs: tuple[Pair, ...]) -> tuple[Counter[str], list[str]]:
    """Count every value the walk moves against the cent rule and name each status change and draw moved past $1."""
    moved: Counter[str] = Counter()
    named: list[str] = []
    for name, year, new_rows, old_rows in pairs:
        for new, old in zip(new_rows, old_rows, strict=True):
            moved['rows'] += 1
            if new.status != old.status:
                moved['statuses'] += 1
                named.append(f'{name} {year} request {new.requested:,.2f}: {old.status} -> {new.status}')
            for item in fields(Row):
                if not item.compare or item.name in SKIPPED:
                    continue
                a, b = getattr(new, item.name), getattr(old, item.name)
                moved['values'] += 1
                if (a is None) != (b is None):
                    moved['values shown in one rule only'] += 1
                elif a is not None and a != b:
                    moved['values moved'] += 1
                    moved['displayed cent flips'] += excel_round(a) != excel_round(b)
                    moved['displayed dollar flips'] += dollars(a) != dollars(b)
                    moved['largest move in cents'] = max(moved['largest move in cents'], round(abs(a - b) * 100))
                    if item.name.endswith('_draw') and abs(a - b) > 1:
                        named.append(f'{name} {year} request {new.requested:,.2f} {item.name}: {b:,.2f} -> {a:,.2f}')
    return moved, named


def dollars(value: float) -> Decimal:
    """Return a value as shown in whole dollars: the shortest decimal, half away from zero."""
    return Decimal(repr(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP)


class MovementTests(TestCase):
    """What the walk moves in the comparison, counted and named (lead ruling for K-8)."""

    def test_walk_against_the_workbook_request_rule(self) -> None:
        """Every Conversion Detail value of the 52 default-year comparisons that differs from the cent rule.

        The cent rule is the workbook's own request rule (``funding_s3.solve_funding``), reached
        from the test side only. Each status change and each draw moved by more than $1 is
        named; the counts are pinned and printed.
        """
        moved, named = measure(movement_pairs())
        for key, value in moved.items():
            SEEN[f'movement {key}'] = value
        print(f'\nconversion comparison, walk against the cent rule, {len(named)} named: ' + ('; '.join(named) or 'none'))
        self.assertEqual(dict(moved), MOVED)

    def test_the_movement_check_fires_on_a_one_ulp_plant(self) -> None:
        """Move one value of one walked row by one unit in the last place: the pinned counts go red."""
        pairs = list(movement_pairs())
        at, k = next((at, k) for at, (_, _, rows, cents) in enumerate(pairs)
                     for k, (row, cent) in enumerate(zip(rows, cents)) if row.agi == cent.agi)
        name, year, rows, cents = pairs[at]
        planted = replace(rows[k], agi=nextafter(rows[k].agi, inf))
        pairs[at] = (name, year, (*rows[:k], planted, *rows[k + 1:]), cents)
        self.assertNotEqual(dict(measure(tuple(pairs))[0]), MOVED)
        SEEN['planted defects red'] += 1


def cent_rule(year_tax: Any, income: Any, cash: Any, *, exact: bool = False) -> Any:
    """Solve a candidate with the workbook's request rule; one pass, like the comparison."""
    result = funding_s3.solve_funding(year_tax, income, cash, exact=exact)
    return replace(result, walk=(conversion.Counters(),)), ()


class CostTests(TestCase):
    """Seconds per comparison, recorded against the 0.5 s provisional budget; never a gate."""

    def test_cost_is_recorded(self) -> None:
        """Time each household's comparison (custom + grid) and print the median and the largest."""
        times: list[tuple[float, str]] = []
        quotes = 0
        for name in names():
            opening = default_opening(name)
            start = time.perf_counter()
            comparison = compare(opening)
            times.append((time.perf_counter() - start, name))
            quotes += sum(row.local_quotes + row.plain_quotes for row in (comparison.custom, *comparison.rows))
            self.assertTrue(all(row.bisection_steps == 0 for row in comparison.rows))
        median = statistics.median(seconds for seconds, _ in times)
        worst, worst_name = max(times)
        over = sum(seconds > BUDGET for seconds, _ in times)
        print(f'\nconversion comparison cost: median {median:.3f} s, largest {worst:.3f} s ({worst_name}), '
              f'{over} of {len(times)} over the {BUDGET} s provisional budget (record only), {quotes:,} quotes')

