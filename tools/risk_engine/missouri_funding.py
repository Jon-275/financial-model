"""Price owner-specific private retirement withdrawals in dated Missouri forecasts."""

from dataclasses import dataclass, fields, replace
from decimal import Decimal
from math import fsum, isfinite
from sys import float_info

from published_tax import FEDERAL, SCALARS
from state_policy import FLORIDA_POLICY

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_owner_handoff import MissouriIncomeByOwner, _price_classified_owner_income
from .missouri_tax import MissouriOwner
from .missouri_tax_forecast import (
    Missouri2027TaxForecast, Missouri2028PolicyForecast, Missouri2028TaxForecast, MissouriFundingBasis,
    _estimate_missouri_2028_tax, estimate_missouri_2027_tax,
)
from .tax import TaxInputs, TaxResult, TaxTables


# The workbook stores the increment at each federal bracket floor.
_ORDINARY_RATE_STEPS = (.10, .02, .10, .02, .08, .03, .02)
_CAPITAL_RATE_STEPS = (0, .15, .05)
_FEDERAL_TABLE_VALUES = {
    'B219': 1,
    **{f'B{row}': SCALARS[row][1] for row in range(231, 241)},
    **{f'E{row}': floor for start, floors in FEDERAL.items() for row, floor in enumerate(floors, start)},
    **{f'D{row}': step for start in (6, 144) for row, step in enumerate(_ORDINARY_RATE_STEPS, start)},
    **{f'D{row}': step for start in (17, 154) for row, step in enumerate(_CAPITAL_RATE_STEPS, start)},
    'B74': .038, 'B75': 250_000, 'B173': 200_000,
    'B82': .50, 'B83': .26, 'B84': .28,
    'B135': 32_000, 'B136': 44_000, 'B176': 25_000, 'B177': 34_000, 'B137': .50, 'B138': .85,
    'B190': 3_000,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriFundingInputs(TaxInputs):
    """Federal income before draws and explicit facts for a restricted resident case.

    Declare any additional item, including a credit, the enhanced senior
    deduction, a local tax, income from another state, or a distribution
    penalty. Only cases with none are priced.
    """

    full_year_missouri_resident: bool
    standard_deduction: bool
    unsupported_items: tuple[str, ...]

    def __post_init__(self) -> None:
        """Accept only finite amounts and the classified one-year case."""
        if self.full_year_missouri_resident is not True or self.standard_deduction is not True:
            raise ValueError('Missouri funding requires full-year residency and the standard deduction.')
        if self.unsupported_items != ():
            raise ValueError('Missouri funding does not price additional taxes, credits or deductions.')
        for entry in fields(TaxInputs):
            amount = getattr(self, entry.name)
            if type(amount) not in (int, float) or not 0 <= amount <= float_info.max:
                raise ValueError(f'Missouri federal {entry.name} must be finite and nonnegative.')
        if any((self.tax_exempt_interest, self.opening_federal_loss, self.opening_ca_loss, self.sdi)):
            raise ValueError('Missouri funding requires zero tax-exempt interest, opening losses and state payroll tax.')


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriOwnerDraw:
    """One owner's income and proposed fully taxable, penalty-free private draw."""

    owner_number: int
    income: MissouriIncomeByOwner
    opening_balance: float
    accessible_balance: float
    withdrawal: float

    def __post_init__(self) -> None:
        """Check actual owner, accessible assets and income classification."""
        if type(self.owner_number) is not int or self.owner_number not in (1, 2):
            raise ValueError('Choose Missouri owner 1 or 2.')
        if not isinstance(self.income, MissouriIncomeByOwner) or type(self.income.age) is not int or self.income.age < 0:
            raise ValueError('Supply classified Missouri owner income and age at year end.')
        if (any(type(amount) not in (int, float) or not 0 <= amount <= float_info.max
                for amount in (self.opening_balance, self.accessible_balance, self.withdrawal))
                or not self.withdrawal <= self.accessible_balance <= self.opening_balance):
            raise ValueError('Each withdrawal must fit its owner’s accessible and opening balance.')
        pension = self.income.qualified_private_pension
        if (type(pension) not in (int, float) or not isfinite(pension)
                or not 0 <= pension <= self.income.federal_ordinary_before_social_security):
            raise ValueError('Classified private pension must be included in finite nonnegative owner ordinary income.')
        if (self.income.federal_net_capital_gain or self.income.qualified_public_pension
                or self.income.other_state_additions or self.income.other_state_subtractions):
            raise ValueError('Missouri funding requires zero capital income, public pension and additional state adjustments.')


@dataclass(frozen=True, slots=True)
class MissouriOwnerFundingQuote:
    """Record the proposed transactions, both tax calculations and owner amounts."""

    draws: tuple[MissouriOwnerDraw, ...]
    owner_income: tuple[MissouriOwner, ...]
    federal: TaxResult
    eligible_federal_income_tax: float
    missouri: Missouri2027TaxForecast | Missouri2028TaxForecast
    federal_payroll_tax: float

    @property
    def total_withdrawal(self) -> float:
        """Sum the owner's proposed cash from private accounts."""
        return fsum(draw.withdrawal for draw in self.draws)

    @property
    def current_tax_due(self) -> float:
        """Combine current federal and state liability, counting payroll once."""
        return self.federal.total_tax + self.missouri.tax.total_tax

    @property
    def cash_tax_due(self) -> Decimal:
        """Sum the individual quoted taxes without rounding any cash components."""
        amounts = (
            self.federal.federal_ordinary, self.federal.federal_gains, self.federal.niit, self.federal.amt,
            self.federal_payroll_tax, *self.missouri.tax.owner_tax,
        )
        # Converting a float aggregate would carry its addition error into the funding decision.
        return sum((Decimal(str(amount)) for amount in amounts), Decimal(0))

    def cash_margin(self, cash_for_tax_cents: int, *, cash_adjustment: Decimal = Decimal(0)) -> Decimal:
        """Compare exact available cash and prior-year carry with current tax."""
        return Decimal(cash_for_tax_cents).scaleb(-2) + cash_adjustment - self.cash_tax_due

    @property
    def closing_balances(self) -> tuple[float, ...]:
        """Report each balance after withdrawal and before returns or deposits."""
        return tuple(draw.opening_balance - draw.withdrawal for draw in self.draws)

    @property
    def accessible_remaining(self) -> tuple[float, ...]:
        """Report the unused accessible portion of each owner's opening balance."""
        return tuple(draw.accessible_balance - draw.withdrawal for draw in self.draws)


Missouri2027OwnerFundingQuote = MissouriOwnerFundingQuote


def quote_missouri_2027_owner_draws(
    brackets: MissouriBracketForecast, filing: str, tables: TaxTables, income: MissouriFundingInputs,
    draws: tuple[MissouriOwnerDraw, ...],
) -> Missouri2027OwnerFundingQuote:
    """Price one nominal 2027 proposal with owner records in filer order.

    Owner 1 is the single or primary filer. For Joint, owner 2 is the spouse.
    The caller supplies each classified pre-draw fact and penalty-free access
    limit. Brokerage sales, conversions and other transfers are outside this quote.
    """
    if not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Supply an explicit Missouri 2027 bracket forecast.')
    return _quote_missouri_forecast_owner_draws(brackets, filing, tables, income, draws)


def _quote_missouri_forecast_owner_draws(
    basis: MissouriFundingBasis, filing: str, tables: TaxTables, income: MissouriFundingInputs,
    draws: tuple[MissouriOwnerDraw, ...],
) -> MissouriOwnerFundingQuote:
    """Price an owner draw with the admitted state and federal basis for its own year."""
    if not isinstance(basis, (MissouriBracketForecast, Missouri2028PolicyForecast)):
        raise ValueError('Supply a dated Missouri forecast.')
    if filing not in ('Single', 'MFJ'):
        raise ValueError('Missouri funding requires Single or MFJ.')
    expected = (1,) if filing == 'Single' else (1, 2)
    if (not isinstance(draws, tuple) or not all(isinstance(draw, MissouriOwnerDraw) for draw in draws)
            or tuple(draw.owner_number for draw in draws) != expected):
        raise ValueError('Supply one actual draw record for each Missouri owner in filer order.')
    if not isinstance(income, MissouriFundingInputs):
        raise ValueError('Supply the restricted Missouri funding income and eligibility facts.')
    if not isinstance(tables, TaxTables) or tables.state_policy != FLORIDA_POLICY:
        raise ValueError('Missouri funding requires federal-only tax tables.')
    for address, value in _FEDERAL_TABLE_VALUES.items():
        actual = tables._cells.get(address)
        if type(actual) not in (int, float) or actual != value:
            raise ValueError(f'Missouri funding requires the published 2027 federal value at Tax_Tables!{address}.')

    owners = tuple(replace(
        draw.income,
        federal_ordinary_before_social_security=draw.income.federal_ordinary_before_social_security + draw.withdrawal,
        qualified_private_pension=draw.income.qualified_private_pension + draw.withdrawal,
    ) for draw in draws)
    federal, allocated = _price_classified_owner_income(
        basis.year, filing, tables, income, owners,
        traditional_draw=fsum(draw.withdrawal for draw in draws), conversion=0, realized_gain=0,
        federal_index=float(basis.federal_index) if isinstance(basis, Missouri2028PolicyForecast) else 1,
    )
    # Missouri §143.171 uses federal Chapter 1 income tax for this no-credit case.
    eligible = federal.federal_ordinary + federal.federal_gains + federal.amt
    primary, *spouse = allocated
    missouri = (estimate_missouri_2027_tax(basis, filing, primary, eligible, *spouse)
                if isinstance(basis, MissouriBracketForecast)
                else _estimate_missouri_2028_tax(basis, filing, primary, eligible, *spouse))
    return MissouriOwnerFundingQuote(draws, allocated, federal, eligible, missouri, income.payroll_tax)
