"""The legal set of the round-3 rulings, ``is_legal`` and the cent sweep, on hand-priced fictional years.

Invariants checked here:

L1. Whole dollars are dollars of the total draw: for M = 4,321.37 the set is 4,321.37, then
    4,322, 4,323 ... never 4,322.37.
L2. Each jump gives both adjacent whole cents; a jump on a cent takes its pair from its owner;
    an edge at or below M, or above C, is dropped and named.
L3. Every exhaustion point is legal at its exact amount, each Roth access layer included,
    and the points come from the account facts as hand-priced below.
L4. ``is_legal`` finds jumps from the quote at adjacent cents, not from a list.
L5. A paying window that holds no legal request is not funded by the legal set, while the
    cent sweep sees it ("between two dollars").
Each check is shown to fail on a planted defect.
"""
from __future__ import annotations

import math
import unittest
from dataclasses import replace

from legal_requests import (
    Edge, LegalSet, Point, cent_jumps, cent_sweep, edge_cents, exhaustion_points, first_legal, first_paying, is_legal,
    legal_set,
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


if __name__ == '__main__':
    unittest.main()
