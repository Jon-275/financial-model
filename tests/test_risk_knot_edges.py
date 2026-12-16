"""Hold the local quote to the plain quote where a position lies within the probe offset of a split knot.

Every piece is chosen ``T0`` past the position (``schedule``). A position less than ``T0``
short of a split knot (an account's takeover or exhaustion, or a conversion cap) therefore
gets the piece beyond the knot. Before this fix the account draws took their values at the
position and their slopes beyond the knot, so the piece missed the plain margin by the gap
times the change of slope. Brokerage income made such positions real: in mo-joint 2051 the
Missouri owner share crosses a tier where AGI falls to zero at the full sale, and rounding
puts that crossing 1.95e-7 before the exhaustion point, so the walk stops there.

Invariants checked here, for every recorded year and the constructed ones, each conversion pass:

E1. A walk near each split knot, forward and backward, finds every piece end within 1e-6
    of the knot; the piece that starts there predicts the plain margin at a quarter, a half,
    three quarters and ``T0`` before its end, within the check tolerance.
E2. At every split knot, positions 1.95e-7, 5e-7 and 9.9e-7 short of it, from either side,
    give a piece that predicts the plain margin in the same way.
E3. In mo-joint 2051 the edge is found, and a local quote that takes the account draws at
    the position (the code before this fix) misses the plain margin there.

The tolerance is ``schedule_cases.tolerance``, a check tolerance only. All data is fictional.
"""

from __future__ import annotations

from collections import Counter
from unittest import TestCase
from unittest.mock import patch

import schedule_cases
from risk_engine import quote_local
from risk_engine.allocation import exhaustion, split_knots
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.quote_local import LocalQuote, local_quote
from risk_engine.schedule import T0

NEAR_KNOT = 1e-6
SHORT_OF = (1.95e-7, 5e-7, 9.9e-7)
SHORT = 0.001
REACH = 1.0
COUNTED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print('\nknot edges: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))


def plain(facts: QuoteFacts, draw: float, convert: bool) -> float:
    """Return the plain cash margin at a draw."""
    return float(quote_cash(facts, draw, convert).margin)


def misses(facts: QuoteFacts, pos: float, convert: bool, side: int, local: LocalQuote) -> list[tuple[float, float]]:
    """Return each probe offset where the piece misses the plain margin by more than the tolerance, with the gap.

    The piece is probed at a quarter, a half, three quarters and ``T0`` before its end, in
    the direction of travel, as the schedule probe does. A piece under ``SHORT`` is not probed.
    """
    room = facts.allocation.capacity - pos if side == 1 else pos - facts.allocation.mandatory
    width = min(local.distance, room)
    if width < SHORT:
        COUNTED['pieces under a thousandth of a dollar not probed'] += 1
        return []
    value, slope, curve = local.piece
    tol = schedule_cases.tolerance(facts)
    found = []
    for at in (width / 4, width / 2, 3 * width / 4, width - T0):
        t = side * at
        gap = abs(value + slope * t + curve * t * t - plain(facts, pos + t, convert))
        COUNTED['predictions compared with the plain margin'] += 1
        if gap > tol:
            found.append((t, gap))
    return found


def passes() -> list[tuple[str, QuoteFacts, bool]]:
    """Return every recorded and constructed year with each conversion pass the local quote describes."""
    found = []
    for year in [*schedule_cases.all_years(), *schedule_cases.constructed()]:
        facts = year.facts
        if facts.ownership is not None or facts.missouri_quote is not None:
            COUNTED['years priced outside the schedules (owned or at-par), not swept'] += 1
            continue
        for convert in schedule_cases.passes(facts):
            found.append((f'{year.household} {year.year} convert={convert}', facts, convert))
    return found


class KnotEdgeTests(TestCase):
    """The piece at a position within the probe offset of a split knot predicts the plain margin."""

    def check(self, where: str, facts: QuoteFacts, pos: float, convert: bool, side: int) -> None:
        """Assert the piece at ``pos`` predicts the plain margin along its length."""
        local = local_quote(facts, pos, convert, side)
        self.assertGreater(local.distance, T0, where)
        self.assertEqual(local.value, plain(facts, pos, convert), where)
        self.assertEqual(misses(facts, pos, convert, side, local), [], f'{where} from {pos!r}, side {side}')

    def test_walks_near_every_split_knot_meet_the_plain_margin(self) -> None:
        """E1: walk a dollar either side of each knot; piece ends within 1e-6 of it start a good piece."""
        for where, facts, convert in passes():
            a = facts.allocation
            for knot in split_knots(a, convert):
                COUNTED['split knots walked to'] += 1
                for side in (1, -1):
                    pos = min(max(knot - side * REACH, a.mandatory), a.capacity)
                    for _ in range(100):
                        local = local_quote(facts, pos, convert, side)
                        if 0.0 < abs(pos - knot) <= NEAR_KNOT:
                            COUNTED['piece ends found within 1e-6 of a split knot'] += 1
                            self.assertEqual(misses(facts, pos, convert, side, local), [],
                                             f'{where}: piece from {pos!r} near knot {knot!r}, side {side}')
                        end = pos + side * local.distance
                        if side * (end - knot) > NEAR_KNOT or not a.mandatory < end < a.capacity:
                            break
                        pos = end
                    else:
                        self.fail(f'{where}: the walk near {knot!r} does not end')

    def test_positions_just_short_of_every_split_knot_meet_the_plain_margin(self) -> None:
        """E2: 1.95e-7, 5e-7 and 9.9e-7 short of each knot, from either side."""
        for where, facts, convert in passes():
            a = facts.allocation
            exhausted = {point.draw for point in exhaustion(a)}
            for knot in split_knots(a, convert):
                for side in (1, -1):
                    for short in SHORT_OF:
                        pos = knot - side * short
                        if not a.mandatory <= pos <= a.capacity or pos == knot:
                            continue
                        self.check(where, facts, pos, convert, side)
                        COUNTED['positions just short of a split knot'] += 1
                        if knot in exhausted:
                            COUNTED['of which short of an exhaustion point'] += 1

    def test_the_mo_joint_2051_edge_is_found_and_the_old_draws_miss_it(self) -> None:
        """E3: a position 1.95e-7 short of the full sale, and the code before the fix caught there.

        On the facts of the engine at 9a51a12b the walk stopped there by itself. With the facts
        of stage S1c it lands on the full sale itself (a gap of zero, counted), so the position
        the walk found then is set here.
        """
        year = next(year for year in schedule_cases.years('mo-joint') if year.year == 2051)
        facts = year.facts
        a = facts.allocation
        walked = a.mandatory
        while walked < a.broker_high - NEAR_KNOT:
            walked += local_quote(facts, walked, False).distance
        COUNTED['mo-joint 2051: dollars short of the full sale where the walk stops, x1e9'] = round(
            (a.broker_high - walked) * 1e9)
        pos = a.broker_high - 1.95e-7
        gap = a.broker_high - pos
        self.assertTrue(0.0 < gap < 1e-6, gap)
        self.check('mo-joint 2051', facts, pos, False, 1)
        with patch.object(quote_local, 'knot_ahead', lambda *unused: None):
            before = local_quote(facts, pos, False)
        self.assertNotEqual(misses(facts, pos, False, 1, before), [], 'the code before the fix is not caught')
        # At the full sale itself Missouri AGI is zero; the owner share is read T0 past it.
        self.check('mo-joint 2051 at the full sale', facts, a.broker_high, False, 1)
