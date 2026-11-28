"""Verify the production 2026 return pricer against the independent MFS evidence."""

from dataclasses import replace
from decimal import Decimal as D
import unittest

from mfs_reference_quote import Brokerage, MfsFacts, Owner, quote_mfs
from risk_engine.mfs_allocation import (
    BrokeragePool, FilingOwner, JurisdictionAmounts, MfsHousehold, MfsCashTrial,
    UnsupportedMfsCase, evaluate_mfs_trial,
)
from risk_engine.mfs_tax import Mfs2026Return, fund_mfs_2026, price_mfs_2026_return


class Mfs2026PricingTests(unittest.TestCase):
    def setUp(self) -> None:
        """Supply the fictional owners and classified pool used in the oracle."""
        self.household = MfsHousehold(2026, 'CA', 'ca-individual-v1', True, True, ())
        self.owners = (
            FilingOwner('A', 45, 'MFS', 'MFS', 'standard', 'community', D('175000'),
                        JurisdictionAmounts(D('2000'), D('5000')), True),
            FilingOwner('B', 44, 'MFS', 'MFS', 'standard', 'community', D('65000'),
                        JurisdictionAmounts(D(0), D(0)), True),
        )
        self.pool = BrokeragePool('taxable', 'community', None, D('100000'),
                                  JurisdictionAmounts(D('20000'), D('20000')), True)

    def price(self, draw: str) -> MfsCashTrial:
        """Price the entire trial with the production return function."""
        return evaluate_mfs_trial(self.household, self.owners, self.pool, D(draw), D('189990'),
                                  price_mfs_2026_return)

    def test_exact_cash_boundary_and_owner_components_match_the_oracle(self) -> None:
        """Use actual earnings for payroll while allocating income tax wages."""
        for draw, margin in (('25000', '-.718'), ('25001', '.0572')):
            with self.subTest(draw=draw):
                expected = quote_mfs(
                    MfsFacts(2026, 'full-year US and CA', True, 'community covered employee wages', ()),
                    (Owner('A', 45, 'MFS', 'MFS', 'standard', D('175000'), D('2000'), D('5000'), True),
                     Owner('B', 44, 'MFS', 'MFS', 'standard', D('65000'), D(0), D(0), True)),
                    Brokerage('community long-term gain', D('100000'), D('20000'), D('20000')),
                    D(draw), D('189990'),
                )
                result = self.price(draw)
                self.assertEqual(result.cash_margin, D(margin))
                self.assertEqual(result.tax_and_payroll, expected.tax_and_payroll)
                self.assertEqual(result.cash_covered, expected.cash_covered)
                for actual, reference in zip(result.obligations, expected.returns, strict=True):
                    self.assertIsInstance(actual, Mfs2026Return)
                    self.assertEqual(actual.taxpayer_id, reference.owner_id)
                    self.assertEqual(actual.federal_agi, reference.federal_agi)
                    self.assertEqual(actual.california_agi, reference.california_agi)
                    self.assertEqual(actual.federal_regular, reference.federal_regular)
                    self.assertEqual(actual.federal_tentative_amt, reference.federal_tentative_amt)
                    self.assertEqual(actual.federal_amt, reference.federal_amt)
                    self.assertEqual(actual.niit, reference.niit)
                    self.assertEqual(actual.california_income_tax, reference.california_regular)
                    self.assertEqual(actual.social_security, reference.social_security)
                    self.assertEqual(actual.medicare, reference.medicare)
                    self.assertEqual(actual.additional_medicare, reference.additional_medicare)
                    self.assertEqual(actual.california_sdi, reference.california_sdi)
                    self.assertEqual(actual.total, reference.tax_and_payroll)

    def test_capital_carryovers_and_distinct_basis_stay_with_the_right_return(self) -> None:
        """Use the $1,500 cap separately and retain California basis adjustments."""
        a, b = self.owners
        self.owners = replace(a, opening_losses=JurisdictionAmounts(D('10000'), D('9000'))), b
        res = self.price('10000')
        self.assertEqual(res.obligations[0].closing_losses, JurisdictionAmounts(D('4500'), D('3500')))
        self.assertEqual(res.obligations[1].closing_losses, JurisdictionAmounts(D(0), D(0)))
        self.assertEqual(res.obligations[0].federal_agi, 118500)
        self.assertEqual(res.obligations[1].federal_agi, 124000)

        self.owners = a, b
        same_basis = self.price('25000')
        self.pool = replace(self.pool, adjusted_basis=JurisdictionAmounts(D('20000'), D('30000')))
        different_basis = self.price('25000')
        for first, second in zip(same_basis.obligations, different_basis.obligations, strict=True):
            self.assertEqual(first.federal_income_tax, second.federal_income_tax)
            self.assertEqual(first.california_income_tax - second.california_income_tax, D('116.25'))

    def test_choose_the_first_fundable_draw_and_preserve_a_shortfall_at_the_limit(self) -> None:
        """Select the same adjacent dollar as the independent return ledger."""
        args = self.household, self.owners, self.pool, D('189990')
        funded = fund_mfs_2026(*args, max_draw=60_000)
        self.assertEqual(funded, self.price('25001'))
        limited = fund_mfs_2026(*args, max_draw=25_000)
        self.assertEqual(limited, self.price('25000'))
        self.assertFalse(limited.cash_covered)
        self.assertEqual(fund_mfs_2026(*args, max_draw=0), self.price('0'))

    def test_funding_search_reports_unsupported_limits_and_can_start_at_zero(self) -> None:
        """Refuse a range outside the pricing policy and avoid selling when wages suffice."""
        args = self.household, self.owners, self.pool, D('189990')
        with self.assertRaisesRegex(UnsupportedMfsCase, 'income'):
            fund_mfs_2026(*args, max_draw=100_000)
        with self.assertRaisesRegex(UnsupportedMfsCase, 'whole-dollar limit'):
            fund_mfs_2026(*args, max_draw=100_001)
        covered = fund_mfs_2026(*args[:3], D('1'), max_draw=60_000)
        self.assertEqual(covered.brokerage_draw, D(0))
        self.assertTrue(covered.cash_covered)

    def test_niit_bounds_by_owner_and_one_earner_maxes_social_security(self) -> None:
        """Exercise NIIT on either side of the threshold and actual payroll bases."""
        for draw, niit_a, niit_b in (('17497.50', '0', '75.962'), ('17500', '0', '76'), ('17502.50', '.038', '76.038')):
            with self.subTest(draw=draw):
                a, b = self.price(draw).obligations
                self.assertEqual((a.niit, b.niit), (D(niit_a), D(niit_b)))
        a, b = self.owners
        self.owners = replace(a, actual_covered_wages=D('240000')), replace(b, actual_covered_wages=D(0))
        a, b = self.price('25000').obligations
        self.assertEqual((a.social_security, b.social_security), (11439, 0))
        self.assertEqual((a.medicare, b.medicare), (3480, 0))
        self.assertEqual((a.additional_medicare, b.additional_medicare), (1035, 0))
        self.assertEqual((a.california_sdi, b.california_sdi), (3120, 0))
        self.assertEqual(a.allocation.income_tax_wages, b.allocation.income_tax_wages)

    def test_ordinary_bracket_transition_uses_incremental_rates(self) -> None:
        """Price $1 below and above the $105,700 federal ordinary floor."""
        allocation = self.price('25000').allocations[0]
        for wages, expected in (('121799', '17965.78'), ('121800', '17966'), ('121801', '17966.24')):
            with self.subTest(wages=wages):
                result = price_mfs_2026_return(replace(allocation, income_tax_wages=D(wages)))
                self.assertEqual(result.federal_ordinary, D(expected))

    def test_amt_preferential_gain_cannot_exceed_amt_taxable_income(self) -> None:
        """Cap $50,000 of gain at the $46,401 AMT taxable base per return."""
        a, b = self.owners
        self.owners = (replace(a, actual_covered_wages=D('68002'), opening_losses=JurisdictionAmounts(D(0), D(0))), b)
        self.pool = replace(self.pool, adjusted_basis=JurisdictionAmounts(D(0), D(0)))
        trial = self.price('100000')
        for result in trial.obligations:
            self.assertEqual(result.federal_agi, 116501)
            self.assertEqual(result.federal_ordinary, D('5800.22'))
            self.assertEqual(result.federal_preferential, 7500)
            self.assertEqual(result.federal_tentative_amt, D('6960.15'))
            self.assertEqual(result.federal_amt, 0)

    def test_federal_total_taxable_minimum_and_agi_maximum_are_inclusive(self) -> None:
        """Check exact supported edges separately from unsupported schedule rows."""
        allocation = self.price('25000').allocations[0]
        for at_limit, outside in (('108100', '108099.99'), ('142000', '142000.01')):
            with self.subTest(boundary=at_limit):
                price_mfs_2026_return(replace(allocation, income_tax_wages=D(at_limit)))
                with self.assertRaises(UnsupportedMfsCase) as failure:
                    price_mfs_2026_return(replace(allocation, income_tax_wages=D(outside)))
                self.assertEqual(failure.exception.reason, 'income_range')

    def test_unimplemented_bands_and_return_policies_fail_explicitly(self) -> None:
        """Do not silently extrapolate, borrow Single or price a different policy year."""
        for draw in ('0', '90000'):
            with self.subTest(draw=draw):
                a, b = self.owners
                self.owners = (replace(a, actual_covered_wages=D('145000')), b) if draw == '0' else (a, b)
                with self.assertRaises(UnsupportedMfsCase) as failure:
                    self.price(draw)
                self.assertEqual(failure.exception.reason, 'income_range')
                self.owners = a, b
        allocation = self.price('25000').allocations[0]
        for expected, altered in (
            ('tax_year', replace(allocation, tax_year=2027)),
            ('state_policy', replace(allocation, state_policy=replace(allocation.state_policy, jurisdiction='NV'))),
            ('age', replace(allocation, age=65)),
            ('amount', replace(allocation, realized_gain=JurisdictionAmounts(D('-1'), D(0)))),
        ):
            with self.subTest(reason=expected):
                with self.assertRaises(UnsupportedMfsCase) as failure:
                    price_mfs_2026_return(altered)
                self.assertEqual(failure.exception.reason, expected)
