"""One pure quote of a year's taxes and cash for a total draw.

The arithmetic is the funding search's, moved here with no change to any figure. Selection
scores a draw with ``quote_cash`` and the chosen draw is posted with ``post(quote(...))``.
Both split the draw, price the premium credit and total the cash through the same three
functions, so the posted margin is the scored margin. A quote reads only its arguments.

``funding`` imports this module, so ``post`` imports ``FundingResult`` when it is called.

The pooled brokerage account in one year (``pooled_sale``)
    State: opening value V and cost basis K, with K = 0 when V = 0. A candidate draw sells B
    from the account at the start of the year. The year's facts give the income of a year
    with no sale: interest I0 = V x interest yield and dividends D0 = V x dividend yield.

        sale        B  = the sale asked, 0 <= B <= V   any other sale is refused: the draw split
                                                   never asks for more than V (``plain_draws``)
        retained    R  = max(0, V - B)
        share       s  = R / V                     exactly 1 with no sale, exactly 0 when all is sold
        basis sold     = K when R = 0, else min(K, B x (K / V))
        gain        G  = B x (1 - K / V)           negative is a loss
        interest       = I0 x s                    taxed this year, reinvested, never cash
        dividends      = D0 x s
        Kansas U.S. obligation interest = its sale-zero amount x s

    The quote of a draw taxes exactly this interest, these dividends and this gain. ``Quote``
    carries them with the basis sold, ``post`` copies them to the funding result, and the
    annual ledger books those same numbers: it computes no income of its own. So the tax a
    draw was scored with is the tax of the income the year then records, to the last bit.

    Identities, each held by a test:
    - quote equals post: ``quote_cash`` and ``quote`` price one income for one draw, and
      the settlement books it;
    - no sale: s = 1, so the income, the tax inputs and every figure are the bits of a year
      priced with no sale rule at all;
    - full sale: s = 0, so interest and dividends are exactly zero and all the basis leaves;
    - 0 <= basis sold <= K, and the gain lies between 0 and the gain held, V - K;
    - basis sold + gain = B and interest = R x yield hold to rounding, not to the bit: the
      gain keeps the released operation order so that a plan with no yield does not move;
    - the Kansas subset never exceeds the interest: both are scaled by the one share s, and
      rounding keeps their order.
    The year closes (``pooled_closing``) from these amounts and the cash left to deposit:
    V' = (R + deposit) x (1 + r) and K' = max(0, K - basis sold) + deposit + dividends +
    interest, with K' = 0 when V' = 0. The deposit earns the year's return and no taxed
    income (decision D12, kept).

    Bracket room for the second withdrawal order is still measured with the sale-zero
    interest I0. That is a planning proxy: the room slice is drawn before any sale, so it is
    exact for the traditional draw, and only the conversion cap is understated, by the
    interest the sale removes.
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
    interest: float
    dividends: float
    basis_sold: float | None


@dataclass(frozen=True, slots=True)
class PooledSale:
    """One candidate sale from the pooled brokerage account and the income of what is kept."""

    sale: float
    retained: float
    share: float
    basis_sold: float
    realized_gain: float
    interest: float
    dividends: float


@dataclass(frozen=True, slots=True)
class _Split:
    """A draw split across the accounts, with the brokerage transaction and the income it leaves.

    ``interest`` and ``dividends`` are this draw's brokerage income, taxed in place of the
    year's own, and ``share`` scales the Kansas U.S. obligation interest: plain numbers, so the
    year's tax inputs are never copied. ``basis_sold`` is ``None`` for owned accounts, whose
    sales carry their own basis.
    """

    taxable: float
    traditional: float
    roth: float
    conversion: float
    realized: float
    sales: tuple[BrokerageSale, ...]
    interest: float
    dividends: float
    share: float
    basis_sold: float | None


_MONEY_FIELDS = ('cash_income', 'required_spending', 'hsa_paid', 'opening_tax_payable')


def pooled_sale(value: float, basis: float, basis_ratio: float, sale: float,
                unsold_interest: float, unsold_dividends: float) -> PooledSale:
    """Price one sale from the pooled account: the module text gives the equations and identities.

    ``basis_ratio`` is K / V as the year's facts hold it (zero for an empty account), and the
    two income amounts are those of a year with no sale. A sale above the value, by any
    amount, a sale from an empty account and a negative sale are refused. No tolerance is
    needed: ``allocation.plain_draws`` returns the balance itself at and above the brokerage
    takeover draw and at most the balance below it, so a draw never asks for more.
    """
    if sale < 0 or sale > value or (sale > 0 and value <= 0):
        raise ValueError('A brokerage sale must lie between zero and the account value.')
    retained = max(0.0, value - sale)
    share = retained / value if value > 0 else 1.0
    basis_sold = min(basis, sale * basis_ratio) if retained else basis
    return PooledSale(sale, retained, share, basis_sold, sale * (1.0 - basis_ratio),
                      unsold_interest * share, unsold_dividends * share)


def pooled_closing(retained: float, basis: float, basis_sold: float, deposit: float, interest: float,
                   dividends: float, total_return: float) -> tuple[float, float, float]:
    """Close the pooled account's year: return the closing value, the closing basis and the basis added.

    The deposit joins what was kept and both earn the year's return. The basis grows by the
    deposit and by the taxed income, the quote's own amounts. An account that closes with no
    value closes with no basis: what is dropped is not a loss.
    """
    value = (retained + deposit) * (1 + total_return)
    added = deposit + (dividends + interest) if value > 0 else 0
    return value, (max(0, basis - basis_sold) + added if value > 0 else 0), added


def _kept_income(income: TaxInputs, sold: PooledSale) -> tuple[float, float, float]:
    """Return the interest, dividends and share kept that one sale leaves to tax.

    With no sale, or no yield, these are the year's own income and a share of one, so such a
    year is priced from the same numbers as before. The Kansas U.S. obligation interest is
    part of the interest and is scaled by the same share.
    """
    if sold.interest == income.investment_interest and sold.dividends == income.qualified_dividends:
        return income.investment_interest, income.qualified_dividends, 1.0
    return sold.interest, sold.dividends, sold.share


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
    """Split a draw across the accounts and price the brokerage sale it implies.

    A pooled sale sets the gain, the basis sold and the interest and dividends of what is
    kept. Owned accounts carry no yield, and their sales carry their own gain and basis.
    """
    taxable, traditional, roth, conversion = plain_draws(facts.allocation, float(draw), convert)
    income, cash = facts.income, facts.cash
    if facts.ownership is None:
        basis = cash.taxable_available * cash.basis_ratio if cash.opening_brokerage_basis is None else cash.opening_brokerage_basis
        sold = pooled_sale(cash.taxable_available, basis, cash.basis_ratio, taxable,
                           income.investment_interest, income.qualified_dividends)
        return _Split(sold.sale, traditional, roth, conversion, sold.realized_gain, (), *_kept_income(income, sold),
                      sold.basis_sold)
    if not isinstance(draw, Decimal):
        raise ValueError('An owned brokerage sale requires an exact decimal request.')
    sales = facts.ownership.propose(draw)
    if facts.missouri_quote is not None and any(sale.realized_gain for sale in sales):
        raise ValueError('An owned brokerage sale at cost cannot realize a gain or loss.')
    return _Split(taxable, traditional, roth, conversion, float(decimal_sum(*(sale.realized_gain for sale in sales))),
                  sales, income.investment_interest, income.qualified_dividends, 1.0, None)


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
    taxable, traditional, roth, sales = split.taxable, split.traditional, split.roth, split.sales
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
    state_income: tuple[Money, Money] | None = None
    exact_tax_due: Decimal | None = None
    total_tax: Money
    if facts.missouri_quote is None:
        tax = facts.tax.evaluate(facts.income, split.traditional, split.conversion, split.realized,
                                 interest=split.interest, dividends=split.dividends, share=split.share)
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
    return Quote(draw, convert, split.taxable, split.traditional, split.roth, split.conversion, split.realized,
                 split.sales, tax, credit, cash, state_income, exact_tax_due,
                 split.interest, split.dividends, split.basis_sold)


def tax_floor(facts: QuoteFacts, low: Money, high: Money, convert: bool) -> float:
    """Return a lower bound on the tax of every draw from ``low`` to ``high`` in a pooled year.

    The tax is a function of four amounts: the share of the account kept (which scales the
    interest, the dividends and the Kansas subset), the realized gain, the traditional draw and
    the conversion. Between two structural draws (account takeovers, conversion caps, the
    capital-loss line) each amount moves one way only. The floor prices the smaller end value
    of each amount, so it is at most the tax of any draw between exactly when the total tax
    never falls as one amount rises and the others stay (per-amount monotone total tax).
    That is the condition, and the certified charts' "no negative rate" alone does not give
    it: a state term that depends on the premium credit falls as income rises (Oregon
    subtracts federal tax less the credit, up to a cap; Missouri deducts federal tax net of
    the credit), because the credit falls. Total tax still rises in each amount while such a
    term moves by less than one dollar per dollar of credit and the federal marginal rate plus
    the credit's slope stays below one, the Social Security torpedo included. The floor's mixed ends can put its Marketplace income below
    both ends', so its credit may exceed the larger end credit; under the same condition its
    tax stays a lower bound. Since H2 the share falls while the gain rises, so the tax at
    either end is no such bound.
    """
    if facts.ownership is not None:
        raise ValueError('An owned brokerage year has no yield to move, and no floor is needed.')
    ends = (_split(facts, low, convert), _split(facts, high, convert))
    kept = min(ends, key=lambda end: (end.interest, end.dividends))
    return facts.tax.cash_tax_and_income(facts.income, min(end.traditional for end in ends),
                                         min(end.conversion for end in ends), min(end.realized for end in ends),
                                         interest=kept.interest, dividends=kept.dividends, share=kept.share)[0]


def quote_cash(facts: QuoteFacts, draw: Money, convert: bool) -> CashQuote:
    """Price one draw's cash margin; equals ``quote(facts, draw, convert).cash`` exactly."""
    split = _split(facts, draw, convert)
    if facts.missouri_quote is not None:
        candidate = facts.missouri_quote
        return _cash(facts, split, candidate.total_tax, 0., candidate.federal.aca_magi, candidate.federal.agi)
    tax, magi, federal_agi = facts.tax.cash_tax_and_income(
        facts.income, split.traditional, split.conversion, split.realized,
        interest=split.interest, dividends=split.dividends, share=split.share)
    return _cash(facts, split, tax, _credit(facts, magi), magi, federal_agi)


def post(winner: Quote, lower: Money, status: str) -> FundingResult:
    """Turn the chosen quote into the year's funding result; every figure is the quote's own."""
    from .funding import FundingResult  # funding imports this module, so the record is fetched here

    return FundingResult(
        winner.draw, lower, winner.taxable_draw, winner.traditional_draw, winner.roth_draw, winner.conversion,
        winner.realized_gain, winner.premium_credit, winner.cash.margin, winner.tax, status, winner.sales,
        winner.state_income, winner.exact_tax_due,
        interest=winner.interest, dividends=winner.dividends, brokerage_basis_sold=winner.basis_sold)
