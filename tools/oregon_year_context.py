"""Author compact Oregon tax quotes for base and trial years in a disposable workbook."""

from dataclasses import dataclass
from types import ModuleType

from openpyxl.utils.cell import get_column_letter

from oregon_candidate_worksheet import YEAR, candidate_formulas, schedule_cells
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import OregonIncomeBasis
from state_policy import WORKBOOK_JURISDICTION_ROW


DATED_SCHEDULE = 'Oregon_Dated_Schedule'
QUOTES = 'Oregon_Year_Quotes'
TRIAL_QUOTES = 'Trial_Oregon_Year_Quotes'
_FIRST = 6
_MAX = 130
_OUTPUTS = {
    'basis_used': ('D', 'Income basis'),
    'assumption_year': ('E', 'Income assumption year'),
    'aca_magi': ('F', 'Marketplace MAGI'),
    'allowable_aca': ('G', 'Marketplace credit'),
    'oregon_agi': ('H', 'Oregon adjusted gross income'),
    'standard_deduction': ('I', 'Standard deduction'),
    'eligible_federal_tax': ('J', 'Eligible federal tax'),
    'federal_subtraction': ('K', 'Federal tax subtraction'),
    'taxable_income': ('L', 'Oregon taxable income'),
    'gross_oregon_tax': ('M', 'Oregon tax before exemption'),
    'exemption_credit': ('N', 'Oregon exemption credit'),
    'oregon_tax': ('O', 'Oregon income tax'),
    'tax_due': ('P', 'Combined tax quote'),
}
_NOMINAL = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
_INDEXED = OregonIncomeBasis.STATUTORY_INDEX_FORECAST


@dataclass(frozen=True, slots=True)
class OregonYearContext:
    """Identify one financial row and its base or trial input namespace."""

    row: int
    trial: bool = False

    def __post_init__(self) -> None:
        """Reject the opening balance and rows outside the annual plan."""
        if type(self.row) is not int or not _FIRST <= self.row <= _MAX:
            raise ValueError('Oregon needs an annual cash year in rows 6 to 130.')
        if type(self.trial) is not bool:
            raise ValueError('Choose the base or trial ledger.')

    def _address(self, sheet: str, column: str, row: int) -> str:
        """Bind an absolute source cell to this ledger's sheet."""
        prefix = 'Trial_' if self.trial else ''
        return f'{prefix}{sheet}!' + '$' + column + '$' + str(row)

    def projection(self, column: str) -> str:
        """Return a Projection reference in this cash year."""
        return self._address('Projection', column, self.row)

    def healthcare(self, column: str) -> str:
        """Return a Healthcare reference in this cash year."""
        return self._address('Healthcare', column, self.row)

    @property
    def jurisdiction(self) -> str:
        """Read the selector of the same ledger."""
        return self._address('Inputs', 'B', WORKBOOK_JURISDICTION_ROW)

    @property
    def active(self) -> str:
        """Withhold foreign-state and inactive trial rows."""
        horizon = self._address('Inputs', 'B', 70)
        return f'IFERROR(AND(EXACT({self.jurisdiction},"OR"),ISNUMBER({horizon}),{horizon}>={self.row - 4}),FALSE())'


def _dated_schedule(
    model: ModuleType, forecasts: tuple[OregonIndexedIncomeForecast, ...],
) -> tuple[dict[str, str], int]:
    """Lay out exact schedules as one row per year with stable column identities."""
    source = {YEAR: schedule_cells(basis=_NOMINAL)}
    for forecast in forecasts:
        if (not isinstance(forecast, OregonIndexedIncomeForecast)
                or forecast.year <= YEAR or forecast.year in source):
            raise ValueError('Each Oregon forecast must supply a unique year after 2027.')
        source[forecast.year] = schedule_cells(forecast=forecast, tax_year=forecast.year)

    # Cells in the established schedule are keyed by address. Publish one
    # column per value so the exact-year lookup is shared by all quote cells.
    keys = ('B1', 'B2', 'B3', 'B4', 'B5', *(
        f'{column}{row}' for row, columns in (
            (8, 'BCDE'), (9, 'BCDE'),
            *((r, 'BCD') for r in range(13, 18)), (18, 'D'),
            *((r, 'ABCD') for r in (*range(21, 25), *range(27, 31))),
        ) for column in columns
    ))
    columns = {key: get_column_letter(index) for index, key in enumerate(keys, 1)}
    headings = dict(zip(keys[:5], ('Tax year', 'Income basis', 'Assumption year', 'Schedule detail', 'Assumed CPI-U'),
                        strict=True))
    for key, column in columns.items():
        model.put(DATED_SCHEDULE, f'{column}1', headings.get(key, f'Schedule {key}'), 'header')
    for row, (_, record) in enumerate(sorted(source.items()), 2):
        for key, value in record.items():
            if key in columns:
                model.put(DATED_SCHEDULE, f'{columns[key]}{row}', value)
    return columns, len(source) + 1


def _quote(
    model: ModuleType, context: OregonYearContext, columns: dict[str, str], schedule_end: int,
) -> None:
    """Bind a price to the matching dated schedule and that year's federal and health facts."""
    row = context.row
    sheet = TRIAL_QUOTES if context.trial else QUOTES
    p, h = context.projection, context.healthcare

    def schedule_column(column: str) -> str:
        """Return the dated schedule's literal record column."""
        return f'{DATED_SCHEDULE}!${column}$2:${column}${schedule_end}'

    def schedule(address: str) -> str:
        """Reuse the one exact-year match on this quote row."""
        return f'INDEX({schedule_column(columns[address])},$B{row})'

    def put(column: str, expression: str) -> None:
        """Author a formula in the selected diagnostic sheet."""
        model.put(sheet, f'{column}{row}', f'={expression}')

    year = f'$A{row}'
    dates = schedule_column(columns['B1'])
    put('A', f'IF({context.active},{p("B")},"")')
    put('B', f'IF({year}="","",IFERROR(IF(AND(ISNUMBER({year}),COUNTIF({dates},{year})=1),MATCH({year},{dates},0),0),0))')

    filing = p('F')
    facts = {
        'year': year, 'basis': schedule('B2'), 'state': context.jurisdiction, 'filing': filing,
        'primary_age': p('C'), 'spouse_age': f'IF(EXACT({filing},"MFJ"),{p("D")},"")',
        'full_year_resident': 'TRUE()', 'uses_standard_deduction': 'TRUE()',
        'primary_blind': 'FALSE()', 'spouse_blind': 'FALSE()',
        'federal_income_tax': '+'.join(p(key) for key in ('AN', 'AO', 'AQ')),
        'niit': p('AP'), 'federal_payroll_tax': p('AR'), 'federal_agi': p('AK'),
        'gross_social_security': p('N'), 'taxable_social_security': p('AI'),
        'tax_exempt_interest': p('AG'), 'enrollment_premium': h('M'), 'benchmark_premium': h('N'),
        'poverty_guideline': h('O'), 'oregon_additions': '0', 'oregon_subtractions': '0',
        'status': f'$C{row}', **{k: f'{column}{row}' for k, (column, _) in _OUTPUTS.items()},
    }
    formulas = candidate_formulas(facts.__getitem__, schedule_ref=schedule)
    filing_number_cells = ','.join(p(key) for key in ('AN', 'AO', 'AQ'))
    basis, observed = schedule('B2'), schedule('B3')
    basis_valid = (
        f'IF({year}={YEAR},AND(EXACT({basis},"{_NOMINAL.value}"),ISNUMBER({observed}),{observed}=2026),'
        f'AND({year}>{YEAR},EXACT({basis},"{_INDEXED.value}"),'
        f'ISNUMBER({observed}),{observed}=INT({observed}),{observed}>0,{observed}<{year}))'
    )
    federal_ready = f'AND(COUNT({filing_number_cells})=3,MIN({filing_number_cells})>=0)'
    health_status = h('T')
    health_ready = f'OR(EXACT({health_status},"OK"),EXACT({health_status},"Legacy budget"))'
    check = (
        f'IF(IFERROR({basis_valid},FALSE()),IF(IFERROR({federal_ready},FALSE()),'
        f'IF(IFERROR({health_ready},FALSE()),{formulas["status"]},"Check Oregon healthcare inputs"),'
        '"Check Oregon federal tax inputs"),"Check Oregon tax schedule basis")'
    )
    put('C', f'IF({context.active},IF($B{row}=0,"No unique Oregon tax schedule for this year",{check}),"")')
    for field, (column, _) in _OUTPUTS.items():
        put(column, formulas[field])


def configure(model: ModuleType, forecasts: tuple[OregonIndexedIncomeForecast, ...], *, end: int) -> None:
    """Add one audit quote per year with no links to settlement or native results."""
    if type(end) is not int or not _FIRST <= end <= _MAX:
        raise ValueError('The Oregon diagnostic needs an annual horizon in rows 6 to 130.')
    columns, schedule_end = _dated_schedule(model, forecasts)
    model.MODULES.extend((DATED_SCHEDULE, QUOTES, TRIAL_QUOTES))
    for trial, sheet in ((False, QUOTES), (True, TRIAL_QUOTES)):
        title = 'Oregon trial tax comparison' if trial else 'Oregon base plan tax comparison'
        model.put(sheet, 'A1', title, 'title')
        model.put(sheet, 'A2', 'Tax comparison for a full-year resident using the standard deduction. '
                  'The cash ledger shows the selected withdrawal and tax due.',
                  'report_caption')
        for column, label in (('A', 'Tax year'), ('B', 'Schedule record'), ('C', 'Quote status'), *_OUTPUTS.values()):
            model.put(sheet, f'{column}4', label, 'header')
        for row in range(_FIRST, end + 1):
            _quote(model, OregonYearContext(row, trial), columns, schedule_end)
