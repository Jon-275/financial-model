"""Carry a verified retained Missouri Joint IRA through the 2033 cash year."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_2032_joint import Missouri2032JointFacts, Missouri2032JointSettlement, settle_missouri_2032_joint
from missouri_age65_binding import SHARED_LAYOUT
from missouri_age65_followup import _cash_amount
from missouri_market_path import MissouriMarketCase, MissouriMarketClose, MissouriMarketYear, _Period, _close_market_year, _fund_path_year
from missouri_market_source import _workbook_bytes
from missouri_retirement_medical import MissouriRetirementMedical, require_zero_irmaa, require_zero_irmaa_source
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_ordered_inputs import _expenses, _literal
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy, Missouri2033JointPolicy


_YEAR = 2033
_AGES = (69, 70)
_ZERO = Decimal(0)
_RMD_AGE = 75


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2033JointFacts:
    """Confirm the same two retired residents and the single owned, taxable IRA."""

    year_end_ages: tuple[int, int]
    traditional_owner: int
    ira_owner_birth_year: int
    regular_owned_ira: bool
    full_year_missouri_resident: bool
    standard_deduction: bool
    no_other_income_or_transfers: bool
    prior_return_year: int
    prior_filing: str
    prior_magi: Decimal
    living_spending: Decimal
    requested_access: Decimal
    medicare: tuple[MissouriRetirementMedical, MissouriRetirementMedical]

    def __post_init__(self) -> None:
        """Check actual ages, birth cohort and the separate nominal medical cash."""
        if (type(self.year_end_ages) is not tuple or self.year_end_ages != _AGES
                or any(type(age) is not int for age in self.year_end_ages)):
            raise ValueError('Confirm the 2033 Missouri Joint owner ages of 69 and 70.')
        if (type(self.traditional_owner) is not int or self.traditional_owner not in (1, 2)
                or type(self.ira_owner_birth_year) is not int
                or self.ira_owner_birth_year != _YEAR - self.year_end_ages[self.traditional_owner - 1]):
            raise ValueError('Match the traditional account owner and their actual birth year.')
        if self.regular_owned_ira is not True:
            raise ValueError('Confirm the traditional account is an owned IRA outside the inherited rules.')
        if (self.full_year_missouri_resident is not True or self.standard_deduction is not True
                or self.no_other_income_or_transfers is not True):
            raise ValueError('Confirm full-year Missouri residence, standard deduction and no other income or transfers.')
        if type(self.prior_return_year) is not int or self.prior_return_year != 2031 or self.prior_filing != 'Joint':
            raise ValueError('The 2033 Medicare forecast requires the actual 2031 Joint return.')
        if not all(_cash_amount(amount) for amount in (self.prior_magi, self.living_spending, self.requested_access)):
            raise ValueError('Use whole-cent 2031 MAGI, 2033 living costs and penalty-free traditional access.')
        if (type(self.medicare) is not tuple or len(self.medicare) != 2
                or any(not isinstance(owner, MissouriRetirementMedical) for owner in self.medicare)
                or tuple((owner.owner_number, owner.year) for owner in self.medicare) != ((1, _YEAR), (2, _YEAR))):
            raise ValueError('Supply dated full-year 2033 Medicare costs in actual owner order.')


@dataclass(frozen=True, slots=True)
class Missouri2033JointSettlement:
    """Expose the exact carried inputs, dated tax and actual year-end balances."""

    prefix: Missouri2032JointSettlement
    policy: Missouri2033JointPolicy
    facts: Missouri2033JointFacts
    dated_expenses: Decimal
    closing: MissouriMarketClose

    @property
    def annual(self) -> MissouriAnnualSettlement:
        """Expose the independently priced selected withdrawal and payments."""
        return self.closing.settlement

    @property
    def required_distribution_age(self) -> int:
        """Record the start age for this verified birth cohort and account."""
        return _RMD_AGE

    @property
    def required_distribution_year(self) -> int:
        """Record the first required distribution year even before it is due."""
        return self.facts.ira_owner_birth_year + _RMD_AGE

    @property
    def mandatory_draw(self) -> Decimal:
        """The verified 2033 year precedes this owner's required distribution year."""
        return _ZERO


def _source_expense(source: Path, case: MissouriMarketCase) -> Decimal:
    """Bind the existing source's RMD age, Medicare bands and dated expenses."""
    payload = _workbook_bytes(source)
    if sha256(payload).hexdigest() != case.identity.source_sha256:
        raise ValueError('Use the unchanged reviewed Missouri source for the 2033 policy and expenses.')
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        editor = OrderedInputWorkbook(book, expected_layout=SHARED_LAYOUT).inputs
        column = 'DEF'[case.identity.scenario_number - 1]
        age = _literal(editor, f'{column}67', 'Required distribution age')
        if type(age) not in (int, float) or age != _RMD_AGE:
            raise ValueError('The 2033 Missouri source must use the owned IRA age-75 required distribution rule.')
        require_zero_irmaa_source(book['Tax_Tables'])
        return _expenses(editor, year=_YEAR)


def settle_missouri_2033_joint(
    source: Path, case: MissouriMarketCase, policy32: Missouri2032JointPolicy, facts32: Missouri2032JointFacts,
    policy33: Missouri2033JointPolicy, facts33: Missouri2033JointFacts,
) -> Missouri2033JointSettlement:
    """Price the unshocked 2033 cash year from the exact prior Joint ledger."""
    prefix = settle_missouri_2032_joint(source, case, policy32, facts32)
    if (not isinstance(policy33, Missouri2033JointPolicy) or policy33.state_chart != prefix.policy.state_chart
            or policy33.federal_index < prefix.policy.federal_index):
        raise ValueError('Supply the dated 2033 fiscal policy with the same state chart and a nondecreasing federal index.')
    if not isinstance(facts33, Missouri2033JointFacts) or facts33.traditional_owner != case.traditional_owner:
        raise ValueError('Use the same actual traditional owner and explicit Missouri 2033 facts.')
    opening = prefix.annual.next_opening
    if (opening.year != _YEAR or opening.filing != 'MFJ'
            or tuple(owner.age + 1 for owner in opening.owners) != facts33.year_end_ages):
        raise ValueError('Carry the exact 2032 owner ages and Joint profile into 2033.')
    if opening.owners[case.traditional_owner - 1].balance <= 0:
        raise ValueError('Use a positive 2032 closing traditional IRA for the nondepleted 2033 branch.')
    if _YEAR >= facts33.ira_owner_birth_year + _RMD_AGE:
        raise ValueError('A mandatory distribution needs a separate dated Missouri funding policy.')
    expense = _source_expense(source, case)
    lookback = prefix.history.years[-1].settlement.funding.quote.federal.agi
    if facts33.prior_magi != Decimal(str(lookback)):
        raise ValueError('Match the independently verified 2031 Joint MAGI before accepting 2033 medical cash.')
    require_zero_irmaa(prefix.facts.prior_magi, Fraction(1), Fraction(0), prefix.facts.medicare)
    require_zero_irmaa(facts33.prior_magi, Fraction(1), Fraction(0), facts33.medicare)
    medical = tuple(owner.cash_cost.dollars for owner in facts33.medicare)
    period = _Period(policy33, facts33.year_end_ages, (_ZERO, _ZERO), _ZERO, facts33.living_spending,
                     expense, medical, facts33.requested_access)
    price = Decimal(1)
    annual = _fund_path_year(case, opening, period, price)
    rates = MissouriMarketYear(_YEAR, _ZERO, _ZERO)
    result = _close_market_year(annual, rates, price, case.traditional_owner)
    return Missouri2033JointSettlement(prefix, policy33, facts33, expense, result)
