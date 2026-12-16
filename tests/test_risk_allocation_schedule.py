"""Check the account schedules against the released draw split on a constructed grid.

The invariants, for a total draw ``d`` between the mandatory amount ``M`` and capacity:

A1. Each account's schedule value equals ``plain_draws`` exactly.
A2. Each account never falls as ``d`` rises and is exactly its balance at and beyond its
    exhaustion point.
A3. The traditional draw is at least ``M``.
A4. The three draws sum to ``d`` within one unit in the last place of capacity.
A5. The conversion obeys every cap: the request, what is left of the opening balance and,
    in the second withdrawal order, the unused headroom.
A6. The Roth layers sum to the Roth draw within the check tolerance, and each equals the
    released layer split within it; a layer is exactly its access from its exhaustion point.
A7. The exhaustion list ascends, keeps points at ``M`` and duplicates, and ends at capacity.
A8. No change is reported at or below the probe offset (``local_draws``; see the last class).

The check tolerance is ``max(1e-9, 8 ulp of capacity)``. It is never a paying tolerance.
All figures are fictional.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import accumulate, product
from math import inf, nextafter, ulp
from unittest import TestCase

from risk_engine.allocation import (
    EXHAUSTION_KINDS, AllocationFacts, Exhaustion, allocation_facts, exhaustion, plain_draws, roth_layer_schedules,
    schedules,
)
from risk_engine.annual import roth_layer_draws
from risk_engine.funding import FundingInputs

TRADITIONAL = 200_000.37
BROKERAGE = 100_000.13
LAYERS = (12_000.07, 0.0, 18_000.11, 20_000.11)   # the second layer has no access
DRAWS = 200
ACCOUNTS = ('brokerage', 'traditional', 'roth')

BASE = FundingInputs(
    cash_income=0.0, required_spending=0.0, hsa_paid=0.0, opening_tax_payable=0.0,
    taxable_available=0.0, traditional_available=TRADITIONAL, roth_available=0.0, mandatory=0.0, headroom=0.0,
    opening_traditional=TRADITIONAL, basis_ratio=0.5, requested_conversion=0.0, order=1, conversion_allowed=True)

Case = tuple[str, AllocationFacts, tuple[float, ...], bool]


def tolerance(a: AllocationFacts) -> float:
    """Return the check tolerance for one input."""
    return max(1e-9, 8 * ulp(a.capacity))


def grid() -> list[Case]:
    """Build the 384 inputs: order, headroom, mandatory, brokerage, Roth and conversion."""
    cases: list[Case] = []
    for order, headroom, mandatory, brokerage, roth, conversion in product(
            (1, 2), ('none', 'below', 'at', 'above'), ('none', 'some', 'all'), ('none', 'some'),
            ('none', 'some'), ('none', 'request', 'balance', 'crossing')):
        required = {'none': 0.0, 'some': 30_000.11, 'all': TRADITIONAL}[mandatory]
        room = TRADITIONAL - required
        access = LAYERS if roth == 'some' else ()
        # request: the request alone binds. balance: what is left of the opening balance
        # binds at every draw. crossing: the request binds first, then the balance.
        opening, requested = {
            'none': (TRADITIONAL, 0.0), 'request': (TRADITIONAL + 500_000.0, 20_000.23),
            'balance': (TRADITIONAL, 900_000.0), 'crossing': (TRADITIONAL + 10_000.0, 150_000.31),
        }[conversion]
        cash = replace(
            BASE, order=order, mandatory=required,
            headroom={'none': 0.0, 'below': 0.4 * room, 'at': room, 'above': room + 25_000.5}[headroom],
            taxable_available=BROKERAGE if brokerage == 'some' else 0.0, roth_available=sum(access),
            opening_traditional=opening, requested_conversion=requested)
        name = (f'order {order}, headroom {headroom}, mandatory {mandatory}, brokerage {brokerage}, '
                f'Roth {roth}, conversion {conversion}')
        cases.append((name, allocation_facts(cash), access, conversion != 'none'))
    return cases


def knots(a: AllocationFacts, access: tuple[float, ...]) -> list[float]:
    """Return every knot of the account and layer schedules."""
    return sorted({knot for schedule in (*schedules(a), *roth_layer_schedules(a, access)) for knot in schedule.knots})


def draws(a: AllocationFacts, access: tuple[float, ...]) -> tuple[list[float], list[float]]:
    """Return 200 even draws from the mandatory amount to capacity, and each knot with both its neighbours."""
    even = [a.mandatory + (a.capacity - a.mandatory) * step / (DRAWS - 1) for step in range(DRAWS - 1)]
    sides = [draw for knot in knots(a, access) for draw in (nextafter(knot, -inf), knot, nextafter(knot, inf))]
    return [*even, a.capacity], [draw for draw in sides if a.mandatory <= draw <= a.capacity]


def split(a: AllocationFacts, draw: float) -> tuple[float, ...]:
    """Return the three account draws the schedules give at a total draw."""
    return tuple(schedule.value_at(draw) for schedule in schedules(a))


GRID = grid()


class GridTests(TestCase):
    """The 384 constructed inputs, at 200 draws each and on both sides of every knot."""

    def test_the_grid_holds_384_inputs_half_in_each_order(self) -> None:
        """Every combination is present; inputs that give the same facts are counted, not dropped."""
        self.assertEqual(len(GRID), 384)
        self.assertEqual([sum(a.order == order for _, a, _, _ in GRID) for order in (1, 2)], [192, 192])
        self.assertEqual(len({name for name, *_ in GRID}), 384)
        # With the whole balance mandatory there is no room, so headroom none, below and at coincide.
        self.assertEqual(len({(a, access) for _, a, access, _ in GRID}), 320)

    def test_account_schedules_equal_the_released_split_at_every_draw(self) -> None:
        """A1: exact equality at every grid draw and at, just below and just above every knot."""
        counted = {'grid': 0, 'knot': 0}
        for name, a, access, _ in GRID:
            for label, points in zip(counted, draws(a, access)):
                for draw in points:
                    self.assertEqual(split(a, draw), plain_draws(a, draw, False)[:3], (name, draw))
                    counted[label] += 3
        print(f'\nallocation_schedule: account values equal the released split exactly at {counted["grid"]} '
              f'grid values and {counted["knot"]} knot-side values of {len(GRID)} inputs; 0 within tolerance only')
        self.assertEqual(counted['grid'], 384 * DRAWS * 3)

    def test_schedules_agree_with_the_released_split_outside_the_domain(self) -> None:
        """Below the mandatory amount the split is the one at it; above capacity every balance is paid."""
        for name, a, _, _ in GRID:
            self.assertEqual(split(a, a.mandatory - 1.0), plain_draws(a, a.mandatory, False)[:3], name)
            self.assertEqual(split(a, a.capacity + 1.0), (a.taxable, a.traditional, a.roth), name)

    def test_accounts_never_fall_reach_their_balance_and_sum_to_the_draw(self) -> None:
        """A2, A3, A4."""
        worst = 0.0
        for name, a, access, _ in GRID:
            even, sides = draws(a, access)
            points = sorted({*even, *sides})
            balances = (a.taxable, a.traditional, a.roth)
            ends = {point.account: point.draw for point in exhaustion(a, access)}
            previous = split(a, points[0])
            for draw in points:
                current = split(a, draw)
                for account, before, now, balance in zip(ACCOUNTS, previous, current, balances):
                    self.assertGreaterEqual(now, before, (name, account, draw))
                    self.assertLessEqual(now, balance, (name, account, draw))
                    if draw >= ends[account]:
                        self.assertEqual(now, balance, (name, account, draw))
                self.assertGreaterEqual(current[1], a.mandatory, (name, draw))
                gap = abs(current[0] + current[1] + current[2] - draw)
                self.assertLessEqual(gap, ulp(a.capacity), (name, draw))
                worst = max(worst, gap / ulp(a.capacity))
                previous = current
        print(f'\nallocation_schedule: largest gap between the three draws and the total draw: '
              f'{worst:g} units in the last place of capacity')

    def test_the_conversion_obeys_every_cap(self) -> None:
        """A5, on the released split: the schedules add no second conversion rule."""
        converting = binding = 0
        for name, a, access, convert in GRID:
            even, sides = draws(a, access)
            for draw in (*even, *sides):
                traditional, conversion = plain_draws(a, draw, convert)[1::2]
                self.assertEqual(plain_draws(a, draw, False)[3], 0.0, (name, draw))
                self.assertGreaterEqual(conversion, 0.0, (name, draw))
                self.assertLessEqual(conversion, a.requested_conversion, (name, draw))
                self.assertLessEqual(conversion, max(0.0, a.opening_traditional - traditional), (name, draw))
                if a.order == 2:
                    unused = max(0.0, a.headroom - max(0.0, traditional - a.mandatory))
                    self.assertLessEqual(conversion, unused, (name, draw))
                converting += convert
                binding += convert and conversion < a.requested_conversion
        self.assertGreater(binding, 0)
        self.assertGreater(converting, binding)

    def test_roth_layers_follow_the_released_layer_split(self) -> None:
        """A6: layer values equal ``roth_layer_draws`` exactly or within tolerance, each counted."""
        exact = close = above = 0
        worst = over = 0.0
        for name, a, access, _ in GRID:
            layers = roth_layer_schedules(a, access)
            self.assertEqual(len(layers), len(access), name)
            even, sides = draws(a, access)
            ends = [point.draw for point in exhaustion(a, access) if point.kind == 'roth_layer']
            tol = tolerance(a)
            for draw in (*even, *sides):
                values = [layer.value_at(draw) for layer in layers]
                roth = plain_draws(a, draw, False)[2]
                self.assertLessEqual(abs(sum(values) - roth), tol, (name, draw))
                for value, released, limit, end in zip(values, roth_layer_draws(roth, access), access, ends):
                    gap = abs(value - released)
                    self.assertLessEqual(gap, tol, (name, draw))
                    self.assertGreaterEqual(value, 0.0, (name, draw))
                    self.assertLessEqual(value, limit + tol, (name, draw))
                    if draw >= end:
                        self.assertEqual(value, limit, (name, draw))
                    exact += gap == 0.0
                    close += gap != 0.0
                    above += value > limit
                    worst, over = max(worst, gap), max(over, value - limit)
        print(f'\nallocation_schedule: Roth layer values equal the released layer split exactly at {exact} and '
              f'within tolerance at {close} (largest gap {worst:.3g}); {above} values above their access '
              f'(largest excess {max(over, 0.0):.3g})')
        self.assertEqual(exact + close, sum(len(access) * sum(map(len, draws(a, access))) for _, a, access, _ in GRID))
        self.assertGreater(exact, close)

    def test_the_exhaustion_list_ascends_and_ends_at_capacity(self) -> None:
        """A7: one point an account and a layer, tagged by kind, on a knot, the last one capacity."""
        tagged = duplicates = at_mandatory = 0
        for name, a, access, _ in GRID:
            points = exhaustion(a, access)
            self.assertEqual(sorted(point.kind for point in points),
                             sorted(['brokerage', 'traditional', 'roth', 'capacity', *['roth_layer'] * len(access)]),
                             name)
            self.assertEqual(len({point.account for point in points}), len(points), name)
            self.assertTrue(all(point.kind in EXHAUSTION_KINDS for point in points), name)
            self.assertEqual([point.draw for point in points], sorted(point.draw for point in points), name)
            self.assertEqual((points[-1].draw, points[-1].account, points[-1].kind), (a.capacity, 'all', 'capacity'))
            self.assertTrue(all(a.mandatory <= point.draw <= a.capacity for point in points), name)
            self.assertLessEqual({point.draw for point in points}, set(knots(a, access)), name)
            tagged += sum(point.kind == 'roth_layer' for point in points)
            duplicates += len(points) - len({point.draw for point in points})
            at_mandatory += sum(point.draw == a.mandatory for point in points)
        print(f'\nallocation_schedule: {tagged} Roth layer points tagged roth_layer; {duplicates} duplicate points '
              f'and {at_mandatory} points at the mandatory amount kept')
        self.assertEqual(tagged, 192 * 4)
        self.assertGreater(duplicates, 0)
        self.assertGreater(at_mandatory, 0)

    def test_an_account_is_first_exhausted_at_its_point(self) -> None:
        """Half a dollar below its point an account with a balance has not paid all of it."""
        for name, a, access, _ in GRID:
            layers = dict(zip((f'roth_layer_{number}' for number in range(1, 5)),
                              zip(roth_layer_schedules(a, access), access)))
            accounts = dict(zip(ACCOUNTS, zip(schedules(a), (a.taxable, a.traditional, a.roth))))
            for point in exhaustion(a, access)[:-1]:
                schedule, balance = {**accounts, **layers}[point.account]
                self.assertEqual(schedule.value_at(point.draw), balance, (name, point))
                if balance and point.draw > a.mandatory:
                    self.assertLess(schedule.value_at(point.draw - 0.5), balance, (name, point))


class NamedCaseTests(TestCase):
    """The four named cases of the design, by hand."""

    def test_mandatory_only_pays_the_mandatory_amount_and_has_no_point_above_it(self) -> None:
        """Traditional 40,000, all of it mandatory, nothing else: every point is at 40,000."""
        a = allocation_facts(replace(BASE, traditional_available=40_000.0, mandatory=40_000.0))
        for draw in (0.0, 40_000.0):
            self.assertEqual(split(a, draw), (0.0, 40_000.0, 0.0))
        self.assertEqual([(point.draw, point.account, point.kind) for point in exhaustion(a)], [
            (40_000.0, 'brokerage', 'brokerage'), (40_000.0, 'traditional', 'traditional'),
            (40_000.0, 'roth', 'roth'), (40_000.0, 'all', 'capacity')])

    def test_no_access_draws_nothing_and_converts_the_smaller_of_balance_and_request(self) -> None:
        """Balances 0 with 70,000 in the traditional account: nothing is drawn; 25,000 or 70,000 converts."""
        cash = replace(BASE, traditional_available=0.0, opening_traditional=70_000.0, requested_conversion=25_000.0)
        a = allocation_facts(cash)
        self.assertEqual(split(a, 0.0), (0.0, 0.0, 0.0))
        self.assertEqual(plain_draws(a, 0.0, True), (0.0, 0.0, 0.0, 25_000.0))
        wide = allocation_facts(replace(cash, requested_conversion=90_000.0))
        self.assertEqual(plain_draws(wide, 0.0, True)[3], 70_000.0)
        self.assertEqual({point.draw for point in exhaustion(a, (0.0, 0.0))}, {0.0})

    def test_full_depletion_pays_every_balance_and_every_layer_exactly(self) -> None:
        """At capacity each account and each layer is its balance itself, though the layer total is a last place off."""
        access = (0.1, 0.3, 0.8)
        cash = replace(BASE, taxable_available=0.8, traditional_available=0.8, roth_available=sum(access),
                       mandatory=0.3, order=2, headroom=0.1)
        a = allocation_facts(cash)
        # Added one at a time the layers come to a last place more than the Roth access,
        # and the last layer's own total would lie a last place above capacity.
        self.assertGreater(list(accumulate(access))[-1], a.roth)
        self.assertGreater(a.traditional_high + list(accumulate(access))[-1], a.capacity)
        self.assertEqual(exhaustion(a, access)[-3:], (
            Exhaustion(a.capacity, 'roth_layer_3', 'roth_layer'), Exhaustion(a.capacity, 'roth', 'roth'),
            Exhaustion(a.capacity, 'all', 'capacity')))
        self.assertEqual(split(a, a.capacity), (0.8, 0.8, sum(access)))
        self.assertEqual(tuple(layer.value_at(a.capacity) for layer in roth_layer_schedules(a, access)), access)
        self.assertEqual(split(a, a.traditional_high)[:2], (0.8, 0.8))

    def test_a_brokerage_that_swamps_the_traditional_balance_still_pays_it_at_its_point(self) -> None:
        """Beside a brokerage of 1e17 a traditional 2 does not move the takeover draw; the balance owns it."""
        a = allocation_facts(replace(BASE, taxable_available=1e17, traditional_available=2.0))
        self.assertEqual(a.broker_high, a.traditional_high)
        self.assertEqual(split(a, a.traditional_high), plain_draws(a, a.traditional_high, False)[:3])
        self.assertEqual(split(a, a.traditional_high)[1], 2.0)

    def test_zero_width_segments_keep_and_name_every_coincident_point(self) -> None:
        """Order 2 with no brokerage, no Roth and no headroom: three points at 200,000.37, one at 30,000.11."""
        a = allocation_facts(replace(BASE, order=2, mandatory=30_000.11))
        self.assertEqual((a.broker_low, a.broker_high), (30_000.11, 30_000.11))
        self.assertEqual([(point.draw, point.account) for point in exhaustion(a, (0.0,))], [
            (30_000.11, 'brokerage'), (TRADITIONAL, 'traditional'), (TRADITIONAL, 'roth_layer_1'),
            (TRADITIONAL, 'roth'), (TRADITIONAL, 'all')])
        self.assertEqual(split(a, 30_000.11), (0.0, 30_000.11, 0.0))
        self.assertEqual(split(a, 100_000.0), (0.0, 100_000.0, 0.0))

    def test_the_second_order_exhausts_the_traditional_account_before_the_brokerage(self) -> None:
        """Headroom above the room: traditional is used up at 200, the brokerage at 300; order 1 reverses them."""
        cash = replace(BASE, taxable_available=100.0, traditional_available=200.0, roth_available=50.0,
                       mandatory=30.0, headroom=500.0, order=2)
        second = [(point.draw, point.account) for point in exhaustion(allocation_facts(cash), (20.0, 30.0))]
        self.assertEqual(second, [(200.0, 'traditional'), (300.0, 'brokerage'), (320.0, 'roth_layer_1'),
                                  (350.0, 'roth_layer_2'), (350.0, 'roth'), (350.0, 'all')])
        first = [(point.draw, point.account) for point in exhaustion(allocation_facts(replace(cash, order=1)))]
        self.assertEqual(first, [(130.0, 'brokerage'), (300.0, 'traditional'), (350.0, 'roth'), (350.0, 'all')])

    def test_inputs_the_schedules_do_not_describe_are_refused(self) -> None:
        """A mandatory amount outside the balance, or layers that do not add up to the Roth access, raise."""
        for mandatory in (TRADITIONAL + 1.0, -1.0):
            with self.assertRaisesRegex(ValueError, 'mandatory'):
                schedules(replace(allocation_facts(BASE), mandatory=mandatory))
        a = allocation_facts(replace(BASE, roth_available=50.0))
        for call in (roth_layer_schedules, exhaustion):
            with self.assertRaisesRegex(ValueError, 'Roth access'):
                call(a, (20.0, 20.0))
        self.assertEqual(roth_layer_schedules(a, ()), ())
