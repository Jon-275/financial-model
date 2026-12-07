"""Require the Python tax engine to price every recorded state case bit for bit."""

from __future__ import annotations

from unittest import TestCase

import state_quote_baseline as baseline


# Pinned so that any change to the recorded pricing shows in review.
DIGEST = '1fad79375c1fab68f7c1bec04f4659a107ba8bb22ee7e62ac7ff3890c56018cb'


class StateQuoteBaselineTests(TestCase):
    """The state quote refactor must not move one bit of any recorded result."""

    @classmethod
    def setUpClass(cls) -> None:
        """Price the grid once with this checkout."""
        cls.stored = baseline.read()
        cls.current = baseline.price_all()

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

    def test_florida_and_texas_price_identically(self) -> None:
        """Neither state taxes income, so matched settings give the same results."""
        for key, rows in self.stored.items():
            if key.startswith('fl-individual-v1|'):
                texas = 'tx-individual-v1|' + key.split('|', 1)[1]
                self.assertEqual(rows, self.stored[texas], key)
