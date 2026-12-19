"""Price Oregon for one shared-model year, the way the workbook's Oregon slots do.

The shared model has no Oregon-only entries, so the quote applies only the rules that
follow from the household's own figures (see ``tools/oregon_shared_quote.py``).

Basis: the Department of Revenue's estimated indexed figures for tax year 2026 (Publication
OR-ESTIMATE 2026, p.3): standard deduction 2,900 Single and 5,800 Joint, exemption credit
260, Single bracket floors 4,550 and 11,400, federal tax subtraction cap 8,750 falling by
1,750 a tier. Each is an integer anchor, not a CPI-derived amount. In a later year every
indexed amount is the anchor times the workbook's tax index for the year (1 in 2026),
rounded as the statute rounds it: down to 5 for a deduction, down to 50 for a floor or a
cap, to the nearest dollar with a half rounded up for the credit (ORS 316.085(3)(b) names no
tie rule). The statute indexes the unrounded base amount instead; indexing the printed
2026 figure is a planning assumption, with its bounds in docs/decisions/engine-architecture.md.

Rounding adds ``INDEX_GUARD`` (one billionth of a dollar) before it rounds, so an amount the
typed inflation rate means to land on a multiple is not rounded down by float noise
(5,800 x 1.025 is 5,944.999999999999 as a double). ``risk_engine.oregon_tax`` is the
reference; the two agree within $0.50, the rounding of that engine's chart bases.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import floor, isfinite

from .oregon_indexed_forecast import _SINGLE_TOP


FIRST_YEAR = 2026
# Department of Revenue estimated indexed figures for 2026 (OR-ESTIMATE 2026 p.3).
SINGLE_DEDUCTION = 2_900
JOINT_DEDUCTION = 5_800
EXEMPTION_CREDIT = 260
SINGLE_FLOORS = (4_550, 11_400)
CAP_STEPS = (8_750, 7_000, 5_250, 3_500, 1_750, 0)
INDEX_GUARD = 1e-9  # dollars added before an indexed amount is rounded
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


@dataclass(frozen=True, slots=True)
class OregonAmounts:
    """One year's indexed Oregon amounts for one return: deductions, credit per filer, Single floors and caps."""

    single_deduction: int
    joint_deduction: int
    exemption_credit: int
    single_floors: tuple[int, int]
    caps: tuple[int, ...]


def _floor(value: float, multiple: int) -> int:
    """Round down to a multiple after adding the guard: ``multiple * floor((value + guard) / multiple)``."""
    return floor((value + INDEX_GUARD) / multiple) * multiple


def _nearest(value: float) -> int:
    """Round to the nearest dollar, a half up, after adding the guard: ``floor((value + guard) + 1/2)``."""
    return floor(value + INDEX_GUARD + .5)


def amounts(index: float) -> OregonAmounts:
    """Return every indexed Oregon amount of a year with tax index ``index``: each anchor times its factor, rounded.

    The factor is the index, except for the bracket floors, which never fall below the 2026
    figure (``max(1, index)``) and stop at the unindexed top floor. The workbook computes
    the same amounts in the same order (``state_rules._rounded``).
    """
    scale = max(1.0, index)
    return OregonAmounts(_floor(SINGLE_DEDUCTION * index, 5), _floor(JOINT_DEDUCTION * index, 5),
                         _nearest(EXEMPTION_CREDIT * index),
                         (min(_floor(SINGLE_FLOORS[0] * scale, 50), _SINGLE_TOP),
                          min(_floor(SINGLE_FLOORS[1] * scale, 50), _SINGLE_TOP)),
                         tuple(_floor(step * index, 50) for step in CAP_STEPS))


def price(facts: OregonYearFacts) -> OregonSharedQuote:
    """Return the Oregon quote for one candidate year."""
    year, filers = amounts(facts.tax_index), 2 if facts.joint else 1
    lower, middle = (floor_ * filers for floor_ in year.single_floors)
    top = _SINGLE_TOP * filers
    aged = int(facts.primary_age >= AGE) + int(facts.joint and facts.spouse_age >= AGE)
    deduction = (year.joint_deduction + JOINT_AGE_ADDITION * aged if facts.joint
                 else year.single_deduction + SINGLE_AGE_ADDITION * aged)
    tier = sum(facts.federal_agi >= limit * filers for limit in CAP_TIERS)
    subtraction = min(max(0.0, facts.federal_tax - facts.premium_credit), year.caps[tier])
    agi = facts.federal_agi - facts.taxable_social_security
    taxable = max(0.0, agi - deduction - subtraction)
    gross = LOWER_RATE * taxable + sum(step * max(0.0, taxable - edge)
                                       for step, edge in zip(STEPS, (lower, middle, top), strict=True))
    credit = year.exemption_credit * filers if facts.federal_agi <= EXEMPTION_LIMIT * filers else 0
    return OregonSharedQuote(agi, deduction, subtraction, taxable, credit, max(0.0, gross - credit))
