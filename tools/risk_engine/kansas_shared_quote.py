"""Price Kansas for one shared-model year, the way the workbook's Kansas slots do.

The shared model has no Kansas-only entries, so every Kansas modification other than the
Social Security subtraction is zero (see ``tools/kansas_state_quote.py``). Later years
carry the 2027 amounts, as ``kansas_tax`` does with the nominal projection.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from .kansas_tax import KansasAgiInputs, KansasTaxQuote, quote_kansas_resident


FIRST_YEAR = 2026


@dataclass(frozen=True, slots=True, kw_only=True)
class KansasYearFacts:
    """One candidate's federal facts. Money is nominal dollars."""

    year: int
    joint: bool
    primary_age: int
    spouse_age: int
    federal_agi: float
    taxable_social_security: float

    def __post_init__(self) -> None:
        """Refuse years before the published schedule and non-finite money."""
        if type(self.year) is not int or self.year < FIRST_YEAR:
            raise ValueError('The shared Kansas quote starts in 2026.')
        if not all(isfinite(value) for value in (self.federal_agi, self.taxable_social_security)):
            raise ValueError('Kansas facts must be finite.')


def price(facts: KansasYearFacts) -> KansasTaxQuote:
    """Return the Kansas quote for one candidate year."""
    income = KansasAgiInputs(
        federal_agi=facts.federal_agi, federal_taxable_social_security=facts.taxable_social_security,
        federal_taxable_kansas_exempt_retirement=0.0, federal_taxable_us_obligation_interest=0.0,
        federal_exempt_non_kansas_municipal_interest=0.0, federal_excluded_kpers_contributions=0.0,
    )
    return quote_kansas_resident(facts.year, 'MFJ' if facts.joint else 'Single', facts.primary_age,
                                 facts.spouse_age if facts.joint else None, income, project_nominal=True)
