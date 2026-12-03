"""Reconcile one further ordinary-income Missouri Joint year from the approved 2031 close."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_age65_binding import SHARED_LAYOUT
from missouri_age65_followup import _cash_amount
from missouri_market_path import (
    MissouriMarketCase, MissouriMarketIdentity, MissouriMarketPath, MissouriMarketResult, MissouriMarketYear,
    _Period, _YEARS, _fund_path_year, _market_assumptions_digest, price_missouri_market_path,
)
from missouri_market_source import _workbook_bytes, require_market_source_inputs
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_ordered_inputs import _expenses, _integer, _literal, _tables
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy, MissouriAgedYearPolicy


_YEAR = 2032
_LOOKBACK = 2030
_AGES = (68, 69)
_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True, kw_only=True)
class Medicare2032OwnerCost:
    """Bind a separately supplied nominal year's Medicare and other medical cash to one owner."""

    owner_number: int
    cash_year: int
    coverage_months: int
    evidence_id: str
    premium: Decimal
    irmaa: Decimal
    other_healthcare: Decimal

    def __post_init__(self) -> None:
        """Require reviewed cash amounts and full-year coverage for this narrow case."""
        if (type(self.owner_number) is not int or self.owner_number not in (1, 2)
                or type(self.cash_year) is not int or self.cash_year != _YEAR or type(self.coverage_months) is not int
                or self.coverage_months != 12 or type(self.evidence_id) is not str or not self.evidence_id.strip()):
            raise ValueError('Supply named owner records for twelve months of 2032 Medicare coverage.')
        if not all(_cash_amount(amount) for amount in (self.premium, self.irmaa, self.other_healthcare)):
            raise ValueError('Supply the nominal premium, adjustment and other healthcare as whole-cent amounts.')

    @property
    def cash_cost(self) -> Decimal:
        """Keep the three supplied amounts separate until adding the owner's total bills."""
        return self.premium + self.irmaa + self.other_healthcare


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2032JointFacts:
    """Record the actual continuing profile, dated costs and admitted joint lookback."""

    case_identity: MissouriMarketIdentity
    filing: str
    traditional_owner: int
    year_end_ages: tuple[int, int]
    full_year_missouri_resident: bool
    standard_deduction: bool
    no_new_income_or_required_distributions: bool
    prior_return_year: int
    prior_filing: str
    prior_magi: Decimal
    living_spending: Decimal
    requested_access: Decimal
    medicare: tuple[Medicare2032OwnerCost, Medicare2032OwnerCost]

    def __post_init__(self) -> None:
        """Restrict this continuation to the explicitly confirmed aging of the same Joint household."""
        if (not isinstance(self.case_identity, MissouriMarketIdentity) or self.filing != 'Joint'
                or type(self.traditional_owner) is not int or self.traditional_owner not in (1, 2)
                or type(self.year_end_ages) is not tuple or any(type(age) is not int for age in self.year_end_ages)
                or self.year_end_ages != _AGES or self.full_year_missouri_resident is not True
                or self.standard_deduction is not True or self.no_new_income_or_required_distributions is not True):
            raise ValueError('Confirm the continuing 2032 Missouri Joint retirement facts at ages 68 and 69.')
        if (type(self.prior_return_year) is not int or self.prior_return_year != _LOOKBACK
                or self.prior_filing != 'Joint' or not _cash_amount(self.prior_magi)):
            raise ValueError('Supply whole-cent modeled 2030 Joint MAGI for the ordinary IRMAA lookback.')
        if not all(_cash_amount(value) for value in (self.living_spending, self.requested_access)):
            raise ValueError('Supply whole-cent 2032 living costs and accessible traditional assets.')
        if (type(self.medicare) is not tuple or len(self.medicare) != 2
                or any(not isinstance(owner, Medicare2032OwnerCost) for owner in self.medicare)
                or tuple(owner.owner_number for owner in self.medicare) != (1, 2)):
            raise ValueError('Supply the separately reviewed 2032 medical cash in owner order.')


@dataclass(frozen=True, slots=True)
class Missouri2032JointSettlement:
    """Carry the original dated history, explicit medical facts and the new cash closure."""

    history: MissouriMarketResult
    policy: Missouri2032JointPolicy
    facts: Missouri2032JointFacts
    dated_expenses: Decimal
    annual: MissouriAnnualSettlement

    @property
    def healthcare_by_owner(self) -> tuple[Decimal, ...]:
        """Return each exact current cash amount for a future compiler handoff."""
        return tuple(owner.cash_cost for owner in self.facts.medicare)


def _source_expenses(source: Path, case: MissouriMarketCase, facts: Missouri2032JointFacts) -> Decimal:
    """Authenticate the shared calendar, literal filing and owner before reading a further dated expense."""
    payload = _workbook_bytes(source)
    identity = case.identity
    prepared = _market_assumptions_digest(identity.source_sha256, identity.scenario_number, identity.filing,
                                         case.traditional_owner, case._periods)
    if (identity != facts.case_identity or sha256(payload).hexdigest() != identity.source_sha256
            or prepared != identity.assumptions_sha256 or identity.filing != 'MFJ'
            or tuple(period.policy.year for period in case._periods) != _YEARS):
        raise ValueError('Use the unchanged reviewed Joint source calendar and dated assumptions.')
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        ordered = OrderedInputWorkbook(book, expected_layout=SHARED_LAYOUT)
        editor = ordered.inputs
        choice = _integer(_literal(editor, 'B4', 'Active scenario'), 'Active scenario', 1, 3)
        column = 'DEF'[choice - 1]
        if (choice != identity.scenario_number or _literal(editor, f'{column}136', 'State') != 'MO'
                or _literal(editor, f'{column}137', 'Filing profile') != facts.filing
                or _tables(ordered['Tax_Tables']) != case._tables):
            raise ValueError('Use the same selected Missouri Joint source calendar and federal chart.')
        if (_literal(editor, f'{column}97', 'Traditional owner') != facts.traditional_owner
                or facts.traditional_owner != case.traditional_owner):
            raise ValueError('Confirm the same actual traditional owner as the reviewed Joint source.')
        require_market_source_inputs(book, case)
        retirement = _integer(_literal(editor, f'{column}10', 'Retirement age'), 'Retirement age', 0, 125)
        distribution = _integer(_literal(editor, f'{column}67', 'Distribution age'), 'Distribution age', 1, 125)
        if (retirement > case._periods[-1].year_end_ages[0] or distribution <= max(_AGES)
                or _literal(editor, f'{column}54', 'Survivor age') != 999):
            raise ValueError('The 2032 source requires continuing retirement before mandatory distributions or survivor changes.')
        if _literal(editor, f'{column}46', 'Tax-exempt interest') != 0:
            raise ValueError('The modeled 2030 Joint IRMAA lookback requires no tax-exempt interest.')
        return _expenses(editor, year=_YEAR)


def settle_missouri_2032_joint(
    source: Path, case: MissouriMarketCase, policy: Missouri2032JointPolicy, facts: Missouri2032JointFacts,
) -> Missouri2032JointSettlement:
    """Continue only the reviewed unshocked Joint path using a distinct fiscal and healthcare record."""
    if (not isinstance(case, MissouriMarketCase) or not isinstance(policy, Missouri2032JointPolicy)
            or not isinstance(facts, Missouri2032JointFacts)):
        raise ValueError('Supply the separate reviewed 2032 Joint facts, fiscal policy and original case.')
    expenses = _source_expenses(source, case, facts)
    last_policy = case._periods[-1].policy
    if (not isinstance(last_policy, MissouriAgedYearPolicy) or policy.state_chart != last_policy.state_chart
            or policy.federal_index < last_policy.federal_index):
        raise ValueError('Continue the exact Missouri rate basis and an explicit nondecreasing federal index.')
    zero_path = MissouriMarketPath(case.identity, tuple(MissouriMarketYear(year, _ZERO, _ZERO) for year in _YEARS))
    history = price_missouri_market_path(case, zero_path)
    lookback = next(row.settlement for row in history.years if row.rates.year == _LOOKBACK)
    if (lookback.opening.filing != 'MFJ'
            or Decimal(str(lookback.funding.quote.federal.agi)) != facts.prior_magi):
        raise ValueError('Match the independently settled 2030 Joint MAGI before accepting the dated premium facts.')
    opening = history.years[-1].closing
    if (opening.year != _YEAR or opening.filing != 'MFJ'
            or tuple(owner.age + 1 for owner in opening.owners) != facts.year_end_ages):
        raise ValueError('Carry the exact 2031 Joint owner ages and closing cash into 2032.')
    healthcare = tuple(owner.cash_cost for owner in facts.medicare)
    period = _Period(
        policy, facts.year_end_ages, (_ZERO, _ZERO), _ZERO, facts.living_spending,
        expenses, healthcare, facts.requested_access,
    )
    annual = _fund_path_year(case, opening, period, Decimal(1))
    return Missouri2032JointSettlement(history, policy, facts, expenses, annual)
