"""Close guarded Missouri cash years and carry the actual owner balances."""

from dataclasses import dataclass
from decimal import Decimal

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_cash_oracle import MissouriCashSettlement
from .missouri_funding import MissouriFundingInputs, MissouriOwnerDraw
from .missouri_joint_cash import _settle_missouri_joint_cash
from .missouri_single_cash import _settle_missouri_single_cash
from .missouri_tax_forecast import MissouriFundingBasis
from .tax import TaxTables


@dataclass(frozen=True, slots=True)
class MissouriOpeningOwner:
    """An owner's private balance and age at the previous calendar year end."""

    owner_number: int
    age: int
    balance: Decimal

    def __post_init__(self) -> None:
        """Reject missing identities, ages and owned balances."""
        if type(self.owner_number) is not int or self.owner_number not in (1, 2) or type(self.age) is not int or self.age < 0:
            raise ValueError('Specify the Missouri opening account owner and their age at the previous year end.')
        if not isinstance(self.balance, Decimal) or not self.balance.is_finite() or self.balance < 0:
            raise ValueError('Supply a finite, nonnegative Missouri opening owner balance in Decimal dollars.')


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriAnnualOpening:
    """Owned accounts, available cash and arrears entering the named cash year."""

    year: int
    filing: str
    owners: tuple[MissouriOpeningOwner, ...]
    cash: Decimal = Decimal(0)
    tax_payable: Decimal = Decimal(0)
    bills_payable: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        """Keep each opening balance with its cash year and filer."""
        if type(self.year) is not int or self.year < 2027 or self.filing not in ('Single', 'MFJ'):
            raise ValueError('Supply a dated Missouri Single or Joint opening.')
        expected = (1,) if self.filing == 'Single' else (1, 2)
        if (not isinstance(self.owners, tuple) or not all(isinstance(owner, MissouriOpeningOwner) for owner in self.owners)
                or tuple(owner.owner_number for owner in self.owners) != expected):
            raise ValueError('Supply actual Missouri opening owners in filer order.')
        if any(not isinstance(value, Decimal) or not value.is_finite() or value < 0
               for value in (self.cash, self.tax_payable, self.bills_payable)):
            raise ValueError('Use nonnegative, finite Decimal amounts for Missouri opening cash and liabilities.')


@dataclass(frozen=True, slots=True)
class MissouriAnnualSettlement:
    """Auditable cash payments and closing balances before any unmodeled transfers."""

    opening: MissouriAnnualOpening
    ordinary_income_cents: int
    bills_due_cents: int
    funding: MissouriCashSettlement
    prior_tax_paid: Decimal
    current_tax_paid: Decimal
    prior_bills_paid: Decimal
    current_bills_paid: Decimal
    next_opening: MissouriAnnualOpening
    minimum_draw_cents: int = 0


def settle_missouri_2027_annual(
    brackets: MissouriBracketForecast, tables: TaxTables, opening: MissouriAnnualOpening, income: MissouriFundingInputs,
    owners: tuple[MissouriOwnerDraw, ...], *, first_owner: int, bills_due_cents: int, capture_intervals: bool = False,
) -> MissouriAnnualSettlement:
    """Keep the existing one-year entry point tied to the 2027 chart."""
    if not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Supply an explicit Missouri 2027 bracket forecast.')
    return _settle_missouri_annual(
        brackets, tables, opening, income, owners, first_owner=first_owner, bills_due_cents=bills_due_cents,
        capture_intervals=capture_intervals,
    )


def _settle_missouri_annual(
    basis: MissouriFundingBasis, tables: TaxTables, opening: MissouriAnnualOpening, income: MissouriFundingInputs,
    owners: tuple[MissouriOwnerDraw, ...], *, first_owner: int, bills_due_cents: int, capture_intervals: bool = False,
    minimum_draw_cents: int = 0,
) -> MissouriAnnualSettlement:
    """Settle the cash year with its supplied policy and any verified draw floor.

    The scope is the ordinary-income forecast of the Single and Joint cent
    searches. Ordinary income is received in cash before the quoted taxes.
    The caller supplies current bills and actual penalty-free account access.
    Private balances change only by the proved draw in the supplied order.
    """
    if not isinstance(opening, MissouriAnnualOpening) or opening.year != basis.year:
        raise ValueError(f'Missouri annual settlement requires its dated tax policy for {basis.year}.')
    if not isinstance(income, MissouriFundingInputs):
        raise ValueError('Supply explicit Missouri annual ordinary-income facts.')
    if (not isinstance(owners, tuple) or len(owners) != len(opening.owners)
            or any(not isinstance(draw, MissouriOwnerDraw) or draw.owner_number != previous.owner_number
                   or draw.income.age != previous.age + 1 or Decimal(str(draw.opening_balance)) != previous.balance
                   for previous, draw in zip(opening.owners, owners, strict=True))):
        raise ValueError('Match each Missouri opening account, owner and age to the dated opening.')
    ordinary = Decimal(str(income.ordinary_income)).scaleb(2)
    if ordinary != ordinary.to_integral_value():
        raise ValueError('Enter ordinary cash income in whole cents.')
    ordinary_cents = int(ordinary)
    carry = opening.cash - opening.tax_payable - opening.bills_payable
    if opening.filing == 'Single':
        if type(first_owner) is not int or first_owner != 1:
            raise ValueError('Missouri Single requires owner 1 as the first owner.')
        funding = _settle_missouri_single_cash(
            basis, tables, income, owners[0], cash_before_draw_cents=ordinary_cents, bills_due_cents=bills_due_cents,
            cash_adjustment=carry, capture_intervals=capture_intervals, minimum_draw_cents=minimum_draw_cents,
        )
    else:
        funding = _settle_missouri_joint_cash(
            basis, tables, income, (owners[0], owners[1]), first_owner=first_owner,
            cash_before_draw_cents=ordinary_cents, bills_due_cents=bills_due_cents, cash_adjustment=carry,
            capture_intervals=capture_intervals, minimum_draw_cents=minimum_draw_cents,
        )

    return _close_missouri_annual(opening, funding, ordinary.scaleb(-2), minimum_draw_cents=minimum_draw_cents)


def _close_missouri_annual(
    opening: MissouriAnnualOpening, funding: MissouriCashSettlement, ordinary_cash: Decimal, *,
    minimum_draw_cents: int = 0,
) -> MissouriAnnualSettlement:
    """Close the dated opening from a verified selection and its cash quote."""
    ordinary_cents, bills_due_cents = funding.cash_before_draw_cents, funding.bills_due_cents
    draws = tuple(Decimal(cents).scaleb(-2) for cents in funding.owner_draw_cents)
    current_tax = funding.quote.cash_tax_due
    current_bills = Decimal(bills_due_cents).scaleb(-2)
    next_opening = MissouriAnnualOpening(
        year=opening.year + 1, filing=opening.filing,
        owners=tuple(MissouriOpeningOwner(owner.owner_number, owner.age + 1, owner.balance - draw)
                     for owner, draw in zip(opening.owners, draws, strict=True)),
        cash=opening.cash + ordinary_cash + sum(draws),
    )
    paid, next_opening = pay_missouri_cash(opening, next_opening, current_tax, current_bills)
    return MissouriAnnualSettlement(
        opening, ordinary_cents, bills_due_cents, funding, *paid, next_opening, minimum_draw_cents,
    )


def pay_missouri_cash(
    opening: MissouriAnnualOpening, prepayment: MissouriAnnualOpening, current_tax: Decimal, current_bills: Decimal,
) -> tuple[tuple[Decimal, Decimal, Decimal, Decimal], MissouriAnnualOpening]:
    """Pay prior tax, current tax, prior bills and current bills in exact dollars."""
    available = prepayment.cash
    prior_tax_paid = min(available, opening.tax_payable)
    available -= prior_tax_paid
    current_tax_paid = min(available, current_tax)
    available -= current_tax_paid
    prior_bills_paid = min(available, opening.bills_payable)
    available -= prior_bills_paid
    current_bills_paid = min(available, current_bills)
    close = MissouriAnnualOpening(
        year=prepayment.year, filing=prepayment.filing, owners=prepayment.owners,
        cash=available - current_bills_paid,
        tax_payable=(opening.tax_payable - prior_tax_paid) + (current_tax - current_tax_paid),
        bills_payable=(opening.bills_payable - prior_bills_paid) + (current_bills - current_bills_paid),
    )
    return (prior_tax_paid, current_tax_paid, prior_bills_paid, current_bills_paid), close
