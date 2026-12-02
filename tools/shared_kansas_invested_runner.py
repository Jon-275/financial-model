"""Assemble a separate Kansas invested transaction from the reviewed v10 runner."""

from pathlib import Path
from types import ModuleType, SimpleNamespace

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import column_index_from_string, get_column_letter, range_boundaries

import input_order
from kansas_invested_settlement import CHECK_COLUMN
from kansas_market_receipt import MAX_AGE, SHEET, configure as author_receipt
from kansas_market_workbook import _require_local_names
from market_receipt_cells import literal_match, typed_formula
from native_risk import CONTROL, trial_end_age
from shared_catalog_runner import _require_cells, runner_source as v10_source
from state_catalog import (
    KANSAS_BASIS_ENTRY, KANSAS_BASIS_ROW, ORDERED_FIVE_STATE_NATIVE_CONTEXT, ORDERED_FIVE_STATE_NATIVE_EDITOR,
    ORDERED_FIVE_STATE_NATIVE_SCHEMA,
)
from state_catalog import ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT as CONTEXT
from state_catalog import ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR as EDITOR
from state_catalog import ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA as SCHEMA
from vba_declarations import audit_vba_declarations


RECEIPT_VERSION = 'kansas-market-receipt-shared-invested-v1'
AUDIT_NAME = 'KansasSavedTaxPaths'
CASH_YEARS = MAX_AGE
_FACT_ROWS = (9, 52, 87, 88, 44, 45, 25, 51, 127)
_OPENING = (('BC', 'Opening brokerage value'), ('BD', 'Opening brokerage basis'), ('BW', 'Opening federal loss'))
_CLOSING = (
    ('V', 'Brokerage withdrawal'), ('AE', 'Signed realized gain'), ('CE', 'Basis released'),
    ('CF', 'Basis added'), ('BC', 'Closing brokerage value'), ('BD', 'Closing brokerage basis'),
    ('BV', 'Federal capital income'), ('BW', 'Closing federal loss'), ('N', 'Gross Social Security'),
    ('AI', 'Federal taxable Social Security'), ('AS', 'Kansas taxable income'),
    ('AT', 'Kansas tax'), ('AV', 'Total tax'),
)
_AUDIT_HEADERS = ('Trial code', 'Fiscal year', *(label for _, label in (*_OPENING, *_CLOSING)))
AUDIT_WIDTH = len(_AUDIT_HEADERS)
_AUDIT_FIRST = 19
_AUDIT_END = get_column_letter(_AUDIT_FIRST + AUDIT_WIDTH - 1)
AUDIT_RANGE = '$S$9:$' + _AUDIT_END + '$' + str(8 + 3 * CASH_YEARS)
LIVE_RECEIPT = '$E$9:$H$124'
SAVED_RECEIPT = '$J$9:$M$124'
_PREVIEW_RECEIPT = 'kansas-invested-settlement-diagnostic-v1'
_ACTIVE = 'EXACT(Inputs!$B$136,"KS")'
_FRAGMENT = Path(__file__).with_name('vba') / 'RunnerSharedInvestedKansas.fragment'


def configure_receipt(model: ModuleType | SimpleNamespace) -> None:
    """Append active household and opening facts after the unchanged fiscal calendar."""
    names, cells = model.native_names[SHEET], model.cells[SHEET]
    if (names.get('KansasLiveReceipt'), names.get('KansasSavedReceipt'), cells.get('H1')) != (
        '$E$9:$H$121', '$J$9:$M$121', _PREVIEW_RECEIPT,
    ):
        raise ValueError('Build the shared invested settlement receipt before the native extension.')
    if cells['B3'].count(_PREVIEW_RECEIPT) != 1 or cells['B6'].count('$J$9:$M$121') != 1:
        raise ValueError('The shared Kansas selected receipt checks have changed.')
    if cells['B6'].count('D9:D121') != 1 or any(f'{column}{row}' in cells for row in range(122, 125)
                                                for column in 'ADEFGH'):
        raise ValueError('The Kansas household extension overlaps the fiscal receipt.')
    model.put(SHEET, 'H1', RECEIPT_VERSION, 'note')
    model.put(SHEET, 'B3', cells['B3'].replace(_PREVIEW_RECEIPT, RECEIPT_VERSION), 'report_caption')
    model.put(SHEET, 'B6', cells['B6'].replace('$J$9:$M$121', SAVED_RECEIPT).replace('D9:D121', 'D9:D124'),
              'report_caption')
    refs = tuple('Inputs!$B$' + str(row) for row in (*_FACT_ROWS, KANSAS_BASIS_ROW))
    spouse, pension, start, end, benefit, claim, balance, basis, loss, confirmation = refs
    joint = 'EXACT(Inputs!$B$137,"Joint")'
    rows = (
        ('Household pension facts', (f'IF({joint},{typed_formula(spouse)},"b")', *map(typed_formula, (pension, start, end)))),
        ('Benefits and brokerage', (typed_formula(benefit), f'IF({benefit}>0,{typed_formula(claim)},"b")',
                                    *map(typed_formula, (balance, basis)))),
        ('Federal loss and confirmed basis', tuple(map(typed_formula, (loss, confirmation)))),
    )
    for row, (label, fields) in enumerate(rows, 122):
        model.put(SHEET, f'A{row}', label, 'label')
        for col, formula in zip('EFGH', fields):
            model.put(SHEET, f'{col}{row}', f'=IF({_ACTIVE},{formula},"")', 'note')
        matches = ','.join(literal_match(f'{a}{row}', f'{b}{row}') for a, b in zip('EFGH', 'JKLM', strict=True))
        model.put(SHEET, f'D{row}', f'=IFERROR(AND({matches}),FALSE())', 'note')
    names.update(KansasLiveReceipt=LIVE_RECEIPT, KansasSavedReceipt=SAVED_RECEIPT)
    configure_audit(model)


def configure_audit(model: ModuleType | SimpleNamespace) -> None:
    """Reserve one bounded literal saved area next to the active Kansas policy receipt."""
    names = model.native_names[SHEET]
    if AUDIT_NAME in names:
        raise ValueError('The Kansas reviewed tax path range is already present.')
    for col, title in enumerate(_AUDIT_HEADERS, _AUDIT_FIRST):
        address = f'{get_column_letter(col)}8'
        if address in model.cells[SHEET]:
            raise ValueError(f'The Kansas reviewed tax path header overlaps {address}.')
        model.put(SHEET, address, title, 'header')
    names[AUDIT_NAME] = AUDIT_RANGE


def verify_receipt_layout(workbook: Workbook, xml: _Element, *, require_empty_output: bool = True) -> None:
    """Validate the authored receipt, local ranges and literal publication targets."""
    if SHEET not in workbook.sheetnames:
        raise ValueError('The shared invested Kansas worksheet is missing.')
    cells: dict[str, object] = {}

    def put(sheet: str, address: str, value: object, _style: str) -> None:
        """Collect the exact receipt cells that a private package may contain."""
        if sheet != SHEET:
            raise ValueError('A Kansas receipt formula escaped its worksheet.')
        cells[address] = value

    authored = SimpleNamespace(MODULES=[], cells={SHEET: cells}, native_names={}, put=put)
    author_receipt(authored, stress_end_age=trial_end_age(CONTROL, 'Inputs!$B$53'), variable_cpi=True, shared=True,
                   invested_trial=True, invested_stresses=True, invested_settlement=True)
    configure_receipt(authored)
    _require_cells(workbook, SHEET, cells)
    _require_local_names(workbook, xml, authored.native_names[SHEET])
    for area in (SAVED_RECEIPT, AUDIT_RANGE):
        left, top, right, bottom = range_boundaries(area)
        for row in workbook[SHEET].iter_rows(min_col=left, min_row=top, max_col=right, max_row=bottom):
            for cell in row:
                if cell.data_type in ('f', 'e') or (require_empty_output and cell.value is not None):
                    raise ValueError(f'{SHEET}!{cell.coordinate} must remain a literal publication target.')


def _array(values: tuple[int, ...]) -> str:
    """Render the shared source vector for the VBA fragment."""
    return 'Array(' + ', '.join(map(str, values)) + ')'


def runner_source(source: str) -> str:
    """Add a selected-state audit to the existing batch transaction, with a new identity."""
    source = v10_source(source, marketplace=True, kansas=True)
    aliases = '\n'.join(
        f'        Case "{col}{row}": address = "{input_order.absolute_coordinate(input_order.ENTRIES[f"{col}{row}"])}"'
        for row in _FACT_ROWS for col in 'DEF'
    )
    declarations = (
        'Private mKansasReviewedFacts As Variant\n'
        f'Private Const KANSAS_REVIEW_RECEIPT As String = "{RECEIPT_VERSION}"\n'
        f'Private Const KANSAS_REVIEW_NAME As String = "{AUDIT_NAME}"\n'
        f'Private Const KANSAS_REVIEW_RANGE As String = "{AUDIT_RANGE}"\n'
        f'Private Const KANSAS_REVIEW_WIDTH As Long = {AUDIT_WIDTH}\n'
        f'Private Const KANSAS_REVIEW_CASH_YEARS As Long = {CASH_YEARS}\n'
        f'Private Const KANSAS_CHECK_INDEX As Long = {column_index_from_string(CHECK_COLUMN)-1}\n'
        f'Private Const KANSAS_BASIS_ENTRY_ROW As Long = {KANSAS_BASIS_ENTRY}\n'
        f'Private Const KANSAS_BASIS_RELAY_ROW As Long = {KANSAS_BASIS_ROW}\n'
    )
    edits = (
        ('Private mKansasReceipt As Variant\n', 'Private mKansasReceipt As Variant\n' + declarations, 1),
        ('    Dim rawCoverage As Variant, rawKansas As Variant, useKansas As Boolean\n',
         '    Dim rawCoverage As Variant, rawKansas As Variant, useKansas As Boolean\n'
         '    Dim savedKansasTaxPaths As Range, kansasTaxPaths As Variant, oldKansasTaxPaths As Variant\n', 1),
        ('    mKansasReceipt = Empty\n', '    mKansasReceipt = Empty\n    mKansasReviewedFacts = Empty\n', 2),
        ('        rawKansas = ReadOrderedKansasFacts(book)\n',
         '        rawKansas = ReadOrderedKansasFacts(book)\n'
         '        mKansasReviewedFacts = ReadKansasReviewedFacts(book)\n', 1),
        ('        Set savedReceipt = LocalRange(receipt, "KansasSavedReceipt")\n',
         '        Set savedReceipt = LocalRange(receipt, "KansasSavedReceipt")\n'
         '        Set savedKansasTaxPaths = ValidateKansasAuditRange(receipt)\n', 1),
        ('        BeginKansasReceipt book, savedReceipt, context\n',
         '        RequireKansasReviewedFacts book\n        BeginKansasReceipt book, savedReceipt, context\n', 1),
        ('    ReDim chosenIDs(1 To 3, 1 To 1)\n',
         '    ReDim chosenIDs(1 To 3, 1 To 1)\n'
         '    If useKansas Then ReDim kansasTaxPaths(1 To 3 * KANSAS_REVIEW_CASH_YEARS, 1 To KANSAS_REVIEW_WIDTH)\n', 1),
        ('        If pairedRow > 0 Then\n', '        If pairedRow > 0 And Not useKansas Then\n', 1),
        ('            If canCheckCuts And (index <= count Or (code >= 2001 And code <= 2013)) Then\n',
         '            If Not useKansas And canCheckCuts And (index <= count Or (code >= 2001 And code <= 2013)) Then\n', 1),
        ('        captured = CaptureTrial(book, selector, pathCurrent, code, context, False, batch, order(rank), 0)\n',
         '        captured = CaptureTrial(book, selector, pathCurrent, code, context, False, batch, order(rank), 0)\n'
         '        If useKansas Then StageKansasTaxPath book, code, caseIndex, chosenIDs, kansasTaxPaths\n', 1),
        ('    If useOregon Or useKansas Then oldReceipt = savedReceipt.Value2\n',
         '    If useOregon Or useKansas Then oldReceipt = savedReceipt.Value2\n'
         '    If useKansas Then oldKansasTaxPaths = savedKansasTaxPaths.Value2\n', 1),
        ('    If useKansas Then savedReceipt.Value2 = mKansasReceipt\n',
         '    If useKansas Then\n        savedReceipt.Value2 = mKansasReceipt\n'
         '        savedKansasTaxPaths.Value2 = kansasTaxPaths\n'
         '        RequireKansasTaxPathReadback savedKansasTaxPaths, kansasTaxPaths\n    End If\n', 1),
        ('        If useKansas Then AddNote cleanupText, RestoreKansasReceipt(savedReceipt, oldReceipt)\n',
         '        If useKansas Then\n            AddNote cleanupText, RestoreKansasReceipt(savedReceipt, oldReceipt)\n'
         '            AddNote cleanupText, RestoreKansasTaxPaths(savedKansasTaxPaths, oldKansasTaxPaths)\n        End If\n', 1),
        ('    If SameStateText(mSharedState, "KS") Then RequireKansasReceipt book\n',
         '    If SameStateText(mSharedState, "KS") Then\n        RequireKansasReviewedFacts book\n'
         '        RequireKansasReceipt book\n    End If\n', 1),
        ('        Case Else: RaiseRunError "A required ordered input is missing."\n',
         aliases + '\n        Case Else: RaiseRunError "A required ordered input is missing."\n', 1),
    )
    for before, after, count in edits:
        if source.count(before) != count:
            raise ValueError(f'Unexpected shared Kansas invested runner anchor {before.strip()!r}.')
        source = source.replace(before, after)
    for old, new in ((ORDERED_FIVE_STATE_NATIVE_SCHEMA, SCHEMA), (ORDERED_FIVE_STATE_NATIVE_EDITOR, EDITOR),
                     (ORDERED_FIVE_STATE_NATIVE_CONTEXT, CONTEXT)):
        if old not in source:
            raise ValueError(f'Missing inherited runner identity {old!r}.')
        source = source.replace(old, new)
    fragment = _FRAGMENT.read_text(encoding='ascii').replace('FACT_ROWS', _array(_FACT_ROWS))
    for placeholder, fields in (('OPENING_COLUMNS', _OPENING), ('CLOSING_COLUMNS', _CLOSING)):
        fragment = fragment.replace(placeholder, _array(tuple(column_index_from_string(col)-1 for col, _ in fields)))
    audited = source + '\n' + fragment
    audit_vba_declarations(audited)
    return audited
