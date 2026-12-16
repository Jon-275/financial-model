"""One pure quote of a year's taxes and cash for a total draw.

The arithmetic is the funding search's, moved here with no change to any figure. Selection
scores a draw with ``quote_cash`` and the chosen draw is posted with ``post(quote(...))``.
Both split the draw, price the premium credit and total the cash through the same three
functions, so the posted margin is the scored margin. A quote reads only its arguments.

``funding`` imports this module, so ``post`` imports ``FundingResult`` when it is called.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import TYPE_CHECKING

from .allocation import AllocationFacts, allocation_facts, plain_draws
from .cash_precision import decimal_sum
from .funding_domain import CashQuote, Money
from .missouri_editable_tax import MissouriAtParFacts, MissouriAtParQuote
from .owned_brokerage import BrokerageOwnership, BrokerageSale
from .shared_state_quote import SharedStateQuote
from .tax import TaxInputs, TaxResult, YearTax

if TYPE_CHECKING:
    from .funding import FundingInputs, FundingResult


@dataclass(frozen=True, slots=True)
class QuoteFacts:
    """Everything a quote depends on besides the draw; frozen, so a quote cannot change it.

    ``cash`` holds the caller's inputs with the money fields in the released float convention
    unless brokerage ownership is supplied. ``marketplace`` and ``conversion`` say whether a
    premium credit and a conversion can apply this year.
    """

    tax: YearTax
    income: TaxInputs
    cash: FundingInputs
    allocation: AllocationFacts
    marketplace: bool
    conversion: bool
    ownership: BrokerageOwnership | None
    missouri_quote: MissouriAtParQuote | None


@dataclass(frozen=True, slots=True)
class Quote:
    """The full priced result of one draw: the account split, taxes, credit and cash."""

    draw: Money
    convert: bool
    taxable_draw: float
    traditional_draw: float
    roth_draw: float
    conversion: float
    realized_gain: float
    sales: tuple[BrokerageSale, ...]
    tax: TaxResult
    premium_credit: float
    cash: CashQuote
    state_income: tuple[Money, Money] | None
    exact_tax_due: Decimal | None


_MONEY_FIELDS = ('cash_income', 'required_spending', 'hsa_paid', 'opening_tax_payable')
_Split = tuple[float, float, float, float, float, tuple[BrokerageSale, ...]]


def _owned_scope(
    tax: YearTax, income: TaxInputs, cash: FundingInputs, ownership: BrokerageOwnership,
) -> MissouriAtParQuote | None:
    """Certify that the restricted owner's fiscal inputs stay fixed or tax free."""
    opening = ownership.pool
    if (cash.taxable_available, cash.opening_brokerage_basis) != (float(opening.value), float(opening.basis)):
        raise ValueError('Brokerage owners must reconcile to the opening market value and cost basis.')
    if cash.order != 1 or any((cash.traditional_available, cash.roth_available, cash.opening_traditional,
                               cash.requested_conversion, cash.mandatory, cash.hsa_paid,
                               cash.aca_actual, cash.aca_benchmark)):
        raise ValueError('This owned brokerage check requires brokerage-only funding without premium credits.')
    if any((income.qualified_dividends, income.investment_interest, income.tax_exempt_interest,
            income.social_security, income.hsa_contribution, income.payroll_tax,
            income.sdi, income.opening_ca_loss)):
        raise ValueError('This owned brokerage check requires zero benefits, payroll and brokerage yields.')
    filers = 1 if tax.filing_status == 'Single' else 2
    if tax.filing_status not in ('Single', 'MFJ') or len(ownership.accounts) != filers:
        raise ValueError('Confirm each active owner of the brokerage accounts.')
    if cash.missouri_at_par is not None:
        if not isinstance(cash.missouri_at_par, MissouriAtParFacts):
            raise ValueError('Supply the confirmed Missouri owner facts.')
        if income.opening_federal_loss or any(account.value != account.basis for account in ownership.accounts):
            raise ValueError('The Missouri quote preview requires each brokerage account at cost without loss carry.')
        # Every sale returns basis. Fixed ordinary income therefore prices
        # the same federal and state liability on the entire withdrawal interval.
        return cash.missouri_at_par.quote(tax, income)
    # With no other income and nonnegative basis, sale proceeds bound the
    # largest possible AGI and AMT income on this account over the whole range.
    deductions = min(tax.federal_deduction, tax._amt_exemption, tax._amt_phaseout, tax._niit_threshold)
    if (tax.state.charges_state_tax
            or opening.value > Decimal(str(deductions)) or income.ordinary_income):
        raise ValueError('This owned brokerage check requires a federal-only, tax-free funding range.')
    return None


def quote_facts(tax: YearTax, income: TaxInputs, cash: FundingInputs) -> QuoteFacts:
    """Build a year's quote facts, checking the owned-brokerage scope as the search does today.

    The premium credit has one source, the year's cash facts. A shared state quote is handed
    its own copy of the three Marketplace amounts; a copy that differs is refused here, so
    the credit inside the state tax and the credit in the cash are the same number. Cash
    facts that leave all three amounts at zero are not compared: one released test prices a
    state quote that way.
    """
    if cash.brokerage_ownership is None:
        if cash.missouri_at_par is not None:
            raise ValueError('Confirm actual brokerage ownership for the Missouri calculation.')
        if any(isinstance(getattr(cash, field), Decimal) for field in _MONEY_FIELDS):
            # Pooled, unowned scenarios still use the released float convention.
            cash = replace(cash, cash_income=float(cash.cash_income), required_spending=float(cash.required_spending),
                           hsa_paid=float(cash.hsa_paid), opening_tax_payable=float(cash.opening_tax_payable))
    ownership = cash.brokerage_ownership
    missouri_quote = _owned_scope(tax, income, cash, ownership) if ownership is not None else None
    household = income.household
    amounts = (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl)
    if household is not None and any(amounts) and tuple(household.marketplace) != amounts:
        raise ValueError('The Marketplace amounts in the state quote and in the cash facts must be the same.')
    return QuoteFacts(
        tax, income, cash, allocation_facts(cash),
        cash.aca_actual > 0 and cash.aca_benchmark > 0 and cash.aca_fpl > 0,
        cash.conversion_allowed and cash.requested_conversion > 0 and cash.opening_traditional > 0,
        ownership, missouri_quote)


def _split(facts: QuoteFacts, draw: Money, convert: bool) -> _Split:
    """Split a draw across the accounts and derive the realized gain from the sale it implies."""
    taxable, traditional, roth, conversion = plain_draws(facts.allocation, float(draw), convert)
    if facts.ownership is None:
        return taxable, traditional, roth, conversion, taxable * (1.0 - facts.cash.basis_ratio), ()
    if not isinstance(draw, Decimal):
        raise ValueError('An owned brokerage sale requires an exact decimal request.')
    sales = facts.ownership.propose(draw)
    if facts.missouri_quote is not None and any(sale.realized_gain for sale in sales):
        raise ValueError('An owned brokerage sale at cost cannot realize a gain or loss.')
    return taxable, traditional, roth, conversion, float(decimal_sum(*(sale.realized_gain for sale in sales))), sales


def _credit(facts: QuoteFacts, magi: float) -> float:
    """Price the premium credit from the year's cash facts, the one source."""
    cash = facts.cash
    if not facts.marketplace:
        return 0.0
    return facts.tax.premium_credit(magi, cash.aca_actual, cash.aca_benchmark, cash.aca_fpl)


def _cash(
    facts: QuoteFacts, split: _Split, tax: Money, credit: float, magi: float, agi: float,
) -> CashQuote:
    """Total the exact owned proceeds or the released pooled cash calculation."""
    cash = facts.cash
    taxable, traditional, roth, _, _, sales = split
    if sales:
        receipts, required, hsa_paid, tax_payable = (
            Decimal(str(value)) for value in (
                cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable,
            )
        )
        proceeds = decimal_sum(*(sale.proceeds for sale in sales))
        return CashQuote(decimal_sum(receipts, proceeds, required.copy_negate(), hsa_paid, tax_payable.copy_negate()),
                         Decimal(str(tax)), Decimal(str(credit)), magi, agi)
    income, spending, hsa, payable = cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable
    if (isinstance(income, Decimal) or isinstance(spending, Decimal) or isinstance(hsa, Decimal)
            or isinstance(payable, Decimal)):
        raise TypeError('A pooled quote takes scalar cash amounts.')
    # The trailing "- 0 + 0" is the released arithmetic: it turns a negative zero into zero.
    pre_tax = income + (taxable + traditional + roth) - spending + hsa - payable - 0 + 0
    return CashQuote(pre_tax, tax, credit, magi, agi)


def quote(facts: QuoteFacts, draw: Money, convert: bool) -> Quote:
    """Price one draw in full; depends only on its arguments and leaves ``facts`` unchanged."""
    split = _split(facts, draw, convert)
    taxable, traditional, roth, conversion, realized, sales = split
    state_income: tuple[Money, Money] | None = None
    exact_tax_due: Decimal | None = None
    total_tax: Money
    if facts.missouri_quote is None:
        tax = facts.tax.evaluate(facts.income, traditional, conversion, realized)
        credit = _credit(facts, tax.aca_magi)
        total_tax = tax.total_tax
        if isinstance(facts.tax.state, SharedStateQuote):
            state_income = (tax.california_taxable, tax.state_income_tax)
    else:
        candidate = facts.missouri_quote
        tax, credit = candidate.federal, 0.
        exact_tax_due = total_tax = candidate.total_tax
        state_income = (candidate.state_taxable, candidate.state_due)
    cash = _cash(facts, split, total_tax, credit, tax.aca_magi, tax.agi)
    return Quote(draw, convert, taxable, traditional, roth, conversion, realized, sales, tax, credit, cash,
                 state_income, exact_tax_due)


def quote_cash(facts: QuoteFacts, draw: Money, convert: bool) -> CashQuote:
    """Price one draw's cash margin; equals ``quote(facts, draw, convert).cash`` exactly."""
    split = _split(facts, draw, convert)
    if facts.missouri_quote is not None:
        candidate = facts.missouri_quote
        return _cash(facts, split, candidate.total_tax, 0., candidate.federal.aca_magi, candidate.federal.agi)
    tax, magi, federal_agi = facts.tax.cash_tax_and_income(facts.income, split[1], split[3], split[4])
    return _cash(facts, split, tax, _credit(facts, magi), magi, federal_agi)


def post(winner: Quote, lower: Money, status: str) -> FundingResult:
    """Turn the chosen quote into the year's funding result; every figure is the quote's own."""
    from .funding import FundingResult  # funding imports this module, so the record is fetched here

    return FundingResult(
        winner.draw, lower, winner.taxable_draw, winner.traditional_draw, winner.roth_draw, winner.conversion,
        winner.realized_gain, winner.premium_credit, winner.cash.margin, winner.tax, status, winner.sales,
        winner.state_income, winner.exact_tax_due)
