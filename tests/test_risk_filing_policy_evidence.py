"""Independent 2026 arithmetic for the future filing-policy acceptance cases."""

from decimal import Decimal as D
import unittest


class FilingPolicyEvidenceTests(unittest.TestCase):
    def test_mfs_two_returns_at_the_brokerage_cash_boundary(self) -> None:
        """Two tax returns reconcile to a single household cash decision."""
        wages = (D('175000'), D('65000'))
        community_wages_per_return = sum(wages) / 2
        federal_losses = (D('2000'), D(0))
        california_losses = (D('5000'), D(0))
        spending = D('189990')
        self.assertEqual(community_wages_per_return, D('120000'))

        cases = (
            (D('25000'), D('5000'), D('10000'), D('75010.718'), D('-.718')),
            (D('25001'), D('5000.20'), D('10000.40'), D('75010.9428'), D('.0572')),
        )
        for sale, expected_basis, expected_gain, expected_tax, expected_margin in cases:
            with self.subTest(gross_sale=sale):
                basis_released = sale * D('.20')
                gain_per_return = (sale - basis_released) / 2
                self.assertEqual((basis_released, gain_per_return), (expected_basis, expected_gain))

                taxes = []
                for owner, actual_wages in enumerate(wages):
                    federal_gain = gain_per_return - federal_losses[owner]
                    california_gain = gain_per_return - california_losses[owner]
                    california_agi = community_wages_per_return + california_gain
                    federal_agi = community_wages_per_return + federal_gain
                    federal_ordinary_taxable = community_wages_per_return - D('16100')
                    ordinary_federal = D('5800') + (federal_ordinary_taxable - D('50400')) * D('.22')
                    preferential_federal = federal_gain * D('.15')
                    regular_federal = ordinary_federal + preferential_federal
                    amt_ordinary_base = community_wages_per_return - D('70100')
                    tentative_federal_amt = amt_ordinary_base * D('.26') + preferential_federal
                    niit = min(federal_gain, federal_agi - D('125000')) * D('.038')
                    california_taxable = california_agi - D('5900')
                    california_regular = D('3310.88') + (california_taxable - D('75197')) * D('.093') - D('158')
                    social_security = min(actual_wages, D('184500')) * D('.062')
                    medicare = actual_wages * D('.0145')
                    additional_medicare = max(D(0), actual_wages - D('125000')) * D('.009')
                    california_sdi = actual_wages * D('.013')
                    federal_payroll = social_security + medicare + additional_medicare
                    taxes.append(regular_federal + niit + california_regular + federal_payroll + california_sdi)

                    self.assertLess(tentative_federal_amt, regular_federal)
                    if sale == D('25000'):
                        expected = (
                            (128000, 125000, 18770, 14174, 114, '7235.859', 450, '13837.50', 2275),
                            (130000, 130000, 19070, 14474, 190, '7700.859', 0, '4972.50', 845),
                        )[owner]
                        self.assertEqual(
                            (federal_agi, california_agi, regular_federal, tentative_federal_amt,
                             niit, california_regular, additional_medicare, federal_payroll, california_sdi),
                            tuple(D(value) for value in expected),
                        )

                if sale == D('25000'):
                    self.assertEqual(taxes, [D('42232.359'), D('32778.359')])
                self.assertEqual(sum(taxes), expected_tax)
                self.assertEqual(sum(wages) + sale - spending - sum(taxes), expected_margin)

    def test_mfs_thresholds_distinguish_single_and_separate(self) -> None:
        """The MFS top ordinary and preferential brackets diverge from Single."""
        bracket_base = D('103291.75')
        self.assertEqual(bracket_base - D('.35'), D('103291.40'))
        self.assertEqual(bracket_base + D('.37'), D('103292.12'))
        self.assertEqual(bracket_base + (D('400000') - D('384350')) * D('.37'), D('109082.25'))
        self.assertEqual(D('58448') + (D('400000') - D('256225')) * D('.35'), D('108769.25'))
        room_at_15_percent_mfs = D('306850') - D('300000')
        mfs_gain_tax = room_at_15_percent_mfs * D('.15') + (D('20000') - room_at_15_percent_mfs) * D('.20')
        self.assertEqual(mfs_gain_tax, D('3657.50'))
        self.assertLess(D('320000'), D('545500'))
        self.assertEqual(D('20000') * D('.15'), D('3000'))
        self.assertEqual((D('49451') - D('49450')) * D('.15'), D('.15'))

    def test_mfs_losses_do_not_cross_returns_or_jurisdictions(self) -> None:
        """Leftover losses stay with each owner even when the other owes tax."""
        owner_a_net_federal_loss = D('6000')
        owner_a_net_california_loss = D('5000')
        owner_b_federal_gain = D('4000')
        owner_b_california_gain = D('4000')
        limit = D('1500')
        closing_federal_loss = owner_a_net_federal_loss - limit
        closing_california_loss = owner_a_net_california_loss - limit
        self.assertEqual((closing_federal_loss, closing_california_loss), (4500, 3500))
        household_federal_capital_agi_change = owner_b_federal_gain - limit
        household_california_capital_agi_change = owner_b_california_gain - limit
        self.assertEqual((household_federal_capital_agi_change, household_california_capital_agi_change), (2500, 2500))

    def test_california_surtax_uses_each_separate_return(self) -> None:
        """Only the return above the taxable-income threshold owes the surtax."""
        for taxable, expected in ((999999, '0'), (1000000, '0'), (1000001, '.01')):
            with self.subTest(owner_a_taxable=taxable):
                taxable_amounts = (D(taxable), D('800000'))
                excess_by_return = [max(D(0), amount - D('1000000')) for amount in taxable_amounts]
                self.assertEqual([excess * D('.01') for excess in excess_by_return], [D(expected), D(0)])

    def test_hoh_and_qss_regular_tax_before_dependent_credits(self) -> None:
        """Hold wages fixed and isolate the status-specific deduction and rates."""
        wages = D('150000')
        federal_hoh_taxable = wages - D('24150')
        federal_qss_taxable = wages - D('32200')
        federal_single_taxable = wages - D('16100')
        self.assertEqual(D('16155') + (federal_hoh_taxable - D('105700')) * D('.24'), D('20991'))
        self.assertEqual(D('11600') + (federal_qss_taxable - D('100800')) * D('.22'), D('15340'))
        self.assertEqual(D('17966') + (federal_single_taxable - D('105700')) * D('.24'), D('24734'))
        california_taxable = wages - D('11800')
        self.assertEqual(D('3739.45') + (california_taxable - D('102356')) * D('.093'), D('7072.942'))
        self.assertEqual(D('4109.92') + (california_taxable - D('118996')) * D('.08'), D('5646.24'))

    def test_household_cost_and_social_security_status_boundaries(self) -> None:
        """Sharing a tax bracket does not imply identical eligibility or benefits."""
        half_household_cost = D('24000') / 2
        self.assertFalse(D('12000') > half_household_cost)
        self.assertTrue(D('12000.01') > half_household_cost)
        benefits = D('20000')
        provisional_mfs = benefits / 2
        self.assertEqual(min(provisional_mfs, benefits) * D('.85'), D('8500'))
        self.assertEqual(max(D(0), provisional_mfs - D('25000')), D(0))
        provisional_hoh_or_qss = D('18000') + benefits / 2
        self.assertEqual((provisional_hoh_or_qss - D('25000')) * D('.50'), D('1500'))
        self.assertEqual(max(D(0), provisional_hoh_or_qss - D('32000')), D(0))
