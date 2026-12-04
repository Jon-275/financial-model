"""Bind a private age-65 donor to one raw shared Plan Inputs source."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

import input_order
from missouri_ordered_age65 import MissouriOrderedAge65Transition
from missouri_worksheet import _LIMIT
from ordered_input_reader import OrderedInputWorkbook
from package_model import CT, q, read
from risk_engine.missouri_ordered_inputs import _expenses, _integer, _literal
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_EDITOR as RETIREMENT_LAYOUT


BINDING = 'Missouri Age-65 Binding'
BINDING_VERSION = 'private-shared-missouri-age65-2027-2028-v1'
SHARED_LAYOUT = 'ordered-five-state-marketplace-trials-v1'
_MARKERS = {
    'Inputs': {input_order.MARKER: SHARED_LAYOUT},
    'Tax_Tables': {'B266': 'workbook-state-policy-five-state-preview-v1'},
    'Market_Paths': {'AL3': 'Saved market results are unavailable in this state catalog preview.', 'BB3': None},
    'Risk_Data': {'Z2': 'retirement-risk-ordered-five-state-receipt-preview-v1', 'Z6': None, 'Z8': None},
}


def missouri_ordered_layout(workbook: Workbook) -> str:
    """Use the exact physical editor of a reviewed source or its named trial workbook."""
    detected = workbook['Inputs'][input_order.MARKER].value
    if detected not in (SHARED_LAYOUT, RETIREMENT_LAYOUT):
        raise ValueError('Use a reviewed ordered Missouri workbook layout.')
    if detected == RETIREMENT_LAYOUT:
        markers = ((input_order.SHEET, input_order.MARKER), ('State Details', 'H1'))
        if any(workbook[sheet][address].value != RETIREMENT_LAYOUT or workbook[sheet][address].data_type == 'f'
               for sheet, address in markers):
            raise ValueError('The prepared Missouri editor identities differ.')
    return detected


def read_shared_age65_layout(source: Path, *, retirement: bool = False) -> str:
    """Require the explicitly chosen clean prepared source before authoring the donor."""
    if retirement:
        from shared_cash_native_source import require_retirement_source_bytes

        if source.suffix != '.xlsx':
            raise ValueError('Use the macro-free six-state retirement source for Missouri.')
        payload = source.read_bytes()
        require_retirement_source_bytes(payload, mounted=False)
        with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as workbook:
            if missouri_ordered_layout(workbook) != RETIREMENT_LAYOUT:
                raise ValueError('Use the matching six-state retirement editor for Missouri.')
        return RETIREMENT_LAYOUT
    with ZipFile(source) as archive:
        content = read(archive, '[Content_Types].xml')
        workbook = content.find(f'{q(CT, "Override")}[@PartName="/xl/workbook.xml"]')
        if (source.suffix != '.xlsx' or workbook is None or workbook.get('ContentType') !=
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
                or any(any(part in name.lower() for part in ('vbaproject', 'externallink', 'activex'))
                       for name in archive.namelist())):
            raise ValueError('Use the original macro-free five-state receipt preflight for the age-65 donor.')
    with closing(load_workbook(source, read_only=True, keep_links=False)) as workbook:
        for tab, controls in _MARKERS.items():
            if tab not in workbook or any(workbook[tab][address].value != value for address, value in controls.items()):
                raise ValueError('Use the original macro-free five-state receipt preflight for the age-65 donor.')
    return SHARED_LAYOUT


def _reference(address: str) -> str:
    """Anchor a physical input so each repeated receipt row reads the same source."""
    return f"'{input_order.SHEET}'!{input_order.absolute_coordinate(address)}"


def shared_budget_guard(budget: str) -> str:
    """Check the only editable input without relying on a displayed or cached summary."""
    if not budget:
        return 'TRUE()'
    ref = _reference(budget)
    return f'AND(ISNUMBER({ref}),NOT(_xlfn.ISFORMULA({ref})),{ref}>=0,{ref}<={_LIMIT},{ref}=ROUND({ref},2))'


def shared_other_bills(budget: str, expenses: Decimal, confirmed: Decimal) -> str:
    """Price the reviewed dated expense once, independently of the linked display value."""
    return f'ROUND({_reference(budget)}+{expenses:f},2)' if budget else format(confirmed, 'f')


def _binding_cells(
    digest: str, scenario: int, filing: str, literals: dict[str, object], *,
    budget: str, expenses: Decimal, other_bills: Decimal,
) -> dict[str, object]:
    """Capture fixed sources and separately validate the sole editable 2028 amount."""
    cells: dict[str, object] = {
        'A1': 'Private Missouri age-65 assumptions',
        'A2': 'Shared source workbook SHA-256', 'B2': digest,
        'A3': 'Fixed scenario facts match',
        'A4': 'Scenario number', 'B4': scenario,
        'A5': 'Household filing profile', 'B5': filing,
        'A6': '2028 spending entry', 'B6': budget or 'Fixed',
        'A7': 'Reviewed 2028 one-time expenses', 'B7': expenses,
        'A8': 'First cash year', 'B8': 2027, 'A9': 'Last cash year', 'B9': 2028,
        'A10': 'Binding version', 'B10': BINDING_VERSION,
        'A11': 'Reviewed other bills in 2028', 'B11': other_bills,
        'A12': 'Plan Inputs source', 'B12': 'Captured entry', 'C12': 'Matches',
        'D2': 'Shared status', 'D3': '=TRUE()', 'D4': '=B11',
    }
    for row, (address, expected) in enumerate(literals.items(), 13):
        ref = _reference(address)
        captured = f'B{row}'
        if expected is None:
            comparison = f'ISBLANK({ref}),ISBLANK({captured})'
        elif isinstance(expected, str):
            if expected.startswith('='):
                raise ValueError('The captured Plan Inputs text must not begin with an equals sign.')
            if len(expected) > 200:
                raise ValueError('Use at most 200 characters in each reviewed Plan Inputs text entry.')
            exact = '"' + expected.replace('"', '""') + '"'
            comparison = f'ISTEXT({ref}),ISTEXT({captured}),EXACT({ref},{exact}),EXACT({captured},{exact})'
        else:
            comparison = f'ISNUMBER({ref}),ISNUMBER({captured}),{ref}={expected},{captured}={expected}'
        cells.update({
            f'A{row}': ref, f'B{row}': expected,
            f'C{row}': f'=IFERROR(AND(NOT(_xlfn.ISFORMULA({ref})),NOT(_xlfn.ISFORMULA({captured})),{comparison}),FALSE())',
        })
    cells['B3'] = (f'=AND(C13:C{12 + len(literals)},B4={scenario},EXACT(B5,"{filing}"),'
                   f'EXACT(B6,"{budget or "Fixed"}"),B7={expenses:f},B8=2027,B9=2028,B11={other_bills:f},'
                   f'EXACT(B2,"{digest}"),EXACT(B10,"{BINDING_VERSION}"))')
    if budget:
        cells['D3'] = f'=IFERROR({shared_budget_guard(budget)},FALSE())'
        cells['D4'] = f'=IF(D3,ROUND({_reference(budget)}+B7,2),0)'
    return cells


def shared_age65_binding(
    source: Path, review: MissouriOrderedAge65Transition, *, retirement: bool = False,
) -> dict[str, object]:
    """Bind exactly one confirmed profile and allow separate retirement spending when proven."""
    payload = source.read_bytes()
    digest = sha256(payload).hexdigest()
    first, later = review.first, review.second
    expected = RETIREMENT_LAYOUT if retirement else SHARED_LAYOUT
    if digest != first.source_sha256 or first.layout_version != expected:
        raise ValueError('The shared source differs from the reviewed ordered receipt.')
    if retirement:
        from shared_cash_native_source import require_retirement_source_bytes

        require_retirement_source_bytes(payload, mounted=False)
    selected = first.scenario_number
    col = 'DEF'[selected - 1]
    filing = 'Single' if later.opening.filing == 'Single' else 'Joint'
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook, expected_layout=expected).inputs
        retirement = _integer(_literal(ordered, f'{col}10', 'Retirement age'), 'Retirement age', 0, 125)
        if first.settlement.opening.owners[0].age + 1 >= retirement:
            raise ValueError('The shared age-65 donor requires working income in 2027.')
        retired = later.opening.owners[0].age + 1 >= retirement
        if retired != (filing == 'Joint'):
            raise ValueError('Use the reviewed working Single or newly retired Joint profile.')
        editable = f'{col}37' if retired else ''
        literals = {
            physical: _literal(ordered, canonical, 'Shared Plan Inputs entry')
            for canonical, physical in input_order.ENTRIES.items()
            if canonical != editable and (canonical.startswith((col, 'B')) or 75 <= int(canonical[1:]) <= 82)
        }
        expenses = _expenses(ordered, year=2028)
    other_bills = Decimal(later.bills_due_cents).scaleb(-2) - sum(owner.cash_cost for owner in review.facts_2028.owners)
    return _binding_cells(digest, selected, filing, literals, budget=input_order.ENTRIES.get(editable, ''),
                          expenses=expenses, other_bills=other_bills)
