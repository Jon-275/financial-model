"""Require the plain state arithmetic to price every recorded state case bit for bit, and the engine within the gap bound.

The record predates stage S3. Since S3 the engine prices state tax through the schedules,
so the record is held by the plain arithmetic the stages before used (``state_plain``), and
the engine to it within U2's bound (``state_gap.GAP_ULPS`` units in the last place of the
row's largest amount); the count of rows that move is printed.
"""

from __future__ import annotations

from math import isfinite, ulp
from typing import Any
from unittest import TestCase

import state_gap
import state_plain
import state_quote_baseline as baseline


# Pinned so that any change to the recorded pricing shows in review.
DIGEST = '39a6777633920e503a2ad15953e502332cc5e16d856717101a00ec46bdf11d0c'


# Since the schedules read each band from its floor and follow the return's steps, no recorded row moves.
ROWS, MOVED = 1096, 0


def numbers(value: Any) -> list[float]:
    """Return every recorded number of a row in order, hex strings read as doubles."""
    if isinstance(value, dict):
        return [number for key in sorted(value) for number in numbers(value[key])]
    if isinstance(value, list):
        return [number for item in value for number in numbers(item)]
    if isinstance(value, str) and value.startswith(('0x', '-0x')):
        return [float.fromhex(value)]
    if isinstance(value, str) and value in ('inf', '-inf'):
        return [float(value)]
    return []


class StateQuoteBaselineTests(TestCase):
    """The state quote refactor must not move one bit of any recorded result."""

    @classmethod
    def setUpClass(cls) -> None:
        """Price the grid once with this checkout."""
        cls.stored = baseline.read()
        with state_plain.undone():
            cls.current = baseline.price_all()
        cls.engine = baseline.price_all()

    def test_record_is_pinned(self) -> None:
        """The stored file is the reviewed one."""
        self.assertEqual(baseline.digest(), DIGEST)

    def test_every_setting_is_recorded(self) -> None:
        """CA, FL, TX and both Kansas policies, with both statuses and the dated CA credit, are covered."""
        self.assertEqual(set(self.stored), {setting.key for setting in baseline.settings()})
        self.assertEqual(len(self.stored), 84)

    def test_every_recorded_result_is_reproduced_exactly(self) -> None:
        """Each tax result, cash quote, payroll split and cutoff list matches its record exactly."""
        for key, rows in self.stored.items():
            with self.subTest(setting=key):
                self.assertEqual(self.current[key], rows)

    def test_the_engine_prices_every_recorded_result_within_the_gap_bound(self) -> None:
        """Every number of every row is the record's, or within the gap bound of the row's largest amount."""
        rows = moved = 0
        for key, stored in self.stored.items():
            for was, now in zip(stored, self.engine[key], strict=True):
                pairs = list(zip(numbers(was), numbers(now), strict=True))
                bound = state_gap.GAP_ULPS * ulp(max((abs(a) for a, _ in pairs if isfinite(a)), default=0.0))
                self.assertEqual([(a, b) for a, b in pairs if abs(a - b) > bound], [], key)
                rows += 1
                moved += any(a != b for a, b in pairs)
        print(f'\nstate quote record: {moved} of {rows} rows move within the gap bound at stage S3')
        self.assertEqual((rows, moved), (ROWS, MOVED))

    def test_florida_and_texas_price_identically(self) -> None:
        """Neither state taxes income, so matched settings give the same results."""
        for key, rows in self.stored.items():
            if key.startswith('fl-individual-v1|'):
                texas = 'tx-individual-v1|' + key.split('|', 1)[1]
                self.assertEqual(rows, self.stored[texas], key)
