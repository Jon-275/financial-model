"""Author the guarded 2027–2028 Oregon funding and employee payroll preview."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from types import ModuleType

from openpyxl.utils.cell import absolute_coordinate, get_column_letter

from oregon_candidate_worksheet import candidate_formulas
from oregon_workbook import ACTIVE, SCOPE_CELL
from oregon_year_context import DATED_SCHEDULE, _dated_schedule
from published_tax import indexed
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast


FIRST_YEAR = 2027
LAST_YEAR = 2028
HOURS_ROWS = {2027: (143, 144), 2028: (145, 146)}
CASH_SCOPE_ERROR = 'Check Oregon year and funding amounts'
TRIAL_ERROR = 'Choose trial 1 with zero market variation or trial 2201 with fixed inflation settings'
FORECAST = OregonIndexedIncomeForecast(
    year=LAST_YEAR, observed_through_year=2026, cpi_u_average=Decimal('330'),
)
QUOTE_COLUMNS = {
    'OregonDeduction': 'AP', 'OregonFederal': 'AQ', 'OregonSubtraction': 'AR',
    'OregonGross': 'AS', 'OregonExemption': 'AT',
}
SCORE_COLUMNS = {'Funded probe': 'AU', 'Prior probe': 'AV', 'Best shortfall probe': 'AW'}


@dataclass(frozen=True, slots=True)
class Year:
    """Identify the exact dated policy record for a compiled cash year."""

    year: int
    columns: dict[str, str]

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
        return (f'IF({wage}>0,0.001*({wage}-{projection("J")})'
                f'+({covered})*{self.schedule("leave")}*0.6+SUM({",".join(hours)})*{self.schedule("hours")}*0.5,0)')


def configure(model: ModuleType) -> dict[int, Year]:
    """Write fixed dated assumptions and authorize only the verified fact pattern."""
    columns, _ = _dated_schedule(model, (FORECAST,))
    model.MODULES.append(DATED_SCHEDULE)
    start = len(columns) + 1
    for index, (key, label, rate) in enumerate((
        ('leave', 'Paid Leave total rate', .01), ('hours', 'Worker assessment per hour', .024),
    ), start):
        column = columns[key] = get_column_letter(index)
        model.put(DATED_SCHEDULE, f'{column}1', label, 'header')
        for row in (2, 3):
            model.put(DATED_SCHEDULE, f'{column}{row}', rate)
    basis = get_column_letter(start + 2)
    model.put(DATED_SCHEDULE, f'{basis}1', 'Payroll basis', 'header')
    model.put(DATED_SCHEDULE, f'{basis}2', 'Published 2027 rates')
    model.put(DATED_SCHEDULE, f'{basis}3', '2028 forecast assumes unchanged state rates')
    verified = get_column_letter(start + 3)
    model.put(DATED_SCHEDULE, f'{verified}1', 'Schedule verified', 'header')
    for row in (2, 3):
        checks = []
        for column in (*columns.values(), basis):
            address = column + str(row)
            value = model.cells[DATED_SCHEDULE].get(address)
            if isinstance(value, str):
                checks.append(f'EXACT({address},"{value}")')
            elif value is not None:
                checks.append(f'AND(ISNUMBER({address}),{address}={value})')
        model.put(DATED_SCHEDULE, f'{verified}{row}', f'=IFERROR(AND({",".join(checks)}),FALSE())')
    columns['verified'] = verified
    years = {year: Year(year, columns) for year in HOURS_ROWS}
    for year, rows in HOURS_ROWS.items():
        for owner, row in zip(('Primary', 'Spouse'), rows, strict=True):
            model.put('Inputs', f'A{row}', f'{owner} Oregon assessable hours in {year}', 'label')
            model.put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
            for column in 'DEF':
                model.put('Inputs', f'{column}{row}', '', 'input')
            model.put('Inputs', f'G{row}', 'Enter Workers’ Benefit Fund hours for each job with wages.', 'note')
    model.put('Inputs', 'A147', 'Oregon plan scope', 'label')
    model.put('Inputs', SCOPE_CELL, scope_formula(years), 'note')
    return years


def scope_formula(years: dict[int, Year]) -> str:
    """Report a scope error before an unsupported base year can start evaluating."""
    federal = 'Tax_Tables!'
    single_rates = federal + '$D$144:$D$150'
    joint_rates = federal + '$D$6:$D$12'
    amt_rates = federal + '$B$82:$B$84'
    checks = [
        ('AND(B130=2026,B53>B8,B53<=B8+2,Tax_Tables!$B$219=1)', 'Use opening year 2026 and end in 2027 or 2028'),
        (f'AND({years[FIRST_YEAR].schedule("verified")},OR(B53=B8+1,{years[LAST_YEAR].schedule("verified")}))',
         'Restore the Oregon income and payroll schedule'),
        (f'AND(COUNT({single_rates},{joint_rates},{amt_rates})=17,MIN({single_rates},{joint_rates},{amt_rates})>=0,'
         f'MAX(SUM({single_rates}),SUM({joint_rates}),(1+{federal}$B$82)*MAX({federal}$B$83:$B$84))<=0.75,'
         f'{federal}$B$190>=0)', 'Review the federal rates for the Oregon preview'),
        ('AND(B53<=71,OR(B137="Single",AND(B9+B53-B8<=71,B54>=B53)),B68=0)',
         'Use ages before required distributions and without early periodic payments or a survivor year'),
        ('AND(B44=0,B46=0,B47=0,B52=0,B127=0,B34=0,B27=0,B35=0,B48=1)',
         'Use ordinary wages, taxable-first draws and no Roth balances, payroll HSA or conversions'),
        ('AND(B116=0,OR(B137="Single",B117=0),B14>=0)', 'Use no Marketplace credit and nonnegative inflation'),
        ('AND(B51=B25,Asset_Allocation!B99=0,Asset_Allocation!C99=0,'
         'MAX(Asset_Allocation!B104:C105)=0)', 'Use brokerage at cost with zero returns and investment income'),
    ]
    for offset, (primary, spouse) in enumerate(HOURS_ROWS.values(), 1):
        working = f'AND(B53>=B8+{offset},B8+{offset}<B10,B12*(1+B13)^{offset}>0)'
        joint = 'AND(B137="Joint",B11=2)'
        first = f'AND({working},OR(NOT({joint}),B126>0))'
        second = f'AND({working},{joint},B126<1)'
        for row, has_wages in ((primary, first), (spouse, second)):
            checks.append((
                f'IF({has_wages},AND(ISNUMBER(INDEX(D{row}:F{row},1,B4)),B{row}>=0,B{row}<=8784),TRUE())',
                'Enter assessable hours for each Oregon worker and year',
            ))
    result = '"OK"'
    for condition, message in reversed(checks):
        result = f'IF({condition},{result},"{message}")'
    return f'=IFERROR(IF(EXACT(B136,"OR"),{result},""),"Check Oregon plan inputs")'


def trial_gate(annual_validation: str) -> str:
    """Allow only expected-return inspection and preserve Medicare history."""
    return (
        'IF(AND(Risk_Settings!$B$32=0,OR(Risk_Trials!$B$3=2201,'
        'AND(Risk_Trials!$B$3=1,Risk_Settings!$B$31=0))),'
        'IF(Inputs!$B$129<>"OK",Inputs!$B$129,'
        'IF(AL5<>"OK",AL5,IF(AND(EXACT(Inputs!$B$136,Trial_Inputs!$B$136),'
        f'EXACT(Inputs!$B$137,Trial_Inputs!$B$137)),{annual_validation},"Check trial inputs"))),'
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
    quote = candidate_formulas(lambda key: inputs.get(key, '0'), validate=False, schedule_ref=policy.schedule)
    keys = ('standard_deduction', 'eligible_federal_tax', 'federal_subtraction', 'gross_oregon_tax', 'exemption_credit')
    return {
        **{key: quote[field] for key, field in zip(QUOTE_COLUMNS, keys, strict=True)},
        'AS': quote['taxable_income'], 'AT': quote['oregon_tax'],
    }


def search_fields(
    policy: Year, first: int, grid: int, control: int, final: int, *,
    p: Callable[[str], str], cash: Callable[[str], str], active: str, lower: str, best: str, short: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Choose the earliest funded cent or exact account endpoint in the existing grid."""
    ordinary = f'({p("I")}-{p("J")})'
    brokerage, traditional, cap = cash('H'), cash('I'), cash('K')
    joint = f'{p("F")}="MFJ"'
    deduction = (f'IF({joint},{policy.schedule("B9")}+{policy.schedule("C9")}*'
                 f'(--({p("C")}>=65)+--({p("D")}>=65)),'
                 f'{policy.schedule("B8")}+{policy.schedule("C8")}*--({p("C")}>=65))')
    bounds = [f'IF({joint},{policy.schedule(f"C{r}")},{policy.schedule(f"B{r}")})' for r in range(13, 18)]
    bounds.append(f'IF({joint},{policy.schedule("D9")},{policy.schedule("D8")})')
    chart = [f'IF({joint},{policy.schedule(f"A{r+6}")},{policy.schedule(f"A{r}")})' for r in (21, 22)]
    bounds.extend(f'({deduction}+{edge})' for edge in chart)
    # The reviewed 2027/28 charts have a continuous top tier. The lower
    # crossings occur before federal tax can reduce Oregon taxable income.
    amt_exemption = indexed('0', f'IF({joint},Tax_Tables!$B$235,Tax_Tables!$B$236)', p('B'), p('H'))
    guard = (f'IFERROR(AND({active},{p("B")}={policy.year},{policy.schedule("verified")},'
             f'{deduction}+{chart[-1]}<=MIN({p("AL")},{amt_exemption}),OR({brokerage}=0,{p("AB")}=1),'
             f'{p("T")}=0,{cash("J")}=0,{ordinary}>=0,{cap}>=0,{ordinary}+{cap}<=10000000),FALSE())')

    def on(condition: str, expression: str) -> str:
        """Withhold numeric cells when their guarded stage does not run."""
        return f'IF({condition},{expression},"")'

    def at(column: str, row: int) -> str:
        """Pin a grid location when copying or sharing formulas."""
        return absolute_coordinate(column + str(row))

    def nonnegative(expression: str) -> str:
        """Compare the actual signed quote, without Excel's approximate equality."""
        return f'IF(ISNUMBER({expression}),GESTEP({expression},0)=1,FALSE())'

    # Around each legal threshold examine the neighboring cents in request
    # space. At-par cash cannot change AGI and the existing draw-order
    # plateau is probed at its exact endpoint too.
    points = ['0', brokerage, cap]
    for threshold in bounds:
        crossing = f'({brokerage}+MAX(0,{threshold}-{ordinary}))'
        cents = f'INT(100*{crossing})'
        points.extend(f'MAX(0,MIN({cap},({cents}+({offset}))/100))' for offset in range(-2, 3))
    if len(points) > 2 * grid:
        raise ValueError('Oregon funding thresholds exceed the authored probe grid.')

    search = control + 1
    output = {
        f'{lower}{first+1}': on(guard, '0'),
        f'{lower}{first+2}': on(guard, brokerage),
        f'{lower}{first+3}': on(guard, f'{brokerage}+{traditional}'),
    }
    check_points = f'AND({guard},ISNUMBER(W{first}),NOT({nonnegative(f"W{first}")}),{cap}>0)'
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
    scores = {}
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
        output[f'A{slot}'] = on(f'AND({search_active},C{slot}-B{slot}>1)', f'INT((B{slot}+C{slot})/2)/100')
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
