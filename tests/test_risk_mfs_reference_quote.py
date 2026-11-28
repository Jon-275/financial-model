"""Connect the independent MFS quote to the published 2026 evidence cases."""

from dataclasses import replace
from decimal import Decimal as D
import unittest

from mfs_reference_quote import (
    Brokerage, MfsFacts, Owner, UnsupportedQuoteCase, quote_mfs,
)


class MfsReferenceQuoteTests(unittest.TestCase):
    def setUp(self) -> None:
        """Set up the two-return household in the filing-policy evidence."""
        self.facts = MfsFacts(
            tax_year=2026,
            domicile_and_residence='full-year US and CA',
            married_and_cohabiting_full_year=True,
            wage_classification='community covered employee wages',
            unsupported_tax_items=(),
        )
        self.owners = (
            Owner('A', 45, 'MFS', 'MFS', 'standard', D('175000'), D('2000'), D('5000'), True),
            Owner('B', 44, 'MFS', 'MFS', 'standard', D('65000'), D(0), D(0), True),
        )
        self.brokerage = Brokerage('community long-term gain', D('100000'), D('20000'), D('20000'))

    def test_two_returns_reconcile_to_exact_adjacent_household_draws(self) -> None:
        """Use the independently derived totals at both brokerage candidates."""
        cases = (
            ('25000', '5000', '10000', '75010.718', '-.718'),
            ('25001', '5000.20', '10000.40', '75010.9428', '.0572'),
        )
        for sale, basis, gain, taxes, margin in cases:
            with self.subTest(sale=sale):
                result = quote_mfs(self.facts, self.owners, self.brokerage, D(sale), D('189990'))
                self.assertEqual(result.federal_basis_released, D(basis))
                self.assertEqual(result.california_basis_released, D(basis))
                self.assertEqual(sum(row.actual_covered_wages for row in result.returns), 240000)
                for row in result.returns:
                    self.assertEqual(row.allocated_taxable_wages, 120000)
                    self.assertEqual(row.federal_capital.allocated_gain, D(gain))
                    self.assertEqual(row.california_capital.allocated_gain, D(gain))
                    self.assertEqual(row.federal_capital.closing_loss, 0)
                    self.assertEqual(row.california_capital.closing_loss, 0)
                self.assertEqual(result.tax_and_payroll, D(taxes))
                self.assertEqual(result.cash_margin, D(margin))
                self.assertEqual(result.cash_covered, D(margin) >= 0)

    def test_owner_amounts_match_the_independent_federal_and_state_ledgers(self) -> None:
        """Compare each output without relying on household totals alone."""
        low = quote_mfs(self.facts, self.owners, self.brokerage, D('25000'), D('189990'))
        a, b = low.returns
        self.assertEqual((a.owner_id, b.owner_id), ('A', 'B'))
        self.assertEqual((a.federal_agi, b.federal_agi), (128000, 130000))
        self.assertEqual((a.california_agi, b.california_agi), (125000, 130000))
        self.assertEqual((a.federal_capital.net_long_term_gain, b.federal_capital.net_long_term_gain), (8000, 10000))
        self.assertEqual((a.california_capital.net_long_term_gain, b.california_capital.net_long_term_gain), (5000, 10000))
        self.assertEqual((a.federal_regular, b.federal_regular), (18770, 19070))
        self.assertEqual((a.federal_tentative_amt, b.federal_tentative_amt), (14174, 14474))
        self.assertEqual((a.federal_amt, b.federal_amt), (0, 0))
        self.assertEqual((a.niit, b.niit), (114, 190))
        self.assertEqual((a.california_regular, b.california_regular), (D('7235.859'), D('7700.859')))
        self.assertEqual((a.additional_medicare, b.additional_medicare), (450, 0))
        self.assertEqual((a.california_sdi, b.california_sdi), (2275, 845))
        self.assertEqual((a.tax_and_payroll, b.tax_and_payroll), (D('42232.359'), D('32778.359')))

    def test_owner_specific_losses_survive_and_never_offset_the_other_return(self) -> None:
        """Apply the MFS $1,500 cap by owner and jurisdiction as in the evidence."""
        a = replace(self.owners[0], federal_opening_loss=D('10000'), california_opening_loss=D('9000'))
        quote = quote_mfs(self.facts, (a, self.owners[1]), self.brokerage, D('10000'), D('189990'))
        owner_a, owner_b = quote.returns
        self.assertEqual(owner_a.federal_capital.ordinary_loss_deduction, 1500)
        self.assertEqual(owner_a.california_capital.ordinary_loss_deduction, 1500)
        self.assertEqual(owner_a.federal_capital.closing_loss, 4500)
        self.assertEqual(owner_a.california_capital.closing_loss, 3500)
        self.assertEqual(owner_b.federal_capital.net_long_term_gain, 4000)
        self.assertEqual(owner_b.california_capital.net_long_term_gain, 4000)
        self.assertEqual(owner_b.federal_capital.closing_loss, 0)
        self.assertEqual(owner_b.california_capital.closing_loss, 0)

    def test_one_return_crosses_niit_threshold_at_a_time(self) -> None:
        """At a $125,000 AGI boundary, only excess on that return is taxed."""
        for sale, a_agi, a_niit, b_niit in (
            ('17497.50', 124999, '0', '75.962'),
            ('17500.00', 125000, '0', '76'),
            ('17502.50', 125001, '.038', '76.038'),
        ):
            with self.subTest(sale=sale):
                result = quote_mfs(self.facts, self.owners, self.brokerage, D(sale), D('189990'))
                a, b = result.returns
                self.assertEqual(a.federal_agi, a_agi)
                self.assertEqual((a.niit, b.niit), (D(a_niit), D(b_niit)))

    def test_trial_does_not_change_inputs_and_keeps_each_jurisdictions_basis(self) -> None:
        """An alternative draw is calculated from opening facts each time."""
        mixed_basis = replace(self.brokerage, california_adjusted_basis=D('30000'))
        result = quote_mfs(self.facts, self.owners, mixed_basis, D('25000'), D('189990'))
        self.assertEqual((result.federal_basis_released, result.california_basis_released), (5000, 7500))
        self.assertEqual((result.federal_closing_basis, result.california_closing_basis), (15000, 22500))
        self.assertEqual(result.returns[0].federal_capital.allocated_gain, 10000)
        self.assertEqual(result.returns[0].california_capital.allocated_gain, 8750)
        quote_mfs(self.facts, self.owners, mixed_basis, D('25001'), D('189990'))
        self.assertEqual(quote_mfs(self.facts, self.owners, mixed_basis, D('25000'), D('189990')), result)

    def test_fica_caps_actual_wages_while_allocated_wages_remain_equal(self) -> None:
        """Test a one-earner household and the 2026 Social Security wage cap."""
        a, b = self.owners
        owners = (replace(a, actual_covered_wages=D('240000')), replace(b, actual_covered_wages=D(0)))
        quote = quote_mfs(self.facts, owners, self.brokerage, D('25000'), D('189990'))
        owner_a, owner_b = quote.returns
        self.assertEqual((owner_a.allocated_taxable_wages, owner_b.allocated_taxable_wages), (120000, 120000))
        self.assertEqual((owner_a.social_security, owner_b.social_security), (11439, 0))
        self.assertEqual((owner_a.medicare, owner_b.medicare), (3480, 0))
        self.assertEqual((owner_a.additional_medicare, owner_b.additional_medicare), (1035, 0))
        self.assertEqual((owner_a.california_sdi, owner_b.california_sdi), (3120, 0))

    def test_unsupported_facts_fail_with_the_named_reason(self) -> None:
        """Never infer an election, ambiguous property, or missing assignment."""
        a, b = self.owners
        cases = (
            (replace(self.facts, tax_year=2027), (a, b), self.brokerage, 'tax_year'),
            (replace(self.facts, domicile_and_residence='part-year CA'), (a, b), self.brokerage, 'residency'),
            (replace(self.facts, married_and_cohabiting_full_year=False), (a, b), self.brokerage, 'marriage'),
            (replace(self.facts, wage_classification='unknown'), (a, b), self.brokerage, 'wage_classification'),
            (replace(self.facts, unsupported_tax_items=('Social Security',)), (a, b), self.brokerage, 'tax_items'),
            (self.facts, (replace(a, federal_status='HOH'), b), self.brokerage, 'filing_election'),
            (self.facts, (replace(a, california_status='QSS'), b), self.brokerage, 'filing_election'),
            (self.facts, (replace(a, age=65), b), self.brokerage, 'owner_age'),
            (self.facts, (replace(a, deductions='itemized'), b), self.brokerage, 'deductions'),
            (self.facts, (replace(a, losses_attributed=False), b), self.brokerage, 'loss_ownership'),
            (self.facts, (a, replace(b, owner_id='A')), self.brokerage, 'owners'),
            (self.facts, (a, b), replace(self.brokerage, classification='unknown'), 'brokerage_classification'),
        )
        for facts, owners, brokerage, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaises(UnsupportedQuoteCase) as failure:
                    quote_mfs(facts, owners, brokerage, D('25000'), D('189990'))
                self.assertEqual(failure.exception.reason, reason)

    def test_non_finite_amounts_overdraw_and_out_of_scope_income_fail(self) -> None:
        """Reject inputs for which this fixture class has no reference calculation."""
        cases = (
            (self.brokerage, D('NaN'), 'amount'),
            (self.brokerage, D('-1'), 'amount'),
            (self.brokerage, D('100000.01'), 'brokerage_draw'),
            (replace(self.brokerage, california_adjusted_basis=D('120000')), D('25000'), 'brokerage_basis'),
            (self.brokerage, D('90000'), 'income_range'),
        )
        for brokerage, sale, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaises(UnsupportedQuoteCase) as failure:
                    quote_mfs(self.facts, self.owners, brokerage, sale, D('189990'))
                self.assertEqual(failure.exception.reason, reason)
