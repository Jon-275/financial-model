"""Prepare private, dated Missouri case data for an ordered workbook compiler."""

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import MappingProxyType

from openpyxl import load_workbook

import input_order
from missouri_ordered_intervals import Span, certify_ordered_intervals
from missouri_ordered_review import _editor_cells
from missouri_ordered_two_years import _later_reference, _require_federal_cent_floors
from missouri_two_year_worksheet import _validate_width
from missouri_worksheet import _calculation_cells, _FINE, _LIMIT
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_bracket_forecast import MissouriBracketForecast
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts, MissouriOrdered2027Settlement, _settle, _tables
from risk_engine.missouri_tax_forecast import MissouriForecastCalendar


@dataclass(frozen=True, slots=True)
class MissouriOrderedHorizonYear:
    """Give the compiler one dated use of the held chart, budget and certified range."""

    year: int
    federal_source_year: int
    federal_index: Decimal
    federal_published: bool
    state_chart_year: int
    state_rate_source_year: int
    state_limits_basis_year: int
    budget_cell: str
    owner_access_limit: Decimal
    certified_intervals: tuple[Span, ...]
    settlement: MissouriAnnualSettlement


@dataclass(frozen=True, slots=True)
class MissouriOrderedHorizon:
    """Bind the immutable annual handoffs and physical entries to the actual source bytes."""

    source_sha256: str
    layout_version: str
    scenario_number: int
    traditional_owner: int
    state_chart: MissouriBracketForecast
    physical_entries: Mapping[str, object]
    years: tuple[MissouriOrderedHorizonYear, ...]
    initial: MissouriOrdered2027Settlement
    editor_cells: Mapping[str, object]


def _confirmed_limits(
    calendar: MissouriForecastCalendar, facts: MissouriOrdered2027Facts, limits: Mapping[int, Decimal],
) -> tuple[Decimal, ...]:
    """Require an independent, explicit owner access limit for each future cash year."""
    years = tuple(policy.year for policy in calendar.forecast_years)
    if (not isinstance(limits, Mapping) or any(type(year) is not int for year in limits)
            or set(limits) != set(years)):
        raise ValueError('Confirm an owner access limit for every forecast year and only those years.')
    ordered = (facts.accessible_traditional, *(limits[year] for year in years))
    if any(not isinstance(amount, Decimal) or not amount.is_finite() or not 0 <= amount <= _LIMIT
           or amount != amount.quantize(Decimal('.01')) for amount in ordered):
        raise ValueError('Confirmed access must be whole cents from zero through $75,000 each year.')
    return ordered


def prepare_missouri_ordered_horizon(
    source: str | Path, calendar: MissouriForecastCalendar, facts: MissouriOrdered2027Facts,
    *, access_limits: Mapping[int, Decimal],
) -> MissouriOrderedHorizon:
    """Read an ordered plan and certify each admitted prior-to-current year transition."""
    if not isinstance(calendar, MissouriForecastCalendar) or not isinstance(facts, MissouriOrdered2027Facts):
        raise ValueError('Supply a dated Missouri calendar and the confirmed 2027 owner and tax facts.')
    if max(facts.year_end_ages) + len(calendar.forecast_years) > 64:
        raise ValueError('The ordered forecast requires owner ages 60 to 64 throughout the horizon.')
    caps = _confirmed_limits(calendar, facts, access_limits)
    chart = calendar.state_chart
    if max(chart.base_tax) * _FINE > 2**53 or max(chart.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The Missouri chart exceeds the workbook integer precision.')
    _require_federal_cent_floors(_calculation_cells(chart), calendar.forecast_years)
    payload = Path(source).read_bytes()
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook)
        first = _settle(ordered, sha256(payload).hexdigest(), chart, facts)
        copied = _editor_cells(ordered)
        entries = MappingProxyType({address: copied.get(address) for address in input_order.ENTRIES.values()})
        col = 'DEF'[first.scenario_number - 1]
        retirement_age = ordered.inputs[f'{col}10'].value
        starting_balance = first.settlement.opening.owners[first.traditional_owner - 1].balance
        tables = _tables(ordered['Tax_Tables'])
        annual = first.settlement
        rows = []
        for policy, cap in zip((chart, *calendar.forecast_years), caps, strict=True):
            published = isinstance(policy, MissouriBracketForecast)
            if not published:
                annual, _ = _later_reference(ordered, first, policy, cap, prior=annual)
            _validate_width(annual)
            working = annual.opening.owners[0].age + 1 < retirement_age
            authorized = min(cap, starting_balance) if not working else Decimal(0)
            rows.append(MissouriOrderedHorizonYear(
                year=annual.opening.year, federal_source_year=2027 if published else policy.federal_source_year,
                federal_index=Decimal(1) if published else policy.federal_index, federal_published=published,
                state_chart_year=chart.year, state_rate_source_year=chart.rate_basis_year,
                state_limits_basis_year=2026 if published else policy.state_limits_basis_year,
                budget_cell=input_order.ENTRIES[f'{col}{36 if working else 37}'], owner_access_limit=cap,
                certified_intervals=certify_ordered_intervals(policy, tables, annual, int(authorized.scaleb(2))),
                settlement=annual,
            ))
    return MissouriOrderedHorizon(
        first.source_sha256, first.layout_version, first.scenario_number, first.traditional_owner, chart, entries, tuple(rows),
        first, MappingProxyType(copied),
    )
