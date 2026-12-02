"""Build a guarded two-year ordered Missouri projection with live budget changes."""

import argparse
from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook

from author_model import author
import input_order
from missouri_ordered_intervals import Span, certify_ordered_intervals, interval_search_cells
from missouri_ordered_review import (
    EDITOR, _FINE_PER_PAYROLL_UNIT, _PAYROLL_UNITS, _STATES, _editor_cells, _entry, _linked_case,
)
from missouri_two_year_worksheet import CALC_2028, CASE_2028, _BASIS_CELLS, _validate_width
from missouri_worksheet import (
    CALC, CASE, SEARCH, _AUTO_LIMIT, _FINE, _INDEXED_FEDERAL, _LIMIT, _LINKED_OPENING, _PER_CENT,
    _calculation_cells, _case_cells, _search_cells,
)
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement, _settle_missouri_annual
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import MissouriFundingInputs
from risk_engine.missouri_ordered_inputs import (
    MissouriOrdered2027Facts, MissouriOrdered2027Settlement, _dollars, _expenses, _integer, _literal, _number, _settle, _tables,
)
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
from risk_engine.missouri_two_years import MissouriDatedOrdinaryInputs, MissouriDatedOwnerFacts, _owner_proposals
from state_policy import WORKBOOK_JURISDICTION_ROW


DETAILS = 'State Details'
SEARCH_2028 = 'MO 2028 Draw Search'


def _later_reference(
    ordered: OrderedInputWorkbook, first: MissouriOrdered2027Settlement, forecast: Missouri2028PolicyForecast,
    access_cap: Decimal,
) -> tuple[MissouriAnnualSettlement, tuple[str, ...]]:
    """Independently price the initial 2028 case from the actual 2027 handoff."""
    editor, opening = ordered.inputs, first.settlement.next_opening
    col = 'DEF'[first.scenario_number - 1]

    def field(row: int, label: str) -> object:
        """Read the same selected scenario's literal for the second year."""
        return _literal(editor, f'{col}{row}', label)

    ages = tuple(owner.age + 1 for owner in opening.owners)
    if max(ages) > 64:
        raise ValueError('Both cash years of the ordered review require owner ages 60 to 64.')
    _integer(field(53, 'Plan through age'), 'Plan through age', ages[0], 125)
    rmd_age = _integer(field(67, 'Required distribution age'), 'Required distribution age', 1, 125)
    if ages[first.traditional_owner - 1] >= rmd_age:
        raise ValueError('This ordered review excludes 2028 required distributions.')
    retirement_age = _integer(field(10, 'Retirement age'), 'Retirement age', 0, 125)
    working = ages[0] < retirement_age
    wages = _dollars(field(12, 'Gross wages'), 'Gross wages') if working else Decimal(0)
    two = len(ages) == 2 and working and field(11, 'Wage earners') == 2
    share = _number(field(126, 'Primary wage share'), 'Primary wage share', largest=1) if two else Decimal(1)
    primary = wages * share
    wages_by_owner = (primary, wages - primary) if len(ages) == 2 else (primary,)
    # The 2027 SSA per-earner cap exceeds the $75,000 cash limit by itself.
    payroll = wages * Decimal('.0765')
    current_budget = 36 if working else 37
    bills = _dollars(field(current_budget, 'Active spending budget'), 'Active spending budget') + _expenses(editor, year=2028)
    owners = tuple(MissouriDatedOwnerFacts(
        owner_number=owner.owner_number,
        accessible_balance=min(owner.balance, access_cap) if owner.owner_number == first.traditional_owner and not working
        else Decimal(0),
        income=replace(draw.income, age=age, federal_ordinary_before_social_security=float(wage)),
    ) for owner, draw, age, wage in zip(
        opening.owners, first.settlement.funding.quote.draws, ages, wages_by_owner, strict=True,
    ))
    income = MissouriFundingInputs(
        ordinary_income=float(wages), payroll_tax=float(payroll), full_year_missouri_resident=True,
        standard_deduction=True, unsupported_items=(),
    )
    dated = MissouriDatedOrdinaryInputs(
        year=2028, income=income, owners=owners, first_owner=first.traditional_owner, bills_due_cents=int(bills.scaleb(2)),
    )
    later = _settle_missouri_annual(
        forecast, _tables(ordered['Tax_Tables']), opening, income, _owner_proposals(opening, dated),
        first_owner=dated.first_owner, bills_due_cents=dated.bills_due_cents,
    )
    first_budget = 36 if ages[0] - 1 < retirement_age else 37
    return later, tuple(f'{col}{row}' for row in sorted({first_budget, current_budget}))


def _source_details(
    editor: Mapping[str, object], first: MissouriOrdered2027Settlement, forecast: Missouri2028PolicyForecast,
    source_chart: Mapping[str, object], budgets: tuple[str, ...], caps: tuple[Decimal, Decimal],
    interval_controls: Mapping[str, int],
) -> dict[str, object]:
    """Record explicit dated bases and gate every fixed source assumption."""
    cpi = forecast.state_chart.assumed_october_2025_cpi
    details = {
        'A1': 'Missouri tax and cash assumptions', 'A2': 'Source workbook SHA-256', 'B2': first.source_sha256,
        'A3': 'Reviewed source facts match', 'A4': 'Reviewed layout and scenario',
        'B4': f'{first.layout_version}, scenario {first.scenario_number}',
        'A5': 'Cash year', 'B5': 2027, 'C5': 2028,
        'A6': 'Federal income schedule', 'B6': 'Published 2027', 'C6': 'Forecast from published 2027',
        'A7': 'Missouri income schedule', 'B7': f'Forecast. 2026 rates and October 2025 CPI-U {cpi}.',
        'C7': 'Holds the 2027 forecast chart and modeled limits.',
        'A8': 'Federal income index', 'B8': 1, 'C8': forecast.federal_index,
        'A9': 'Confirmed maximum access', 'B9': caps[0], 'C9': caps[1],
        'A10': 'Federal payroll', 'B10': '2027 rates and wage cap',
        'C10': 'Held rates. The cash limit is below the 2027 wage cap.',
        'A12': 'Use the prepared scenario and MO on Plan Inputs. Change only the active spending budgets.',
        'A13': 'Draws check every cent up to $25 a year. The closings are before investment returns.',
        'A14': 'Federal source', 'B14': 'https://www.irs.gov/irb/2026-48_IRB',
        'A15': 'State chart basis', 'B15': 'https://dor.mo.gov/forms/MO-1040ES_2026.pdf',
        'A17': 'Worksheet cell', 'B17': 'Captured value', 'C17': 'Matches',
    }
    selected = 'DEF'[first.scenario_number - 1]
    controls = [
        (_entry(address), editor.get(target), False)
        for address, target in input_order.ENTRIES.items()
        if address.startswith((selected, 'B')) or int(address[1:]) in range(75, 83)
        if address not in budgets
    ]
    controls.extend((f"'{CALC}'!{cell}", source_chart[cell], False) for cell in _BASIS_CELLS)
    controls.extend(
        (f"'{CALC_2028}'!{cell}", int(Decimal(source_chart[cell]) * forecast.federal_index)
         if cell in _INDEXED_FEDERAL else source_chart[cell], cell in _INDEXED_FEDERAL)
        for cell in _BASIS_CELLS
    )
    controls.extend((address, details[address], False) for address in ('B8', 'C8', 'B9', 'C9'))
    controls.extend((address, value, False) for address, value in interval_controls.items())
    if interval_controls:
        details['A13'] = 'The draw search uses certified tax intervals. Closings are before investment returns.'
    for row, (ref, value, formula) in enumerate(controls, 18):
        form = f'_xlfn.ISFORMULA({ref})' if formula else f'NOT(_xlfn.ISFORMULA({ref}))'
        if value is None:
            comparison = f'ISBLANK({ref})'
        elif isinstance(value, str):
            comparison = f'EXACT({ref},B{row})'
        else:
            comparison = f'AND(ISNUMBER({ref}),{ref}=B{row})'
        details.update({f'A{row}': ref, f'B{row}': value, f'C{row}': f'=IFERROR(AND({form},{comparison}),FALSE())'})
    budget_checks = [f'AND(NOT(_xlfn.ISFORMULA({ref})),ISNUMBER({ref}),{ref}>=0,{ref}<={_LIMIT},'
                     f'{ref}=ROUND({ref},2))' for ref in map(_entry, budgets)]
    details['B3'] = f'=IFERROR(AND(C18:C{17 + len(controls)},{",".join(budget_checks)}),FALSE())'
    return details


def _sheets(
    first: MissouriOrdered2027Settlement, forecast: Missouri2028PolicyForecast, budgets: tuple[str, ...],
    editor: dict[str, object], caps: tuple[Decimal, Decimal],
    certified: tuple[tuple[Span, ...], tuple[Span, ...]] | None,
) -> dict[str, dict[str, object]]:
    """Assemble two searches in settlement order with exact linked spending and carry."""
    chart = forecast.state_chart
    col = 'DEF'[first.scenario_number - 1]
    select, state = _entry('B4'), _entry(f'{col}{WORKBOOK_JURISDICTION_ROW}')
    raw = f"'{DETAILS}'!B3"
    first_ready = f"'{CASE}'!B22=\"Ready\""
    editor.update({
        'A1': 'Plan Inputs for the Missouri cash projection',
        'A2': 'Choose the prepared scenario and MO. Adjust the active spending budgets to compare cash outcomes.',
        'A3': f'=IF({first_ready},\'{CASE_2028}\'!B22,\'{CASE}\'!B22)',
    })
    sheets = {EDITOR: editor}
    interval_controls = {}
    for is_later, case, calc, search in ((False, CASE, CALC, SEARCH), (True, CASE_2028, CALC_2028, SEARCH_2028)):
        case_ref, prior = f"'{case}'!", f"'{CALC}'!"
        active = f"'{search}'!B3"
        gating = f'AND({raw},{first_ready})' if is_later else raw
        linked = _linked_case(first)
        if is_later:
            linked.update({cell: f'={prior}{ref}' for cell, ref in _LINKED_OPENING.items()})
            linked['C10'] = f'=IF(B5="Joint",{prior}C38,0)'
            linked['B15'] = f"='{DETAILS}'!C8"
        cap = f"'{DETAILS}'!{'C' if is_later else 'B'}9"
        working = f'B10+1<{_entry(f"{col}10")}'
        for column, owner in zip('BC', (1, 2), strict=True):
            linked[column + '13'] = f'=IF(OR({working},B7<>{owner}),0,MIN({cap},{column}12))'
        link_checks = []
        for address, value in linked.items():
            if address in ('B14', 'C14'):
                continue
            if isinstance(value, str) and value.startswith('='):
                expected = value[1:]
                match = (f'EXACT({address},{expected})' if address == 'B5' else
                         f'AND(ISNUMBER({address}),{address}=({expected}))')
                link_checks.append(f'AND(_xlfn.ISFORMULA({address}),{match})')
            else:
                link_checks.append(f'AND(ISNUMBER({address}),{address}={value},NOT(_xlfn.ISFORMULA({address})))')
        linked = {address: f'=IF({gating},{value[1:]},"")' if isinstance(value, str) and value.startswith('=') else value
                  for address, value in linked.items()}
        view = _case_cells(chart, linked, automatic=True, calculation_sheet=calc, search_sheet=search)
        year = 2028 if is_later else 2027
        view.update({
            'A1': f'Missouri cash settlement for {year}', 'A2': 'Live draw selection from the ordered spending budgets.',
            'A3': 'See State Details for the tax basis and the reviewed input limits.',
            'D4': 'Reviewed inputs match',
            'E4': f'=IFERROR(IF({gating},AND({",".join(link_checks)}),FALSE()),FALSE())',
            'A8': 'Tax basis', 'B8': '2027 federal published. Missouri forecast.' if not is_later else '2028 federal and Missouri forecasts.',
            'D14': 'Each candidate draw is checked up to the confirmed accessible amount.',
            'D16': 'Payroll is calculated from the owner wages.',
            'D31': 'This closing carries the next opening before investment returns.',
        })
        if is_later:
            view.update({'A15': 'Federal forecast index', 'D17': 'Cash, tax and unpaid bills come from the 2027 closing.'})
        readiness = f'IF(NOT({first_ready}),"Complete the 2027 review first",' if is_later else ''
        cash = (f'{prior}B34+' if is_later else '') + f'ROUND(SUM({case_ref}B11:C11,{case_ref}B13:C13)*100,0)*{_PER_CENT}'
        basis = _calculation_cells(
            chart, automatic=True, case_sheet=case, opening_sheet=CALC if is_later else None, search_sheet=search,
        )
        basis.update({
            'B2': f'=IFERROR(IF(OR(_xlfn.ISFORMULA({select}),{select}<>{first.scenario_number}),'
                  f'"Choose the prepared scenario {first.scenario_number}",'
                  f'IF(OR(_xlfn.ISFORMULA({state}),NOT(EXACT({state},"MO"))),"Choose MO on Plan Inputs",'
                  f'IF(NOT({raw}),"Review the spending inputs or rebuild for changed facts",'
                  f'{readiness}IF(NOT({case_ref}E4),"Restore the reviewed input links",'
                  f'IF({cash}>{_LIMIT * _FINE},"Available cash exceeds $75,000","Ready"))'
                  f'{")" if is_later else ""}))),"Check the review inputs")',
            'B26': f'=B13*10000000+SUM(B25:C25)+IF({active}="Ready",ROUND({case_ref}B16*{_PAYROLL_UNITS},0),0)'
                   f'*{_FINE_PER_PAYROLL_UNIT}',
        })
        if is_later:
            for address in _INDEXED_FEDERAL:
                basis[address] = f'=IFERROR(ROUND({prior}{address}*\'{DETAILS}\'!C8,0),0)'
        if certified is None:
            steps = _search_cells(case_sheet=case, calculation_sheet=calc)
        else:
            steps, controls = interval_search_cells(case, calc, certified[int(is_later)])
            interval_controls.update({f"'{search}'!{address}": value for address, value in controls.items()})
            view['D14'] = 'The search checks the confirmed range at the current budget.'
        ready = f"'{calc}'!B2=\"Ready\""
        steps['G6'] = f'=IF({ready},ROUND({case_ref}B16*{_PAYROLL_UNITS},0)*{_FINE_PER_PAYROLL_UNIT},0)'
        if is_later:
            steps['H6'] = f'=IF({ready},{prior}B34,0)'
            steps['I6'] = f'=IF({ready},{prior}B35+{prior}C35+ROUND({case_ref}B20*100,0)*{_PER_CENT},0)'
        sheets.update({case: view, calc: basis, search: steps})
    sheets[DETAILS] = _source_details(editor, first, forecast, sheets[CALC], budgets, caps, interval_controls)
    return sheets


def build_missouri_ordered_two_years(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts: MissouriOrdered2027Facts,
    *, access_2028: Decimal, large_range: bool = False,
) -> tuple[MissouriOrdered2027Settlement, MissouriAnnualSettlement]:
    """Build a macro-free projection and return independent starting-case results."""
    if output.suffix != '.xlsx' or not isinstance(forecast, Missouri2028PolicyForecast):
        raise ValueError('Use a separate .xlsx and an explicit 2028 Missouri forecast.')
    if not isinstance(facts, MissouriOrdered2027Facts):
        raise ValueError('Use confirmed owner, tax and account facts for 2027.')
    limit = Decimal(_LIMIT) if large_range else Decimal(_AUTO_LIMIT).scaleb(-2)
    if (not isinstance(access_2028, Decimal) or not access_2028.is_finite()
            or not 0 <= access_2028 <= limit
            or access_2028 != access_2028.quantize(Decimal('.01'))
            or facts.accessible_traditional > limit):
        raise ValueError(f'Confirmed access must be nonnegative whole cents up to ${limit:,.0f} in either year.')
    chart = forecast.state_chart
    if max(chart.base_tax) * _FINE > 2**53 or max(chart.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The Missouri chart exceeds the workbook integer precision.')
    index = forecast.federal_index
    source_chart = _calculation_cells(chart)
    if index != index.quantize(Decimal('.001')) or any(
        Decimal(source_chart[cell]) * index % 1 for cell in _INDEXED_FEDERAL
    ):
        raise ValueError('The 2028 federal index must use at most three decimals and leave all floors in whole cents.')
    payload = source.read_bytes()
    certified = None
    with BytesIO(payload) as content, closing(load_workbook(content, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook)
        first = _settle(ordered, sha256(payload).hexdigest(), chart, facts)
        later, budgets = _later_reference(ordered, first, forecast, access_2028)
        editor = _editor_cells(ordered)
        if large_range:
            tables = _tables(ordered['Tax_Tables'])
            owner = first.settlement.opening.owners[first.traditional_owner - 1]
            col = 'DEF'[first.scenario_number - 1]
            retired_2028 = later.opening.owners[0].age + 1 >= ordered.inputs[f'{col}10'].value
            full_later = min(access_2028, owner.balance) if retired_2028 else Decimal(0)
            certified = (
                certify_ordered_intervals(chart, tables, first.settlement, int(facts.accessible_traditional.scaleb(2))),
                certify_ordered_intervals(forecast, tables, later, int(full_later.scaleb(2))),
            )
    for annual in (first.settlement, later):
        _validate_width(annual)
    sheets = _sheets(first, forecast, budgets, editor, (facts.accessible_traditional, access_2028), certified)
    state_cells = ' '.join(input_order.ENTRIES[f'{col}{WORKBOOK_JURISDICTION_ROW}'] for col in 'DEF')
    author({
        'order': [CASE, CASE_2028, EDITOR, DETAILS, CALC, CALC_2028, SEARCH, SEARCH_2028], 'cells': sheets,
        'column_widths': {CASE: (43, 37, 18, 86), CASE_2028: (43, 37, 18, 86),
                          EDITOR: (52, 23, 16, 20, 20, 20, 92), DETAILS: (51, 72, 64)},
        'list_validations': {EDITOR: ((state_cells, _STATES),)},
    }, output)
    return first, later


def main() -> None:
    """Create a two-year workbook from verified source values and explicit forecasts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--confirmed-facts', type=Path, required=True)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    parser.add_argument('--2028-federal-index', type=Decimal, required=True, dest='federal_index')
    parser.add_argument('--2028-access-limit', type=Decimal, required=True, dest='access_2028')
    parser.add_argument('--large-range', action='store_true')
    args = parser.parse_args()
    data = json.loads(args.confirmed_facts.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        parser.error('Supply a JSON object with the confirmed 2027 facts.')
    data['accessible_traditional'] = Decimal(str(data['accessible_traditional']))
    data['year_end_ages'] = tuple(data['year_end_ages'])
    if 'confirmed_senior_owners' in data:
        data['confirmed_senior_owners'] = tuple(data['confirmed_senior_owners'])
    facts = MissouriOrdered2027Facts(**data)
    chart = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                    assumed_october_2025_cpi=args.october_2025_cpi)
    forecast = Missouri2028PolicyForecast(state_chart=chart, federal_index=args.federal_index)
    build_missouri_ordered_two_years(
        args.source, args.output, forecast, facts, access_2028=args.access_2028, large_range=args.large_range,
    )


if __name__ == '__main__':
    main()
