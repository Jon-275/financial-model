"""Check the released split of a total draw across accounts, by hand, and that the search uses it."""

from __future__ import annotations

from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

import funding_s3
from risk_engine import workbook_cent_requests
from risk_engine import funding
from risk_engine.allocation import AllocationFacts, allocation_facts, plain_draws
from risk_engine.funding import FundingInputs

CASH = FundingInputs(
    cash_income=0.0, required_spending=0.0, hsa_paid=0.0, opening_tax_payable=0.0,
    taxable_available=100.0, traditional_available=200.0, roth_available=50.0, mandatory=30.0, headroom=40.0,
    opening_traditional=300.0, basis_ratio=0.5, requested_conversion=150.0, order=1, conversion_allowed=True)


class PlainDrawTests(TestCase):
    """Brokerage 100, traditional 200 (30 mandatory), Roth 50: each draw's split, worked by hand."""

    def test_the_takeover_draws_follow_the_withdrawal_order(self) -> None:
        """Order 1 sells the brokerage after the mandatory 30; order 2 first fills 40 of headroom."""
        self.assertEqual(allocation_facts(CASH), AllocationFacts(
            100.0, 200.0, 50.0, 30.0, 40.0, 300.0, 150.0, 1, 30.0, 130.0, 300.0, 350.0))
        second = allocation_facts(replace(CASH, order=2))
        self.assertEqual((second.broker_low, second.broker_high, second.traditional_high, second.capacity),
                         (70.0, 170.0, 300.0, 350.0))
        wide = allocation_facts(replace(CASH, order=2, headroom=500.0))
        self.assertEqual((wide.broker_low, wide.broker_high), (200.0, 300.0))

    def test_order_one_draws_brokerage_then_traditional_then_roth(self) -> None:
        """A draw below the mandatory amount still takes the mandatory amount."""
        facts = allocation_facts(CASH)
        for draw, expected in (
            (0.0, (0.0, 30.0, 0.0)), (30.0, (0.0, 30.0, 0.0)), (80.0, (50.0, 30.0, 0.0)),
            (130.0, (100.0, 30.0, 0.0)), (200.0, (100.0, 100.0, 0.0)), (300.0, (100.0, 200.0, 0.0)),
            (320.0, (100.0, 200.0, 20.0)), (350.0, (100.0, 200.0, 50.0)), (400.0, (100.0, 200.0, 50.0)),
        ):
            self.assertEqual(plain_draws(facts, draw, False), (*expected, 0.0), draw)

    def test_order_two_fills_headroom_from_the_traditional_account_first(self) -> None:
        """Traditional pays up to 70, then the brokerage, then traditional again."""
        facts = allocation_facts(replace(CASH, order=2))
        for draw, expected in (
            (50.0, (0.0, 50.0, 0.0)), (70.0, (0.0, 70.0, 0.0)), (120.0, (50.0, 70.0, 0.0)),
            (170.0, (100.0, 70.0, 0.0)), (250.0, (100.0, 150.0, 0.0)), (350.0, (100.0, 200.0, 50.0)),
        ):
            self.assertEqual(plain_draws(facts, draw, False), (*expected, 0.0), draw)

    def test_a_conversion_is_capped_by_the_request_the_balance_and_in_order_two_the_headroom(self) -> None:
        """Request 150 of an opening 300: what is left after the draw, and the unused headroom, cap it."""
        first = allocation_facts(CASH)
        self.assertEqual(plain_draws(first, 80.0, True)[3], 150.0)
        self.assertEqual(plain_draws(first, 300.0, True)[3], 100.0)
        self.assertEqual(plain_draws(first, 300.0, False)[3], 0.0)
        second = allocation_facts(replace(CASH, order=2))
        self.assertEqual(plain_draws(second, 50.0, True)[3], 20.0)
        self.assertEqual(plain_draws(second, 120.0, True)[3], 0.0)
        self.assertEqual(plain_draws(second, 0.0, True)[3], 40.0)

    def test_an_exhausted_account_pays_its_balance_itself(self) -> None:
        """At a takeover draw the balance is returned, not a difference a last bit short of it."""
        cash = replace(CASH, taxable_available=0.1, traditional_available=0.2, roth_available=0.3, mandatory=0.0)
        facts = allocation_facts(cash)
        self.assertEqual(plain_draws(facts, facts.capacity, False)[:3], (0.1, 0.2, 0.3))
        self.assertEqual(plain_draws(facts, facts.traditional_high, False)[:2], (0.1, 0.2))

    def test_the_funding_search_splits_draws_with_this_function_and_these_facts(self) -> None:
        """The search holds no second copy of the split: it calls ``plain_draws`` on ``allocation_facts``."""
        search = funding_s3._FundingSearch.__new__(funding_s3._FundingSearch)
        search.allocation = allocation_facts(CASH)
        with patch.object(workbook_cent_requests, 'plain_draws', return_value=(1.0, 2.0, 3.0, 4.0)) as split:
            self.assertEqual(search._draws(80.0, True), (1.0, 2.0, 3.0, 4.0))
        split.assert_called_once_with(search.allocation, 80.0, True)
