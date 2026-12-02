"""Assemble the reviewed receipt transaction for a state-specific native runner."""

from pathlib import Path
import re

from state_policy_runner import BEGIN, PROTECT_OUTPUTS, RESET_SELECTOR
from vba_declarations import audit_vba_declarations


FRAGMENT = Path(__file__).with_name('vba') / 'RunnerMarketReceipt.fragment'


def state_market_runner_source(source: str, *, state: str, code: str, schema: str, context_prefix: str) -> str:
    """Add state receipt admission and publication to the audited runner."""
    source = source.replace('\r\n', '\n').rstrip() + '\n'
    context = '    context = AssumptionRecord(book)\n'
    publish = '    results.Range("Z6:Z11").Value2 = metadata\n'
    restore = ('        note = RestoreResults(trialResults, oldBatch, trialIDs, oldIDs, pathResults, oldPaths, '
               'pathIDs, oldPathIDs, results, oldMetadata)\n'
               '        AddNote cleanupText, note\n')
    checks = '    RequireText AssumptionRecord(book), context, "The assumptions changed during the run. Run market risk again."'
    changes = (
        ('"retirement-risk-native-v1"', f'"{schema}"'),
        ('Option Explicit\n', f'Option Explicit\n\nPrivate Const OREGON_CONTEXT_PREFIX As String = "{context_prefix}"\n'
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
    def specialize(text: str) -> str:
        """Replace the jurisdiction labels in generated additions only."""
        return text.replace('OREGON_CONTEXT_PREFIX', f'{state.upper()}_CONTEXT_PREFIX').replace('Oregon', state)

    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Unexpected {state} runner anchor for {before.strip().splitlines()[0]!r}.')
        source = source.replace(before, specialize(after), 1)
    assumption_line = re.compile(r'^([ ]+)' + re.escape(checks.lstrip()) + r'$', re.MULTILINE)
    source, count = assumption_line.subn(specialize(r'\1RequireOregonReceipt book\n\g<0>'), source)
    if count != 3:
        raise ValueError(f'Expected the {state} publication, reuse and capture assumption checks.')
    # State formula banks have separate dependencies. Keep retries on full calculation.
    old_order = re.compile(r'^Private Sub RecalculateTrialYears\([^\n]+\)\n.*?^End Sub$', re.MULTILINE | re.DOTALL)
    source, count = old_order.subn(
        'Private Sub RecalculateTrialYears(ByVal book As Workbook, Optional ByVal restoringInspection As Boolean = False)\n'
        '    FinishTrialCalculation\n'
        f'    If Not restoringInspection Then Require{state}TrialYears book\n'
        'End Sub',
        source,
    )
    if count != 1:
        raise ValueError(f'Expected one ordered trial routine for the {state} full calculation path.')
    fragment = FRAGMENT.read_text(encoding='ascii').replace('"OR"', f'"{code}"')
    result = source + '\n' + specialize(fragment)
    audit_vba_declarations(result)
    return result
