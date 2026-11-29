"""Reproduce DOR chart rounding and check the explicit 2027 bracket forecast."""

from decimal import Decimal
from fractions import Fraction
import unittest

from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast, _chart
from risk_engine.missouri_tax import MissouriOwner, estimate_missouri_tax


BASIS = MissouriBracketBasis.INDEXED_AT_2026_RATES


class MissouriBracketForecastTests(unittest.TestCase):
    def test_historical_cpi_reproduces_dor_cutoffs_and_bases(self) -> None:
        """Reproduce chart amounts and distinguish rounding from truncation in 2024."""
        # Exact arithmetic means of the published September–August BLS CPI windows.
        # 2024 used a different top rate. Its top-bracket base still uses the lower rates.
        cases = (
            (2024, Fraction('3616.490') / 12, 1273, (0, 0, 25, 57, 95, 140, 191, 248)),
            (2025, Fraction('310.955'), 1313, (0, 0, 26, 59, 98, 144, 197, 256)),
            (2026, Fraction('319.205'), 1348, (0, 0, 27, 61, 101, 148, 202, 263)),
        )
        for year, average, width, bases in cases:
            with self.subTest(year=year):
                upper, base = _chart(average)
                self.assertEqual(upper, tuple(width * band for band in range(1, 8)))
                self.assertEqual(base, bases)

    def test_october_assumption_can_change_the_chart(self) -> None:
        """Retain the named rate basis and the supplied CPI value in the result."""
        low = MissouriBracketForecast(year=2027, basis=BASIS, assumed_october_2025_cpi=Decimal('324.000'))
        carry = MissouriBracketForecast(year=2027, basis=BASIS, assumed_october_2025_cpi=Decimal('324.800'))
        self.assertEqual((carry.year, carry.rate_basis_year, carry.basis), (2027, 2026, BASIS))
        self.assertEqual(carry.assumed_october_2025_cpi, Decimal('324.800'))
        self.assertEqual(carry.cpi_u_average, Fraction('3951.019') / 12)
        self.assertEqual(low.upper_bounds, (1390, 2780, 4170, 5560, 6950, 8340, 9730))
        self.assertEqual(carry.upper_bounds, (1391, 2782, 4173, 5564, 6955, 8346, 9737))
        self.assertEqual(carry.base_tax, (0, 0, 28, 63, 104, 153, 209, 271))
        self.assertEqual(carry.rates[-1], Decimal('.047'))

    def test_taxes_at_each_boundary_keep_the_published_chart_convention(self) -> None:
        """Retain cents and the inclusive upper cutoff of each modeled owner bracket."""
        forecast = MissouriBracketForecast(year=2027, basis=BASIS, assumed_october_2025_cpi=Decimal('324.800'))
        penny = Decimal('.01')
        for index, upper in enumerate(forecast.upper_bounds):
            with self.subTest(upper=upper):
                previous = 0 if index == 0 else forecast.upper_bounds[index - 1]
                at = Decimal(forecast.base_tax[index]) + (upper - previous) * forecast.rates[index]
                self.assertEqual(forecast.tax_for_owner(Decimal(upper) - penny), at - penny * forecast.rates[index])
                self.assertEqual(forecast.tax_for_owner(Decimal(upper)), at)
                self.assertEqual(forecast.tax_for_owner(Decimal(upper) + penny),
                                 forecast.base_tax[index + 1] + penny * forecast.rates[index + 1])
        self.assertEqual(forecast.tax_for_owner(Decimal('25000')), Decimal('988.361'))

    def test_missing_assumptions_and_unsupported_rate_paths_fail(self) -> None:
        """Require an explicit month and the reviewed hold-rates scenario."""
        inputs = dict(year=2027, basis=BASIS, assumed_october_2025_cpi=Decimal('324.800'))
        for edits in (
            {'year': 2026}, {'year': 2028}, {'basis': 'forecast-with-rate-cut'}, {'basis': BASIS.value},
            {'assumed_october_2025_cpi': None}, {'assumed_october_2025_cpi': 324.8},
            {'assumed_october_2025_cpi': Decimal('0')}, {'assumed_october_2025_cpi': Decimal('NaN')},
            {'assumed_october_2025_cpi': Decimal('Infinity')},
        ):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                MissouriBracketForecast(**{**inputs, **edits})
        with self.assertRaises(TypeError):
            MissouriBracketForecast(**inputs, top_rate=Decimal('.046'))
        forecast = MissouriBracketForecast(**inputs)
        for income in (True, Decimal('-1'), Decimal('NaN'), Decimal('Infinity')):
            with self.subTest(income=income), self.assertRaises(ValueError):
                forecast.tax_for_owner(income)
        with self.assertRaisesRegex(ValueError, '2026'):
            estimate_missouri_tax(2027, 'Single', MissouriOwner(35, 41_500), 0)


if __name__ == '__main__':
    unittest.main()
