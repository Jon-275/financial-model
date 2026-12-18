"""The plain state classes' arithmetic, as the engine paid state tax before stage S3: a test-side oracle.

Before stage S3 each state quote priced its own request (``CaliforniaQuote.price``,
``KansasQuote.price``, ``SharedStateQuote.price``, ``NoStateIncomeTax.price``). Stage S3 made
the schedules the engine's one state form (``state_schedules.price_state``); this module
keeps the old arithmetic, moved here unchanged, for three readers:

- ``test_risk_state_gap`` holds the schedule form within the U2 gap bound of it at every
  priced request of every population;
- ``undone()`` puts it back into the running engine (with the S3 funding search), which is then
  stage S2 by hex (``precision_moves.ENGINE``), so the counted S3 movement is the state form and nothing else;
- the state quote tests price constructed requests with it.

Nothing under ``tools/`` imports this module (``test_risk_state_gap``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from math import ceil, floor, isfinite
from typing import Any
from unittest import mock

from state_policy import CALIFORNIA_POLICY_V1, KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY

from risk_engine import kansas_shared_quote, missouri_shared_quote, oregon_shared_quote, state_schedules
from risk_engine.kansas_tax import KansasAgiInputs, _price_kansas_year
from risk_engine.shared_state_quote import SharedStateQuote
from risk_engine.state_quote import (
    CaliforniaQuote, KansasQuote, NoStateIncomeTax, StateQuoteRequest, StateQuoteResult,
)
from risk_engine.tax_charts import _closing_loss


def _no_kansas_facts(request: StateQuoteRequest) -> None:
    """Refuse Kansas facts outside the Kansas policy."""
    if request.kansas is not None:
        raise ValueError('Kansas income facts require the Kansas policy.')


def no_state(state: NoStateIncomeTax, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
    """Return zero state amounts (``NoStateIncomeTax.price``)."""
    _no_kansas_facts(request)
    return StateQuoteResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def california(state: CaliforniaQuote, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
    """Price California AGI from income before Social Security, with its own loss carry (``CaliforniaQuote.price``)."""
    _no_kansas_facts(request)
    capital = max(-request.loss_limit, request.realized_gain - request.opening_state_loss)
    agi = request.ordinary_before_ss + request.hsa_contribution + capital + request.qualified_dividends
    taxable = max(0.0, agi - state.deduction)
    if state.exemption is None and state.policy == CALIFORNIA_POLICY_V1:
        reduction = state.credit_reduction * max(0.0, request.federal_agi - state.credit_threshold) / state.credit_step
        credit = max(0.0, state.credit_count * (state.credit - reduction))
    elif state.exemption is None:
        excess = max(0.0, floor(request.federal_agi + 0.5) - state.credit_threshold)
        steps = ceil(excess / state.credit_step)
        credit = state.credit_count * max(0.0, state.credit - state.credit_reduction * steps)
    else:
        credit = float(sum(state.exemption.credit(Decimal(str(request.federal_agi)))))
    before_credit = (state.brackets.tax(taxable) + max(0.0, taxable - state.surtax_threshold) * state.surtax_rate
                     if taxable else 0.0)
    tax = max(0.0, before_credit - credit) if taxable else 0.0
    payroll = request.sdi if state.sdi_rate is not None else 0.0
    closing = (_closing_loss(request.realized_gain, request.opening_state_loss, capital, agi, state.deduction)
               if detail else 0.0)
    return StateQuoteResult(agi, capital, taxable, credit, tax, payroll, closing,
                            state_deduction=state.deduction, tax_before_credit=before_credit)


def kansas(state: KansasQuote, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
    """Price the Kansas return on the candidate's final federal AGI (``KansasQuote.price``)."""
    facts = request.kansas
    if facts is None:
        raise ValueError('The Kansas policy requires explicit Kansas income facts.')
    if (any(type(value) not in (int, float) or not isfinite(value)
            for value in (request.traditional_draw, request.conversion, request.realized_gain))
            or min(request.traditional_draw, request.conversion) < 0):
        raise ValueError('The Kansas funding candidate requires finite gains and non-negative distributions.')
    quote = _price_kansas_year(state.year, state.filing_status, state.primary_age, state.spouse_age, KansasAgiInputs(
        federal_agi=request.federal_agi,
        federal_taxable_social_security=request.federal_taxable_social_security,
        federal_taxable_kansas_exempt_retirement=facts.federal_taxable_kansas_exempt_retirement,
        federal_taxable_us_obligation_interest=facts.federal_taxable_us_obligation_interest,
        federal_exempt_non_kansas_municipal_interest=facts.federal_exempt_non_kansas_municipal_interest,
        federal_excluded_kpers_contributions=facts.federal_excluded_kpers_contributions,
    ))
    return StateQuoteResult(0.0, 0.0, 0.0, 0.0, quote.income_tax, 0.0, 0.0,
                            tax_before_credit=quote.income_tax, kansas=quote)


def shared(state: SharedStateQuote, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
    """Price the candidate's state AGI, taxable income and income tax (``SharedStateQuote.price``)."""
    if request.kansas is not None:
        raise ValueError('Kansas income facts require the Kansas candidate policy.')
    household = request.household
    if household is None:
        raise ValueError('The shared state rows need the household amounts.')
    if state.policy == KANSAS_SHARED_POLICY:
        found = kansas_shared_quote.price(kansas_shared_quote.KansasYearFacts(
            year=state.year, joint=state.joint, primary_age=state.primary_age, spouse_age=state.spouse_age,
            federal_agi=request.federal_agi, taxable_social_security=request.federal_taxable_social_security,
        ))
        agi, taxable, credit, tax = found.kansas_agi, found.taxable_income, 0.0, found.income_tax
    elif state.policy == OREGON_SHARED_POLICY:
        oregon = oregon_shared_quote.price(oregon_shared_quote.OregonYearFacts(
            year=state.year, joint=state.joint, primary_age=state.primary_age, spouse_age=state.spouse_age,
            tax_index=state.tax_index, federal_agi=request.federal_agi,
            taxable_social_security=request.federal_taxable_social_security,
            federal_tax=request.federal_tax_without_niit, premium_credit=request.premium_credit,
        ))
        agi, taxable, credit, tax = oregon.oregon_agi, oregon.taxable_income, oregon.exemption_credit, oregon.income_tax
    else:
        missouri = missouri_shared_quote.price(missouri_shared_quote.MissouriYearFacts(
            year=state.year, joint=state.joint, primary_age=state.primary_age, spouse_age=state.spouse_age,
            tax_index=state.tax_index, inflation=state.inflation, federal_agi=request.federal_agi,
            federal_capital_income=request.federal_capital_income,
            taxable_social_security=request.federal_taxable_social_security,
            wages=household.wages, primary_wages=household.primary_wages, deferrals=household.deferral,
            hsa=household.hsa_contribution, account_owner=household.account_owner,
            traditional_draw=request.traditional_draw, conversion=request.conversion,
            other_income=household.other_income, interest=request.interest,
            dividends=request.qualified_dividends, federal_income_tax=request.federal_tax_without_niit,
            premium_credit=request.premium_credit, standard_deduction=state.federal_deduction,
        ))
        agi = sum(missouri.owner_adjusted_gross_income)
        taxable, credit, tax = sum(missouri.owner_taxable_income), 0.0, missouri.total_tax
    return StateQuoteResult(agi, 0.0, taxable, credit, tax, request.sdi, 0.0, tax_before_credit=tax + credit)


def price(state: Any, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
    """Price one request with the plain class arithmetic of the state quote's kind."""
    if isinstance(state, NoStateIncomeTax):
        return no_state(state, request, detail=detail)
    if isinstance(state, CaliforniaQuote):
        return california(state, request, detail=detail)
    if isinstance(state, KansasQuote):
        return kansas(state, request, detail=detail)
    if isinstance(state, SharedStateQuote):
        return shared(state, request, detail=detail)
    raise TypeError(f'No plain arithmetic prices {type(state).__name__}.')


def plain_price_state(tax: Any, income: Any, request: StateQuoteRequest, share: float, *,
                      detail: bool) -> StateQuoteResult:
    """Price a request as the engine did before stage S3, in place of ``state_schedules.price_state``."""
    return price(tax.state, request, detail=detail)


@contextmanager
def undone() -> Iterator[None]:
    """Run the engine with the plain state classes paying state tax: the engine before stage S3.

    The engine before S3 is also before S4, so the stage S3 funding search and shortfall age
    are put back too (``funding_s3.undone``).
    """
    import funding_s3  # noqa: PLC0415 - kept local so this module's line references stay put
    with mock.patch.object(state_schedules, 'price_state', plain_price_state), funding_s3.undone():
        yield
