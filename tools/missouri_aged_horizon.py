"""Settle the guarded annual Missouri owner continuity through 2031."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_age65_followup import (
    Missouri2029Age65Facts, MissouriAge65Followup, certify_aged_access, settle_missouri_age65_followup,
)
from missouri_age65_intervals import MissouriAge65DrawCertificate
from missouri_ordered_age65 import _cash_amount
from missouri_ordered_intervals import Span
from missouri_ordered_two_years import _later_reference, _require_federal_cent_floors
from missouri_worksheet import _calculation_cells
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_ordered_inputs import _expenses, _integer, _literal, _tables
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast, MissouriAgedYearPolicy


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriAgedYearInputs:
    """Confirm the owner ages, account access and separate nominal healthcare for this year."""

    policy: MissouriAgedYearPolicy
    year_end_ages: tuple[int, ...]
    healthcare_by_owner: tuple[Decimal, ...]
    access: Decimal
    facts_confirmed: bool

    def __post_init__(self) -> None:
        """Refuse missing or unreviewed dated owner facts and fractional-cent amounts."""
        ages, costs = self.year_end_ages, self.healthcare_by_owner
        if (not isinstance(self.policy, MissouriAgedYearPolicy) or not isinstance(ages, tuple)
                or not 1 <= len(ages) <= 2 or any(type(age) is not int or not 60 <= age <= 68 for age in ages)
                or max(ages) < 65 or not isinstance(costs, tuple) or len(costs) != len(ages)
                or any(not _cash_amount(cost) for cost in costs) or not _cash_amount(self.access)
                or self.facts_confirmed is not True):
            raise ValueError('Confirm reviewed tax ages, healthcare costs and account access for each aged forecast year.')


@dataclass(frozen=True, slots=True)
class MissouriAgedYear:
    """Carry the exact settled year and certificate inputs to the worksheet."""

    annual: MissouriAnnualSettlement
    certified_capacity_cents: int
    intervals: tuple[Span, ...]
    dated_expense: Decimal


@dataclass(frozen=True, slots=True)
class MissouriAgedHorizon:
    """Retain the independently settled early years and both admitted continuations."""

    review_2029: MissouriAge65Followup
    later_years: tuple[MissouriAgedYear, ...]


def settle_missouri_aged_horizon(
    source: Path, original: MissouriAge65DrawCertificate, forecast_2029: Missouri2029PolicyForecast,
    facts_2029: Missouri2029Age65Facts, dated: tuple[MissouriAgedYearInputs, ...], *,
    access_2029: Decimal, retirement_spending: Decimal | None = None,
) -> MissouriAgedHorizon:
    """Reselect the verified 2028 and 2029 years and settle 2030 and 2031 in order."""
    if (not isinstance(dated, tuple) or any(not isinstance(row, MissouriAgedYearInputs) for row in dated)
            or tuple(row.policy.year for row in dated) != (2030, 2031)):
        raise ValueError('Supply the 2030 and 2031 aged forecasts with no gaps or duplicates.')
    earlier = settle_missouri_age65_followup(
        source, original, forecast_2029, facts_2029, access_2029=access_2029, retirement_spending=retirement_spending,
    )
    state, policy_2030, policy_2031 = forecast_2029.state_chart, *(item.policy for item in dated)
    if (state != policy_2030.state_chart or state != policy_2031.state_chart
            or not forecast_2029.federal_index <= policy_2030.federal_index <= policy_2031.federal_index):
        raise ValueError('Keep the same nominal state basis and nondecreasing dated federal index.')
    _require_federal_cent_floors(_calculation_cells(state), (policy_2030, policy_2031))
    payload = source.read_bytes()
    first = original.review.first
    if sha256(payload).hexdigest() != first.source_sha256:
        raise ValueError('Use the exact ordered source of the approved age-65 review.')
    column = 'DEF'[first.scenario_number - 1]
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook, expected_layout=first.layout_version)
        tables = _tables(ordered['Tax_Tables'])
        retirement = _integer(_literal(ordered.inputs, f'{column}10', 'Retirement age'), 'Retirement age', 0, 125)
        previous = earlier.annual_2029
        if previous.opening.filing == 'Single' and (any(row.access for row in dated) or retirement <= dated[-1].year_end_ages[0]):
            raise ValueError('The working Single continuation requires working through 2031 with zero draws.')
        years = []
        for facts in dated:
            seniors = tuple(owner for owner, age in enumerate(facts.year_end_ages, 1) if age >= 65)
            annual, _ = _later_reference(
                ordered, first, facts.policy, facts.access, prior=previous, senior_owners=seniors,
                additional_healthcare=sum(facts.healthcare_by_owner, Decimal(0)),
                confirmed_ages=facts.year_end_ages, other_bills=retirement_spending,
            )
            capacity, spans = certify_aged_access(first, annual, facts.policy, tables, facts.access, seniors)
            years.append(MissouriAgedYear(annual, capacity, spans, _expenses(ordered.inputs, year=facts.policy.year)))
            previous = annual
    return MissouriAgedHorizon(earlier, tuple(years))
