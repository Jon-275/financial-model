"""Carry the selected age-65 cash review into the explicit 2029 tax forecast."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_age65_intervals import MissouriAge65DrawCertificate
from missouri_ordered_age65 import _cash_amount
from missouri_ordered_intervals import Span, _ordered_interval_pricing
from missouri_ordered_two_years import _later_reference, _require_federal_cent_floors
from missouri_two_year_worksheet import _validate_width
from missouri_worksheet import _LIMIT, _calculation_cells
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Settlement, _expenses, _integer, _literal, _tables
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast, MissouriAgedYearPolicy, MissouriIndexedForecast
from risk_engine.tax import TaxTables


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2029Age65Facts:
    """Confirm year-end tax ages and each filer's separate 2029 healthcare cost."""

    year: int
    year_end_ages: tuple[int, ...]
    healthcare_by_owner: tuple[Decimal, ...]
    age_and_healthcare_confirmed: bool

    def __post_init__(self) -> None:
        """Require actual ages and separately confirmed nominal costs in filer order."""
        if (type(self.year) is not int or self.year != 2029 or not isinstance(self.year_end_ages, tuple)
                or not 1 <= len(self.year_end_ages) <= 2 or any(type(age) is not int or not 60 <= age <= 66
                                                               for age in self.year_end_ages)
                or max(self.year_end_ages) < 65 or not isinstance(self.healthcare_by_owner, tuple)
                or len(self.healthcare_by_owner) != len(self.year_end_ages)
                or any(not _cash_amount(cost) for cost in self.healthcare_by_owner)
                or self.age_and_healthcare_confirmed is not True):
            raise ValueError('Confirm actual 2029 tax ages and separate healthcare costs for every owner in filer order.')


@dataclass(frozen=True, slots=True)
class MissouriAge65Followup:
    """Keep the newly selected 2028 opening carry with the independent 2029 result."""

    previous_2028: MissouriAnnualSettlement
    annual_2029: MissouriAnnualSettlement
    certified_capacity_cents: int
    intervals: tuple[Span, ...]
    dated_expense: Decimal


def settle_missouri_age65_followup(
    source: Path, previous: MissouriAge65DrawCertificate, forecast: Missouri2029PolicyForecast,
    facts: Missouri2029Age65Facts, *, access_2029: Decimal, retirement_spending: Decimal | None = None,
) -> MissouriAge65Followup:
    """Resettle the original plan's 2028 and 2029 cash using a shared dated budget."""
    if (not isinstance(previous, MissouriAge65DrawCertificate) or not isinstance(forecast, Missouri2029PolicyForecast)
            or forecast.prior != previous.review.policy or not isinstance(facts, Missouri2029Age65Facts)):
        raise ValueError('Supply the original age-65 receipt and its matching 2029 forecast and dated healthcare.')
    if not _cash_amount(access_2029) or (retirement_spending is not None and not _cash_amount(retirement_spending)):
        raise ValueError('Use whole-cent 2029 access and retirement spending up to $75,000.')
    _require_federal_cent_floors(_calculation_cells(forecast.state_chart), (forecast,))
    payload = source.read_bytes()
    first, initial = previous.review.first, previous.review.second
    if sha256(payload).hexdigest() != first.source_sha256:
        raise ValueError('Use the exact ordered source of the 2028 age-65 receipt.')
    col = 'DEF'[first.scenario_number - 1]
    ages_2027 = first.settlement.next_opening.owners
    seniors = tuple(owner for owner, age in enumerate(facts.year_end_ages, 1) if age >= 65)
    healthcare = sum(facts.healthcare_by_owner, Decimal(0))
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook, expected_layout=first.layout_version)
        retirement = _integer(_literal(ordered.inputs, f'{col}10', 'Retirement age'), 'Retirement age', 0, 125)
        age = ages_2027[0].age
        is_joint = initial.opening.filing == 'MFJ'
        if not (age < retirement and ((retirement == age + 1) if is_joint else (retirement > age + 2))):
            raise ValueError('Use a Joint plan entering retirement in 2028 or a Single plan still working through 2029.')
        if not is_joint and (access_2029 or retirement_spending is not None):
            raise ValueError('Only the retiring Joint review admits changed spending or account access.')
        previous_bills = Decimal(initial.bills_due_cents - previous.healthcare_cents).scaleb(-2)
        if retirement_spending is not None:
            previous_bills = retirement_spending + _expenses(ordered.inputs, year=2028)
        selected = previous.settle(previous_bills)
        annual, _ = _later_reference(
            ordered, first, forecast, access_2029, prior=selected, senior_owners=seniors,
            additional_healthcare=healthcare, confirmed_ages=facts.year_end_ages, other_bills=retirement_spending,
        )
        dated_expense = _expenses(ordered.inputs, year=2029)
        cents, spans = certify_aged_access(
            first, annual, forecast, _tables(ordered['Tax_Tables']), access_2029, seniors,
        )
    return MissouriAge65Followup(selected, annual, cents, spans, dated_expense)


def certify_aged_access(
    first: MissouriOrdered2027Settlement, annual: MissouriAnnualSettlement, policy: MissouriIndexedForecast,
    tables: TaxTables, access: Decimal, seniors: tuple[int, ...],
) -> tuple[int, tuple[Span, ...]]:
    """Verify cash width and certify enough of the original balance for live reselection."""
    owner = first.traditional_owner - 1
    capacity = min(access, first.settlement.opening.owners[owner].balance)
    cents = int(capacity.scaleb(2))
    pricing = _ordered_interval_pricing(policy, tables, annual, cents, confirmed_senior_owners=seniors)
    opening = annual.opening
    actual_access = min(opening.owners[owner].balance, access)
    reachable = int(actual_access.scaleb(2)) if isinstance(policy, MissouriAgedYearPolicy) else cents
    maximum_tax = max(pricing.quote(min(hi, reachable)).cash_tax_due for lo, hi in pricing.spans if lo <= reachable)
    _validate_width(annual)
    if max(opening.cash + Decimal(annual.ordinary_income_cents).scaleb(-2) + actual_access,
           opening.tax_payable + opening.bills_payable + Decimal(annual.bills_due_cents).scaleb(-2) + maximum_tax) > _LIMIT:
        raise ValueError(f'Keep all eligible {policy.year} cash and obligations within $75,000.')
    return cents, pricing.spans
