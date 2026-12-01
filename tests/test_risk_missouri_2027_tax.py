"""Check the restricted 2027 full-year Missouri income-tax forecast."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_tax import MissouriOwner, estimate_missouri_tax
from risk_engine.missouri_tax_forecast import estimate_missouri_2027_tax


class Missouri2027TaxTests(TestCase):
    @staticmethod
    def forecast(october: str = '324.800') -> MissouriBracketForecast:
        """Name the held-rate basis and the assumption for the unpublished CPI month."""
        return MissouriBracketForecast(
            year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
            assumed_october_2025_cpi=Decimal(october),
        )

    def test_single_uses_published_aged_and_blind_deduction_with_forecast_brackets(self) -> None:
        """Apply both increments and retain the rate and state-limit basis."""
        forecast = self.forecast()
        result = estimate_missouri_2027_tax(forecast, 'Single', MissouriOwner(65, 50_000, blind=True), 5_000)
        self.assertIs(result.brackets, forecast)
        self.assertEqual(result.state_limits_basis_year, 2026)
        self.assertEqual(result.standard_deduction_source_year, 2027)
        self.assertEqual(result.tax.standard_deduction, 20_800)
        self.assertEqual(result.tax.federal_tax_deduction, 1_250)
        self.assertEqual(result.tax.owner_taxable_income, (27_950,))
        self.assertAlmostEqual(result.tax.total_tax, 1_127.011)

    def test_joint_uses_each_owners_income_and_eligibility(self) -> None:
        """Price a 73/27 allocation and apply one age and one blindness increment."""
        primary = MissouriOwner(67, 44_000)
        spouse = MissouriOwner(59, 16_000, blind=True)
        result = estimate_missouri_2027_tax(self.forecast(), 'MFJ', primary, 2_000, spouse).tax
        self.assertEqual(result.owner_adjusted_gross_income, (44_000, 16_000))
        self.assertEqual(result.standard_deduction, 36_600)
        self.assertEqual(result.federal_tax_deduction, 300)
        self.assertEqual(result.owner_taxable_income, (16_863, 6_237))
        self.assertAlmostEqual(result.owner_tax[0], 605.922)
        self.assertAlmostEqual(result.owner_tax[1], 127.555)
        self.assertAlmostEqual(result.total_tax, 733.477)
        equal = estimate_missouri_2027_tax(
            self.forecast(), 'MFJ', replace(primary, federal_agi=30_000), 2_000,
            replace(spouse, federal_agi=30_000),
        ).tax
        self.assertAlmostEqual(sum(equal.owner_taxable_income), sum(result.owner_taxable_income))
        self.assertNotAlmostEqual(equal.total_tax, result.total_tax)

    def test_federal_tax_deduction_bands_treat_dollar_cutoffs_as_inclusive(self) -> None:
        """A one-cent increase beyond a held threshold can sharply increase tax."""
        forecast = self.forecast()
        for threshold, at, after in (
            (25_000, 3_500, 2_500), (50_000, 2_500, 1_500),
            (100_000, 1_500, 500), (125_000, 500, 0),
        ):
            with self.subTest(threshold=threshold):
                before, boundary, beyond = (
                    estimate_missouri_2027_tax(forecast, 'Single', MissouriOwner(40, income), 10_000).tax
                    for income in (threshold - .01, threshold, threshold + .01)
                )
                self.assertEqual(before.federal_tax_deduction, at)
                self.assertEqual(boundary.federal_tax_deduction, at)
                self.assertEqual(beyond.federal_tax_deduction, after)
                self.assertGreater(beyond.total_tax - boundary.total_tax, 5)

    def test_joint_owner_share_changes_at_the_half_percent_boundary(self) -> None:
        """Preserve combined income and price each rounded allocation separately."""
        forecast = self.forecast()
        below, at, above = (
            estimate_missouri_2027_tax(
                forecast, 'MFJ', MissouriOwner(40, income), 0, MissouriOwner(40, 56_000 - income),
            ).tax
            for income in (33_879.99, 33_880, 33_880.01)
        )
        self.assertEqual(below.owner_taxable_income, (13_680, 9_120))
        self.assertEqual(at.owner_taxable_income, (13_908, 8_892))
        self.assertEqual(above.owner_taxable_income, at.owner_taxable_income)
        self.assertAlmostEqual(at.total_tax - below.total_tax, .456)

    def test_forecast_prices_the_first_positive_bracket_and_exposes_cpi_assumption(self) -> None:
        """Use the provided chart for tax rather than the 2026 bracket table."""
        for october, edge in (('324.000', 1_390), ('324.800', 1_391)):
            with self.subTest(october=october):
                forecast = self.forecast(october)
                at = estimate_missouri_2027_tax(forecast, 'Single', MissouriOwner(40, 16_600 + edge), 0).tax
                above = estimate_missouri_2027_tax(forecast, 'Single', MissouriOwner(40, 16_600 + edge + .01), 0).tax
                self.assertEqual(at.total_tax, 0)
                self.assertAlmostEqual(above.total_tax, .0002)

    def test_private_pension_phaseout_uses_held_limits_and_taxable_social_security(self) -> None:
        """Preserve the verified cap, threshold and benefit subtraction order."""
        forecast = self.forecast()
        for added, deduction in ((0, 6_000), (1, 5_999), (6_000, 0)):
            with self.subTest(added=added):
                result = estimate_missouri_2027_tax(
                    forecast, 'Single', MissouriOwner(
                        62, 29_000 + added, federal_taxable_social_security=4_000, qualified_private_pension=7_000,
                    ), 0,
                ).tax
                self.assertEqual(result.social_security_subtraction, 4_000)
                self.assertEqual(result.private_pension_subtraction, deduction)

    def test_requires_forecast_and_scoped_owner_facts(self) -> None:
        """Reject unqualified owner adjustments and keep the 2026 API restricted."""
        forecast = self.forecast()
        primary = MissouriOwner(45, 50_000)
        spouse = MissouriOwner(43, 0)
        with self.assertRaisesRegex(ValueError, 'forecast'):
            estimate_missouri_2027_tax(None, 'Single', primary, 0)
        for filing, other in (('MFJ', None), ('Single', spouse), ('Head of Household', None)):
            with self.subTest(filing=filing), self.assertRaises(ValueError):
                estimate_missouri_2027_tax(forecast, filing, primary, 0, other)
        for changed, diagnostic in (
            (dict(qualified_public_pension=1), 'public pension'),
            (dict(other_state_additions=1), 'state adjustments'),
            (dict(other_state_subtractions=1), 'state adjustments'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, diagnostic):
                estimate_missouri_2027_tax(forecast, 'MFJ', primary, 0, replace(spouse, **changed))
        for invalid in (True, -1, float('inf')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                estimate_missouri_2027_tax(forecast, 'Single', primary, invalid)
        with self.assertRaisesRegex(ValueError, '2026'):
            estimate_missouri_tax(2027, 'Single', primary, 0)
