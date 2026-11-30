"""Assemble the native Oregon runner with its independent policy receipt."""

import re
from pathlib import Path

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import range_boundaries

from native_results import ENGINE
from state_policy_runner import BEGIN, PROTECT_OUTPUTS, RESET_SELECTOR
from vba_declarations import audit_vba_declarations


SCHEMA = 'retirement-risk-native-v7'
CONTEXT_PREFIX = 'native-risk-v7|'
RECEIPT_SHEET = 'Oregon_Market_Receipt'
POLICY_VERSION = 'or-cash-market-v1'
POLICY_VERSION_CELL = 'B274'
BATCH_GATE = (f'=IF(IFERROR({RECEIPT_SHEET}!$B$2,FALSE()),IF(AL6="OK",AL4,AL6),'
              '"Review the Oregon policy calendar through the required stress years.")')
FRAGMENT = Path(__file__).with_name('vba') / 'RunnerOregonReceipt.fragment'


def oregon_market_runner_source(source: str) -> str:
    """Add Oregon-only admission and receipt publication to the audited runner."""
    source = source.replace('\r\n', '\n').rstrip() + '\n'
    context = '    context = AssumptionRecord(book)\n'
    publish = '    results.Range("Z6:Z11").Value2 = metadata\n'
    restore = ('        note = RestoreResults(trialResults, oldBatch, trialIDs, oldIDs, pathResults, oldPaths, '
               'pathIDs, oldPathIDs, results, oldMetadata)\n'
               '        AddNote cleanupText, note\n')
    checks = '    RequireText AssumptionRecord(book), context, "The assumptions changed during the run. Run market risk again."'
    changes = (
        ('"retirement-risk-native-v1"', f'"{SCHEMA}"'),
        ('Option Explicit\n', f'Option Explicit\n\nPrivate Const OREGON_CONTEXT_PREFIX As String = "{CONTEXT_PREFIX}"\n'
         'Private mOregonReceipt As Variant\n'),
        ('    Dim preparedTrials As Boolean, preparedResults As Boolean, preparedPaths As Boolean\n',
         '    Dim preparedTrials As Boolean, preparedResults As Boolean, preparedPaths As Boolean\n'
         '    Dim receiptSheet As Worksheet, receiptProtection As Variant, preparedReceipt As Boolean\n'
         '    Dim savedReceipt As Range, oldReceipt As Variant\n'),
        ('    mRunning = True\n', '    mRunning = True\n    mOregonReceipt = Empty\n'),
        ('    ValidateRanges trialCurrent, trialResults, trialIDs, pathCurrent, pathResults, pathIDs\n',
         '    ValidateRanges trialCurrent, trialResults, trialIDs, pathCurrent, pathResults, pathIDs\n'
         '    Set receiptSheet = book.Worksheets("Oregon_Market_Receipt")\n'
         '    Set savedReceipt = LocalRange(receiptSheet, "OregonSavedReceipt")\n'
         '    RequireNoFormulas savedReceipt\n'),
        (PROTECT_OUTPUTS + BEGIN + RESET_SELECTOR, ''),
        (context, context + '    BeginOregonReceipt book, savedReceipt, context\n'
         + PROTECT_OUTPUTS + '    PrepareProtection receiptSheet, receiptProtection, preparedReceipt\n'
         + BEGIN + RESET_SELECTOR + '    Application.Calculate\n'),
        ('    oldMetadata = results.Range("Z6:Z11").Value2\n',
         '    oldMetadata = results.Range("Z6:Z11").Value2\n'
         '    oldReceipt = savedReceipt.Value2\n'),
        (publish, '    savedReceipt.Value2 = mOregonReceipt\n' + publish),
        ('    RequireText results.Range("Z1").Value2, "current",',
         '    RequireOregonBoolean LocalRange(receiptSheet, "OregonReceiptMatches").Value2, _\n'
         '        "The saved Oregon policy receipt does not match the completed batch."\n'
         '    RequireText results.Range("Z1").Value2, "current",'),
        (restore, restore + '        note = RestoreOregonReceipt(savedReceipt, oldReceipt)\n'
         '        AddNote cleanupText, note\n'),
        ('    If preparedTrials Then\n',
         '    If preparedReceipt Then\n'
         '        note = RestoreProtection(receiptSheet, receiptProtection)\n'
         '        AddNote cleanupText, note\n'
         '    End If\n'
         '    mOregonReceipt = Empty\n'
         '    If preparedTrials Then\n'),
        ('        source.Calculate\n', '        RequireOregonTrialYears book\n        source.Calculate\n'),
    )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Unexpected Oregon runner anchor for {before.strip().splitlines()[0]!r}.')
        source = source.replace(before, after, 1)
    assumption_line = re.compile(r'^([ ]+)' + re.escape(checks.lstrip()) + r'$', re.MULTILINE)
    source, count = assumption_line.subn(r'\1RequireOregonReceipt book\n\g<0>', source)
    if count != 3:
        raise ValueError('Expected the Oregon publication, reuse and capture assumption checks.')
    # The Oregon formula bank has a separate graph. Until a scoped order is
    # qualified, retries and restored inspection use the same full calculation.
    old_order = re.compile(r'^Private Sub RecalculateTrialYears\([^\n]+\)\n.*?^End Sub$', re.MULTILINE | re.DOTALL)
    source, count = old_order.subn(
        'Private Sub RecalculateTrialYears(ByVal book As Workbook, Optional ByVal restoringInspection As Boolean = False)\n'
        '    FinishTrialCalculation\n'
        '    If Not restoringInspection Then RequireOregonTrialYears book\n'
        'End Sub',
        source,
    )
    if count != 1:
        raise ValueError('Expected one ordered trial routine for the Oregon full calculation path.')
    result = source + '\n' + FRAGMENT.read_text(encoding='ascii')
    audit_vba_declarations(result)
    return result


def receipt_freshness(original: str) -> str:
    """Make a calendar change stale while preserving the other risk statuses."""
    if not original.startswith('='):
        raise ValueError('The Oregon risk status requires the regular batch check.')
    return (f'=IF(AND(Z6="complete",{RECEIPT_SHEET}!$B$2,NOT({RECEIPT_SHEET}!$B$4)),'
            f'"stale",{original[1:]})')


def require_oregon_market_layout(workbook: Workbook, xml: _Element) -> None:
    """Require the dated Oregon workbook contract before installing its runner."""
    from native_funding_paths import DATA_SHEET
    from native_results import _status
    from native_risk import MODEL_SHEETS, NATIVE_SHEETS

    required = {'Inputs', 'Projection', 'Tax_Tables', 'Risk_Data', 'Risk_Settings', 'Market_Paths',
                'Oregon_Dated_Schedule', RECEIPT_SHEET, DATA_SHEET, *MODEL_SHEETS.values(), *NATIVE_SHEETS}
    if not required.issubset(workbook.sheetnames):
        raise ValueError('The Oregon market workbook is missing its annual, trial or receipt sheets.')
    results = workbook['Risk_Data']
    if results['Z2'].value != SCHEMA or results['Z4'].value != ENGINE:
        raise ValueError('Oregon market qualification requires the native v7 workbook and matching engine.')
    if workbook['Tax_Tables'][POLICY_VERSION_CELL].value != POLICY_VERSION:
        raise ValueError('The Oregon market workbook has an unexpected tax policy version.')
    market = workbook['Market_Paths']
    if market['AL3'].value != BATCH_GATE:
        raise ValueError('The Oregon workbook must check policy coverage before admitting market runs.')
    context = market['BB3'].value
    if not isinstance(context, str) or not context.startswith(f'="{CONTEXT_PREFIX}'):
        raise ValueError('The Oregon market assumption record has the wrong schema.')
    formulas: dict[str, str] = {}

    def put(cell: str, value: str, _style: str) -> None:
        """Collect the regular authored batch freshness formula."""
        formulas[cell] = value

    _status(put)
    if results['Z1'].value != receipt_freshness(formulas['Z1']):
        raise ValueError('The Oregon market workbook must compare the live and saved policy receipts.')
    sheet_id = str(workbook.sheetnames.index(RECEIPT_SHEET))
    _require_receipt_names(xml, sheet_id)


def _require_receipt_names(xml: _Element, sheet_id: str) -> None:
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
