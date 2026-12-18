"""Annual draw choice shared by deterministic and risk-path projections.

``solve_funding`` builds the year's quote facts, runs the interval walk
(``funding_direct.walk``) for the conversion pass and, when that pays nothing and the year
is not a conversion comparison, for the pass without a conversion, then posts the chosen
request's full quote. The walk never bisects and never searches cents.

TRANSITIONAL until unit K-5: ``annual.reconcile`` also runs a plan under the workbook's own
request rule, a search to the cent, to hold the workbook's saved rows. That search is not here:
it is ``workbook_cent_requests``, which only ``annual.reconcile`` may call, and no result this
module returns comes from it."""

from dataclasses import dataclass, field, replace
from decimal import Decimal
from math import isfinite

from .allocation import exhaustion
from .funding_direct import Counters, Legal, Selection, next_legal_request, pays, walk
from .funding_domain import Money
from .missouri_editable_tax import MissouriAtParFacts
from .owned_brokerage import BrokerageOwnership, BrokerageSale
from .quote import QuoteFacts, post, quote, quote_cash, quote_facts
from .tax import TaxInputs, TaxResult, YearTax


@dataclass(frozen=True, slots=True)
class FundingInputs:
    """Annual cash need, account access, and the selected withdrawal policy."""

    cash_income: Money
    required_spending: Money
    hsa_paid: Money
    opening_tax_payable: Money
    taxable_available: float
    traditional_available: float
    roth_available: float
    mandatory: float
    headroom: float
    opening_traditional: float
    basis_ratio: float
    requested_conversion: float
    order: int
    conversion_allowed: bool
    aca_actual: float = 0.0
    aca_benchmark: float = 0.0
    aca_fpl: float = 0.0
    opening_brokerage_basis: float | None = None
    brokerage_ownership: BrokerageOwnership | None = None
    missouri_at_par: MissouriAtParFacts | None = None
    roth_access: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class FundingResult:
    """The chosen draw of a year as its quote priced it.

    ``interest`` and ``dividends`` are the brokerage income the quote taxed for this draw, and
    ``brokerage_basis_sold`` the basis that left a pooled account with the sale (``None`` for
    owned accounts). The annual ledger books these numbers and computes none of its own.
    ``walk`` holds each pass's counters (``funding_direct.Counters``); it is neither compared
    nor shown, so it moves no figure.
    """

    requested_draw: Money
    lower_draw: Money
    taxable_draw: float
    traditional_draw: float
    roth_draw: float
    conversion: float
    realized_gain: float
    premium_credit: float
    margin: Money
    tax: TaxResult
    status: str
    brokerage_sales: tuple[BrokerageSale, ...] = ()
    state_income: tuple[Money, Money] | None = None
    exact_tax_due: Decimal | None = None
    interest: float = 0.0
    dividends: float = 0.0
    brokerage_basis_sold: float | None = None
    walk: tuple[Counters, ...] = field(default=(), compare=False, repr=False)

    @property
    def total_tax(self) -> Money:
        """Include a separately quoted state liability in the amount actually due."""
        return self.tax.total_tax if self.exact_tax_due is None else self.exact_tax_due


def _check_inputs(facts: QuoteFacts) -> None:
    """Refuse cash and tax facts that are not finite, a negative amount that cannot be, or an unknown order."""
    cash, income = facts.cash, facts.income
    nonnegative = (
        cash.taxable_available, cash.traditional_available, cash.roth_available, cash.mandatory,
        cash.headroom, cash.opening_traditional, cash.basis_ratio, cash.requested_conversion,
        cash.aca_actual, cash.aca_benchmark, cash.aca_fpl, income.social_security, income.qualified_dividends,
        income.opening_federal_loss, income.opening_ca_loss,
    )
    finite = (
        facts.allocation.capacity, cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable,
        income.ordinary_income, income.investment_interest, income.tax_exempt_interest, income.hsa_contribution,
        income.payroll_tax, income.sdi,
    )
    if (any(not isfinite(value) or value < 0 for value in nonnegative)
            or any(not isfinite(value) for value in finite) or cash.mandatory > cash.traditional_available
            or cash.order not in (1, 2)):
        raise ValueError('Funding requires finite cash and valid account and tax facts.')


def _posted(draw: Money, facts: QuoteFacts) -> Money:
    """Post the zero-discretionary request ``M`` as the draw 0, the form v1.7 and stage S3 post it in.

    Every draw from 0 to ``M`` is the same transaction (``plain_draws``), so this changes no
    figure but the request shown.
    """
    if facts.ownership is None and draw == facts.allocation.mandatory:
        return 0.0
    return draw


def _settle(facts: QuoteFacts, selected: Selection) -> FundingResult:
    """Post the full quote of the selected request with its verified cash status (I7).

    The posted cash must equal the plain quote that selected it, field by field; the request
    must be legal; and the status must be the paying rule applied to the posted margin.
    """
    convert = selected.convert
    winner = quote(facts, selected.draw, convert)
    scored = quote_cash(facts, selected.draw, convert)
    funded = bool(pays(winner.cash.margin))
    if winner.cash != scored or funded != selected.funded:
        raise ValueError('The settlement does not match the funding walk.')
    if facts.ownership is None:
        legal = _legal(facts, selected.points)
        if next_legal_request(float(selected.draw), legal) != selected.draw:
            raise ValueError(f'The selected request {selected.draw!r} is not a legal request.')
    if funded and winner.cash.margin < 0:
        selected.counters.paid_inside_the_allowance += 1
    lower = _posted(selected.lower, facts)
    draw = _posted(selected.draw, facts)
    if draw != selected.draw:
        winner = quote(facts, draw, convert)
    return post(winner, lower, 'Funded' if funded else 'Unfunded')


def _legal(facts: QuoteFacts, listed: tuple[float, ...]) -> Legal:
    """Return the legal set of a pass for the settlement's check.

    Every exhaustion point of the year must be among the pass's listed requests; the rest
    of them are the cents either side of the jumps the pass met.
    """
    legal = Legal(facts.allocation.mandatory, facts.allocation.capacity)
    for point in exhaustion(facts.allocation, facts.cash.roth_access):
        legal.add(point.draw)
    if not set(legal.points) <= set(listed):
        raise ValueError('The funding walk did not list every exhaustion point of the year.')
    for point in listed:
        legal.add(point)
    return legal


def solve_funding_counted(
    year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs, *, exact: bool = False
) -> tuple[FundingResult, tuple[Selection, ...]]:
    """Choose a year's request with the interval walk and return it with each pass the walk ran.

    The conversion pass runs first when a conversion can apply. The pass without a conversion
    runs only when that pays nothing, a conversion was asked, and the year is not a
    conversion comparison (``exact``). A pass that needs review ends the year: no retry.
    """
    facts = quote_facts(year_tax, tax_inputs, funding_inputs)
    _check_inputs(facts)
    access = funding_inputs.roth_access
    convert = facts.conversion
    passes = (walk(facts, convert, access),)
    if not passes[0].funded and convert and not exact:
        passes += (walk(facts, False, access),)
    return replace(_settle(facts, passes[-1]), walk=tuple(selected.counters for selected in passes)), passes


def solve_funding(
    year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs, *, exact: bool = False
) -> FundingResult:
    """Choose the first paying legal request, or the earliest best failed one, and post its quote.

    A regular projection skips a conversion when its cash need is infeasible.
    Conversion comparisons pass ``exact=True`` to retain the requested policy.
    """
    return solve_funding_counted(year_tax, tax_inputs, funding_inputs, exact=exact)[0]
