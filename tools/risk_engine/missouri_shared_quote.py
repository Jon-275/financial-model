"""Price Missouri for one shared-model year, the way the workbook's Missouri slots do.

The workbook carries household totals, so the owner split follows fixed rules (see
``tools/missouri_state_quote.py``): wages, deferrals and HSA follow the wage split,
traditional draws and conversions belong to the account owner, and the rest of the
household's income is split equally. The Missouri rules are the ones in
``missouri_tax._estimate_owner_tax``. 2027 uses the CPI forecast chart; later years scale
it by modeled inflation.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from math import isfinite

from .missouri_bracket_forecast import MISSOURI_PLAN_CHART
from .missouri_tax import MissouriOwner, MissouriTaxQuote, _estimate_owner_tax


_BOUNDS = MISSOURI_PLAN_CHART.upper_bounds
_BASES = MISSOURI_PLAN_CHART.base_tax
_RATES = tuple(float(rate) for rate in MISSOURI_PLAN_CHART.rates)


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriYearFacts:
    """One candidate's federal facts and the household amounts the owner split needs.

    Money is nominal dollars. ``tax_index`` is the workbook's tax index for the year and
    ``inflation`` its modeled annual inflation, so 2027 has index ``1 + inflation``.
    """

    year: int
    joint: bool
    primary_age: int
    spouse_age: int
    tax_index: float
    inflation: float
    federal_agi: float
    federal_capital_income: float
    taxable_social_security: float
    wages: float
    primary_wages: float
    deferrals: float
    hsa: float
    account_owner: int
    traditional_draw: float
    conversion: float
    other_income: float
    interest: float
    dividends: float
    federal_income_tax: float
    premium_credit: float
    standard_deduction: float

    def __post_init__(self) -> None:
        """Refuse years before the forecast chart and an unknown account owner."""
        if type(self.year) is not int or self.year < MISSOURI_PLAN_CHART.year:
            raise ValueError('The shared Missouri quote starts in 2027.')
        if self.account_owner not in (1, 2):
            raise ValueError('The traditional account owner is 1 (primary) or 2 (spouse).')
        if not all(isfinite(value) for value in (self.tax_index, self.inflation, self.federal_agi)):
            raise ValueError('Missouri facts must be finite.')


def chart_tax(taxable: float, scale: float) -> float:
    """Price one owner's taxable income on the 2027 chart scaled to the year."""
    amount = taxable / scale
    band = bisect_left(_BOUNDS, amount)
    lower = _BOUNDS[band - 1] if band else 0
    return scale * (_BASES[band] + _RATES[band] * (amount - lower))


def owners(facts: MissouriYearFacts) -> tuple[MissouriOwner, ...]:
    """Split the household's federal facts between the owners."""
    capital = facts.federal_capital_income
    if not facts.joint:
        return (MissouriOwner(age=facts.primary_age, federal_agi=facts.federal_agi,
                              federal_net_capital_gain=capital,
                              federal_taxable_social_security=facts.taxable_social_security,
                              qualified_private_pension=facts.traditional_draw),)
    share = facts.primary_wages / facts.wages if facts.wages > 0 else 0
    account = facts.traditional_draw + facts.conversion
    shared = (facts.other_income + facts.interest + facts.dividends
              + facts.taxable_social_security + capital) / 2
    primary = (facts.primary_wages - (facts.deferrals + facts.hsa) * share
               + (account if facts.account_owner == 1 else 0) + shared)
    draws = (facts.traditional_draw, 0.0) if facts.account_owner == 1 else (0.0, facts.traditional_draw)
    return tuple(
        MissouriOwner(age=age, federal_agi=agi, federal_net_capital_gain=capital / 2,
                      federal_taxable_social_security=facts.taxable_social_security / 2,
                      qualified_private_pension=draw)
        for age, agi, draw in zip((facts.primary_age, facts.spouse_age),
                                  (primary, facts.federal_agi - primary), draws, strict=True)
    )


def price(facts: MissouriYearFacts) -> MissouriTaxQuote:
    """Return the Missouri quote for one candidate year."""
    scale = facts.tax_index / (1 + facts.inflation)
    eligible = max(0.0, facts.federal_income_tax - facts.premium_credit)
    return _estimate_owner_tax(owners(facts), eligible, (facts.standard_deduction, 0.0),
                               lambda taxable: chart_tax(taxable, scale))
