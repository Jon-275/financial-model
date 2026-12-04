"""Build the four-state writer foundation for the separate six-state installer."""

from pathlib import Path
import re

import native_return_precision as precision
from shared_cash_native_source import (
    CONTEXT_PREFIX, MOUNTED_EDITOR, MO_WITHHELD, OR_WITHHELD, SCHEMA, SOURCE_EDITOR, batch_gate,
)
from shared_kansas_invested_runner import runner_source as v11_source
from state_catalog import (
    ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT, ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR,
    ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA,
)
from vba_declarations import audit_vba_declarations


INSTALL_MARKER = 'retirement-risk-private-six-state-writer-v1'
_FRAGMENT = Path(__file__).with_name('vba') / 'RunnerSharedCashPrivate.fragment'


def _ordered(body: str, description: str, *events: str) -> None:
    """Check the order of reviewed VBA operations using exact source anchors."""
    cursor = 0
    for event in events:
        where = body.find(event,cursor)
        if where < 0:
            raise ValueError(f'The private writer {description} changed at {event.strip()!r}.')
        cursor = where + len(event)


def audit_transaction_order(source: str) -> None:
    """Prove the full-calc, verification, publish and rollback order used by this writer."""
    public = source.split('Public Sub RunMarketRisk()\n',1)[-1].split('End Sub',1)[0]
    guard = source.split('Private Function ReadPrivateRoute(',1)[-1].split('End Function',1)[0]
    _ordered(public,'public preflight','mPrivateRoute = ReadPrivateRoute(ThisWorkbook)','RunPrivateQualifiedMarketRisk')
    _ordered(guard,'state refusal','RequireStateLiteral results.Range("Z12")','code = OrderedEntry(',
             f'If SameStateText(code, "MO") Then RaiseRunError "{MO_WITHHELD}"',
             f'If SameStateText(code, "OR") Then RaiseRunError "{OR_WITHHELD}"',
             'profile = OrderedEntry(','RequireText inputs.Range("B136").Value2',
             'RequireText inputs.Range("B137").Value2','ReadPrivateRoute =')
    inherited = source.split('Private Sub RunPrivateQualifiedMarketRisk()\n',1)[-1].split('End Sub',1)[0]
    _ordered(inherited,'publication','SaveExcelState settings','runBegan = True',
             'RequireSharedCaptureIdentity book, context','oldBatch = trialResults.Value2',
             'oldKansasTaxPaths = savedKansasTaxPaths.Value2','publishing = True',
             'trialResults.Value2 = batch','savedReceipt.Value2 = mKansasReceipt',
             'savedKansasTaxPaths.Value2 = kansasTaxPaths','results.Range("Z6:Z11").Value2 = metadata',
             'FinishTrialCalculation','RequirePrivateRoute book','RequireText results.Range("Z1").Value2, "current"',
             'completed = True','If publishing Then','RestoreResults(','RestoreKansasReceipt(','RestoreKansasTaxPaths(')
    capture = source.split('Private Function CaptureTrial(',1)[-1].split('End Function',1)[0]
    _ordered(capture,'capture','selector.Value2 = code','FinishTrialCalculation','RequireKansasTrialYears book',
             'source.Calculate','RequireSharedCaptureIdentity book, context','values = source.Value2',
             'CaptureBalancesAgree(','ValidateCaptureRecord values')
    refresh = source.split('Private Sub FinishTrialCalculation()',1)[-1].split('End Sub',1)[0]
    _ordered(refresh,'refresh','Application.CalculateFull','Application.CalculationState = xlCalculating')
    validation = source.split('Private Sub RequireSharedCaptureIdentity(',1)[-1].split('End Sub',1)[0]
    _ordered(validation,'identity checkpoint','RequirePrivateRoute book','ReadWorkbookStatePolicy(book)',
             'RequireFilingRiskContext book','RequireKansasReviewedFacts book','RequireKansasReceipt book')


def batch_gate_source(formula: str) -> str:
    """Emit the exact Excel formula with bounded VBA continuation lines."""
    normalized = formula.replace('_xlfn.ISFORMULA(','ISFORMULA(')
    pieces = (normalized[start:start+140].replace('"','""') for start in range(0,len(normalized),140))
    folded = ' & _\n'.join(f'    "{piece}"' for piece in pieces)
    return 'Private Const STATE_FILING_BATCH_GATE As String = _\n' + folded


def runner_source(source: str, *, stable_parameters: bool = False) -> str:
    """Build the internal writer with Oregon and Missouri closed at public entry."""
    source = v11_source(source)
    old_gate = re.search(r'^Private Const STATE_FILING_BATCH_GATE As String = .+$',source,re.MULTILINE)
    if not old_gate:
        raise ValueError('The reviewed private batch validation anchor changed.')
    folded_gate = batch_gate_source(batch_gate(stable_parameters=stable_parameters))
    changes = (
        (old_gate.group(),folded_gate),
        ('Option Explicit\n','Option Explicit\n\nPrivate mPrivateRoute As String\n'),
        ('Public Sub RunMarketRisk()\n','Private Sub RunPrivateQualifiedMarketRisk()\n'),
        ('Private Sub RequireSharedCaptureIdentity(ByVal book As Workbook, ByVal context As String)\n',
         'Private Sub RequireSharedCaptureIdentity(ByVal book As Workbook, ByVal context As String)\n'
         '    RequirePrivateRoute book\n'),
        ('    RequireText market.Range("AL3").Formula, STATE_FILING_BATCH_GATE, _\n',
         '    RequireText Replace(market.Range("AL3").Formula, "_xlfn.ISFORMULA(", "ISFORMULA("), STATE_FILING_BATCH_GATE, _\n'),
        # Prepare the inherited policy reader for composition. The public
        # entry guard still withholds both states until the installer adds their receipts.
        ('        And Not SameStateText(jurisdiction, "OR") _\n',''),
        ('    results.Range("Z6:Z11").Value2 = metadata\n    FinishTrialCalculation\n',
         '    results.Range("Z6:Z11").Value2 = metadata\n    FinishTrialCalculation\n    RequirePrivateRoute book\n'),
    )
    for before,after in changes:
        if source.count(before) != 1:
            raise ValueError(f'The reviewed private writer anchor changed at {before.strip()!r}.')
        source = source.replace(before,after)
    source = source.replace(ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA,SCHEMA)
    prefix = precision.CONTEXT_PREFIX if stable_parameters else CONTEXT_PREFIX
    source = source.replace(ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT,prefix)
    source = source.replace(ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR,SOURCE_EDITOR)
    fragment = _FRAGMENT.read_text(encoding='ascii')
    marker = precision.WRITER_MARKER if stable_parameters else INSTALL_MARKER
    for key,value in (('INSTALL_MARKER',marker),('MOUNTED_EDITOR',MOUNTED_EDITOR),
                      ('MO_WITHHELD',MO_WITHHELD),('OR_WITHHELD',OR_WITHHELD)):
        fragment = fragment.replace(key,value)
    if stable_parameters:
        selection = '    selected = WholeNumber(OrderedEntry(inputs, inputs.Range("B4")).Value2, 1, 3, _\n'
        check = (f'    RequireStateLiteral book.Worksheets("Market_Paths").Range("{precision.MARKER_CELL}"), '
                 f'"{precision.MARKER}", "Use the reviewed return parameters."\n')
        if fragment.count(selection) != 1:
            raise ValueError('The private stable return check lost its preflight location.')
        fragment = fragment.replace(selection,check+selection)
    source += '\n' + fragment
    audit_vba_declarations(source)
    audit_transaction_order(source)
    return source
