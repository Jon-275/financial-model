"""Carry Missouri owner balances and unpaid cash through a scoped 2027–2028 forecast."""

from dataclasses import dataclass
from decimal import Decimal

from .missouri_annual import MissouriAnnualOpening, MissouriAnnualSettlement, _settle_missouri_annual
from .missouri_funding import MissouriFundingInputs, MissouriOwnerDraw
from .missouri_owner_handoff import MissouriIncomeByOwner
from .missouri_tax_forecast import Missouri2028PolicyForecast
from .tax import TaxTables


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriDatedOwnerFacts:
    """Classified income and actual penalty-free access for one opening owner."""

    owner_number: int
    income: MissouriIncomeByOwner
    accessible_balance: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriDatedOrdinaryInputs:
    """Current income and actual access for the existing owners in filer order."""

    year: int
    income: MissouriFundingInputs
    owners: tuple[MissouriDatedOwnerFacts, ...]
    first_owner: int
    bills_due_cents: int


def _owner_proposals(opening: MissouriAnnualOpening, facts: MissouriDatedOrdinaryInputs) -> tuple[MissouriOwnerDraw, ...]:
    """Use the actual dated account balances and validate this year's access."""
    if (not isinstance(facts.owners, tuple) or len(facts.owners) != len(opening.owners)
            or any(not isinstance(owner, MissouriDatedOwnerFacts) or type(owner.owner_number) is not int
                   for owner in facts.owners)
            or tuple(owner.owner_number for owner in facts.owners) != tuple(owner.owner_number for owner in opening.owners)):
        raise ValueError('Supply current income and access for the same Missouri owners in filer order.')
    proposals = []
    for owner, current in zip(opening.owners, facts.owners, strict=True):
        accessible = current.accessible_balance
        if not isinstance(accessible, Decimal) or not accessible.is_finite() or accessible < 0:
            raise ValueError('Supply each accessible balance as finite, nonnegative Decimal dollars.')
        if accessible > owner.balance:
            raise ValueError('Each withdrawal must fit its owner’s accessible and opening balance.')
        amount = float(accessible)
        if Decimal(str(amount)) != accessible:
            raise ValueError('Supply accessible balances that the Missouri quote can represent exactly.')
        proposals.append(MissouriOwnerDraw(
            owner_number=owner.owner_number, income=current.income, opening_balance=float(owner.balance),
            accessible_balance=amount, withdrawal=0,
        ))
    return tuple(proposals)


def settle_missouri_two_years(
    forecast: Missouri2028PolicyForecast, tables: TaxTables, opening: MissouriAnnualOpening,
    facts_2027: MissouriDatedOrdinaryInputs, facts_2028: MissouriDatedOrdinaryInputs,
    *, capture_intervals: bool = False,
) -> tuple[MissouriAnnualSettlement, MissouriAnnualSettlement]:
    """Settle exactly 2027 and 2028 using actual owner and debt carryover.

    The 2028 state chart holds the explicit 2027 forecast in nominal dollars.
    Federal inputs use the reviewed 2027 tables and the supplied 2028 index.
    Both cash years retain the ordinary-income, age and access guards.
    """
    if not isinstance(forecast, Missouri2028PolicyForecast):
        raise ValueError('Supply an explicit Missouri 2028 forecast for a two-year settlement.')
    if (not isinstance(opening, MissouriAnnualOpening) or opening.year != 2027
            or not isinstance(facts_2027, MissouriDatedOrdinaryInputs) or type(facts_2027.year) is not int
            or facts_2027.year != 2027 or not isinstance(facts_2028, MissouriDatedOrdinaryInputs)
            or type(facts_2028.year) is not int or facts_2028.year != 2028):
        raise ValueError('Supply a 2027 opening and explicitly dated 2027 and 2028 Missouri facts.')
    first = _settle_missouri_annual(
        forecast.state_chart, tables, opening, facts_2027.income, _owner_proposals(opening, facts_2027),
        first_owner=facts_2027.first_owner, bills_due_cents=facts_2027.bills_due_cents,
        capture_intervals=capture_intervals,
    )
    later_opening = first.next_opening
    second = _settle_missouri_annual(
        forecast, tables, later_opening, facts_2028.income, _owner_proposals(later_opening, facts_2028),
        first_owner=facts_2028.first_owner, bills_due_cents=facts_2028.bills_due_cents,
        capture_intervals=capture_intervals,
    )
    return first, second
