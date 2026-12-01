"""Build a guarded dated ordered Missouri projection with live budget changes."""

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
from openpyxl.utils import get_column_letter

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
from native_balance_checks import _on_another_sheet
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualSettlement, _settle_missouri_annual
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import MissouriFundingInputs
from risk_engine.missouri_ordered_inputs import (
    MissouriOrdered2027Facts, MissouriOrdered2027Settlement, _dollars, _expenses, _integer, _literal, _number, _settle, _tables,
)
from risk_engine.missouri_tax_forecast import (
    Missouri2028PolicyForecast, Missouri2029PolicyForecast, MissouriAgedYearPolicy, MissouriIndexedForecast,
)
from risk_engine.missouri_two_years import MissouriDatedOrdinaryInputs, MissouriDatedOwnerFacts, _owner_proposals
from state_policy import WORKBOOK_JURISDICTION_ROW


DETAILS = 'State Details'
SEARCH_2028 = 'MO 2028 Draw Search'
CASE_2029 = 'Missouri 2029'
CALC_2029 = 'MO 2029 Calculation'
SEARCH_2029 = 'MO 2029 Draw Search'


def _later_reference(
    ordered: OrderedInputWorkbook, first: MissouriOrdered2027Settlement, forecast: MissouriIndexedForecast,
    access_cap: Decimal, *, prior: MissouriAnnualSettlement | None = None,
    senior_owners: tuple[int, ...] = (), additional_healthcare: Decimal = Decimal(0),
    confirmed_ages: tuple[int, ...] = (), other_bills: Decimal | None = None,
) -> tuple[MissouriAnnualSettlement, tuple[str, ...]]:
    """Independently price a forecast from the previous year's actual handoff."""
    previous = first.settlement if prior is None else prior
    editor, opening = ordered.inputs, previous.next_opening
    col = 'DEF'[first.scenario_number - 1]

    def field(row: int, label: str) -> object:
        """Read the same selected scenario's literal for the current forecast year."""
        return _literal(editor, f'{col}{row}', label)

    ages = tuple(owner.age + 1 for owner in opening.owners)
    if confirmed_ages:
        aged = tuple(owner.owner_number for owner, age in zip(opening.owners, ages, strict=True) if age >= 65)
        limit = 68 if isinstance(forecast, MissouriAgedYearPolicy) else 66
        if (not isinstance(forecast, (Missouri2029PolicyForecast, MissouriAgedYearPolicy))
                or previous.opening.year != forecast.year - 1 or ages != confirmed_ages
                or not aged or aged != senior_owners or max(ages) > limit):
            raise ValueError(f'Confirm the actual {forecast.year} tax ages and carry the selected {forecast.year - 1} close.')
    elif senior_owners:
        turning_65 = tuple(owner.owner_number for owner in opening.owners if owner.age == 64)
        if (not isinstance(forecast, Missouri2028PolicyForecast) or prior is not None
                or max(ages) != 65 or turning_65 != senior_owners):
            raise ValueError('Confirm the actual owners turning 65 in the separately approved 2028 transition.')
    elif max(ages) > 64:
        raise ValueError('The ordered review requires owner ages 60 to 64 in every modeled year.')
    elif additional_healthcare:
        raise ValueError('Supply separate healthcare costs only with the approved 2028 age-65 transition.')
    if other_bills is not None and not confirmed_ages:
        raise ValueError('Supply a different budget only for the separately confirmed aged continuation.')
    _integer(field(53, 'Plan through age'), 'Plan through age', ages[0], 125)
    rmd_age = _integer(field(67, 'Required distribution age'), 'Required distribution age', 1, 125)
    if ages[first.traditional_owner - 1] >= rmd_age:
        raise ValueError(f'This ordered review excludes {forecast.year} required distributions.')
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
    scheduled = (_dollars(field(current_budget, 'Active spending budget'), 'Active spending budget')
                 if other_bills is None else other_bills)
    bills = scheduled + _expenses(editor, year=forecast.year) + additional_healthcare
    owners = tuple(MissouriDatedOwnerFacts(
        owner_number=owner.owner_number,
        accessible_balance=min(owner.balance, access_cap) if owner.owner_number == first.traditional_owner and not working
        else Decimal(0),
        income=replace(draw.income, age=age, federal_ordinary_before_social_security=float(wage)),
    ) for owner, draw, age, wage in zip(
        opening.owners, previous.funding.quote.draws, ages, wages_by_owner, strict=True,
    ))
    income = MissouriFundingInputs(
        ordinary_income=float(wages), payroll_tax=float(payroll), full_year_missouri_resident=True,
        standard_deduction=True, unsupported_items=(), confirmed_senior_owners=senior_owners,
    )
    dated = MissouriDatedOrdinaryInputs(
        year=forecast.year, income=income, owners=owners, first_owner=first.traditional_owner, bills_due_cents=int(bills.scaleb(2)),
    )
    later = _settle_missouri_annual(
        forecast, _tables(ordered['Tax_Tables']), opening, income, _owner_proposals(opening, dated),
        first_owner=dated.first_owner, bills_due_cents=dated.bills_due_cents,
    )
    first_budget = 36 if ages[0] - 1 < retirement_age else 37
    return later, tuple(f'{col}{row}' for row in sorted({first_budget, current_budget}))


def _require_federal_cent_floors(source_chart: Mapping[str, object], forecasts: tuple[MissouriIndexedForecast, ...]) -> None:
    """Require that every indexed federal threshold fits the worksheet's whole-cent units."""
    for policy in forecasts:
        index = policy.federal_index
        if index != index.quantize(Decimal('.001')) or any(
            Decimal(source_chart[cell]) * index % 1 for cell in _INDEXED_FEDERAL
        ):
            raise ValueError(f'The {policy.year} federal index must use at most three decimals and leave all floors in whole cents.')


def _source_details(
    editor: Mapping[str, object], first: MissouriOrdered2027Settlement, forecasts: tuple[MissouriIndexedForecast, ...],
    source_chart: Mapping[str, object], budgets: tuple[str, ...], caps: tuple[Decimal, ...],
    interval_controls: Mapping[str, int], *, private_calendar: bool,
) -> dict[str, object]:
    """Record explicit dated bases and gate every fixed source assumption."""
    forecast = forecasts[0]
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
    for offset, policy in enumerate(forecasts[1:], 3):
        column = get_column_letter(offset + 1)
        details.update({
            'A8': 'Federal index from 2027',
            f'{column}5': policy.year, f'{column}6': 'Forecast from published 2027',
            f'{column}7': 'Holds the same nominal Missouri chart and limits.',
            f'{column}8': policy.federal_index, f'{column}9': caps[offset - 1],
            f'{column}10': 'Held rates. Cash stays below the 2027 wage cap.',
        })
    selected = 'DEF'[first.scenario_number - 1]
    controls = [
        (_entry(address), editor.get(target), False)
        for address, target in input_order.ENTRIES.items()
        if address.startswith((selected, 'B')) or int(address[1:]) in range(75, 83)
        if address not in budgets
    ]
    controls.extend((f"'{CALC}'!{cell}", source_chart[cell], False) for cell in _BASIS_CELLS)
    for policy in forecasts:
        calc, index = f'MO {policy.year} Calculation', policy.federal_index
        controls.extend(
            (f"'{calc}'!{cell}", int(Decimal(source_chart[cell]) * index)
             if cell in _INDEXED_FEDERAL else source_chart[cell], cell in _INDEXED_FEDERAL)
            for cell in _BASIS_CELLS
        )
    later_controls = (f'{get_column_letter(offset)}{row}' for offset in range(4, 3 + len(forecasts)) for row in (8, 9))
    controls.extend((address, details[address], False) for address in ('B8', 'C8', 'B9', 'C9', *later_controls))
    controls.extend((address, value, False) for address, value in interval_controls.items())
    if interval_controls:
        details['A13'] = 'The draw search uses certified tax intervals. Closings are before investment returns.'
    if private_calendar:
        details.update({
            'A1': 'Private Missouri forecast assumptions',
            'A8': 'Federal index from 2027',
            'A11': 'Ages 60–64. Single or Joint. Wages and one confirmed traditional retirement account.',
        })
        provenance = (f'{get_column_letter(column)}{row}' for column in range(2, len(forecasts) + 3)
                      for row in (5, 6, 7, 10))
        controls.extend((address, details[address], False) for address in ('B2', 'B4', *provenance))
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


def _year_tabs(year: int) -> tuple[str, str, str]:
    """Return the existing first-year names and the standard dated forecast tab names."""
    return (CASE, CALC, SEARCH) if year == 2027 else (f'Missouri {year}', f'MO {year} Calculation', f'MO {year} Draw Search')


def _sheets(
    first: MissouriOrdered2027Settlement, forecasts: tuple[MissouriIndexedForecast, ...], budgets: tuple[str, ...],
    editor: dict[str, object], caps: tuple[Decimal, ...], certified: tuple[tuple[Span, ...], ...] | None,
    *, private_calendar: bool = False,
) -> dict[str, dict[str, object]]:
    """Assemble the searches in settlement order with exact linked spending and carry."""
    chart = forecasts[0].state_chart
    col = 'DEF'[first.scenario_number - 1]
    select, state = _entry('B4'), _entry(f'{col}{WORKBOOK_JURISDICTION_ROW}')
    raw = f"'{DETAILS}'!B3"
    first_ready = f"'{CASE}'!B22=\"Ready\""
    editor_status = f"'{CASE_2028}'!B22"
    inputs_by_year = tuple((year, *_year_tabs(year)) for year in (2027, *(policy.year for policy in forecasts)))
    if private_calendar:
        editor_status = f"'{inputs_by_year[-1][1]}'!B22"
        for _, case, _, _ in reversed(inputs_by_year[1:-1]):
            check = f"'{case}'!B22"
            editor_status = f'IF({check}="Ready",{editor_status},{check})'
    elif len(forecasts) == 2:
        editor_status = f'IF(\'{CASE_2028}\'!B22="Ready",\'{CASE_2029}\'!B22,\'{CASE_2028}\'!B22)'
    editor.update({
        'A1': 'Plan Inputs for the Missouri cash projection',
        'A2': 'Choose the prepared scenario and MO. Adjust the active spending budgets to compare cash outcomes.',
        'A3': f'=IF({first_ready},{editor_status},\'{CASE}\'!B22)',
    })
    if private_calendar:
        editor.update({
            'A1': f'Private Missouri cash review, 2027–{forecasts[-1].year}',
            'A2': 'Ages 60–64. Single or Joint. Use the prepared scenario and edit only the active spending budgets.',
            f"A{input_order.HEADINGS['Review your plan'] + 1}":
                f'Open the Missouri tabs in year order, 2027 through {forecasts[-1].year}.',
        })
    sheets = {EDITOR: editor}
    interval_controls = {}
    for offset, (year, case, calc, search) in enumerate(inputs_by_year):
        is_later = offset > 0
        prior_year, prior_case, prior_calc, _ = inputs_by_year[max(0, offset - 1)]
        case_ref, prior = f"'{case}'!", f"'{prior_calc}'!"
        prior_ready = f"'{prior_case}'!B22=\"Ready\""
        detail_column = get_column_letter(offset + 2)
        active = f"'{search}'!B3"
        gating = f'AND({raw},{prior_ready})' if is_later else raw
        linked = _linked_case(first)
        if is_later:
            linked.update({cell: f'={prior}{ref}' for cell, ref in _LINKED_OPENING.items()})
            linked['C10'] = f'=IF(B5="Joint",{prior}C38,0)'
            linked['B15'] = f"='{DETAILS}'!{detail_column}8"
        cap = f"'{DETAILS}'!{detail_column}9"
        working = f'B10+1<{_entry(f"{col}10")}'
        for column, owner in zip('BC', (1, 2), strict=True):
            linked[column + '13'] = f'=IF(OR({working},B7<>{owner}),0,MIN({cap},{column}12))'
        input_checks = []
        for address, value in linked.items():
            if address in ('B14', 'C14'):
                continue
            ref = f'{case_ref}{address}'
            if isinstance(value, str) and value.startswith('='):
                formula_check = f'_xlfn.ISFORMULA({ref})'
                if private_calendar:
                    expected = _on_another_sheet(value, f"'{case}'")
                    formula_check = f'AND({formula_check},{ref}=({expected}))'
                input_checks.append(formula_check)
            else:
                input_checks.append(f'AND(ISNUMBER({ref}),{ref}={value},NOT(_xlfn.ISFORMULA({ref})))')
        if is_later and not private_calendar:
            input_checks.extend(f'{case_ref}{cell}={prior}{ref}' for cell, ref in _LINKED_OPENING.items() if cell != 'C10')
            input_checks.append(f'IF({case_ref}B5="Joint",{case_ref}C10={prior}C38,{case_ref}C10=0)')
        linked = {address: f'=IF({gating},{value[1:]},"")' if isinstance(value, str) and value.startswith('=') else value
                  for address, value in linked.items()}
        view = _case_cells(chart, linked, automatic=True, calculation_sheet=calc, search_sheet=search)
        view.update({
            'A1': f'Missouri cash settlement for {year}', 'A2': 'Live draw selection from the ordered spending budgets.',
            'A3': 'See State Details for the tax basis and the reviewed input limits.',
            'A8': 'Tax basis', 'B8': '2027 federal published. Missouri forecast.' if not is_later else
            f'{year} federal and Missouri forecasts.',
            'D14': 'Each candidate draw is checked up to the confirmed accessible amount.',
            'D16': 'Payroll is calculated from the owner wages.',
            'D31': 'This closing carries the next opening before investment returns.',
        })
        if is_later:
            view.update({'A15': 'Federal forecast index',
                         'D17': f'Cash, tax and unpaid bills come from the {prior_year} closing.'})
        if private_calendar:
            view.update({
                'A1': f'Private Missouri cash review for {year}',
                'A3': 'Ages 60–64. Single or Joint. See State Details for the tax and income limits.',
            })
        readiness = f'IF(NOT({prior_ready}),"Complete the {prior_year} review first",' if is_later else ''
        cash = (f'{prior}B34+' if is_later else '') + f'ROUND(SUM({case_ref}B11:C11,{case_ref}B13:C13)*100,0)*{_PER_CENT}'
        basis = _calculation_cells(
            chart, automatic=True, case_sheet=case, opening_sheet=prior_calc if is_later else None, search_sheet=search,
        )
        basis.update({
            'B2': f'=IFERROR(IF(OR(_xlfn.ISFORMULA({select}),{select}<>{first.scenario_number}),'
                  f'"Choose the prepared scenario {first.scenario_number}",'
                  f'IF(OR(_xlfn.ISFORMULA({state}),NOT(EXACT({state},"MO"))),"Choose MO on Plan Inputs",'
                  f'IF(NOT({raw}),"Review the spending inputs or rebuild for changed facts",'
                  f'{readiness}IF(NOT(AND({",".join(input_checks)})),"Restore the reviewed input links",'
                  f'IF({cash}>{_LIMIT * _FINE},"Available cash exceeds $75,000","Ready"))'
                  f'{")" if is_later else ""}))),"Check the review inputs")',
            'B26': f'=B13*10000000+SUM(B25:C25)+IF({active}="Ready",ROUND({case_ref}B16*{_PAYROLL_UNITS},0),0)'
                   f'*{_FINE_PER_PAYROLL_UNIT}',
        })
        if is_later:
            basis.update({'A1': f'{year} tax and cash forecast', 'A42': f'{year} indexed standard deduction',
                          'A43': f'{year} indexed AMT exemption'})
            for address in _INDEXED_FEDERAL:
                basis[address] = f'=IFERROR(ROUND(\'{CALC}\'!{address}*\'{DETAILS}\'!{detail_column}8,0),0)'
        if certified is None:
            steps = _search_cells(case_sheet=case, calculation_sheet=calc)
        else:
            steps, controls = interval_search_cells(case, calc, certified[offset])
            interval_controls.update({f"'{search}'!{address}": value for address, value in controls.items()})
            view['D14'] = 'The search checks the confirmed range at the current budget.'
        ready = f"'{calc}'!B2=\"Ready\""
        steps['G6'] = f'=IF({ready},ROUND({case_ref}B16*{_PAYROLL_UNITS},0)*{_FINE_PER_PAYROLL_UNIT},0)'
        if is_later:
            steps['H6'] = f'=IF({ready},{prior}B34,0)'
            steps['I6'] = f'=IF({ready},{prior}B35+{prior}C35+ROUND({case_ref}B20*100,0)*{_PER_CENT},0)'
        sheets.update({case: view, calc: basis, search: steps})
    sheets[DETAILS] = _source_details(
        editor, first, forecasts, sheets[CALC], budgets, caps, interval_controls, private_calendar=private_calendar,
    )
    return sheets


def build_missouri_ordered_two_years(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts: MissouriOrdered2027Facts,
    *, access_2028: Decimal, large_range: bool = False,
) -> tuple[MissouriOrdered2027Settlement, MissouriAnnualSettlement]:
    """Build either existing two-year mode with the same case and result contract."""
    first, years = _build_ordered_horizon(source, output, forecast, facts, access_2028=access_2028, large_range=large_range)
    return first, years[0]


def build_missouri_ordered_three_years(
    source: Path, output: Path, forecast: Missouri2029PolicyForecast, facts: MissouriOrdered2027Facts,
    *, access_2028: Decimal, access_2029: Decimal,
) -> tuple[MissouriOrdered2027Settlement, MissouriAnnualSettlement, MissouriAnnualSettlement]:
    """Build three certified cash years from an explicit, dated forecast sequence."""
    if not isinstance(forecast, Missouri2029PolicyForecast):
        raise ValueError('Supply a separate 2029 Missouri forecast.')
    first, years = _build_ordered_horizon(
        source, output, forecast.prior, facts, access_2028=access_2028, large_range=True,
        third=forecast, access_2029=access_2029,
    )
    return first, years[0], years[1]


def _build_ordered_horizon(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts: MissouriOrdered2027Facts,
    *, access_2028: Decimal, large_range: bool,
    third: Missouri2029PolicyForecast | None = None, access_2029: Decimal | None = None,
) -> tuple[MissouriOrdered2027Settlement, tuple[MissouriAnnualSettlement, ...]]:
    """Prepare and verify the full authorized owner range before compiling the sheets."""
    if output.suffix != '.xlsx' or not isinstance(forecast, Missouri2028PolicyForecast):
        raise ValueError('Use a separate .xlsx and an explicit 2028 Missouri forecast.')
    if not isinstance(facts, MissouriOrdered2027Facts):
        raise ValueError('Use confirmed owner, tax and account facts for 2027.')
    limit = Decimal(_LIMIT) if large_range else Decimal(_AUTO_LIMIT).scaleb(-2)
    caps = (facts.accessible_traditional, access_2028)
    if third is not None:
        if not isinstance(access_2029, Decimal):
            raise ValueError('Confirm the separate 2029 owner access limit.')
        caps += (access_2029,)
    if any(not isinstance(access, Decimal) or not access.is_finite() or not 0 <= access <= limit
           or access != access.quantize(Decimal('.01')) for access in caps):
        raise ValueError(f'Confirmed access must be nonnegative whole cents up to ${limit:,.0f} per year.')
    chart = forecast.state_chart
    if max(chart.base_tax) * _FINE > 2**53 or max(chart.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The Missouri chart exceeds the workbook integer precision.')
    source_chart = _calculation_cells(chart)
    forecasts = (forecast,) if third is None else (forecast, third)
    _require_federal_cent_floors(source_chart, forecasts)
    payload = source.read_bytes()
    certified = None
    with BytesIO(payload) as content, closing(load_workbook(content, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook)
        first = _settle(ordered, sha256(payload).hexdigest(), chart, facts)
        future = []
        budgets = set()
        previous = first.settlement
        for policy, cap in zip(forecasts, caps[1:], strict=True):
            previous, active_budgets = _later_reference(ordered, first, policy, cap, prior=previous)
            future.append(previous)
            budgets.update(active_budgets)
        annuals = (first.settlement, *future)
        editor = _editor_cells(ordered)
        if large_range:
            tables = _tables(ordered['Tax_Tables'])
            owner = first.settlement.opening.owners[first.traditional_owner - 1]
            col = 'DEF'[first.scenario_number - 1]
            retirement = ordered.inputs[f'{col}10'].value
            certified = tuple(
                certify_ordered_intervals(policy, tables, annual, int(min(cap, owner.balance).scaleb(2))
                                          if annual.opening.owners[0].age + 1 >= retirement else 0)
                for policy, annual, cap in zip((chart, *forecasts), annuals, caps, strict=True)
            )
    for annual in annuals:
        _validate_width(annual)
    sheets = _sheets(first, forecasts, tuple(sorted(budgets)), editor, caps, certified)
    state_cells = ' '.join(input_order.ENTRIES[f'{col}{WORKBOOK_JURISDICTION_ROW}'] for col in 'DEF')
    order = [CASE, CASE_2028, EDITOR, DETAILS, CALC, CALC_2028, SEARCH, SEARCH_2028]
    widths = {CASE: (43, 37, 18, 86), CASE_2028: (43, 37, 18, 86),
              EDITOR: (52, 23, 16, 20, 20, 20, 92), DETAILS: (51, 72, 64)}
    if third is not None:
        order.insert(2, CASE_2029)
        order.extend((CALC_2029, SEARCH_2029))
        widths.update({CASE_2029: widths[CASE], DETAILS: (*widths[DETAILS], 65)})
    author({
        'order': order, 'cells': sheets, 'column_widths': widths,
        'list_validations': {EDITOR: ((state_cells, _STATES),)},
    }, output)
    return first, tuple(future)


def main() -> None:
    """Create a two-year workbook from verified source values and explicit forecasts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--confirmed-facts', type=Path, required=True)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    parser.add_argument('--2028-federal-index', type=Decimal, required=True, dest='federal_index')
    parser.add_argument('--2028-access-limit', type=Decimal, required=True, dest='access_2028')
    parser.add_argument('--2029-federal-index', type=Decimal, dest='index_2029')
    parser.add_argument('--2029-access-limit', type=Decimal, dest='access_2029')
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
    if args.index_2029 is None and args.access_2029 is None:
        build_missouri_ordered_two_years(
            args.source, args.output, forecast, facts, access_2028=args.access_2028, large_range=args.large_range,
        )
    elif args.index_2029 is None or args.access_2029 is None:
        parser.error('Supply both the 2029 federal index and the 2029 access limit.')
    else:
        build_missouri_ordered_three_years(
            args.source, args.output, Missouri2029PolicyForecast(prior=forecast, federal_index=args.index_2029), facts,
            access_2028=args.access_2028, access_2029=args.access_2029,
        )


if __name__ == '__main__':
    main()
