"""Certify and reselect a bounded 2028 Missouri age-65 owner draw."""

from contextlib import closing
from dataclasses import dataclass, field, replace
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_ordered_age65 import (
    Missouri2028Age65Facts, MissouriOrderedAge65Transition, _cash_amount, settle_missouri_ordered_age65,
)
from missouri_ordered_intervals import Span, _OrderedIntervalPricing, _ordered_interval_pricing
from missouri_worksheet import _LIMIT
from risk_engine.missouri_annual import MissouriAnnualSettlement, _close_missouri_annual
from risk_engine.missouri_cash_intervals import select_cash_cent
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts, _tables
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast


@dataclass(frozen=True, slots=True)
class MissouriAge65DrawCertificate:
    """Keep the confirmed 2028 tax, healthcare and owner facts fixed between budgets."""

    review: MissouriOrderedAge65Transition
    capacity_cents: int
    healthcare_cents: int
    maximum_candidate_tax: Decimal
    _pricing: _OrderedIntervalPricing = field(repr=False, compare=False)

    @property
    def spans(self) -> tuple[Span, ...]:
        """Expose the inclusive cent intervals for a later workbook compiler."""
        return self._pricing.spans

    def settle(self, other_bills: Decimal) -> MissouriAnnualSettlement:
        """Reselect the exact draw after an edit to spending outside confirmed healthcare."""
        if not _cash_amount(other_bills):
            raise ValueError('Use nonnegative whole-cent spending outside the confirmed 2028 healthcare.')
        original = self.review.second
        opening, prepared = original.opening, original.funding
        bills = int(other_bills.scaleb(2)) + self.healthcare_cents
        if opening.tax_payable + opening.bills_payable + Decimal(bills).scaleb(-2) + self.maximum_candidate_tax > _LIMIT:
            raise ValueError('Keep prior and current obligations within $75,000 for every candidate.')
        carry = opening.cash - opening.tax_payable - opening.bills_payable
        priced: set[int] = set()

        def margin(cents: int) -> Decimal:
            """Price the candidate without rounding away any fractional prior cash or unpaid bill."""
            priced.add(cents)
            return self._pricing.quote(cents).cash_margin(
                original.ordinary_income_cents + cents - bills, cash_adjustment=carry,
            )

        chosen, cash = select_cash_cent(((lo, hi + 1) for lo, hi in self.spans), margin)
        selected = replace(
            prepared, bills_due_cents=bills, owner_draw_cents=tuple(
                chosen if owner.owner_number == prepared.first_owner else 0 for owner in opening.owners
            ), cash_margin=cash, candidates_checked=len(priced), quote=self._pricing.quote(chosen),
            cash_adjustment=carry, intervals=(),
        )
        return _close_missouri_annual(opening, selected, Decimal(original.ordinary_income_cents).scaleb(-2))


def prepare_missouri_age65_draw_certificate(
    source: str | Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal, expected_layout: str | None = None,
) -> MissouriAge65DrawCertificate:
    """Certify a fixed 2028 opening and eligible owner facts for repeatable budget changes."""
    review = settle_missouri_ordered_age65(
        source, forecast, facts_2027, facts_2028, access_2028=access_2028, expected_layout=expected_layout,
    )
    annual = review.second
    opening, funding = annual.opening, annual.funding
    owners = review.facts_2028.owners
    seniors = tuple(owner.owner_number for owner in owners if owner.confirmed_senior_deduction)
    healthcare = sum(int(owner.cash_cost.scaleb(2)) for owner in owners)
    cap = sum(Decimal(str(owner.accessible_balance)) for owner in funding.quote.draws)
    if not _cash_amount(cap) or opening.cash + Decimal(annual.ordinary_income_cents).scaleb(-2) + cap > _LIMIT:
        raise ValueError('The full authorized draw and carried cash must fit the $75,000 cash limit.')
    if cap and opening.filing != 'MFJ':
        raise ValueError('Certify age-65 withdrawals only for the reviewed retiring Joint case.')
    payload = Path(source).read_bytes()
    if sha256(payload).hexdigest() != review.first.source_sha256:
        raise ValueError('The ordered source differs from the reviewed 2027 and 2028 facts.')
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        tables = _tables(workbook['Tax_Tables'])
    capacity = int(cap.scaleb(2))
    pricing = _ordered_interval_pricing(review.policy, tables, annual, capacity, confirmed_senior_owners=seniors)
    maximum_tax = max(pricing.quote(last).cash_tax_due for _, last in pricing.spans)
    return MissouriAge65DrawCertificate(review, capacity, healthcare, maximum_tax, pricing)
