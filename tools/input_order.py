"""Versioned entry locations for the ordered Inputs preview."""

from collections.abc import Callable, Mapping
import re

SHEET = 'Plan Inputs'
MARKER = 'J1'
VERSION = 'ordered-inputs-preview-v1'
NATIVE_VERSION = 'ordered-inputs-native-v1'
START_HERE = {
    'B8': 'Open Plan Inputs and confirm Example plan. Use Summary to read the base result.',
    'B11': 'Save the first Summary. On Plan Inputs, change only Retirement age in Example plan.',
    'B12': 'Open Plan Inputs',
}
SECTION_START = 7
SHARED = frozenset((130, 131, 132))
NUMERIC_PHASE_INPUTS = (8, 9, 10, 12, 36, 37, 53)
# The spouse's Marketplace credit start age uses the one free calculation row
# before the one-time expenses, so market trials clone it with rows 4-133.
SPOUSE_MARKETPLACE_START_ROW = 72
SECTIONS = (
    ('Household and plan dates', (130, 136, 137, 7, 8, 9, 10, 53)),
    ('Pay and retirement income', (11, 12, 44, 45)),
    ('Savings and contributions', (25, 26, 27, 31, 32, 33, 34, 35)),
    ('Spending and healthcare', (36, 37, 42, 43)),
    ('Review your plan', ()),
    ('Investment and cost assumptions', (15, 16, 13, 14, 131, 132, 41)),
    ('Other income and housing details', (52, 86, 87, 88, 46, 89, 38, 39, 40, 126)),
    ('Account access, withdrawals and taxes',
     (28, 29, 30, 51, 97, 90, 91, 92, 93, 94, 95, 96, 98, 48, 47, 49, 50, 67, 68, 69, 61, 127, 128)),
    ('Detailed healthcare', (*range(101, 122), 62, 138, 140, 122, 139, 141, 123, 124,
                             SPOUSE_MARKETPLACE_START_ROW)),
    ('Survivor and long-term care', tuple(range(54, 61))),
    ('One-time expenses', ()),
)


LABELS = {
    130: 'Opening year', 8: 'Your current age', 9: 'Spouse age (Joint only)',
    10: 'Retirement age', 53: 'Plan through age', 11: 'Number of wage earners',
    32: 'Annual pre-tax 401(k) contributions',
}
NOTES = {
    26: 'Enter the pre-tax balance of the owner selected under Account access, withdrawals and taxes.',
    44: 'Enter the total yearly benefit for the Social Security claim age below.',
    45: 'Use the claim age from the Social Security benefit estimate above.',
    46: 'Enter outside tax-exempt interest. Set the share paid in cash below.',
    48: 'Use 1 for taxable first or 2 to use traditional savings up to the income ceiling.',
    52: 'Enter yearly taxable income apart from wages. Set its cash share and ages below.',
    86: 'Enter 100% if all of the other taxable income is available to spend.',
    88: 'Use the same start and end age for a one-year payment.',
    95: 'Enter the confirmed withdrawal age. Use 126 when access is unconfirmed.',
    96: 'Joint only. Enter the confirmed withdrawal age, or 126 when access is unconfirmed.',
}
VISIBLE_AREAS = re.compile(r'Inputs rows? (\d+)(?:[–-](\d+))?')
EDITOR_INSTRUCTIONS = re.compile(r'\b(on|in|return to) Inputs\b')


def _positions(sections: tuple[tuple[str, tuple[int, ...]], ...] = SECTIONS,
               ) -> tuple[dict[str, int], dict[int, int]]:
    """Give each section a heading and put its fields directly below it."""
    headings = {}
    rows = {}
    current = SECTION_START
    for title, fields in sections:
        headings[title] = current
        for offset, canonical in enumerate(fields, 1):
            rows[canonical] = current + offset
        current += 1 + max(1, len(fields))
    return headings, rows


HEADINGS, ROWS = _positions()
EXPENSE_HEADING = HEADINGS['One-time expenses']
EXPENSE_FIRST = EXPENSE_HEADING + 2
EXPENSE_EXAMPLE = (
    'Example: Roof replacement in 2032 for $12,000. Enter a cost in opening-year dollars. '
    'The planner adjusts it for inflation and uses it in every scenario that includes that year.'
)


def _entries(rows: dict[int, int], expense_first: int) -> dict[str, str]:
    """Map each canonical entry cell to its visible cell."""
    return {
        'B4': 'B4',
        **{f'{column}{source}': f'{column}{target}'
           for source, target in rows.items() for column in ('B' if source in SHARED else 'DEF')},
        **{f'{column}{row}': f'{column}{expense_first + row - 75}'
           for row in range(75, 83) for column in 'ABC'},
    }


ENTRIES = _entries(ROWS, EXPENSE_FIRST)
# Workbooks built before the spouse credit start age keep every later entry one row higher.
_EARLIER_HEADINGS, _EARLIER_ROWS = _positions(tuple(
    (title, tuple(field for field in fields if field != SPOUSE_MARKETPLACE_START_ROW))
    for title, fields in SECTIONS))
EARLIER_ENTRIES = _entries(_EARLIER_ROWS, _EARLIER_HEADINGS['One-time expenses'] + 2)


def absolute_coordinate(address: str) -> str:
    """Anchor the column and row of an address from the field map."""
    found = re.fullmatch(r'([A-Z]+)([0-9]+)', address)
    if found is None:
        raise ValueError(f'Invalid input address {address!r}.')
    return f'${found[1]}${found[2]}'


def relay(address: str, entries: Mapping[str, str] = ENTRIES) -> str:
    """Forward a literal to the calculation grid while retaining an empty entry."""
    source = f"'{SHEET}'!{absolute_coordinate(entries[address])}"
    return f'=IF(ISBLANK({source}),"",{source})'


_LITERAL_CHECK = re.compile(r'(?<=ISFORMULA\()(?:Inputs!)?(\$?[A-Z]+\$?\d+)\)')
_BLANK_SCENARIO = re.compile(r'ISBLANK\(INDEX\((D\d+):F\d+,1,B4\)\)')


def entry_checks(formula: str, entries: Mapping[str, str] = ENTRIES) -> str:
    """Check the editable source for literal-only and optional scenario inputs."""
    def physical(match: re.Match[str]) -> str:
        """Keep schema and formula checks on calculation cells in place."""
        target = entries.get(match[1].replace('$', ''))
        return f"'{SHEET}'!{absolute_coordinate(target)})" if target else match[0]

    checks = _LITERAL_CHECK.sub(physical, formula)
    return _BLANK_SCENARIO.sub(lambda match: f'{match[0][8:-1]}=""', checks)


def visible_issue(match: re.Match[str]) -> str:
    """Point a validation message at the relevant visible input or section."""
    first = int(match[1])
    if 75 <= first <= 82:
        return 'One-time expenses'
    if match[2] or first not in ROWS:
        return SHEET
    return f'{SHEET} row {ROWS[first]}'


def editor_instructions(text: str) -> str:
    """Point user-facing instructions at the editable sheet."""
    return EDITOR_INSTRUCTIONS.sub(lambda match: f'{match[1]} {SHEET}', text)


def configure(put: Callable[[str, str, object, str | None], None], values: Mapping[str, object],
              template: Callable[[str], object], *, native: bool = False) -> None:
    """Author the visible form and move its individual entry values out of the model grid."""
    def front(address: str, value: object, style: str) -> None:
        """Write a cell to the visible input sheet."""
        put(SHEET, address, value, style)

    def value(address: str) -> object:
        """Read authored values first, then labels and units from the template."""
        return values[address] if address in values else template(address)

    front('A1', 'Set up your plan', 'report_title')
    front('A2', 'Choose a scenario and work through the first four sections. Then open Summary.', 'report_body')
    front('A3', '=IF(Inputs!B70>0,"Ready to review",IF(Inputs!B71<>"OK",Inputs!B71,'
          'IF(Inputs!B129<>"OK",Inputs!B129,IF(Inputs!B133<>"OK",Inputs!B133,'
          'IF(Inputs!B84<>"OK",Inputs!B84,IF(Inputs!B99<>"OK",Inputs!B99,Inputs!B125))))))', 'report_caption')
    front('A4', 'Scenario to view or edit (1–3)', 'report_section')
    front('C4', '=IFERROR(LEFT(Inputs!B7,31)&" · "&Inputs!B136&" · "&Inputs!B137,'
          '"Choose a scenario")', 'report_caption')
    front('G4', 'Open Summary', 'report_link')
    front('A5', 'Household and plan dates', 'report_link')
    front('B5', 'Section index', 'report_link')
    front('C5', 'Savings and contributions', 'report_link')
    front('E5', 'Advanced inputs', 'report_link')
    front('G5', 'One-time expenses', 'report_link')
    for cell, label in zip('ABCDEFG', ('Assumption', 'Active value', 'Units', 'Scenario 1', 'Scenario 2', 'Scenario 3', 'Notes'), strict=True):
        front(f'{cell}6', label, 'report_table_head')
    front('H7', 'Find a section', 'report_section')
    for index, label in enumerate(HEADINGS, 8):
        front(f'H{index}', label, 'report_link')
    for label, row in HEADINGS.items():
        front(f'A{row}', label, 'detail_band')
    front(f"A{HEADINGS['Review your plan'] + 1}", 'Open Summary', 'report_link')

    for source, target in ROWS.items():
        front(f'A{target}', LABELS.get(source, value(f'A{source}')), 'label')
        front(f'C{target}', 'Shared' if source in SHARED else value(f'C{source}') or '', 'report_caption')
        front(f'G{target}', NOTES.get(source, value(f'G{source}') or ''), 'report_caption')
        if source not in SHARED:
            active = f'Inputs!B{source}'
            if source in NUMERIC_PHASE_INPUTS:
                entry = f'INDEX(D{target}:F{target},1,$B$4)'
                active = f'IFERROR(IF(OR(ISBLANK({entry}),{entry}=""),"",{active}),"")'
            front(f'B{target}', f'={active}', 'input_active')
    for column, label in zip('ABC', ('Expense', 'Year', 'Cost in opening-year dollars'), strict=True):
        front(f'{column}{EXPENSE_HEADING + 1}', label, 'report_table_head')
    front(f'G{EXPENSE_HEADING + 1}', 'Shared across all scenarios', 'report_section')
    front(f'G{EXPENSE_FIRST}', EXPENSE_EXAMPLE, 'report_body')
    for source, target in ENTRIES.items():
        entry = value(source)
        front(target, '' if entry is None else entry, 'input')
        put('Inputs', source, relay(source), None)
    # Excel INDEX returns zero for an empty literal cell. Keep that numeric
    # result for the model while the relay preserves blank-versus-zero validation.
    for row in NUMERIC_PHASE_INPUTS:
        selected = f'INDEX($D{row}:$F{row},1,$B$4)'
        put('Inputs', f'B{row}', f'=IF({selected}="",0,{selected})', None)
    for address in ('B71', 'B84', 'B129', 'B142'):
        checks = values[address]
        if not isinstance(checks, str) or not checks.startswith('='):
            raise ValueError(f'Missing input check {address}')
        visible_checks = VISIBLE_AREAS.sub(visible_issue, entry_checks(checks))
        visible_checks = editor_instructions(visible_checks)
        visible_checks = visible_checks.replace('on One-time expenses', 'in One-time expenses')
        put('Inputs', address, visible_checks, None)
    put('Inputs', MARKER, NATIVE_VERSION if native else VERSION, 'note')


def literal_location(address: str, *, ordered: bool) -> tuple[str, str]:
    """Find an editable field, retaining legacy and non-entry locations."""
    if ordered and address in ENTRIES:
        return SHEET, ENTRIES[address]
    return 'Inputs', address


def fixture_entries(values: Mapping[str, object]) -> dict[str, object]:
    """Translate canonical edit locations for disposable QA fixtures."""
    return {ENTRIES[address]: value for address, value in values.items()}


def route_entries(overrides: dict, *, ordered: bool) -> dict:
    """Translate logical fixture edits for a workbook with the ordered editor."""
    if not ordered or 'Inputs' not in overrides:
        return overrides
    result = {sheet: dict(cells) for sheet, cells in overrides.items() if sheet != 'Inputs'}
    for address, value in overrides['Inputs'].items():
        sheet, cell = literal_location(address, ordered=ordered)
        target = result.setdefault(sheet, {})
        if cell in target:
            raise ValueError(f'Duplicate edit for {sheet}!{cell}.')
        target[cell] = value
    return result
