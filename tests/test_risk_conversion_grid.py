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
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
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
from risk_engine.funding import solve_funding
from risk_engine.money_cap import MONEY_CAP, InputAboveCap
from risk_engine.conversion import (
    Comparison, ConversionRequestRefused, ConversionYearRefused, Opening, Row, compare, excel_round, grid_requests,
    opening_of, upper_bound,
)

SEEN: Counter[str] = Counter()
# ROUND(x, 2) as LibreOffice Calc gave it (r7/p6-council/check.xlsx, 2026-12-18): k * L / 50 for
# (L, k) = (142,500.05, 45), (84,644.15, 45), (138,181.05, 15); the 17-digit form would give .04, .73, .31.
CALC_ROUNDS = {128250.04499999998: 128250.05, 76179.73499999999: 76179.74, 41454.314999999995: 41454.32}
# x-ks-joint-survivor-health's grid rows 26 to 50 on L = 176,075 (Calc's ROUNDDOWN); the 17-digit
# rule gave L = 176,074.99 and each of these one cent lower.
KS_MOVED = {
    26: 91559.00, 27: 95080.50, 28: 98602.00, 29: 102123.50, 30: 105645.00, 31: 109166.50, 32: 112688.00,
    33: 116209.50, 34: 119731.00, 35: 123252.50, 36: 126774.00, 37: 130295.50, 38: 133817.00, 39: 137338.50,
    40: 140860.00, 41: 144381.50, 42: 147903.00, 43: 151424.50, 44: 154946.00, 45: 158467.50, 46: 161989.00,
    47: 165510.50, 48: 169032.00, 49: 172553.50, 50: 176075.00,
}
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


@cache
def audited_run(name: str) -> dict[int, Any]:
    """Return a recorded household's own audited run, by age: (year, audit row, previous audit row)."""
    model = household(name)
    run = model.run(model.baseline_returns, audit=True)
    before: Any = None
    rows = {}
    for row in run.years:
        rows[row.age] = (row.year, row.audit, before)
        before = row.audit
    return rows


def opening_problems(model: AnnualModel, opening: Opening, age: int) -> list[str]:
    """Return every way an opening differs from the audit row of the age asked, by Income_Targeting cell; empty when none.

    B8 year, B9 age, B10 opening traditional (Projection BE of the year before, when the run has
    one), B11 forced distributions (Projection T), B12 cash income (Cash_Flow AB), B13 required
    spending (Cash_Flow D), B14 tax payable (Cash_Flow F), B15 HSA payment (Cash_Flow E), B16 and
    B17 the active plan's conversion and tax (Projection AA, AV), B32 gross healthcare (Healthcare P).
    """
    name = next(item for item in names() if household(item) is model)
    year, audit, before = audited_run(name)[age]
    projection, cash_flow = audit['Projection'], audit['Cash_Flow']
    pairs = {
        'B8 year': (opening.year, year), 'B9 age': (opening.age, age),
        'B11 forced distributions': (opening.cash.mandatory, projection['T']),
        'B12 cash income': (opening.cash.cash_income, cash_flow['AB']),
        'B13 required spending': (opening.cash.required_spending, cash_flow['D']),
        'B14 tax payable': (opening.cash.opening_tax_payable, cash_flow['F']),
        'B15 HSA payment': (opening.cash.hsa_paid, cash_flow['E']),
        'B16 active conversion': (opening.active.conversion, projection['AA']),
        'B17 active tax': (float(opening.active.total_tax), projection['AV']),
        'B32 gross healthcare': (opening.gross_healthcare, audit['Healthcare']['P']),
    }
    if before is not None:
        pairs['B10 opening traditional'] = (opening.cash.opening_traditional, before['Projection']['BE'])
    return [f'{cell}: {mine!r} against {audited!r}' for cell, (mine, audited) in pairs.items() if mine != audited]


@cache
def default_comparison(name: str) -> Comparison:
    """Return a recorded household's default-year comparison with no custom request."""
    return compare(default_opening(name))


def column_problems(comparison: Comparison) -> list[str]:
    """Return every Conversion Detail value (columns B, D to S and V) that differs from its own formula; empty when none.

    Each value is recomputed by the workbook's formula from a direct ``solve_funding`` of the same
    request (the plain solver, not the counted one the module calls): B = AA, D = AK, E = AK + AG +
    MAX(0, N - AI), F = E / poverty line, G = AI, H = V, I = W, J = Y, K = credit, L = gross
    healthcare - K when Funded, M = AN + AO, N = AQ (AMT), O = AP (NIIT), P = AT, Q = AV, R =
    MAX(0, -margin), S = Q + L when Funded, V = MAX(0, opening traditional - I - B).
    """
    opening = comparison.opening
    problems = []
    for row in comparison.rows:
        if row.status == 'Check funding calculation':
            continue
        result = solve_funding(opening.year_tax, opening.income, conversion.candidate_inputs(opening, row.requested),
                               exact=True)
        tax = result.tax
        magi = tax.agi + opening.income.tax_exempt_interest + max(0.0, opening.income.social_security - tax.taxable_ss)
        funded = row.status == 'Funded'
        net = opening.gross_healthcare - result.premium_credit
        expected = {
            'B modeled': result.conversion, 'D agi': tax.agi, 'G taxable_ss': tax.taxable_ss,
            'H taxable_draw': result.taxable_draw, 'I traditional_draw': result.traditional_draw,
            'J roth_draw': result.roth_draw, 'K premium_credit': result.premium_credit,
            'L net_healthcare': net if funded else None,
            'M federal_regular': tax.federal_ordinary + tax.federal_gains, 'N amt': tax.amt, 'O niit': tax.niit,
            'P state_tax': tax.state_income_tax, 'Q current_tax': float(result.total_tax),
            'R shortfall': max(0.0, -float(result.margin)),
            'S tax_and_net_healthcare': float(result.total_tax) + net if funded else None,
            'V traditional_left': max(0.0, opening.cash.opening_traditional - result.traditional_draw
                                      - result.conversion),
        }
        for column, value in expected.items():
            if getattr(row, column.split(' ')[1]) != value:
                problems.append(f'{row.requested:,.2f} {column}: {getattr(row, column.split(" ")[1])!r} against {value!r}')
        if abs(row.aca_magi - magi) > 1e-9 * max(1.0, abs(magi)):
            problems.append(f'{row.requested:,.2f} E aca_magi: {row.aca_magi!r} against {magi!r}')
        fpl = opening.cash.aca_fpl
        ratio = row.aca_magi / fpl if fpl > 0 else None
        if row.poverty_ratio != ratio:
            problems.append(f'{row.requested:,.2f} F poverty_ratio: {row.poverty_ratio!r} against {ratio!r}')
    return problems


def summary_problems(comparison: Comparison, audit: Any) -> list[str]:
    """Return every Income_Targeting row 24 to 29 that differs from its formula; empty when none.

    Column B is the active plan's audit row (Projection AA, AV, Z and V + W + Y; Healthcare R and
    AV + MAX(0, P - R)); column C is the custom row (Q + gross healthcare - K for row 27); column
    D is C - B only when both are Funded, and blank otherwise.
    """
    projection, health = audit['Projection'], audit['Healthcare']
    custom = comparison.custom
    shown = custom.status not in ('Check funding calculation',)
    active = (projection['AA'], projection['AV'], health['R'], projection['AV'] + max(0.0, health['P'] - health['R']),
              projection['Z'], projection['V'] + projection['W'] + projection['Y'])
    asked = (custom.modeled, custom.current_tax, custom.premium_credit,
             custom.current_tax + comparison.opening.gross_healthcare - custom.premium_credit if shown else None,
             custom.shortfall, custom.taxable_draw + custom.traditional_draw + custom.roth_draw if shown else None)
    both = comparison.opening.active.status == 'Funded' and custom.status == 'Funded'
    problems = []
    for number, (line, now, requested) in enumerate(zip(comparison.summary, active, asked), start=24):
        change = requested - now if both else None
        if line[1:] != (now, requested, change):
            problems.append(f'row {number} {line[0]}: {line[1:]!r} against {(now, requested, change)!r}')
    return problems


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

    def test_excel_rounding_takes_fifteen_digits_half_away_from_zero(self) -> None:
        """ROUND(2.675, 2) is 2.68 in the sheet, where Python's round gives 2.67; ROUNDDOWN cuts; both on 15 digits."""
        self.assertEqual(excel_round(2.675), 2.68)
        self.assertEqual(excel_round(1.005), 1.01)
        self.assertEqual(excel_round(0.125), 0.13)
        self.assertEqual(excel_round(12345.674999), 12345.67)
        self.assertEqual(excel_round(2.679, down=True), 2.67)
        self.assertEqual(excel_round(0.0), 0.0)
        self.assertEqual(grid_requests(133.75)[1], 2.68)  # 133.75 / 50 is the double just below 2.675
        # Measured in LibreOffice Calc (r7/p6-council/check.xlsx): each double sits just below a tie whose
        # shortest form keeps 17 digits; Calc rounds the 15-digit form, up.
        for value, cents in CALC_ROUNDS.items():
            self.assertEqual(excel_round(value), cents, repr(value))
        self.assertEqual(excel_round(176074.99999999997, down=True), 176075.0)  # ROUNDDOWN, measured in Calc

    def test_the_grid_of_x_ks_joint_survivor_health(self) -> None:
        """Its bound 176,074.99999999997 gives L = 176,075 in Calc, so 25 requests end in .00 or .50, not .99 or .49."""
        opening = default_opening('x-ks-joint-survivor-health')
        self.assertEqual(upper_bound(opening), 176074.99999999997)
        requests = grid_requests(upper_bound(opening))
        self.assertEqual(requests[-1], 176075.0)
        self.assertEqual({k: requests[k] for k in KS_MOVED}, KS_MOVED)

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
        """An age before the first retirement year, after the last age, not whole, not finite or a truth value is refused."""
        model = household('tx-single')
        first = max(model.opening_age + 1, model.retirement_age)
        for age in (first - 1, model.ages[-1] + 1, first + 0.5, -1, inf, -inf, float('nan'), True, '65'):
            with self.assertRaises(ConversionYearRefused, msg=repr(age)):
                opening_of(model, age=age)  # type: ignore[arg-type]

    def test_requests_must_be_nonnegative_finite_amounts(self) -> None:
        """A negative, NaN, infinite or truth-value custom request is refused with the sheet's own words."""
        opening = default_opening(convertible()[0])
        for request in (-0.01, float('nan'), float('inf'), True):
            with self.assertRaises(ConversionRequestRefused) as refused:
                compare(opening, custom=request)
            self.assertIn('Enter a nonnegative amount', str(refused.exception))

    def test_requests_and_display_limits_above_the_money_cap_are_refused(self) -> None:
        """B21 and B36 are typed money inputs: above $1e12 each is InputAboveCap (owner ruling, round 3, item 2)."""
        opening = default_opening('x-tx-single-aca')
        for amount in (nextafter(MONEY_CAP, inf), 2e12, 1e300):
            with self.assertRaises(InputAboveCap, msg=amount) as refused:
                conversion.candidate(opening, amount)
            self.assertIn('Income_Targeting!B21', str(refused.exception))
            with self.assertRaises(InputAboveCap, msg=amount) as refused:
                grid_requests(1000.0, display_limit=amount)
            self.assertIn('Income_Targeting!B36', str(refused.exception))
        self.assertEqual(conversion.candidate(opening, MONEY_CAP).requested, MONEY_CAP)  # exactly the cap is admitted
        self.assertEqual(grid_requests(1000.0, display_limit=MONEY_CAP)[-1], 1000.0)

    def test_the_opening_is_the_selected_years_own_question(self) -> None:
        """The opening's age, year and question facts are those of the audit row for the age asked (Income_Targeting B8 to B17).

        The audit row comes from a separate run of the plan, found by its own age, so a wrong period or a
        question taken from another year is red here.
        """
        checked = 0
        for name in names():
            model = household(name)
            first = max(model.opening_age + 1, model.retirement_age)
            for age in sorted({first, min(first + 3, model.ages[-1])}):
                self.assertEqual(opening_problems(model, opening_of(model, age=age), age), [], (name, age))
                checked += 1
        SEEN['openings checked against the audit row'] = checked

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


def untaxed_income_opening() -> Opening:
    """Return x-tx-single-aca's opening with $4,000 of tax-exempt interest added, so ACA MAGI exceeds AGI (fictional)."""
    opening = default_opening('x-tx-single-aca')
    return replace(opening, income=replace(opening.income, tax_exempt_interest=4000.0))


def status_problems() -> list[str]:
    """Return every miss of the half-cent rule on a built result; empty when none.

    A conversion within $0.005 of the request meets it (v1.7 ``_status``: ``ABS(AA - A) > 0.005``).
    """
    opening = default_opening('x-tx-single-aca')
    result = solve_funding(opening.year_tax, opening.income, conversion.candidate_inputs(opening, 0.0), exact=True)
    expected = {0.0: 'Funded', 0.005: 'Funded', nextafter(0.005, inf): 'Request not fully funded',
                0.006: 'Request not fully funded', 0.49: 'Request not fully funded'}
    problems = [f'{request!r}: {conversion.status(result, request)}' for request, status in expected.items()
                if conversion.status(result, request) != status]
    for name, status in (('Unfunded', 'Cash shortfall'), ('Check funding convergence', 'Check funding calculation')):
        if conversion.status(replace(result, status=name), 0.0) != status:
            problems.append(f'{name} -> {conversion.status(replace(result, status=name), 0.0)}')
    return problems


def summaries(opening: Opening) -> list[Comparison]:
    """Return an opening's summary against three custom requests: the active plan's own, $0, and one above the balance."""
    built = []
    for request in (opening.cash.requested_conversion, 0.0, excel_round(opening.cash.opening_traditional + 1000.0)):
        custom = conversion.candidate(opening, request)
        built.append(Comparison(opening, custom, (), conversion._summary(opening, custom), (), opening.digest))
    return built


class ColumnTests(TestCase):
    """Which result feeds each Conversion Detail column, and the Income_Targeting summary rows 24 to 29."""

    def test_every_column_follows_its_formula(self) -> None:
        """Columns B, D to S and V of every priced row, in all 52 households, against a direct solve of the request."""
        seen: Counter[str] = Counter()
        for name in names():
            comparison = default_comparison(name)
            self.assertEqual(column_problems(comparison), [], name)
            seen.update(row.status for row in comparison.rows)
        for status in ('Funded', 'Request not fully funded', 'Cash shortfall'):
            self.assertGreater(seen[status], 0, status)
        SEEN['rows checked column by column'] = sum(seen.values())

    def test_aca_magi_and_poverty_ratio_count_untaxed_income(self) -> None:
        """E adds tax-exempt interest and untaxed Social Security to AGI; F divides E, not AGI, by the poverty line."""
        comparison = compare(untaxed_income_opening())
        self.assertGreater(comparison.opening.cash.aca_fpl, 0)
        self.assertEqual(column_problems(comparison), [])
        for row in comparison.rows:
            self.assertGreater(row.aca_magi, row.agi + 3999.99)

    def test_net_healthcare_is_blank_unless_funded(self) -> None:
        """L and S are blank on every row that is not Funded, in all 52 households."""
        blank = 0
        for name in names():
            for row in default_comparison(name).rows:
                if row.status != 'Funded':
                    self.assertIsNone(row.net_healthcare, (name, row.requested))
                    self.assertIsNone(row.tax_and_net_healthcare, (name, row.requested))
                    blank += 1
        self.assertGreater(blank, 0)
        SEEN['rows not Funded, L and S blank'] = blank

    def test_the_half_cent_rule(self) -> None:
        """A conversion $0.005 short meets the request; the next double above does not."""
        self.assertEqual(status_problems(), [])

    def test_summary_follows_the_active_plans_audit_row(self) -> None:
        """Rows 24 to 29: B from the active plan's audit row, C from the custom row, D only when both are Funded."""
        cases: Counter[str] = Counter()
        for name in names():
            opening = default_opening(name)
            year, audit, _ = audited_run(name)[opening.age]
            self.assertEqual(year, opening.year)
            for comparison in summaries(opening):
                self.assertEqual(summary_problems(comparison, audit), [], name)
                both = opening.active.status == 'Funded' and comparison.custom.status == 'Funded'
                cases['both Funded' if both else 'not both Funded'] += 1
        self.assertGreater(cases['both Funded'], 0)
        self.assertGreater(cases['not both Funded'], 0)
        for case, count in cases.items():
            SEEN[f'summaries checked, {case}'] = count

    def test_summary_net_healthcare_is_never_negative(self) -> None:
        """Row 27 uses Healthcare S, MAX(0, P - R): a credit above gross healthcare adds nothing (fictional opening)."""
        opening = default_opening('x-tx-single-aca')
        self.assertGreater(opening.active.premium_credit, 0)
        cheap = replace(opening, gross_healthcare=0.0)
        line = conversion._summary(cheap, conversion.candidate(cheap, 0.0))[3]
        self.assertEqual(line[1], float(opening.active.total_tax))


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

    def test_rounding_the_seventeen_digit_form_is_caught(self) -> None:
        """Round the shortest (17-digit) decimal form, as P-6 first did: the Calc cases and the 25 pinned requests go red."""
        def shortest(value: float, *, down: bool = False) -> float:
            """Round ``Decimal(repr(value))`` to the cent."""
            return float(Decimal(repr(value)).quantize(Decimal('0.01'), rounding=ROUND_DOWN if down else ROUND_HALF_UP))

        with mock.patch.object(conversion, 'excel_round', shortest):
            requests = conversion.grid_requests(upper_bound(default_opening('x-ks-joint-survivor-health')))
            self.assertEqual(sum(requests[k] != KS_MOVED[k] for k in KS_MOVED), 25)
            self.assertEqual(sum(conversion.excel_round(value) != cents for value, cents in CALC_ROUNDS.items()), 3)
        SEEN['planted defects red'] += 1

    def test_mis_rounding_the_grid_is_caught(self) -> None:
        """Python's round in place of Excel's: 133.75 / 50 rounds to 2.67 and the grid test goes red."""
        with mock.patch.object(conversion, 'excel_round', lambda value, down=False: round(value, 2)):
            self.assertNotEqual(conversion.grid_requests(133.75)[1], 2.68)
        SEEN['planted defects red'] += 1

    def test_reading_the_next_years_question_is_caught(self) -> None:
        """Take the question the plan asked in the year after: the opening check against the audit row goes red."""
        original = AnnualModel.asked_in

        def next_year(model: AnnualModel, year: int, returns: Any) -> Any:
            """Ask for the year after the one selected."""
            return original(model, year + 1, returns)

        model = household('x-tx-single-aca')
        age = default_opening('x-tx-single-aca').age
        self.assertEqual(opening_problems(model, opening_of(model, age=age), age), [])
        with mock.patch.object(AnnualModel, 'asked_in', next_year):
            planted = opening_of(model, age=age)
        problems = opening_problems(model, planted, age)
        self.assertTrue(any(problem.startswith('B13') for problem in problems), problems)
        SEEN['planted defects red'] += 1

    def test_selecting_the_wrong_period_is_caught(self) -> None:
        """Select the period one year past the age asked: the opening's age and year go red against the audit row."""
        original = conversion._period

        def off_by_one(model: Any, age: int) -> Any:
            """Return the period of the age after the one asked."""
            return original(model, age + 1)

        model = household('x-tx-single-aca')
        age = default_opening('x-tx-single-aca').age
        with mock.patch.object(conversion, '_period', off_by_one):
            planted = opening_of(model, age=age)
        problems = opening_problems(model, planted, age)
        self.assertTrue(any(problem.startswith('B8 year') for problem in problems), problems)
        self.assertTrue(any(problem.startswith('B9 age') for problem in problems), problems)
        SEEN['planted defects red'] += 1

    def test_column_and_summary_faults_are_caught(self) -> None:
        """Each planted mapping fault is red in the column, summary or status check (council plants, round 7)."""
        original = conversion.candidate

        def row_plant(change: Callable[[Row], Row]) -> Any:
            """Patch ``candidate`` so every row passes through ``change``."""
            return mock.patch.object(conversion, 'candidate', lambda opening, request: change(original(opening, request)))

        def amt_niit(row: Row) -> Row:
            """Swap columns N and O."""
            return replace(row, amt=row.niit, niit=row.amt)

        def ratio_from_agi(row: Row) -> Row:
            """Compute column F from AGI."""
            fpl = untaxed_income_opening().cash.aca_fpl
            return row if row.agi is None else replace(row, poverty_ratio=row.agi / fpl)

        def gross_plus_one(row: Row) -> Row:
            """Add $1 to net healthcare and its sum."""
            if row.net_healthcare is None:
                return row
            return replace(row, net_healthcare=row.net_healthcare + 1, tax_and_net_healthcare=row.tax_and_net_healthcare + 1)

        def shown_when_short(row: Row) -> Row:
            """Show L and S on every row with values."""
            if row.status in ('Funded', 'Check funding calculation'):
                return row
            net = default_opening(name).gross_healthcare - row.premium_credit
            return replace(row, net_healthcare=net, tax_and_net_healthcare=row.current_tax + net)

        name = next(name for name in names() if any(row.amt != row.niit for row in default_comparison(name).rows)
                    and any(row.status not in ('Funded', 'Check funding calculation')
                            for row in default_comparison(name).rows))
        red = 0
        for plant, opening in ((amt_niit, default_opening(name)), (ratio_from_agi, untaxed_income_opening()),
                               (gross_plus_one, default_opening(name)), (shown_when_short, default_opening(name))):
            with row_plant(plant):
                planted = compare(opening)
            self.assertNotEqual(column_problems(planted), [], plant.__name__)
            red += 1
        summary = conversion._summary
        opening = default_opening('x-tx-single-aca')  # an active plan with a premium credit
        audit = audited_run('x-tx-single-aca')[opening.age][1]

        def no_credit(opening: Opening, custom: Row) -> Any:
            """Set the active plan's credit to 0 in the summary."""
            return summary(replace(opening, active=replace(opening.active, premium_credit=0.0)), custom)

        def change_always(opening: Opening, custom: Row) -> Any:
            """Show the change column whatever the statuses."""
            return tuple((label, now, asked, None if asked is None else asked - now)
                         for label, now, asked, _ in summary(opening, custom))

        with mock.patch.object(conversion, '_summary', no_credit):
            self.assertTrue(any(summary_problems(item, audit) for item in summaries(opening)))
        with mock.patch.object(conversion, '_summary', change_always):
            self.assertTrue(any(summary_problems(item, audit) for item in summaries(opening)))
        short = next(name for name in names() if default_opening(name).active.status == 'Unfunded')

        def no_shortfall(opening: Opening, custom: Row) -> Any:
            """Set the active plan's cash shortfall to 0 in the summary."""
            return summary(replace(opening, active=replace(opening.active, margin=0.0)), custom)

        with mock.patch.object(conversion, '_summary', no_shortfall):
            self.assertTrue(any(summary_problems(item, audited_run(short)[default_opening(short).age][1])
                                for item in summaries(default_opening(short))))
        with mock.patch.object(conversion, 'MET', 0.50):
            self.assertNotEqual(status_problems(), [])
        red += 4
        SEEN['planted defects red'] += red


MOVED = {
    # Pinned: what the walk moves in the 52 default-year comparisons against the cent rule. A later unit
    # that moves one of these updates the pin and names the cause in its pull request. Council round 7:
    # rounding on 15 significant digits (as Calc does) moved the displayed cent flips from 12,500 to
    # 12,496 (the counter's own rounding; no grid value moved count) and changed 25 grid requests of
    # x-ks-joint-survivor-health (KS_MOVED); no other count moved. OR-1 (the Oregon Department of Revenue
    # basis) changed both rules' Oregon rows alike, and the walk's difference from the cent rule there: statuses
    # 34 -> 33, values shown in one rule only 134 -> 130, values moved 17,204 -> 17,178, displayed cent flips
    # 12,496 -> 12,460, dollar flips 3,216 -> 2,967, largest move 74,340 -> 73,402 cents. OR-2 (whole-dollar
    # chart bases) moved only the displayed flips: cent flips 12,460 -> 12,447, dollar flips 2,967 -> 3,151.
    'rows': 2502, 'statuses': 33, 'values': 50040, 'values shown in one rule only': 130,
    'values moved': 17178, 'displayed cent flips': 12447, 'displayed dollar flips': 3151,
    'largest move in cents': 73402,
}
SKIPPED = frozenset(('requested', 'status', 'opening_digest', 'passes', 'review'))
Pair = tuple[str, int, tuple[Row, ...], tuple[Row, ...]]


@cache
def movement_pairs() -> tuple[Pair, ...]:
    """Run each household's default-year comparison by the walk and by the cent rule, once."""
    pairs = []
    for name in names():
        opening = default_opening(name)
        walked = default_comparison(name)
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
    """Return a value as shown in whole dollars: its 15-digit form, half away from zero, as ``excel_round`` takes cents."""
    return Decimal(f'{value:.15g}').quantize(Decimal(1), rounding=ROUND_HALF_UP)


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

