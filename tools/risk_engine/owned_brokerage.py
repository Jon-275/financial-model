"""Preserve brokerage ownership through one proposed sale and its posting."""

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite


def _nonnegative_decimals(*amounts: Decimal) -> bool:
    """Check typed dollar values before they can affect owned assets."""
    return all(isinstance(amount, Decimal) and amount.is_finite() and amount >= 0 for amount in amounts)


@dataclass(frozen=True, slots=True)
class BrokerageAmounts:
    """Opening or closing market value and adjusted cost basis in nominal dollars."""

    value: Decimal
    basis: Decimal

    def __post_init__(self) -> None:
        """Require valid amounts and leave embedded gains and losses intact."""
        if not _nonnegative_decimals(self.value, self.basis):
            raise ValueError('Use finite nonnegative owned brokerage value and basis.')


@dataclass(frozen=True, slots=True)
class BrokerageSale:
    """The beginning-of-year proceeds and basis removed for one owner."""

    proceeds: Decimal
    basis_removed: Decimal

    def __post_init__(self) -> None:
        """Require literal sale proceeds and a nonnegative amount of removed basis."""
        if not _nonnegative_decimals(self.proceeds, self.basis_removed):
            raise ValueError('Use finite nonnegative brokerage sale proceeds and removed cost basis.')

    @property
    def realized_gain(self) -> Decimal:
        """Keep signed gain or loss with the account that was sold."""
        return self.proceeds - self.basis_removed


@dataclass(frozen=True, slots=True)
class BrokeragePosting:
    """Opening accounts, selected sales and closing accounts in filing order."""

    opening: tuple[BrokerageAmounts, ...]
    sales: tuple[BrokerageSale, ...]
    closing: tuple[BrokerageAmounts, ...]


@dataclass(frozen=True, slots=True)
class BrokerageOwnership:
    """Confirm the ordered owners and who receives any closing deposits."""

    accounts: tuple[BrokerageAmounts, ...]
    first_owner: int
    deposit_owner: int

    def __post_init__(self) -> None:
        """Require a known owner for every opening account and any deposit."""
        if (not isinstance(self.accounts, tuple) or len(self.accounts) not in (1, 2)
                or any(not isinstance(item, BrokerageAmounts) for item in self.accounts)
                or any(type(owner) is not int or not 1 <= owner <= len(self.accounts)
                       for owner in (self.first_owner, self.deposit_owner))):
            raise ValueError('Confirm one or two brokerage owners, the first owner and the closing deposit owner.')
        if any(account.value == 0 and account.basis for account in self.accounts):
            raise ValueError('Classify any zero-value brokerage positions with remaining cost basis.')

    @property
    def pool(self) -> BrokerageAmounts:
        """Aggregate owner assets for the existing cash and summary views."""
        return BrokerageAmounts(sum((account.value for account in self.accounts), Decimal(0)),
                                sum((account.basis for account in self.accounts), Decimal(0)))

    @property
    def first_limit(self) -> Decimal:
        """Identify the exact exhaustion endpoint of the first selected account."""
        return self.accounts[self.first_owner - 1].value

    def propose(self, request: Decimal) -> tuple[BrokerageSale, ...]:
        """Allocate a pooled request by owner without mutating account state."""
        maximum = self.pool.value
        if not isinstance(request, Decimal) or not request.is_finite() or not 0 <= request <= maximum:
            raise ValueError('The proposed brokerage sale exceeds owned opening assets.')
        first = min(request, self.first_limit)
        sales = []
        for owner, account in enumerate(self.accounts, 1):
            proceeds = first if owner == self.first_owner else request - first
            if proceeds == account.value:
                basis_removed = account.basis
            else:
                basis_removed = proceeds * account.basis / account.value
            sales.append(BrokerageSale(proceeds, basis_removed))
        return tuple(sales)

    def post(self, sales: tuple[BrokerageSale, ...], rate: float, deposit: Decimal) -> BrokeragePosting:
        """Apply return on retained value and then add the explicit owner's deposit."""
        if not _nonnegative_decimals(deposit):
            raise ValueError('Use a finite nonnegative brokerage deposit.')
        if not isfinite(rate) or rate < -1:
            raise ValueError('Use a finite brokerage return of at least -100%.')
        if (not sales or any(not isinstance(sale, BrokerageSale) for sale in sales)
                or sales != self.propose(sum((sale.proceeds for sale in sales), Decimal(0)))):
            raise ValueError('The selected brokerage sale does not match the owner balances and cost basis.')
        factor = 1 + Decimal(str(rate))
        closing = []
        for owner, (account, sale) in enumerate(zip(self.accounts, sales, strict=True), 1):
            deposit_for_owner = deposit if owner == self.deposit_owner else Decimal(0)
            balance = (account.value - sale.proceeds) * factor
            basis = account.basis - sale.basis_removed
            if not balance and basis:
                raise ValueError('Classify the retained worthless brokerage position before adding deposits.')
            closing.append(BrokerageAmounts(balance + deposit_for_owner, basis + deposit_for_owner))
        return BrokeragePosting(self.accounts, sales, tuple(closing))
