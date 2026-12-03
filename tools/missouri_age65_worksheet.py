"""Reprice the first prepared Missouri age-65 transition in a private macro-free workbook."""

from decimal import Decimal
from pathlib import Path

from author_model import author
from missouri_age65_binding import BINDING, read_shared_age65_layout, shared_age65_binding, shared_budget_guard, shared_other_bills
from missouri_age65_intervals import MissouriAge65DrawCertificate, prepare_missouri_age65_draw_certificate
from missouri_ordered_age65 import Missouri2028Age65Facts, MissouriOrderedAge65Transition, settle_missouri_ordered_age65
from missouri_ordered_intervals import interval_search_cells
from missouri_ordered_review import _expected_case
from missouri_two_year_worksheet import CALC_2028, CASE_2028, RECEIPT, _draw_cells, _proof_cells
from missouri_worksheet import CALC, CASE, _FINE, _INDEXED_FEDERAL, _LIMIT, _LINKED_OPENING, _PER_CENT, _calculation_cells, _case_cells
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast


AGE65_SEARCH = 'MO 2028 Draw Search'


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


def _senior_tax_cells(
    review: MissouriOrderedAge65Transition, *, live: bool = False, binding: dict[str, object] | None = None,
) -> dict[str, object]:
    """Price the regular aged deduction and a separate nominal federal deduction."""
    case = f"'{CASE_2028}'!"
    joint = f'{case}B5="Joint"'
    aged = f'SUM({case}B40:C40)'
    draw_row = 13 if live else 14
    agi = f'ROUND(SUM({case}B11:C11,{case}B{draw_row}:C{draw_row})*100,0)'
    cells = _calculation_cells(
        review.policy.state_chart, case_sheet=CASE_2028, opening_sheet=CALC, age65_review=True,
        automatic=live, search_sheet=AGE65_SEARCH,
    )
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
    if live:
        # The receipt checks these fixed values before search admission.
        for address in _INDEXED_FEDERAL:
            cells[address] = f'=IFERROR(ROUND(\'{CALC}\'!{address}*{case}B15,0),0)'
        cells['B72'] = f'={aged}*B73'
        budget = f'{case}B41'
        source_check = f'NOT(_xlfn.ISFORMULA({budget}))'
        if binding is not None:
            address = '' if binding['B6'] == 'Fixed' else str(binding['B6'])
            expected = shared_other_bills(address, Decimal(str(binding['B7'])), Decimal(str(binding['B11'])))
            source_check = (f'AND(_xlfn.ISFORMULA({budget}),_xlfn.ISFORMULA({case}B20),'
                            f'{shared_budget_guard(address)},{budget}=({expected}))')
        budget_check = (f'AND(ISNUMBER({budget}),{source_check},{budget}>=0,{budget}<={_LIMIT},'
                        f'{budget}=ROUND({budget},2),{case}B20=ROUND(SUM({case}B39:C39,{budget}),2))')
        cells['B2'] = (
            f'=IFERROR(IF(NOT(\'{RECEIPT}\'!B5),"Review confirmed facts and the 2027 closing",'
            f'IF({budget_check},{cells["B2"][1:]},"Review other bills and the healthcare link")),'
            '"Review other bills and the healthcare link")'
        )
    return cells


def _live_search_cells(certificate: MissouriAge65DrawCertificate) -> tuple[dict[str, object], dict[str, int]]:
    """Use the actual fine-unit prior close and six-decimal payroll in every quote."""
    cells, bounds = interval_search_cells(CASE_2028, CALC_2028, certificate.spans, age65_review=True)
    case, opening = f"'{CASE_2028}'!", f"'{CALC}'!"
    ready = f'\'{CALC_2028}\'!B2="Ready"'
    cells.update({
        'G6': f'=IF({ready},ROUND({case}B16*1000000,0)*{_FINE // 1000000},0)',
        'H6': f'=IF({ready},{opening}B34,0)',
        'I6': f'=IF({ready},{opening}B35+{opening}C35+ROUND({case}B20*100,0)*{_PER_CENT},0)',
    })
    return cells, bounds


def build_missouri_age65_worksheet(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal,
) -> MissouriOrderedAge65Transition:
    """Compile a fixed receipt from the confirmed ordered transition and reprice it with formulas."""
    if output.suffix != '.xlsx' or output.exists() or output.resolve() == source.resolve():
        raise ValueError('Use a separate new .xlsx for the prepared age-65 review.')
    review = settle_missouri_ordered_age65(source, forecast, facts_2027, facts_2028, access_2028=access_2028)
    _write_age65_worksheet(output, review)
    return review


def build_missouri_age65_live_worksheet(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal,
) -> MissouriAge65DrawCertificate:
    """Compile a certified live spending review while holding the confirmed facts fixed."""
    return _compile_live_age65(source, output, forecast, facts_2027, facts_2028, access_2028=access_2028)


def build_missouri_shared_age65_donor(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal,
) -> MissouriAge65DrawCertificate:
    """Compile a raw two-year donor from the staged shared source without modifying it."""
    layout = read_shared_age65_layout(source)
    return _compile_live_age65(
        source, output, forecast, facts_2027, facts_2028, access_2028=access_2028, shared_layout=layout,
    )


def _compile_live_age65(
    source: Path, output: Path, forecast: Missouri2028PolicyForecast, facts_2027: MissouriOrdered2027Facts,
    facts_2028: Missouri2028Age65Facts, *, access_2028: Decimal, shared_layout: str | None = None,
) -> MissouriAge65DrawCertificate:
    """Verify the selected opening case before authoring the standalone or shared formulas."""
    if output.suffix != '.xlsx' or output.exists() or output.resolve() == source.resolve():
        raise ValueError('Use a separate new .xlsx for the live age-65 review.')
    certificate = prepare_missouri_age65_draw_certificate(
        source, forecast, facts_2027, facts_2028, access_2028=access_2028, expected_layout=shared_layout,
    )
    other_bills = Decimal(certificate.review.second.bills_due_cents - certificate.healthcare_cents).scaleb(-2)
    initial = certificate.settle(other_bills)
    prepared = certificate.review.second
    if initial.funding.owner_draw_cents != prepared.funding.owner_draw_cents or initial.next_opening != prepared.next_opening:
        raise ValueError('The live draw and closing must match the prepared opening case.')
    binding = shared_age65_binding(source, certificate.review) if shared_layout else None
    _write_age65_worksheet(output, certificate.review, certificate=certificate, binding=binding)
    return certificate


def _write_age65_worksheet(
    output: Path, review: MissouriOrderedAge65Transition, *, certificate: MissouriAge65DrawCertificate | None = None,
    binding: dict[str, object] | None = None,
    appended: dict[str, dict[str, object]] | None = None,
) -> None:
    """Share the dated workbook layout and keep separate admission rules for each mode."""
    forecast = review.policy
    live = certificate is not None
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
    later_calculation = _senior_tax_cells(review, live=live, binding=binding)
    first_values, later_values = _expected_case(review.first), _later_facts(review)
    links = {cell: f"='{CALC}'!{address}" for cell, address in _LINKED_OPENING.items()}
    links.update({'B5': f"='{CASE}'!B5", 'C10': f'=IF(B5="Joint",\'{CALC}\'!C38,0)', 'B20': '=ROUND(SUM(B39:C39,B41),2)'})
    before = _case_cells(chart, first_values)
    after = _case_cells(chart, {**later_values, **links}, calculation_sheet=CALC_2028, automatic=live, search_sheet=AGE65_SEARCH)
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
    # The live receipt authorizes search before its display values can be calculated.
    display_allowed = 'B22="Ready"' if live else f"'{RECEIPT}'!B11"
    for row, calc, divisor in ((42, 'B9', 100), (43, 'B72', 100), (44, 'B12', 10_000)):
        after[f'B{row}'] = f'=IF({display_allowed},\'{CALC_2028}\'!{calc}/{divisor},"")'
    for view in (before, after):
        view.update({
            'A14': 'Prepared owner draw', 'D14': 'The draw was selected for these reviewed facts.',
            'D6': 'Full-year Missouri residence, standard deduction and ordinary income.',
        })
        guard = view['B22'][1:]
        view['B22'] = (f'=IF(NOT(\'{RECEIPT}\'!B3),"Reviewed facts changed. Rebuild the workbook",'
                       f'IF({guard}<>"Ready",{guard},IF(\'{RECEIPT}\'!B5,"Ready","Prepared settlement differs")))')
    before['D16'] = 'The prepared payroll keeps the reviewed wage precision.'
    if live:
        after.update({
            'A1': 'Private Missouri age-65 spending review for 2028',
            'A2': 'Change Other current bills on row 41. The search uses confirmed owner healthcare.',
            'A3': 'Rebuild for changes to the recorded people, healthcare or tax facts.',
            'A14': 'Selected owner draw', 'D14': 'The draw uses the earliest funded cent or least unpaid amount.',
            'B39': later_values['B39'], 'A45': 'Draw selection', 'B45': after['B39'],
            'D41': 'Edit this amount in dollars and whole cents. Exclude the confirmed healthcare above.',
        })
        guard = after['B22'][1:]
        calc, search = f"'{CALC_2028}'!", f"'{AGE65_SEARCH}'!"
        balance = f'{calc}B27-{calc}B28-SUM({calc}C32:C33)'
        after['B22'] = (
            f'=IF({guard}<>"Ready",{guard},IF(AND({calc}B26={search}J4,{balance}={search}K4),'
            '"Ready","Selected taxes or cash differ"))'
        )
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
    if certificate is not None:
        search_cells, bounds = _live_search_cells(certificate)
        basis += tuple((f"'{AGE65_SEARCH}'!{cell}", amount, False, 0) for cell, amount in bounds.items())
        results = tuple(item for item in results if item[0].endswith(('B71', 'C71', 'B9/100', 'B72/100')))
        later_values = {cell: value for cell, value in later_values.items() if cell not in ('B14', 'C14', 'B41')}
    receipt = _proof_cells(
        first_calculation, forecast.federal_index, {**first_values, 'B8': before['B8']}, {**later_values, 'B8': after['B8']},
        first, later, reviewed_basis=basis, reviewed_results=results, check_later_closing=not live,
        reviewed_displays=() if live else (
            (f"'{CASE_2028}'!B42", quote.missouri.tax.standard_deduction, True, 1e-8),
            (f"'{CASE_2028}'!B43", quote.enhanced_senior_deduction, True, 0),
            (f"'{CASE_2028}'!B44", quote.federal.amt_tentative, True, 1e-8),
        ),
    )
    receipt.update({'A1': 'Prepared age-65 evidence', 'A6': 'Source workbook SHA-256', 'B6': review.first.source_sha256})
    sheets = {CASE: before, CASE_2028: after, CALC: first_calculation, CALC_2028: later_calculation, RECEIPT: receipt}
    if certificate is not None:
        receipt['A2'] = 'The checked 2027 closing and fixed 2028 basis support the live search.'
        receipt['A5'] = '2027 closing and 2028 tax deductions match'
        for row in (8, 9, 10):
            receipt[f'C{row}'] = f'=IF(\'{CASE_2028}\'!B22="Ready",\'{AGE65_SEARCH}\'!B7,"")' if row == 10 else None
        sheets[AGE65_SEARCH] = search_cells
    widths = {CASE: (47, 39, 20, 91), CASE_2028: (47, 54, 20, 91), RECEIPT: (55, 71, 24)}
    if binding is not None:
        first_calculation['B2'] = (f'=IF(\'{BINDING}\'!B3,({first_calculation["B2"][1:]}),'
                                   '"Restore reviewed Plan Inputs")')
        after['B41'] = f"='{BINDING}'!D4"
        after['A2'] = ('Change retirement spending for the reviewed scenario on Plan Inputs.' if binding['B6'] != 'Fixed'
                       else 'This working Single case uses the reviewed spending on Plan Inputs.')
        after['D41'] = 'Includes reviewed one-time expenses. The separate healthcare costs are shown above.'
        sheets[BINDING] = binding
        widths[BINDING] = (49, 72, 20, 65)
    if appended is not None:
        sheets.update(appended)
        for name in appended:
            widths[name] = (52, 68, 20, 85)
    author({'order': list(sheets), 'cells': sheets, 'column_widths': widths}, output)
