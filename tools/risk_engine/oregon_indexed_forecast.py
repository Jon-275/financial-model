"""Derive Oregon planning schedules: from an explicit annual CPI-U average, or from the DoR 2026 figures.

``OregonDorIndexedForecast`` is the planner's basis restated in exact arithmetic: each
Department of Revenue estimated 2026 figure (OR-ESTIMATE 2026 p.3) times an exact tax
index, rounded as the statute rounds, and a chart whose bases are whole dollars, each
band's tax rounded to the nearest dollar with ties up, as the Department prints its charts
(unit OR-2, step V0). It is the reference for indexed years; nothing prices from it.
The rest of this module is the CPI forecast:

Use the unadjusted U.S. city average CPI-U for all items. For tax year y the
statutory numerator is the mean from September y-2 through August y-1. Supply
the whole average as a planning assumption when observations are unavailable.

The statutory comparisons use the original BLS reference periods, even when
a previous tax year's published figures are available. Preserve the fixed top
threshold. Round each cumulative tax base to the nearest dollar, with ties up,
to reproduce the Legislative Revenue Office's February 2026 liability chart.
That chart convention is a planning assumption. ORS 316.037 requires adjusting
tax bases but specifies a rounding unit only for bracket limits.

ORS 316.037, 316.042, 316.085, and 316.695:
https://www.oregonlegislature.gov/bills_laws/ors/ors316.html
https://www.bls.gov/cpi/tables/supplemental-files/historical-cpi-u-202312.pdf
https://www.bls.gov/regions/northeast/data/consumerpriceindex_us_table.htm
https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf
"""

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from math import inf


# Means of the monthly BLS CUUR0000SA0 values in each statutory base period.
_BRACKET_BASE_CPI = Fraction('139.8')  # April–June 1992
_STANDARD_BASE_CPI = Fraction('539.5') / 3  # April–June 2002
_EXEMPTION_BASE_CPI = Fraction('654.7') / 6  # January–June 1986
_FEDERAL_CAP_BASE_CPI = Fraction('2403.5') / 12  # September 2005–August 2006
_SINGLE_LOWER, _SINGLE_MIDDLE, _SINGLE_TOP = 2_000, 5_000, 125_000
_RATES = tuple(map(Fraction, ('.0475', '.0675', '.0875', '.099')))

_Chart = tuple[tuple[float, int, int, float], ...]


def _floor_multiple(value: Fraction, multiple: int) -> int:
    """Return the largest multiple at or below the unrounded amount."""
    return (value // multiple) * multiple


def _nearest_dollar(value: Fraction) -> int:
    """Round a nonnegative amount to the nearest dollar with ties up."""
    return (value + Fraction(1, 2)) // 1


def _chart(lower: int, middle: int, top: int) -> _Chart:
    """Build bracket bases from the unrounded tax at each lower boundary."""
    rows = []
    cumulative = Fraction(0)
    for lo, hi, rate in zip((0, lower, middle, top), (lower, middle, top, inf), _RATES, strict=True):
        rows.append((hi, _nearest_dollar(cumulative), lo, float(rate)))
        if isinstance(hi, int):
            cumulative += rate * (hi - lo)
    return tuple(rows)


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonIndexedIncomeForecast:
    """One tax year's derived state schedule and the assumptions that produced it."""

    year: int
    observed_through_year: int
    cpi_u_average: Decimal
    formula_version: str = field(default='oregon-indexed-liability-v1', init=False)
    single_deduction: int = field(init=False)
    joint_deduction: int = field(init=False)
    exemption_credit: int = field(init=False)
    federal_subtraction_caps: tuple[int, ...] = field(init=False)
    single_chart: _Chart = field(init=False)
    joint_chart: _Chart = field(init=False)

    def __post_init__(self) -> None:
        """Derive each indexed amount once using exact index and tax arithmetic."""
        if type(self.year) is not int or self.year < 2026:
            raise ValueError('Oregon indexed income forecasts require tax year 2026 or later.')
        if type(self.observed_through_year) is not int or not 1 <= self.observed_through_year < self.year:
            raise ValueError('The Oregon CPI observation year must precede the forecast tax year.')
        if not isinstance(self.cpi_u_average, Decimal) or not self.cpi_u_average.is_finite() or self.cpi_u_average <= 0:
            raise ValueError('An Oregon forecast needs a positive finite Decimal CPI-U average.')
        annual_cpi = Fraction(self.cpi_u_average)
        if annual_cpi >= _SINGLE_TOP * _BRACKET_BASE_CPI / _SINGLE_MIDDLE:
            raise ValueError('The indexed Oregon middle bracket reaches the fixed top bracket.')

        bracket_index = max(1, annual_cpi / _BRACKET_BASE_CPI)
        lower = _floor_multiple(_SINGLE_LOWER * bracket_index, 50)
        middle = _floor_multiple(_SINGLE_MIDDLE * bracket_index, 50)
        standard_index = annual_cpi / _STANDARD_BASE_CPI
        federal_cap_index = annual_cpi / _FEDERAL_CAP_BASE_CPI
        object.__setattr__(self, 'single_deduction', _floor_multiple(1_640 * standard_index, 5))
        object.__setattr__(self, 'joint_deduction', _floor_multiple(3_280 * standard_index, 5))
        object.__setattr__(self, 'exemption_credit', _nearest_dollar(90 * annual_cpi / _EXEMPTION_BASE_CPI))
        object.__setattr__(self, 'federal_subtraction_caps', tuple(
            _floor_multiple(amount * federal_cap_index, 50) for amount in (5_500, 4_400, 3_300, 2_200, 1_100, 0)
        ))
        object.__setattr__(self, 'single_chart', _chart(lower, middle, _SINGLE_TOP))
        object.__setattr__(self, 'joint_chart', _chart(2 * lower, 2 * middle, 2 * _SINGLE_TOP))


# The Department of Revenue's estimated 2026 figures (OR-ESTIMATE 2026 p.3), restated here so the
# reference does not read the planner's constants.
_DOR_SINGLE_DEDUCTION, _DOR_JOINT_DEDUCTION, _DOR_CREDIT = 2_900, 5_800, 260
_DOR_SINGLE_FLOORS = (4_550, 11_400)
_DOR_CAPS = (8_750, 7_000, 5_250, 3_500, 1_750, 0)


def _dor_chart(lower: int, middle: int, top: int) -> _Chart:
    """Build bracket bases as the Department prints them: each band's tax rounded to the dollar, then summed."""
    rows = []
    base = 0
    for lo, hi, rate in zip((0, lower, middle, top), (lower, middle, top, inf), _RATES, strict=True):
        rows.append((hi, base, lo, float(rate)))
        if isinstance(hi, int):
            base += _nearest_dollar(rate * (hi - lo))
    return tuple(rows)


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonDorIndexedForecast:
    """One tax year's schedule on the planner's basis: the DoR 2026 figures times an exact tax index.

    ``tax_index`` is the workbook's index for the year as an exact fraction (1 in 2026).
    ``observed_through_year`` is the anchor year, 2026, so a quote names its assumption year.
    """

    year: int
    tax_index: Fraction
    observed_through_year: int = field(default=2026, init=False)
    formula_version: str = field(default='oregon-dor-anchored-v1', init=False)
    single_deduction: int = field(init=False)
    joint_deduction: int = field(init=False)
    exemption_credit: int = field(init=False)
    federal_subtraction_caps: tuple[int, ...] = field(init=False)
    single_chart: _Chart = field(init=False)
    joint_chart: _Chart = field(init=False)

    def __post_init__(self) -> None:
        """Derive each indexed amount once, in exact arithmetic."""
        if type(self.year) is not int or self.year < 2026:
            raise ValueError('Oregon DoR forecasts require tax year 2026 or later.')
        if not isinstance(self.tax_index, Fraction) or self.tax_index <= 0:
            raise ValueError('An Oregon DoR forecast needs a positive exact tax index.')
        index = self.tax_index
        scale = max(Fraction(1), index)
        lower, middle = (min(_floor_multiple(amount * scale, 50), _SINGLE_TOP) for amount in _DOR_SINGLE_FLOORS)
        object.__setattr__(self, 'single_deduction', _floor_multiple(_DOR_SINGLE_DEDUCTION * index, 5))
        object.__setattr__(self, 'joint_deduction', _floor_multiple(_DOR_JOINT_DEDUCTION * index, 5))
        object.__setattr__(self, 'exemption_credit', _nearest_dollar(_DOR_CREDIT * index))
        object.__setattr__(self, 'federal_subtraction_caps',
                           tuple(_floor_multiple(amount * index, 50) for amount in _DOR_CAPS))
        object.__setattr__(self, 'single_chart', _dor_chart(lower, middle, _SINGLE_TOP))
        object.__setattr__(self, 'joint_chart', _dor_chart(2 * lower, 2 * middle, 2 * _SINGLE_TOP))
