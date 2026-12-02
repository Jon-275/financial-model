"""Price owner-specific private retirement withdrawals in dated Missouri forecasts."""

from dataclasses import dataclass, fields, replace
from decimal import Decimal
from math import fsum, isfinite
from sys import float_info

from published_tax import FEDERAL, SCALARS
from state_policy import FLORIDA_POLICY

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_cash_intervals import MAX_AGI
from .missouri_owner_handoff import MissouriIncomeByOwner, _price_classified_owner_income
from .missouri_tax import MissouriOwner, _PRIVATE_PENSION_SINGLE_LIMIT
from .missouri_tax_forecast import (
    Missouri2027TaxForecast, Missouri2028PolicyForecast, Missouri2028TaxForecast, Missouri2029PolicyForecast,
    Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriLaterJointPolicy, MissouriLaterSinglePolicy,
    Missouri2029TaxForecast, MissouriAgedYearPolicy, MissouriFundingBasis, MissouriIndexedYearPolicy, MissouriIndexedYearTaxForecast,
    _estimate_missouri_indexed_tax, _reviewed_senior_max_age, estimate_missouri_2027_tax,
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

    Confirm eligible senior owner numbers without storing Social Security
    numbers. Declare any unsupported tax fact, such as a credit, local tax,
    out-of-state income or distribution penalty.
    """

    full_year_missouri_resident: bool
    standard_deduction: bool
    unsupported_items: tuple[str, ...]
    confirmed_senior_owners: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        """Accept only finite amounts and the classified one-year case."""
        if self.full_year_missouri_resident is not True or self.standard_deduction is not True:
            raise ValueError('Missouri funding requires full-year residency and the standard deduction.')
        if self.unsupported_items != ():
            raise ValueError('Missouri funding does not price additional taxes, credits or deductions.')
        if (not isinstance(self.confirmed_senior_owners, tuple)
                or any(type(owner) is not int or owner not in (1, 2) for owner in self.confirmed_senior_owners)
                or tuple(sorted(set(self.confirmed_senior_owners))) != self.confirmed_senior_owners):
            raise ValueError('Supply each confirmed senior owner number once in filer order.')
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
    missouri: Missouri2027TaxForecast | Missouri2028TaxForecast | Missouri2029TaxForecast | MissouriIndexedYearTaxForecast
    federal_payroll_tax: float
    enhanced_senior_deduction: Decimal = Decimal(0)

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


def _senior_deduction(
    basis: MissouriFundingBasis, filing: str, income: MissouriFundingInputs, draws: tuple[MissouriOwnerDraw, ...],
) -> Decimal:
    """Price §151(d)(5)(C) only for explicitly confirmed dated ordinary-income owners."""
    senior = tuple(draw.owner_number for draw in draws if draw.income.age >= 65)
    maximum_age = _reviewed_senior_max_age(basis)
    aged = isinstance(basis, (MissouriAgedYearPolicy, Missouri2032JointPolicy, Missouri2033JointPolicy,
                             MissouriLaterJointPolicy, MissouriLaterSinglePolicy))
    if aged and not senior:
        raise ValueError('The aged continuation requires at least one confirmed owner aged 65 or older.')
    if not senior and not income.confirmed_senior_owners:
        return Decimal(0)
    if senior != income.confirmed_senior_owners:
        raise ValueError(f'Use ages 60 to 64, or explicitly confirm each eligible senior owner aged 65 to {maximum_age}.')
    year = basis.year
    if (year not in (2027, 2028, 2029) and not aged
            or any(not 60 <= draw.income.age <= maximum_age for draw in draws)):
        raise ValueError(f'The Missouri {year} ordinary-income funding basis allows ages 60 to {maximum_age}.')
    if (any((income.qualified_dividends, income.investment_interest, income.social_security, income.hsa_contribution))
            or income.payroll_tax > income.ordinary_income):
        raise ValueError('Missouri senior funding requires ordinary income only and any fixed payroll tax within that income.')
    if any(draw.income.qualified_private_pension or draw.income.blind or draw.income.social_security_disability
           for draw in draws):
        raise ValueError('Missouri senior funding requires zero existing pension, blindness and disability claims.')
    if (filing == 'Single' and not isinstance(basis, MissouriLaterSinglePolicy)
            and income.ordinary_income < _PRIVATE_PENSION_SINGLE_LIMIT):
        raise ValueError('The Missouri Single senior case requires at least $25,000 of ordinary income before draws.')
    agi = Decimal(str(income.ordinary_income)) + sum(Decimal(str(draw.withdrawal)) for draw in draws)
    if agi > MAX_AGI:
        raise ValueError(f'Missouri senior funding supports up to ${MAX_AGI:,} of income plus draws.')
    if year >= 2029:
        return Decimal(0)
    threshold = 75_000 if filing == 'Single' else 150_000
    per_owner = max(Decimal(0), 6_000 - Decimal('.06') * max(Decimal(0), agi - threshold))
    return len(senior) * per_owner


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
    if not isinstance(basis, (MissouriBracketForecast, Missouri2028PolicyForecast, Missouri2029PolicyForecast,
                              MissouriIndexedYearPolicy)):
        raise ValueError('Supply a dated Missouri forecast.')
    if filing not in ('Single', 'MFJ'):
        raise ValueError('Missouri funding requires Single or MFJ.')
    expected = (1,) if filing == 'Single' else (1, 2)
    if (not isinstance(draws, tuple) or not all(isinstance(draw, MissouriOwnerDraw) for draw in draws)
            or tuple(draw.owner_number for draw in draws) != expected):
        raise ValueError('Supply one actual draw record for each Missouri owner in filer order.')
    if not isinstance(income, MissouriFundingInputs):
        raise ValueError('Supply the restricted Missouri funding income and eligibility facts.')
    if isinstance(basis, Missouri2032JointPolicy) and (
        filing != 'MFJ' or tuple(draw.income.age for draw in draws) != (68, 69) or income.ordinary_income
    ):
        raise ValueError('The 2032 continuing case requires retired Joint owners aged 68 and 69 with no other income.')
    if isinstance(basis, Missouri2033JointPolicy) and (
        filing != 'MFJ' or tuple(draw.income.age for draw in draws) != (69, 70) or income.ordinary_income
    ):
        raise ValueError('The 2033 continuing case requires retired Joint owners aged 69 and 70 with no other income.')
    if isinstance(basis, MissouriLaterJointPolicy) and (
        filing != 'MFJ' or tuple(draw.income.age for draw in draws) != (basis.year - 1964, basis.year - 1963)
        or income.ordinary_income
    ):
        raise ValueError('The later Missouri forecast requires the same two retired owners and no other income.')
    if isinstance(basis, MissouriLaterSinglePolicy) and (
        filing != 'Single' or draws[0].income.age != basis.age or income.ordinary_income
    ):
        raise ValueError('The later Missouri Single forecast requires the same retired owner and no other income.')
    if (isinstance(basis, MissouriIndexedYearPolicy)
            and not isinstance(basis, (MissouriAgedYearPolicy, Missouri2032JointPolicy, Missouri2033JointPolicy,
                                       MissouriLaterJointPolicy, MissouriLaterSinglePolicy))
            and any(not 60 <= draw.income.age <= 64 for draw in draws)):
        raise ValueError('The Missouri indexed horizon requires owner ages 60 to 64.')
    if not isinstance(tables, TaxTables) or tables.state_policy != FLORIDA_POLICY:
        raise ValueError('Missouri funding requires federal-only tax tables.')
    for address, value in _FEDERAL_TABLE_VALUES.items():
        actual = tables._cells.get(address)
        if type(actual) not in (int, float) or actual != value:
            raise ValueError(f'Missouri funding requires the published 2027 federal value at Tax_Tables!{address}.')

    enhanced = _senior_deduction(basis, filing, income, draws)
    owners = tuple(replace(
        draw.income,
        federal_ordinary_before_social_security=draw.income.federal_ordinary_before_social_security + draw.withdrawal,
        qualified_private_pension=draw.income.qualified_private_pension + draw.withdrawal,
    ) for draw in draws)
    federal, allocated = _price_classified_owner_income(
        basis.year, filing, tables, income, owners,
        traditional_draw=fsum(draw.withdrawal for draw in draws), conversion=0, realized_gain=0,
        federal_index=1 if isinstance(basis, MissouriBracketForecast) else float(basis.federal_index),
        enhanced_senior_deduction=float(enhanced),
    )
    # Missouri §143.171 uses federal Chapter 1 income tax for this no-credit case.
    eligible = federal.federal_ordinary + federal.federal_gains + federal.amt
    primary, *spouse = allocated
    missouri = (estimate_missouri_2027_tax(basis, filing, primary, eligible, *spouse)
                if isinstance(basis, MissouriBracketForecast)
                else _estimate_missouri_indexed_tax(basis, filing, primary, eligible, *spouse))
    return MissouriOwnerFundingQuote(draws, allocated, federal, eligible, missouri, income.payroll_tax, enhanced)
