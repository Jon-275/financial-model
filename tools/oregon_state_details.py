"""Author the versioned State Details editor for the dated Oregon diagnostic."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from openpyxl.utils.cell import absolute_coordinate

from state_catalog import (
    KANSAS_EDITOR, KANSAS_MARKETPLACE_EDITOR, ORDERED_COMBINED_CREDIT_EDITOR,
    ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR, ORDERED_IRA_CREDIT_PREVIEW_EDITOR, ORDERED_MARKETPLACE_NATIVE_EDITOR,
    ORDERED_MARKETPLACE_PREVIEW_EDITOR, ORDERED_NATIVE_EDITOR, ORDERED_PREVIEW_EDITOR, ORDERED_RETIREMENT_GUARD_EDITOR,
    ORDERED_SHARED_OR_KS_LIVE_EDITOR, ORDERED_SHARED_OR_KS_TRIAL_EDITOR,
    ORDERED_SHARED_OR_KS_MEDICARE_EDITOR, ORDERED_SHARED_CASH_SETTLEMENT_EDITOR, ORDERED_SHARED_NATIVE_SOURCE_EDITOR,
    ORDERED_OREGON_SAMPLED_CPI_EDITOR, ORDERED_OREGON_AUTOMATIC_CPI_EDITOR, ORDERED_OREGON_COMMON_CPI_EDITOR,
    ORDERED_OREGON_COMMON_MEDICARE_EDITOR,
)

SHEET = 'State Details'
VERSION = 'ordered-oregon-marketplace-v1'
MARKET_PREFLIGHT_VERSION = 'ordered-oregon-market-preflight-v1'
PREFLIGHT_SCHEMA = 'retirement-risk-oregon-ordered-preflight-v1'
NATIVE_VERSION = 'ordered-oregon-native-market-v1'
_MEDICARE_EDITORS = (
    ORDERED_SHARED_OR_KS_MEDICARE_EDITOR, ORDERED_SHARED_CASH_SETTLEMENT_EDITOR, ORDERED_SHARED_NATIVE_SOURCE_EDITOR,
)
_SHARED_IRA_EDITORS = (ORDERED_SHARED_OR_KS_LIVE_EDITOR, ORDERED_SHARED_OR_KS_TRIAL_EDITOR,
                       *_MEDICARE_EDITORS, ORDERED_OREGON_SAMPLED_CPI_EDITOR,
                       ORDERED_OREGON_AUTOMATIC_CPI_EDITOR, ORDERED_OREGON_COMMON_CPI_EDITOR,
                       ORDERED_OREGON_COMMON_MEDICARE_EDITOR)
MARKETPLACE_VERSIONS = (VERSION, ORDERED_MARKETPLACE_PREVIEW_EDITOR, ORDERED_RETIREMENT_GUARD_EDITOR,
                        KANSAS_MARKETPLACE_EDITOR, ORDERED_COMBINED_CREDIT_EDITOR, *_SHARED_IRA_EDITORS)
IRA_EDITOR_VERSIONS = (ORDERED_IRA_CREDIT_PREVIEW_EDITOR, ORDERED_COMBINED_CREDIT_EDITOR, *_SHARED_IRA_EDITORS)
DIAGNOSTIC_VERSIONS = (*MARKETPLACE_VERSIONS, MARKET_PREFLIGHT_VERSION, ORDERED_PREVIEW_EDITOR,
                       ORDERED_IRA_CREDIT_PREVIEW_EDITOR, KANSAS_EDITOR)
NATIVE_MARKETPLACE_VERSIONS = (ORDERED_MARKETPLACE_NATIVE_EDITOR, ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR)
VERSIONS = (*DIAGNOSTIC_VERSIONS, NATIVE_VERSION, ORDERED_NATIVE_EDITOR, *NATIVE_MARKETPLACE_VERSIONS)
PAYROLL_VERSIONS = (MARKET_PREFLIGHT_VERSION, NATIVE_VERSION, ORDERED_PREVIEW_EDITOR, ORDERED_NATIVE_EDITOR,
                    ORDERED_IRA_CREDIT_PREVIEW_EDITOR, KANSAS_EDITOR)
HOURS = {2027: (143, 144), 2028: (145, 146)}
COVERAGE = {2027: (160, 161), 2028: (162, 163)}
POLICY_CHECK = 'H2'
COMBINED_TAX_CONFIRMATION = ('Enter 1 for full-year Oregon residency and standard deductions in both years, '
                             'with all payouts from one fully taxable qualifying IRA.')


@dataclass(frozen=True, slots=True)
class Entry:
    """Bind a canonical input to an exact year, adult and editor row."""

    canonical: int
    visible: int
    year: int
    adult: str
    label: str


ENTRIES = tuple(
    Entry(canonical, visible + 2 * index + member, year, adult, label)
    for calendar, visible, label in ((COVERAGE, 6, 'Marketplace eligibility'), (HOURS, 12, 'Assessable hours'))
    for index, (year, members) in enumerate(calendar.items())
    for member, (adult, canonical) in enumerate(zip(('Primary', 'Spouse'), members, strict=True))
)
IRA_CREDIT_ROWS = (164, 165, 166, 167)
IRA_CREDIT_ENTRIES = tuple(
    Entry(canonical, 17 + index, 2027, adult, label)
    for index, (canonical, adult, label) in enumerate(zip(
        IRA_CREDIT_ROWS, ('Household', 'Primary', 'Spouse', 'Household'),
        ('Qualified IRA', 'Year-end age', 'Year-end age', 'Other income'), strict=True,
    ))
)
_SHARED_IRA_ENTRIES = tuple(replace(entry, visible=22 + index) for index, entry in enumerate(IRA_CREDIT_ENTRIES))
MEDICARE_ENTRY = Entry(168,27,2029,'Primary','Full-year Medicare')
SPOUSE_MEDICARE_ENTRY = Entry(169,28,2029,'Spouse','Full-year Medicare')
BY_CANONICAL = {
    entry.canonical: entry for entry in (*ENTRIES, *IRA_CREDIT_ENTRIES, MEDICARE_ENTRY, SPOUSE_MEDICARE_ENTRY)
}
WORKER_ENTRIES = tuple(entry for entry in ENTRIES if entry.label == 'Assessable hours')


def ira_entries(version: str | None = None) -> tuple[Entry, ...]:
    """Locate the Oregon IRA inputs for this State Details editor."""
    return _SHARED_IRA_ENTRIES if version in _SHARED_IRA_EDITORS else IRA_CREDIT_ENTRIES


def continuation_entries(version: str | None) -> tuple[Entry, ...]:
    """Add the appropriate dated coverage choices to the Medicare editor."""
    if version == ORDERED_OREGON_COMMON_MEDICARE_EDITOR:
        return MEDICARE_ENTRY, SPOUSE_MEDICARE_ENTRY
    return (MEDICARE_ENTRY,) if version in _MEDICARE_EDITORS else ()


def reference(address: str) -> str:
    """Use a qualified editor reference in a workbook formula."""
    return f"'{SHEET}'!{absolute_coordinate(address)}"


def selected(row: int, *, sheet: str = 'Inputs', visible: int | None = None) -> str:
    """Read the physical scenario input, including a genuinely blank cell."""
    visible = BY_CANONICAL[row].visible if visible is None else visible
    start = f'$D${visible}' if sheet == SHEET else reference(f'D{visible}')
    scenario = '$B$4' if sheet == 'Inputs' else 'Inputs!$B$4'
    return f'INDEX({start}:$F${visible},1,{scenario})'


def selector(row: int, *, visible: int | None = None) -> str:
    """Give formulas a canonical numeric zero only when the editor is blank."""
    raw = selected(row, visible=visible)
    return f'=IF(ISBLANK({raw}),0,{raw})'


def literal(row: int, *, visible: int | None = None) -> str:
    """Require a numeric raw entry and its matching canonical selection."""
    verified = reference(f'I{BY_CANONICAL[row].visible if visible is None else visible}')
    return f'AND(_xlfn.ISFORMULA({verified}),{verified})'


def configure(put: Callable[[str, str, object, str | None], None], *, hours_only: bool = False,
              version: str | None = None) -> None:
    """Author the editor and its immutable field identities."""
    entries = WORKER_ENTRIES if hours_only else ENTRIES
    version = version or (MARKET_PREFLIGHT_VERSION if hours_only else VERSION)
    iras = ira_entries(version) if version in IRA_EDITOR_VERSIONS else ()
    if iras:
        entries = (*entries, *iras)
        put(SHEET, f'A{iras[0].visible - 1}', 'Oregon retirement-income credit', 'detail_band')
    continuation = continuation_entries(version)
    if continuation:
        entries = (*entries, *continuation)
        put(SHEET, f'A{MEDICARE_ENTRY.visible-1}', 'Oregon Medicare year', 'detail_band')
    if (hours_only and version not in PAYROLL_VERSIONS) or (not hours_only and version not in (*MARKETPLACE_VERSIONS, *NATIVE_MARKETPLACE_VERSIONS)):
        raise ValueError('Use State Details with the matching ordered editor.')
    put(SHEET, 'A1', 'Oregon state details', 'report_title')
    put(SHEET, 'A2', 'Enter Oregon facts in the same scenario column you use on Plan Inputs.', 'report_body')
    put(SHEET, 'A3', 'Back to Plan Inputs', 'report_link')
    put(SHEET, 'D3', '=IF(EXACT(Inputs!B136,"OR"),Inputs!B147,"Choose OR on Plan Inputs to use these entries.")',
        'report_caption')
    for column, label in zip('ABCDEFG', ('Year', 'Adult', 'Assumption', 'Scenario 1', 'Scenario 2',
                                         'Scenario 3', 'How to enter it'), strict=True):
        put(SHEET, f'{column}5', label, 'report_table_head')
    for entry in entries:
        row = entry.visible
        for column, value in zip('ABC', (entry.year, entry.adult, entry.label), strict=True):
            put(SHEET, f'{column}{row}', value, 'whole' if column == 'A' else 'label')
        for column in 'DEF':
            put(SHEET, f'{column}{row}', '', 'input')
        note = ('Enter 1 only if eligible all year across modeled incomes, or 0 for no credit.'
                if entry.label == 'Marketplace eligibility' else 'Enter Oregon assessable hours for a job with wages.')
        if entry in iras:
            note = {
                164: 'Enter 1 if every traditional payout is from one fully taxable qualifying IRA.',
                165: 'Enter age on December 31, 2027.',
                166: 'Enter age on December 31, 2027. Leave blank for Single.',
                167: 'For other income, enter 1 if it is fully taxable nonpension cash.',
            }[entry.canonical]
        if version in (ORDERED_COMBINED_CREDIT_EDITOR, *_SHARED_IRA_EDITORS) and entry.canonical == 164:
            note = COMBINED_TAX_CONFIRMATION
        if entry == MEDICARE_ENTRY:
            note = 'Enter 1 for a full year of Medicare with no Marketplace coverage.'
        if entry == SPOUSE_MEDICARE_ENTRY:
            note = 'Enter 1 for a full year of Medicare. Leave blank for Single.'
        put(SHEET, f'G{row}', note, 'report_caption')
        put('Inputs', f'B{entry.canonical}', selector(entry.canonical, visible=row), 'input_active')
        raw = selected(entry.canonical, sheet=SHEET, visible=row)
        active = f'Inputs!$B${entry.canonical}'
        put(SHEET, f'I{row}', f'=IFERROR(AND(NOT(ISBLANK({raw})),ISNUMBER({raw}),'
            f'NOT(_xlfn.ISFORMULA({raw})),_xlfn.ISFORMULA({active}),{active}={raw}),FALSE())', None)
    if hours_only:
        put(SHEET, 'A6', 'Use ordinary income and brokerage cash at cost. Marketplace credits are disabled.', 'report_caption')
        put(SHEET, 'A7', 'Enter hours for either working year, even if a stress path uses it after the base plan ends.',
            'report_caption')
        note = ('Run market risk on Summary after checking the selected Oregon assumptions.'
                if version in (NATIVE_VERSION, ORDERED_NATIVE_EDITOR) else
                'This preflight checks Oregon assumptions. Saved market batches are unavailable.')
        put(SHEET, 'A10', note, 'report_caption')
    else:
        put(SHEET, 'A10', 'Confirm public coverage, Medicare and employer coverage before entering 1.', 'report_caption')
        if version in (ORDERED_MARKETPLACE_PREVIEW_EDITOR, ORDERED_RETIREMENT_GUARD_EDITOR, *NATIVE_MARKETPLACE_VERSIONS):
            put(SHEET, 'A16', 'Enter 0 or 1 for both years. A stress can reach 2028 after a shorter base plan ends.',
                'report_caption')
    put(SHEET, 'A11', 'Oregon employee payroll', 'detail_band')
    checks = [f'AND(EXACT(H1,"{version}"),NOT(_xlfn.ISFORMULA(H1)))']
    for entry in entries:
        row = entry.visible
        checks.extend((
            f'AND(ISNUMBER(A{row}),A{row}={entry.year},NOT(_xlfn.ISFORMULA(A{row})))',
            f'AND(EXACT(B{row},"{entry.adult}"),NOT(_xlfn.ISFORMULA(B{row})))',
            f'AND(EXACT(C{row},"{entry.label}"),NOT(_xlfn.ISFORMULA(C{row})))',
        ))
    put(SHEET, 'H1', version, 'note')
    put(SHEET, POLICY_CHECK, f'=IFERROR(AND({",".join(checks)}),FALSE())', None)
