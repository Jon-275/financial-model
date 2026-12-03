"""Export and reprice a prepared 2027–2028 Missouri owner settlement."""

import argparse
from collections.abc import Mapping
from decimal import Decimal
import json
from pathlib import Path

from author_model import author
from missouri_interval_worksheet import _federal_tables, _literal_inputs
from missouri_worksheet import (
    CALC, CASE, _DEFAULT_INPUTS, _FINE, _INDEXED_FEDERAL, _LIMIT, _LINKED_OPENING, _calculation_cells, _case_cells,
)
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriAnnualSettlement, MissouriOpeningOwner
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import MissouriFundingInputs
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
from risk_engine.missouri_two_years import MissouriDatedOrdinaryInputs, MissouriDatedOwnerFacts, settle_missouri_two_years
from risk_engine.tax import TaxTables


CASE_2028 = 'Missouri 2028'
CALC_2028 = 'MO 2028 Calculation'
RECEIPT = 'Prepared Evidence'
_FIRST_INPUTS = _DEFAULT_INPUTS.keys() - {'B14', 'C14'}
_SECOND_INPUTS = ('B6', 'B7', 'B11', 'C11', 'B13', 'C13', 'B16', 'B20')
_BASIS_CELLS = (
    *_INDEXED_FEDERAL, 'B44', 'C44', 'B45', *(f'C{row}' for row in range(47, 54)),
    *(f'D{row}' for row in range(47, 54)), *(f'{col}{row}' for row in range(47, 55) for col in 'EFG'),
    *(f'A{row}' for row in range(57, 61)), *(f'B{row}' for row in range(57, 62)),
)


def _second_inputs(edits: Mapping[str, object], columns: str) -> dict[str, Decimal]:
    """Require only literal facts specific to 2028. Opening amounts are always linked."""
    if set(edits) != set(_SECOND_INPUTS):
        raise ValueError('Supply exactly the 2028 case facts. The opening comes from 2027.')
    values = {}
    for address in _SECOND_INPUTS:
        amount = edits[address]
        if type(amount) not in (int, float):
            raise ValueError(f'Enter a literal number in 2028 {address}.')
        value = Decimal(str(amount))
        places = 0 if address in ('B6', 'B7') else 3 if address == 'B16' else 2
        if not value.is_finite() or not 0 <= value <= 200_000 or value != value.quantize(Decimal(1).scaleb(-places)):
            raise ValueError(f'2028 {address} is outside the worksheet amount or precision limits.')
        values[address] = value
    if values['B6'] != 1:
        raise ValueError('In 2028, confirm full-year Missouri residency, standard deduction and ordinary income.')
    if columns == 'B' and (values['C11'] or values['C13']):
        raise ValueError('Use zeros for the second owner on a Single case.')
    return values


def _dated_facts(year: int, values: Mapping[str, Decimal], opening: MissouriAnnualOpening) -> MissouriDatedOrdinaryInputs:
    """Create current owner inputs associated with their existing owner ID and prior age."""
    owners = tuple(MissouriDatedOwnerFacts(
        owner_number=owner.owner_number, accessible_balance=values[f'{col}13'],
        income=MissouriIncomeByOwner(
            age=owner.age + year - opening.year + 1, federal_ordinary_before_social_security=float(values[f'{col}11']),
            federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0,
        ),
    ) for owner, col in zip(opening.owners, 'BC'[:len(opening.owners)], strict=True))
    ordinary = sum(Decimal(str(owner.income.federal_ordinary_before_social_security)) for owner in owners)
    if values['B16'] > ordinary:
        raise ValueError(f'{year} federal payroll tax must be no higher than the entered wages.')
    return MissouriDatedOrdinaryInputs(
        year=year, owners=owners, first_owner=int(values['B7']), bills_due_cents=int(values['B20'].scaleb(2)),
        income=MissouriFundingInputs(
            ordinary_income=float(ordinary), payroll_tax=float(values['B16']), full_year_missouri_resident=True,
            standard_deduction=True, unsupported_items=(),
        ),
    )


def _validate_width(annual: MissouriAnnualSettlement) -> None:
    """Check selected cash and liabilities fit the portable worksheet integer scale."""
    opening, funding = annual.opening, annual.funding
    if max(
        opening.cash + Decimal(annual.ordinary_income_cents + sum(funding.owner_draw_cents)).scaleb(-2),
        opening.tax_payable + funding.quote.cash_tax_due,
        opening.tax_payable + opening.bills_payable + Decimal(annual.bills_due_cents).scaleb(-2),
    ) > _LIMIT:
        raise ValueError(f'{opening.year} exceeds the $75,000 worksheet cash, tax or bill limit.')


def _draw_cells(annual: MissouriAnnualSettlement) -> dict[str, float]:
    """Put selected owner cents in the prepared cells. Single keeps the unused column zero."""
    draws = annual.funding.owner_draw_cents
    return {'B14': draws[0] / 100, 'C14': draws[1] / 100 if len(draws) == 2 else 0}


def _opening_cells(annual: MissouriAnnualSettlement) -> dict[str, object]:
    """Record the expected linked opening for independent continuity checks."""
    opening = annual.opening
    values = {
        'B4': opening.year, 'B5': 'Single' if opening.filing == 'Single' else 'Joint',
        'C10': 0, 'C12': 0, 'B17': float(opening.cash),
        'B18': float(opening.tax_payable), 'B19': float(opening.bills_payable),
    }
    for owner, col in zip(opening.owners, 'BC'):
        values.update({f'{col}10': owner.age, f'{col}12': float(owner.balance)})
    return values


def _close_controls(annual: MissouriAnnualSettlement, calc: str) -> list[tuple[str, object, float]]:
    """Compare formula tax, ordered payments and exact owner/year continuity to prepared facts."""
    funds, opening = annual.funding, annual.next_opening
    direction = 'Shortfall' if not funds.funded else 'Cash left' if funds.cash_margin > 0 else 'Exactly covered'
    checks = {
        'B13/10000': funds.quote.eligible_federal_income_tax,
        f'B26/{_FINE}': float(funds.quote.cash_tax_due),
        f'B30/{_FINE}': float(annual.prior_tax_paid), f'B31/{_FINE}': float(annual.current_tax_paid),
        f'B32/{_FINE}': float(annual.prior_bills_paid), f'B33/{_FINE}': float(annual.current_bills_paid),
        f'B34/{_FINE}': float(opening.cash), f'B35/{_FINE}': float(opening.tax_payable),
        f'C35/{_FINE}': float(opening.bills_payable),
    }
    exact = {'B36': direction, 'B37': opening.year}
    for index, (owner, col) in enumerate(zip(opening.owners, 'BC')):
        exact.update({f'{col}7': funds.owner_draw_cents[index], f'{col}38': owner.age,
                      f'{col}39': int(owner.balance.scaleb(2))})
        checks.update({f'{col}22/100000000': funds.quote.missouri.tax.owner_taxable_income[index],
                       f'{col}25/{_FINE}': funds.quote.missouri.tax.owner_tax[index]})
    return ([(f"'{calc}'!{address}", value, 0) for address, value in exact.items()]
            + [(f"'{calc}'!{address}", value, 1e-8) for address, value in checks.items()])


def _proof_cells(
    chart: Mapping[str, object], index: Decimal, first_values: Mapping[str, object], later_values: Mapping[str, object],
    first: MissouriAnnualSettlement, later: MissouriAnnualSettlement,
    *, reviewed_basis: tuple[tuple[str, object, bool, float], ...] = (),
    reviewed_results: tuple[tuple[str, object, bool, float], ...] = (),
    reviewed_displays: tuple[tuple[str, object, bool, float], ...] = (),
    check_later_closing: bool = True,
) -> dict[str, object]:
    """Bind both years' captured data and chart cells to independently computed settlement."""
    cells: dict[str, object] = {
        'A1': 'Prepared evidence', 'A2': 'The selected draws came from the Python interval search.',
        'A3': 'Captured facts and policy match', 'A4': '2028 opening matches the 2027 settlement',
        'A5': 'Both worksheet calculations match',
        'A7': 'Cash year', 'B7': 2027, 'C7': 2028,
        'A8': 'Draws quoted by the interval search', 'A9': 'Selected cash margin (unrounded)',
        'A10': 'Selection', 'A12': 'Worksheet cell', 'B12': 'Prepared value', 'C12': 'Matches',
    }
    for col, annual in zip('BC', (first, later), strict=True):
        cells.update({f'{col}8': annual.funding.candidates_checked,
                      f'{col}9': format(annual.funding.cash_margin, 'f'),
                      f'{col}10': 'First funded draw' if annual.funding.funded else 'Least unpaid amount'})
    controls = [
        *((f"'{name}'!{address}", value, False, 0) for name, values in ((CASE, first_values), (CASE_2028, later_values))
          for address, value in values.items()),
        *((f"'{CALC}'!{cell}", chart[cell], False, 0) for cell in _BASIS_CELLS),
        *((f"'{CALC_2028}'!{cell}", int(Decimal(chart[cell]) * index) if cell in _INDEXED_FEDERAL else chart[cell],
           cell in _INDEXED_FEDERAL, 0) for cell in _BASIS_CELLS),
        *reviewed_basis,
    ]
    opening = [(f"'{CASE_2028}'!{cell}", value, True, 1e-8 if cell in ('B17', 'B18', 'B19') else 0)
               for cell, value in _opening_cells(later).items()]
    closes = _close_controls(first, CALC)
    if check_later_closing:
        closes.extend(_close_controls(later, CALC_2028))
    closing = [(ref, value, True, tolerance) for ref, value, tolerance in closes]
    closing.extend(reviewed_results)
    row = 13
    settlement = 'B11' if reviewed_displays else 'B5'
    groups = [(controls, 'B3'), (opening, 'B4'), (closing, settlement)]
    if reviewed_displays:
        # Display cells need the underlying settlement before their values can be checked.
        cells['A11'] = 'Underlying settlement matches'
        groups.append((reviewed_displays, 'B5'))
    for group, column in groups:
        start = row
        for ref, expected, formula, tolerance in group:
            source = ref.split('/', 1)[0]
            match = f'EXACT({ref},B{row})' if isinstance(expected, str) else (
                f'AND(ISNUMBER({source}),ABS({ref}-B{row})<={tolerance})' if tolerance else
                f'AND(ISNUMBER({source}),{ref}=B{row})'
            )
            cell_type = f'_xlfn.ISFORMULA({source})'
            if not formula:
                cell_type = f'NOT({cell_type})'
            cells.update({f'A{row}': ref, f'B{row}': expected,
                          f'C{row}': f'=IFERROR(AND({cell_type},{match}),FALSE())'})
            row += 1
        cells[column] = f'=AND(C{start}:C{row - 1})'
    cells[settlement] = '=AND(B3,B4,' + cells[settlement][1:] + ')'
    if reviewed_displays:
        cells['B5'] = '=AND(B11,' + cells['B5'][1:] + ')'
    return cells


def build_missouri_two_year_worksheet(
    output: Path, forecast: Missouri2028PolicyForecast, tables: TaxTables, *,
    first_year: Mapping[str, object], second_year: Mapping[str, object],
) -> tuple[MissouriAnnualSettlement, MissouriAnnualSettlement]:
    """Prepare Single or Joint draws and reprice the exact two-year case in the workbook."""
    if output.suffix != '.xlsx' or not isinstance(forecast, Missouri2028PolicyForecast):
        raise ValueError('Use a macro-free .xlsx path and an explicit Missouri 2028 forecast.')
    index = forecast.federal_index
    if index != index.quantize(Decimal('.001')):
        raise ValueError('The 2028 worksheet federal index supports up to three decimals.')
    chart = forecast.state_chart
    if max(chart.base_tax) * _FINE > 2**53 or max(chart.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The chart exceeds the worksheet integer precision for this CPI assumption.')
    first_calculation = _calculation_cells(chart)
    indexed = (Decimal(first_calculation[address]) * index for address in _INDEXED_FEDERAL)
    if any(floor != floor.to_integral_value() for floor in indexed):
        raise ValueError('The 2028 worksheet federal index must leave all federal amounts in whole cents.')
    if set(first_year) != _FIRST_INPUTS:
        raise ValueError('Supply all 2027 case facts. The interval search selects the draws.')
    first_values, first_numbers = _literal_inputs(first_year)
    filing = 'Single' if first_values['B5'] == 'Single' else 'MFJ'
    columns = 'B' if filing == 'Single' else 'BC'
    later_numbers = _second_inputs(second_year, columns)
    opening = MissouriAnnualOpening(
        year=2027, filing=filing, cash=first_numbers['B17'],
        tax_payable=first_numbers['B18'], bills_payable=first_numbers['B19'],
        owners=tuple(MissouriOpeningOwner(n, int(first_numbers[f'{col}10']), first_numbers[f'{col}12'])
                     for n, col in enumerate(columns, 1)),
    )
    first, later = settle_missouri_two_years(
        forecast, tables, opening, _dated_facts(2027, first_numbers, opening), _dated_facts(2028, later_numbers, opening),
    )
    _validate_width(first)
    _validate_width(later)
    first_values.update(_draw_cells(first))
    later_values = {**second_year, **_draw_cells(later), 'B15': float(index)}
    later_links = {cell: f"='{CALC}'!{address}" for cell, address in _LINKED_OPENING.items()}
    later_links.update({'B5': f"='{CASE}'!B5", 'C10': f'=IF(B5="Joint",\'{CALC}\'!C38,0)'})
    home = _case_cells(chart, first_values)
    next_year = _case_cells(chart, {**later_values, **later_links}, calculation_sheet=CALC_2028)
    home.update({
        'A1': 'Missouri cash settlement for 2027',
        'A2': 'Prepared development case. Rebuild this workbook after changing any case fact.',
        'A3': 'The 2028 sheet uses this year’s calculated closing.',
        'D31': 'This closing supplies the opening for 2028.',
    })
    next_year.update({
        'A1': 'Missouri cash forecast for 2028',
        'A2': 'Prepared development case. Year, filing profile, owner ages and opening amounts link to 2027.',
        'A3': 'The worksheet reprices the recorded draws. Rebuild the workbook to change case facts.',
        'A8': 'Nominal Missouri forecast', 'B8': 'Holds the forecast chart used in 2027 and modeled 2026 limits.',
        'A15': '2028 federal index', 'D15': 'Applied to the published 2027 federal table.',
        'D16': 'Cash and prior obligations link to the 2027 closing at full worksheet precision.',
        'D31': 'This closing records the 2029 opening.',
    })
    for view in (home, next_year):
        guard = view['B22'][1:]
        view.update({
            'A6': 'Case scope confirmed (1)',
            'D6': 'Full-year Missouri residence, standard deduction and ordinary income only.',
            'D10': 'Current year ages must be 60 to 64. Single uses only owner 1.',
            'A14': 'Prepared owner draw', 'D14': 'The selected draws apply to these prepared facts and owner order.',
            'D20': 'Amounts use USD. Available cash, tax due and bills due each cap at $75,000.',
            'B22': f'=IF(NOT(\'{RECEIPT}\'!B3),"Inputs or policy changed. Rebuild the workbook",'
                   f'IF({guard}<>"Ready",{guard},IF(\'{RECEIPT}\'!B5,"Ready","Prepared settlement differs")))',
        })
    receipt = _proof_cells(first_calculation, index, {**first_values, 'B8': home['B8']},
                           {**later_values, 'B8': next_year['B8']}, first, later)
    sheets = {
        CASE: home, CASE_2028: next_year, CALC: first_calculation,
        CALC_2028: _calculation_cells(chart, case_sheet=CASE_2028, opening_sheet=CALC), RECEIPT: receipt,
    }
    case_widths, calc_widths = (43, 32, 19, 105), (51, 31, 28, 31, 31, 26, 25, 31)
    author({
        'order': list(sheets), 'cells': sheets,
        'column_widths': {CASE: case_widths, CASE_2028: case_widths, CALC: calc_widths, CALC_2028: calc_widths,
                          RECEIPT: (50, 42, 24)},
    }, output)
    return first, later


def main() -> None:
    """Build a prepared workbook from two dated maps of fictional worksheet facts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case-json', type=Path, required=True)
    parser.add_argument('--federal-workbook', type=Path, required=True)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    parser.add_argument('--2028-federal-index', type=Decimal, required=True, dest='federal_index')
    args = parser.parse_args()
    facts = json.loads(args.case_json.read_text(encoding='utf-8'))
    if (not isinstance(facts, dict) or set(facts) != {'2027', '2028'}
            or not all(isinstance(year, dict) for year in facts.values())):
        parser.error('Use an object with separate 2027 and 2028 maps keyed by worksheet cells.')
    chart = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                    assumed_october_2025_cpi=args.october_2025_cpi)
    forecast = Missouri2028PolicyForecast(state_chart=chart, federal_index=args.federal_index)
    build_missouri_two_year_worksheet(
        args.output, forecast, _federal_tables(args.federal_workbook), first_year=facts['2027'], second_year=facts['2028'],
    )


if __name__ == '__main__':
    main()
