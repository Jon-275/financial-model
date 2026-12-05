"""Exclude a possible Oregon retirement-income credit before pricing the plan."""

from dataclasses import dataclass
from math import isfinite

from risk_engine.oregon_retirement_income_credit import _CREDIT_OWNER_AGE, _LAST_CREDIT_YEAR, _income_and_pension_limits
from risk_engine.oregon_tax import _age, _amount


OPENING_YEAR = 2026
STRESS_END_AGE = 105
LAST_REVIEW_OFFSET = _LAST_CREDIT_YEAR - OPENING_YEAR
SINGLE_INCOME_LIMIT = sum(_income_and_pension_limits(False))
JOINT_INCOME_LIMIT = sum(_income_and_pension_limits(True))
SINGLE_PENSION_CAP = _income_and_pension_limits(False)[1]
STATUS_CELL = 'H3'
MESSAGE = 'Potential Oregon retirement-income credit. The projection is withheld.'


@dataclass(frozen=True, slots=True, kw_only=True)
class RetirementCreditAdmission:
    """Use the scoped workbook’s literal owner and conservative cash facts."""

    opening_age: int
    opening_owner_age: int
    retirement_age: int
    joint: bool
    opening_balance: float
    wages: float
    wage_growth: float
    employee_deferral: float
    employer_deposit: float


def credit_excluded(facts: RetirementCreditAdmission) -> bool:
    """Prove the credit unavailable across reachable ordinary-income paths."""
    if not isinstance(facts, RetirementCreditAdmission) or type(facts.joint) is not bool:
        raise ValueError('The Oregon credit check requires explicit household and pension facts.')
    age = _age(facts.opening_age, 'opening age')
    owner_age = _age(facts.opening_owner_age, 'opening traditional account owner age')
    retirement = _age(facts.retirement_age, 'retirement age')
    balance = _amount(facts.opening_balance, 'opening traditional balance')
    wages = _amount(facts.wages, 'gross wages')
    growth = _amount(facts.wage_growth, 'annual wage growth', allow_negative=True)
    deferral = _amount(facts.employee_deferral, 'employee deferral')
    deposit = _amount(facts.employer_deposit, 'employer deposit')
    if not 18 <= age < STRESS_END_AGE or growth < -1:
        raise ValueError('The Oregon credit check requires the approved age and wage growth limits.')

    # Count any possible first-year job deposit even if some later market
    # paths exhaust the pension. No balance path can create pension cash
    # when both the opening balance and every possible deposit are zero.
    employee_contribution = deferral > 0 and wages > 0 and growth > -1
    receives_deposit = age + 1 < retirement and (deposit > 0 or employee_contribution)
    pension_possible = balance > 0 or receives_deposit
    if not pension_possible:
        return True

    limit = JOINT_INCOME_LIMIT if facts.joint else SINGLE_INCOME_LIMIT
    for offset in range(1, min(LAST_REVIEW_OFFSET, STRESS_END_AGE - age) + 1):
        # Plan Inputs use start-of-year ages. An owner can have another
        # birthday by year end, when the retirement-credit age is tested.
        if owner_age + offset + 1 < _CREDIT_OWNER_AGE:
            continue
        if age + offset >= retirement or deferral:
            return False
        # The scoped worksheet has fixed nominal wages, no payroll HSA and
        # no negative taxable adjustments. No pension withdrawal can lower
        # adjusted household income below this undiminished wage amount.
        try:
            floor = wages * (1 + growth) ** offset
        except OverflowError:
            return False
        if not isfinite(floor) or floor < limit:
            return False
    return True


def worksheet_check() -> str:
    """Author the same upper owner-age and lower household-income bounds."""
    opened, spouse, retirement = ('Inputs!$B$8', 'Inputs!$B$9', 'Inputs!$B$10')
    wages, growth = ('Inputs!$B$12', 'Inputs!$B$13')
    employee, employer = ('Inputs!$B$32', 'Inputs!$B$33')
    owner_code, filing = ('Inputs!$B$97', 'Inputs!$B$137')
    joint, single = (f'EXACT({filing},"Joint")', f'EXACT({filing},"Single")')
    spouse_owner = f'AND({joint},{owner_code}=2)'
    owner = f'IF({spouse_owner},{spouse},{opened})'
    spouse_age = f'AND(ISNUMBER({spouse}),{spouse}>=18,{spouse}<=120,{spouse}=INT({spouse}))'
    valid_owner = f'AND(ISNUMBER({owner_code}),IF({spouse_owner},{spouse_age},{owner_code}=1))'
    limit = f'IF({joint},{JOINT_INCOME_LIMIT},{SINGLE_INCOME_LIMIT})'
    eligible_year_checks = []
    for offset in range(1, LAST_REVIEW_OFFSET + 1):
        age, candidate_age = f'{opened}+{offset}', f'{owner}+{offset}+1'
        ordinary = f'{wages}*(1+{growth})^{offset}'
        eligible_year_checks.append(
            f'OR({age}>{STRESS_END_AGE},{candidate_age}<{_CREDIT_OWNER_AGE},'
            f'AND({age}<{retirement},{employee}=0,GESTEP({ordinary},{limit})))'
        )
    employee_contribution = f'AND({employee}>0,{wages}>0,{growth}>-1)'
    contributions = f'AND({opened}+1<{retirement},OR({employer}>0,{employee_contribution}))'
    possible = f'OR(Inputs!$B$26>0,{contributions})'
    eligible_years = ','.join(eligible_year_checks)
    active = 'EXACT(Inputs!$B$136,"OR")'
    return (f'=IFERROR(IF({active},AND(OR({single},{joint}),{valid_owner},'
            f'OR(NOT({possible}),AND({eligible_years}))),TRUE()),FALSE())')
