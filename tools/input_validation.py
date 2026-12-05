"""Describe Excel entry rules for the workbook's editable assumptions."""

from lxml import etree as ET

from filing_profile import PROFILE_ROW as WORKBOOK_HOUSEHOLD_PROFILE_ROW
from irmaa_history import HISTORY
import oregon_state_details
import state_catalog
from payroll_worksheet import MONTHS as PAYROLL_MONTHS, QUOTE as PAYROLL_QUOTE
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_BROKERAGE_FACTS_ROW, KANSAS_PREVIEW_INPUT_ROWS, WORKBOOK_JURISDICTION_ROW,
)

X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def _between(cells, low, high, message, *, whole=False, optional=False):
    return cells, 'whole' if whole else 'decimal', 'between', low, high, message, optional


def _minimum(cells, low, message, *, strict=False, optional=False):
    return cells, 'decimal', 'greaterThan' if strict else 'greaterThanOrEqual', low, None, message, optional


def _custom(cells, formula, message, *, optional=False):
    return cells, 'custom', None, formula, None, message, optional


def _ages(cells, high=125):
    return _between(cells, 0, high, f'Enter a whole age from 0 to {high}.', whole=True)


def _share(cells):
    return _between(cells, 0, 1, 'Enter a percentage from 0% to 100%.')


def _rows(*rows):
    return ' '.join(f'D{row}:F{row}' for row in rows)


_PHASE_ROWS = (12, 36, 37)


_INPUT_RULES = (
    _between('B4', 1, 3, 'Choose scenario 1, 2 or 3.', whole=True),
    _ages('D8:F10 ' + _rows(45, 50, 53, 67, 87, 88)),
    _between(_rows(11, 28, 48, 97, 121), 1, 2, 'Enter 1 or 2 as shown in the row note.', whole=True),
    _minimum('D13:F13', -1, 'Enter wage growth of at least −100%.'),
    _minimum('D14:F14', -1, 'Enter inflation above −100%.', strict=True),
    _between('D15:F16', 1, 3, 'Choose investment mix 1, 2 or 3.', whole=True),
    _between(_rows(29, 92, 93, 94), 0, '$B$130', 'Enter the first tax year, up to the opening year, or 0.', whole=True),
    _between('D39:F39', 0, 9999, 'Enter the final calendar year or 0.', whole=True),
    _between('D40:F40', 0, 12, 'Enter a whole number of months from 0 to 12.', whole=True),
    _custom(_rows(54, 58), 'AND(ISNUMBER(D54),D54=INT(D54),OR(AND(D54>=0,D54<=125),D54=999))',
            'Enter a whole age from 0 to 125 or use 999 to turn this assumption off.'),
    _between('D60:F60', 0, 125, 'Enter a whole number of years from 0 to 125.', whole=True),
    _between(_rows(68, 98, 101, 116, 117), 0, 1, 'Enter 0 or 1 as shown in the row note.', whole=True),
    _ages('D95:F96 D104:F105', 126),
    _between('D102:F103', 0, 4, 'Enter a coverage code from 0 to 4.', whole=True),
    _share(_rows(55, 61, 69, 86, 89, 90, 91, 124, 126)),
    _minimum(_rows(12, *range(25, 28), *range(30, 39), 41, 42, 43, 44, 46, 47, 49, 51, 52, 56, 57, 59, 62,
                   *range(106, 116), *range(118, 121), 127, 128), 0, 'Enter zero or a positive number.'),
    _minimum('D122:F123', -1, 'Enter the income amount or −1 if unknown.'),
    _between('B75:B82', 1900, 9999, 'Enter a four-digit calendar year.', whole=True, optional=True),
    _minimum('C75:C82', 0, 'Enter zero or a positive expense.', optional=True),
    _between('B130', 2026, 9874, 'Enter a whole opening year from 2026 to 9874.', whole=True),
    _custom('B131', 'AND(ISNUMBER(B131),B131>=0,B131<1)', 'Enter a fee from 0% to less than 100%.'),
    _minimum('B132', -1, 'Enter inflation above −100%, or leave this blank.', strict=True, optional=True),
)

def _input_entry_rules():
    # A single plan-status check covers all amounts. Excel needs separate
    # rules for the fields a user can leave empty when a phase is unused.
    phase_ranges = set(_rows(*_PHASE_ROWS).split())
    for rule in _INPUT_RULES:
        areas = rule[0].split()
        clearable = [area for area in areas if area in phase_ranges]
        if not clearable:
            yield rule
            continue
        required = [area for area in areas if area not in phase_ranges]
        if required:
            yield (' '.join(required), *rule[1:])
        yield (' '.join(clearable), *rule[1:5],
               'Enter zero or a positive amount. Leave blank if the plan does not use it.', True)


RULES = {
    'Inputs': tuple(_input_entry_rules()),
    'Asset_Allocation': (
        _minimum('B6:B10', -1, 'Enter an expected return above −100%.', strict=True),
        _minimum('C6:E10', 0, 'Enter zero or a positive percentage.'),
        _between('B16:F20', -1, 1, 'Enter a correlation from −1 to 1.'),
        _share('B26:E30 B35:E39 B44:E48'),
    ),
    'Income_Targeting': (_ages('B5'), _minimum('B21 B36', 0, 'Enter zero or a positive amount.')),
    'Risk_Settings': (
        _between('B5', 0, 125, 'Enter a whole number of years from 0 to 125.', whole=True),
        _share('B6:B8'), _between('B9', 1, 2, 'Enter return convention 1 or 2.', whole=True),
        _minimum('B14:B26', -1, 'Enter a return of at least −100%.'),
        _between('B29', 1, 1000, 'Enter a whole number of paths from 1 to 1,000.', whole=True),
        _between('B30', 0, 4294967295, 'Enter a whole seed from 0 to 4,294,967,295.', whole=True),
        _minimum('B31 B33', 0, 'Enter zero or a positive number.'),
        _between('B32', 0, 1, 'Enter 0 for fixed inflation or 1 to vary prices.', whole=True),
        _custom('B34', 'AND(ISNUMBER(B34),B34>=0,B34<1)', 'Enter persistence from 0% to less than 100%.'),
        _minimum('B35:B36', -1, 'Enter inflation above −100%.', strict=True),
    ),
    'Risk_Trials': (
        _between('B3', -1, 2207, 'Enter a whole trial number from the list on this sheet.', whole=True),
    ),
}


def apply(name: str, root: ET._Element, *, with_state_policy: bool = False,
          with_single_filing_profile: bool = False, with_irmaa_history: bool = False,
          with_multi_state_policy: bool = False, with_state_filing: bool = False,
          with_state_catalog: bool = False, with_oregon_preview: bool = False,
          with_oregon_marketplace: bool = False, with_kansas_preview: bool = False,
          with_oregon_state_details: bool = False, oregon_hours_only: bool = False,
          with_oregon_ira_credit: bool = False, with_kansas_brokerage: bool = False,
          with_shared_kansas: bool = False, with_kansas_invested_annual: bool = False,
          oregon_ira_editor: str | None = None, group_oregon_coverage: bool = False,
          with_dated_payroll: bool = False) -> None:
    """Attach the input rules for this worksheet and authored policy schema."""
    rules = RULES.get(name)
    if name == 'Inputs' and with_dated_payroll:
        opening_year = _between('B130', 2025, 2026, 'Enter 2025 or 2026 as the opening year.', whole=True)
        rules = tuple(opening_year if rule[0] == 'B130' else rule for rule in rules)
    if name == PAYROLL_QUOTE:
        rules = (
            ('C4', 'list', None, '"CA,FL,TX"', None, 'Choose CA, FL or TX.', False),
            _between('C5', 2026, 2027, 'Enter the 2026 or 2027 payroll year.', whole=True),
            ('C6', 'list', None, '"Single,Joint"', None, 'Choose Single or Joint.', False),
        )
    if name == PAYROLL_MONTHS:
        rules = (_between('C8:D19', 0, 2, 'Enter 0, 1 or 2 for each month.', whole=True),)
    if name == oregon_state_details.SHEET:
        coverage = tuple(entry.visible for entry in oregon_state_details.ENTRIES if entry.canonical >= 160)
        continuation = tuple(entry.visible for entry in oregon_state_details.continuation_entries(oregon_ira_editor))
        if group_oregon_coverage:
            coverage = (*coverage,*continuation)
        hours = tuple(entry.visible for entry in oregon_state_details.ENTRIES if entry.canonical < 160)
        rules = (
            _between(_rows(*hours), 0, 8784, 'Enter assessable hours from 0 to 8,784.', optional=True),
        )
        if with_oregon_ira_credit:
            confirmation, primary, spouse, ordinary = (
                entry.visible for entry in oregon_state_details.ira_entries(oregon_ira_editor)
            )
            rules += (
                _between(_rows(confirmation, ordinary), 0, 1, 'Enter the requested confirmation.',
                         whole=True, optional=True),
                _between(_rows(primary, spouse), 0, 120, 'Enter the whole year-end age.',
                         whole=True, optional=True),
            )
        if not oregon_hours_only:
            rules = (_between(_rows(*coverage), 0, 1, 'Enter 0 or 1 for this adult and year.',
                              whole=True, optional=True), *rules)
        if continuation and not group_oregon_coverage:
            rules = (*rules, _between(_rows(*continuation), 0, 1, 'Enter the Medicare confirmation.',
                                     whole=True, optional=True))
        if with_shared_kansas:
            residence, exemption = state_catalog.KANSAS_ENTRY_ROWS
            rules = (*rules, (_rows(residence), 'list', None, '"Yes,No"', None, 'Choose Yes or No.', True),
                     _minimum(_rows(exemption), 0, 'Enter exempt retirement income of 0 or more.', optional=True))
        if with_kansas_invested_annual:
            rules = (*rules, (_rows(state_catalog.KANSAS_BASIS_ENTRY), 'list', None, '"Yes,No"', None,
                              'Choose Yes to confirm the reviewed brokerage treatment, or No.', True))
    if not rules:
        return
    if name == 'Inputs' and with_state_policy:
        row = WORKBOOK_JURISDICTION_ROW
        selected = f'D{row}'
        rule = _custom(f'{selected}:F{row}',
                                 f'AND(EXACT({selected},"{CALIFORNIA_POLICY.jurisdiction}"),'
                                 f'NOT(_xlfn.ISFORMULA({selected})))',
                                 'Enter CA for a full-year California household.')
        if with_kansas_preview:
            rule = (_rows(row), 'list', None, '"KS"', None, 'Choose KS for the Kansas preview.', False)
        if with_multi_state_policy:
            policies = state_catalog.POLICIES if with_state_catalog else (CALIFORNIA_POLICY, FLORIDA_POLICY)
            message = ('Choose CA for California, FL for Florida or TX for Texas.' if with_state_catalog
                       else 'Choose CA for California or FL for Florida.')
            if with_oregon_preview:
                policies = state_catalog.OREGON_POLICIES
                message = 'Choose CA (California), FL (Florida), TX (Texas), or OR (Oregon).'
            if with_shared_kansas:
                policies = state_catalog.KANSAS_PREVIEW_POLICIES
                message = 'Choose CA, FL, TX, OR or KS for a full-year resident.'
            options = '"' + ','.join(policy.jurisdiction for policy in policies) + '"'
            rule = (_rows(row), 'list', None, options, None, message, False)
        rules = (*rules, rule)
    if name == 'Inputs' and with_kansas_preview:
        residence, exempt_retirement = KANSAS_PREVIEW_INPUT_ROWS
        rules = (
            *rules,
            (_rows(residence), 'list', None, '"Yes,No"', None, 'Choose Yes or No.', False),
            _minimum(_rows(exempt_retirement), 0, 'Enter Kansas-exempt retirement income of 0 or more.'),
        )
    if name == 'Inputs' and with_kansas_brokerage:
        rules = (*rules, (_rows(KANSAS_BROKERAGE_FACTS_ROW), 'list', None, '"Yes,No"', None, 'Choose Yes or No.', False))
    if name == 'Inputs' and with_oregon_preview and not with_oregon_state_details:
        primary_wages, primary_hours, spouse_wages, spouse_hours = state_catalog.OREGON_PAYROLL_ROWS
        rules = (
            *rules,
            _minimum(_rows(primary_wages, spouse_wages), 0, 'Enter taxable Oregon transit wages of 0 or more.',
                     optional=True),
            _between(_rows(primary_hours, spouse_hours), 0, 8784, 'Enter assessable hours from 0 to 8,784.',
                     optional=True),
        )
    if name == 'Inputs' and with_oregon_marketplace:
        rules = (*rules, _between(_rows(*state_catalog.OREGON_MARKETPLACE_INPUT_ROWS), 0, 1,
                                 'Enter 0 for no credit or 1 for confirmed Marketplace eligibility.',
                                 whole=True, optional=True))
    if name == 'Inputs' and with_single_filing_profile:
        row = WORKBOOK_HOUSEHOLD_PROFILE_ROW
        selected = f'D{row}'
        rule = _custom(f'{selected}:F{row}',
                                 f'AND(OR(EXACT({selected},"Joint"),EXACT({selected},"Single")),'
                                 f'NOT(_xlfn.ISFORMULA({selected})))',
                                 'Enter Joint or Single as text.')
        if with_state_filing:
            rule = (_rows(row), 'list', None, '"Joint,Single"', None,
                    'Choose Joint or Single.', False)
        rules = (*rules, rule)
    if name == 'Inputs' and with_irmaa_history:
        for entry in HISTORY:
            selected = f'D{entry.status}'
            rules = (*rules,
                     _custom(f'{selected}:F{entry.status}',
                             f'AND(OR(EXACT({selected},"MFJ"),EXACT({selected},"Single")),'
                             f'NOT(_xlfn.ISFORMULA({selected})))',
                             'Enter MFJ (married filing jointly) or Single as text.', optional=True),
                     _between(f'D{entry.year}:F{entry.year}', 2025, 9874, 'Enter the tax year on the return.',
                              whole=True, optional=True))
    validations = root.find(X + 'dataValidations')
    if validations is None:
        validations = ET.Element(X + 'dataValidations')
        later = ('hyperlinks', 'printOptions', 'pageMargins', 'pageSetup', 'headerFooter',
                 'rowBreaks', 'colBreaks', 'drawing', 'legacyDrawing', 'tableParts', 'extLst')
        following = next((node for node in root if ET.QName(node).localname in later), None)
        if following is None:
            root.append(validations)
        else:
            following.addprevious(validations)
    for cells, kind, operator, first, last, message, optional in rules:
        item = ET.SubElement(validations, X + 'dataValidation', sqref=cells, type=kind,
                             allowBlank='1' if optional else '0', showErrorMessage='1', errorStyle='stop',
                             errorTitle='Check this input', error=message)
        if operator:
            item.set('operator', operator)
        ET.SubElement(item, X + 'formula1').text = str(first)
        if last is not None:
            ET.SubElement(item, X + 'formula2').text = str(last)
    validations.set('count', str(len(validations)))


def core_input_checks(*, single_profile: str | None = None):
    """Mirror entry rules in the plan status because pasting can bypass Excel validation."""
    from openpyxl.utils.cell import range_boundaries

    checks = [('OR(NOT(ISTEXT(B7)),LEN(TRIM(B7))=0)', 'Enter a scenario name on Inputs')]
    for areas, kind, operator, first, last, _, _ in _INPUT_RULES:
        # Later account, healthcare and tax inputs have their own model checks.
        rows = [r for area in areas.split() if area.startswith('D')
                for r in range(range_boundaries(area)[1], min(69, range_boundaries(area)[3]) + 1)]
        expressions = []
        for row in rows:
            # B55 is the survivor benefit in dollars. The selected scenario stores the share.
            ref = 'INDEX(D55:F55,1,B4)' if row == 55 else f'B{row}'
            if kind == 'custom':
                expression = first.replace('D54', ref)
            else:
                conditions = [f'ISNUMBER({ref})']
                if kind == 'whole':
                    conditions.append(f'{ref}=INT({ref})')
                sign = '>' if operator == 'greaterThan' else '>='
                conditions.append(f'{ref}{sign}{first}')
                if last is not None:
                    conditions.append(f'{ref}<={last}')
                expression = 'AND(' + ','.join(conditions) + ')'
            if row in _PHASE_ROWS:
                # The selected phase requires pay and spending only in years that use them.
                # Check the input itself: a reference to an empty scenario cell may display as zero.
                expression = f'OR(ISBLANK(INDEX(D{row}:F{row},1,B4)),{expression})'
            if single_profile is not None and row in (9, 11, 54, 55, 56, 57):
                # These inputs belong to the partnered scenario and its survivor branch.
                expression = f'IF({single_profile},TRUE(),{expression})'
            expressions.append(expression)
        if expressions:
            # Each IFERROR isolates bad pasted text or Excel errors to the relevant inputs.
            failing = 'NOT(IFERROR(AND(' + ','.join(expressions) + '),FALSE()))'
            first_row = rows[0]
            if len(rows) == 1:
                issue = f'Check Inputs row {first_row}'
            else:
                issue = _GROUP_MESSAGES.get(first_row, f'Check Inputs rows {first_row}–{rows[-1]}')
            checks.append((failing, issue))
    return checks


_GROUP_MESSAGES = {
    8: 'Check both ages, Social Security, the conversion end age and the plan horizon',
    11: 'Check the number of earners, Roth account type and withdrawal order on Inputs',
    12: 'Check for text or a negative amount in pay, savings, spending and income on Inputs',
    29: 'Check the first Roth tax year on Inputs',
    54: 'Check the age for survivor or long-term care costs on Inputs',
    55: 'Check the survivor benefit, tax rate and early withdrawal percentages on Inputs',
}


def expense_check():
    result = '"OK"'
    for row in reversed(range(75, 83)):
        year, cost = f'B{row}', f'C{row}'
        year_ok = f'AND(ISNUMBER({year}),{year}=INT({year}),{year}>=1900,{year}<=9999)'
        cost_ok = f'OR({cost}="",AND(ISNUMBER({cost}),{cost}>=0))'
        valid = (f'IF({year}="",OR({cost}="",AND(ISNUMBER({cost}),{cost}=0)),'
                 f'AND({year_ok},{cost_ok}))')
        result = f'IF(IFERROR({valid},FALSE()),{result},"Check the year and cost on Inputs row {row}")'
    return f'=IF(COUNTA(B83:C83)>0,"Move one-time expenses to Inputs rows 75–82",{result})'
