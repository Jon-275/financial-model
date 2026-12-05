"""Post the exact privately selected Missouri sale and separate year-end cash."""

from dataclasses import replace
from decimal import Decimal as D
from unittest import TestCase

from risk_engine import missouri_signed_posting as posting
from risk_engine.missouri_signed_intervals import select_signed_gain_draw
from risk_engine.missouri_signed_quote import MissouriSignedGainPolicy
from risk_engine.owned_brokerage import BrokerageAmounts
import test_risk_missouri_signed_quote as fixtures


class MissouriSignedPostingTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Reuse the same dated schedules and approved holding facts."""
        cls.fixture = fixtures.MissouriSignedQuoteTests()
        cls.fixture.setUpClass()

    def joint(self) -> MissouriSignedGainPolicy:
        """Use the approved Joint opening with two actual long-term assets."""
        positions = (('6004.005', '4503.00375'), ('6000.005', '4800.004'))
        return MissouriSignedGainPolicy(self.fixture.case(('45000', '15000'), positions), self.fixture.joint_year)

    def test_same_sale_posts_to_retained_securities_and_separate_cash(self) -> None:
        """Reconcile the independent matched base and 10 percent loss results."""
        policy = self.joint()
        selected = select_signed_gain_draw(policy, D(60000), D(63000))
        base = posting.post_signed_gain_draw(policy, selected, spendable_income=D(60000), bills=D(63000),
                                            security_return=0.)
        matched = posting.post_signed_gain_draw(policy, selected, spendable_income=D(60000), bills=D(63000),
                                               security_return=0.)
        loss = posting.post_signed_gain_draw(policy, selected, spendable_income=D(60000), bills=D(63000),
                                            security_return=-.10)
        self.assertEqual(matched, base)
        self.assertEqual(base.draw.requested, D('6587.98'))
        self.assertEqual(base.securities.sales, selected.quote.sales)
        self.assertEqual(loss.securities.sales, base.securities.sales)
        self.assertEqual(base.securities.closing, (BrokerageAmounts(D(0), D(0)),
                                                  BrokerageAmounts(D('5416.03'), D('4332.824'))))
        self.assertEqual(loss.securities.closing, (BrokerageAmounts(D(0), D(0)),
                                                  BrokerageAmounts(D('4874.427'), D('4332.824'))))
        self.assertEqual(base.cash_by_owner, (D(0), D('.0054')))
        self.assertEqual(loss.cash_by_owner, base.cash_by_owner)
        self.assertEqual((loss.loss_carry, loss.shortfall), (D(0), D(0)))

    def test_loss_carry_is_independent_of_retained_value_and_unpaid_cash(self) -> None:
        """Keep an allowed annual loss separate from the next year's carry."""
        for value, basis, bills, draw, ending, remaining_basis, cash, carry, shortfall in (
            ('10000', '14000', '50500', '9266.36', '733.64', '1027.096', '.005', '706.544', '0'),
            ('10000.005', '14000.007', '51300', '10000.005', '0', '0', '0', '1000.002', '66.35'),
        ):
            with self.subTest(value=value):
                case = self.fixture.case(('45000',), ((value, basis),))
                policy = MissouriSignedGainPolicy(case, self.fixture.single_year)
                selected = select_signed_gain_draw(policy, D(45000), D(bills))
                result = posting.post_signed_gain_draw(policy, selected, spendable_income=D(45000), bills=D(bills),
                                                       security_return=0.)
                self.assertEqual(result.draw.requested, D(draw))
                self.assertEqual(result.draw.quote.federal_capital_line, D(-3000))
                self.assertEqual(result.securities.closing, (BrokerageAmounts(D(ending), D(remaining_basis)),))
                self.assertEqual((result.cash_by_owner, result.loss_carry, result.shortfall),
                                 ((D(cash),), D(carry), D(shortfall)))

    def test_changed_cash_recipient_or_cash_facts_require_a_new_selection(self) -> None:
        """Refuse stale owner or budget facts even when the numeric quote would tie."""
        policy = self.joint()
        selected = select_signed_gain_draw(policy, D(60000), D(63000))
        reassigned = replace(policy, case=replace(policy.case, ownership=replace(policy.case.ownership, deposit_owner=1)))
        self.assertEqual(selected.quote, reassigned.quote(selected.requested))
        with self.assertRaisesRegex(ValueError, 'Select a new.*current'):
            posting.post_signed_gain_draw(reassigned, selected, spendable_income=D(60000), bills=D(63000),
                                          security_return=0.)
        with self.assertRaisesRegex(ValueError, 'Select a new.*current'):
            posting.post_signed_gain_draw(policy, selected, spendable_income=D(59999), bills=D(62999),
                                          security_return=0.)
        refreshed = select_signed_gain_draw(reassigned, D(60000), D(63000))
        settled = posting.post_signed_gain_draw(reassigned, refreshed, spendable_income=D(60000), bills=D(63000),
                                               security_return=0.)
        self.assertEqual(settled.cash_by_owner, (D('.0054'), D(0)))

    def test_refuses_changed_sale_or_margin_before_using_the_owner_posting(self) -> None:
        """Reject a changed quote even if returns or surplus would hide the error."""
        policy = self.joint()
        selected = select_signed_gain_draw(policy, D(60000), D(63000))
        first, second = selected.quote.sales
        altered = replace(selected.quote, sales=(first, replace(second, basis_removed=D('467.17'))))
        for bad in (replace(selected, quote=altered), replace(selected, margin=D('.02'))):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'does not match the repriced'):
                posting.post_signed_gain_draw(policy, bad, spendable_income=D(60000), bills=D(63000),
                                              security_return=.25)
        with self.assertRaisesRegex(ValueError, 'exceeds owned opening assets'):
            posting.post_signed_gain_draw(policy, replace(selected, requested=D('12004.02')),
                                          spendable_income=D(60000), bills=D(63000), security_return=.25)
        with self.assertRaisesRegex(ValueError, 'exact decimal amounts'):
            replace(selected, margin=.0054)
        with self.assertRaisesRegex(ValueError, 'Classify the retained worthless'):
            posting.post_signed_gain_draw(policy, selected, spendable_income=D(60000), bills=D(63000),
                                          security_return=-1.)
