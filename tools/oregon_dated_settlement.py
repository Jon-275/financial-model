"""Author the guarded 2027–2028 Oregon funding and employee payroll preview."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from types import ModuleType

from openpyxl.utils.cell import absolute_coordinate, get_column_letter

import input_order
from oregon_candidate_worksheet import candidate_formulas
from oregon_chart_cutoffs import chart_cutoff_formulas
from oregon_workbook import ACTIVE, SCOPE_CELL
from oregon_year_context import DATED_SCHEDULE, _dated_schedule
import oregon_marketplace_worksheet as marketplace
import oregon_ira_credit_worksheet as ira_credit
import oregon_state_details as details
import oregon_retirement_credit_admission as retirement_credit
from published_tax import indexed
from risk_engine.oregon_calendar import OregonCalendarYear, OregonPolicyCalendar
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from state_catalog import ORDERED_IRA_CREDIT_PREVIEW_EDITOR, ORDERED_PREVIEW_EDITOR, ORDERED_RETIREMENT_GUARD_EDITOR


FIRST_YEAR = 2027
LAST_YEAR = 2028
MIN_OPENING_AGE = 18
MAX_END_AGE = 105
LAST_STRESS_YEAR = 2026 + MAX_END_AGE - MIN_OPENING_AGE
CALENDAR_ID_ROW = LAST_STRESS_YEAR - FIRST_YEAR + 5
CALENDAR_ID_ADDRESS = f'B{CALENDAR_ID_ROW}'
MARKETPLACE_POLICY_CELLS = (f'B{CALENDAR_ID_ROW+2}', f'B{CALENDAR_ID_ROW+3}')
MARKETPLACE_BASIS_ADDRESS = f'B{CALENDAR_ID_ROW+4}'
MARKETPLACE_BASIS = '2027 HHS guideline and IRS contribution table with 2028 prior-year inflation forecast'
HOURS_ROWS = details.HOURS
CASH_SCOPE_ERROR = 'Check Oregon year and funding amounts'
TRIAL_ERROR = 'Choose trial 1 with zero market variation or trial 2201 with fixed inflation settings'
FORECAST = OregonIndexedIncomeForecast(
    year=LAST_YEAR, observed_through_year=2026, cpi_u_average=Decimal('330'),
)
_BENEFIT_SCOPE = 'Use one retired Single year with no Marketplace credit and benefits untaxed at every possible draw'
_BENEFIT_TRIAL = 'Choose trial 1 with fixed inflation and expected returns for this Oregon benefit plan'
_SINGLE_BENEFIT_LIMIT = 'Tax_Tables!$B$176'
QUOTE_COLUMNS = {
    'OregonDeduction': 'AP', 'OregonFederal': 'AQ', 'OregonSubtraction': 'AR',
    'OregonGross': 'AS', 'OregonExemption': 'AT',
}
SCORE_COLUMNS = {'Funded probe': 'AU', 'Prior probe': 'AV', 'Best shortfall probe': 'AW'}
GUARD_COLUMN = 'AX'
CHART_COLUMNS = {
    # The shared Funding_Calc source cache occupies physical BD and BE onward.
    # Put the chart helpers beyond that bank in both ledgers.
    'target': 'BS', 'federal_factor': 'BT', 'ordinary_cutoff': 'BU',
    'amt_cutoff': 'BV', 'cap_cutoff': 'BW', 'agi_cutoff': 'BX',
}


@dataclass(frozen=True, slots=True)
class Year:
    """Identify the exact dated policy record for a compiled cash year."""

    year: int
    columns: dict[str, str]
    full_horizon: bool = False
    marketplace: bool = False
    ordered: bool = False
    ira_credit: bool = False
    stable_benefits: bool = False

    def schedule(self, field: str) -> str:
        """Map legacy cell-address keys to fields in the designated dated row."""
        cell = self.columns[field] + str(2 + self.year - FIRST_YEAR)
        return f'{DATED_SCHEDULE}!{absolute_coordinate(cell)}'

    def employee_payroll(self, row: int) -> str:
        """Compute employee charges from same-year wages, cap and assessable hours."""
        primary, spouse = HOURS_ROWS[self.year]

        def projection(column: str) -> str:
            """Address a base row that the trial compiler can remap."""
            return f'Projection!{absolute_coordinate(column + str(row))}'

        cap = indexed('Tax_Tables!$B$51', 'Tax_Tables!$B$240', projection('B'), projection('H'))
        wage = projection('I')
        covered = f'MIN({cap},{projection("BT")})+MIN({cap},{projection("BU")})'
        hours = [f'IF({projection(wages)}>0,Inputs!{absolute_coordinate(f"B{source}")},0)'
                 for wages, source in (('BT', primary), ('BU', spouse))]
        transit = self.schedule('transit') if self.full_horizon else '0.001'
        return (f'IF({wage}>0,{transit}*({wage}-{projection("J")})'
                f'+({covered})*{self.schedule("leave")}*0.6+SUM({",".join(hours)})*{self.schedule("hours")}*0.5,0)')


def full_horizon_calendar() -> OregonPolicyCalendar:
    """Record the fixed, fictional CPI and payroll assumptions behind the preview."""
    years = (OregonCalendarYear(year=FIRST_YEAR), *(
        OregonCalendarYear(year=year, cpi_u_average=Decimal('330') * Decimal('1.02') ** (year - LAST_YEAR),
                           cpi_observed_through_year=2026, cpi_source='Fictional 2% annual forecast from 2028',
                           paid_leave_total_rate=.01, statewide_hours_rate=.024, payroll_source_year=2027,
                           payroll_source='Forecast holds the 2027 published rates constant')
        for year in range(LAST_YEAR, LAST_STRESS_YEAR + 1)
    ))
    calendar = OregonPolicyCalendar(years=years)
    calendar.require_coverage(FIRST_YEAR, LAST_YEAR, stress_through_year=LAST_STRESS_YEAR)
    return calendar


def record_marketplace_basis(model: ModuleType) -> None:
    """Keep the verified Marketplace rule basis in the dated policy receipt."""
    model.put(DATED_SCHEDULE, 'A' + MARKETPLACE_BASIS_ADDRESS[1:], 'Marketplace policy basis', 'header')
    model.put(DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS, MARKETPLACE_BASIS, 'note')


def configure(model: ModuleType, *, full_horizon: bool = False, with_marketplace: bool = False,
              ordered: bool = False, payroll_editor: str | None = None) -> dict[int, Year]:
    """Write fixed dated assumptions and authorize only the verified fact pattern."""
    if (full_horizon and with_marketplace and (not ordered or payroll_editor is None)
            or ordered and not (full_horizon or with_marketplace)):
        raise ValueError('Use a versioned ordered editor for the Marketplace full horizon.')
    if payroll_editor is not None and not (ordered and full_horizon):
        raise ValueError('Use the ordered full horizon for the Oregon payroll editor.')
    calendar = full_horizon_calendar() if full_horizon else None
    forecasts = (FORECAST,) if calendar is None else tuple(
        year.income_forecast for year in calendar.years if year.income_forecast is not None
    )
    columns, end = _dated_schedule(model, forecasts)
    model.MODULES.append(DATED_SCHEDULE)
    start = len(columns) + 1
    payroll_rates = [('leave', 'Paid Leave total rate', .01, 'paid_leave_total_rate'),
                     ('hours', 'Worker assessment per hour', .024, 'statewide_hours_rate')]
    if full_horizon:
        payroll_rates.append(('transit', 'Statewide transit rate', .001, 'statewide_transit_rate'))
    for index, (key, label, rate, receipt_key) in enumerate(payroll_rates, start):
        column = columns[key] = get_column_letter(index)
        model.put(DATED_SCHEDULE, f'{column}1', label, 'header')
        for row in range(2, end + 1):
            value = rate if calendar is None else calendar.years[row - 2].receipt()['payroll'][receipt_key]
            model.put(DATED_SCHEDULE, f'{column}{row}', value)
    basis = get_column_letter(start + len(payroll_rates))
    model.put(DATED_SCHEDULE, f'{basis}1', 'Payroll basis', 'header')
    model.put(DATED_SCHEDULE, f'{basis}2', 'Published 2027 rates')
    model.put(DATED_SCHEDULE, f'{basis}3', '2028 forecast assumes unchanged state rates')
    if calendar is not None:
        for row, record in enumerate(calendar.years[1:], 3):
            model.put(DATED_SCHEDULE, f'{basis}{row}', f'{record.year} forecast assumes unchanged state rates')
    verified = get_column_letter(start + len(payroll_rates) + 1)
    model.put(DATED_SCHEDULE, f'{verified}1', 'Schedule verified', 'header')
    for row in range(2, end + 1):
        checks = []
        for column in (*columns.values(), basis):
            address = column + str(row)
            value = model.cells[DATED_SCHEDULE].get(address)
            if isinstance(value, str):
                checks.append(f'EXACT({address},"{value}")')
            elif value is not None:
                checks.append(f'AND(ISNUMBER({address}),{address}={value})')
            if full_horizon and value is not None:
                checks.append(f'NOT(_xlfn.ISFORMULA({address}))')
        model.put(DATED_SCHEDULE, f'{verified}{row}', f'=IFERROR(AND({",".join(checks)}),FALSE())')
    columns['verified'] = verified
    with_ira_credit = payroll_editor == ORDERED_IRA_CREDIT_PREVIEW_EDITOR
    if with_ira_credit and with_marketplace:
        raise ValueError('Use the Oregon IRA preview without Marketplace coverage.')
    stable_benefits = full_horizon and payroll_editor == ORDERED_PREVIEW_EDITOR and not with_marketplace
    years = {year: Year(year, columns, full_horizon, with_marketplace and year <= LAST_YEAR, ordered, with_ira_credit,
                        stable_benefits=stable_benefits)
             for year in range(FIRST_YEAR, FIRST_YEAR + end - 1)}
    if calendar is not None:
        model.put(DATED_SCHEDULE, f'A{CALENDAR_ID_ROW}', 'Forecast assumption identity', 'header')
        model.put(DATED_SCHEDULE, CALENDAR_ID_ADDRESS, calendar.identity)
    if not ordered:
        for year, rows in HOURS_ROWS.items():
            for owner, row in zip(('Primary', 'Spouse'), rows, strict=True):
                model.put('Inputs', f'A{row}', f'{owner} Oregon assessable hours in {year}', 'label')
                model.put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
                for column in 'DEF':
                    model.put('Inputs', f'{column}{row}', '', 'input')
                model.put('Inputs', f'G{row}', 'Enter Workers’ Benefit Fund hours for each job with wages.', 'note')
    model.put('Inputs', 'A147', 'Oregon plan scope', 'label')
    if with_marketplace:
        marketplace.configure_inputs(model, ordered=ordered, editor=payroll_editor,
                                     policy_cells=MARKETPLACE_POLICY_CELLS if full_horizon else
                                     (marketplace.GUIDELINE_CHECK, marketplace.CONTRIBUTION_CHECK))
        if payroll_editor in details.NATIVE_MARKETPLACE_VERSIONS:
            record_marketplace_basis(model)
    elif ordered:
        details.configure(model.put, hours_only=True, version=payroll_editor)
    if ordered:
        model.MODULES.append(details.SHEET)
    credit_guard = payroll_editor == ORDERED_RETIREMENT_GUARD_EDITOR
    if credit_guard:
        model.put(details.SHEET, retirement_credit.STATUS_CELL, retirement_credit.worksheet_check(), None)
    model.put('Inputs', SCOPE_CELL, scope_formula(
        years, full_horizon=full_horizon, market_basis=payroll_editor in details.NATIVE_MARKETPLACE_VERSIONS,
        credit_guard=credit_guard,
    ), 'note')
    return years


def bind_cash_basis(model: ModuleType) -> None:
    """Keep the Oregon cash sleeve at cost after deposits and actual withdrawals."""
    sheet = 'Projection'
    for row in range(5, model.END + 1):
        for column, at_par in (('AB', 'IF(Inputs!$B$25>0,1,0)' if row == 5 else f'IF(BC{row-1}>0,1,0)'),
                               ('BD', f'BC{row}')):
            address = f'{column}{row}'
            original = model.cells[sheet].get(address)
            if original is not None:
                model.put(sheet, address, model.active(row, f'IF({ACTIVE},{at_par},{original[1:]})'))


def _literal_plan_entry(row: int) -> str:
    """Check the typed scenario value and the protected Inputs relay."""
    cells = [f"'{input_order.SHEET}'!{absolute_coordinate(input_order.ENTRIES[f'{column}{row}'])}"
             for column in 'DEF']
    selected = f'CHOOSE(B4,{",".join(cells)})'
    calculated = ','.join(f'_xlfn.ISFORMULA({cell})' for cell in cells)
    return (f'AND(ISNUMBER({selected}),NOT(CHOOSE(B4,{calculated})),'
            f'_xlfn.ISFORMULA(B{row}),{selected}=B{row})')


def _stable_benefit_input() -> str:
    """Prove the first cash year stays below the federal benefit-tax threshold."""
    # The existing ordinary checks require taxable-first draws, brokerage at
    # cost, no other income, no payroll HSA and no conversion. Opening
    # traditional dollars bound all candidate income before positive benefits.
    benefit = '(B44*(1+B14))'
    return (f'OR(B44=0,AND(EXACT(B137,"Single"),B53=B8+1,B10<=B53,B45=B53,B53>=62,B53<=70,'
            f'B101=0,{_literal_plan_entry(44)},{_literal_plan_entry(45)},'
            f'GESTEP({benefit},{retirement_credit.SINGLE_PENSION_CAP}),'
            f'ISNUMBER({_SINGLE_BENEFIT_LIMIT}),{_SINGLE_BENEFIT_LIMIT}=25000,'
            f'NOT(_xlfn.ISFORMULA({_SINGLE_BENEFIT_LIMIT})),'
            f'GESTEP({_SINGLE_BENEFIT_LIMIT},B26+{benefit}/2)))')


def _stable_benefit_cash(p: Callable[[str], str], traditional: str) -> str:
    """Recheck the actual annual or selected-trial capacity and benefit."""
    benefit = p('N')
    return (f'OR(Inputs!$B$44=0,AND({p("B")}={FIRST_YEAR},EXACT({p("F")},"Single"),{p("I")}=0,'
            f'ISNUMBER({benefit}),GESTEP({benefit},{retirement_credit.SINGLE_PENSION_CAP}),'
            f'GESTEP({_SINGLE_BENEFIT_LIMIT},{traditional}+{benefit}/2)))')


def scope_formula(years: dict[int, Year], *, full_horizon: bool = False, market_basis: bool = False,
                  credit_guard: bool = False) -> str:
    """Report a scope error before an unsupported base year can start evaluating."""
    federal = 'Tax_Tables!'
    single_rates = federal + '$D$144:$D$150'
    joint_rates = federal + '$D$6:$D$12'
    amt_rates = federal + '$B$82:$B$84'
    max_federal_slope = marketplace.MAX_FEDERAL_SLOPE if years[FIRST_YEAR].marketplace else '0.75'
    ordered = years[FIRST_YEAR].ordered
    stable_benefits = years[FIRST_YEAR].stable_benefits
    no_benefits = '' if stable_benefits else 'B44=0,'
    checks = [
        ('AND(B130=2026,B53>B8,B53<=B8+2,Tax_Tables!$B$219=1)', 'Use opening year 2026 and end in 2027 or 2028'),
        (f'AND({years[FIRST_YEAR].schedule("verified")},OR(B53=B8+1,{years[LAST_YEAR].schedule("verified")}))',
         'Restore the Oregon income and payroll schedule'),
        (f'AND(COUNT({single_rates},{joint_rates},{amt_rates})=17,MIN({single_rates},{joint_rates},{amt_rates})>=0,'
         f'MAX(SUM({single_rates}),SUM({joint_rates}),(1+{federal}$B$82)*MAX({federal}$B$83:$B$84))<={max_federal_slope},'
         f'{federal}$B$190>=0)', 'Review the federal rates for the Oregon preview'),
        ('AND(B53<=71,OR(B137="Single",AND(B9+B53-B8<=71,B54>=B53)),B68=0)',
         'Use ages before required distributions and without early periodic payments or a survivor year'),
        (f'AND({no_benefits}B46=0,B47=0,B52=0,B127=0,B34=0,B27=0,B35=0,B48=1)',
         'Use ordinary wages, taxable-first draws and no Roth balances, payroll HSA or conversions'),
        ('AND(B116=0,OR(B137="Single",B117=0),B14>=0)', 'Use no Marketplace credit and nonnegative inflation'),
        ('AND(B51=B25,Asset_Allocation!B99=0,Asset_Allocation!C99=0,'
         'MAX(Asset_Allocation!B104:C105)=0)', 'Use brokerage at cost with zero returns and investment income'),
    ]
    if years[FIRST_YEAR].marketplace:
        checks[5:6] = marketplace.scope_checks(
            ordered=ordered, stress_coverage=full_horizon,
            policy_cells=MARKETPLACE_POLICY_CELLS if full_horizon else
            (marketplace.GUIDELINE_CHECK, marketplace.CONTRIBUTION_CHECK),
        )
    elif ordered:
        check = details.reference(details.POLICY_CHECK)
        checks.append((f'AND(_xlfn.ISFORMULA({check}),{check})', 'Restore the Oregon year or adult on State Details'))
    if market_basis:
        basis = f'{DATED_SCHEDULE}!{MARKETPLACE_BASIS_ADDRESS}'
        checks.append((f'AND(NOT(_xlfn.ISFORMULA({basis})),EXACT({basis},"{MARKETPLACE_BASIS}"))',
                       'Restore the Oregon Marketplace forecast basis'))
    if full_horizon:
        first, last = years[FIRST_YEAR].schedule('verified'), years[LAST_STRESS_YEAR].schedule('verified')
        dates = first + ':' + last.split('!', 1)[1]
        checks[0:2] = (
            (f'AND(B130=2026,B8>={MIN_OPENING_AGE},B53>B8,B53<={MAX_END_AGE},Tax_Tables!$B$219=1)',
             'Use opening year 2026, opening age 18 or older and an end age through 105'),
            (f'COUNTIF({dates},TRUE())={len(years)}', 'Restore the dated Oregon income and payroll schedule'),
        )
        checks[3] = ('AND(OR(B137="Single",AND(B54>=B53,B9+B53-B8<=120)),B68=0)',
                     'Use a plan without a survivor year or early periodic payments')
        checks.append(('Tax_Tables!$B$84>=Tax_Tables!$B$83', 'Review the federal alternative minimum tax rates'))
        checks.append(('B10<=B8+3', 'Finish working by the 2029 cash year'))
    for offset, (primary, spouse) in enumerate(HOURS_ROWS.values(), 1):
        base_year = '' if ordered and full_horizon else f'B53>=B8+{offset},'
        working = f'AND({base_year}B8+{offset}<B10,B12*(1+B13)^{offset}>0)'
        joint = 'AND(B137="Joint",B11=2)'
        first = f'AND({working},OR(NOT({joint}),B126>0))'
        second = f'AND({working},{joint},B126<1)'
        for row, has_wages in ((primary, first), (spouse, second)):
            if ordered:
                raw = details.selected(row)
                absent = f'AND(B{row}=0,OR(ISBLANK({raw}),{details.literal(row)}))'
                required = f'IF({has_wages},AND({details.literal(row)},B{row}>=0,B{row}<=8784),{absent})'
                ready = required if full_horizon else f'IF(B53<B8+{offset},TRUE(),{required})'
            else:
                ready = f'IF({has_wages},AND(ISNUMBER(INDEX(D{row}:F{row},1,B4)),B{row}>=0,B{row}<=8784),TRUE())'
            checks.append((
                ready,
                'Enter assessable hours for each Oregon worker and year',
            ))
    if years[FIRST_YEAR].ira_credit:
        checks[4] = (
            'AND(B44=0,B46=0,B47=0,B127=0,B34=0,B27=0,B35=0,B48=1)',
            'Use ordinary income, taxable-first draws and no Roth balances, payroll HSA or conversions',
        )
        checks.extend(ira_credit.scope_checks())
    if credit_guard:
        status = details.reference(retirement_credit.STATUS_CELL)
        checks.append((f'AND(_xlfn.ISFORMULA({status}),{status})', retirement_credit.MESSAGE))
    if stable_benefits and not years[FIRST_YEAR].ira_credit:
        checks.append((_stable_benefit_input(), _BENEFIT_SCOPE))
    result = '"OK"'
    for condition, message in reversed(checks):
        result = f'IF({condition},{result},"{message}")'
    return f'=IFERROR(IF(EXACT(B136,"OR"),{result},""),"Check Oregon plan inputs")'


def trial_gate(annual_validation: str, *, full_horizon: bool = False, with_marketplace: bool = False,
               ordered: bool = False) -> str:
    """Allow only expected-return inspection and preserve Medicare history."""
    if full_horizon:
        if ordered and not with_marketplace:
            benefit_plan = f'AND(EXACT(Inputs!$J$1,"{ORDERED_PREVIEW_EDITOR}"),Inputs!$B$44>0)'
            expected = ('AND(Risk_Trials!$B$3=1,Risk_Settings!$B$31=0,Risk_Settings!$B$32=0,'
                        '$F$3=Inputs!$B$53,Trial_Inputs!$B$44=Inputs!$B$44,Trial_Inputs!$B$45=Inputs!$B$45)')
            annual_validation = (f'IF(AND({benefit_plan},NOT({expected})),"{_BENEFIT_TRIAL}",'
                                 f'{annual_validation})')
        return (f'IF(Inputs!$B$129<>"OK",Inputs!$B$129,IF(AL5<>"OK",AL5,'
                'IF(NOT(AND(EXACT(Inputs!$B$136,Trial_Inputs!$B$136),'
                'EXACT(Inputs!$B$137,Trial_Inputs!$B$137))),"Check trial inputs",'
                'IF(AND(Inputs!$B$137="Joint",OR(Inputs!$B$54<$F$3,Inputs!$B$9+$F$3-Inputs!$B$8>120)),'
                f'"Check survivor and spouse ages for this Oregon trial",{annual_validation}))))')
    rows = sorted(row for pair in marketplace.coverage_rows(ordered).values() for row in pair)
    coverage_matches = (''.join(f',Inputs!$B${row}=Trial_Inputs!$B${row}' for row in rows)
                        if with_marketplace else '')
    return (
        'IF(AND(Risk_Settings!$B$32=0,OR(Risk_Trials!$B$3=2201,'
        'AND(Risk_Trials!$B$3=1,Risk_Settings!$B$31=0))),'
        'IF(Inputs!$B$129<>"OK",Inputs!$B$129,'
        'IF(AL5<>"OK",AL5,IF(AND(EXACT(Inputs!$B$136,Trial_Inputs!$B$136),'
        f'EXACT(Inputs!$B$137,Trial_Inputs!$B$137){coverage_matches}),{annual_validation},"Check trial inputs"))),'
        f'"{TRIAL_ERROR}")'
    )


def quote_fields(policy: Year, ref: Callable[[str], str]) -> dict[str, str]:
    """Price state tax using field keys resolved by the funding probe map."""
    inputs = {
        'federal_agi': ref('AK'), 'federal_income_tax': ref('AN') + '+' + ref('AQ'),
        'filing': ref('F'), 'primary_age': ref('C'), 'spouse_age': ref('D'),
        'primary_blind': 'FALSE()', 'spouse_blind': 'FALSE()',
        'oregon_agi': ref('AK'), 'oregon_tax': ref('AT'), 'taxable_income': ref('AS'),
        'standard_deduction': ref('OregonDeduction'), 'eligible_federal_tax': ref('OregonFederal'),
        'federal_subtraction': ref('OregonSubtraction'), 'gross_oregon_tax': ref('OregonGross'),
        'exemption_credit': ref('OregonExemption'),
    }
    if policy.marketplace:
        inputs['allowable_aca'] = ref('PremiumCredit')
    quote = candidate_formulas(lambda key: inputs.get(key, '0'), validate=False, schedule_ref=policy.schedule)
    keys = ('standard_deduction', 'eligible_federal_tax', 'federal_subtraction', 'gross_oregon_tax', 'exemption_credit')
    fields = {
        **{key: quote[field] for key, field in zip(QUOTE_COLUMNS, keys, strict=True)},
        'AS': quote['taxable_income'], 'AT': quote['oregon_tax'],
    }
    if policy.ira_credit:
        fields[ira_credit.CREDIT_KEY] = ira_credit.candidate_credit(policy.year, ref, quote['oregon_tax'])
        fields['AT'] = f'MAX(0,{quote["oregon_tax"]}-{ref(ira_credit.CREDIT_KEY)})'
    return fields


def _full_chart_probes(
    policy: Year, first: int, p: Callable[[str], str], joint: str, deduction: str, *, enabled: str,
) -> tuple[list[str], dict[str, str]]:
    """Invert each state chart edge once, and only when the first quote is short."""
    columns = CHART_COLUMNS
    hits, formulas = [], {}
    for row, source in enumerate((21, 22, 23), first):
        edge = f'IF({joint},{policy.schedule(f"A{source+6}")},{policy.schedule(f"A{source}")})'
        local = {key: absolute_coordinate(column + str(row)) for key, column in columns.items()}
        facts = {**local, 'year': p('B'), 'filing': p('F'), 'federal_deduction': p('AL'),
                 'federal_index': p('H'), 'federal_inflation': 'Inputs!$B$14'}
        roots = chart_cutoff_formulas(facts.__getitem__, policy.schedule)
        for key, column in columns.items():
            formula = f'{deduction}+{edge}' if key == 'target' else roots[key]
            formulas[f'{column}{row}'] = f'IF({enabled},{formula},"")'
        hits.append(local['agi_cutoff'])
    return hits, formulas


def _marketplace_chart_guard(p: Callable[[str], str], deduction: str, lower_edge: str,
                             upper_edge: str, guideline: str) -> str:
    """Allow the ordinary inverse only when every chart crossing remains exact."""
    joint = f'{p("F")}="MFJ"'
    indexed_amt = [indexed('0', f'IF({joint},Tax_Tables!$B${joint_row},Tax_Tables!$B${single_row})', p('B'), p('H'))
                   for joint_row, single_row in ((235, 236), (237, 238))]
    # Zero federal tax fixes both low crossings at the unadjusted chart targets.
    # Credit can only increase taxable income above the ordinary estimate.
    lower = f'GESTEP(MIN({p("AL")},{",".join(indexed_amt)}),{deduction}+{lower_edge})'
    # Before the upper target AGI alone is too low. At and beyond it the credit is zero.
    upper = f'NOT(GESTEP(4*{guideline},{deduction}+{upper_edge}))'
    return f'OR({guideline}=0,AND({lower},{upper}))'


def search_fields(
    policy: Year, first: int, grid: int, control: int, final: int, *,
    p: Callable[[str], str], cash: Callable[[str], str], health: Callable[[str], str],
    prior_tax_index: str, active: str, lower: str, best: str, short: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Choose the earliest funded cent or exact account endpoint in the existing grid."""
    other = f'+{p("O")}' if policy.ira_credit else ''
    ordinary = f'({p("I")}-{p("J")}{other})'
    brokerage, traditional, cap = cash('H'), cash('I'), cash('K')
    mandatory = p('T') if policy.full_horizon else '0'
    joint = f'{p("F")}="MFJ"'
    deduction = (f'IF({joint},{policy.schedule("B9")}+{policy.schedule("C9")}*'
                 f'(--({p("C")}>=65)+--({p("D")}>=65)),'
                 f'{policy.schedule("B8")}+{policy.schedule("C8")}*--({p("C")}>=65))')
    bounds = [f'IF({joint},{policy.schedule(f"C{r}")},{policy.schedule(f"B{r}")})' for r in range(13, 18)]
    bounds.append(f'IF({joint},{policy.schedule("D9")},{policy.schedule("D8")})')
    chart = [f'IF({joint},{policy.schedule(f"A{r+6}")},{policy.schedule(f"A{r}")})' for r in (21, 22)]
    # The frozen 2027/28 chart used a smaller proof. The dated mode admits
    # all three chart crossings, even when federal tax reduces taxable income.
    early_chart = ''
    if not policy.full_horizon:
        amt_exemption = indexed('0', f'IF({joint},Tax_Tables!$B$235,Tax_Tables!$B$236)', p('B'), p('H'))
        early_chart = f'{deduction}+{chart[-1]}<=MIN({p("AL")},{amt_exemption}),'
        bounds.extend(f'({deduction}+{edge})' for edge in chart)
    elif policy.marketplace:
        upper = f'IF({joint},{policy.schedule("A29")},{policy.schedule("A23")})'
        early_chart = _marketplace_chart_guard(p, deduction, chart[-1], upper, health('O')) + ','
    required = (f'ISNUMBER({mandatory}),{mandatory}>=0,{mandatory}<={traditional}'
                if policy.full_horizon else f'{p("T")}=0')
    healthcare = (f'{marketplace.annual_guard(policy.year, p, health, prior_tax_index, ordered=policy.ordered)},'
                  if policy.marketplace else '')
    if policy.ira_credit:
        healthcare += f'AND({health("M")}=0,{health("N")}=0,{health("O")}=0,{cash("E")}=0),'
    if policy.stable_benefits:
        healthcare += f'{_stable_benefit_cash(p, traditional)},'
    guard = (f'IFERROR(AND({active},{p("B")}={policy.year},{policy.schedule("verified")},'
             f'{healthcare}{early_chart}OR({brokerage}=0,{p("AB")}=1),'
             f'{required},{cash("J")}=0,{ordinary}>=0,{cap}>=0,{ordinary}+{cap}<=10000000),FALSE())')

    def on(condition: str, expression: str) -> str:
        """Withhold numeric cells when their guarded stage does not run."""
        return f'IF({condition},{expression},"")'

    def at(column: str, row: int) -> str:
        """Pin a grid location when copying or sharing formulas."""
        return absolute_coordinate(column + str(row))

    def nonnegative(expression: str) -> str:
        """Compare the actual signed quote, without Excel's approximate equality."""
        return f'IF(ISNUMBER({expression}),GESTEP({expression},0)=1,FALSE())'

    scores = {}
    if policy.full_horizon:
        scores[f'{GUARD_COLUMN}{first}'] = guard
        guard = at(GUARD_COLUMN, first)
    check_points = f'AND({guard},ISNUMBER(W{first}),NOT({nonnegative(f"W{first}")}),{cap}>0)'
    if policy.full_horizon:
        chart_bounds, chart_scores = _full_chart_probes(policy, first, p, joint, deduction, enabled=check_points)
        bounds.extend(chart_bounds)
        scores.update(chart_scores)

    # Around each legal threshold examine the neighboring cents in request
    # space. At-par cash cannot change AGI and the existing draw-order
    # plateau is probed at its exact endpoint too.
    broker_end = f'({mandatory}+{brokerage})' if policy.full_horizon else brokerage
    points = ['0', mandatory, broker_end, cap] if policy.full_horizon else ['0', brokerage, cap]
    aca_bounds = [f'{health("O")}*{ratio}' for ratio in marketplace.CASH_BREAKS] if policy.marketplace else []
    for index, threshold in enumerate([*bounds, *aca_bounds]):
        crossing = f'({brokerage}+MAX(0,{threshold}-{ordinary}))'
        cents = f'INT(100*{crossing})'
        for offset in range(-2, 3):
            amount = f'MAX(0,MIN({cap},({cents}+({offset}))/100))'
            if policy.full_horizon:
                reachable = f'AND({threshold}>={ordinary}+{mandatory}-0.02,{threshold}<={ordinary}+{traditional}+0.02)'
                amount = on(reachable, amount)
            if index >= len(bounds):
                amount = on(f'{health("O")}>0', amount)
            points.append(amount)
    if len(points) > 2 * grid:
        raise ValueError('Oregon funding thresholds exceed the authored probe grid.')

    search = control + 1
    output = {
        f'{lower}{first+1}': on(guard, mandatory),
        f'{lower}{first+2}': on(guard, broker_end),
        f'{lower}{first+3}': on(guard, f'{brokerage}+{traditional}'),
    }
    for slot in range(first, control):
        index = slot - first
        output[f'A{slot}'] = (
            on(guard if index == 0 else check_points, points[index]) if index < len(points) else '""'
        )
    for slot in (first, first + grid):
        output[f'D{slot}'] = on(f'ISNUMBER(A{slot})', '0')

    last = first + len(points) - 1
    winner = at('A', control)
    lo = at(lower, control)
    best_at = at(best, control)
    fallback = at(short, control)
    funded_col, prior_col, short_col = SCORE_COLUMNS.values()
    for row in range(first, last + 1):
        amount, margin = f'A{row}', f'W{row}'
        numeric = f'AND(ISNUMBER({amount}),ISNUMBER({margin}))'
        scores[f'{funded_col}{row}'] = on(numeric, f'IF({nonnegative(margin)},{amount},{cap}+1)')
        scores[f'{prior_col}{row}'] = on(numeric, f'IF({amount}<{winner},{amount},0)')
        same = f'AND(GESTEP({margin},{best_at}),GESTEP({best_at},{margin}))'
        scores[f'{short_col}{row}'] = on(numeric, f'IF({same},{amount},{cap}+1)')
    output[f'A{control}'] = on(guard, f'MIN({funded_col}{first}:{funded_col}{last})')
    output[f'{lower}{control}'] = on(guard, f'MAX({prior_col}{first}:{prior_col}{last})')
    output[f'{best}{control}'] = on(guard, f'MAX(W{first}:W{last})')
    output[f'{short}{control}'] = on(guard, f'MIN({short_col}{first}:{short_col}{last})')
    search_active = f'AND({guard},{winner}<={cap},{winner}>{lo})'
    for slot in range(search, final):
        prev = slot - 1
        left = f'INT(100*{lo})' if slot == search else f'IF(AND(ISNUMBER(A{prev}),NOT({nonnegative(f"W{prev}")})),ROUND(A{prev}*100,0),B{prev})'
        right = f'ROUNDUP(100*{winner},0)' if slot == search else f'IF(AND(ISNUMBER(A{prev}),{nonnegative(f"W{prev}")}),ROUND(A{prev}*100,0),C{prev})'
        output[f'B{slot}'] = on(search_active, left)
        output[f'C{slot}'] = on(search_active, right)
        midpoint = f'INT((B{slot}+C{slot})/2)/100'
        if policy.full_horizon:
            # AND also evaluates its second argument when the endpoints are blank.
            output[f'A{slot}'] = on(search_active, on(f'C{slot}-B{slot}>1', midpoint))
        else:
            output[f'A{slot}'] = on(f'AND({search_active},C{slot}-B{slot}>1)', midpoint)
    output[f'D{search}'] = on(f'ISNUMBER(A{search})', '0')

    previous = final - 1
    selected = (f'IF({winner}>{cap},{fallback},IF({search_active},'
                f'MIN({winner},IF(AND(ISNUMBER(A{previous}),{nonnegative(f"W{previous}")}),'
                f'A{previous},C{previous}/100)),{winner}))')
    for column in 'BC':
        output[f'{column}{final}'] = on(guard, selected)
    output[f'D{final}'] = on(guard, '0')
    output[f'Z{final}'] = on(active, f'IF({guard},IF({nonnegative(f"W{final}")},"Funded","Unfunded"),"{CASH_SCOPE_ERROR}")')
    return output, scores
