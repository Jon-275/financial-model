"""Compare owner-level MFS allocation and cash against independent 2026 evidence."""

from dataclasses import replace
from decimal import Decimal as D
import unittest

from mfs_reference_quote import Brokerage, MfsFacts, Owner, quote_mfs
from risk_engine.mfs_allocation import (
    BrokeragePool, FilingOwner, JurisdictionAmounts, MfsHousehold, ReturnAllocation,
    ReturnObligation, UnsupportedMfsCase, evaluate_mfs_trial,
)


class MfsAllocationTests(unittest.TestCase):
    def setUp(self) -> None:
        """Build the fictional California household used by the independent quote."""
        self.owners = (
            FilingOwner('A', 45, 'MFS', 'MFS', 'standard', 'community', D('175000'),
                        JurisdictionAmounts(D('2000'), D('5000')), True),
            FilingOwner('B', 44, 'MFS', 'MFS', 'standard', 'community', D('65000'),
                        JurisdictionAmounts(D(0), D(0)), True),
        )
        self.household = MfsHousehold(2026, 'CA', 'ca-individual-v1', True, True, ())
        self.pool = BrokeragePool('pool-001', 'community', None, D('100000'),
                                  JurisdictionAmounts(D('20000'), D('20000')), True)

    def test_adjacent_draws_match_the_independent_return_ledger_and_cash_boundary(self) -> None:
        """Only the second stored-money candidate covers all spending and tax."""
        for draw, margin in ((D('25000'), D('-.718')), (D('25001'), D('.0572'))):
            with self.subTest(draw=draw):
                expected = quote_mfs(
                    MfsFacts(2026, 'full-year US and CA', True, 'community covered employee wages', ()),
                    (Owner('A', 45, 'MFS', 'MFS', 'standard', D('175000'), D('2000'), D('5000'), True),
                     Owner('B', 44, 'MFS', 'MFS', 'standard', D('65000'), D(0), D(0), True)),
                    Brokerage('community long-term gain', D('100000'), D('20000'), D('20000')),
                    draw, D('189990'),
                )
                returns = {ret.owner_id: ret for ret in expected.returns}
                priced: list[str] = []

                def price(owner: ReturnAllocation) -> ReturnObligation:
                    """Independently compare every funding input before supplying tax evidence."""
                    ref = returns[owner.taxpayer_id]
                    priced.append(owner.taxpayer_id)
                    self.assertEqual(owner.actual_covered_wages, ref.actual_covered_wages)
                    self.assertEqual(owner.income_tax_wages, ref.allocated_taxable_wages)
                    self.assertEqual(owner.pool_id, self.pool.pool_id)
                    self.assertEqual(owner.brokerage_proceeds, draw / 2)
                    self.assertEqual(owner.basis_released.federal, expected.federal_basis_released / 2)
                    self.assertEqual(owner.basis_released.california, expected.california_basis_released / 2)
                    self.assertEqual(owner.realized_gain.federal, ref.federal_capital.allocated_gain)
                    self.assertEqual(owner.realized_gain.california, ref.california_capital.allocated_gain)
                    self.assertEqual(owner.opening_losses.federal, ref.federal_capital.opening_loss)
                    self.assertEqual(owner.opening_losses.california, ref.california_capital.opening_loss)
                    return ReturnObligation(
                        owner, ref.federal_regular + ref.federal_amt + ref.niit,
                        ref.california_regular,
                        ref.social_security + ref.medicare + ref.additional_medicare + ref.california_sdi,
                        JurisdictionAmounts(ref.federal_capital.closing_loss, ref.california_capital.closing_loss),
                    )

                result = evaluate_mfs_trial(self.household, self.owners, self.pool, draw, D('189990'), price)
                self.assertEqual(priced, ['A', 'B'])
                self.assertEqual(result.gross_wages, D('240000'))
                self.assertEqual(result.brokerage_draw, draw)
                self.assertEqual(result.tax_and_payroll, expected.tax_and_payroll)
                self.assertEqual(result.cash_margin, margin)
                self.assertEqual(result.cash_covered, expected.cash_covered)
                self.assertEqual(result.closing_basis,
                                 JurisdictionAmounts(expected.federal_closing_basis, expected.california_closing_basis))

    def test_separate_pool_preserves_both_bases_and_credits_only_the_named_owner(self) -> None:
        """Keep the separate sale on the owner’s return and count its household cash once."""
        pool = replace(self.pool, classification='separate', owner_id='B',
                       adjusted_basis=JurisdictionAmounts(D('20000'), D('30000')))
        trial = evaluate_mfs_trial(self.household, self.owners, pool, D('12500'), D('250000'), price_zero)
        a, b = trial.allocations
        self.assertEqual((a.taxpayer_id, b.taxpayer_id), ('A', 'B'))
        self.assertEqual((a.brokerage_proceeds, b.brokerage_proceeds), (0, 12500))
        self.assertEqual(a.realized_gain, JurisdictionAmounts(D(0), D(0)))
        self.assertEqual(b.realized_gain, JurisdictionAmounts(D('10000'), D('8750')))
        self.assertEqual(trial.closing_basis, JurisdictionAmounts(D('17500'), D('26250')))
        self.assertEqual(trial.closing_value, 87500)
        self.assertEqual(trial.cash_margin, 2500)

    def test_trial_retries_do_not_modify_opening_owner_losses_or_basis(self) -> None:
        """Two trials always begin from the same immutable position."""
        a = replace(self.owners[0], opening_losses=JurisdictionAmounts(D('10000'), D('9000')))
        owners = (a, self.owners[1])

        def keep_residual(owner: ReturnAllocation) -> ReturnObligation:
            """Supply the independent carryover for the $10,000 sale."""
            amounts = JurisdictionAmounts(D('4500'), D('3500')) if owner.taxpayer_id == 'A' else owner.opening_losses
            return ReturnObligation(owner, D(0), D(0), D(0), amounts)

        first = evaluate_mfs_trial(self.household, owners, self.pool, D('10000'), D('100000'), keep_residual)
        evaluate_mfs_trial(self.household, owners, self.pool, D('24000'), D('100000'), price_zero)
        self.assertEqual(evaluate_mfs_trial(self.household, owners, self.pool, D('10000'),
                                           D('100000'), keep_residual), first)
        self.assertEqual(first.obligations[0].closing_losses, JurisdictionAmounts(D('4500'), D('3500')))
        self.assertEqual(owners[0].opening_losses, JurisdictionAmounts(D('10000'), D('9000')))
        self.assertEqual(self.pool.adjusted_basis, JurisdictionAmounts(D('20000'), D('20000')))

    def test_unsupported_facts_fail_before_pricing_either_return(self) -> None:
        """Require identified owners and supported facts before making a cash quote."""
        a, b = self.owners
        for reason, household, owners, pool in (
            ('tax_year', replace(self.household, tax_year=2027), (a, b), self.pool),
            ('state_policy', replace(self.household, state_policy_version='unknown'), (a, b), self.pool),
            ('residency', replace(self.household, full_year_residents_and_ca_domicile=False), (a, b), self.pool),
            ('marriage', replace(self.household, married_and_cohabiting_full_year=False), (a, b), self.pool),
            ('tax_items', replace(self.household, unsupported_items=('pension',)), (a, b), self.pool),
            ('taxpayer_id', self.household, (a, replace(b, taxpayer_id='A')), self.pool),
            ('filing_election', self.household, (replace(a, california_status='Single'), b), self.pool),
            ('deductions', self.household, (replace(a, deductions='itemized'), b), self.pool),
            ('wage_classification', self.household, (replace(a, wages_classification='separate'), b), self.pool),
            ('loss_ownership', self.household, (replace(a, verified_loss_owner=False), b), self.pool),
            ('brokerage_classification', self.household, (a, b), replace(self.pool, classification='unknown')),
            ('holding_period', self.household, (a, b), replace(self.pool, long_term_only=False)),
            ('brokerage_owner', self.household, (a, b), replace(self.pool, classification='separate', owner_id='C')),
            ('brokerage_owner', self.household, (a, b), replace(self.pool, owner_id='B')),
            ('brokerage_basis', self.household, (a, b),
             replace(self.pool, adjusted_basis=JurisdictionAmounts(D('100001'), D('20000')))),
        ):
            with self.subTest(reason=reason):
                with self.assertRaises(UnsupportedMfsCase) as failure:
                    evaluate_mfs_trial(household, owners, pool, D('25000'), D('189990'), never_price)
                self.assertEqual(failure.exception.reason, reason)

    def test_bad_amounts_and_return_owner_mismatches_are_refused(self) -> None:
        """Reject unpriceable draws and avoid attaching the wrong return to an owner."""
        for draw, reason in ((D('100001'), 'draw_amount'), (D('NaN'), 'amount'), (D('-1'), 'amount')):
            with self.subTest(draw=draw):
                with self.assertRaises(UnsupportedMfsCase) as failure:
                    evaluate_mfs_trial(self.household, self.owners, self.pool, draw, D('189990'), never_price)
                self.assertEqual(failure.exception.reason, reason)

        def wrong_owner(owner: ReturnAllocation) -> ReturnObligation:
            """Simulate a return-pricing implementation that crosses owner ledgers."""
            other = 'B' if owner.taxpayer_id == 'A' else 'A'
            return price_zero(replace(owner, taxpayer_id=other))

        with self.assertRaises(UnsupportedMfsCase) as mismatch:
            evaluate_mfs_trial(self.household, self.owners, self.pool, D('25000'), D('189990'), wrong_owner)
        self.assertEqual(mismatch.exception.reason, 'return_owner')

    def test_reject_a_stale_price_for_the_same_owner_and_another_draw(self) -> None:
        """Match each priced return to this trial’s allocation, even with the same taxpayer."""
        prior = evaluate_mfs_trial(self.household, self.owners, self.pool, D('25000'), D('189990'), price_zero)

        def stale(owner: ReturnAllocation) -> ReturnObligation:
            """Return a previously priced trial for exactly the same taxpayer."""
            return next(price for price in prior.obligations if price.taxpayer_id == owner.taxpayer_id)

        with self.assertRaisesRegex(UnsupportedMfsCase, 'selected trial allocation') as mismatch:
            evaluate_mfs_trial(self.household, self.owners, self.pool, D('25001'), D('189990'), stale)
        self.assertEqual(mismatch.exception.reason, 'return_allocation')

    def test_no_brokerage_assets_keeps_both_owner_returns(self) -> None:
        """A zero balance allows a zero draw and still prices each return."""
        empty = replace(self.pool, value=D(0), adjusted_basis=JurisdictionAmounts(D(0), D(0)))
        trial = evaluate_mfs_trial(self.household, self.owners, empty, D(0), D('240001'), price_zero)
        self.assertEqual(trial.closing_value, 0)
        self.assertEqual(trial.cash_margin, -1)
        self.assertEqual([return_.taxpayer_id for return_ in trial.obligations], ['A', 'B'])

    def test_reject_return_loss_transfers_or_overuse(self) -> None:
        """No loss can move to the other owner or be deducted beyond the cap."""
        for losses in (JurisdictionAmounts(D('100000'), D(0)), JurisdictionAmounts(D(0), D(0))):
            def wrong_carryover(owner: ReturnAllocation) -> ReturnObligation:
                """Simulate an invalid federal or state closing loss."""
                return replace(price_zero(owner), closing_losses=losses)

            with self.subTest(losses=losses), self.assertRaisesRegex(UnsupportedMfsCase, 'closing loss'):
                evaluate_mfs_trial(self.household, self.owners, self.pool, D(0), D('189990'), wrong_carryover)


def price_zero(owner: ReturnAllocation) -> ReturnObligation:
    """Price a synthetic allocation without adding a tax scenario to these tests."""
    losses = JurisdictionAmounts(max(D(0), owner.opening_losses.federal - owner.realized_gain.federal),
                                 max(D(0), owner.opening_losses.california - owner.realized_gain.california))
    return ReturnObligation(owner, D(0), D(0), D(0), losses)


def never_price(owner: ReturnAllocation) -> ReturnObligation:
    """Fail if invalid facts are sent to return pricing."""
    raise AssertionError('Return pricing started before inputs were verified.')
