"""Compile the private Missouri ordered forecast through its last approved cash year."""

import argparse
from collections.abc import Mapping
from decimal import Decimal
import json
from pathlib import Path

from author_model import author
import input_order
from missouri_ordered_horizon import MissouriOrderedHorizon, prepare_missouri_ordered_horizon
from missouri_ordered_review import EDITOR, _STATES
from missouri_ordered_two_years import DETAILS, _sheets, _year_tabs
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts
from risk_engine.missouri_tax_forecast import MissouriForecastCalendar, MissouriIndexedYearPolicy
from state_policy import WORKBOOK_JURISDICTION_ROW


def build_missouri_ordered_horizon_workbook(
    source: Path, output: Path, calendar: MissouriForecastCalendar, facts: MissouriOrdered2027Facts,
    *, access_limits: Mapping[int, Decimal],
) -> MissouriOrderedHorizon:
    """Translate the certified dates and owner ranges into a separate live worksheet case."""
    if output.suffix != '.xlsx' or output.resolve() == source.resolve():
        raise ValueError('Use a separate .xlsx output for the private Missouri forecast.')
    horizon = prepare_missouri_ordered_horizon(source, calendar, facts, access_limits=access_limits)
    active_budgets = {row.budget_cell for row in horizon.years}
    budgets = tuple(address for address, target in input_order.ENTRIES.items() if target in active_budgets)
    sheets = _sheets(
        horizon.initial, calendar.forecast_years, budgets, dict(horizon.editor_cells),
        tuple(row.owner_access_limit for row in horizon.years),
        tuple(row.certified_intervals for row in horizon.years), private_calendar=True,
    )
    cases, calculations, searches = zip(*(_year_tabs(row.year) for row in horizon.years), strict=True)
    widths = {**dict.fromkeys(cases, (43, 37, 18, 86)), EDITOR: (52, 23, 16, 20, 20, 20, 92),
              DETAILS: (51, 72, *(64 for _ in horizon.years[1:]))}
    state_cells = ' '.join(input_order.ENTRIES[f'{col}{WORKBOOK_JURISDICTION_ROW}'] for col in 'DEF')
    author({
        'order': [*cases, EDITOR, DETAILS, *calculations, *searches],
        'cells': sheets, 'column_widths': widths, 'list_validations': {EDITOR: ((state_cells, _STATES),)},
    }, output)
    return horizon


def main() -> None:
    """Build a private case using explicit calendar and owner facts in local JSON files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--confirmed-facts', type=Path, required=True)
    parser.add_argument('--forecast-calendar', type=Path, required=True)
    args = parser.parse_args()
    try:
        data = json.loads(args.confirmed_facts.read_text(encoding='utf-8'))
        data['accessible_traditional'] = Decimal(str(data['accessible_traditional']))
        data['year_end_ages'] = tuple(data['year_end_ages'])
        if 'confirmed_senior_owners' in data:
            data['confirmed_senior_owners'] = tuple(data['confirmed_senior_owners'])
        facts = MissouriOrdered2027Facts(**data)
        schedule = json.loads(args.forecast_calendar.read_text(encoding='utf-8'))
        chart = MissouriBracketForecast(
            year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
            assumed_october_2025_cpi=Decimal(str(schedule['october_2025_cpi_u'])),
        )
        policies = tuple(MissouriIndexedYearPolicy(
            state_chart=chart, year=int(year), federal_source_year=schedule['federal_source_year'],
            federal_index=Decimal(str(index)),
        ) for year, index in sorted(schedule['cumulative_indices'].items()))
        limits = {int(year): Decimal(str(amount)) for year, amount in schedule['future_access_limits'].items()}
        calendar = MissouriForecastCalendar(state_chart=chart, forecast_years=policies)
        build_missouri_ordered_horizon_workbook(args.source, args.output, calendar, facts, access_limits=limits)
    except (ArithmeticError, AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
