"""Additional tax on fully taxable traditional IRA cash before age 59½.

The owner supplies the date they reach age 59½. This policy covers ordinary
discretionary IRA withdrawals in CA, FL, and TX. Plan distributions, other
exceptions, partially taxable balances, and SEPP payments use separate rules.

Sources: IRS Publication 590-B and California FTB early distributions.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


_ZERO = Decimal(0)
_FEDERAL_EARLY_RATE = Decimal('0.10')
_STATE_EARLY_RATES = {'CA': Decimal('0.025'), 'FL': _ZERO, 'TX': _ZERO}


@dataclass(frozen=True, slots=True)
class TraditionalIraAccess:
    """Eligible discretionary cash and additional tax rates for one date."""

    available_cash: Decimal
    federal_rate: Decimal
    state_rate: Decimal

    def additional_tax(self, cash: Decimal) -> tuple[Decimal, Decimal]:
        """Return the federal and state additional tax on an eligible draw."""
        if not isinstance(cash, Decimal) or not cash.is_finite() or not _ZERO <= cash <= self.available_cash:
            raise ValueError('The IRA draw must be within the available cash.')
        return cash * self.federal_rate, cash * self.state_rate


def traditional_ira_access(
    balance: Decimal, distribution_date: date, age_59_half_date: date, state: str, *, elect_early_cash: bool,
) -> TraditionalIraAccess:
    """Price an optional early draw from a fully taxable traditional IRA."""
    if type(distribution_date) is not date or type(age_59_half_date) is not date:
        raise ValueError('Supply confirmed calendar dates for the draw and age 59½.')
    if not isinstance(balance, Decimal) or not balance.is_finite() or balance < _ZERO:
        raise ValueError('Use a finite, nonnegative traditional IRA balance.')
    if state not in _STATE_EARLY_RATES:
        raise ValueError('Use a state with reviewed early IRA tax treatment.')
    if type(elect_early_cash) is not bool:
        raise ValueError('Choose whether to elect early IRA cash.')
    if distribution_date >= age_59_half_date:
        return TraditionalIraAccess(balance, _ZERO, _ZERO)
    if not elect_early_cash:
        return TraditionalIraAccess(_ZERO, _ZERO, _ZERO)
    return TraditionalIraAccess(balance, _FEDERAL_EARLY_RATE, _STATE_EARLY_RATES[state])
