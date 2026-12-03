"""Reprice the first prepared Missouri age-65 transition in a private macro-free workbook."""

from decimal import Decimal
from pathlib import Path

from author_model import author
from missouri_ordered_age65 import Missouri2028Age65Facts, MissouriOrderedAge65Transition, settle_missouri_ordered_age65
from missouri_ordered_review import _expected_case
from missouri_two_year_worksheet import CALC_2028, CASE_2028, RECEIPT, _draw_cells, _proof_cells
from missouri_worksheet import CALC, CASE, _FINE, _LINKED_OPENING, _calculation_cells, _case_cells
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast


def _later_facts(review: MissouriOrderedAge65Transition) -> dict[str, object]:
    """Turn the already reviewed second-year facts into prepared worksheet literals."""
    annual, paid = review.second, review.facts_2028
    quote = annual.funding.quote
    scheduled = Decimal(annual.bills_due_cents).scaleb(-2) - sum(owner.cash_cost for owner in paid.owners)
    values = {
        'B6': 1, 'B7': review.first.traditional_owner, 'B15': review.policy.federal_index,
        'B16': quote.federal_payroll_tax, 'B41': scheduled,
        **{f'{col}{row}': 0 for col in 'BC' for row in (11, 13, 39, 40)}, **_draw_cells(annual),
    }
    for col, access, owner in zip('BC'[:len(paid.owners)], quote.draws, paid.owners, strict=True):
        values.update({
            f'{col}11': access.income.federal_ordinary_before_social_security,
            f'{col}13': access.accessible_balance,
            f'{col}39': owner.cash_cost, f'{col}40': int(owner.confirmed_senior_deduction),
        })
    return values


def _senior_tax_cells(review: MissouriOrderedAge65Transition) -> dict[str, object]:
    """Price the regular aged deduction and a separate nominal federal deduction."""
    case = f"'{CASE_2028}'!"
    joint = f'{case}B5="Joint"'
    aged = f'SUM({case}B40:C40)'
    agi = f'ROUND(SUM({case}B11:C11,{case}B14:C14)*100,0)'
    cells = _calculation_cells(review.policy.state_chart, case_sheet=CASE_2028, opening_sheet=CALC, age65_review=True)
    guard = cells['B2'][1:]
    cells.update({
        'A1': '2028 age-65 tax and cash forecast',
        'B2': f'=IFERROR(IF(AND({case}B40=IF({case}B10=64,1,0),'
              f'{case}C40=IF(AND({joint},{case}C10=64),1,0),{aged}>=1,{agi}<=IF({joint},B75,C75)),'
              f'{guard},"Check senior eligibility and income scope"),"Check the reviewed senior inputs")',
        'A9': 'Standard deduction with indexed age amount (cents)',
        'B9': f'=IF({joint},B42+B71*{aged},C42+C71*{aged})',
        'B10': '=MAX(0,B8-B9-B72)',
        'B12': '=B74*26',
        'A71': 'Indexed additional standard deduction per eligible owner (cents)',
        'B71': f'=ROUND(\'{CALC}\'!B71*{case}B15,0)',
        'C71': f'=ROUND(\'{CALC}\'!C71*{case}B15,0)',
        'A72': 'Separate federal Schedule 1-A deduction (cents)',
        'B72': f'=IF(B2="Ready",{aged}*B73,0)',
        'A73': 'Nominal 2028 Schedule 1-A amount per eligible owner (cents)', 'B73': 600_000,
        'A74': 'AMT taxable income after exemption (cents)',
        'B74': f'=MAX(0,B8-IF({joint},B43,C43))',
        'A75': 'Senior deduction phaseout begins above (cents)', 'B75': 15_000_000, 'C75': 7_500_000,
        'A76': 'Federal senior deduction source', 'B76': 'https://uscode.house.gov/us/usc/t26/s151/',
        'A77': 'Federal AMT treatment', 'B77': 'https://www.irs.gov/pub/irs-prior/f6251--2025.pdf',
    })
    return cells


def build_missouri_age65_worksheet(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal,
) -> MissouriOrderedAge65Transition:
    """Compile a fixed receipt from the confirmed ordered transition and reprice it with formulas."""
    if output.suffix != '.xlsx' or output.exists() or output.resolve() == source.resolve():
        raise ValueError('Use a separate new .xlsx for the prepared age-65 review.')
    review = settle_missouri_ordered_age65(source, forecast, facts_2027, facts_2028, access_2028=access_2028)
    first, later = review.first.settlement, review.second
    chart = forecast.state_chart
    if max(chart.base_tax) * _FINE > 2**53 or max(chart.upper_bounds) * 100_000_000 > 2**53:
        raise ValueError('The Missouri forecast exceeds worksheet integer precision.')
    first_calculation = _calculation_cells(chart, age65_review=True)
    first_calculation.update({
        'A71': 'Published 2027 additional standard deduction per eligible owner (cents)',
        'B71': FEDERAL_STANDARD_DEDUCTIONS_2027['MFJ'][1] * 100,
        'C71': FEDERAL_STANDARD_DEDUCTIONS_2027['Single'][1] * 100,
    })
    indexed_aged_cents = {cell: Decimal(first_calculation[cell]) * forecast.federal_index for cell in ('B71', 'C71')}
    if any(amount != amount.to_integral_value() for amount in indexed_aged_cents.values()):
        raise ValueError('The 2028 federal index must leave both aged deductions in whole cents.')
    later_calculation = _senior_tax_cells(review)
    first_values, later_values = _expected_case(review.first), _later_facts(review)
    links = {cell: f"='{CALC}'!{address}" for cell, address in _LINKED_OPENING.items()}
    links.update({'B5': f"='{CASE}'!B5", 'C10': f'=IF(B5="Joint",\'{CALC}\'!C38,0)', 'B20': '=ROUND(SUM(B39:C39,B41),2)'})
    before = _case_cells(chart, first_values)
    after = _case_cells(chart, {**later_values, **links}, calculation_sheet=CALC_2028)
    before.update({
        'A1': 'Prepared Missouri cash close for 2027',
        'A2': 'The 2028 worksheet uses this cash closing and each owner’s remaining balance.',
        'A3': 'Rebuild the workbook after changing reviewed facts.',
    })
    after.update({
        'A1': 'Prepared Missouri age-65 cash review for 2028',
        'A2': 'Ordinary income only. Uses confirmed owner healthcare and the prepared draws.',
        'A3': 'Changing reviewed facts requires a new workbook.',
        'A8': '2028 forecast basis', 'B8': '2027 federal amounts indexed. Missouri chart held nominally.',
        'A15': 'Federal forecast index', 'D15': 'Applies to the regular 2027 federal schedule.',
        'D10': 'The recorded owners turning 65 match the confirmed eligibility below.',
        'D16': 'Prior cash and unpaid amounts link to the 2027 closing.',
        'D20': 'Includes the separate owner healthcare costs shown below.',
        'A39': 'Separate 2028 healthcare cash cost', 'A40': 'Federal senior deduction confirmed (1 = yes)',
        'A41': 'Other current bills before healthcare',
        'A42': 'Standard deduction including age', 'A43': 'Separate federal senior deduction',
        'A44': 'Tentative federal alternative minimum tax',
        'D42': 'Used for federal and Missouri taxable income.',
        'D43': 'Reduces regular federal taxable income.',
    })
    for row, calc, divisor in ((42, 'B9', 100), (43, 'B72', 100), (44, 'B12', 10_000)):
        after[f'B{row}'] = f'=IF(\'{RECEIPT}\'!B11,\'{CALC_2028}\'!{calc}/{divisor},"")'
    for view in (before, after):
        view.update({
            'A14': 'Prepared owner draw', 'D14': 'The draw was selected for these reviewed facts.',
            'D6': 'Full-year Missouri residence, standard deduction and ordinary income.',
        })
        guard = view['B22'][1:]
        view['B22'] = (f'=IF(NOT(\'{RECEIPT}\'!B3),"Reviewed facts changed. Rebuild the workbook",'
                       f'IF({guard}<>"Ready",{guard},IF(\'{RECEIPT}\'!B5,"Ready","Prepared settlement differs")))')
    before['D16'] = 'The prepared payroll keeps the reviewed wage precision.'
    basis = (
        *((f"'{CALC}'!{cell}", first_calculation[cell], False, 0) for cell in ('B71', 'C71')),
        *((f"'{CALC_2028}'!{cell}", later_calculation[cell], False, 0) for cell in ('B73', 'B75', 'C75')),
    )
    quote = later.funding.quote
    results = (
        *((f"'{CALC_2028}'!{cell}", int(amount), True, 0) for cell, amount in indexed_aged_cents.items()),
        (f"'{CASE_2028}'!B20", Decimal(later.bills_due_cents).scaleb(-2), True, 0),
        (f"'{CALC_2028}'!B9/100", quote.missouri.tax.standard_deduction, True, 1e-8),
        (f"'{CALC_2028}'!B72/100", quote.enhanced_senior_deduction, True, 0),
        (f"'{CALC_2028}'!B74/100", quote.federal.amt_taxable, True, 1e-8),
        (f"'{CALC_2028}'!B12/10000", quote.federal.amt_tentative, True, 1e-8),
    )
    receipt = _proof_cells(
        first_calculation, forecast.federal_index, {**first_values, 'B8': before['B8']}, {**later_values, 'B8': after['B8']},
        first, later, reviewed_basis=basis, reviewed_results=results,
        reviewed_displays=(
            (f"'{CASE_2028}'!B42", quote.missouri.tax.standard_deduction, True, 1e-8),
            (f"'{CASE_2028}'!B43", quote.enhanced_senior_deduction, True, 0),
            (f"'{CASE_2028}'!B44", quote.federal.amt_tentative, True, 1e-8),
        ),
    )
    receipt.update({'A1': 'Prepared age-65 evidence', 'A6': 'Source workbook SHA-256', 'B6': review.first.source_sha256})
    sheets = {CASE: before, CASE_2028: after, CALC: first_calculation, CALC_2028: later_calculation, RECEIPT: receipt}
    widths = {CASE: (47, 39, 20, 91), CASE_2028: (47, 54, 20, 91), RECEIPT: (55, 71, 24)}
    author({'order': list(sheets), 'cells': sheets, 'column_widths': widths}, output)
    return review
