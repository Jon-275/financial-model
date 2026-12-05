"""Quote one verified 2027 sale in the shared Missouri brokerage design.

The point quote certifies applicable tax and basis assumptions over the
opening domain. It does not certify search segments or settle a balance.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from math import isfinite, ulp
from typing import Literal

from published_tax import FEDERAL_AMT_2027, FEDERAL_GAIN_FLOORS_2027, FEDERAL_GAIN_RATES

from .cash_precision import decimal_sum, partial_basis_minimum_precision
from .missouri_editable_tax import MISSOURI_PLAN_CHART, _missouri_federal_filing, verified_ordinary_schedule
from .missouri_tax import _federal_tax_deduction, _state_taxable_income
from .owned_brokerage import BrokerageAmounts, BrokerageOwnership, BrokerageSale
from .tax import YearTax


_ZERO = Decimal(0)
_SALE_YEAR = 2027
_LAST_INELIGIBLE_DATE = date(_SALE_YEAR - 1, 1, 1)
_LOSS_LIMIT = Decimal(3000)
_NIIT_THRESHOLD = {'Single': 200_000, 'MFJ': 250_000}
_GAIN_RATES = tuple(map(Decimal, FEDERAL_GAIN_RATES))


@dataclass(frozen=True, slots=True, kw_only=True)
class LongTermHolding:
    """Confirm the legal basis, class and date of one taxable security.

    Average-basis eligibility covers identical shares in the same holding.
    The wash-sale confirmations cover relevant owners and accounts, including
    spouses, controlled companies and IRAs.
    """

    holding_id: str
    method: Literal['single_lot', 'average_basis']
    oldest_acquisition: date
    newest_acquisition: date
    documented_basis: bool
    regular_long_term: bool
    taxable_account: bool
    average_basis_eligible: bool
    average_basis_elected: bool
    no_wash_sale_adjustments: bool
    no_substantially_identical_replacements: bool
    no_substantially_identical_acquisition_rights: bool

    def check(self) -> None:
        """Require explicit confirmations for the January 1, 2027 sale."""
        if not isinstance(self.holding_id, str) or not self.holding_id.strip() or self.documented_basis is not True:
            raise ValueError('Confirm an identified holding with documented adjusted basis.')
        if self.taxable_account is not True or self.regular_long_term is not True:
            raise ValueError('Use a taxable holding eligible for the regular long-term capital gain rates.')
        if (type(self.oldest_acquisition) is not date or type(self.newest_acquisition) is not date
                or not self.oldest_acquisition <= self.newest_acquisition < _LAST_INELIGIBLE_DATE):
            raise ValueError('Confirm that all eligible shares have been held for more than one year.')
        if self.method == 'single_lot':
            if self.oldest_acquisition != self.newest_acquisition or self.average_basis_elected is not False:
                raise ValueError('Use one identified tax lot with one acquisition date.')
        elif (self.method != 'average_basis' or self.average_basis_eligible is not True
              or self.average_basis_elected is not True):
            raise ValueError('Confirm eligibility and a documented legal average-basis election.')
        if self.no_wash_sale_adjustments is not True:
            raise ValueError('Confirm that no wash-sale adjustment applies.')
        if self.no_substantially_identical_replacements is not True:
            raise ValueError('Confirm no substantially identical replacements during the wash-sale window.')
        if self.no_substantially_identical_acquisition_rights is not True:
            raise ValueError('Confirm no rights to acquire substantially identical property during the wash-sale window.')


@dataclass(frozen=True, slots=True, kw_only=True)
class SignedGainOwner:
    """One tax owner's ordinary income and legally classified selling position."""

    age: int
    ordinary_income: Decimal
    holding: LongTermHolding | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SignedGainCase:
    """Known facts behind the entire fixed-year proposal domain.

    The no-other-facts confirmation excludes opening loss carry, all other
    capital transactions, investment or benefit income, adjustments and
    credits, wages, contributions, retirement payouts and premium credits.
    """

    year: int
    filing: Literal['Single', 'MFJ']
    owners: tuple[SignedGainOwner, ...]
    ownership: BrokerageOwnership
    opening_pool: BrokerageAmounts
    retired_full_year_residents: bool
    standard_deduction: bool
    no_blindness_adjustments: bool
    no_other_tax_facts: bool


@dataclass(frozen=True, slots=True)
class MissouriSignedGainQuote:
    """Keep each legal sale and the exact tax amounts it produced together."""

    sales: tuple[BrokerageSale, ...]
    federal_agi_by_owner: tuple[Decimal, ...]
    federal_capital_line: Decimal
    federal_ordinary_tax: Decimal
    federal_gain_tax: Decimal
    federal_method: Literal['ordinary', 'preferential']
    loss_carry: Decimal
    state_agi_by_owner: tuple[Decimal, ...]
    state_federal_tax_deduction: Decimal
    state_taxable_by_owner: tuple[Decimal, ...]
    state_tax_by_owner: tuple[Decimal, ...]

    @property
    def federal_tax(self) -> Decimal:
        """Sum the regular federal components with no implicit rounding."""
        return decimal_sum(self.federal_ordinary_tax, self.federal_gain_tax)

    @property
    def state_tax(self) -> Decimal:
        """Sum the owner chart amounts with no implicit rounding."""
        return decimal_sum(*self.state_tax_by_owner)


def _places(value: Decimal) -> int:
    """Count meaningful places without normalizing through ambient precision."""
    digits = value.as_tuple()
    trailing = len(digits.digits) - len(''.join(map(str, digits.digits)).rstrip('0'))
    return max(0, -int(digits.exponent) - trailing) if value else 0


def _check_basis(account: BrokerageAmounts, proceeds_places: int) -> None:
    """Prove exact partial basis for legal whole cents and fractional offsets."""
    if not account.basis or account.value == account.basis:
        return
    denominator = (Fraction(account.basis) / Fraction(account.value)).denominator
    places = []
    for divisor in (2, 5):
        count = 0
        while denominator % divisor == 0:
            denominator //= divisor
            count += 1
        places.append(count)
    if denominator != 1:
        raise ValueError('Use a terminating adjusted-basis ratio for the signed-gain quote.')
    # Partial basis never exceeds opening basis. The fractional scale is
    # bounded by the exact ratio plus the scale of cents or the earlier
    # owner's fractional exhaustion. Liquidation uses the full basis.
    digits = max(0, account.basis.adjusted() + 1) + proceeds_places + max(places)
    if digits > partial_basis_minimum_precision(account.basis, account.value):
        raise ValueError('The basis precision cannot cover every legal withdrawal for this holding.')


@dataclass(frozen=True, slots=True)
class MissouriSignedGainPolicy:
    """Bind one restricted source to exact federal and Missouri point pricing."""

    case: SignedGainCase
    year_tax: YearTax
    _standard: Decimal = field(init=False, repr=False)
    _ordinary_rates: tuple[Decimal, ...] = field(init=False, repr=False)
    _ordinary_income: Decimal = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Validate the complete opening domain before pricing a proposal."""
        case, year_tax = self.case, self.year_tax
        filing = _missouri_federal_filing(year_tax)
        if type(case.year) is not int or case.year != _SALE_YEAR or year_tax.tax_year != _SALE_YEAR:
            raise ValueError('Use the reviewed 2027 Missouri estimate year.')
        if case.filing != filing or not isinstance(case.owners, tuple) or len(case.owners) != (2 if filing == 'MFJ' else 1):
            raise ValueError('Confirm the number of Missouri owners against the federal filing profile.')
        if (case.retired_full_year_residents is not True or case.standard_deduction is not True
                or case.no_other_tax_facts is not True):
            raise ValueError('Confirm retired full-year residents, the standard deduction and no other tax facts.')
        if case.no_blindness_adjustments is not True:
            raise ValueError('Confirm that no owner has an additional standard deduction for blindness.')
        if (not isinstance(case.ownership, BrokerageOwnership) or len(case.ownership.accounts) != len(case.owners)
                or case.ownership.pool != case.opening_pool):
            raise ValueError('Reconcile Missouri owner balances and basis to the common opening accounts.')
        self._check_owners()
        standard, ordinary_rates = verified_ordinary_schedule(year_tax, filing)
        self._check_federal_policy(filing)
        ordinary_income = decimal_sum(*(owner.ordinary_income for owner in case.owners))
        gains_at_end = tuple(decimal_sum(account.value, account.basis.copy_negate()) for account in case.ownership.accounts)
        upper = decimal_sum(ordinary_income, *(max(_ZERO, gain) for gain in gains_at_end))
        if upper > FEDERAL_AMT_2027[filing][0]:
            raise ValueError('Every candidate must be within the published 2027 AMT exemption envelope.')
        lower = decimal_sum(ordinary_income, max(_LOSS_LIMIT.copy_negate(), min(_ZERO, *gains_at_end)))
        if lower <= standard:
            raise ValueError('Every candidate needs positive taxable ordinary income after the standard deduction.')
        object.__setattr__(self, '_standard', standard)
        object.__setattr__(self, '_ordinary_rates', ordinary_rates)
        object.__setattr__(self, '_ordinary_income', ordinary_income)

    def _check_owners(self) -> None:
        """Check scope, gain sign and an exact shared basis calculation for each owner."""
        owners, ownership = self.case.owners, self.case.ownership
        for position, (owner, account) in enumerate(zip(owners, ownership.accounts, strict=True), 1):
            if (not isinstance(owner, SignedGainOwner) or type(owner.age) is not int or not 0 <= owner.age < 65
                    or not isinstance(owner.ordinary_income, Decimal) or not owner.ordinary_income.is_finite()
                    or owner.ordinary_income < 0):
                raise ValueError('Confirm ordinary income for every active owner under age 65.')
            if account.value:
                if not isinstance(owner.holding, LongTermHolding):
                    raise ValueError('Confirm one taxable holding for each owner with an opening position.')
                owner.holding.check()
            elif owner.holding is not None:
                raise ValueError('An owner with no brokerage value or basis has no selling position.')
            if len(owners) == 2 and account.basis > account.value:
                raise ValueError('The Joint signed-gain scope excludes a loss for either owner.')
            places = 2 if position == ownership.first_owner else max(2, _places(ownership.first_limit))
            _check_basis(account, places)

    def _check_federal_policy(self, filing: str) -> None:
        """Check the federal facts relied on by the AMT and gain calculations."""
        year_tax = self.year_tax
        gains = year_tax._gains
        if (gains.floors != FEDERAL_GAIN_FLOORS_2027[filing] or len(gains.rates) != len(_GAIN_RATES)
                or any(not isfinite(actual) or abs(actual - float(expected)) > 2 * ulp(float(expected))
                       for actual, expected in zip(gains.rates, _GAIN_RATES, strict=True))
                or (year_tax._amt_exemption, year_tax._amt_phaseout) != FEDERAL_AMT_2027[filing]
                or year_tax._niit_threshold != _NIIT_THRESHOLD[filing]
                or year_tax.loss_limit != _LOSS_LIMIT or year_tax.senior_deduction_count != 0):
            raise ValueError('Use the published 2027 gain, loss-limit and AMT rules with no senior deduction.')

    def quote(self, requested: Decimal) -> MissouriSignedGainQuote:
        """Price the exact selected or neighboring candidate without posting any cash."""
        ownership = self.case.ownership
        sales = ownership.propose(requested)
        if _places(requested) > 2 and requested not in (ownership.first_limit, self.case.opening_pool.value):
            raise ValueError('Use a whole cent or the exact owner or pool exhaustion amount.')
        gains = tuple(sale.realized_gain for sale in sales)
        signed_gain = decimal_sum(*gains)
        capital = max(_LOSS_LIMIT.copy_negate(), signed_gain)
        capital_by_owner = (capital,) if len(gains) == 1 else gains
        federal_agi = tuple(decimal_sum(owner.ordinary_income, gain)
                            for owner, gain in zip(self.case.owners, capital_by_owner, strict=True))
        ordinary_taxable = decimal_sum(self._ordinary_income, min(_ZERO, capital), self._standard.copy_negate())
        total_taxable = decimal_sum(ordinary_taxable, max(_ZERO, capital))
        ordinary_chart, gain_chart = self.year_tax._ordinary, self.year_tax._gains
        ordinary_tax = ordinary_chart.decimal_tax(ordinary_taxable, self._ordinary_rates)
        regular = ordinary_chart.decimal_tax(total_taxable, self._ordinary_rates)
        preferred_gain = decimal_sum(gain_chart.decimal_tax(total_taxable, _GAIN_RATES),
                                     gain_chart.decimal_tax(ordinary_taxable, _GAIN_RATES).copy_negate())
        preferred = decimal_sum(ordinary_tax, preferred_gain)
        federal_due = min(regular, preferred)
        agi = tuple(decimal_sum(amount, max(_ZERO, gain).copy_negate())
                    for amount, gain in zip(federal_agi, capital_by_owner, strict=True))
        household = decimal_sum(*agi)
        federal_deduction = _federal_tax_deduction(household, federal_due, len(agi) == 2)
        state_taxable = max(_ZERO, decimal_sum(household, self._standard.copy_negate(), federal_deduction.copy_negate()))
        owner_taxable = _state_taxable_income(agi, state_taxable)
        return MissouriSignedGainQuote(
            sales, federal_agi, capital, ordinary_tax, decimal_sum(federal_due, ordinary_tax.copy_negate()),
            'ordinary' if regular <= preferred else 'preferential', decimal_sum(capital, signed_gain.copy_negate()),
            agi, federal_deduction, owner_taxable,
            tuple(MISSOURI_PLAN_CHART.tax_for_owner(amount) for amount in owner_taxable),
        )
