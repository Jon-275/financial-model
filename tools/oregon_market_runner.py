"""Assemble the native Oregon runner with its independent policy receipt."""

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import range_boundaries

import input_order
from oregon_dated_settlement import DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS
from native_results import ENGINE
from oregon_market_receipt import _typed
import oregon_state_details as details
from state_market_runner import FRAGMENT, state_market_runner_source
from vba_declarations import audit_vba_declarations


SCHEMA = 'retirement-risk-native-v7'
CONTEXT_PREFIX = 'native-risk-v7|'
ORDERED_SCHEMA = 'retirement-risk-native-v7-ordered'
ORDERED_CONTEXT_PREFIX = 'native-risk-v7-ordered|'
ORDERED_RECEIPT_RECTANGLES = ((5, 69, 131), (71, 135, 131))
RECEIPT_SHEET = 'Oregon_Market_Receipt'
POLICY_VERSION = 'or-cash-market-v1'
POLICY_VERSION_CELL = 'B274'
BATCH_GATE = (f'=IF(IFERROR({RECEIPT_SHEET}!$B$2,FALSE()),IF(AL6="OK",AL4,AL6),'
              '"Review the Oregon policy calendar through the required stress years.")')
ORDERED_FRAGMENT = FRAGMENT.with_name('RunnerOrderedOregon.fragment')
ORDERED_ENTRY_CELLS = ('B4', 'B130', *(f'{col}{row}' for col in 'DEF'
                                    for row in (8, 10, 11, 12, 13, 126, 136, 137)))
MARKETPLACE_PLAN_ROWS = (9, 53, *range(101, 112), 116, 117, 118, 119, 120)
MARKETPLACE_ENTRY_CELLS = tuple(f'{col}{row}' for col in 'DEF' for row in MARKETPLACE_PLAN_ROWS)


def ordered_receipt_refs(*, marketplace: bool = False, combined_editor: str | None = None) -> tuple[str, ...]:
    """Locate the literal Oregon facts used by the matching ordered editor."""
    refs = (details.reference('H1'), *(details.selected(entry.canonical, sheet=RECEIPT_SHEET)
                                       for entry in details.WORKER_ENTRIES))
    if marketplace:
        refs += tuple(details.selected(row, sheet=RECEIPT_SHEET) for rows in details.COVERAGE.values() for row in rows)
        refs += (f'{DATED_SCHEDULE}!${MARKETPLACE_BASIS_ADDRESS[0]}${MARKETPLACE_BASIS_ADDRESS[1:]}',)
    if combined_editor is not None:
        ira = details.ira_entries(combined_editor)
        medicare = details.continuation_entries(combined_editor)
        if not marketplace or len(medicare) != 2:
            raise ValueError('Use the combined Oregon editor with dated Marketplace and Medicare facts.')
        refs += tuple(details.selected(entry.canonical, sheet=RECEIPT_SHEET, visible=entry.visible)
                      for entry in (*ira, *medicare))
    return refs


def _ordered_entries(*, marketplace: bool = False) -> str:
    """Generate a VBA literal reader from the exact ordered formula map."""
    keys = (*ORDERED_ENTRY_CELLS, *MARKETPLACE_ENTRY_CELLS) if marketplace else ORDERED_ENTRY_CELLS
    cases = '\n'.join(f'        Case "{key}": address = "{input_order.absolute_coordinate(input_order.ENTRIES[key])}"'
                      for key in keys)
    return f'''
Private Function OrderedOregonEntry(ByVal inputs As Worksheet, ByVal canonical As String) As Range
    Dim address As String, qualified As String
    Select Case canonical
{cases}
        Case Else: RaiseRunError "A required ordered Oregon input is missing."
    End Select
    qualified = "'{input_order.SHEET}'!" & address
    If Not inputs.Range(canonical).HasFormula Then RaiseRunError "Restore the Oregon Plan Inputs link."
    RequireText inputs.Range(canonical).Formula, _
        "=IF(ISBLANK(" & qualified & ")," & Chr$(34) & Chr$(34) & "," & qualified & ")", _
        "Restore the Oregon Plan Inputs link."
    Set OrderedOregonEntry = inputs.Parent.Worksheets("{input_order.SHEET}").Range(address)
    If OrderedOregonEntry.HasFormula Then RaiseRunError "Enter a literal value on Plan Inputs."
End Function
'''


def oregon_market_runner_source(source: str, *, ordered: bool = False) -> str:
    """Add the shared receipt transaction and the ordered Oregon input checks."""
    schema, prefix = (ORDERED_SCHEMA, ORDERED_CONTEXT_PREFIX) if ordered else (SCHEMA, CONTEXT_PREFIX)
    source = state_market_runner_source(source, state='Oregon', code='OR', schema=schema, context_prefix=prefix)
    if not ordered:
        return source
    changes = (
        ('Private mOregonReceipt As Variant\n',
         f'Private Const ORDERED_OREGON_VERSION As String = "{details.NATIVE_VERSION}"\n'
         'Private mOregonReceipt As Variant\n'),
        ('    Dim captured As Variant, order() As Long',
         '    Dim rawOregon As Variant\n    Dim captured As Variant, order() As Long'),
        ('    Set book = ThisWorkbook\n', '    Set book = ThisWorkbook\n    rawOregon = ReadOrderedOregonFacts(book)\n'),
        ('    BeginOregonReceipt book, savedReceipt, context\n',
         '    RequireOrderedOregonRelay book, rawOregon\n    BeginOregonReceipt book, savedReceipt, context\n'),
        ('    selectorRestored = True\n', '    selectorRestored = True\n'
         '    RequireOrderedOregonUnchanged book, rawOregon\n'),
    )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Unexpected ordered Oregon runner anchor for {before.strip().splitlines()[0]!r}.')
        source = source.replace(before, after, 1)
    source += '\n' + ORDERED_FRAGMENT.read_text(encoding='ascii') + _ordered_entries()
    audit_vba_declarations(source)
    return source

def receipt_freshness(original: str, *, shared: bool = False) -> str:
    """Make a calendar change stale while preserving the other risk statuses."""
    if not original.startswith('='):
        raise ValueError('The Oregon risk status requires the regular batch check.')
    state = 'EXACT(Inputs!$B$136,"OR"),' if shared else ''
    return (f'=IF(AND({state}Z6="complete",{RECEIPT_SHEET}!$B$2,NOT({RECEIPT_SHEET}!$B$4)),'
            f'"stale",{original[1:]})')


def receipt_inspection(original: str, *, shared: bool = False) -> str:
    """Gate an inspected path on Oregon years only when Oregon is active."""
    check = f'IFERROR({RECEIPT_SHEET}!$B$5,FALSE())'
    if shared:
        check = f'IF(EXACT(Inputs!$B$136,"OR"),{check},TRUE())'
    return f'=IF({check},{original[1:]},0)'


def require_oregon_market_layout(workbook: Workbook, xml: _Element, *, ordered: bool = False) -> None:
    """Require the dated Oregon workbook contract before installing its runner."""
    from native_funding_paths import DATA_SHEET
    from native_results import _status
    from native_risk import MODEL_SHEETS, NATIVE_SHEETS

    required = {'Inputs', 'Projection', 'Tax_Tables', 'Risk_Data', 'Risk_Settings', 'Market_Paths',
                'Oregon_Dated_Schedule', RECEIPT_SHEET, DATA_SHEET, *MODEL_SHEETS.values(), *NATIVE_SHEETS}
    if not required.issubset(workbook.sheetnames):
        raise ValueError('The Oregon market workbook is missing its annual, trial or receipt sheets.')
    if ordered != (input_order.SHEET in workbook.sheetnames):
        raise ValueError('Select the matching ordered or original Oregon runner.')
    results = workbook['Risk_Data']
    schema, prefix = (ORDERED_SCHEMA, ORDERED_CONTEXT_PREFIX) if ordered else (SCHEMA, CONTEXT_PREFIX)
    if results['Z2'].value != schema or results['Z4'].value != ENGINE:
        raise ValueError('Oregon market qualification requires the native v7 workbook and matching engine.')
    if workbook['Tax_Tables'][POLICY_VERSION_CELL].value != POLICY_VERSION:
        raise ValueError('The Oregon market workbook has an unexpected tax policy version.')
    market = workbook['Market_Paths']
    if market['AL3'].value != BATCH_GATE:
        raise ValueError('The Oregon workbook must check policy coverage before admitting market runs.')
    context = market['BB3'].value
    if not isinstance(context, str) or not context.startswith(f'="{prefix}'):
        raise ValueError('The Oregon market assumption record has the wrong schema.')
    formulas: dict[str, str] = {}

    def put(cell: str, value: str, _style: str) -> None:
        """Collect the regular authored batch freshness formula."""
        formulas[cell] = value

    _status(put)
    if results['Z1'].value != receipt_freshness(formulas['Z1']):
        raise ValueError('The Oregon market workbook must compare the live and saved policy receipts.')
    sheet_id = str(workbook.sheetnames.index(RECEIPT_SHEET))
    _require_receipt_names(xml, sheet_id, ordered=ordered)
    if ordered:
        _require_ordered_editor(workbook)


def _require_ordered_editor(workbook: Workbook, *, version: str = details.NATIVE_VERSION,
                            shared: bool = False, marketplace: bool = False) -> None:
    """Check the named workbook's physical year, adult and input relays."""
    if details.SHEET not in workbook.sheetnames:
        raise ValueError('The ordered Oregon workbook needs State Details.')
    inputs, editor = workbook['Inputs'], workbook[details.SHEET]
    if (inputs[input_order.MARKER].value, editor['H1'].value) != (version,) * 2:
        raise ValueError('Use the matching ordered Oregon editor.')
    keys = (*ORDERED_ENTRY_CELLS, *MARKETPLACE_ENTRY_CELLS) if marketplace else ORDERED_ENTRY_CELLS
    for key in keys:
        if inputs[key].value != input_order.relay(key):
            raise ValueError(f'The ordered Oregon Plan Inputs relay changed at {key}.')
    for entry in (details.ENTRIES if marketplace else details.WORKER_ENTRIES):
        actual = tuple(editor[f'{col}{entry.visible}'].value for col in 'ABC')
        if actual != (entry.year, entry.adult, entry.label) or inputs[f'B{entry.canonical}'].value != details.selector(entry.canonical):
            raise ValueError(f'The ordered Oregon State Details row {entry.visible} changed.')
    receipt = workbook[RECEIPT_SHEET]
    columns = 'NOPQRSTUVW' if marketplace else 'NOPQR'
    for column, ref in zip(columns, ordered_receipt_refs(marketplace=marketplace), strict=True):
        expected = f'=IF(EXACT(Inputs!$B$136,"OR"),{_typed(ref)},"")' if shared else '=' + _typed(ref)
        if receipt[f'{column}6'].value != expected:
            raise ValueError(f'The ordered Oregon typed receipt field {column}6 changed.')


def _require_receipt_names(xml: _Element, sheet_id: str, *, ordered: bool = False) -> None:
    """Validate the local receipt ranges in the macro package."""
    prefixes = (f"'{RECEIPT_SHEET}'!", f'{RECEIPT_SHEET}!')
    names: dict[str, str] = {}
    for entry in xml.findall('{*}definedNames/{*}definedName'):
        if entry.get('localSheetId') != sheet_id:
            continue
        key, target = entry.get('name', ''), entry.text or ''
        prefix = next((option for option in prefixes if target.startswith(option)), None)
        if key in names or prefix is None:
            raise ValueError('The Oregon workbook has an invalid local policy receipt name.')
        names[key] = target.removeprefix(prefix)
    for name, location in (
        ('OregonReceiptCoverage', '$B$2'), ('OregonReceiptMatches', '$B$4'), ('OregonTrialPolicyYears', '$B$5'),
    ):
        if names.get(name) != location:
            raise ValueError('The Oregon workbook is missing a required policy receipt check.')
    rectangles = []
    for name in ('OregonLiveReceipt', 'OregonSavedReceipt'):
        try:
            left, first, right, last = range_boundaries(names[name])
        except (KeyError, ValueError):
            raise ValueError('The Oregon workbook needs two rectangular policy receipt ranges.') from None
        if None in (left, first, right, last) or first != 6 or not 7 <= last <= 131 or not 9 <= right - left + 1 <= 81:
            raise ValueError('The Oregon workbook policy receipt ranges have an unsupported shape.')
        rectangles.append((left, right, last))
    live, saved = rectangles
    if live[0] != 5 or live[1] >= saved[0] or live[2] != saved[2] or live[1] - live[0] != saved[1] - saved[0]:
        raise ValueError('The Oregon workbook policy receipts must have matching, disjoint dimensions.')
    if ordered and (live, saved) != ORDERED_RECEIPT_RECTANGLES:
        raise ValueError('The ordered Oregon receipt ranges must include the exact worker and fiscal fields.')
