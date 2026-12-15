"""Price Oregon for one shared-model year, the way the workbook's Oregon slots do.

The shared model has no Oregon-only entries, so the quote applies only the rules that
follow from the household's own figures (see ``tools/oregon_shared_quote.py``). Amounts
are indexed by the workbook's tax index for the year, mapped onto Oregon's statutory CPI
base periods with the 2026 average CPI of 319.2, which reproduces the published 2026
schedule. ``risk_engine.oregon_tax`` is the reference; the two agree within $0.50, the
rounding of that engine's chart bases.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import floor, isfinite

from .oregon_indexed_forecast import (
    _BRACKET_BASE_CPI, _EXEMPTION_BASE_CPI, _FEDERAL_CAP_BASE_CPI, _SINGLE_LOWER, _SINGLE_MIDDLE, _SINGLE_TOP,
    _STANDARD_BASE_CPI,
)


FIRST_YEAR = 2026
CPI_2026 = Fraction('319.2')
BRACKET_FACTOR = float(CPI_2026 / _BRACKET_BASE_CPI)
SINGLE_DEDUCTION = float(1_640 * CPI_2026 / _STANDARD_BASE_CPI)
JOINT_DEDUCTION = float(3_280 * CPI_2026 / _STANDARD_BASE_CPI)
EXEMPTION_CREDIT = float(90 * CPI_2026 / _EXEMPTION_BASE_CPI)
CAP_FACTOR = float(CPI_2026 / _FEDERAL_CAP_BASE_CPI)
CAP_STEPS = (5_500, 4_400, 3_300, 2_200, 1_100, 0)
CAP_TIERS = (125_000, 130_000, 135_000, 140_000, 145_000)
SINGLE_AGE_ADDITION, JOINT_AGE_ADDITION = 1_200, 1_000
EXEMPTION_LIMIT = 100_000
LOWER_RATE = .0475
STEPS = (.02, .02, .0115)  # rate increases at the lower, middle and top breaks
AGE = 65


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonYearFacts:
    """One candidate's federal facts. Money is nominal dollars; ``tax_index`` is 1 in 2026."""

    year: int
    joint: bool
    primary_age: int
    spouse_age: int
    tax_index: float
    federal_agi: float
    taxable_social_security: float
    federal_tax: float
    premium_credit: float

    def __post_init__(self) -> None:
        """Refuse years before the published schedule and non-finite money."""
        if type(self.year) is not int or self.year < FIRST_YEAR:
            raise ValueError('The shared Oregon quote starts in 2026.')
        if not all(isfinite(value) for value in (self.tax_index, self.federal_agi, self.taxable_social_security,
                                                 self.federal_tax, self.premium_credit)):
            raise ValueError('Oregon facts must be finite.')


@dataclass(frozen=True, slots=True)
class OregonSharedQuote:
    """The Oregon amounts the workbook slots show for one year."""

    oregon_agi: float
    standard_deduction: float
    federal_tax_subtraction: float
    taxable_income: float
    exemption_credit: float
    income_tax: float


def _floor(value: float, multiple: int) -> float:
    """Round down to a multiple, as Excel FLOOR does for positive amounts."""
    return floor(value / multiple) * multiple


def price(facts: OregonYearFacts) -> OregonSharedQuote:
    """Return the Oregon quote for one candidate year."""
    index, filers = facts.tax_index, 2 if facts.joint else 1
    breaks_scale = max(1.0, index * BRACKET_FACTOR)
    lower = min(_floor(_SINGLE_LOWER * breaks_scale, 50), _SINGLE_TOP) * filers
    middle = min(_floor(_SINGLE_MIDDLE * breaks_scale, 50), _SINGLE_TOP) * filers
    top = _SINGLE_TOP * filers
    aged = int(facts.primary_age >= AGE) + int(facts.joint and facts.spouse_age >= AGE)
    deduction = (_floor(JOINT_DEDUCTION * index, 5) + JOINT_AGE_ADDITION * aged if facts.joint
                 else _floor(SINGLE_DEDUCTION * index, 5) + SINGLE_AGE_ADDITION * aged)
    tier = sum(facts.federal_agi >= limit * filers for limit in CAP_TIERS)
    cap = _floor(CAP_STEPS[tier] * CAP_FACTOR * index, 50)
    subtraction = min(max(0.0, facts.federal_tax - facts.premium_credit), cap)
    agi = facts.federal_agi - facts.taxable_social_security
    taxable = max(0.0, agi - deduction - subtraction)
    gross = LOWER_RATE * taxable + sum(step * max(0.0, taxable - edge)
                                       for step, edge in zip(STEPS, (lower, middle, top), strict=True))
    credit = floor(EXEMPTION_CREDIT * index + .5) * filers if facts.federal_agi <= EXEMPTION_LIMIT * filers else 0
    return OregonSharedQuote(agi, deduction, subtraction, taxable, credit, max(0.0, gross - credit))
