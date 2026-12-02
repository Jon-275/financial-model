"""Export a practical-width Missouri 2027 selection with its interval evidence."""

import argparse
from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path

from openpyxl import load_workbook

from author_model import author
from missouri_worksheet import CASE, CALC, _DEFAULT_INPUTS, _FINE, _LIMIT, _calculation_cells, _case_cells
from risk_engine.missouri_annual import (
    MissouriAnnualOpening, MissouriAnnualSettlement, MissouriOpeningOwner, settle_missouri_2027_annual,
)
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import MissouriFundingInputs, MissouriOwnerDraw, quote_missouri_2027_owner_draws
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.tax import TaxTables
from state_policy import FLORIDA_POLICY


RECEIPT = 'MO Interval Receipt'
_BALANCE_COLUMNS = 'BC'


def _literal_inputs(edits: Mapping[str, object]) -> tuple[dict[str, object], dict[str, Decimal]]:
    """Load supported ordinary-income facts as exact amounts at workbook input precision."""
    if set(edits) - _DEFAULT_INPUTS.keys() or set(edits) & {'B14', 'C14'}:
        raise ValueError('Supply only editable facts. The interval search selects the draws.')
    values = {**_DEFAULT_INPUTS, **edits}
    if values['B5'] not in ('Single', 'Joint'):
        raise ValueError('Use Single or Joint with an actual owner record for each filer.')
    numeric = {}
    for cell, value in values.items():
        if cell == 'B5':
            continue
        if type(value) not in (int, float):
            raise ValueError(f'Enter a literal number in {cell}.')
        amount = Decimal(str(value))
        places = 0 if cell in ('B4', 'B6', 'B7', 'B10', 'C10') else 3 if cell in ('B16', 'B17', 'B18', 'B19') else 2
        if (not amount.is_finite() or not 0 <= amount <= 1_000_000
                or amount.scaleb(places) != amount.scaleb(places).to_integral_value()):
            raise ValueError(f'{cell} is outside the captured worksheet amount or precision limits.')
        numeric[cell] = amount
    if numeric['B4'] != 2027 or numeric['B6'] != 1:
        raise ValueError('Use 2027 and confirm the full-year Missouri ordinary-income and standard-deduction scope.')
    if values['B5'] == 'Single' and any(numeric[f'C{row}'] for row in range(10, 14)):
        raise ValueError('Use zeros for the second owner on a Single case.')
    return values, numeric


def _select_draw(
    brackets: MissouriBracketForecast, tables: TaxTables, profile: str, values: Mapping[str, Decimal],
) -> tuple[MissouriAnnualSettlement, Decimal | None]:
    """Select at practical balances and capture the predecessor from the same tax policy."""
    filing = 'Single' if profile == 'Single' else 'MFJ'
    columns = 'B' if filing == 'Single' else _BALANCE_COLUMNS
    opening = MissouriAnnualOpening(
        year=2027, filing=filing, cash=values['B17'], tax_payable=values['B18'], bills_payable=values['B19'],
        owners=tuple(MissouriOpeningOwner(index, int(values[f'{col}10']), values[f'{col}12'])
                     for index, col in enumerate(columns, 1)),
    )
    if opening.tax_payable + opening.bills_payable + values['B20'] > _LIMIT:
        raise ValueError('Opening tax, unpaid bills and current bills exceed the $75,000 worksheet total.')
    incomes = tuple(values[f'{col}11'] for col in columns)
    owners = tuple(MissouriOwnerDraw(
        owner_number=account.owner_number, opening_balance=float(account.balance),
        accessible_balance=float(values[f'{col}13']), withdrawal=0,
        income=MissouriIncomeByOwner(age=account.age + 1, federal_ordinary_before_social_security=float(wage),
                                    federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0),
    ) for account, wage, col in zip(opening.owners, incomes, columns, strict=True))
    income = MissouriFundingInputs(
        ordinary_income=float(sum(incomes)), payroll_tax=float(values['B16']), full_year_missouri_resident=True,
        standard_deduction=True, unsupported_items=(),
    )
    first = int(values['B7'])
    annual = settle_missouri_2027_annual(
        brackets, tables, opening, income, owners, first_owner=first,
        bills_due_cents=int(values['B20'] * 100), capture_intervals=True,
    )
    funding = annual.funding
    draw_total = sum(funding.owner_draw_cents)
    if (opening.cash + sum(incomes) + Decimal(draw_total).scaleb(-2) > _LIMIT
            or opening.tax_payable + funding.quote.cash_tax_due > _LIMIT):
        raise ValueError('The selected draw exceeds the $75,000 worksheet cash or tax limit.')
    predecessor = None
    if draw_total > 0:
        prior = list(funding.owner_draw_cents)
        last = 2 - first if len(prior) == 2 and prior[2 - first] else first - 1
        prior[last] -= 1
        candidate = quote_missouri_2027_owner_draws(
            brackets, filing, tables, income,
            tuple(replace(owner, withdrawal=cents / 100) for owner, cents in zip(owners, prior, strict=True)),
        )
        predecessor = candidate.cash_margin(
            annual.ordinary_income_cents + draw_total - 1 - annual.bills_due_cents,
            cash_adjustment=funding.cash_adjustment,
        )
    return annual, predecessor


def _receipt_cells(
    facts: Mapping[str, object], annual: MissouriAnnualSettlement, predecessor: Decimal | None,
) -> dict[str, object]:
    """Bind selected owner cents, the dated opening and visited spans to the source facts."""
    case, calc = f"'{CASE}'!", f"'{CALC}'!"
    funding, opening = annual.funding, annual.next_opening
    direction = 'Shortfall' if not funding.funded else 'Cash left' if funding.cash_margin > 0 else 'Exactly covered'
    cells = {
        'A1': 'Prepared interval selection',
        'A2': 'The external interval search priced these inputs. Rebuild the diagnostic after any edit.',
        'A3': 'Captured inputs match',
        'A4': 'Worksheet and prepared closing match',
        'A5': 'Accessible total (cents)',
        'B5': sum(int(Decimal(str(facts[f'{col}13'])) * 100) for col in _BALANCE_COLUMNS),
        'A6': 'Quote points in search', 'B6': funding.candidates_checked,
        'A7': 'Selected cash direction', 'B7': direction,
        'A8': 'Selected draw (cents)',
        'A9': 'Next opening year', 'B9': opening.year,
        'A10': 'Next opening age', 'A11': 'Next private balance (cents)',
        'A12': 'Draw selection', 'B12': 'First funded draw' if funding.funded else 'Least unpaid amount',
        'A13': 'Current tax', 'B13': float(funding.quote.cash_tax_due),
        'A14': 'Cash at next opening', 'B14': float(opening.cash),
        'A15': 'Tax payable at next opening', 'B15': float(opening.tax_payable),
        'A16': 'Bills payable at next opening', 'B16': float(opening.bills_payable),
        'A17': 'Selected cash margin (quoted)', 'B17': format(funding.cash_margin, 'f'),
        'A18': 'Prior-cent margin (quoted)', 'B18': format(predecessor, 'f') if predecessor is not None else 'Draw is zero',
        'A20': 'Captured worksheet input', 'B20': 'Cell', 'C20': 'Captured value', 'D20': 'Current value matches',
        'F20': 'Interval first cent', 'G20': 'Interval last cent',
        'H20': 'First cash margin (quoted)', 'I20': 'Last cash margin (quoted)',
        'K4': 'Prepared state quote', 'L4': 'Owner 1', 'M4': 'Owner 2',
        'K5': 'Missouri taxable income', 'K6': 'Missouri income tax',
    }
    closure = [f'EXACT({calc}B36,B7)', f'{calc}B37=B9']
    for index, (col, owner, cents) in enumerate(zip(_BALANCE_COLUMNS[:len(opening.owners)], opening.owners,
                                                     funding.owner_draw_cents, strict=True)):
        cells.update({f'{col}8': cents, f'{col}10': owner.age, f'{col}11': int(owner.balance * 100)})
        closure += [f'{calc}{col}7={col}8', f'{calc}{col}38={col}10', f'{calc}{col}39={col}11']
        detail = 'LM'[index]
        cells[f'{detail}5'] = funding.quote.missouri.tax.owner_taxable_income[index]
        cells[f'{detail}6'] = funding.quote.missouri.tax.owner_tax[index]
        closure += [f'ABS({calc}{col}22/100000000-{detail}5)<=0.00000001',
                    f'ABS({calc}{col}25/{_FINE}-{detail}6)<=0.00000001']
    for row, calc_cell in zip(range(13, 17), ('B26', 'B34', 'B35', 'C35'), strict=True):
        closure.append(f'ABS({calc}{calc_cell}/{_FINE}-B{row})<=0.00000001')
    for row, (label, payment) in enumerate((
        ('Prior tax paid', annual.prior_tax_paid), ('Current tax paid', annual.current_tax_paid),
        ('Prior bills paid', annual.prior_bills_paid), ('Current bills paid', annual.current_bills_paid),
    ), 8):
        cells[f'K{row}'], cells[f'L{row}'] = label, float(payment)
        closure.append(f'ABS({calc}B{row + 22}/{_FINE}-L{row})<=0.00000001')
    cells['B4'] = f'=IF(B3,AND({",".join(closure)}),FALSE())'
    for row, (address, value) in enumerate(facts.items(), 21):
        source = f'{case}{address}'
        same = f'EXACT({source},C{row})' if isinstance(value, str) else f'AND(ISNUMBER({source}),{source}=C{row})'
        cells.update({f'A{row}': f'Input {address}', f'B{row}': address, f'C{row}': value,
                      f'D{row}': f'=IFERROR(AND(NOT(_xlfn.ISFORMULA({source})),{same}),FALSE())'})
    cells['B3'] = f'=AND(D21:D{20 + len(facts)})'
    for row, span in enumerate(funding.intervals, 21):
        cells.update({f'F{row}': span.first_cent, f'G{row}': span.last_cent,
                      f'H{row}': format(span.first_margin, 'f'), f'I{row}': format(span.last_margin, 'f')})
    return cells


def build_missouri_interval_worksheet(
    output: Path, brackets: MissouriBracketForecast, tables: TaxTables, *, edits: Mapping[str, object],
) -> MissouriAnnualSettlement:
    """Export a literal selection receipt and independently recomputable dated handoff."""
    if output.suffix != '.xlsx' or not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Use a macro-free .xlsx path and an explicit Missouri 2027 forecast.')
    if max(brackets.base_tax) * _FINE > 2**53 or max(brackets.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The chart exceeds the worksheet integer precision available for this CPI assumption.')
    values, numbers = _literal_inputs(edits)
    profile = 'Single' if values['B5'] == 'Single' else 'Joint'
    annual, predecessor = _select_draw(brackets, tables, profile, numbers)
    for col, cents in zip(_BALANCE_COLUMNS[:len(annual.funding.owner_draw_cents)],
                          annual.funding.owner_draw_cents, strict=True):
        values[f'{col}14'] = cents / 100
    home = _case_cells(brackets, values)
    proof = f"'{RECEIPT}'!"
    ordinary_guard = home['B22'][1:]
    home.update({
        'A1': 'Missouri prepared draw selection',
        'A2': 'Review a prepared 2027 interval selection. Rebuild this file after changing any case fact.',
        'A3': 'MO Interval Receipt records the visited intervals and the closing checks.',
        'A14': 'Prepared owner draw', 'D14': 'These draws were selected for the captured facts and owner order.',
        'B22': f'=IF(NOT({proof}B3),"Inputs changed. Rebuild the interval receipt",'
               f'IF({ordinary_guard}<>"Ready",{ordinary_guard},IF({proof}B4,"Ready","Prepared closing differs")))',
        'A39': 'Draw selection',
        'B39': f'=IF(B22="Ready",{proof}B12,"")',
    })
    author({
        'order': [CASE, CALC, RECEIPT],
        'cells': {CASE: home, CALC: _calculation_cells(brackets),
                  RECEIPT: _receipt_cells({**values, 'B8': home['B8']}, annual, predecessor)},
        'column_widths': {
            CASE: (36, 18, 18, 102), CALC: (51, 31, 28, 31, 31, 26, 25, 31),
            RECEIPT: (45, 23, 23, 25, 4, 22, 22, 32, 32, 4, 31, 26, 26),
        },
    }, output)
    return annual


def _federal_tables(source: Path) -> TaxTables:
    """Read federal schedule cells which the existing 2027 quote validates."""
    with closing(load_workbook(source, read_only=True, data_only=True, keep_links=False)) as workbook:
        cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                 for cell in row if type(cell.value) in (int, float)}
    return TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)


def main() -> None:
    """Export an interval ledger from explicit case facts and a named forecast."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case-json', type=Path, required=True)
    parser.add_argument('--federal-workbook', type=Path, required=True)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    args = parser.parse_args()
    edits = json.loads(args.case_json.read_text(encoding='utf-8'))
    if not isinstance(edits, dict):
        parser.error('Use a JSON object keyed by the labeled worksheet input cells.')
    brackets = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                       assumed_october_2025_cpi=args.october_2025_cpi)
    build_missouri_interval_worksheet(args.output, brackets, _federal_tables(args.federal_workbook), edits=edits)


if __name__ == '__main__':
    main()
