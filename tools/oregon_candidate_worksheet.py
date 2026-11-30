"""Author an isolated Oregon income tax quote for a supplied funding candidate."""

from collections.abc import Callable

from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import (
    JOINT_AGE_OR_BLIND_INCREASE, SINGLE_AGE_OR_BLIND_INCREASE,
    OregonIncomeBasis, _FEDERAL_SUBTRACTION_CAPS, _INCOME_SCHEDULES, _federal_agi_boundaries, _income_chart,
)

from healthcare import credit_from, magi


SCHEDULE = 'Oregon_Schedule'
YEAR = 2027
SINGLE_SCHEDULE_ROW = 8
JOINT_SCHEDULE_ROW = 9
CAP_ROW = 13
SINGLE_CHART_ROW = 21
JOINT_CHART_ROW = 27
_WRONG_INPUT = 'Check Oregon candidate inputs'


def schedule_cells(*, basis: OregonIncomeBasis | None = None,
                   forecast: OregonIndexedIncomeForecast | None = None,
                   tax_year: int = YEAR) -> dict[str, str | int | float]:
    """Export the named schedule for one explicit tax year."""
    if type(tax_year) is not int or tax_year < YEAR:
        raise ValueError('An Oregon schedule needs a tax year of 2027 or later.')
    if (basis is None) == (forecast is None):
        raise ValueError('Choose one explicit Oregon income basis.')
    if forecast is None:
        if tax_year != YEAR or basis is not OregonIncomeBasis.LEGISLATIVE_REVENUE_2026:
            raise ValueError('Use the legislative schedule for the nominal Oregon candidate.')
        schedule = _INCOME_SCHEDULES[basis]
        charts = (_income_chart(False, basis), _income_chart(True, basis))
        caps = _FEDERAL_SUBTRACTION_CAPS
        observed = 2026
        detail = 'Nominal forecast using the February 2026 Legislative Revenue Office schedule'
    else:
        if not isinstance(forecast, OregonIndexedIncomeForecast) or forecast.year != tax_year:
            raise ValueError(f'Use an Oregon CPI-U forecast for {tax_year}.')
        basis = OregonIncomeBasis.STATUTORY_INDEX_FORECAST
        schedule = forecast
        charts = (forecast.single_chart, forecast.joint_chart)
        caps = forecast.federal_subtraction_caps
        observed = forecast.observed_through_year
        detail = forecast.formula_version

    single_exemption, single_caps = _federal_agi_boundaries(False)
    joint_exemption, joint_caps = _federal_agi_boundaries(True)
    cells = {
        'A1': 'Tax year', 'B1': tax_year,
        'A2': 'Named income basis', 'B2': basis.value,
        'A3': 'Income assumption year', 'B3': observed,
        'A4': 'Schedule detail', 'B4': detail,
        'A7': 'Filing status', 'B7': 'Base deduction', 'C7': 'Age or blindness increase',
        'D7': 'Exemption AGI limit', 'E7': 'Exemption credit',
        'A12': 'Federal tax subtraction', 'B12': 'Single AGI reaches', 'C12': 'Joint AGI reaches', 'D12': 'Cap',
    }
    if forecast is not None:
        cells.update({'A5': 'Assumed CPI-U average', 'B5': str(forecast.cpi_u_average)})

    for row, filing, deduction, increase, limit, people in (
        (SINGLE_SCHEDULE_ROW, 'Single', schedule.single_deduction, SINGLE_AGE_OR_BLIND_INCREASE, single_exemption, 1),
        (JOINT_SCHEDULE_ROW, 'MFJ', schedule.joint_deduction, JOINT_AGE_OR_BLIND_INCREASE, joint_exemption, 2),
    ):
        for column, value in zip('ABCDE', (filing, deduction, increase, limit, people * schedule.exemption_credit),
                                 strict=True):
            cells[f'{column}{row}'] = value

    for row, (single, joint) in enumerate(zip(single_caps, joint_caps, strict=True), CAP_ROW):
        cells.update({f'B{row}': single, f'C{row}': joint})
    for row, cap in enumerate(caps, CAP_ROW):
        cells[f'D{row}'] = cap
    for start, chart, filing in zip((SINGLE_CHART_ROW, JOINT_CHART_ROW), charts, ('Single', 'MFJ'), strict=True):
        cells.update({f'A{start - 1}': filing + ' maximum taxable income', f'B{start - 1}': 'Base tax',
                      f'C{start - 1}': 'Excess over', f'D{start - 1}': 'Rate'})
        for row, (upper, base, excess, rate) in enumerate(chart, start):
            cells.update({f'A{row}': upper if row < start + 3 else 'No maximum',
                          f'B{row}': base, f'C{row}': excess, f'D{row}': rate})
    return cells


def candidate_formulas(ref: Callable[[str], str], *, validate: bool = True,
                       schedule_ref: Callable[[str], str] | None = None) -> dict[str, str]:
    """Quote one modeled draw with federal regular tax, gains tax and AMT.

    The candidate's federal inputs cover the planner's regular return and ACA
    credit. Federal payroll tax and NIIT enter the cash liability separately.
    A workbook with its own readiness guard may supply validated candidate facts.
    Pass a dated schedule when authoring a quote outside the one-year preview.
    """
    def value(key: str) -> str:
        """Group expressions when the caller's reference is more than one cell."""
        return f'({ref(key)})'

    def schedule(address: str) -> str:
        """Keep all schedule references constant when copying a candidate row."""
        if schedule_ref is not None:
            return schedule_ref(address)
        return f'{SCHEDULE}!${address[0]}${address[1:]}'

    def age(key: str) -> str:
        """Require a whole age at January 1 after the tax year."""
        item = value(key)
        return f'AND(ISNUMBER({item}),{item}>=0,{item}=INT({item}))'

    filing = value('filing')
    joint = f'EXACT({filing},"MFJ")'
    single = f'EXACT({filing},"Single")'
    primary_flags = f'ISLOGICAL({value("primary_blind")})'
    spouse = value('spouse_blind')
    single_spouse = f'ISBLANK({value("spouse_age")})'
    if schedule_ref is not None:
        single_spouse = f'OR({single_spouse},{value("spouse_age")}="")'
    spouse_flags = f'IF({joint},{age("spouse_age")},AND({single_spouse},NOT({spouse})))'
    numeric = ','.join(
        f'ISNUMBER({value(key)}),{value(key)}>=0' for key in (
            'federal_income_tax', 'niit', 'federal_payroll_tax', 'gross_social_security', 'taxable_social_security',
            'tax_exempt_interest', 'enrollment_premium', 'benchmark_premium', 'poverty_guideline',
            'oregon_additions', 'oregon_subtractions',
        )
    )
    resident, standard = value('full_year_resident'), value('uses_standard_deduction')
    agi = value('federal_agi')
    social = value('taxable_social_security')
    year = value('year')
    basis = value('basis')
    known_bases = ','.join(f'EXACT({basis},"{name.value}")' for name in (
        OregonIncomeBasis.LEGISLATIVE_REVENUE_2026, OregonIncomeBasis.STATUTORY_INDEX_FORECAST,
    ))
    legacy_year = f'{year}={YEAR},' if schedule_ref is None else ''
    guard = (
        f'AND(ISNUMBER({year}),{legacy_year}{year}={schedule("B1")},OR({known_bases}),EXACT({basis},{schedule("B2")}),'
        f'EXACT({value("state")},"OR"),OR({single},{joint}),'
        f'ISLOGICAL({resident}),{resident},ISLOGICAL({standard}),{standard},'
        f'{age("primary_age")},{primary_flags},ISLOGICAL({spouse}),{spouse_flags},'
        f'ISNUMBER({agi}),{numeric},{social}<={value("gross_social_security")})'
    )
    # GESTEP preserves exact comparison behavior at the cap and bracket boundaries.
    tier = '1+' + '+'.join(f'GESTEP({agi},IF({joint},{schedule(f"C{r}")},{schedule(f"B{r}")}))'
                           for r in range(CAP_ROW, CAP_ROW + 5))
    cap = f'INDEX({SCHEDULE}!$D${CAP_ROW}:$D${CAP_ROW + 5},{tier})'
    if schedule_ref is not None:
        caps = ','.join(schedule(f'D{row}') for row in range(CAP_ROW, CAP_ROW + 6))
        cap = f'CHOOSE({tier},{caps})'
    deduction_additions = (f'(--({value("primary_age")}>=65)+--{value("primary_blind")}'
                           f'+IF({joint},--({value("spouse_age")}>=65)+--{spouse},0))')

    def profile_figure(column: str) -> str:
        """Read a deduction or exemption figure for the candidate's filing status."""
        return f'IF({joint},{schedule(f"{column}{JOINT_SCHEDULE_ROW}")},{schedule(f"{column}{SINGLE_SCHEDULE_ROW}")})'

    taxable = value('taxable_income')

    def chart(first: int) -> str:
        """Use the inclusive upper bound and the published base for that bracket."""
        expr = ''
        for row in reversed(range(first, first + 4)):
            tax = f'{schedule(f"B{row}")}+({taxable}-{schedule(f"C{row}")})*{schedule(f"D{row}")}'
            expr = f'IF(GESTEP({schedule(f"A{row}")},{taxable}),{tax},{expr})' if expr else tax
        return expr

    federal_tax = value('federal_income_tax')
    credit = value('allowable_aca')
    formulas = {
        'basis_used': schedule('B2'),
        'assumption_year': schedule('B3'),
        'aca_magi': magi(agi, value('gross_social_security'), social, value('tax_exempt_interest')),
        'allowable_aca': credit_from(value('aca_magi'), value('enrollment_premium'), value('benchmark_premium'),
                                     value('poverty_guideline'), year),
        'oregon_agi': f'{agi}+{value("oregon_additions")}-{social}-{value("oregon_subtractions")}',
        'standard_deduction': f'{profile_figure("B")}+{profile_figure("C")}*{deduction_additions}',
        'eligible_federal_tax': f'MAX(0,{federal_tax}-{credit})',
        'federal_subtraction': f'MIN({value("eligible_federal_tax")},{cap})',
        'taxable_income': f'MAX(0,{value("oregon_agi")}-{value("standard_deduction")}-{value("federal_subtraction")})',
        'gross_oregon_tax': f'IF({joint},{chart(JOINT_CHART_ROW)},{chart(SINGLE_CHART_ROW)})',
        'exemption_credit': f'IF(GESTEP({profile_figure("D")},{agi}),MIN({profile_figure("E")},{value("gross_oregon_tax")}),0)',
        'oregon_tax': f'{value("gross_oregon_tax")}-{value("exemption_credit")}',
        'tax_due': f'SUM({federal_tax},{value("niit")},{value("federal_payroll_tax")},{value("oregon_tax")})',
    }
    if not validate:
        return formulas
    status = f'IF(IFERROR({guard},FALSE()),"OK","{_WRONG_INPUT}")'
    return {'status': status, **{key: f'IF({value("status")}="OK",{formula},"")' for key, formula in formulas.items()}}
