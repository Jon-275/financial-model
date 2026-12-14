"""The versioned state quote: the only place a state's income tax and payroll charges are priced.

The federal calculation finishes first and hands the quote its facts. A quote never changes
those facts or its opening carry; the carry it returns is posted only when a year settles.
Contract version ``state-quote-v1``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import ceil, floor, isfinite
from typing import Protocol

from state_policy import CALIFORNIA_POLICY, CALIFORNIA_POLICY_V1, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY, StatePolicy

from .california_exemption import CaliforniaExemptionPolicy
from .kansas_tax import KansasAgiInputs, KansasTaxQuote, KansasTaxYear, _price_kansas_year
from .tax_charts import _Brackets, _closing_loss


CONTRACT = 'state-quote-v1'


@dataclass(frozen=True, slots=True)
class KansasFacts:
    """Kansas classifications of amounts already inside the federal income categories."""

    federal_taxable_kansas_exempt_retirement: float
    federal_taxable_us_obligation_interest: float
    federal_exempt_non_kansas_municipal_interest: float
    federal_excluded_kpers_contributions: float


@dataclass(frozen=True, slots=True, kw_only=True)
class SharedHousehold:
    """The household amounts the shared rows read besides the federal return.

    Wages are the household's and the primary earner's; ``deferral`` and
    ``hsa_contribution`` are the household's pre-tax savings. ``account_owner`` owns the
    traditional account (1 primary, 2 spouse). ``marketplace`` is the year's actual
    premium, benchmark premium and poverty line, which price the premium tax credit.
    """

    wages: float
    primary_wages: float
    deferral: float
    hsa_contribution: float
    other_income: float
    account_owner: int
    marketplace: tuple[float, float, float]

    def __post_init__(self) -> None:
        """Refuse an unknown account owner and non-finite amounts."""
        if self.account_owner not in (1, 2):
            raise ValueError('The traditional account owner is 1 (primary) or 2 (spouse).')
        amounts = (self.wages, self.primary_wages, self.deferral, self.hsa_contribution, self.other_income,
                   *self.marketplace)
        if len(self.marketplace) != 3 or not all(isfinite(value) for value in amounts):
            raise ValueError('Shared state household amounts must be finite.')


@dataclass(frozen=True, slots=True)
class StateQuoteRequest:
    """Final federal facts for one candidate, plus the state's opening carry and facts."""

    ordinary_before_ss: float
    hsa_contribution: float
    qualified_dividends: float
    realized_gain: float
    loss_limit: float
    federal_agi: float
    federal_taxable_social_security: float
    federal_income_tax: float
    sdi: float
    opening_state_loss: float
    traditional_draw: float
    conversion: float
    kansas: KansasFacts | None = None
    # The shared Kansas, Oregon and Missouri rows also read these candidate amounts.
    interest: float = 0.0
    federal_capital_income: float = 0.0
    federal_tax_without_niit: float = 0.0
    premium_credit: float = 0.0
    household: SharedHousehold | None = None


@dataclass(frozen=True, slots=True)
class StateQuoteResult:
    """State amounts for one candidate. ``closing_state_loss`` is posted only on settlement.

    The return's steps follow the workbook's step columns: taxable income is state AGI less
    ``state_deduction`` and ``federal_tax_subtraction``, and tax is ``tax_before_credit``
    less the exemption credit, never below 0.
    """

    state_agi: float
    capital_income: float
    taxable: float
    exemption_credit: float
    income_tax: float
    payroll: float
    closing_state_loss: float
    state_deduction: float = 0.0
    federal_tax_subtraction: float = 0.0
    tax_before_credit: float = 0.0
    kansas: KansasTaxQuote | None = None


@dataclass(frozen=True, slots=True)
class SearchBoundaries:
    """Federal AGI values where the state charge steps; the certified search checks each side."""

    federal_agi: tuple[Decimal, ...]


@dataclass(frozen=True, slots=True)
class LegacyGrid:
    """Use the released grid-and-bisection search; ``reason`` says why no boundaries are certified."""

    reason: str


class StateQuote(Protocol):
    """Price one state's income tax and employee payroll charges for a tax year."""

    @property
    def policy(self) -> StatePolicy:
        """The dated policy this quote prices."""
        ...

    @property
    def deduction(self) -> float:
        """The state standard deduction, or zero when the state has none."""
        ...

    @property
    def charges_state_tax(self) -> bool:
        """True when this quote can produce any state income tax or payroll charge."""
        ...

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """Return the employee state payroll charge on the two earners' wages."""
        ...

    def price(self, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
        """Price the candidate; with ``detail`` also compute the closing carry."""
        ...

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """Return the dated steps for the certified search, or the released grid with its reason."""
        ...

    def chart_rates(self) -> tuple[float, ...]:
        """Return every marginal rate the quote applies, for the certified search's monotone check."""
        ...


def _no_kansas_facts(request: StateQuoteRequest) -> None:
    """Refuse Kansas facts outside the Kansas policy."""
    if request.kansas is not None:
        raise ValueError('Kansas income facts require the Kansas policy.')


@dataclass(frozen=True, slots=True)
class NoStateIncomeTax:
    """A state with no modeled individual income tax or employee payroll charge in this engine."""

    policy: StatePolicy

    @property
    def deduction(self) -> float:
        """No state deduction applies."""
        return 0.0

    @property
    def charges_state_tax(self) -> bool:
        """This quote never charges state tax."""
        return False

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """No employee state payroll charge."""
        return 0.0

    def price(self, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
        """Return zero state amounts."""
        _no_kansas_facts(request)
        return StateQuoteResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """Keep the released grid until the no-tax states are admitted to the certified search."""
        return LegacyGrid('no-tax states are not yet admitted to the certified search')

    def chart_rates(self) -> tuple[float, ...]:
        """No state rates."""
        return ()


@dataclass(frozen=True, slots=True)
class CaliforniaQuote:
    """California resident income tax, mental health surcharge, exemption credit and SDI."""

    deduction: float
    brackets: _Brackets
    surtax_threshold: float
    surtax_rate: float
    credit: float  # per exemption, in whole dollars
    credit_count: int
    credit_threshold: float
    credit_reduction: float
    credit_step: float
    sdi_rate: float | None
    exemption: CaliforniaExemptionPolicy | None = None
    policy: StatePolicy = CALIFORNIA_POLICY

    @property
    def charges_state_tax(self) -> bool:
        """California always prices income tax."""
        return True

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """Employee SDI on all wages, with no wage cap."""
        return (primary_wages + spouse_wages) * self.sdi_rate if self.sdi_rate is not None else 0.0

    def price(self, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
        """Price California AGI from income before Social Security, with its own loss carry."""
        _no_kansas_facts(request)
        capital = max(-request.loss_limit, request.realized_gain - request.opening_state_loss)
        agi = request.ordinary_before_ss + request.hsa_contribution + capital + request.qualified_dividends
        taxable = max(0.0, agi - self.deduction)
        if self.exemption is None and self.policy == CALIFORNIA_POLICY_V1:
            # A workbook built for ca-individual-v1 phased the credit out continuously.
            reduction = self.credit_reduction * max(0.0, request.federal_agi - self.credit_threshold) / self.credit_step
            credit = max(0.0, self.credit_count * (self.credit - reduction))
        elif self.exemption is None:
            # Form 540 line 32 on the forecast amounts: each $2,500 over the threshold, or part of one,
            # takes the reduction from every exemption's credit.
            excess = max(0.0, floor(request.federal_agi + 0.5) - self.credit_threshold)
            steps = ceil(excess / self.credit_step)
            credit = self.credit_count * max(0.0, self.credit - self.credit_reduction * steps)
        else:
            credit = float(sum(self.exemption.credit(Decimal(str(request.federal_agi)))))
        before_credit = (self.brackets.tax(taxable) + max(0.0, taxable - self.surtax_threshold) * self.surtax_rate
                         if taxable else 0.0)
        tax = max(0.0, before_credit - credit) if taxable else 0.0
        payroll = request.sdi if self.sdi_rate is not None else 0.0
        closing = (_closing_loss(request.realized_gain, request.opening_state_loss, capital, agi, self.deduction)
                   if detail else 0.0)
        return StateQuoteResult(agi, capital, taxable, credit, tax, payroll, closing,
                                state_deduction=self.deduction, tax_before_credit=before_credit)

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """The dated Form 540 credit steps; a forecast year keeps the workbook's grid search."""
        if self.exemption is None:
            return LegacyGrid(f'the workbook search for {self.policy.version} aims only at the last credit step below capacity')
        return SearchBoundaries(self.exemption.agi_cutoffs())

    def chart_rates(self) -> tuple[float, ...]:
        """California bracket rates and the surcharge rate."""
        return (*self.brackets.rates, self.surtax_rate)


@dataclass(frozen=True, slots=True)
class KansasQuote:
    """Kansas resident income tax from federal AGI and taxable Social Security."""

    year: KansasTaxYear
    filing_status: str
    primary_age: int
    spouse_age: int | None
    policy: StatePolicy = KANSAS_CANDIDATE_POLICY

    def __post_init__(self) -> None:
        """Accept only the two Kansas policy versions."""
        if self.policy not in (KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY):
            raise ValueError('A Kansas quote needs a Kansas policy.')

    @property
    def deduction(self) -> float:
        """Kansas deductions are priced inside the Kansas return, not exposed here."""
        return 0.0

    @property
    def charges_state_tax(self) -> bool:
        """Kansas prices income tax."""
        return True

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """Kansas has no employee state payroll charge in this model."""
        return 0.0

    def price(self, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
        """Price the Kansas return on the candidate's final federal AGI."""
        facts = request.kansas
        if facts is None:
            raise ValueError('The Kansas policy requires explicit Kansas income facts.')
        if (any(type(value) not in (int, float) or not isfinite(value)
                for value in (request.traditional_draw, request.conversion, request.realized_gain))
                or min(request.traditional_draw, request.conversion) < 0):
            raise ValueError('The Kansas funding candidate requires finite gains and non-negative distributions.')
        quote = _price_kansas_year(self.year, self.filing_status, self.primary_age, self.spouse_age, KansasAgiInputs(
            federal_agi=request.federal_agi,
            federal_taxable_social_security=request.federal_taxable_social_security,
            federal_taxable_kansas_exempt_retirement=facts.federal_taxable_kansas_exempt_retirement,
            federal_taxable_us_obligation_interest=facts.federal_taxable_us_obligation_interest,
            federal_exempt_non_kansas_municipal_interest=facts.federal_exempt_non_kansas_municipal_interest,
            federal_excluded_kpers_contributions=facts.federal_excluded_kpers_contributions,
        ))
        return StateQuoteResult(0.0, 0.0, 0.0, 0.0, quote.income_tax, 0.0, 0.0,
                                tax_before_credit=quote.income_tax, kansas=quote)

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """Kansas has kinks but no steps; keep the released grid search."""
        return LegacyGrid('Kansas is not yet admitted to the certified search')

    def chart_rates(self) -> tuple[float, ...]:
        """Kansas rates are checked inside its own schedule."""
        return ()
