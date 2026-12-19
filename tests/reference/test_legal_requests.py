"""The legal set of the round-3 rulings, ``is_legal`` and the cent sweep, on hand-priced fictional years.

Invariants checked here:

L1. Whole dollars are dollars of the total draw: for M = 4,321.37 the set is 4,321.37, then
    4,322, 4,323 ... never 4,322.37.
L2. Each jump gives both adjacent whole cents; a jump on a cent (the double ``k / 100`` itself,
    no tolerance) takes its pair from its owner on the draw's side, which is the rule's
    measure-side owner turned round when the measure falls as the draw rises; an edge at or
    below M, or above C, is dropped and named.
L3. Every exhaustion point is legal at its exact amount, each Roth access layer included,
    and the points come from the account facts as hand-priced below.
L4. ``is_legal`` finds jumps from the quote at adjacent cents, not from a list.
L5. A paying window that holds no legal request is not funded by the legal set, while the
    cent sweep sees it ("between two dollars").
L6. A margin of -5e-10 pays and -2e-9 does not; of equal failing margins the earliest is the
    best; the sweep prices fractional exhaustion points; a kink between cents is no jump.
L7. The whole-dollar enumerator (``first_legal_request``) lists the cents beside every crossing
    of a stepping cutoff, also a second crossing of one cutoff that another cutoff's crossing
    splits off (a measure that falls back at a step, as a Missouri owner's taxable income does
    at an owner-share step), and only where the margin itself jumps between the two cents by
    more than I11's threshold (``jump_threshold``: 1e-6, or 8 last places of the year's scale).
    Its whole-dollar regions are fenced the same way, at every crossing found.
Each check is shown to fail on a planted defect.
"""
from __future__ import annotations

import math
import unittest
from collections.abc import Callable
from dataclasses import dataclass, replace

from legal_requests import (
    Edge, LegalSet, Point, cent_jumps, cent_sweep, draw_owner, edge_cents, exhaustion_points, first_legal,
    first_legal_request, first_paying, is_legal, jump_threshold, legal_set, pays,
)


def dollar_problems(legal: LegalSet) -> list[str]:
    """List each member that is neither M, capacity, an exhaustion point, an edge nor a whole dollar of the total draw."""
    allowed = {legal.mandatory, legal.capacity, *legal.edges, *(point.draw for point in legal.exhaustion)}
    return [f'{request!r} is not a whole dollar of the total draw' for request in legal.requests
            if request not in allowed and request != math.floor(request)]


def missing_dollars(legal: LegalSet) -> list[float]:
    """List the whole dollars in (M, C] that the set does not hold."""
    return [float(n) for n in range(math.floor(legal.mandatory) + 1, math.floor(legal.capacity) + 1)
            if float(n) not in legal]


def missing_points(legal: LegalSet, points: tuple[Point, ...]) -> list[str]:
    """Name each exhaustion point that is not a member at its exact amount."""
    return [point.name for point in points if point.draw not in legal]


def jumped(at: float, size: float = 5.0) -> object:
    """Return a fictional quote whose margin rises a dollar per dollar and jumps up by ``size`` at ``at``."""
    return lambda draw: draw - 20.0 + (size if draw >= at else 0.0)


class LegalSetTests(unittest.TestCase):
    """L1 to L3."""

    def test_whole_dollars_are_of_the_total_draw(self) -> None:
        """L1: the owner's example, and a planted set of M plus whole dollars is caught."""
        legal = legal_set(mandatory=4321.37, capacity=4330.5)
        self.assertEqual(legal.requests[:3], (4321.37, 4322.0, 4323.0))
        self.assertEqual(legal.requests[-2:], (4330.0, 4330.5))
        self.assertNotIn(4322.37, legal)
        self.assertEqual((dollar_problems(legal), missing_dollars(legal), legal.dollars), ([], [], 9))
        planted = replace(legal, requests=tuple(sorted({4321.37, 4330.5, *(4321.37 + n for n in range(1, 10))})))
        self.assertEqual(len(dollar_problems(planted)), 9)
        self.assertEqual(len(missing_dollars(planted)), 9)

    def test_each_jump_gives_both_adjacent_cents(self) -> None:
        """L2: off a cent, on a cent owned by each side, and edges outside (M, C] dropped."""
        self.assertEqual(edge_cents(Edge(12.345)), (1234, 1235))
        self.assertEqual(edge_cents(Edge(12.0, 'right')), (1199, 1200))
        self.assertEqual(edge_cents(Edge(12.0, 'left')), (1200, 1201))
        with self.assertRaises(ValueError):
            edge_cents(Edge(12.0))
        legal = legal_set(mandatory=10.0, capacity=20.0,
                          jumps=(Edge(12.345), Edge(10.0, 'right'), Edge(20.0, 'left'), Edge(15.5, 'right')))
        self.assertEqual(legal.edges, (12.34, 12.35, 15.49, 15.5, 20.0))
        self.assertEqual(legal.dropped, (9.99, 10.0, 20.01))
        for edge in legal.edges:
            self.assertIn(edge, legal)
        planted = replace(legal, requests=tuple(request for request in legal.requests if request != 12.35))
        self.assertNotIn(12.35, planted)

    def test_a_jump_just_off_a_cent_is_not_on_it(self) -> None:
        """L2: a jump 5e-8 above the cent 12.34 lies between 12.34 and 12.35, whichever side owns it.

        Only a jump at the double ``k / 100`` itself is on a cent; there is no tolerance.
        """
        at = 12.34 + 5e-8
        quote = jumped(at)
        seen = [pair[:2] for pair in cent_jumps(quote, 1230, 1240)]
        self.assertEqual(seen, [(1234, 1235)])
        for owner in ('left', 'right', ''):
            with self.subTest(owner=owner):
                self.assertEqual(edge_cents(Edge(at, owner)), (1234, 1235))

    def test_a_falling_measure_turns_its_owner_round(self) -> None:
        """L2: a rule owned on the measure's right, read on a measure that falls as the draw rises, owns the draw's left.

        The measure is 100 minus the draw and the margin is higher while the measure is at
        least 87.5 (the knot owned by the measure's right side). So the draw 12.5 is on the low
        side of the jump in the draw, and the pair is (12.50, 12.51).
        """
        def quote(draw: float) -> float:
            """Rise a dollar per dollar, five dollars higher while the measure 100 - draw is at least 87.5."""
            return draw - 20.0 + (5.0 if 100.0 - draw >= 87.5 else 0.0)
        seen = [pair[:2] for pair in cent_jumps(quote, 1245, 1255)]
        self.assertEqual(seen, [(1250, 1251)])
        self.assertEqual(edge_cents(Edge(12.5, draw_owner('right', rising=False))), tuple(seen[0]))
        self.assertEqual(edge_cents(Edge(12.5, draw_owner('right', rising=True))), (1249, 1250))
        self.assertEqual((draw_owner('left', rising=False), draw_owner('left', rising=True)), ('right', 'left'))
        with self.assertRaises(ValueError):
            draw_owner('', rising=True)

    def test_exhaustion_points_from_the_account_facts(self) -> None:
        """L3: hand-priced points for both withdrawal orders and a headroom slice that empties the account."""
        second = exhaustion_points(taxable=1000.0, traditional=2000.0, roth=300.0, mandatory=500.0, headroom=300.0,
                                   order=2, access=(100.0, 200.0))
        self.assertEqual([(point.name, point.draw) for point in second], [
            ('brokerage', 1800.0), ('traditional', 3000.0), ('roth_layer_1', 3100.0), ('roth_layer_2', 3300.0),
            ('roth', 3300.0), ('capacity', 3300.0)])
        first = exhaustion_points(taxable=1000.0, traditional=2000.0, roth=0.0, mandatory=500.0, headroom=300.0, order=1)
        self.assertEqual([(point.name, point.draw) for point in first][:2], [('brokerage', 1500.0), ('traditional', 3000.0)])
        emptied = exhaustion_points(taxable=50.0, traditional=600.0, roth=0.0, mandatory=500.0, headroom=300.0, order=2)
        self.assertEqual([(point.name, point.draw) for point in emptied][:2], [('traditional', 600.0), ('brokerage', 650.0)])
        with self.assertRaisesRegex(ValueError, 'add up'):
            exhaustion_points(taxable=0.0, traditional=0.0, roth=300.0, mandatory=0.0, headroom=0.0, order=1,
                              access=(100.0, 100.0))

    def test_every_exhaustion_point_is_legal_at_its_exact_amount(self) -> None:
        """L3: fractional points are members; a planted set without the Roth layers or rounded to dollars is caught."""
        points = exhaustion_points(taxable=1000.25, traditional=2000.125, roth=300.5, mandatory=500.0, headroom=300.0,
                                   order=2, access=(100.375, 200.125))
        legal = legal_set(mandatory=500.0, capacity=3300.875, exhaustion=points)
        self.assertEqual(missing_points(legal, points), [])
        no_layers = legal_set(mandatory=500.0, capacity=3300.875,
                              exhaustion=[point for point in points if not point.name.startswith('roth_layer')])
        # The last layer ends at capacity, which is legal anyway; the first layer's end is lost.
        self.assertEqual(missing_points(no_layers, points), ['roth_layer_1'])
        rounded = legal_set(mandatory=500.0, capacity=3300.875,
                            exhaustion=[Point(float(math.floor(point.draw)), point.name) for point in points])
        self.assertEqual(missing_points(rounded, points), ['brokerage', 'traditional', 'roth_layer_1'])
        with self.assertRaisesRegex(ValueError, 'outside'):
            legal_set(mandatory=500.0, capacity=600.0, exhaustion=[Point(700.0, 'brokerage')])

    def test_a_window_lists_only_its_dollars(self) -> None:
        """Outside a window the whole dollars are not listed; M, C, points and edges always are."""
        legal = legal_set(mandatory=0.0, capacity=1e7, exhaustion=[Point(123.25, 'brokerage')],
                          jumps=[Edge(5e6 + 0.005)], window=(4e6, 4e6 + 3))
        self.assertEqual(legal.requests, (0.0, 123.25, 4e6, 4e6 + 1, 4e6 + 2, 4e6 + 3, 5e6, 5e6 + 0.01, 1e7))


class IsLegalTests(unittest.TestCase):
    """L4 and the sweep."""

    def test_jumps_are_found_from_the_quote_at_adjacent_cents(self) -> None:
        """A jump between two cents, a jump on a cent, and a kink, which is not a jump."""
        self.assertEqual([pair[:2] for pair in cent_jumps(jumped(12.345), 1200, 1300)], [(1234, 1235)])
        self.assertEqual([pair[:2] for pair in cent_jumps(jumped(12.5), 1200, 1300)], [(1249, 1250)])
        self.assertEqual(cent_jumps(lambda draw: min(draw, 30.0 - 2 * draw), 900, 1100), [])
        self.assertEqual(round(cent_jumps(jumped(12.345, -3.0), 1200, 1300)[0][2], 9), -3.0)

    def test_is_legal_judges_from_the_quote(self) -> None:
        """The cents beside a jump are legal; a cent beside none, or a fraction of a cent, is not."""
        quote = jumped(12.345)
        facts = {'mandatory': 10.25, 'capacity': 20.5, 'exhaustion': (Point(17.125, 'brokerage'),), 'quote': quote}
        for request in (10.25, 11.0, 12.34, 12.35, 17.125, 20.0, 20.5):
            self.assertTrue(is_legal(request, **facts), request)
        for request in (10.0, 11.25, 12.33, 12.36, 12.345, 20.75, 11.255):
            self.assertFalse(is_legal(request, **facts), request)
        flat = {**facts, 'quote': lambda draw: draw - 20.0}
        self.assertFalse(is_legal(12.35, **flat), 'a planted quote with no jump makes the edge illegal')

    def test_a_window_between_two_dollars_does_not_fund(self) -> None:
        """L5: the sweep sees a paying window inside (12, 13); the legal set holds no member of it."""
        def quote(draw: float) -> float:
            """Pay only strictly inside (12.2, 12.8)."""
            return 1.0 if 12.2 < draw < 12.8 else -1.0 - draw / 100
        sweep = first_paying(quote, 10.0, 15.0)
        self.assertEqual(sweep[:3:2], (12.21, True))
        legal = legal_set(mandatory=10.0, capacity=15.0)
        self.assertEqual(first_legal(quote, legal)[2], False)
        with_edges = legal_set(mandatory=10.0, capacity=15.0, jumps=(Edge(12.205), Edge(12.795)))
        self.assertEqual(first_legal(quote, with_edges)[:3:2], (12.21, True))
        self.assertEqual(len(cent_sweep(quote, 1000, 1500)), 501)


class PayingRuleTests(unittest.TestCase):
    """The -1e-9 allowance, the earliest-best rule, exhaustion points in the sweep, and a kink between cents."""

    def test_a_margin_inside_the_allowance_pays_and_one_outside_does_not(self) -> None:
        """-5e-10 at a legal request pays; -2e-9 does not, in ``pays``, ``first_legal`` and ``first_paying``."""
        self.assertEqual((pays(-5e-10), pays(-1e-9), pays(-2e-9)), (True, True, False))
        legal = legal_set(mandatory=10.0, capacity=13.0)
        for at_eleven, expected in ((-5e-10, (11.0, True)), (-2e-9, (13.0, True))):
            def quote(draw: float, at_eleven: float = at_eleven) -> float:
                """Fail by a dollar below 11, give the planted margin at 11 and below 13, pay from 13."""
                return -1.0 if draw < 11.0 else at_eleven if draw < 13.0 else 0.0
            with self.subTest(margin=at_eleven):
                self.assertEqual(first_legal(quote, legal)[::2], expected)
                self.assertEqual(first_paying(quote, 10.0, 13.0)[::2], expected)

    def test_the_best_failed_member_is_the_earliest_of_equal_margins(self) -> None:
        """Two members share the best failing margin: the earlier one is returned by both searches."""
        def quote(draw: float) -> float:
            """Fail everywhere; 11 and 12 (and every cent between) share the best margin."""
            return -0.5 if 11.0 <= draw <= 12.0 else -3.0
        legal = legal_set(mandatory=10.0, capacity=14.0)
        self.assertEqual(first_legal(quote, legal), (11.0, -0.5, False))
        self.assertEqual(first_paying(quote, 10.0, 14.0), (11.0, -0.5, False))

    def test_a_paying_exhaustion_point_between_two_failing_cents_is_found(self) -> None:
        """A fractional exhaustion point pays where the cents either side fail; without the points nothing pays."""
        def quote(draw: float) -> float:
            """Pay only at the brokerage exhaustion point 12.345."""
            return 0.0 if draw == 12.345 else -1.0
        points = (Point(12.345, 'brokerage'), Point(20.0, 'capacity'))
        self.assertEqual(first_paying(quote, 10.0, 20.0, points), (12.345, 0.0, True))
        self.assertEqual(first_paying(quote, 10.0, 20.0)[2], False)
        self.assertEqual(first_paying(quote, 10.0, 12.34, points)[2], False, 'a point outside the range is not priced')

    def test_a_kink_between_cents_is_not_a_jump(self) -> None:
        """A kink at 10.005 moves the change once, in opposite directions on its two sides: no jump."""
        def kinked(draw: float) -> float:
            """Rise a cent per cent to 10.005, then fall two cents per cent."""
            return min(draw - 10.005, -2 * (draw - 10.005))
        self.assertEqual(cent_jumps(kinked, 990, 1010), [])
        self.assertEqual([pair[:2] for pair in cent_jumps(jumped(10.005), 990, 1010)], [(1000, 1001)])


@dataclass(frozen=True)
class _Priced:
    """One priced draw of a fictional year, with the fields the enumerator reads."""

    draw: float
    pre_tax_margin: float
    tax: float
    premium_credit: float = 0.0
    marketplace_magi: float = 0.0

    @property
    def margin(self) -> float:
        """Return the margin: cash before tax, less tax, plus the credit."""
        return self.pre_tax_margin - self.tax + self.premium_credit


@dataclass(frozen=True)
class _Cutoff:
    """A fictional cutoff on a measure of the priced draw."""

    knot: float
    inclusive: bool
    read: Callable[[_Priced], float]
    magi_hint: float | None = None

    def is_higher(self, priced: _Priced) -> bool:
        """Classify a priced draw by the rule's own comparison."""
        value = self.read(priced)
        return value >= self.knot if self.inclusive else value > self.knot


def owner_share(x: float) -> float:
    """A measure that rises a dollar per dollar and falls back $30 at a step at $60, as an owner's taxable income does."""
    return x - 30.0 if x >= 60.0 else x


class EnumeratorTests(unittest.TestCase):
    """L7: every crossing of a stepping cutoff, and only a real jump of the margin, gives edge cents."""

    @staticmethod
    def solve(quote: Callable[[float], _Priced], cutoffs: tuple[_Cutoff, ...]) -> tuple[float, float, bool]:
        """Run the enumerator on $0 to $100 with every cutoff stepping."""
        return first_legal_request(quote, 0.0, 100.0, (), cutoffs, stepping=cutoffs)

    def test_a_second_crossing_split_off_by_another_cutoff_is_seen(self) -> None:
        """The chart floor 39.505 is crossed at $39.51 and again at $69.51, after the share step at $60 drops the measure.

        Tax is $5 above the floor; cash before tax is the draw less $69.495. $69.50 pays by half a
        cent and $69.51 fails: the enumerator funds $69.50, not the next paying dollar $75. Alone,
        the floor's two crossings lie in one fence and only the first is found: a named limit.
        """
        def quote(x: float) -> _Priced:
            """Price the fictional year."""
            return _Priced(x, x - 69.495, 5.0 if owner_share(x) > 39.505 else 0.0)
        share = _Cutoff(60.0, True, lambda priced: priced.draw)
        floor = _Cutoff(39.505, False, lambda priced: owner_share(priced.draw))
        self.assertEqual(self.solve(quote, (share, floor))[::2], (69.5, True))
        self.assertEqual(self.solve(quote, (floor,))[::2], (75.0, True), 'alone, the floor is crossed once in the fence')

    def test_a_crossing_where_the_margin_does_not_jump_lists_no_cents(self) -> None:
        """A rule steps at $10.004 but the margin does not: $10.01 pays and is no request; the enumerator funds $11."""
        def quote(x: float) -> _Priced:
            """Price a margin with no jump at the rule's step."""
            return _Priced(x, x - 10.005, 0.0)
        step = _Cutoff(10.004, True, lambda priced: priced.draw)
        self.assertEqual(self.solve(quote, (step,))[::2], (11.0, True))

    def test_a_crossing_where_the_margin_jumps_lists_both_cents(self) -> None:
        """The same rule with a $5 tax from $10.004: $10.00 pays, $10.01 does not; the enumerator funds $10.00."""
        def quote(x: float) -> _Priced:
            """Price a margin that jumps down at the rule's step."""
            return _Priced(x, x - 9.995, 5.0 if x >= 10.004 else 0.0)
        step = _Cutoff(10.004, True, lambda priced: priced.draw)
        self.assertEqual(self.solve(quote, (step,))[:3], (10.0, 9.0, True))

    def test_two_jumps_on_neighbouring_cent_steps_are_both_seen(self) -> None:
        """A $12 step at $10.495 and a $1,000 cliff at $10.505 (certified case 9's shape): $10.49 pays and is funded.

        The adjacent cents cannot tell the first jump from a kink (its neighbouring step holds the
        second), so the enumerator halves the pair down to two doubles and sees the jump there.
        """
        def quote(x: float) -> _Priced:
            """Price a margin with two jumps one cent apart."""
            return _Priced(x, x - 10.3, (12.0 if x >= 10.495 else 0.0) + (1_000.0 if x >= 10.505 else 0.0))
        cutoffs = (_Cutoff(10.495, True, lambda priced: priced.draw), _Cutoff(10.505, True, lambda priced: priced.draw))
        self.assertEqual([pair[:2] for pair in cent_jumps(lambda x: quote(x).margin, 1040, 1060)], [(1050, 1051)])
        self.assertEqual(self.solve(quote, cutoffs)[::2], (10.49, True))

    def test_the_whole_dollar_fences_see_a_second_crossing_split_off_by_another_cutoff(self) -> None:
        """A $100 credit inside a band of a measure that falls back $60 at a share step at $80: $86 is funded.

        The measure is the draw, less $60 from $80. The credit is paid while it is above $25 and
        at most $35: draws $26 to $35, and again $86 to $95. Cash before tax is the draw less
        $150, so the first band fails (-$24 to -$15) and the second pays from $86. Neither cutoff
        is a stepping one, so no cents are listed: only the whole-dollar search can find $86.
        Fenced once per cutoff, the region from $80 to $100 holds the whole second band and both
        its ends have no credit, so the bound discards it and the best failed dollar, $35, comes
        back. Fenced again at every crossing, the band is its own region and $86 pays.
        """
        def measure(x: float) -> float:
            """Return the draw less $60 from the share step at $80."""
            return x - 60.0 if x >= 80.0 else x

        def quote(x: float) -> _Priced:
            """Price the fictional year: the credit inside the band."""
            return _Priced(x, x - 150.0, 0.0, 100.0 if 25.0 < measure(x) <= 35.0 else 0.0)
        share = _Cutoff(80.0, True, lambda priced: priced.draw)
        cutoffs = (share, _Cutoff(25.0, False, lambda priced: measure(priced.draw)),
                   _Cutoff(35.0, False, lambda priced: measure(priced.draw)))
        self.assertTrue(pays(quote(86.0).margin) and not pays(quote(85.0).margin))
        self.assertEqual(first_legal_request(quote, 0.0, 100.0, (), cutoffs)[::2], (86.0, True))

    def test_a_jump_between_8_and_64_last_places_at_a_large_scale_gives_cents(self) -> None:
        """At a year scale of $1e10 a $0.00003 credit loss at $1,000.503 is a real jump: $1,000.50 is funded.

        The threshold is the walk's (I11): 1e-6, or 8 units in the last place of the scale,
        7.6e-6 here. The step is about 31 units, so the cents $1,000.50 and $1,000.51 are listed
        and $1,000.50 pays by $0.000002. With 64 units (6.1e-5) the step is not seen and the
        enumerator funds $1,001.
        """
        def quote(x: float) -> _Priced:
            """Price a slow margin that loses a $0.00003 credit at $1,000.503."""
            return _Priced(x, 0.001 * (x - 1_000.498), 0.0, -3e-5 if x >= 1_000.503 else 0.0)
        step = _Cutoff(1_000.503, True, lambda priced: priced.draw)
        threshold = jump_threshold(1e10)
        self.assertEqual(threshold, 8 * math.ulp(1e10))
        self.assertTrue(threshold < 3e-5 < 64 * math.ulp(1e10))
        found = first_legal_request(quote, 0.0, 3_000.0, (), (step,), stepping=(step,), threshold=threshold)
        self.assertEqual(found[::2], (1_000.5, True))
        missed = first_legal_request(quote, 0.0, 3_000.0, (), (step,), stepping=(step,),
                                     threshold=64 * math.ulp(1e10))
        self.assertEqual(missed[::2], (1_001.0, True))

    def test_the_jump_threshold_is_a_millionth_or_8_last_places_of_the_scale(self) -> None:
        """I11's threshold, restated: 1e-6 below a scale of 2**30 dollars, then 8 units in the last place."""
        self.assertEqual(jump_threshold(1e9), 1e-6)
        self.assertEqual(jump_threshold(2.0 ** 30 - 1), 1e-6)
        self.assertEqual(jump_threshold(2.0 ** 30), 8 * 2.0 ** -22)
        self.assertEqual(jump_threshold(1e12), 8 * 2.0 ** -13)
        self.assertEqual(jump_threshold(-3.3e13), 8 * 2.0 ** -8)


if __name__ == '__main__':
    unittest.main()
