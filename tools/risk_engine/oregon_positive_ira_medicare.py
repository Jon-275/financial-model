"""Independently settle a guarded Oregon Medicare year with a remaining traditional IRA."""

from dataclasses import dataclass
from fractions import Fraction

from .funding import FundingInputs
from .oregon_actual_paths import CombinedOregonPath, MarketYear, SettledMarketYear, settle_oregon_path
from .oregon_calendar import OregonPolicyCalendar
from .oregon_depleted_medicare import OregonMedicareCash, _medicare_inputs, _medicare_pricer
from .oregon_funding import OregonCandidatePricer
from .oregon_ira_credit_funding import (
    OregonIraCreditFundingResult, OregonIraExactCash, OregonIraFundingFacts, solve_oregon_ira_credit_funding,
)
from .oregon_retirement_income_credit import OregonRetirementIncomeCreditQuote
from .oregon_signed_funding import OregonSignedFundingResult
from .tax import TaxTables


@dataclass(frozen=True, slots=True)
class OregonPositiveIraMedicareSettlement:
    """Keep the 2029 funding, payments and account closing balances."""

    quote: OregonIraCreditFundingResult
    tax_paid: Fraction
    spending_paid: Fraction
    closing_brokerage: Fraction
    closing_ira: Fraction
    unpaid_tax: Fraction
    unpaid_spending: Fraction

    @property
    def funding(self) -> OregonSignedFundingResult:
        """Expose the selected candidate and its federal and Oregon tax."""
        return self.quote.funding

    @property
    def retirement_credit(self) -> OregonRetirementIncomeCreditQuote:
        """Expose the credit after capping it at Oregon liability."""
        return self.quote.retirement_credit

    @property
    def closing_basis(self) -> Fraction:
        """Brokerage stays entirely in cash at cost."""
        return self.closing_brokerage


@dataclass(frozen=True, slots=True)
class OregonPositiveIraMedicareContinuation:
    """Record both preceding returns and the amounts used in the age-65 settlement."""

    history: tuple[SettledMarketYear, ...]
    lookback_magi: Fraction
    price: Fraction
    medical: Fraction
    current_spending: Fraction
    annual: OregonPositiveIraMedicareSettlement

    @property
    def brokerage_draw(self) -> Fraction:
        """Return the selected brokerage draw before file or quote rounding."""
        return self.annual.quote.exact_brokerage_draw

    @property
    def traditional_draw(self) -> Fraction:
        """Return the selected traditional draw before file or quote rounding."""
        return self.annual.quote.exact_traditional_draw


@dataclass(frozen=True, slots=True)
class OregonMedicareBalances:
    """Carry at-cost brokerage cash, IRA principal and obligations independently."""

    brokerage: Fraction
    ira: Fraction
    unpaid_tax: Fraction
    unpaid_spending: Fraction


def continue_with_positive_ira(
    plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash, *,
    tables: TaxTables, calendar: OregonPolicyCalendar, sampled: bool = False,
) -> OregonPositiveIraMedicareContinuation:
    """Settle age 65 for the same retired Single Oregon resident.

    Supply the existing 2027 and 2028 Marketplace years and a 2029 market
    row. Opt into actual binary64 observations with sampled. Confirm full-year
    Medicare, at-cost cash, one qualifying IRA and no other 2029 income or
    account activity. The 2027 return must support zero IRMAA. Treat the
    supplied medical and living costs as
    opening-year dollars and apply the IRA return after the selected draws.
    """
    living, medical_opening, ira_return = _medicare_inputs(plan, market, costs, sampled=sampled)
    history = settle_oregon_path(plan, market[:2], tables=tables, calendar=calendar,
                                 sampled_cpi=sampled, sampled_ira=sampled)
    previous = history[-1]
    if previous.closing_ira <= 0:
        raise ValueError('Use a verified 2028 close with a positive traditional IRA balance.')
    pricer, price, lookback = _medicare_pricer(market, history, tables, calendar, plan=plan if sampled else None)
    medical = medical_opening * price
    current_spending = living * price + medical
    balances = OregonMedicareBalances(previous.closing_brokerage, previous.closing_ira,
                                       previous.unpaid_tax, previous.unpaid_spending)
    annual = _settle_medicare_cash(pricer, balances, current_spending, ira_return, sampled=sampled)
    return OregonPositiveIraMedicareContinuation(history, lookback, price, medical, current_spending, annual)


def _settle_medicare_cash(
    pricer: OregonCandidatePricer, previous: OregonMedicareBalances, current_spending: Fraction,
    ira_return: Fraction, *, sampled: bool, traditional_owner: int = 1, mandatory: Fraction | None = None,
    exact_federal_index: Fraction | None = None,
) -> OregonPositiveIraMedicareSettlement:
    """Apply the verified taxable-first quote and preserve the separate cash amounts."""
    spending_due = previous.unpaid_spending + current_spending
    cash = FundingInputs(
        cash_income=0, required_spending=float(spending_due), hsa_paid=0,
        opening_tax_payable=float(previous.unpaid_tax), taxable_available=float(previous.brokerage),
        traditional_available=float(previous.ira), roth_available=0, mandatory=float(mandatory or 0), headroom=0,
        opening_traditional=float(previous.ira), basis_ratio=1, requested_conversion=0,
        order=1, conversion_allowed=False,
    )
    facts = OregonIraFundingFacts(traditional_owner=traditional_owner, primary_year_end_age=pricer.primary_age,
                                  spouse_year_end_age=pricer.spouse_age, nonpension_household_income=0)
    exact_cash = OregonIraExactCash(previous.brokerage, spending_due, previous.unpaid_tax)
    quote = solve_oregon_ira_credit_funding(
        pricer, cash, facts, exact_traditional_capacity=previous.ira, exact_cash=exact_cash,
        require_separated_margin=sampled and (previous.ira > 0 or mandatory is not None), exact_mandatory=mandatory,
        exact_federal_index=exact_federal_index,
    )
    brokerage_draw, ira_draw = quote.exact_brokerage_draw, quote.exact_traditional_draw
    available = brokerage_draw + ira_draw
    current_tax = quote.exact_tax_due if quote.exact_tax_due is not None else Fraction(str(quote.funding.tax.tax_due))
    tax_due = previous.unpaid_tax + current_tax
    tax_paid = min(available, tax_due)
    spending_paid = min(available - tax_paid, spending_due)
    closing_cash = previous.brokerage - brokerage_draw + available - tax_paid - spending_paid
    closing_ira = (previous.ira - ira_draw) * (1 + ira_return)
    return OregonPositiveIraMedicareSettlement(
        quote, tax_paid, spending_paid, closing_cash, closing_ira, tax_due - tax_paid, spending_due - spending_paid,
    )
