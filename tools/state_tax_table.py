"""One visible table of every state's tax rates and thresholds, one column per state.

The table sits on Tax_Tables from row 280: column A names the parameter, B to G hold
CA, FL, TX, KS, OR and MO (``state_quote_slots.DISPATCH_ORDER``), H shows the value for
the state selected on Inputs, I gives the unit and J the source.

Every value comes from the constants the state quotes already price with, so the table
and the quotes cannot disagree. California cells are formulas that point at the existing
Tax_Tables cells, which stay the one source for California. The state quote reads column
H in every multi-state candidate without Kansas or Oregon worksheet facts (``tax_policy``).

Shapes that differ between states share rows:

- Brackets: ten floors and ten rates for one Single return. An unused floor is 1E+15 and
  repeats the last rate. A Joint return multiplies the floors by the joint multiplier;
  Missouri instead prices each owner's share of taxable income on the Single chart.
- Federal tax subtraction: six tiers of floors, rates and Single caps (Missouri and Oregon).
- Indexing: per parameter group, the year amounts are indexed from (0 = not indexed),
  the CPI multiplier onto that year, the rounding mode and multiple, and whether the
  indexed amount may not fall below the stored amount.
- Rule switches, added last so no earlier row moves: whether the state levies an income
  tax, where Social Security is subtracted, and whether published amounts are in use.
- Report text, added after the switches: the state's name and the words the report uses
  for its tax scope and tables, so report formulas look the state up instead of naming it.
- The indexing guard, added last: an amount added before every indexed amount is rounded
  (one billionth of a dollar for Oregon, 0 elsewhere).

Florida and Texas owe no income tax: their income rows are zero, with unused floors.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import kansas_state_quote
import published_tax
import state_quote_slots
from missouri_state_quote import SOCIAL_SECURITY_AGE, _JOINT_DEDUCTION_CAP, _SINGLE_DEDUCTION_CAP
from risk_engine import kansas_shared_quote, oregon_shared_quote as oregon
from risk_engine.kansas_tax import KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE
from risk_engine.missouri_bracket_forecast import MISSOURI_PLAN_CHART
from risk_engine.missouri_tax import (
    _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP, _PRIVATE_PENSION_COMBINED_LIMIT,
    _PRIVATE_PENSION_SINGLE_LIMIT,
)
from risk_engine.oregon_indexed_forecast import _RATES as OREGON_RATES, _SINGLE_TOP
from risk_engine.state_payroll import OREGON as OREGON_PAYROLL
from state_policy import (
    CALIFORNIA_POLICY, MISSOURI_POLICY, STATE_TABLE_COLUMNS, STATE_TABLE_HEADER_ROW,
    TABLE_POLICIES, WORKBOOK_JURISDICTION_ROW,
    state_table_admission_note as admission_note, state_table_code_cell as code_cell,
    state_table_version_cell as version_cell,
)


SHEET = 'Tax_Tables'
HEADER_ROW = STATE_TABLE_HEADER_ROW
FIRST_ROW = HEADER_ROW - 2
INDEX_CELL = f'B{FIRST_ROW + 1}'
FIRST_DATA_ROW = FIRST_ROW + 3
STATES = state_quote_slots.DISPATCH_ORDER
STATE_COLUMNS = STATE_TABLE_COLUMNS
if tuple(STATE_COLUMNS) != STATES:
    raise ValueError('The table policies must follow the state quote dispatch order.')
POLICY_VERSION = 'Policy version'
SELECTED, UNIT, SOURCE = 'H', 'I', 'J'
BRACKETS, TIERS = 10, 6
UNUSED_FLOOR = 10**15
TAXED = ('CA', 'KS', 'OR', 'MO')
STATE_NAMES = {'CA': 'California', 'FL': 'Florida', 'TX': 'Texas', 'KS': 'Kansas', 'OR': 'Oregon', 'MO': 'Missouri'}
BASELINE_CAPTION = 'Baseline tax tables'
FIRST_PRICED_YEAR = 'First priced year (0 = every year)'
SDI_2026, SDI_2027 = 'Disability insurance employee rate, 2026', 'Disability insurance employee rate, 2027 on'
TRANSIT, PAID_LEAVE = 'Statewide transit tax rate', 'Paid leave employee rate'
PAID_LEAVE_CAPPED = 'Paid leave wages capped at the Social Security wage base'
GUARD = 'Indexing guard before rounding (dollars)'
CHART_ROUNDED = 'Chart band taxes rounded to the dollar on the indexed floors'
CAPTION = 'Reference values for federal and state calculations. Source years and links appear below each table.'

Value = int | float | str
_DOLLARS, _RATE, _YEAR, _SWITCH = 'Dollars', 'Rate', 'Year', '1 = yes, 0 = no'
_MULTIPLIER, _TEXT, _AGE = 'Multiplier', 'Text', 'Age'
_ROUND_MODE = '0 = none, 1 = nearest, 2 = down'
_STYLES = {_DOLLARS: 'money', _RATE: 'published_percent', _YEAR: 'whole', _SWITCH: 'whole',
           _MULTIPLIER: 'decimal', _TEXT: 'note', _AGE: 'whole', _ROUND_MODE: 'whole'}
_OREGON_DOR = 'DoR estimated 2026 figure (OR-ESTIMATE 2026)'
_SOURCES = {
    'policy': 'tools/state_policy.py',
    'brackets': f'CA: Tax_Tables E160:E168 and B160:B168. KS: kansas_tax. OR: {_OREGON_DOR}. '
                'MO: missouri_editable_tax 2027 chart',
    'deductions': f'CA: Tax_Tables B241:B244. KS: kansas_tax. OR: {_OREGON_DOR}. MO: federal deduction',
    'credit': f'CA: Tax_Tables B192:B195 and B244 (Form 540). OR: {_OREGON_DOR}',
    'surtax': 'CA: Tax_Tables B44:B45 (Mental Health Services Tax)',
    'social': 'kansas_state_quote, oregon_shared_quote, missouri_state_quote; CA AGI leaves it out',
    'federal': f'OR: {_OREGON_DOR} (ORS 316.695). MO: missouri_tax (RSMo 143.171)',
    'pension': 'missouri_tax (Missouri pension exemption)',
    'payroll': 'CA: Tax_Tables B46 and B251. OR: oregon_tax via risk_engine.state_payroll; the cap is the Social '
               'Security wage base (Tax_Tables B51, B240), as for Paid Leave Oregon (ORS 657B.150)',
    'indexing': 'published_tax.indexed, oregon_shared_quote, missouri_state_quote. OR: the guard before rounding is '
                'one billionth of a dollar (oregon_shared_quote.INDEX_GUARD)',
    'chart': 'OR: the bases of the DoR rate charts (OR-ESTIMATE p.3, OR-40 instructions): each band\'s tax rounded '
             'to the dollar, a half up (oregon_shared_quote.chart_bases)',
    'baseline': 'CA 2025 values used when Tax_Tables B219 is 0',
    'report': 'tools/state_tax_table.py; the report shows Baseline tax tables when published amounts are off',
}


@dataclass(frozen=True, slots=True)
class TableRow:
    """One parameter: its label, value by state (a missing state is 0), unit and source key."""

    name: str
    values: Mapping[str, Value]
    unit: str
    source: str

    def value(self, state: str) -> Value:
        """Return the state's value, 0 when the state has none."""
        return self.values.get(state, 0)


def _ca(address: str) -> str:
    """Point a California cell at an existing Tax_Tables cell."""
    column, row = address[0], address[1:]
    return f'=${column}${row}'


def _padded(values: tuple[Value, ...], size: int, fill: Value) -> tuple[Value, ...]:
    """Extend a list to ``size`` entries with ``fill``."""
    if len(values) > size:
        raise ValueError(f'The table holds {size} entries; got {len(values)}.')
    return (*values, *(fill,) * (size - len(values)))


def _floors(values: tuple[Value, ...], size: int) -> tuple[Value, ...]:
    """Fill unused floors with 1E+15, which no income reaches."""
    return _padded(values, size, UNUSED_FLOOR)


def _rates(values: tuple[Value, ...], size: int) -> tuple[Value, ...]:
    """Repeat the last rate in unused bands."""
    return _padded(values, size, values[-1])


def _numbered(name: str, by_state: Mapping[str, tuple[Value, ...]], size: int, unit: str,
              source: str) -> list[TableRow]:
    """Spread per-state sequences over rows named ``name 1`` to ``name size``."""
    return [TableRow(f'{name} {n}', {state: values[n - 1] for state, values in by_state.items()}, unit, source)
            for n in range(1, size + 1)]


def _bracket_rows() -> list[TableRow]:
    """Ten Single floors and rates per state, then the joint and chart rules."""
    ca_rows = range(160, 160 + len(published_tax.CALIFORNIA[160]))
    no_tax = _floors((0,), BRACKETS)
    floors = {
        'CA': _floors(tuple(_ca(f'E{row}') for row in ca_rows), BRACKETS),
        'FL': no_tax, 'TX': no_tax,
        'KS': _floors((0, KANSAS_SINGLE_AMOUNTS.lower_band_limit), BRACKETS),
        'OR': _floors((0, *oregon.SINGLE_FLOORS, _SINGLE_TOP), BRACKETS),
        'MO': _floors((0, *MISSOURI_PLAN_CHART.upper_bounds), BRACKETS),
    }
    rates = {
        'CA': _rates(tuple(_ca(f'B{row}') for row in ca_rows), BRACKETS),
        'FL': _rates((0,), BRACKETS), 'TX': _rates((0,), BRACKETS),
        'KS': _rates((KANSAS_LOWER_RATE, KANSAS_UPPER_RATE), BRACKETS),
        'OR': _rates(tuple(float(rate) for rate in OREGON_RATES), BRACKETS),
        'MO': _rates(tuple(float(rate) for rate in MISSOURI_PLAN_CHART.rates), BRACKETS),
    }
    ca_joint = published_tax.CALIFORNIA[30][1] / published_tax.CALIFORNIA[160][1]
    ks_joint = KANSAS_JOINT_AMOUNTS.lower_band_limit / KANSAS_SINGLE_AMOUNTS.lower_band_limit
    return [
        *_numbered('Bracket floor', floors, BRACKETS, _DOLLARS, 'brackets'),
        *_numbered('Bracket rate', rates, BRACKETS, _RATE, 'brackets'),
        TableRow('Bracket floor cap before the joint multiplier',
                 dict.fromkeys(STATES, UNUSED_FLOOR) | {'OR': _SINGLE_TOP}, _DOLLARS, 'brackets'),
        TableRow('Joint bracket multiplier', {'CA': ca_joint, 'KS': ks_joint, 'OR': 2, 'MO': 1}, _MULTIPLIER,
                 'brackets'),
        TableRow('Joint return splits taxable income by owner share', {'MO': 1}, _SWITCH, 'brackets'),
        TableRow('Chart base tax rounded to the nearest dollar', {'MO': 1}, _SWITCH, 'brackets'),
    ]


def _deduction_rows() -> list[TableRow]:
    """Standard deductions, age additions and personal exemptions."""
    solo, joint = KANSAS_SINGLE_AMOUNTS, KANSAS_JOINT_AMOUNTS
    return [
        TableRow('Use the federal standard deduction', {'MO': 1}, _SWITCH, 'deductions'),
        TableRow('Standard deduction, Single',
                 {'CA': _ca('B242'), 'KS': solo.standard_deduction, 'OR': oregon.SINGLE_DEDUCTION}, _DOLLARS,
                 'deductions'),
        TableRow('Standard deduction, Joint',
                 {'CA': _ca('B241'), 'KS': joint.standard_deduction, 'OR': oregon.JOINT_DEDUCTION}, _DOLLARS,
                 'deductions'),
        TableRow('Age addition per aged filer, Single',
                 {'KS': solo.age_addition, 'OR': oregon.SINGLE_AGE_ADDITION}, _DOLLARS, 'deductions'),
        TableRow('Age addition per aged filer, Joint',
                 {'KS': joint.age_addition, 'OR': oregon.JOINT_AGE_ADDITION}, _DOLLARS, 'deductions'),
        TableRow('Age at which a filer counts as aged', {'CA': 65, 'KS': kansas_state_quote.AGE, 'OR': oregon.AGE},
                 _AGE, 'deductions'),
        TableRow('Personal exemption, Single', {'KS': solo.personal_exemption}, _DOLLARS, 'deductions'),
        TableRow('Personal exemption, Joint', {'KS': joint.personal_exemption}, _DOLLARS, 'deductions'),
    ]


def _credit_rows() -> list[TableRow]:
    """The exemption credit, its phase-out (CA) or cliff (OR), and the CA surtax."""
    growth = published_tax.CALIFORNIA_CREDIT_THRESHOLD_GROWTH_2026
    return [
        TableRow('Exemption credit per exemption', {'CA': _ca('B244'), 'OR': oregon.EXEMPTION_CREDIT}, _DOLLARS,
                 'credit'),
        TableRow('Exemption credit counts each filer', {'CA': 1, 'OR': 1}, _SWITCH, 'credit'),
        TableRow('Exemption credit counts each aged filer', {'CA': 1}, _SWITCH, 'credit'),
        TableRow('Credit phase-out start, Single', {'CA': f'=ROUND($B$193*{growth},0)'}, _DOLLARS, 'credit'),
        TableRow('Credit phase-out start, Joint', {'CA': f'=ROUND($B$192*{growth},0)'}, _DOLLARS, 'credit'),
        TableRow('Credit phase-out step of AGI', {'CA': _ca('B194')}, _DOLLARS, 'credit'),
        TableRow('Credit reduction per exemption and step', {'CA': _ca('B195')}, _DOLLARS, 'credit'),
        TableRow('Credit ends above federal AGI per filer', {'CA': UNUSED_FLOOR, 'OR': oregon.EXEMPTION_LIMIT},
                 _DOLLARS, 'credit'),
        TableRow('Surtax rate', {'CA': _ca('B44')}, _RATE, 'surtax'),
        TableRow('Surtax threshold', {'CA': _ca('B45')}, _DOLLARS, 'surtax'),
        TableRow('Subtract taxable Social Security', {'CA': 1, 'KS': 1, 'OR': 1, 'MO': 1}, _SWITCH, 'social'),
        TableRow('Social Security subtraction minimum age', {'MO': SOCIAL_SECURITY_AGE}, _AGE, 'social'),
    ]


def _federal_tax_rows() -> list[TableRow]:
    """Six tiers of the federal tax subtraction, and how each state finds its tier."""
    single_cap = _SINGLE_DEDUCTION_CAP
    floors = {'MO': _floors((0, *_FEDERAL_DEDUCTION_BOUNDS), TIERS), 'OR': _floors((0, *oregon.CAP_TIERS), TIERS)}
    rates = {'MO': _rates(_FEDERAL_DEDUCTION_RATES, TIERS), 'OR': _rates((1,), TIERS)}
    caps = {'MO': _rates((single_cap,), TIERS), 'OR': _rates(oregon.CAP_STEPS, TIERS)}
    return [
        *_numbered('Federal tax subtraction tier floor', floors, TIERS, _DOLLARS, 'federal'),
        *_numbered('Federal tax subtraction rate', rates, TIERS, _RATE, 'federal'),
        *_numbered('Federal tax subtraction cap, Single', caps, TIERS, _DOLLARS, 'federal'),
        TableRow('Federal tax subtraction cap joint multiplier', {'MO': _JOINT_DEDUCTION_CAP / single_cap, 'OR': 1},
                 _MULTIPLIER, 'federal'),
        TableRow('Tier floors multiply by the number of filers', {'OR': 1}, _SWITCH, 'federal'),
        TableRow('Tier uses federal AGI (0 = state AGI)', {'OR': 1}, _SWITCH, 'federal'),
        TableRow('AGI equal to a tier floor falls in the higher tier', {'OR': 1}, _SWITCH, 'federal'),
        TableRow('Private pension subtraction cap per owner', {'MO': _PRIVATE_PENSION_CAP}, _DOLLARS, 'pension'),
        TableRow('Private pension phase-out AGI, Single', {'MO': _PRIVATE_PENSION_SINGLE_LIMIT}, _DOLLARS, 'pension'),
        TableRow('Private pension phase-out AGI, Joint', {'MO': _PRIVATE_PENSION_COMBINED_LIMIT}, _DOLLARS,
                 'pension'),
    ]


def _payroll_rows() -> list[TableRow]:
    """Employee payroll rates, which the one payroll line on Projection reads (``employee_payroll``)."""
    return [
        TableRow(SDI_2026, {'CA': _ca('B46')}, _RATE, 'payroll'),
        TableRow(SDI_2027, {'CA': _ca('B251')}, _RATE, 'payroll'),
        TableRow(TRANSIT, {'OR': OREGON_PAYROLL.all_wages}, _RATE, 'payroll'),
        TableRow(PAID_LEAVE, {'OR': OREGON_PAYROLL.capped_wages}, _RATE, 'payroll'),
        TableRow(PAID_LEAVE_CAPPED, {'OR': 1}, _SWITCH, 'payroll'),
    ]


def _indexing_rows() -> list[TableRow]:
    """How each parameter group follows the workbook's tax index."""
    first = MISSOURI_PLAN_CHART.year
    published = CALIFORNIA_POLICY.published_income_year
    groups: tuple[tuple[str, Mapping[str, tuple[Value, ...]]], ...] = (
        ('brackets', {'CA': (published, 1, 0, 0, 0), 'OR': (oregon.FIRST_YEAR, 1, 2, 50, 1),
                      'MO': (first, 1, 0, 0, 0)}),
        ('standard deduction', {'CA': (published, 1, 0, 0, 0), 'OR': (oregon.FIRST_YEAR, 1, 2, 5, 0)}),
        ('exemption credit', {'CA': (published, 1, 1, 1, 0), 'OR': (oregon.FIRST_YEAR, 1, 1, 1, 0)}),
        ('credit phase-out', {'CA': (published, 1, 1, 1, 0)}),
        ('federal tax subtraction caps', {'OR': (oregon.FIRST_YEAR, 1, 2, 50, 0)}),
    )
    rows = []
    for group, by_state in groups:
        for position, (label, unit) in enumerate((('index from year (0 = not indexed)', _YEAR),
                                                  ('CPI multiplier onto that year', _MULTIPLIER),
                                                  ('round mode', _ROUND_MODE), ('round to a multiple of', _DOLLARS),
                                                  ('never below the stored amount', _SWITCH))):
            values = {state: settings[position] for state, settings in by_state.items()}
            rows.append(TableRow(f'Indexing, {group}: {label}', values, unit, 'indexing'))
    return rows


def _baseline_rows() -> list[TableRow]:
    """California's 2025 values, used when published tax-year values are switched off."""
    floors = _floors(tuple(_ca(f'C{row}') for row in range(160, 169)), BRACKETS)
    return [
        TableRow('2025 baseline standard deduction, Single', {'CA': _ca('B178')}, _DOLLARS, 'baseline'),
        TableRow('2025 baseline standard deduction, Joint', {'CA': _ca('B42')}, _DOLLARS, 'baseline'),
        TableRow('2025 baseline exemption credit per exemption', {'CA': _ca('B179')}, _DOLLARS, 'baseline'),
        TableRow('2025 baseline credit phase-out start, Single', {'CA': _ca('B193')}, _DOLLARS, 'baseline'),
        TableRow('2025 baseline credit phase-out start, Joint', {'CA': _ca('B192')}, _DOLLARS, 'baseline'),
        *_numbered('2025 baseline bracket floor', {'CA': floors}, BRACKETS, _DOLLARS, 'baseline'),
    ]


def _rule_rows() -> list[TableRow]:
    """Switches the generic state rules read, added after the first layout so no row moves."""
    return [
        TableRow('Levies an income tax', dict.fromkeys(TAXED, 1), _SWITCH, 'policy'),
        TableRow('Subtract Social Security from taxable income (0 = from state AGI)', {'MO': 1}, _SWITCH, 'social'),
        TableRow('Published amounts in use (0 = 2025 baseline)', {'CA': _ca('B219'), 'KS': 1, 'OR': 1, 'MO': 1},
                 _SWITCH, 'baseline'),
    ]


def _report_rows() -> list[TableRow]:
    """The state's name and report wording, read by the Summary and Annual Detail formulas."""
    # Kansas does not index its amounts; Oregon indexes its 2026 amounts (rows 359 on).
    kansas = f'Kansas {kansas_shared_quote.FIRST_YEAR} amounts, not indexed in later years'
    oregon_text = f'Oregon {oregon.FIRST_YEAR} amounts, indexed in later years'
    missouri = f'Missouri {MISSOURI_PLAN_CHART.year} chart forecast, indexed in later years'
    california = CALIFORNIA_POLICY
    captions = {
        'CA': (f'Published tables ({california.published_income_year} income / '
               f'{california.published_sdi_year} SDI)'),
        'KS': kansas, 'OR': oregon_text, 'MO': missouri,
    }
    tables = {'CA': 'Published California tables', 'KS': kansas, 'OR': oregon_text, 'MO': missouri}
    untaxed = {state: f'No {name} individual income tax' for state, name in STATE_NAMES.items() if state not in TAXED}
    return [
        TableRow('State name', STATE_NAMES, _TEXT, 'report'),
        TableRow('Report tax scope',
                 {state: f'US federal and {name} taxes' if state in TAXED else f'US federal taxes • {name} resident'
                  for state, name in STATE_NAMES.items()}, _TEXT, 'report'),
        TableRow('Report tax tables, Summary', captions | untaxed, _TEXT, 'report'),
        TableRow('Report tax tables, Annual Detail', tables | dict.fromkeys(untaxed, 'Federal tables'), _TEXT,
                 'report'),
    ]


def _guard_rows() -> list[TableRow]:
    """The amount added before an indexed amount is rounded, appended last so no row moves.

    Oregon's is one billionth of a dollar: an amount the typed inflation rate means to land
    on a multiple (5,800 x 1.025 = 5,945) is then not rounded down by float noise. Every
    other state's is 0, which leaves its rounded amounts bit for bit as they were.
    """
    return [TableRow(GUARD, {'OR': oregon.INDEX_GUARD}, _DOLLARS, 'indexing')]


def _chart_rows() -> list[TableRow]:
    """The switch for whole-dollar chart bases on the indexed floors, appended last so no row moves.

    Oregon's chart bases are whole dollars: each band's tax on the year's floors is rounded
    to the dollar, a half up, and the bases are their running sums (unit OR-2). Every other
    state's switch is 0, which leaves its tax bit for bit as it was. Missouri's own chart
    rounding (``Chart base tax rounded to the nearest dollar``) reads its stored floors and
    is unchanged.
    """
    return [TableRow(CHART_ROUNDED, {'OR': int(oregon.CHART_ROUNDED)}, _SWITCH, 'chart')]


def selected(name: str) -> str:
    """Return the absolute Tax_Tables reference to the selected state's value of one row."""
    return f'{SHEET}!${SELECTED}${row_numbers()[name]}'


def rows() -> tuple[TableRow, ...]:
    """Return every table row in sheet order."""
    head = [
        TableRow(POLICY_VERSION, {policy.jurisdiction: policy.version for policy in TABLE_POLICIES}, _TEXT, 'policy'),
        TableRow(FIRST_PRICED_YEAR,
                 {'KS': kansas_shared_quote.FIRST_YEAR, 'OR': oregon.FIRST_YEAR, 'MO': MISSOURI_PLAN_CHART.year},
                 _YEAR, 'policy'),
    ]
    return (*head, *_bracket_rows(), *_deduction_rows(), *_credit_rows(), *_federal_tax_rows(),
            *_payroll_rows(), *_indexing_rows(), *_baseline_rows(), *_rule_rows(), *_report_rows(), *_guard_rows(),
            *_chart_rows())


def row_numbers() -> dict[str, int]:
    """Map each parameter name to its sheet row."""
    return {row.name: number for number, row in enumerate(rows(), FIRST_DATA_ROW)}


def state_codes() -> str:
    """Return the table's header cells that name each state, CA to MO."""
    first, last = STATE_COLUMNS[STATES[0]], STATE_COLUMNS[STATES[-1]]
    return f'{SHEET}!${first}${HEADER_ROW}:${last}${HEADER_ROW}'


def admitted(code: str) -> str:
    """Return a test that ``code`` names exactly one state column of the table (case sensitive)."""
    return f'SUMPRODUCT(--EXACT({code},{state_codes()}))=1'


def first_priced_year() -> str:
    """Return the selected state's first priced year (0 = every year)."""
    return f'{SHEET}!${SELECTED}${row_numbers()[FIRST_PRICED_YEAR]}'


def unpriced_plan(opening_year: str) -> str:
    """Return a test that the plan's first cash year (after ``opening_year``) precedes the state's rules."""
    return f'IFERROR({opening_year}+1<{first_priced_year()},FALSE())'


def unpriced_message() -> str:
    """Return the input check that names the first opening year the selected state can price."""
    first = first_priced_year()
    return (f'"State tax rules for "&Inputs!$B${WORKBOOK_JURISDICTION_ROW}&" start in "&TEXT({first},"0")'
            f'&". Choose an opening year of "&TEXT({first}-1,"0")&" or later."')


def employee_payroll(year: str, wages: str, primary: str, spouse: str, wage_base: str) -> str:
    """Return the selected state's employee payroll on a year's wages, before the working test.

    The disability insurance rate changes in its published year; the rate on every wage
    is followed by the paid leave rate on each earner's wages, capped at ``wage_base``
    when the table says so. A state with no payroll rows owes 0.
    """
    row = row_numbers()
    cell = {name: f'{SHEET}!${SELECTED}${row[name]}' for name in (SDI_2026, SDI_2027, TRANSIT, PAID_LEAVE,
                                                                  PAID_LEAVE_CAPPED)}
    sdi = f'IF({published_tax.use(year, 2027)},{cell[SDI_2027]},{cell[SDI_2026]})'
    capped = f'IF({cell[PAID_LEAVE_CAPPED]},MIN({primary},{wage_base})+MIN({spouse},{wage_base}),{wages})'
    return f'{wages}*{sdi}+{wages}*{cell[TRANSIT]}+{cell[PAID_LEAVE]}*({capped})'


def _cells() -> list[tuple[str, Value, str]]:
    """Return the table's cells on Tax_Tables in writing order: address, value and style."""
    cells: list[tuple[str, Value, str]] = [
        (f'A{FIRST_ROW}', 'STATE TAX PARAMETERS', 'band'),
        (f'A{FIRST_ROW + 1}', 'Selected state column (1 = CA ... 6 = MO)', 'label'),
        (INDEX_CELL, '=' + state_quote_slots.jurisdiction_index(f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'), 'whole'),
        (f'D{FIRST_ROW + 1}', 'Each state column holds that state\'s rules. Column H shows the selected '
         'state, and the state tax formulas read it.', 'note'),
    ]
    for column, title in (('A', 'Parameter'), *((STATE_COLUMNS[state], state) for state in STATES),
                          (SELECTED, 'Selected state'), (UNIT, 'Unit'), (SOURCE, 'Source')):
        cells.append((f'{column}{HEADER_ROW}', title, 'header'))
    for number, row in enumerate(rows(), FIRST_DATA_ROW):
        style = _STYLES[row.unit]
        cells.append((f'A{number}', row.name, 'label'))
        for state in STATES:
            cells.append((f'{STATE_COLUMNS[state]}{number}', row.value(state), style))
        cells.append((f'{SELECTED}{number}', f'=INDEX($B{number}:$G{number},1,${INDEX_CELL[0]}${INDEX_CELL[1:]})',
                      style))
        cells.append((f'{UNIT}{number}', row.unit, 'note'))
        cells.append((f'{SOURCE}{number}', _SOURCES[row.source], 'note'))
    return cells


def configure(put: Callable[[str, str, Value, str], None]) -> None:
    """Write the table, its header and the selected-state column on Tax_Tables."""
    for address, value, style in _cells():
        put(SHEET, address, value, style)


def require(cells: Mapping[str, Mapping[str, object]]) -> None:
    """Raise unless a plan's cells hold the whole table exactly as ``configure`` writes it.

    The state quotes read their rates and amounts from the table. A spreadsheet reads a
    missing cell as 0, so a plan with a missing or changed table cell would tax the selected
    state at 0 rather than fail. Call this on the finished plan of any build whose quotes
    read the table.
    """
    authored = cells.get(SHEET, {})
    expected = _cells()
    wrong = [address for address, value, _ in expected if authored.get(address) != value]
    if wrong:
        raise ValueError(f'The state quotes read the shared state tax table, but {len(wrong)} of its '
                         f'{len(expected)} cells on {SHEET} are missing or changed: {", ".join(wrong[:10])}'
                         f'{" and others" if len(wrong) > 10 else ""}.')
