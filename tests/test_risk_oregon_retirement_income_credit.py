"""Check Oregon retirement-income credit against statute and DOR worksheet examples."""

from dataclasses import replace
from unittest import TestCase

from risk_engine.oregon_retirement_income_credit import (
    OregonPensionOwner, OregonRetirementIncomeCreditInputs, estimate_oregon_retirement_income_credit,
)
from risk_engine.oregon_tax import OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax


class OregonRetirementIncomeCreditTests(TestCase):
    def setUp(self) -> None:
        """Use $15,500 in adjusted income and $1,500 in household benefits."""
        self.single = OregonRetirementIncomeCreditInputs(
            primary=OregonPensionOwner(age=62, taxable_pension=8_000),
            household_income=15_500, social_security_and_tier_one=1_500, income_tax_before_credit=2_000,
        )

    def test_single_matches_the_dor_lines_and_caps_remaining_tax(self) -> None:
        """Subtract benefits and excess household income before applying nine percent."""
        quote = estimate_oregon_retirement_income_credit(2027, 'Single', self.single)
        self.assertEqual(quote.eligible_pension, 8_000)
        self.assertEqual(quote.net_pension, 5_500)
        self.assertAlmostEqual(quote.credit, 495)
        self.assertAlmostEqual(quote.income_tax_after_credit, 1_505)
        capped = estimate_oregon_retirement_income_credit(
            2027, 'Single', replace(self.single, income_tax_before_credit=275),
        )
        self.assertEqual((capped.credit, capped.income_tax_after_credit), (275, 0))

    def test_joint_includes_only_eligible_owners_and_both_spouses_benefits(self) -> None:
        """Exclude a younger owner’s pension while retaining both adults’ household income."""
        joint = replace(
            self.single, primary=OregonPensionOwner(age=61, taxable_pension=8_000),
            spouse=OregonPensionOwner(age=62, taxable_pension=9_000),
            household_income=32_000, social_security_and_tier_one=5_000,
        )
        quote = estimate_oregon_retirement_income_credit(2028, 'MFJ', joint)
        self.assertEqual((quote.eligible_pension, quote.net_pension, quote.credit), (9_000, 8_000, 720))
        only_younger = replace(joint, spouse=OregonPensionOwner(age=62, taxable_pension=0))
        no_credit = estimate_oregon_retirement_income_credit(2028, 'MFJ', only_younger)
        self.assertEqual(no_credit.credit, 0)
        both = replace(joint, primary=OregonPensionOwner(age=62, taxable_pension=1_500),
                       spouse=OregonPensionOwner(age=65, taxable_pension=6_000))
        quote = estimate_oregon_retirement_income_credit(2028, 'MFJ', both)
        self.assertEqual((quote.eligible_pension, quote.net_pension, quote.credit), (7_500, 7_500, 675))

    def test_ends_of_both_nominal_phaseouts_are_exactly_zero(self) -> None:
        """Check immediately below, at and above both filing limits."""
        for filing, maximum, spouse in (
            ('Single', 22_500, None), ('MFJ', 45_000, OregonPensionOwner(age=62, taxable_pension=0)),
        ):
            for difference, expected_credit in ((-.01, .0009), (0, 0), (.01, 0)):
                with self.subTest(filing=filing, difference=difference):
                    facts = replace(self.single, household_income=maximum + difference, spouse=spouse,
                                    social_security_and_tier_one=0)
                    quote = estimate_oregon_retirement_income_credit(2027, filing, facts)
                    self.assertAlmostEqual(quote.credit, expected_credit, places=10)

    def test_separate_benefits_limit_and_first_phaseout_cent(self) -> None:
        """Check the benefits cap and the first loss of the maximum household credit."""
        base = replace(self.single, household_income=15_000, social_security_and_tier_one=0)
        for household, expected_credit in ((14_999.99, 675), (15_000, 675), (15_000.01, 674.9991)):
            quote = estimate_oregon_retirement_income_credit(2027, 'Single', replace(base, household_income=household))
            self.assertAlmostEqual(quote.credit, expected_credit, places=10)
        for social, expected_credit in ((7_499.99, .0009), (7_500, 0), (7_500.01, 0)):
            quote = estimate_oregon_retirement_income_credit(
                2027, 'Single', replace(base, household_income=5_000, social_security_and_tier_one=social),
            )
            self.assertAlmostEqual(quote.credit, expected_credit, places=10)

    def test_expires_after_2031_under_current_law(self) -> None:
        """Preserve 2031 and apply the enacted expiration beginning in 2032."""
        last = estimate_oregon_retirement_income_credit(2031, 'Single', self.single)
        expired = estimate_oregon_retirement_income_credit(2032, 'Single', self.single)
        self.assertAlmostEqual(last.credit, 495)
        self.assertEqual((expired.credit, expired.income_tax_after_credit), (0, 2_000))

    def test_qualifying_ira_quote_reduces_the_existing_oregon_liability(self) -> None:
        """Witness the $405 credit on a $18,000 taxable distribution for age 64."""
        inputs = OregonIncomeInputs(
            federal_agi=18_000, federally_taxable_social_security=0, primary_age=64,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=200, allowable_aca_premium_credit=0),
        )
        existing = estimate_oregon_income_tax(2027, 'Single', inputs, basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        self.assertEqual(existing.income_tax, 721.375)
        facts = OregonRetirementIncomeCreditInputs(
            primary=OregonPensionOwner(age=64, taxable_pension=18_000), household_income=18_000,
            social_security_and_tier_one=0, income_tax_before_credit=existing.income_tax,
        )
        actual = estimate_oregon_retirement_income_credit(2027, 'Single', facts)
        self.assertEqual((actual.net_pension, actual.credit, actual.income_tax_after_credit), (4_500, 405, 316.375))

    def test_rejects_ambiguous_filing_and_owner_facts(self) -> None:
        """Require the applicable year, exact owner age and finite numeric amounts."""
        for year, filing, values in (
            (2025, 'Single', self.single), (2027.0, 'Single', self.single),
            (2027, 'MFS', self.single), (2027, 'MFJ', self.single),
            (2027, 'Single', replace(self.single, spouse=OregonPensionOwner(age=62, taxable_pension=0))),
            (2027, 'Single', replace(self.single, primary=OregonPensionOwner(age=62.0, taxable_pension=1))),
            (2027, 'Single', replace(self.single, primary=OregonPensionOwner(age=62, taxable_pension=-1))),
            (2027, 'Single', replace(self.single, household_income=float('nan'))),
            (2027, 'Single', replace(self.single, social_security_and_tier_one=True)),
        ):
            with self.subTest(year=year, filing=filing, facts=values):
                with self.assertRaises(ValueError):
                    estimate_oregon_retirement_income_credit(year, filing, values)
