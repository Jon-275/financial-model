"""One pure quote of a year's taxes and cash for a total draw.

Interface only: unit P-3a writes the bodies by extraction from the funding search, with no
change to any figure. Selection scores a draw with ``quote_cash`` and the chosen draw is
posted with ``post(quote(...))``; both price the same arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from .allocation import AllocationFacts
from .funding_domain import CashQuote, Money
from .missouri_editable_tax import MissouriAtParQuote
from .owned_brokerage import BrokerageOwnership, BrokerageSale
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


def quote_facts(tax: YearTax, income: TaxInputs, cash: FundingInputs) -> QuoteFacts:
    """Build a year's quote facts, checking the owned-brokerage scope as the search does today."""
    raise NotImplementedError('Unit P-3a writes the quote.')


def quote(facts: QuoteFacts, draw: Money, convert: bool) -> Quote:
    """Price one draw in full; depends only on its arguments and leaves ``facts`` unchanged."""
    raise NotImplementedError('Unit P-3a writes the quote.')


def quote_cash(facts: QuoteFacts, draw: Money, convert: bool) -> CashQuote:
    """Price one draw's cash margin; equals ``quote(facts, draw, convert).cash`` exactly."""
    raise NotImplementedError('Unit P-3a writes the quote.')


def post(winner: Quote, lower: Money, status: str) -> FundingResult:
    """Turn the chosen quote into the year's funding result; every figure is the quote's own."""
    raise NotImplementedError('Unit P-3a writes the quote.')
