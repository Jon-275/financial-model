"""Owner-level funding allocation for the bounded California MFS case.

Gross cash wages, community taxable W-2 wages and actual covered payroll wages
start from the same gross amount in this case. The caller prices two separate
returns and provides their obligations before withholding or estimated payments.
See docs/development/filing-policy-evidence.md for the source-backed scope.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from state_policy import StatePolicy, resolve_state_policy


ZERO = Decimal(0)
HALF = Decimal('0.5')
LOSS_LIMIT = Decimal(1500)
MAX_AMOUNT = Decimal('1000000000')


class UnsupportedMfsCase(ValueError):
    """Describe a named boundary or a mismatched return in the funding trial."""

    def __init__(self, reason: str, message: str) -> None:
        """Preserve the machine-readable reason and the user-readable boundary."""
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class JurisdictionAmounts:
    """Keep federal and California amounts separate."""

    federal: Decimal
    california: Decimal


@dataclass(frozen=True, slots=True)
class MfsHousehold:
    """Record the explicit facts required by the two-return policy."""

    tax_year: int
    jurisdiction: str
    state_policy_version: str
    full_year_residents_and_ca_domicile: bool
    married_and_cohabiting_full_year: bool
    unsupported_items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FilingOwner:
    """Identify a taxpayer, actual covered W-2 wages and verified owned losses."""

    taxpayer_id: str
    age: int
    federal_status: str
    california_status: str
    deductions: str
    wages_classification: str
    actual_covered_wages: Decimal
    opening_losses: JurisdictionAmounts
    verified_loss_owner: bool


@dataclass(frozen=True, slots=True)
class BrokeragePool:
    """Identify a proportional-basis account as community or separately owned."""

    pool_id: str
    classification: str
    owner_id: str | None
    value: Decimal
    adjusted_basis: JurisdictionAmounts
    long_term_only: bool


@dataclass(frozen=True, slots=True)
class ReturnAllocation:
    """Provide tax inputs whose identity and jurisdiction survive a trial draw."""

    taxpayer_id: str
    age: int
    tax_year: int
    state_policy: StatePolicy
    pool_id: str
    actual_covered_wages: Decimal
    income_tax_wages: Decimal
    brokerage_proceeds: Decimal
    basis_released: JurisdictionAmounts
    realized_gain: JurisdictionAmounts
    opening_losses: JurisdictionAmounts


@dataclass(frozen=True, slots=True)
class ReturnObligation:
    """Quote one owner's income taxes, employee payroll and owned closing losses."""

    allocation: ReturnAllocation
    federal_income_tax: Decimal
    california_income_tax: Decimal
    employee_payroll: Decimal
    closing_losses: JurisdictionAmounts

    @property
    def taxpayer_id(self) -> str:
        """Identify the owner of the priced allocation."""
        return self.allocation.taxpayer_id

    @property
    def total(self) -> Decimal:
        """Combine the three liabilities before subtracting payments."""
        return self.federal_income_tax + self.california_income_tax + self.employee_payroll


@dataclass(frozen=True, slots=True)
class MfsCashTrial:
    """Hold both independently priced returns and one immutable cash result."""

    obligations: tuple[ReturnObligation, ReturnObligation]
    pool_id: str
    gross_wages: Decimal
    brokerage_draw: Decimal
    spending: Decimal
    closing_value: Decimal
    closing_basis: JurisdictionAmounts

    @property
    def allocations(self) -> tuple[ReturnAllocation, ReturnAllocation]:
        """Return the exact allocation priced on each return."""
        first, second = self.obligations
        return first.allocation, second.allocation

    @property
    def tax_and_payroll(self) -> Decimal:
        """Sum each owner's liabilities once."""
        first, second = self.obligations
        return first.total + second.total

    @property
    def cash_margin(self) -> Decimal:
        """Reconcile gross actual wages and brokerage proceeds once as household cash."""
        return self.gross_wages + self.brokerage_draw - self.spending - self.tax_and_payroll

    @property
    def cash_covered(self) -> bool:
        """Decide whether the trial pays the spending and tax obligations."""
        return self.cash_margin >= ZERO


def _require_amount(label: str, amount: Decimal) -> None:
    """Reject unsupported monetary facts outside the bounded projection range."""
    if not isinstance(amount, Decimal) or not amount.is_finite() or not ZERO <= amount <= MAX_AMOUNT:
        raise UnsupportedMfsCase('amount', f'{label} must be a finite Decimal from $0 through $1 billion.')


def _valid_identifier(value: str) -> bool:
    """Require an assigned identifier without surrounding whitespace."""
    return isinstance(value, str) and bool(value) and value == value.strip()


def _state_policy(household: MfsHousehold) -> StatePolicy:
    """Resolve the supported California scope before any pricing."""
    if type(household.tax_year) is not int or household.tax_year != 2026:
        raise UnsupportedMfsCase('tax_year', 'The separate-return funding trial supports only tax year 2026.')
    try:
        policy = resolve_state_policy(household.jurisdiction, household.state_policy_version)
    except ValueError as error:
        raise UnsupportedMfsCase('state_policy', str(error)) from None
    if household.full_year_residents_and_ca_domicile is not True:
        raise UnsupportedMfsCase('residency', 'Both spouses must be full-year US and California tax residents '
                                 'and California domiciliaries.')
    if household.married_and_cohabiting_full_year is not True:
        raise UnsupportedMfsCase('marriage', 'Both spouses must be legally married and live together all year.')
    if household.unsupported_items != ():
        raise UnsupportedMfsCase('tax_items', 'This trial requires only the supported wages and brokerage items.')
    return policy


def _validate_owners(owners: tuple[FilingOwner, FilingOwner]) -> None:
    """Require two different taxpayers, separate elections and explicit ownership."""
    if len(owners) != 2 or any(not _valid_identifier(owner.taxpayer_id) for owner in owners):
        raise UnsupportedMfsCase('taxpayer_id', 'Provide two identified taxpayers.')
    if owners[0].taxpayer_id == owners[1].taxpayer_id:
        raise UnsupportedMfsCase('taxpayer_id', 'Each separate return must have its own taxpayer.')
    for owner in owners:
        if (owner.federal_status, owner.california_status) != ('MFS', 'MFS'):
            raise UnsupportedMfsCase('filing_election', 'Both taxpayers must elect MFS in both jurisdictions.')
        if type(owner.age) is not int or not 25 <= owner.age <= 64:
            raise UnsupportedMfsCase('age', 'This case requires both taxpayers to be age 25 through 64.')
        if owner.deductions != 'standard':
            raise UnsupportedMfsCase(
                'deductions', 'Both taxpayers must qualify for and take the standard deduction.'
            )
        if owner.wages_classification != 'community':
            raise UnsupportedMfsCase('wage_classification', 'This case requires expressly classified community W-2 wages.')
        if owner.verified_loss_owner is not True:
            raise UnsupportedMfsCase('loss_ownership', 'Verify and assign both opening losses to their taxpayer.')
        _require_amount('Actual covered wages', owner.actual_covered_wages)
        _require_amount('Opening federal capital loss', owner.opening_losses.federal)
        _require_amount('Opening California capital loss', owner.opening_losses.california)


def _validate_sale(pool: BrokeragePool, owners: tuple[FilingOwner, FilingOwner], draw: Decimal) -> None:
    """Require an identified account, known gain treatment and an available draw."""
    if not _valid_identifier(pool.pool_id):
        raise UnsupportedMfsCase('pool_id', 'Provide an identified brokerage pool.')
    if pool.classification not in ('community', 'separate'):
        raise UnsupportedMfsCase('brokerage_classification', 'Classify the brokerage pool as community or separate.')
    if pool.classification == 'community':
        if pool.owner_id is not None:
            raise UnsupportedMfsCase('brokerage_owner', 'A community pool cannot name a separate owner.')
    elif pool.owner_id not in (owners[0].taxpayer_id, owners[1].taxpayer_id):
        raise UnsupportedMfsCase('brokerage_owner', 'A separate pool must name one of the two taxpayers.')
    if pool.long_term_only is not True:
        raise UnsupportedMfsCase('holding_period', 'This case requires a long-term proportional-basis pool.')
    _require_amount('Brokerage market value', pool.value)
    _require_amount('Opening federal adjusted basis', pool.adjusted_basis.federal)
    _require_amount('Opening California adjusted basis', pool.adjusted_basis.california)
    _require_amount('Brokerage draw', draw)
    if draw > pool.value:
        raise UnsupportedMfsCase('draw_amount', 'The brokerage draw exceeds the available balance.')
    if max(pool.adjusted_basis.federal, pool.adjusted_basis.california) > pool.value:
        raise UnsupportedMfsCase('brokerage_basis', 'An embedded loss is outside the supported brokerage case.')


def _price_owner(allocation: ReturnAllocation, price_return: Callable[[ReturnAllocation], ReturnObligation]
                 ) -> ReturnObligation:
    """Keep the priced debts and carryovers with the owner of the return."""
    result = price_return(allocation)
    if not isinstance(result, ReturnObligation) or not isinstance(result.allocation, ReturnAllocation):
        raise UnsupportedMfsCase('return_obligation', 'Return pricing must supply an identified obligation.')
    if result.taxpayer_id != allocation.taxpayer_id:
        raise UnsupportedMfsCase('return_owner', 'The priced return belongs to a different taxpayer.')
    if result.allocation != allocation:
        raise UnsupportedMfsCase('return_allocation', 'The priced return must match the selected trial allocation.')
    _require_amount('Federal income tax', result.federal_income_tax)
    _require_amount('California income tax', result.california_income_tax)
    _require_amount('Employee payroll obligations', result.employee_payroll)
    for jurisdiction, opening, gain, closing in (
        ('Federal', allocation.opening_losses.federal, allocation.realized_gain.federal, result.closing_losses.federal),
        ('California', allocation.opening_losses.california, allocation.realized_gain.california,
         result.closing_losses.california),
    ):
        _require_amount(f'{jurisdiction} closing capital loss', closing)
        residual_loss = max(ZERO, opening - gain)
        if not max(ZERO, residual_loss - LOSS_LIMIT) <= closing <= residual_loss:
            raise UnsupportedMfsCase('closing_loss', f'{jurisdiction} closing loss does not reconcile to this return.')
    return result


def evaluate_mfs_trial(
    household: MfsHousehold, owners: tuple[FilingOwner, FilingOwner], pool: BrokeragePool, draw: Decimal,
    spending: Decimal, price_return: Callable[[ReturnAllocation], ReturnObligation],
) -> MfsCashTrial:
    """Allocate and independently price both returns for one gross-cash funding trial.

    The caller supplies the bounded per-return tax calculation, including payroll
    on the actual covered wages. This function never changes the opening ledgers.
    """
    policy = _state_policy(household)
    _validate_owners(owners)
    _validate_sale(pool, owners, draw)
    _require_amount('Household spending', spending)

    first, second = owners
    gross_wages = first.actual_covered_wages + second.actual_covered_wages
    fraction_sold = draw / pool.value if pool.value else ZERO
    federal_release = min(draw, pool.adjusted_basis.federal * fraction_sold)
    california_release = min(draw, pool.adjusted_basis.california * fraction_sold)

    def allocate(owner: FilingOwner) -> ReturnAllocation:
        """Apply each source's tax ownership while retaining actual payroll wages."""
        if pool.classification == 'community':
            proceeds = draw * HALF
            basis = JurisdictionAmounts(federal_release * HALF, california_release * HALF)
        elif owner.taxpayer_id == pool.owner_id:
            proceeds = draw
            basis = JurisdictionAmounts(federal_release, california_release)
        else:
            proceeds = ZERO
            basis = JurisdictionAmounts(ZERO, ZERO)
        return ReturnAllocation(
            owner.taxpayer_id, owner.age, household.tax_year, policy, pool.pool_id, owner.actual_covered_wages,
            gross_wages * HALF, proceeds, basis,
            JurisdictionAmounts(proceeds - basis.federal, proceeds - basis.california), owner.opening_losses,
        )

    allocations = allocate(first), allocate(second)
    obligations = _price_owner(allocations[0], price_return), _price_owner(allocations[1], price_return)
    return MfsCashTrial(
        obligations, pool.pool_id, gross_wages, draw, spending, pool.value - draw,
        JurisdictionAmounts(
            pool.adjusted_basis.federal - federal_release,
            pool.adjusted_basis.california - california_release,
        ),
    )
