"""Bind confirmed Oregon Marketplace coverage to dated federal pricing inputs."""

from dataclasses import dataclass
from fractions import Fraction
from math import isclose

from .oregon_tax import _amount
from .tax import YearTax


# The 2026 HHS guidelines govern 2027 Marketplace coverage. In the 2028
# planning case, the prior year's inflation adjusts these guidelines.
# https://www.federalregister.gov/d/2026-00755
_PUBLISHED_GUIDELINE = {'Single': 15_960, 'MFJ': 21_640}

# IRS Rev. Proc. 2026-26. The 2028 forecast holds the 2027 rates constant.
# https://www.irs.gov/pub/irs-drop/rp-26-26.pdf
_PUBLISHED_BANDS = (
    (1, 1.33, .0215, .0215), (1.33, 1.5, .0323, .0430),
    (1.5, 2, .0430, .0678), (2, 2.5, .0678, .0866),
    (2.5, 3, .0866, .1022), (3, 4, .1022, .1022),
)
_EXACT_BANDS = tuple(tuple(Fraction(str(value)) for value in band) for band in _PUBLISHED_BANDS)


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonMarketplaceCoverage:
    """Supply confirmed full-year eligibility for each covered Oregon adult.

    Confirm Oregon public coverage, Medicare and employer plan eligibility
    across the income range being priced. This record carries the decision
    into the withdrawal calculation.
    """

    year: int
    primary_full_year: bool
    spouse_full_year: bool

    def __post_init__(self) -> None:
        """Require a year in the two-year coverage qualification."""
        if type(self.year) is not int or self.year not in (2027, 2028):
            raise ValueError('Oregon Marketplace coverage must use 2027 or projected 2028.')
        flags = self.primary_full_year, self.spouse_full_year
        if not all(type(flag) is bool for flag in flags) or not any(flags):
            raise ValueError('Confirm full-year Oregon Marketplace eligibility for at least one adult.')

    def bind_guideline(
        self, federal: YearTax, *, primary_age: int, spouse_age: int | None,
        cached_guideline: float, first_year_inflation: float,
    ) -> float:
        """Check the policy and cached guideline before pricing a withdrawal."""
        profile = federal.filing_status
        if federal.tax_year != self.year or profile not in _PUBLISHED_GUIDELINE:
            raise ValueError('Oregon Marketplace coverage and federal rules must match the year and household.')
        if (profile == 'Single' and (spouse_age is not None or self.spouse_full_year)
                or profile == 'MFJ' and spouse_age is None):
            raise ValueError('Oregon Marketplace coverage must match the federal household members.')
        for covered, age in ((self.primary_full_year, primary_age), (self.spouse_full_year, spouse_age)):
            if covered and (type(age) not in (int, float) or not float(age).is_integer() or not 18 <= age < 65):
                raise ValueError('The first Oregon Marketplace mode covers adults under age 65 for the whole year.')
        if federal._aca_bands != _PUBLISHED_BANDS:
            raise ValueError('Restore the 2027 federal Marketplace contribution table.')
        guideline = float(_PUBLISHED_GUIDELINE[profile])
        if self.year == 2028:
            inflation = _amount(first_year_inflation, '2027 inflation', allow_negative=True)
            if inflation <= -1:
                raise ValueError('Oregon Marketplace forecasts require 2027 inflation greater than -100%.')
            guideline *= 1 + inflation
        actual = _amount(cached_guideline, 'dated Marketplace poverty guideline')
        # A saved workbook can serialize the amount with fewer binary digits.
        # Price with the sourced guideline regardless of that storage rounding.
        if not isclose(actual, guideline, rel_tol=1e-12, abs_tol=0):
            raise ValueError('Oregon Marketplace poverty guideline does not match the coverage year and household.')
        return guideline

    def bind_exact_guideline(
        self, federal: YearTax, *, primary_age: int, spouse_age: int | None,
        cached_guideline: float, first_year_inflation: float | None,
    ) -> Fraction:
        """Validate the dated policy and preserve the decimal eligibility cutoffs."""
        if (first_year_inflation is not None) != (self.year == 2028):
            raise ValueError('Supply prior-year inflation only for projected 2028 Oregon Marketplace coverage.')
        inflation = 0. if first_year_inflation is None else first_year_inflation
        self.bind_guideline(federal, primary_age=primary_age, spouse_age=spouse_age,
                            cached_guideline=cached_guideline, first_year_inflation=inflation)
        return _PUBLISHED_GUIDELINE[federal.filing_status] * (1 + Fraction(str(inflation)))


def _credit_at_exact_income(magi: Fraction, fpl: Fraction, actual: Fraction, benchmark: Fraction) -> float:
    """Price qualified premiums with the same exact inequalities used by the search."""
    return float(_exact_credit(magi, fpl, actual, benchmark))


def _exact_credit(magi: Fraction, fpl: Fraction, actual: Fraction, benchmark: Fraction) -> Fraction:
    """Retain the eligible credit as a fraction for guarded sampled cash."""
    ratio = magi / fpl
    if ratio < 1 or ratio > 4:
        return Fraction(0)
    for start, end, low, high in _EXACT_BANDS:
        if ratio < end or end == 4:
            rate = low + (ratio - start) * (high - low) / (end - start)
            return min(actual, max(Fraction(0), benchmark - magi * rate))
    raise ArithmeticError('Oregon Marketplace credit could not price the reviewed income band.')
