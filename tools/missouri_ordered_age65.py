"""Settle a private age-65 transition using confirmed tax and healthcare facts."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_ordered_two_years import _later_reference, _require_federal_cent_floors
from missouri_two_year_worksheet import _validate_width
from missouri_worksheet import _calculation_cells, _LIMIT
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts, MissouriOrdered2027Settlement, _settle
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast


def _cash_amount(amount: Decimal) -> bool:
    """Check that a confirmed cost or limit fits the ordered cash precision."""
    return (isinstance(amount, Decimal) and amount.is_finite() and 0 <= amount <= _LIMIT
            and amount == amount.quantize(Decimal('.01')))


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2028OwnerHealthcare:
    """Confirm an owner's exact nominal cash obligation and senior tax eligibility."""

    owner_number: int
    cash_cost: Decimal
    confirmed_senior_deduction: bool

    def __post_init__(self) -> None:
        """Require a real owner number and an explicit healthcare amount, including zero."""
        if type(self.owner_number) is not int or self.owner_number not in (1, 2):
            raise ValueError('Name the actual owner of each confirmed 2028 healthcare amount.')
        if not _cash_amount(self.cash_cost):
            raise ValueError('Confirm each owner’s 2028 healthcare cash cost in whole cents through $75,000.')
        if type(self.confirmed_senior_deduction) is not bool:
            raise ValueError('Confirm each owner’s 2028 federal senior deduction eligibility.')


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2028Age65Facts:
    """Name the exact cash year, owner facts and confirmation that spending is separate."""

    year: int
    owners: tuple[Missouri2028OwnerHealthcare, ...]
    year_end_tax_ages_confirmed: bool
    healthcare_outside_other_bills: bool

    def __post_init__(self) -> None:
        """Require complete dated tax facts and prevent double-counting healthcare."""
        if type(self.year) is not int or self.year != 2028:
            raise ValueError('Confirm the owner facts and healthcare for the 2028 transition.')
        if (not isinstance(self.owners, tuple) or len(self.owners) not in (1, 2)
                or any(not isinstance(owner, Missouri2028OwnerHealthcare) for owner in self.owners)
                or tuple(owner.owner_number for owner in self.owners) != (1, 2)[:len(self.owners)]):
            raise ValueError('Confirm one 2028 healthcare amount for each owner in filer order.')
        if self.year_end_tax_ages_confirmed is not True:
            raise ValueError('Confirm actual federal tax ages. This review excludes the January 1 age convention.')
        if self.healthcare_outside_other_bills is not True:
            raise ValueError('Confirm the separate 2028 healthcare costs are outside plan spending and one-time bills.')


@dataclass(frozen=True, slots=True)
class MissouriOrderedAge65Transition:
    """Record the forecast, owner healthcare and actual before-and-after settlements."""

    policy: Missouri2028PolicyForecast
    first: MissouriOrdered2027Settlement
    facts_2028: Missouri2028Age65Facts
    second: MissouriAnnualSettlement


def settle_missouri_ordered_age65(
    source: str | Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal, expected_layout: str | None = None,
) -> MissouriOrderedAge65Transition:
    """Carry the exact 2027 close into the first confirmed senior year before returns."""
    if not isinstance(forecast, Missouri2028PolicyForecast):
        raise ValueError('Supply the separate 2028 policy, with its federal index and named Missouri chart.')
    if not isinstance(facts_2027, MissouriOrdered2027Facts) or not isinstance(facts_2028, Missouri2028Age65Facts):
        raise ValueError('Supply reviewed ordered facts for 2027 and dated age-65 transition facts for 2028.')
    if facts_2027.confirmed_senior_owners or max(facts_2027.year_end_ages) != 64:
        raise ValueError('The first senior owner must turn 65 in 2028 after closing 2027 under age 65.')
    if not _cash_amount(facts_2027.accessible_traditional) or not _cash_amount(access_2028):
        raise ValueError('Confirm each year’s owner access limit in whole cents through $75,000.')
    seniors = tuple(owner.owner_number for owner in facts_2028.owners if owner.confirmed_senior_deduction)
    expected = tuple(number for number, age in enumerate(facts_2027.year_end_ages, 1) if age == 64)
    if len(facts_2028.owners) != len(facts_2027.year_end_ages) or seniors != expected:
        raise ValueError('Confirm the 2028 costs for each owner and eligibility for exactly the owners turning 65.')
    chart = forecast.state_chart
    _require_federal_cent_floors(_calculation_cells(chart), (forecast,))
    payload = Path(source).read_bytes()
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook, expected_layout=expected_layout)
        first = _settle(ordered, sha256(payload).hexdigest(), chart, facts_2027)
        _validate_width(first.settlement)
        cost = sum((owner.cash_cost for owner in facts_2028.owners), Decimal(0))
        second, _ = _later_reference(
            ordered, first, forecast, access_2028, senior_owners=seniors, additional_healthcare=cost,
        )
        _validate_width(second)
    return MissouriOrderedAge65Transition(forecast, first, facts_2028, second)
