"""Dated California Form 540 exemption-credit limits for full-year residents."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


REDUCTION_PER_EXEMPTION = 6
_STATUS_GROUP = {'Single': 0, 'MFS': 0, 'MFJ': 1, 'QSS': 1, 'HOH': 2}
_THRESHOLDS_2025 = (252203, 504411, 378310)
# California RTC § 17054.1(f) and § 17041(h) use the prior threshold times the
# year's California CPI adjustment, rounded to the nearest dollar. FTB
# announced 3.4% for 2026. Keep this independent of household inflation.
_THRESHOLDS_2026 = tuple((amount * 1034 + 500) // 1000 for amount in _THRESHOLDS_2025)
_PUBLISHED = {
    2025: (_THRESHOLDS_2025, 153, 475),
    2026: (_THRESHOLDS_2026, 158, 491),
}


@dataclass(frozen=True, slots=True)
class CaliforniaExemptionPolicy:
    """Apply Form 540 line 32 to confirmed counts from lines 7 through 10."""

    year: int
    filing_status: str
    personal: int
    blind: int = 0
    senior: int = 0
    dependents: int = 0

    def __post_init__(self) -> None:
        """Reject forecast years, unsupported elections and invalid counts."""
        if type(self.year) is not int or self.year not in _PUBLISHED:
            raise ValueError('California exemption credit requires tax year 2025 or 2026.')
        if not isinstance(self.filing_status, str) or self.filing_status not in _STATUS_GROUP:
            raise ValueError('California exemption credit requires a Form 540 filing status.')
        counts = (self.personal, self.blind, self.senior, self.dependents)
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError('California exemptions must be nonnegative whole counts.')
        personal_limit = 2 if self.filing_status in ('MFJ', 'QSS') else 1
        other_limit = 2 if self.filing_status == 'MFJ' else 1
        if self.personal > personal_limit or max(self.blind, self.senior) > other_limit:
            raise ValueError('The adult exemption counts exceed the filing status limits.')

    @property
    def threshold(self) -> int:
        """Return the Form 540 federal AGI limit in whole dollars."""
        return _PUBLISHED[self.year][0][_STATUS_GROUP[self.filing_status]]

    @property
    def interval(self) -> int:
        """Return the excess AGI per phaseout step."""
        return 1250 if self.filing_status == 'MFS' else 2500

    @property
    def adult_exemptions(self) -> int:
        """Count the separately confirmed personal, blind, and senior exemptions."""
        return self.personal + self.blind + self.senior

    @property
    def adult_credit(self) -> int:
        """Return the combined adult credit before the phaseout."""
        return self.adult_exemptions * _PUBLISHED[self.year][1]

    @property
    def dependent_credit(self) -> int:
        """Return the dependent credit before the phaseout."""
        return self.dependents * _PUBLISHED[self.year][2]

    def credit(self, federal_agi: Decimal | int) -> tuple[int, int]:
        """Return the nonnegative adult and dependent credit groups in dollars."""
        if type(federal_agi) is int:
            dollars = federal_agi
        elif isinstance(federal_agi, Decimal) and federal_agi.is_finite():
            dollars = int(federal_agi.to_integral_value(rounding=ROUND_HALF_UP))
        else:
            raise ValueError('Federal AGI must be a finite decimal or a whole-dollar integer.')
        excess = max(0, dollars - self.threshold)
        steps = (excess + self.interval - 1) // self.interval
        reduction = steps * REDUCTION_PER_EXEMPTION
        return (max(0, self.adult_credit - reduction * self.adult_exemptions),
                max(0, self.dependent_credit - reduction * self.dependents))

    def agi_cutoffs(self) -> tuple[Decimal, ...]:
        """Return each first AGI at the higher step, including the step to zero."""
        _, adult_unit, dependent_unit = _PUBLISHED[self.year]
        max_credit_per_exemption = max(adult_unit if self.adult_exemptions else 0,
                                       dependent_unit if self.dependents else 0)
        count = (max_credit_per_exemption + REDUCTION_PER_EXEMPTION - 1) // REDUCTION_PER_EXEMPTION
        return tuple(Decimal(f'{self.threshold + step * self.interval}.50') for step in range(count))
