"""Check the 2026 Missouri planning quote against the state worksheet."""

import unittest

from risk_engine.missouri_tax import MissouriOwner, estimate_missouri_tax


class MissouriTaxTests(unittest.TestCase):
    def test_matches_two_official_rate_chart_examples(self) -> None:
        """Subtract the 2026 Single standard deduction before applying each published rate."""
        for agi, expected in ((20_100, 59.60), (28_400, 397.61)):
            with self.subTest(agi=agi):
                result = estimate_missouri_tax(2026, 'Single', MissouriOwner(45, agi), 0)
                self.assertAlmostEqual(result.total_tax, expected, places=2)

    def test_combined_return_prices_each_owner_share(self) -> None:
        """The same $20,000 combined taxable base produces different state tax."""
        equal = estimate_missouri_tax(2026, 'MFJ', MissouriOwner(45, 26_100), 0, MissouriOwner(45, 26_100))
        concentrated = estimate_missouri_tax(2026, 'MFJ', MissouriOwner(45, 52_200), 0, MissouriOwner(45, 0))
        negative = estimate_missouri_tax(2026, 'MFJ', MissouriOwner(45, 53_800), 0, MissouriOwner(45, -1_600))
        self.assertEqual(equal.owner_taxable_income, (10_000, 10_000))
        self.assertEqual(concentrated.owner_taxable_income, (20_000, 0))
        self.assertEqual(negative.owner_taxable_income, concentrated.owner_taxable_income)
        self.assertAlmostEqual(equal.total_tax, 579.016)
        self.assertAlmostEqual(concentrated.total_tax, 759.508)
        self.assertEqual(negative.total_tax, concentrated.total_tax)

    def test_combined_owner_share_rounds_and_pays_each_bracket(self) -> None:
        """Use whole percentages that add to exactly 100 at the half-point."""
        owner, spouse = MissouriOwner(45, 26_361), MissouriOwner(45, 25_839)
        quote = estimate_missouri_tax(2026, 'MFJ', owner, 0, spouse)
        self.assertEqual(quote.owner_taxable_income, (10_200, 9_800))
        self.assertAlmostEqual(quote.owner_tax[0], 298.908)
        self.assertAlmostEqual(quote.owner_tax[1], 280.108)

    def test_owner_percentage_rounds_up_at_a_binary_half_point(self) -> None:
        """An exact 14.5 percent rounds to 15 on the combined return."""
        owner, spouse = MissouriOwner(45, 7_250), MissouriOwner(45, 42_750)
        quote = estimate_missouri_tax(2026, 'MFJ', owner, 0, spouse)
        self.assertEqual(quote.owner_taxable_income, (2_670, 15_130))
        self.assertAlmostEqual(quote.total_tax, 557.058)

    def test_negative_federal_agi_is_floored_before_state_additions(self) -> None:
        """Preserve the Missouri addition after applying the federal AGI floor."""
        owner = MissouriOwner(45, -20_000, other_state_additions=20_100)
        result = estimate_missouri_tax(2026, 'Single', owner, 0)
        self.assertEqual(result.owner_adjusted_gross_income, (20_100,))
        self.assertAlmostEqual(result.total_tax, 59.60)

    def test_federal_deduction_uses_missouri_agi_tiers(self) -> None:
        """Check the federal deduction just before and after a percentage boundary."""
        for agi, expected in ((25_000, 3_500), (25_001, 2_500), (125_000, 500), (125_001, 0)):
            with self.subTest(agi=agi):
                quote = estimate_missouri_tax(2026, 'Single', MissouriOwner(49, agi), 10_000)
                self.assertEqual(quote.federal_tax_deduction, expected)
        capped = estimate_missouri_tax(2026, 'Single', MissouriOwner(49, 25_000), 25_000)
        self.assertEqual(capped.federal_tax_deduction, 5_000)

    def test_retirement_subtractions_use_source_and_age(self) -> None:
        """Apply exempt taxable Social Security and qualified private pension at the boundary."""
        senior = MissouriOwner(67, 30_000, federal_taxable_social_security=5_000, qualified_private_pension=5_000)
        quote = estimate_missouri_tax(2026, 'Single', senior, 0)
        self.assertEqual((quote.standard_deduction, quote.social_security_subtraction, quote.private_pension_subtraction),
                         (18_150, 5_000, 5_000))
        self.assertEqual(quote.owner_taxable_income, (1_850,))
        self.assertAlmostEqual(quote.total_tax, 10.04)
        working = MissouriOwner(61, 30_000, federal_taxable_social_security=5_000)
        self.assertEqual(estimate_missouri_tax(2026, 'Single', working, 0).social_security_subtraction, 0)
        large = MissouriOwner(67, 85_000, federal_taxable_social_security=18_000, qualified_public_pension=55_000)
        quote = estimate_missouri_tax(2026, 'Single', large, 0)
        self.assertEqual(quote.public_pension_subtraction, 48_967 - 18_000)

    def test_capital_gain_subtraction_uses_net_federal_gain_by_owner(self) -> None:
        """Do not subtract more than the jointly reported federal gain."""
        owner = MissouriOwner(60, 30_000, federal_net_capital_gain=7_000, other_state_additions=1_000)
        spouse = MissouriOwner(62, 20_000, federal_net_capital_gain=-1_000, other_state_subtractions=1_000)
        result = estimate_missouri_tax(2026, 'MFJ', owner, 0, spouse)
        self.assertEqual(result.capital_gain_subtraction, 6_000)
        self.assertEqual(result.owner_adjusted_gross_income, (25_000, 19_000))

    def test_rejects_unknown_years_profiles_and_missing_owners(self) -> None:
        """Unsupported data cannot inherit a different calculation."""
        owner = MissouriOwner(60, 50_000)
        for year, filing, spouse in ((2027, 'Single', None), (2026, 'MFS', None),
                                    (2026, 'MFJ', None), (2026, 'Single', owner)):
            with self.subTest(year=year, filing=filing, spouse=spouse), self.assertRaises(ValueError):
                estimate_missouri_tax(year, filing, owner, 0, spouse)
        with self.assertRaises(ValueError):
            estimate_missouri_tax(2026, 'Single', owner, float('nan'))
        with self.assertRaises(ValueError):
            MissouriOwner(63, 50_000, federal_taxable_social_security=-1)


if __name__ == '__main__':
    unittest.main()
