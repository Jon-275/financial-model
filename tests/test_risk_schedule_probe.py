"""Walk every piece of every recorded year and hold its prediction to the plain quote.

From the mandatory amount to capacity, each piece's value, slope and curvature predict the
plain cash margin at a quarter, a half, three quarters and a millionth of a dollar before its
end. Just past the end, the margin steps away from the prediction only where a jump is
declared. Pieces under a thousandth of a dollar are counted and named, not probed. Years
whose state schedules are not built yet are counted and named, not passed.
"""

from __future__ import annotations

from collections import Counter
from unittest import TestCase

import schedule_cases
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.schedule import JUMP, T0

SHORT = 0.001
MOST = 5000
REPORT: list[str] = []


def tearDownModule() -> None:
    """Print what was probed, the largest gap, and everything counted but not probed."""
    print('\nschedule probe: ' + '; '.join(REPORT))


def plain(facts: QuoteFacts, draw: float, convert: bool) -> float:
    """Return the plain cash margin at a draw."""
    return float(quote_cash(facts, draw, convert).margin)


class ProbeTests(TestCase):
    """Each piece predicts the plain margin inside it, and its end is a real change."""

    def test_every_piece_predicts_the_plain_margin(self) -> None:
        """All recorded years and the constructed ones, each conversion pass, mandatory to capacity."""
        counted: Counter[str] = Counter()
        short: Counter[str] = Counter()
        flat_jumps: Counter[str] = Counter()
        worst: tuple[float, str] = (0.0, 'none')
        longest = 0
        years = [*schedule_cases.all_years(), *schedule_cases.constructed()]
        with schedule_cases.Tracing() as tracing:
            for year in years:
                facts = year.facts
                tol = schedule_cases.tolerance(facts)
                capacity = facts.allocation.capacity
                for convert in schedule_cases.passes(facts):
                    where = f'{year.household} {year.year} convert={convert}'
                    pos, pieces = facts.allocation.mandatory, 0
                    local = tracing.local(year, facts, pos, convert)
                    if local is None:
                        counted['passes waiting for the state schedules'] += 1
                        continue
                    while pos < capacity:
                        assert local is not None
                        pieces += 1
                        self.assertLess(pieces, MOST, f'{where}: the walk does not end')
                        self.assertGreater(local.distance, T0, where)
                        value, slope, curve = local.piece
                        end = min(pos + local.distance, capacity)
                        width = end - pos
                        self.assertGreater(end, pos, where)
                        if width < SHORT:
                            short[' + '.join(sorted({change.rule for change in local.changes})) or 'capacity'] += 1
                        else:
                            for at in (width / 4, width / 2, 3 * width / 4, width - T0):
                                gap = abs(value + slope * at + curve * at * at - plain(facts, pos + at, convert))
                                if gap > worst[0]:
                                    worst = (gap, f'{where} at {pos + at!r} (tolerance {tol:.3g})')
                                self.assertLessEqual(gap, tol, f'{where}: piece from {pos!r} misses the plain margin '
                                                               f'{at!r} past it by {gap!r}')
                                counted['predictions compared with the plain margin'] += 1
                            rise = plain(facts, pos + 3 * width / 4, convert) - plain(facts, pos + width / 4, convert)
                            self.assertAlmostEqual(rise / (width / 2), slope + curve * width, delta=4 * tol / width + 1e-12,
                                                   msg=f'{where}: slope of the piece from {pos!r}')
                            counted['slopes compared'] += 1
                        if end >= capacity:
                            break
                        following = tracing.local(year, facts, end, convert)
                        behind = tracing.local(year, facts, end, convert, side=-1)
                        assert following is not None and behind is not None
                        if width >= SHORT:
                            # Looking back from the end, the same piece is found and it reaches back to its start.
                            self.assertAlmostEqual(behind.piece[0], value + slope * width + curve * width * width,
                                                   delta=tol, msg=f'{where}: looking back from {end!r}')
                            self.assertAlmostEqual(behind.piece[1], slope + 2 * curve * width, delta=4 * tol / width + 1e-12,
                                                   msg=f'{where}: slope looking back from {end!r}')
                            self.assertAlmostEqual(behind.distance, width, delta=2 * T0, msg=f'{where}: {end!r}')
                            counted['pieces found again looking back from their end'] += 1
                        if end + T0 <= capacity:
                            past = width + T0
                            step = plain(facts, end + T0, convert) - (value + slope * past + curve * past * past)
                            turn = abs(following.piece[1] - (slope + 2 * curve * width))
                            declared = sorted({change.rule for change in local.changes if change.jump})
                            if abs(step) > JUMP + T0 * turn + tol:
                                self.assertTrue(declared, f'{where}: the margin steps by {step!r} at {end!r} and no '
                                                          f'jump is declared there')
                                counted['piece ends with a declared jump and a step'] += 1
                            elif declared:
                                flat_jumps[' + '.join(declared)] += 1
                            else:
                                counted['piece ends that are continuous, as declared'] += 1
                        pos, local = end, following
                    counted['passes walked'] += 1
                    counted['pieces'] += pieces
                    longest = max(longest, pieces)
            waiting = dict(tracing.waiting)
        self.assertGreater(counted['predictions compared with the plain margin'], 20_000)
        REPORT.extend([
            f'{len(years)} years ({len(schedule_cases.constructed())} constructed)',
            *(f'{count} {name}' for name, count in sorted(counted.items())),
            f'most pieces in one pass {longest}',
            f'largest gap {worst[0]:.3g} in {worst[1]}',
            f'{sum(short.values())} pieces under {SHORT} dollars not probed, by the rules at their end: {dict(short) or "none"}',
            f'{sum(flat_jumps.values())} declared jumps with no step in the margin, by rule: {dict(flat_jumps) or "none"}',
            f'passes waiting for the state schedules, by state quote: {waiting or "none"}',
        ])
