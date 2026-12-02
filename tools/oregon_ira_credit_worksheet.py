"""Author the scoped IRA candidate credit and its literal worksheet admission."""

from collections.abc import Callable

import oregon_state_details as details
from risk_engine.oregon_retirement_income_credit import (
    _CREDIT_OWNER_AGE, _CREDIT_RATE, _LAST_CREDIT_YEAR, _income_and_pension_limits,
)


FIRST_CASH_YEAR = 2027
CREDIT_COLUMN = 'AY'
CREDIT_KEY = 'OregonRetirementIncomeCredit'


def scope_checks() -> tuple[tuple[str, str], ...]:
    """Check modeled age, confirmed IRA classification and ordinary receipts."""
    ira, primary, spouse, ordinary = details.IRA_CREDIT_ROWS
    joint = 'EXACT(B137,"Joint")'
    spouse_literal = details.selected(spouse)
    no_spouse = f'AND(B{spouse}=0,OR(ISBLANK({spouse_literal}),{details.literal(spouse)}))'
    ordinary_literal = details.selected(ordinary)
    optional_ordinary = f'OR(ISBLANK({ordinary_literal}),AND({details.literal(ordinary)},OR(B{ordinary}=0,B{ordinary}=1)))'
    return (
        (f'AND({details.literal(ira)},B{ira}=1)', 'Confirm fully taxable qualifying IRA withdrawals on State Details'),
        (f'AND({details.literal(primary)},OR(B{primary}=B8,B{primary}=B8+1),'
         f'IF({joint},AND({details.literal(spouse)},OR(B{spouse}=B9,B{spouse}=B9+1)),{no_spouse}))',
         'Confirm each adult’s December 31, 2027 age for the Oregon IRA estimate'),
        (f'AND(ISNUMBER(B52),B52>=0,{optional_ordinary},OR(B52=0,AND(B86=1,B{ordinary}=1)))',
         'Confirm fully taxable nonpension cash for Oregon other income'),
        ('B31=0', 'Use the Oregon IRA estimate without HSA balances'),
    )


def candidate_credit(year: int, ref: Callable[[str], str], state_tax: str) -> str:
    """Price the credit at the actual traditional payout for the confirmed owner."""
    if year > _LAST_CREDIT_YEAR:
        return '0'
    ira, primary, spouse, _ = details.IRA_CREDIT_ROWS
    age = f'IF(Inputs!$B$97=1,Inputs!$B${primary},Inputs!$B${spouse})+{year-FIRST_CASH_YEAR}'
    return amount_formula(ref('F'), age, ref('W'), ref('AK'), state_tax, f'Inputs!$B${ira}=1')


def amount_formula(filing: str, age: str, distribution: str, income: str, state_tax: str, qualifies: str) -> str:
    """Cap the qualifying taxable pension credit at current Oregon liability."""
    joint = f'EXACT({filing},"MFJ")'
    single_base, single_cap = _income_and_pension_limits(False)
    joint_base, joint_cap = _income_and_pension_limits(True)
    base = f'IF({joint},{joint_base},{single_base})'
    cap = f'IF({joint},{joint_cap},{single_cap})'
    excess = f'MAX(0,{income}-{base})'
    net_pension = f'MIN({distribution},MAX(0,{cap}-{excess}))'
    return (f'IF(AND({qualifies},{age}>={_CREDIT_OWNER_AGE}),'
            f'MIN({state_tax},{_CREDIT_RATE}*{net_pension}),0)')
