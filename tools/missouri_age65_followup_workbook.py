"""Author a private 2029 continuation for the shared Missouri age-65 source."""

from decimal import Decimal
from pathlib import Path

from missouri_age65_binding import read_shared_age65_layout, shared_age65_binding, shared_budget_guard, shared_other_bills
from missouri_age65_followup import Missouri2029Age65Facts, MissouriAge65Followup, settle_missouri_age65_followup
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_age65_worksheet import AGE65_SEARCH, _write_age65_worksheet
from missouri_ordered_age65 import Missouri2028Age65Facts
from missouri_ordered_intervals import interval_search_cells
from missouri_ordered_two_years import CALC_2029, CASE_2029, SEARCH_2029
from missouri_two_year_worksheet import CALC_2028, CASE_2028, _BASIS_CELLS
from missouri_worksheet import CALC, _FINE, _INDEXED_FEDERAL, _LINKED_OPENING, _PER_CENT, _calculation_cells, _case_cells
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast


FOLLOWUP = 'Missouri 2029 Evidence'
FOLLOWUP_VERSION = 'private-shared-missouri-age65-2029-v1'


def _receipt(
    digest: str, controls: dict[str, tuple[str, bool]],
) -> dict[str, object]:
    """Check the typed literals and values of linked sources before authorizing 2029."""
    cells: dict[str, object] = {
        'A1': 'Private 2029 Missouri review evidence', 'A2': 'Shared source workbook SHA-256', 'B2': digest,
        'A3': 'Checked 2029 sources match', 'A4': 'Current cash year', 'B4': 2029,
        'A5': 'Binding version', 'B5': FOLLOWUP_VERSION,
        'A6': 'Federal source', 'B6': 'https://www.irs.gov/irb/2026-48_IRB',
        'A7': 'Ordinary aged standard deduction', 'B7': 'https://uscode.house.gov/us/usc/t26/s63/',
        'A8': 'Temporary federal senior deduction', 'B8': 'https://uscode.house.gov/us/usc/t26/s151/',
        'A9': 'Checked source', 'B9': 'Matches',
    }
    for row, (ref, (expected, formula)) in enumerate(controls.items(), 10):
        shape = f'_xlfn.ISFORMULA({ref})'
        if not formula:
            shape = f'NOT({shape})'
        cells.update({f'A{row}': ref, f'B{row}': f'=IFERROR(AND({shape},{ref}=({expected})),FALSE())'})
    cells['B3'] = f'=AND(EXACT(B2,"{digest}"),B4=2029,EXACT(B5,"{FOLLOWUP_VERSION}"),B10:B{9 + len(controls)})'
    return cells


def _prior_close_controls() -> dict[str, tuple[str, bool]]:
    """Reconcile the 2028 raw close against the selected draw and payment priorities."""
    case, previous, calc, search = (f"'{name}'!" for name in (CASE_2028, CALC, CALC_2028, AGE65_SEARCH))
    available = f'{previous}B34+ROUND(SUM({case}B11:C11,{case}B14:C14)*100,0)*{_PER_CENT}'
    due_tax = f'{previous}B35+{search}J4'
    due_bills = f'{previous}C35+ROUND({case}B20*100,0)*{_PER_CENT}'
    expected = {
        'B34': f'MAX(0,{search}K4)',
        'B35': f'MAX(0,({due_tax})-({available}))',
        'C35': f'MAX(0,({due_bills})-MAX(0,({available})-({due_tax})))',
        **{f'{col}39': f'ROUND(({case}{col}12-{case}{col}14)*100,0)' for col in 'BC'},
    }
    return {f'{calc}{address}': (expression, True) for address, expression in expected.items()}


def _current_sheets(
    review: MissouriAge65Followup, policy: Missouri2029PolicyForecast, facts: Missouri2029Age65Facts,
    *, source_digest: str, budget: str,
) -> dict[str, dict[str, object]]:
    """Compile 2029 formulas against the actual preceding close and fixed dated prices."""
    annual = review.annual_2029
    quote = annual.funding.quote
    case, calc, prior, search = (f"'{name}'!" for name in (CASE_2029, CALC_2029, CALC_2028, SEARCH_2029))
    joint = f'{case}B5="Joint"'
    wages = {f'{col}11': 0 for col in 'BC'}
    healthcare = {f'{col}{row}': 0 for col in 'BC' for row in (39, 40)}
    for col, draw, amount in zip('BC'[:len(quote.draws)], quote.draws, facts.healthcare_by_owner, strict=True):
        wages[f'{col}11'] = draw.income.federal_ordinary_before_social_security
        healthcare.update({f'{col}39': amount, f'{col}40': int(draw.income.age >= 65)})
    fixed = {'B6': 1, 'B7': annual.funding.first_owner, 'B15': policy.federal_index,
             'B16': quote.federal_payroll_tax, **wages, **healthcare}
    opening = {cell: f'{prior}{ref}' for cell, ref in _LINKED_OPENING.items()}
    opening.update({'B5': f"'{CASE_2028}'!B5", 'C10': f'IF({joint},{prior}C38,0)'})
    authorized = Decimal(review.certified_capacity_cents).scaleb(-2)
    access = {f'{col}13': f'IF({case}B7={owner},MIN({prior}{col}39/100,{authorized:f}),0)'
              for owner, col in enumerate('BC', 1)}
    scheduled = Decimal(annual.bills_due_cents).scaleb(-2) - sum(facts.healthcare_by_owner, Decimal(0))
    expense = shared_other_bills(budget, review.dated_expense, scheduled)
    links = {**opening, **access, 'B41': expense, 'B20': f'ROUND(SUM({case}B39:C39,{case}B41),2)'}
    calculation = _calculation_cells(
        policy.state_chart, case_sheet=CASE_2029, opening_sheet=CALC_2028, search_sheet=SEARCH_2029,
        automatic=True, age65_review=True, followup=True,
    )
    original_guard = calculation['B2'][1:]
    original_2027 = _calculation_cells(policy.state_chart)
    controls = {f'{case}{cell}': (str(value), False) for cell, value in fixed.items()}
    controls.update({f'{case}{cell}': (source, True) for cell, source in links.items()})
    controls.update(_prior_close_controls())
    # The admitted index leaves the published federal basis in whole cents.
    for address in _BASIS_CELLS:
        expected = original_2027[address]
        indexed = address in _INDEXED_FEDERAL
        if indexed:
            expected = int(Decimal(expected) * policy.federal_index)
            calculation[address] = f'=IFERROR(ROUND(\'{CALC}\'!{address}*{case}B15,0),0)'
        controls[f'{calc}{address}'] = str(expected), indexed
    for col, filing in zip('BC', ('MFJ', 'Single'), strict=True):
        base = FEDERAL_STANDARD_DEDUCTIONS_2027[filing][1] * 100
        calculation[f'{col}71'] = f'=ROUND(\'{CALC}\'!{col}71*{case}B15,0)'
        controls[f'{calc}{col}71'] = str(int(Decimal(base) * policy.federal_index)), True
    calculation.update({
        'A1': '2029 tax and cash forecast with ordinary age deduction',
        'B2': f'=IFERROR(IF(\'{CASE_2028}\'!B22<>"Ready","Complete the 2028 review first",'
              f'IF(AND(_xlfn.ISFORMULA(\'{FOLLOWUP}\'!B3),\'{FOLLOWUP}\'!B3,{shared_budget_guard(budget)}),({original_guard}),'
              '"Restore the reviewed 2029 dates, basis or input links")),"Restore the reviewed 2029 evidence")',
        'A9': 'Standard deduction with indexed age amount (cents)',
        'B9': f'=IF({joint},B42+B71*SUM({case}B40:C40),C42+C71*{case}B40)',
        'A42': '2029 indexed standard deduction', 'A43': '2029 indexed AMT exemption',
        'A71': 'Additional aged standard deduction per person (cents)',
        'A72': 'Separate federal senior deduction expires before 2029', 'B72': 0,
    })
    controls[f'{calc}B72'] = '0', False
    for col, age in zip('BC'[:len(facts.year_end_ages)], facts.year_end_ages, strict=True):
        controls[f'{case}{col}10'] = str(age - 1), True
        # Keep the age confirmation and the actual close distinct.
        controls[f'{prior}{col}38'] = str(age - 1), True
    draw_search, interval_controls = interval_search_cells(CASE_2029, CALC_2029, review.intervals, age65_review=True)
    ready = f'{calc}B2="Ready"'
    draw_search.update({
        'G6': f'=IF({ready},ROUND({case}B16*1000000,0)*{_FINE // 1000000},0)',
        'H6': f'=IF({ready},{prior}B34,0)',
        'I6': f'=IF({ready},{prior}B35+{prior}C35+ROUND({case}B20*100,0)*{_PER_CENT},0)',
    })
    controls.update({f'{search}{cell}': (str(value), False) for cell, value in interval_controls.items()})
    current = _case_cells(
        policy.state_chart, {**fixed, **{cell: f'={value}' for cell, value in links.items()}},
        calculation_sheet=CALC_2029, search_sheet=SEARCH_2029, automatic=True,
    )
    selected_guard = current['B22'][1:]
    current.update({
        'A1': 'Private Missouri cash forecast for 2029',
        'A2': 'Uses the actual 2028 closing cash, owner balances, and unpaid amounts.',
        'A3': 'The regular age deduction continues. The temporary federal deduction ended in 2028.',
        'B22': f'=IF({selected_guard}<>"Ready",{selected_guard},IF(AND({calc}B26={search}J4,'
               f'{calc}B27-{calc}B28-SUM({calc}C32:C33)={search}K4),"Ready","Selected taxes or cash differ"))',
        'A39': '2029 healthcare cash cost by owner', 'B39': fixed['B39'], 'A40': 'Confirm ordinary age deduction (1)',
        'A41': 'Other current bills including dated expenses', 'A42': 'Standard deduction including age',
        'B42': f'=IF(B22="Ready",{calc}B9/100,"")',
        'A43': 'Separate federal senior deduction', 'B43': f'=IF(B22="Ready",{calc}B72/100,"")',
        'A45': 'Draw selection', 'B45': f'=IF(B22="Ready",{search}B7,"")',
        'D10': 'Use the actual tax ages from the 2028 closing.', 'D14': 'Finds the first funded cent or least unpaid amount.',
        'D16': 'The 2028 close carries fractional cash and unpaid amounts into this year.',
    })
    return {CASE_2029: current, CALC_2029: calculation, SEARCH_2029: draw_search,
            FOLLOWUP: _receipt(source_digest, controls)}


def build_missouri_shared_2029_age65_donor(
    source: Path, output: Path, policy: Missouri2029PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, facts_2029: Missouri2029Age65Facts,
    *, access_2028: Decimal, access_2029: Decimal,
) -> MissouriAge65Followup:
    """Prepare a separate dated donor with an independently reconciled 2029 search."""
    if output.suffix != '.xlsx' or output.exists() or output.resolve() == source.resolve():
        raise ValueError('Use a separate new .xlsx for the 2029 Missouri donor.')
    if not isinstance(policy, Missouri2029PolicyForecast):
        raise ValueError('Supply the explicit 2029 continuation forecast.')
    layout = read_shared_age65_layout(source)
    prior = prepare_missouri_age65_draw_certificate(
        source, policy.prior, facts_2027, facts_2028, access_2028=access_2028, expected_layout=layout,
    )
    binding = shared_age65_binding(source, prior.review)
    result = settle_missouri_age65_followup(source, prior, policy, facts_2029, access_2029=access_2029)
    budget = '' if binding['B6'] == 'Fixed' else str(binding['B6'])
    sheets = _current_sheets(result, policy, facts_2029, source_digest=prior.review.first.source_sha256, budget=budget)
    _write_age65_worksheet(output, prior.review, certificate=prior, binding=binding, appended=sheets)
    return result
