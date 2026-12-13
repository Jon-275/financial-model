"""Employee state payroll for one year, the way the workbook's one payroll line prices it.

Every state's payroll rates live in the shared state tax table (``tools/state_tax_table.py``).
A rate on all wages applies to the household's wages; a capped rate applies to each
earner's wages up to the Social Security wage base for the year. A state with no rates
owes nothing. The rates:

- California State Disability Insurance: every wage, with no cap since 2024 (the rate is a
  Tax_Tables input, so the caller passes it).
- Oregon statewide transit tax: 0.1% of every wage (``risk_engine.oregon_tax``).
- Paid Leave Oregon: the employee's 60% share of the 1% contribution, on each earner's
  wages up to the Social Security wage base (ORS 657B.150), the cap ``oregon_tax`` uses.

Oregon's Workers' Benefit Fund assessment is charged per hour worked; the model has no
hours, so it is not priced.
"""

from __future__ import annotations

from dataclasses import dataclass


# Oregon's employee rates, which ``oregon_tax`` also prices: the statewide transit tax, and
# Paid Leave Oregon's total rate with the employee's largest share of it.
_STATEWIDE_TRANSIT_RATE = .001
_PAID_LEAVE_TOTAL_RATE = .01
_PAID_LEAVE_EMPLOYEE_MAX_SHARE = .6


@dataclass(frozen=True, slots=True)
class PayrollRates:
    """One state's employee payroll rates: on every wage, and on wages up to the wage base."""

    all_wages: float
    capped_wages: float


NO_PAYROLL = PayrollRates(0.0, 0.0)
OREGON = PayrollRates(_STATEWIDE_TRANSIT_RATE, _PAID_LEAVE_TOTAL_RATE * _PAID_LEAVE_EMPLOYEE_MAX_SHARE)


def california(sdi_rate: float) -> PayrollRates:
    """Return California's rates: State Disability Insurance on every wage."""
    return PayrollRates(sdi_rate, 0.0)


def employee_payroll(rates: PayrollRates, primary_wages: float, spouse_wages: float, wage_base: float) -> float:
    """Return the year's employee state payroll on the two earners' wages."""
    wages = primary_wages + spouse_wages
    capped = min(primary_wages, wage_base) + min(spouse_wages, wage_base)
    return wages * rates.all_wages + rates.capped_wages * capped
