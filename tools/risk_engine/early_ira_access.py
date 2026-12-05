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


@dataclass(frozen=True, slots=True, kw_only=True)
class TraditionalIraPlan:
    """Confirm one fully taxable IRA and the owner's intended dates in each modeled year."""

    age_59_half_date: date
    distribution_dates: tuple[date, ...]
    elect_early_cash: bool

    def __post_init__(self) -> None:
        """Prevent a partial annual schedule from silently selecting an age convention."""
        if (type(self.age_59_half_date) is not date or type(self.distribution_dates) is not tuple
                or not self.distribution_dates or any(type(day) is not date for day in self.distribution_dates)):
            raise ValueError('Supply a confirmed calendar date for each annual draw and for age 59½.')
        if type(self.elect_early_cash) is not bool:
            raise ValueError('Choose whether to elect early IRA cash.')


@dataclass(frozen=True, slots=True)
class TraditionalIraAccess:
    """Eligible discretionary cash and additional tax rates for one date."""

    balance: Decimal
    distribution_date: date
    age_59_half_date: date
    state: str
    elect_early_cash: bool

    def __post_init__(self) -> None:
        """Require confirmed owner dates and a reviewed state."""
        if type(self.distribution_date) is not date or type(self.age_59_half_date) is not date:
            raise ValueError('Supply confirmed calendar dates for the draw and age 59½.')
        if not isinstance(self.balance, Decimal) or not self.balance.is_finite() or self.balance < _ZERO:
            raise ValueError('Use a finite, nonnegative traditional IRA balance.')
        if self.state not in _STATE_EARLY_RATES:
            raise ValueError('Use a state with reviewed early IRA tax treatment.')
        if type(self.elect_early_cash) is not bool:
            raise ValueError('Choose whether to elect early IRA cash.')

    @property
    def is_early(self) -> bool:
        """Determine access using the distribution date."""
        return self.distribution_date < self.age_59_half_date

    @property
    def available_cash(self) -> Decimal:
        """Make the full balance available under the confirmed election or age."""
        return self.balance if self.elect_early_cash or not self.is_early else _ZERO

    @property
    def rates(self) -> tuple[Decimal, Decimal]:
        """Return separate federal and state rates for cash priced under this election."""
        return (_FEDERAL_EARLY_RATE, _STATE_EARLY_RATES[self.state]) if self.is_early else (_ZERO, _ZERO)

    def additional_tax(self, cash: Decimal) -> tuple[Decimal, Decimal]:
        """Return the federal and state additional tax on an eligible draw."""
        if not isinstance(cash, Decimal) or not cash.is_finite() or not _ZERO <= cash <= self.available_cash:
            raise ValueError('The IRA draw must be within the available cash.')
        federal, state = self.rates
        return cash * federal, cash * state


def traditional_ira_access(
    balance: Decimal, distribution_date: date, age_59_half_date: date, state: str, *, elect_early_cash: bool,
) -> TraditionalIraAccess:
    """Price an optional early draw from a fully taxable traditional IRA."""
    return TraditionalIraAccess(balance, distribution_date, age_59_half_date, state, elect_early_cash)
