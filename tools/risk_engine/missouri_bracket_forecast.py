"""Project a Missouri chart from published 2026 rates and an explicit CPI assumption.

RSMo 143.011 uses September through August CPI-U relative to the same
2014–2015 window. The chart rounds the indexed $1,000 interval once and
rounds each unrounded cumulative tax base to the nearest dollar. This
convention reproduces the Missouri DOR's 2024–2026 published figures.

The forecast holds the published 2026 rate structure. The full 2027 return
requires its own verified deductions and adjustments.

https://revisor.mo.gov/main/OneSection.aspx?section=143.011
https://dor.mo.gov/forms/MO-1040ES_2026.pdf
https://www.bls.gov/regions/northeast/data/consumerpriceindex_us_table.htm
https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm
"""

from bisect import bisect_left
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from .cash_precision import decimal_product, decimal_sum
from .missouri_tax import _TAX_RATES


# National all-items CPI-U, not seasonally adjusted, series CUUR0000SA0.
_BASE_CPI_AVERAGE = Fraction('2840.987') / 12  # Sum of September 2014 through August 2015.
_OBSERVED_2027_WINDOW = tuple(map(Fraction, (
    '324.800',  # September 2025. October has no published observation.
    '324.122', '324.054',  # November–December 2025.
    '325.252', '326.785', '330.213', '333.020', '335.123', '333.952', '333.918', '334.980',
)))
_PUBLISHED_RATES = tuple(Decimal(str(rate)) for rate in _TAX_RATES)


class MissouriBracketBasis(StrEnum):
    """Identify the assumptions used by the projected chart."""

    INDEXED_AT_2026_RATES = 'missouri-2027-cpi-forecast-at-2026-rates-v1'


def _rounded_dollar(amount: Fraction) -> int:
    """Round a nonnegative indexed amount to the nearest dollar, with ties up."""
    return int(amount + Fraction(1, 2))


def _chart(cpi_u_average: Fraction) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Apply the indexed step and reproduce chart bases from unrounded tax."""
    multiplier = max(Fraction(1), cpi_u_average / _BASE_CPI_AVERAGE)
    width = _rounded_dollar(1_000 * multiplier)
    upper_bounds = tuple(range(width, width * len(_PUBLISHED_RATES), width))
    running_tax = Fraction(0)
    base = [0]
    for rate in _PUBLISHED_RATES[:-1]:
        running_tax += width * Fraction(rate)
        base.append(_rounded_dollar(running_tax))
    return upper_bounds, tuple(base)


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriBracketForecast:
    """One 2027 bracket-only scenario with its CPI and rate basis."""

    year: int
    basis: MissouriBracketBasis
    assumed_october_2025_cpi: Decimal
    rate_basis_year: int = field(default=2026, init=False)
    cpi_u_average: Fraction = field(init=False)
    upper_bounds: tuple[int, ...] = field(init=False)
    base_tax: tuple[int, ...] = field(init=False)
    rates: tuple[Decimal, ...] = field(default=_PUBLISHED_RATES, init=False)

    def __post_init__(self) -> None:
        """Derive the forecast only from the fixed observation window and explicit month."""
        if type(self.year) is not int or self.year != 2027:
            raise ValueError('This Missouri bracket forecast covers tax year 2027.')
        if self.basis is not MissouriBracketBasis.INDEXED_AT_2026_RATES:
            raise ValueError('Select the Missouri forecast using published 2026 rates.')
        october = self.assumed_october_2025_cpi
        if not isinstance(october, Decimal) or not october.is_finite() or october <= 0:
            raise ValueError('Supply a positive finite Decimal assumption for missing October 2025 CPI-U.')
        average = (sum(_OBSERVED_2027_WINDOW) + Fraction(october)) / 12
        upper_bounds, base_tax = _chart(average)
        object.__setattr__(self, 'cpi_u_average', average)
        object.__setattr__(self, 'upper_bounds', upper_bounds)
        object.__setattr__(self, 'base_tax', base_tax)

    def tax_for_owner(self, taxable_income: Decimal) -> Decimal:
        """Apply this projected chart to one owner's already computed taxable income."""
        if not isinstance(taxable_income, Decimal) or not taxable_income.is_finite() or taxable_income < 0:
            raise ValueError('Enter nonnegative finite Decimal Missouri taxable income.')
        bracket = bisect_left(self.upper_bounds, taxable_income)
        lower = self.upper_bounds[bracket - 1] if bracket else 0
        amount = decimal_sum(taxable_income, Decimal(-lower))
        return decimal_sum(Decimal(self.base_tax[bracket]), decimal_product(amount, self.rates[bracket]))


# The 2027 chart the plan prices Missouri on: the CPI forecast of the published 2026 chart.
MISSOURI_PLAN_CHART = MissouriBracketForecast(
    year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES, assumed_october_2025_cpi=Decimal('324.800'),
)
