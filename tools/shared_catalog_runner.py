"""Assemble the private ordered catalog runner using full calculation."""

import re
from collections import defaultdict
from types import ModuleType

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import get_column_letter

import input_order
import kansas_market_receipt
from kansas_annual_preview import shared_fact_relay
from kansas_variable_cpi import shared_cash_capture
from native_capture import ANNUAL_CAPACITY, CONTEXT, SIGNATURE, write_context
from native_funding_paths import DATA_SHEET, SIGNATURE as PATH_SIGNATURE
from native_results import ENGINE, VALID_CAPTURE_COUNT_FORMULA, _status
from ordered_input_reader import OrderedInputs
import state_catalog
from ordered_input_runner import runner_source as ordered_source
from oregon_dated_settlement import (
    DATED_SCHEDULE, MARKETPLACE_BASIS, MARKETPLACE_BASIS_ADDRESS, configure as author_schedule,
)
from oregon_market_runner import (
    FRAGMENT, MARKETPLACE_PLAN_ROWS, ORDERED_FRAGMENT, POLICY_VERSION, POLICY_VERSION_CELL, RECEIPT_SHEET, _ordered_entries,
    _require_ordered_editor, _require_receipt_names, ordered_receipt_refs, receipt_freshness, receipt_inspection,
)
from oregon_market_workbook import _bind_receipt
from oregon_ordered_reader import _validate_marketplace_policy
from risk_engine.scenario import TAX_TABLE_LAST_ROW
from state_policy import WORKBOOK_STATE_POLICY_SCHEMA_CELL
from state_market_runner import FRAGMENT as RECEIPT_TRANSACTION
from state_policy_runner import PROTECT_OUTPUTS, state_policy_runner_source
from vba_declarations import audit_vba_declarations


def runner_source(source: str, *, marketplace: bool = False, kansas: bool = False) -> str:
    """Combine catalog admission with selected-state receipt capture and rollback."""
    if kansas and not marketplace:
        raise ValueError('The shared Kansas runner requires the dated Marketplace catalog.')
    editor = (state_catalog.ORDERED_FIVE_STATE_NATIVE_EDITOR if kansas else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_EDITOR if marketplace else state_catalog.ORDERED_NATIVE_EDITOR)
    prefix = (state_catalog.ORDERED_FIVE_STATE_NATIVE_CONTEXT if kansas else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_CONTEXT if marketplace else state_catalog.ORDERED_NATIVE_CONTEXT)
    source = ordered_source(state_policy_runner_source(
        source, with_state_catalog=True, shared_catalog=True, marketplace=marketplace, kansas=kansas,
    ), version=editor)
    shared_state = ('Private mSharedState As String\nPrivate mSharedFiling As String\n'
                    'Private mOregonReceipt As Variant\n'
                    f'Private Const OREGON_CONTEXT_PREFIX As String = "{prefix}"\n'
                    f'Private Const ORDERED_OREGON_VERSION As String = "{editor}"\n')
    if marketplace:
        shared_state += (
            f'Private Const OREGON_MARKETPLACE_BASIS_ADDRESS As String = "{MARKETPLACE_BASIS_ADDRESS}"\n'
            f'Private Const OREGON_MARKETPLACE_BASIS As String = "{MARKETPLACE_BASIS}"\n'
        )
    restore = ('        note = RestoreResults(trialResults, oldBatch, trialIDs, oldIDs, pathResults, oldPaths, '
               'pathIDs, oldPathIDs, results, oldMetadata)\n        AddNote cleanupText, note\n')
    capture_calculation = ('        If attempt = 1 Then\n            FinishTrialCalculation\n        Else\n'
                           '            CheckCancelled\n            RecalculateTrialYears book\n        End If\n')
    replacements = (
        ('Option Explicit\n', 'Option Explicit\n\n' + shared_state),
        ('    Dim filingIdentity As String\n', '    Dim filingIdentity As String, useOregon As Boolean, rawOregon As Variant\n'
         '    Dim receipt As Worksheet, savedReceipt As Range, oldReceipt As Variant\n'
         '    Dim receiptProtection As Variant, preparedReceipt As Boolean\n'),
        ('    mRunning = True\n', '    mRunning = True\n    mOregonReceipt = Empty\n'),
        ('    filingIdentity = ReadWorkbookFilingIdentity(book, False)\n',
         '    filingIdentity = ReadWorkbookFilingIdentity(book, False)\n'
         '    mSharedState = jurisdiction\n    mSharedFiling = filingIdentity\n'
         '    useOregon = SameStateText(jurisdiction, "OR")\n'
         '    If useOregon Then\n        rawOregon = ReadOrderedOregonFacts(book)\n'
         '        Set receipt = book.Worksheets("Oregon_Market_Receipt")\n'
         '        Set savedReceipt = LocalRange(receipt, "OregonSavedReceipt")\n'
         '        RequireNoFormulas savedReceipt\n    End If\n'),
        ('    book.Worksheets("Inputs").Calculate\n    RecalculateStateSelection book, jurisdiction\n',
         '    FinishTrialCalculation\n'),
        ('    RequireFilingRiskContext book, filingIdentity, jurisdiction, context\n',
         '    RequireFilingRiskContext book, filingIdentity, jurisdiction, context\n'
         '    If useOregon Then\n        RequireOrderedOregonRelay book, rawOregon\n'
         '        BeginOregonReceipt book, savedReceipt, context\n    End If\n'),
        (PROTECT_OUTPUTS, PROTECT_OUTPUTS +
         '    If useOregon Then PrepareProtection receipt, receiptProtection, preparedReceipt\n'),
        ('    selectorRestored = True\n', '    selectorRestored = True\n'
         '    If useOregon Then RequireOrderedOregonUnchanged book, rawOregon\n'),
        ('    oldMetadata = results.Range("Z6:Z11").Value2\n',
         '    oldMetadata = results.Range("Z6:Z11").Value2\n'
         '    If useOregon Then oldReceipt = savedReceipt.Value2\n'),
        ('    results.Range("Z6:Z11").Value2 = metadata\n    Application.Calculate\n',
         '    If useOregon Then savedReceipt.Value2 = mOregonReceipt\n'
         '    results.Range("Z6:Z11").Value2 = metadata\n'
         '    FinishTrialCalculation\n'
         '    If useOregon Then RequireOregonBoolean LocalRange(receipt, "OregonReceiptMatches").Value2, _\n'
         '        "The shared batch does not match the Oregon policy receipt."\n'),
        (restore, restore + '        If useOregon Then AddNote cleanupText, RestoreOregonReceipt(savedReceipt, oldReceipt)\n'),
        ('    If preparedTrials Then\n', '    If preparedReceipt Then\n'
         '        AddNote cleanupText, RestoreProtection(receipt, receiptProtection)\n'
         '    End If\n    mOregonReceipt = Empty\n    mSharedState = vbNullString\n    mSharedFiling = vbNullString\n'
         '    If preparedTrials Then\n'),
        (capture_calculation, '        FinishTrialCalculation\n'
         '        If SameStateText(mSharedState, "OR") Then RequireOregonTrialYears book\n'),
        ('    UpdateInactiveFunding book, years\n', ''),
        ('    selector.Value2 = savedValue\n    Application.Calculate\n'
         '    book.Worksheets("Market_Paths").Range("A3:AL3").Calculate\n',
         '    selector.Value2 = savedValue\n    FinishTrialCalculation\n'),
        ('        .Calculate\n        years = WholeNumber(.Value2, 0, ANNUAL_CAPACITY,',
         '        years = WholeNumber(.Value2, 0, ANNUAL_CAPACITY,'),
        ('    If years = 0 Then\n        UpdateInactiveFunding book, years\n        Exit Sub\n    End If\n',
         '    If years = 0 Then Exit Sub\n'),
        ('    RecalculateTrialYears book, True\n',
         '    If SameStateText(book.Worksheets("Inputs").Range("B136").Value2, "OR") Then RequireOregonTrialYears book\n'),
    )
    if marketplace:
        replacements += (
            ('    Dim receipt As Worksheet,', '    Dim rawCoverage As Variant\n    Dim receipt As Worksheet,'),
            ('        rawOregon = ReadOrderedOregonFacts(book)\n',
             '        rawOregon = ReadOrderedOregonFacts(book)\n        rawCoverage = ReadOrderedMarketplaceCoverage(book)\n'),
            ('        RequireOrderedOregonRelay book, rawOregon\n',
             '        RequireOrderedOregonRelay book, rawOregon\n        RequireOrderedMarketplaceRelay book, rawCoverage\n'),
            ('    If useOregon Then RequireOrderedOregonUnchanged book, rawOregon\n',
             '    If useOregon Then\n        RequireOrderedOregonUnchanged book, rawOregon\n'
             '        RequireOrderedMarketplaceUnchanged book, rawCoverage\n    End If\n'),
        )
    for before, after in replacements:
        source, count = re.subn('^' + re.escape(before), lambda _: after, source, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f'Unexpected shared runner anchor for {before.strip().splitlines()[0]}.')
    context_check = re.compile(r'^([ ]+)(RequireText AssumptionRecord\(book\), context, "The assumptions changed during the run\. Run market risk again\."\n)',
                               re.MULTILINE)
    source, count = context_check.subn(r'\1RequireSharedCaptureIdentity book, context\n\1\2', source)
    if count != 3:
        raise ValueError('The shared runner must recheck capture, reuse and publication identities.')
    for name in ('UpdateInactiveFunding', 'RecalculateTrialYears', 'RecalculateStateSelection'):
        source, count = re.subn(rf'^Private Sub {name}\([^\n]+\)\n.*?^End Sub\n', '', source,
                                flags=re.MULTILINE | re.DOTALL)
        if count != 1 or name in source:
            raise ValueError(f'The private shared runner must replace the inherited {name} routine.')
    source = re.sub(r'^[ ]*(?:Private (?:Const FUNDING_ROWS_PER_YEAR |mLastFundingYears )|mLastFundingYears = ).*\n',
                    '', source, flags=re.MULTILINE)
    source += '''
Private Sub RequireSharedCaptureIdentity(ByVal book As Workbook, ByVal context As String)
    RequireText ReadWorkbookStatePolicy(book), mSharedState, "The selected state changed during the run."
    RequireFilingRiskContext book, mSharedFiling, mSharedState, context
    If SameStateText(mSharedState, "OR") Then RequireOregonReceipt book
End Sub
'''
    source += '\n' + FRAGMENT.read_text(encoding='ascii') + '\n' + ORDERED_FRAGMENT.read_text(encoding='ascii')
    source += _ordered_entries(marketplace=marketplace)
    if marketplace:
        rows = ', '.join(map(str, MARKETPLACE_PLAN_ROWS))
        source += ('\nPrivate Function MarketplacePlanRows() As Variant\n'
                   f'    MarketplacePlanRows = Array({rows})\nEnd Function\n')
        source += '\n' + FRAGMENT.with_name('RunnerMarketplaceOregon.fragment').read_text(encoding='ascii')
    if kansas:
        source = _include_kansas_receipt(source, prefix)
    audit_vba_declarations(source)
    return source


def _include_kansas_receipt(source: str, prefix: str) -> str:
    """Extend the existing selected-receipt transaction without writing a dormant sheet."""
    edits = (
        ('Private mOregonReceipt As Variant\n', 'Private mOregonReceipt As Variant\n'
         'Private mKansasReceipt As Variant\n'
         f'Private Const KANSAS_CONTEXT_PREFIX As String = "{prefix}"\n', 1),
        ('    Dim rawCoverage As Variant\n',
         '    Dim rawCoverage As Variant, rawKansas As Variant, useKansas As Boolean\n', 1),
        ('    mOregonReceipt = Empty\n', '    mOregonReceipt = Empty\n    mKansasReceipt = Empty\n', 2),
        ('    useOregon = SameStateText(jurisdiction, "OR")\n',
         '    useOregon = SameStateText(jurisdiction, "OR")\n'
         '    useKansas = SameStateText(jurisdiction, "KS")\n'
         '    If useKansas Then\n        rawKansas = ReadOrderedKansasFacts(book)\n'
         '        Set receipt = book.Worksheets("Kansas_Market_Receipt")\n'
         '        Set savedReceipt = LocalRange(receipt, "KansasSavedReceipt")\n'
         '        RequireNoFormulas savedReceipt\n    End If\n', 1),
        ('        BeginOregonReceipt book, savedReceipt, context\n    End If\n',
         '        BeginOregonReceipt book, savedReceipt, context\n    End If\n'
         '    If useKansas Then\n        RequireOrderedKansasRelay book, rawKansas\n'
         '        BeginKansasReceipt book, savedReceipt, context\n    End If\n', 1),
        ('If useOregon Then PrepareProtection receipt,', 'If useOregon Or useKansas Then PrepareProtection receipt,', 1),
        ('    selectorRestored = True\n',
         '    selectorRestored = True\n    If useKansas Then RequireOrderedKansasRelay book, rawKansas\n', 1),
        ('If useOregon Then oldReceipt = savedReceipt.Value2', 'If useOregon Or useKansas Then oldReceipt = savedReceipt.Value2', 1),
        ('    If useOregon Then savedReceipt.Value2 = mOregonReceipt\n',
         '    If useOregon Then savedReceipt.Value2 = mOregonReceipt\n'
         '    If useKansas Then savedReceipt.Value2 = mKansasReceipt\n', 1),
        ('        "The shared batch does not match the Oregon policy receipt."\n',
         '        "The shared batch does not match the Oregon policy receipt."\n'
         '    If useKansas Then RequireKansasBoolean LocalRange(receipt, "KansasReceiptMatches").Value2, _\n'
         '        "The shared batch does not match the Kansas policy receipt."\n', 1),
        ('        If useOregon Then AddNote cleanupText, RestoreOregonReceipt(savedReceipt, oldReceipt)\n',
         '        If useOregon Then AddNote cleanupText, RestoreOregonReceipt(savedReceipt, oldReceipt)\n'
         '        If useKansas Then AddNote cleanupText, RestoreKansasReceipt(savedReceipt, oldReceipt)\n', 1),
        ('        If SameStateText(mSharedState, "OR") Then RequireOregonTrialYears book\n',
         '        If SameStateText(mSharedState, "OR") Then RequireOregonTrialYears book\n'
         '        If SameStateText(mSharedState, "KS") Then RequireKansasTrialYears book\n', 1),
        ('    If SameStateText(book.Worksheets("Inputs").Range("B136").Value2, "OR") Then RequireOregonTrialYears book\n',
         '    If SameStateText(book.Worksheets("Inputs").Range("B136").Value2, "OR") Then RequireOregonTrialYears book\n'
         '    If SameStateText(book.Worksheets("Inputs").Range("B136").Value2, "KS") Then RequireKansasTrialYears book\n', 1),
        ('    If SameStateText(mSharedState, "OR") Then RequireOregonReceipt book\n',
         '    If SameStateText(mSharedState, "OR") Then RequireOregonReceipt book\n'
         '    If SameStateText(mSharedState, "KS") Then RequireKansasReceipt book\n', 1),
    )
    for before, after, count in edits:
        if source.count(before) != count:
            raise ValueError(f'The shared Kansas runner anchor changed at {before.strip().splitlines()[0]}.')
        source = source.replace(before, after)
    fragment = RECEIPT_TRANSACTION.read_text(encoding='ascii')
    fragment = fragment.replace('"OR"', '"KS"').replace('Oregon', 'Kansas').replace('OREGON_', 'KANSAS_')
    ordered = RECEIPT_TRANSACTION.with_name('RunnerOrderedKansas.fragment').read_text(encoding='ascii')
    return source + '\n' + fragment + '\n' + ordered


def _require_cells(workbook: Workbook, sheet: str, expected: dict[str, object]) -> None:
    """Compare a compiled bank in one pass through the workbook archive."""
    pending = expected.copy()
    for row in workbook[sheet].iter_rows():
        for cell in row:
            if not hasattr(cell, 'coordinate') or cell.coordinate not in pending:
                continue
            if cell.value != pending.pop(cell.coordinate):
                raise ValueError(f'{sheet}!{cell.coordinate} does not match the shared workbook contract.')
    if pending:
        raise ValueError(f'{sheet}!{next(iter(pending))} is missing from the shared workbook contract.')


def require_layout(workbook: Workbook, xml: _Element, *, marketplace: bool = False,
                   kansas_invested: bool = False, require_empty_output: bool = True) -> None:
    """Bind the private writer to the exact state layout and freshness rules."""
    from filing_native_candidate import CAPTURE_VALID_FORMULA
    from native_risk import MODEL_SHEETS, NATIVE_SHEETS

    required = {'Inputs', input_order.SHEET, 'State Details', 'Projection', 'Tax_Tables', 'Risk_Data',
                'Risk_Settings', 'Market_Paths', DATED_SCHEDULE, RECEIPT_SHEET, DATA_SHEET,
                *MODEL_SHEETS.values(), *NATIVE_SHEETS}
    if kansas_invested:
        required.add(kansas_market_receipt.SHEET)
    if not required.issubset(workbook.sheetnames):
        raise ValueError('The shared native candidate is missing a required worksheet.')
    results = workbook['Risk_Data']
    schema = (state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA if kansas_invested else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_SCHEMA if marketplace else state_catalog.ORDERED_NATIVE_SCHEMA)
    editor = (state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR if kansas_invested else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_EDITOR if marketplace else state_catalog.ORDERED_NATIVE_EDITOR)
    if results['Z2'].value != schema or results['Z4'].value != ENGINE:
        raise ValueError('Use the matching private shared native workbook and engine.')
    _require_ordered_editor(workbook, version=editor, shared=True, marketplace=marketplace)
    if marketplace:
        _validate_marketplace_policy(workbook)
    OrderedInputs(workbook['Inputs'], workbook[input_order.SHEET])
    table = dict(state_catalog.ORDERED_FIVE_STATE_NATIVE_MARKERS if kansas_invested else state_catalog.OREGON_MARKERS)
    workbook_schema = state_catalog.KANSAS_WORKBOOK_SCHEMA if kansas_invested else state_catalog.OREGON_WORKBOOK_SCHEMA
    table.update({WORKBOOK_STATE_POLICY_SCHEMA_CELL: workbook_schema,
                  POLICY_VERSION_CELL: POLICY_VERSION})
    _require_cells(workbook, 'Tax_Tables', table)
    _require_receipt_names(xml, str(workbook.sheetnames.index(RECEIPT_SHEET)), ordered=True)
    authored = ModuleType('shared_layout')
    authored.MODULES = []
    authored.cells = defaultdict(dict)
    authored.native_names = {}

    def put(sheet: str, address: str, value: object, _style: str | None = None) -> None:
        """Collect the same deterministic policy values and expressions as the author."""
        authored.cells[sheet][address] = value

    authored.put = put
    years = author_schedule(authored, full_horizon=True, with_marketplace=marketplace, ordered=True, payroll_editor=editor)
    _bind_receipt(authored, years, 4 + ANNUAL_CAPACITY,
                  extra_header_refs=ordered_receipt_refs(marketplace=marketplace), state_scoped=True)
    for sheet in (DATED_SCHEDULE, RECEIPT_SHEET):
        _require_cells(workbook, sheet, authored.cells[sheet])
    _require_cells(workbook, 'Inputs', {'B147': authored.cells['Inputs']['B147']})
    if kansas_invested:
        from kansas_invested_settlement import configure as configure_settlement
        from shared_kansas_invested_runner import verify_receipt_layout

        rows = (*state_catalog.KANSAS_CANONICAL_ROWS, state_catalog.KANSAS_BASIS_ROW)
        _require_cells(workbook, 'Inputs', {f'B{row}': shared_fact_relay(row) for row in rows})
        configure_settlement(authored, 4 + ANNUAL_CAPACITY)
        _require_cells(workbook, 'Trial_Projection', authored.cells['Trial_Projection'])
        verify_receipt_layout(workbook, xml, require_empty_output=require_empty_output)
    tax = {f'{get_column_letter(column)}{row}': value
           for row, values in enumerate(workbook['Tax_Tables'].iter_rows(
               max_row=TAX_TABLE_LAST_ROW, max_col=8, values_only=True), 1)
           for column, value in enumerate(values, 1)}
    gate = state_catalog.ORDERED_FIVE_STATE_NATIVE_BATCH_GATE if kansas_invested else state_catalog.ORDERED_NATIVE_BATCH_GATE
    market: dict[str, object] = {'AL3': gate}
    write_context(lambda address, value, _: market.update({address: value}), tax.get, with_state_policy=True,
                  with_state_filing_runtime=True, with_state_catalog=True, shared_catalog=True, marketplace=marketplace,
                  kansas=kansas_invested, kansas_invested=kansas_invested)
    _require_cells(workbook, 'Market_Paths', market)
    status: dict[str, object] = {'AB3': VALID_CAPTURE_COUNT_FORMULA}
    _status(lambda address, value, _: status.update({
        address: receipt_freshness(value, shared=True) if address == 'Z1' else value,
    }))
    capture = receipt_inspection(CAPTURE_VALID_FORMULA, shared=True)
    if kansas_invested:
        status['Z1'] = kansas_market_receipt.shared_freshness(status['Z1'])
        capture = kansas_market_receipt.shared_capture(shared_cash_capture(capture, 4 + ANNUAL_CAPACITY))
    _require_cells(workbook, 'Risk_Data', status)
    _require_cells(workbook, 'Risk_Trials', {
        'B7': f'={CONTEXT}', 'C7': capture, f'{SIGNATURE}7': f'={CONTEXT}',
    })
    _require_cells(workbook, DATA_SHEET, {
        'B7': f'={CONTEXT}', 'C7': '=Risk_Trials!$C$7', f'{PATH_SIGNATURE}7': f'={CONTEXT}',
    })
