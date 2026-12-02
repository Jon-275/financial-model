"""Build a macro-free ordered workbook that reprices one prepared Missouri cash year."""

import argparse
from collections.abc import Mapping
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook

from author_model import author
from filing_profile import PROFILE_ROW
import input_order
from missouri_two_year_worksheet import _BASIS_CELLS, _close_controls, _validate_width
from missouri_worksheet import CALC, CASE, _FINE, _calculation_cells, _case_cells
from ordered_input_reader import OrderedInputs, OrderedInputWorkbook
from published_tax import SCALARS
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts, MissouriOrdered2027Settlement, _settle
from state_policy import WORKBOOK_JURISDICTION_ROW


EDITOR = input_order.SHEET
EVIDENCE = 'Prepared Evidence'
_STATES = ('MO', 'CA', 'FL', 'TX')
_PAYROLL_UNITS = 1_000_000
_FINE_PER_PAYROLL_UNIT = _FINE // _PAYROLL_UNITS


def _entry(canonical: str) -> str:
    """Link to the actual physical editor location, without relying on its cached value."""
    return f"'{EDITOR}'!{input_order.ENTRIES[canonical]}"


def _editor_cells(ordered: OrderedInputWorkbook) -> dict[str, object]:
    """Keep the existing layout and literal entries in a separate light review form."""
    last = input_order.EXPENSE_FIRST + 7
    source = OrderedInputs._cells(ordered[EDITOR], rows=last, columns=7)
    copied = set(input_order.ENTRIES.values())
    copied.update(f'{col}{row}' for row in range(6, last + 1) for col in 'AG')
    copied.update(('B6', 'C6', 'D6', 'E6', 'F6', f'B{input_order.EXPENSE_HEADING + 1}', f'C{input_order.EXPENSE_HEADING + 1}'))
    cells: dict[str, object] = {
        'A1': 'Plan Inputs for Missouri review',
        'A2': 'Check the Missouri 2027 tab after choosing the prepared scenario and MO.',
        'A3': f'=IF(\'{CASE}\'!B22="Ready","Review ready on Missouri 2027",\'{CASE}\'!B22)',
        'A4': 'Scenario (1–3)',
    }
    for address, cell in source.items():
        if address not in copied or cell.value in (None, ''):
            continue
        if type(cell.value) not in (int, float, str) or cell.data_type in ('f', 'e') or (
            isinstance(cell.value, str) and cell.value.startswith('=')
        ):
            raise ValueError('The Missouri review copy requires literal entries and labels on Plan Inputs.')
        cells[address] = cell.value
    cells[f'G{input_order.ROWS[WORKBOOK_JURISDICTION_ROW]}'] = 'MO enables the review. The other choices pause it.'
    cells[f"A{input_order.HEADINGS['Review your plan'] + 1}"] = 'Continue on the Missouri 2027 tab.'
    for canonical, row in input_order.ROWS.items():
        if canonical not in input_order.SHARED:
            current = f'INDEX(D{row}:F{row},1,$B$4)'
            cells[f'B{row}'] = f'=IFERROR(IF(ISBLANK({current}),"",{current}),"")'
    return cells


def _linked_case(result: MissouriOrdered2027Settlement) -> dict[str, object]:
    """Derive the reviewed cash worksheet facts from its copied visible input locations."""
    col = 'DEF'[result.scenario_number - 1]
    annual = result.settlement
    opening = annual.opening
    is_joint = opening.filing == 'MFJ'
    works = f'B10+1<{_entry(f"{col}10")}'
    wages = f'{_entry(f"{col}12")}'
    share = f'IF({_entry(f"{col}11")}=2,{_entry(f"{col}126")},1)' if is_joint else '1'
    expense = input_order.EXPENSE_FIRST
    bill_year = f"'{EDITOR}'!B{expense}:B{expense + 7}"
    bill_cost = f"'{EDITOR}'!C{expense}:C{expense + 7}"
    cash_wages = '(ROUND(B11*100,0)+ROUND(C11*100,0))'
    cap_cents = SCALARS[240][1] * 100
    medicare_cents = 25_000_000 if is_joint else 20_000_000
    return {
        'B4': f'={_entry("B130")}+1', 'B5': f'={_entry(f"{col}{PROFILE_ROW}")}', 'B6': 1,
        'B7': f'={_entry(f"{col}97")}',
        'B10': f'={_entry(f"{col}8")}', 'C10': f'={_entry(f"{col}9")}' if is_joint else 0,
        'B11': f'=IF({works},ROUND({wages}*{share},2),0)',
        'C11': f'=IF({works},ROUND({wages}-B11,2),0)' if is_joint else 0,
        'B12': f'=IF(B7=1,{_entry(f"{col}26")},0)', 'C12': f'=IF(B7=2,{_entry(f"{col}26")},0)',
        'B13': annual.funding.quote.draws[0].accessible_balance,
        'C13': annual.funding.quote.draws[1].accessible_balance if is_joint else 0,
        'B14': annual.funding.owner_draw_cents[0] / 100,
        'C14': annual.funding.owner_draw_cents[1] / 100 if is_joint else 0,
        'B16': f'=((MIN(ROUND(B11*100,0),{cap_cents})+MIN(ROUND(C11*100,0),{cap_cents}))*620'
               f'+{cash_wages}*145+MAX(0,{cash_wages}-{medicare_cents})*90)/{_PAYROLL_UNITS}',
        'B17': 0, 'B18': 0, 'B19': 0,
        'B20': f'=ROUND(IF({works},{_entry(f"{col}36")},{_entry(f"{col}37")})+SUMIF({bill_year},B4,{bill_cost}),2)',
    }


def _expected_case(result: MissouriOrdered2027Settlement) -> dict[str, object]:
    """Build the independent Python reference values for the case worksheet."""
    annual = result.settlement
    opening = annual.opening
    cells = {
        'B4': opening.year, 'B5': 'Single' if opening.filing == 'Single' else 'Joint', 'B6': 1,
        'B7': result.traditional_owner, 'B16': result.federal_payroll, 'B17': 0, 'B18': 0, 'B19': 0,
        'B20': Decimal(annual.bills_due_cents).scaleb(-2),
        **{f'C{row}': 0 for row in range(10, 15)},
    }
    for col, owner, wage, proposal, draw in zip(
        'BC'[:len(opening.owners)], opening.owners, result.owner_wages, annual.funding.quote.draws,
        annual.funding.owner_draw_cents, strict=True,
    ):
        cells.update({f'{col}10': owner.age, f'{col}11': wage, f'{col}12': owner.balance,
                      f'{col}13': proposal.accessible_balance, f'{col}14': Decimal(draw).scaleb(-2)})
    return cells


def _evidence_cells(
    editor: Mapping[str, object], case: Mapping[str, object], calc: Mapping[str, object],
    result: MissouriOrdered2027Settlement,
) -> dict[str, object]:
    """Require source, linked case and chart identity, then compare independent closing figures."""
    position = 'DEF'[result.scenario_number - 1]
    locations = [target for key, target in input_order.ENTRIES.items()
                 if key.startswith(position) or key.startswith('B') or int(key[1:]) in range(75, 83)]
    cells: dict[str, object] = {
        'A1': 'Prepared Missouri case evidence',
        'A2': 'Source workbook SHA-256', 'B2': result.source_sha256,
        'A3': 'Captured inputs and policy match',
        'A4': 'Reviewed layout and scenario', 'B4': f'{result.layout_version}, scenario {result.scenario_number}',
        'A5': 'Worksheet and prepared settlement match',
        'A6': 'Source and chart match',
        'A7': 'Worksheet cell', 'B7': 'Prepared value', 'C7': 'Matches',
    }
    expected = {**_expected_case(result), 'B8': case['B8']}
    source_checks = [
        *((f"'{EDITOR}'!{address}", editor.get(address), False, 0) for address in locations),
        *((f"'{CALC}'!{address}", calc[address], False, 0) for address in _BASIS_CELLS),
    ]
    linked_checks = [
        *((f"'{CASE}'!{address}", value, isinstance(case[address], str) and case[address].startswith('='), 0)
          for address, value in expected.items()),
    ]
    closing_checks = [(ref, value, True, tolerance) for ref, value, tolerance in _close_controls(result.settlement, CALC)]
    row = 8
    for group, target, prerequisite in ((source_checks, 'B6', ''), (linked_checks, 'B3', 'B6,'),
                                        (closing_checks, 'B5', 'B3,')):
        first = row
        for ref, value, formula, tolerance in group:
            source = ref.split('/', 1)[0]
            kind = f'_xlfn.ISFORMULA({source})' if formula else f'NOT(_xlfn.ISFORMULA({source}))'
            if value is None:
                comparison = f'ISBLANK({source})'
            elif isinstance(value, str):
                comparison = f'EXACT({ref},B{row})'
            elif tolerance:
                comparison = f'AND(ISNUMBER({source}),ABS({ref}-B{row})<={tolerance})'
            else:
                comparison = f'AND(ISNUMBER({source}),{ref}=B{row})'
            cells.update({f'A{row}': ref, f'B{row}': value,
                          f'C{row}': f'=IFERROR(AND({kind},{comparison}),FALSE())'})
            row += 1
        span = f'C{first}:C{row - 1}'
        cells[target] = f'=AND({prerequisite}{span})'
    return cells


def _review_status(result: MissouriOrdered2027Settlement) -> str:
    """Give the state or scenario action before reporting a stale prepared case."""
    selection = _entry('B4')
    column = 'DEF'[result.scenario_number - 1]
    state = _entry(f'{column}{WORKBOOK_JURISDICTION_ROW}')
    evidence = f"'{EVIDENCE}'!"
    return (
        f'=IFERROR(IF(OR(_xlfn.ISFORMULA({selection}),{selection}<>{result.scenario_number}),'
        f'"Choose the prepared scenario {result.scenario_number}",'
        f'IF(OR(_xlfn.ISFORMULA({state}),NOT(EXACT({state},"MO"))),"Choose MO on Plan Inputs",'
        f'IF(NOT({evidence}B3),"Inputs changed. Rebuild this review",'
        f'IF({evidence}B5,"Ready","Prepared settlement differs")))),"Check the review inputs")'
    )


def build_missouri_ordered_review(
    source: Path, output: Path, policy: MissouriBracketForecast, facts: MissouriOrdered2027Facts,
) -> MissouriOrdered2027Settlement:
    """Prepare a 2027 draw from the immutable source and build a separate formula review."""
    if output.suffix != '.xlsx' or not isinstance(policy, MissouriBracketForecast):
        raise ValueError('Supply a separate .xlsx path and an explicit 2027 Missouri forecast.')
    if not isinstance(facts, MissouriOrdered2027Facts):
        raise ValueError('Supply confirmed 2027 Missouri tax and account facts.')
    if any(not 60 <= age <= 64 for age in facts.year_end_ages):
        raise ValueError('The ordered workbook review supports ages 60 to 64.')
    payload = source.read_bytes()
    with BytesIO(payload) as content, closing(load_workbook(content, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook)
        result = _settle(ordered, sha256(payload).hexdigest(), policy, facts)
        editor = _editor_cells(ordered)
    _validate_width(result.settlement)
    if max(policy.base_tax) * _FINE > 2**53 or max(policy.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The Missouri chart exceeds the review workbook’s integer precision.')
    linked = _linked_case(result)
    # The source check reads only literals. Gate derived input formulas before pricing them.
    linked = {address: f'=IF(\'{EVIDENCE}\'!B6,{value[1:]},"")' if isinstance(value, str) and value.startswith('=') else value
              for address, value in linked.items()}
    case = _case_cells(policy, linked)
    case.update({
        'A1': 'Missouri cash settlement for 2027',
        'A2': 'Review one prepared Single or Joint cash year. The worksheet reprices the recorded draw.',
        'A3': 'Change the tax jurisdiction on Plan Inputs. Rebuild this review for a different case.',
        'D6': 'Prepared for full-year residents using the standard deduction and ordinary income.',
        'D13': 'The accessible balance comes from the account owner’s confirmed case facts.',
        'A14': 'Prepared owner draw', 'D14': 'Prepared draws stay linked to the reviewed scenario and owner order.',
        'D16': 'Federal payroll is calculated from the recorded wages.',
        'D20': 'The current spending budget and 2027 one-time expenses feed this amount.',
        'D31': 'This closing is before investment returns.',
        'B22': _review_status(result),
    })
    calc = _calculation_cells(policy)
    calc.update({
        'B2': f'=IF(\'{EVIDENCE}\'!B3,"Ready","Check the captured facts")',
        'B26': f'=B13*10000000+SUM(B25:C25)+IF(B2="Ready",ROUND(\'{CASE}\'!B16*{_PAYROLL_UNITS},0),0)'
               f'*{_FINE_PER_PAYROLL_UNIT}',
    })
    receipts = _evidence_cells(editor, case, calc, result)
    state_cells = ' '.join(input_order.ENTRIES[f'{col}{WORKBOOK_JURISDICTION_ROW}'] for col in 'DEF')
    sheets = {CASE: case, EDITOR: editor, CALC: calc, EVIDENCE: receipts}
    author({
        'order': list(sheets), 'cells': sheets,
        'column_widths': {CASE: (43, 33, 18, 86), EDITOR: (52, 23, 16, 20, 20, 20, 92),
                          CALC: (52, 31, 29, 31, 31, 26, 25, 31), EVIDENCE: (50, 72, 24)},
        'list_validations': {EDITOR: ((state_cells, _STATES),)},
    }, output)
    return result


def main() -> None:
    """Build a review copy from ordered source bytes and separate confirmed facts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--confirmed-facts', type=Path, required=True)
    parser.add_argument('--october-2025-cpi', type=Decimal, required=True)
    args = parser.parse_args()
    data = json.loads(args.confirmed_facts.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        parser.error('Supply a JSON object with the confirmed 2027 facts.')
    data['accessible_traditional'] = Decimal(str(data['accessible_traditional']))
    data['year_end_ages'] = tuple(data['year_end_ages'])
    if 'confirmed_senior_owners' in data:
        data['confirmed_senior_owners'] = tuple(data['confirmed_senior_owners'])
    facts = MissouriOrdered2027Facts(**data)
    policy = MissouriBracketForecast(year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
                                     assumed_october_2025_cpi=args.october_2025_cpi)
    build_missouri_ordered_review(args.source, args.output, policy, facts)


if __name__ == '__main__':
    main()
