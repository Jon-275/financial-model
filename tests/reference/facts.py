"""Hand formulas for a plan year's facts: what a household earns, spends and is paid before any withdrawal.

Standard library only, exact fractions. Each function states its arithmetic so a person can
check it on paper. Nothing here is tax law: every amount is an entered value of a fictional
household, written in ``HOUSEHOLDS`` below.

The formulas cover a household that uses the simple healthcare budget, has no fixed spending
that ends, no other income, no survivor year and no one-off expense in the years priced,
with inflation of zero or more. A household outside that is refused, not approximated.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

F = Fraction


@dataclass(frozen=True)
class Household:
    """The entered values of one fictional household that the facts below depend on."""
    name: str
    opening_year: int
    age: int
    spouse_age: int
    retirement_age: int
    inflation: Fraction
    medical_inflation: Fraction
    salary: Fraction
    wage_growth: Fraction
    primary_pay_share: Fraction
    deferral: Fraction
    employer_match: Fraction
    roth_saving: Fraction
    working_spending: Fraction
    retired_spending: Fraction
    budget_before_65: Fraction
    budget_from_65: Fraction
    benefit: Fraction
    claim_age: int


HOUSEHOLDS = {
    # Two earners, both working for the three years priced.
    'working couple': Household(
        'working couple', 2026, 35, 33, 60, F('0.025'), F('0.025'), F(95_000), F('0.035'), F('0.5'),
        F(5_000), F(2_000), F(4_000), F(58_000), F(37_800), F(12_000), F(8_000), F(40_000), 67),
    # Retired at the opening, benefits claimed at 62, both reach 65 in the third year.
    'retired couple': Household(
        'retired couple', 2026, 62, 62, 62, F('0.025'), F('0.025'), F(0), F(0), F('0.5'),
        F(0), F(0), F(0), F(58_000), F(70_000), F(9_000), F(6_000), F(30_000), 62),
}


@dataclass(frozen=True)
class Year:
    """One plan year's facts."""
    year: int
    age: int
    spouse_age: int
    working: bool
    price_index: Fraction
    wages: Fraction
    primary_wages: Fraction
    spouse_wages: Fraction
    deferral: Fraction
    employer_match: Fraction
    roth_target: Fraction
    social_security: Fraction
    core_spending: Fraction
    healthcare: Fraction
    cash_income: Fraction


def price_index(household: Household, step: int) -> Fraction:
    """Prices after ``step`` years: (1 + inflation) multiplied by itself ``step`` times."""
    if household.inflation < 0 or step < 1:
        raise ValueError('The hand formulas need inflation of zero or more and a year after the opening.')
    return (1 + household.inflation) ** step


def wages(household: Household, step: int) -> Fraction:
    """Pay in a working year: salary x (1 + wage growth) ** step; nothing from the retirement age on."""
    if household.age + step >= household.retirement_age:
        return F(0)
    return household.salary * (1 + household.wage_growth) ** step


def healthcare(household: Household, step: int) -> Fraction:
    """The simple budget of a retired year: the average of the two people's budgets x medical prices.

    A person under 65 has the budget before 65, otherwise the budget from 65. Medical prices
    are (1 + medical inflation) ** step. A working year has no budget.
    """
    if household.age + step < household.retirement_age:
        return F(0)
    budgets = [household.budget_before_65 if age + step < 65 else household.budget_from_65
               for age in (household.age, household.spouse_age)]
    return sum(budgets, F(0)) / 2 * (1 + household.medical_inflation) ** step


def year(household: Household, step: int) -> Year:
    """Price one plan year.

    deferral = the smaller of pay and entered deferral x prices; match and the Roth saving
    target = entered amount x prices, in a working year. Benefits = entered benefit x prices
    from the claim age. Spending = the working or retired amount x prices. Cash income = pay
    - deferral + benefits.
    """
    prices, pay = price_index(household, step), wages(household, step)
    working = pay > 0 or household.age + step < household.retirement_age
    primary = pay * household.primary_pay_share
    deferral = min(pay, household.deferral * prices) if working else F(0)
    benefit = household.benefit * prices if household.age + step >= household.claim_age else F(0)
    return Year(
        household.opening_year + step, household.age + step, household.spouse_age + step, working, prices, pay,
        primary, pay - primary, deferral, household.employer_match * prices if working else F(0),
        household.roth_saving * prices if working else F(0), benefit,
        (household.working_spending if working else household.retired_spending) * prices,
        healthcare(household, step), pay - deferral + benefit)
