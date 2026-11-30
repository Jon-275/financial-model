"""Derive Oregon forecasts from BLS index fixtures and reconcile quote provenance."""

from dataclasses import replace
from decimal import Decimal
import unittest

from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)


class OregonIndexedForecastTests(unittest.TestCase):
    def test_reported_2026_schedule_reproduces_from_observed_bls_average(self) -> None:
        """Match the February 2026 liability chart and indexed figure sources."""
        # September 2024 through August 2025, all published BLS CPI-U observations.
        values = tuple(map(Decimal, (
            '315.301', '315.664', '315.493', '315.605', '317.671', '319.082',
            '319.799', '320.795', '321.465', '322.561', '323.048', '323.976',
        )))
        forecast = OregonIndexedIncomeForecast(
            year=2026, observed_through_year=2025, cpi_u_average=sum(values) / 12,
        )
        self.assertEqual(forecast.cpi_u_average, Decimal('319.205'))
        self.assertEqual((forecast.single_deduction, forecast.joint_deduction), (2_910, 5_820))
        self.assertEqual(forecast.exemption_credit, 263)
        self.assertEqual(forecast.federal_subtraction_caps, (8_750, 7_000, 5_250, 3_500, 1_750, 0))
        self.assertEqual(tuple(row[:2] for row in forecast.single_chart),
                         ((4_550, 0), (11_400, 216), (125_000, 679), (float('inf'), 10_619)))
        self.assertEqual(tuple(row[:2] for row in forecast.joint_chart),
                         ((9_100, 0), (22_800, 432), (250_000, 1_357), (float('inf'), 21_237)))

    def test_two_explicit_missing_month_assumptions_change_2027_joint_deduction(self) -> None:
        """Acknowledge that BLS has no observed October 2025 CPI-U for this window."""
        september = Decimal('324.800')
        november = Decimal('324.122')
        rest = tuple(map(Decimal, (
            '324.054', '325.252', '326.785', '330.213', '333.020',
            '335.123', '333.952', '333.918', '334.980',
        )))
        for october, joint_deduction in (((september * november).sqrt(), 6_000), (september, 6_005)):
            with self.subTest(october=october):
                average = (september + october + november + sum(rest)) / 12
                forecast = OregonIndexedIncomeForecast(
                    year=2027, observed_through_year=2026, cpi_u_average=average,
                )
                self.assertEqual((forecast.single_deduction, forecast.joint_deduction), (3_000, joint_deduction))
                self.assertEqual(forecast.exemption_credit, 272)
                self.assertEqual(forecast.federal_subtraction_caps, (9_000, 7_200, 5_400, 3_600, 1_800, 0))
                self.assertEqual(tuple(row[:2] for row in forecast.single_chart),
                                 ((4_700, 0), (11_750, 223), (125_000, 699), (float('inf'), 10_609)))
                self.assertEqual(tuple(row[:2] for row in forecast.joint_chart),
                                 ((9_400, 0), (23_500, 447), (250_000, 1_398), (float('inf'), 21_217)))

    def test_statutory_federal_caps_round_independently(self) -> None:
        """Round each tier's own indexed amount down to its next lower $50."""
        forecast = OregonIndexedIncomeForecast(
            year=2027, observed_through_year=2026, cpi_u_average=Decimal('320.5'),
        )
        self.assertEqual(forecast.federal_subtraction_caps, (8_800, 7_000, 5_250, 3_500, 1_750, 0))

    def test_quote_retains_observations_and_does_not_change_existing_2027_result(self) -> None:
        """Use the forecast only when the caller passes it for the tax year."""
        facts = OregonIncomeInputs(
            federal_agi=93_601.25, federally_taxable_social_security=0, primary_age=37,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=11_467.3375, allowable_aca_premium_credit=0),
        )
        forecast = OregonIndexedIncomeForecast(
            year=2027, observed_through_year=2026, cpi_u_average=Decimal('329.22331857539234'),
        )
        indexed = estimate_oregon_income_tax(2027, 'Single', facts, forecast=forecast)
        original = estimate_oregon_income_tax(2027, 'Single', facts, basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        self.assertIs(indexed.forecast, forecast)
        self.assertIs(indexed.basis, OregonIncomeBasis.STATUTORY_INDEX_FORECAST)
        self.assertEqual(indexed.assumption_year, 2026)
        self.assertTrue(indexed.is_forecast)
        self.assertEqual(indexed.federal_tax_subtraction, 9_000)
        self.assertEqual(indexed.taxable_income, 81_601.25)
        self.assertAlmostEqual(indexed.income_tax, 6_538.984375)
        self.assertAlmostEqual(original.income_tax, 6_588.359375)
        self.assertIsNone(original.forecast)
        self.assertEqual(estimate_oregon_income_tax(2027, 'Single', replace(facts, primary_age=65),
                                                    forecast=forecast).standard_deduction, 4_200)

    def test_long_range_quote_keeps_fixed_agi_thresholds_and_top_brackets(self) -> None:
        """Keep statutory AGI cliffs and the top rate threshold in nominal dollars."""
        forecast = OregonIndexedIncomeForecast(
            year=2060, observed_through_year=2026, cpi_u_average=Decimal('800'),
        )
        self.assertEqual(forecast.single_chart[2][0], 125_000)
        self.assertEqual(forecast.joint_chart[2][0], 250_000)
        facts = OregonIncomeInputs(
            federal_agi=100_000, federally_taxable_social_security=0, primary_age=70,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=50_000, allowable_aca_premium_credit=0),
        )
        prices = [
            estimate_oregon_income_tax(2060, 'Single', replace(facts, federal_agi=agi), forecast=forecast)
            for agi in (100_000, 100_000.01, 124_999.99, 125_000)
        ]
        self.assertEqual(prices[0].exemption_credit, forecast.exemption_credit)
        self.assertEqual(prices[1].exemption_credit, 0)
        self.assertEqual(prices[2].federal_tax_subtraction, forecast.federal_subtraction_caps[0])
        self.assertEqual(prices[3].federal_tax_subtraction, forecast.federal_subtraction_caps[1])
        self.assertTrue(all(price.is_forecast and price.assumption_year == 2026 for price in prices))

    def test_unusable_index_or_inconsistent_forecast_source_fails(self) -> None:
        """Reject unobservable years and invalid averages before pricing."""
        for average in (Decimal('0'), Decimal('NaN'), Decimal('Infinity'), Decimal('-1'), Decimal('4000')):
            with self.subTest(average=average), self.assertRaises(ValueError):
                OregonIndexedIncomeForecast(year=2027, observed_through_year=2026, cpi_u_average=average)
        with self.assertRaisesRegex(ValueError, 'observation year'):
            OregonIndexedIncomeForecast(year=2027, observed_through_year=2027, cpi_u_average=Decimal('300'))
        forecast = OregonIndexedIncomeForecast(
            year=2027, observed_through_year=2026, cpi_u_average=Decimal('300'),
        )
        facts = OregonIncomeInputs(
            federal_agi=0, federally_taxable_social_security=0, primary_age=40,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=0, allowable_aca_premium_credit=0),
        )
        with self.assertRaisesRegex(ValueError, 'tax year'):
            estimate_oregon_income_tax(2028, 'Single', facts, forecast=forecast)
        with self.assertRaisesRegex(ValueError, 'one Oregon income basis'):
            estimate_oregon_income_tax(2027, 'Single', facts, forecast=forecast,
                                       basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
