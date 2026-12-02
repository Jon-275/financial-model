"""Preserve exact Missouri cash and an externally priced whole-cent draw."""

from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import re


FINE_PER_CENT = 1_000_000_000
MAX_COMPONENT_CENTS = 100_000_000_000
_MAX_CENTS = MAX_COMPONENT_CENTS * 10
_DOLLAR_UNIT = Decimal('.00000000001')
_PROOF_YEARS = (2027, 2028, 2029, 2030, 2031)
_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}')
_DIGEST = re.compile(r'[0-9a-f]{64}')


@dataclass(frozen=True, slots=True, order=True)
class CashAmount:
    """Signed floor cents and a nonnegative remainder in $0.00000000001 units."""

    cents: int
    remainder: int

    def __post_init__(self) -> None:
        """Keep both integer components in the portable exact worksheet domain."""
        if (type(self.cents) is not int or not -_MAX_CENTS <= self.cents <= _MAX_CENTS
                or type(self.remainder) is not int or not 0 <= self.remainder < FINE_PER_CENT
                or self.cents == _MAX_CENTS and self.remainder != 0):
            raise ValueError('Use bounded whole cents and a remainder from 0 to 999,999,999.')

    @classmethod
    def from_dollars(cls, amount: Decimal) -> 'CashAmount':
        """Convert an exact authorized quote without rounding an off-grid amount."""
        if (not isinstance(amount, Decimal) or not amount.is_finite()
                or amount.copy_abs() > Decimal(_MAX_CENTS).scaleb(-2)):
            raise ValueError('Use finite Decimal dollars within the exact cash domain.')
        with localcontext() as context:
            context.prec = 40
            exact = amount.quantize(_DOLLAR_UNIT)
            if exact != amount:
                raise ValueError('The cash amount is finer than $0.00000000001.')
            units = int(exact.scaleb(11))
        return cls(*divmod(units, FINE_PER_CENT))

    @property
    def dollars(self) -> Decimal:
        """Return the combined Decimal only for the independent reference."""
        with localcontext() as context:
            context.prec = 40
            return Decimal(self.cents * FINE_PER_CENT + self.remainder).scaleb(-11)

    def __add__(self, other: 'CashAmount') -> 'CashAmount':
        """Add two signed amounts using integer carry."""
        carry, rest = divmod(self.remainder + other.remainder, FINE_PER_CENT)
        return CashAmount(self.cents + other.cents + carry, rest)

    def __sub__(self, other: 'CashAmount') -> 'CashAmount':
        """Subtract two signed amounts using integer borrowing."""
        carry, rest = divmod(self.remainder - other.remainder, FINE_PER_CENT)
        return CashAmount(self.cents - other.cents + carry, rest)


_ZERO = CashAmount(0, 0)
_MAX_COMPONENT = CashAmount(MAX_COMPONENT_CENTS, 0)


def _case_amount(value: object) -> bool:
    """Admit a named nonnegative cash input within the bounded proof width."""
    return isinstance(value, CashAmount) and _ZERO <= value <= _MAX_COMPONENT


@dataclass(frozen=True, slots=True, kw_only=True)
class ExactCashCase:
    """Bind the prepared cash, date and owner facts behind each authorized candidate."""

    year: int
    policy_id: str
    tax_facts_sha256: str
    filing: str
    owner_number: int
    opening_cash: CashAmount
    ordinary_cash: CashAmount
    traditional_open_cents: int
    traditional_access_cents: int
    prior_tax: CashAmount
    prior_bills: CashAmount
    current_bills: CashAmount

    def __post_init__(self) -> None:
        """Keep the amount proof inside the original dated case boundary."""
        if (type(self.year) is not int or self.year not in _PROOF_YEARS or not isinstance(self.policy_id, str)
                or not _ID.fullmatch(self.policy_id) or not isinstance(self.tax_facts_sha256, str)
                or not _DIGEST.fullmatch(self.tax_facts_sha256) or self.filing not in ('Single', 'Joint')
                or type(self.owner_number) is not int or self.owner_number not in ((1,) if self.filing == 'Single' else (1, 2))):
            raise ValueError('Supply the dated proof policy, complete tax fact identity and actual account owner.')
        accessible, balance = self.traditional_access_cents, self.traditional_open_cents
        if type(accessible) is not int or type(balance) is not int or not 0 <= accessible <= balance <= MAX_COMPONENT_CENTS:
            raise ValueError('Supply whole-cent accessible cash within the opening traditional balance.')
        amounts = (self.opening_cash, self.ordinary_cash, self.prior_tax, self.prior_bills, self.current_bills)
        if not all(_case_amount(amount) for amount in amounts):
            raise ValueError('Supply bounded nonnegative cash and obligation amounts.')

    @property
    def sha256(self) -> str:
        """Identify all the opening amounts, date, owner and policy without float conversion."""
        body = json.dumps(asdict(self), sort_keys=True, separators=(',', ':')).encode()
        return sha256(body).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class ExactTaxQuote:
    """Carry authorized federal, state and payroll amounts for one exact proposal."""

    year: int
    policy_id: str
    case_sha256: str
    draw_cents: int
    evidence_id: str
    federal: CashAmount
    state: CashAmount
    payroll: CashAmount

    def __post_init__(self) -> None:
        """Require a typed quote with its external evidence name and opening case."""
        if (type(self.year) is not int or self.year not in _PROOF_YEARS
                or not isinstance(self.policy_id, str) or not _ID.fullmatch(self.policy_id)
                or not isinstance(self.evidence_id, str) or not _ID.fullmatch(self.evidence_id)
                or not isinstance(self.case_sha256, str) or not _DIGEST.fullmatch(self.case_sha256)
                or type(self.draw_cents) is not int or not 0 <= self.draw_cents <= MAX_COMPONENT_CENTS):
            raise ValueError('Supply the exact dated quote identity and proposed whole-cent draw.')
        if not all(_case_amount(amount) for amount in (self.federal, self.state, self.payroll)):
            raise ValueError('Supply bounded, nonnegative federal, state and payroll quote components.')


@dataclass(frozen=True, slots=True)
class ExactCashSettlement:
    """Carry separate payments in prior tax, current tax, prior bills and current bills order."""

    available: CashAmount
    current_tax: CashAmount
    paid: tuple[CashAmount, ...]
    unpaid: tuple[CashAmount, ...]
    closing_cash: CashAmount
    closing_ira_cents: int

    @property
    def funded(self) -> bool:
        """Check exact payment of every obligation, including one remaining fine unit."""
        return all(amount == _ZERO for amount in self.unpaid)

    @property
    def closing_tax_payable(self) -> CashAmount:
        """Carry prior unpaid and current unpaid tax as a distinct amount."""
        return self.unpaid[0] + self.unpaid[1]

    @property
    def closing_bills_payable(self) -> CashAmount:
        """Carry prior unpaid and current unpaid bills as a distinct amount."""
        return self.unpaid[2] + self.unpaid[3]


def settle_quoted_draw(case: ExactCashCase, draw_cents: int, quote: ExactTaxQuote) -> ExactCashSettlement:
    """Settle one authorized proposal at its tax amounts without assuming another candidate's liability."""
    if (not isinstance(case, ExactCashCase) or not isinstance(quote, ExactTaxQuote) or type(draw_cents) is not int
            or not 0 <= draw_cents <= case.traditional_access_cents
            or (quote.year, quote.policy_id, quote.case_sha256, quote.draw_cents)
            != (case.year, case.policy_id, case.sha256, draw_cents)):
        raise ValueError('Use the exact authorized quote, date, case and accessible owner draw.')
    available = case.opening_cash + case.ordinary_cash + CashAmount(draw_cents, 0)
    current_tax = quote.federal + quote.state + quote.payroll
    cash, paid, unpaid = available, [], []
    for due in (case.prior_tax, current_tax, case.prior_bills, case.current_bills):
        payment = min(cash, due)
        paid.append(payment)
        unpaid.append(due - payment)
        cash -= payment
    return ExactCashSettlement(available, current_tax, tuple(paid), tuple(unpaid), cash,
                               case.traditional_open_cents - draw_cents)
