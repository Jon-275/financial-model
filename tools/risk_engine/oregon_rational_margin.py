"""Certify Oregon funding signs with rational federal and state tax."""

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from math import ulp

from published_tax import FEDERAL, FEDERAL_STANDARD_DEDUCTIONS_2027, SCALARS
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .oregon_retirement_income_credit import _CREDIT_RATE, _LAST_CREDIT_YEAR, _income_and_pension_limits
from .oregon_signed_funding import _OREGON_PRECISION_BUFFER
from .oregon_tax import (
    JOINT_AGE_OR_BLIND_INCREASE, SINGLE_AGE_OR_BLIND_INCREASE, OregonIncomeBasis,
    _FEDERAL_SUBTRACTION_CAPS, _INCOME_SCHEDULES, _federal_agi_boundaries, _income_chart,
)


@dataclass(frozen=True, slots=True)
class OregonExactMarginTax:
    """The exact liability and state bracket coordinate for one dated quote."""

    liability: Fraction
    taxable_income: Fraction


_QuoteTax = Callable[[Fraction, Fraction, Fraction, OregonFundingTax], OregonExactMarginTax | None]


def bind_sampled_margin_tax(
    pricer: OregonCandidatePricer, federal_index: Fraction | None, *, owner_eligible: bool,
) -> _QuoteTax | None:
    """Prepare a separate ordinary income quote for near-zero cash decisions."""
    if not isinstance(federal_index, Fraction) or federal_index <= 0:
        return None
    facts = pricer.income
    if any((facts.payroll_tax, facts.investment_interest, facts.tax_exempt_interest, facts.qualified_dividends,
            facts.social_security, facts.hsa_contribution, facts.opening_federal_loss,
            pricer.oregon_income_additions, pricer.oregon_income_subtractions)):
        return None
    year, fed, filing = pricer.year, pricer.federal_tax, pricer.filing_status
    joint = filing == 'MFJ'
    seniors = fed.senior_deduction_count
    if seniors is None:
        return None
    deduction, senior = FEDERAL_STANDARD_DEDUCTIONS_2027[filing]
    floors, rates = FEDERAL[6 if joint else 144], (.10, .12, .22, .24, .32, .35, .37)
    amt = SCALARS[235 if joint else 236][1]
    factor = float(federal_index)
    if (fed._ordinary.floors != tuple(floor * factor for floor in floors)
            or len(fed._ordinary.rates) != len(rates)
            or any(abs(actual - expected) > ulp(expected)
                   for actual, expected in zip(fed._ordinary.rates, rates, strict=True))
            or fed.federal_deduction != deduction * factor + seniors * (senior * factor)
            or fed._amt_exemption != amt * factor):
        return None
    forecast = pricer.income_forecast
    basis = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
    schedule = forecast if forecast is not None else _INCOME_SCHEDULES[basis]
    chart = (_income_chart(joint, basis) if forecast is None else
             forecast.joint_chart if joint else forecast.single_chart)
    state_deduction = (schedule.joint_deduction if joint else schedule.single_deduction) + seniors * (
        JOINT_AGE_OR_BLIND_INCREASE if joint else SINGLE_AGE_OR_BLIND_INCREASE
    )
    exemption_limit, caps_start = _federal_agi_boundaries(joint)
    caps = _FEDERAL_SUBTRACTION_CAPS if forecast is None else forecast.federal_subtraction_caps
    state_credit = schedule.exemption_credit * (2 if joint else 1)
    pension_base, pension_limit = _income_and_pension_limits(joint)
    federal_floors = tuple(floor * federal_index for floor in floors)
    federal_rates = tuple(Fraction(str(rate)) for rate in rates)
    federal_deduction = (deduction + seniors * senior) * federal_index

    def price(magi: Fraction, traditional: Fraction, aca: Fraction, displayed: OregonFundingTax) -> OregonExactMarginTax | None:
        """Reprice the same cash and statutory amounts on the exact fiscal index."""
        if magi >= amt * federal_index:
            return None
        taxable = max(Fraction(0), magi - federal_deduction)
        taxable_edges = (*federal_floors, max(taxable, federal_floors[-1]))
        federal = sum(max(Fraction(0), min(taxable, high) - low) * rate
                      for (low, high), rate in zip(pairwise(taxable_edges), federal_rates, strict=True))
        subtraction = min(max(Fraction(0), federal - aca), caps[bisect_right(caps_start, magi)])
        adjusted = max(Fraction(0), magi - state_deduction - subtraction)
        _, base, lower, rate = next(row for row in chart if adjusted <= row[0])
        gross = base + (adjusted - lower) * Fraction(str(rate))
        state = max(Fraction(0), gross - (state_credit if magi <= exemption_limit else 0))
        if owner_eligible and year <= _LAST_CREDIT_YEAR:
            capped = min(traditional, max(Fraction(0), pension_limit - max(Fraction(0), magi - pension_base)))
            state = max(Fraction(0), state - capped * Fraction(str(_CREDIT_RATE)))
        if (abs(Fraction(displayed.federal.total_tax) - federal) > _OREGON_PRECISION_BUFFER
                or abs(Fraction(displayed.oregon.income_tax) - state) > _OREGON_PRECISION_BUFFER):
            raise ValueError(f'Oregon {year} exact margin tax differs from the reviewed quote.')
        return OregonExactMarginTax(federal + state, adjusted)

    return price
