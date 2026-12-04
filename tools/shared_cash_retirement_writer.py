"""Install the six-state retirement routes into the existing market transaction."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import re
from zipfile import ZipFile

from lxml.etree import _Element, fromstring
from openpyxl import Workbook
from openpyxl.utils.cell import absolute_coordinate, get_column_letter

import native_return_precision as precision
import missouri_shared_capture
import oregon_combined_native as oregon
import shared_cash_private_report as report
from missouri_mount_parts import _cells, _literal
from missouri_retirement_receipt import AUX_COLUMNS, BODY_COLUMNS, CAPTURE_FIRST_COL, CAPTURE_FIRST_ROW
from oregon_market_runner import receipt_freshness
from package_model import pack, paths, read, shared_strings, x
from release_workbook import RETIREMENT_INSTALL_MARKER as INSTALL_MARKER
from release_workbook import RETIREMENT_RECOVERY_MARKER as RECEIPT_RECOVERY_MARKER
from shared_cash_native_source import (
    EDITABLE_MISSOURI_GUARD, EDITABLE_MISSOURI_POLICY, EDITABLE_MISSOURI_POLICY_VERSION,
    MOUNTED_EDITOR, MO_WITHHELD, OR_WITHHELD, RETIREMENT_EDITOR, RETIREMENT_SCHEMA,
    SCHEMA, SOURCE_EDITOR, _result_formulas, batch_gate, require_empty_saved_targets,
    require_editable_missouri_policy, require_retirement_source_bytes, retirement_capture_formula,
)
from shared_cash_private_writer import batch_gate_source, runner_source as private_runner
from shared_catalog_runner import _require_cells
from vba_declarations import audit_vba_declarations


REPORT_MARKER = 'retirement-risk-six-state-retirement-report-v1'
EDITABLE_MISSOURI_MARKER = 'retirement-risk-six-state-editable-missouri-v1'
MO_RECEIPT = 'Missouri Retirement Receipt'
MO_SCHEMA = 'private-mo-live-retirement-trial-v1'
MO_STATE = 'EXACT(Inputs!$B$136,"MO")'
MO_READY = f"'{MO_RECEIPT}'!$B$4"
MO_SELECTED = f"'{MO_RECEIPT}'!$B$6"


def _edit(source: str, previous: str, replacement: str) -> str:
    """Require each transaction or gate edit to have one reviewed anchor."""
    if source.count(previous) != 1:
        raise ValueError(f'The six-state retirement writer anchor changed at {previous[:100]!r}.')
    return source.replace(previous, replacement)


def _writer_marker(receipt_recovery: bool, *, editable_missouri: bool = False) -> str:
    """Identify the exact known installed retirement writer."""
    if editable_missouri:
        if receipt_recovery:
            raise ValueError('The prepared receipt recovery cannot run editable Missouri.')
        return EDITABLE_MISSOURI_MARKER
    return RECEIPT_RECOVERY_MARKER if receipt_recovery else INSTALL_MARKER


def installed_writer_marker(archive: ZipFile) -> str:
    """Select the installed writer only from its exact literal identity."""
    cell = _cells(read(archive, paths(archive)['Risk_Data'])).get('Z12')
    if cell is None or cell.find(x('f')) is not None or cell.get('t') not in ('s', 'inlineStr'):
        raise ValueError('Use a literal six-state retirement writer identity.')
    marker = _literal(cell, shared_strings(archive))
    if marker not in (INSTALL_MARKER, RECEIPT_RECOVERY_MARKER, EDITABLE_MISSOURI_MARKER):
        raise ValueError('Use a known six-state retirement writer identity.')
    return marker


def _gate(source_sha256: str, *, receipt_recovery: bool = False, editable_missouri: bool = False) -> str:

    """Bind the installed package and admit a state without selecting a trial."""
    gate = batch_gate(stable_parameters=True).replace(SCHEMA, RETIREMENT_SCHEMA)
    gate = gate.replace(SOURCE_EDITOR, RETIREMENT_EDITOR).replace(MOUNTED_EDITOR, RETIREMENT_EDITOR)
    missouri = (
        f'IF({EDITABLE_MISSOURI_GUARD},IF(AL6="OK",AL4,AL6),"Review the Missouri plan and tax inputs.")'
        if editable_missouri else
        f'IF(AND(_xlfn.ISFORMULA({MO_READY}),ISLOGICAL({MO_READY}),{MO_READY}),"OK","{MO_WITHHELD}")'
    )
    gate = _edit(gate, f'IF({MO_STATE},"{MO_WITHHELD}",', f'IF({MO_STATE},{missouri},')
    gate = _edit(gate, f'IF(EXACT(Inputs!$B$136,"OR"),"{OR_WITHHELD}",',
                 f'IF(EXACT(Inputs!$B$136,"OR"),IF({oregon.BATCH_GUARD},"OK","{OR_WITHHELD}"),')
    identities = ','.join(
        f'AND(NOT(_xlfn.ISFORMULA(Risk_Data!{absolute_coordinate(cell)})),'
        f'EXACT(Risk_Data!{absolute_coordinate(cell)},"{value}"))'
        for cell, value in _identity(source_sha256, receipt_recovery=receipt_recovery,
                                     editable_missouri=editable_missouri).items()
    )
    return f'=IFERROR(IF(AND({identities}),{gate[1:]},"Use the matching six-state retirement workbook."),"Review the selected plan.")'


def _identity(source_sha256: str, *, receipt_recovery: bool = False,
              editable_missouri: bool = False) -> dict[str, str]:
    """Return the literal writer, source, and report identities."""
    if not re.fullmatch('[a-f0-9]{64}', source_sha256):
        raise ValueError('Use the exact assembled workbook SHA-256.')
    return {'Z12': _writer_marker(receipt_recovery, editable_missouri=editable_missouri),
            'Z13': source_sha256, 'Z15': REPORT_MARKER}


def _report(*, receipt_recovery: bool = False, editable_missouri: bool = False) -> dict[str, str]:
    """Bind the established native report to this exact writer mode."""
    fields = report.data_formulas(stable_parameters=True)
    marker = _writer_marker(receipt_recovery, editable_missouri=editable_missouri)
    replacements = ((SCHEMA, RETIREMENT_SCHEMA), (precision.WRITER_MARKER, marker),
                    (report.STABLE_MARKER, REPORT_MARKER), (MOUNTED_EDITOR, RETIREMENT_EDITOR))
    for before, after in replacements:
        fields = {cell: value.replace(before, after) for cell, value in fields.items()}
    return fields


def _trial_gate(original: str, *, editable_missouri: bool = False) -> str:
    """Expose only selected retirement rows certified by their own state."""
    missouri = (f'IF({EDITABLE_MISSOURI_GUARD},{original[1:]},0)' if editable_missouri else
                f'IFERROR(--AND(_xlfn.ISFORMULA({MO_SELECTED}),ISLOGICAL({MO_SELECTED}),{MO_SELECTED}),0)')
    return f'=IF({MO_STATE},{missouri},{oregon.capture_formula(original)[1:]})'


def _freshness() -> tuple[str, str]:
    """Keep the standard state checks and add Oregon's saved policy receipt."""
    cells: dict[str, str] = {}

    def put(address: str, formula: str, _style: str) -> None:
        """Collect the same report guards that the compiler authors."""
        cells[address] = formula

    _result_formulas(put)
    return cells['Z1'], receipt_freshness(cells['Z1'], shared=True)


def _require_prepared_layout(workbook: Workbook) -> None:
    """Require the legacy prepared route's authored annual receipt."""
    if MO_RECEIPT not in workbook.sheetnames:
        raise ValueError('The assembled workbook is missing the Missouri retirement receipt.')
    _require_cells(workbook, MO_RECEIPT, {'B2': MO_SCHEMA, **{
        f'{get_column_letter(column)}8': label
        for column, label in enumerate((*BODY_COLUMNS, *AUX_COLUMNS), CAPTURE_FIRST_COL)
    }})
    for address in ('B3', 'B4', 'B5', 'B6'):
        if workbook[MO_RECEIPT][address].data_type != 'f':
            raise ValueError(f'The Missouri retirement receipt needs its reviewed formula at {address}.')
    row = next(workbook[MO_RECEIPT].iter_rows(min_row=9, max_row=9, min_col=CAPTURE_FIRST_COL,
                                             max_col=CAPTURE_FIRST_COL + len(BODY_COLUMNS) + len(AUX_COLUMNS) - 1))
    if any(cell.data_type != 'f' for cell in row):
        raise ValueError('The assembled Missouri receipt is missing a typed annual cash formula.')


def _require_layout(workbook: Workbook, xml: _Element, archive: ZipFile, *, editable_missouri: bool) -> None:
    """Require the protected source, selected policy and blank publication ranges."""
    if editable_missouri:
        require_editable_missouri_policy(workbook, archive, xml)
    else:
        _require_prepared_layout(workbook)
    for sheet, cells in {
        'Inputs': {'J1': RETIREMENT_EDITOR},
        'Plan Inputs': {'J1': RETIREMENT_EDITOR},
        'State Details': {'H1': RETIREMENT_EDITOR},
        'Risk_Data': {'Z2': RETIREMENT_SCHEMA},
        'Market_Paths': precision.authored_cells(),
    }.items():
        _require_cells(workbook, sheet, cells)
    oregon.verify_contract(workbook, xml)
    require_empty_saved_targets(archive)


@dataclass(frozen=True, slots=True)
class Installation:
    """Bind the authoring bytes to the small, deterministic installation delta."""

    source_sha256: str
    source: bytes
    receipt_recovery: bool = False
    editable_missouri: bool = False


def prepare_installation(source: bytes, approved: str, *, receipt_recovery: bool = False,
                         editable_missouri: bool = False) -> Installation:
    """Audit the exact macro-free retirement workbook before adding the runner."""
    _identity(approved, receipt_recovery=receipt_recovery, editable_missouri=editable_missouri)
    if sha256(source).hexdigest() != approved:
        raise ValueError('The retirement workbook changed after it was approved.')
    require_retirement_source_bytes(source, mounted=not editable_missouri, editable_missouri=editable_missouri)
    return Installation(approved, source, receipt_recovery, editable_missouri)


def installed_parts(installation: Installation) -> dict[str, bytes]:
    """Build the report and receipt overlay from the same approved source bytes."""
    with ZipFile(BytesIO(installation.source)) as archive:
        catalog = paths(archive)
        options = {'receipt_recovery': installation.receipt_recovery, 'editable_missouri': installation.editable_missouri}
        authored = {} if installation.editable_missouri else missouri_shared_capture.compile_parts(archive)
        authored.update(report.installed_parts(archive))
        updates = {
            'Market_Paths': {'AL3': _gate(installation.source_sha256, **options)},
            'Risk_Data': {**_identity(installation.source_sha256, **options), **_report(**options), 'Z1': _freshness()[1]},
            'Risk_Trials': {'C7': _trial_gate(retirement_capture_formula(), editable_missouri=installation.editable_missouri)},
        }
        for sheet, values in updates.items():
            part = catalog[sheet]
            xml = fromstring(authored[part]) if part in authored else read(archive, part)
            for address, value in values.items():
                report.write_cell(xml, address, value)
            authored[part] = pack(xml)
    return authored


def verify_layout(workbook: Workbook, xml: _Element, archive: ZipFile, approved: str) -> None:
    """Require the installed route, report and lineage before inspecting VBA."""
    marker = installed_writer_marker(archive)
    editable = marker == EDITABLE_MISSOURI_MARKER
    options = {'receipt_recovery': marker == RECEIPT_RECOVERY_MARKER, 'editable_missouri': editable}
    _require_layout(workbook, xml, archive, editable_missouri=editable)
    _require_cells(workbook, 'Risk_Data', {**_identity(approved, **options), **_report(**options), 'Z1': _freshness()[1]})
    _require_cells(workbook, 'Market_Paths', {'AL3': _gate(approved, **options)})
    _require_cells(workbook, 'Risk_Trials', {'C7': _trial_gate(retirement_capture_formula(), editable_missouri=editable)})
    if not editable:
        missouri_shared_capture.verify_parts(archive)
    report.verify_layout(archive)


def runner_source(source: str, approved: str, *, receipt_recovery: bool = False,
                  editable_missouri: bool = False) -> str:
    """Reuse the atomic common writer and guard the two new state paths."""
    marker = _writer_marker(receipt_recovery, editable_missouri=editable_missouri)
    writer = private_runner(source, stable_parameters=True)
    writer = _edit(writer, batch_gate_source(batch_gate(stable_parameters=True)),
                   batch_gate_source(_gate(approved, receipt_recovery=receipt_recovery,
                                          editable_missouri=editable_missouri)))
    writer = writer.replace(SCHEMA, RETIREMENT_SCHEMA).replace(SOURCE_EDITOR, RETIREMENT_EDITOR)
    writer = writer.replace(MOUNTED_EDITOR, RETIREMENT_EDITOR)
    writer = writer.replace('Choose CA, FL, TX, OR or KS as a literal state', 'Choose CA, FL, TX, KS, OR or MO as a literal state')
    common_changes = (
        (f'    RequireStateLiteral results.Range("Z12"), "{precision.WRITER_MARKER}", "Use the matching private six-state writer."',
         f'    RequireStateLiteral results.Range("Z12"), "{marker}", "Use the matching six-state retirement writer."\n'
         f'    RequireStateLiteral results.Range("Z13"), "{approved}", "The approved retirement source has changed."'),
        (f'    If SameStateText(code, "MO") Then RaiseRunError "{MO_WITHHELD}"\n', ''),
        (f'    If SameStateText(code, "OR") Then RaiseRunError "{OR_WITHHELD}"\n', ''),
        ('SameStateText(code, "TX") Or SameStateText(code, "KS")) Then _',
         'SameStateText(code, "TX") Or SameStateText(code, "KS") Or _\n'
         '            SameStateText(code, "OR") Or SameStateText(code, "MO")) Then _'),
        ('        And Not SameStateText(jurisdiction, "KS") Then _',
         '        And Not SameStateText(jurisdiction, "OR") And Not SameStateText(jurisdiction, "MO") _\n'
         '        And Not SameStateText(jurisdiction, "KS") Then _'),
    )
    for previous, replacement in common_changes:
        writer = _edit(writer, previous, replacement)
    if editable_missouri:
        return _editable_missouri_runner(writer)
    changes = (
        ('    ReadPrivateRoute = CStr(selected) & "|" & CStr(code) & "|" & CStr(profile)',
         '    If SameStateText(code, "MO") Then RequireMissouriRetirement book, 0\n'
         '    ReadPrivateRoute = CStr(selected) & "|" & CStr(code) & "|" & CStr(profile)'),
        ('    Dim values As Variant, attempt As Long, detail As String\n',
         '    Dim values As Variant, attempt As Long, detail As String, rebuiltMissouri As Boolean\n'),
        ('        selector.Value2 = code\n        FinishTrialCalculation\n',
         '        selector.Value2 = code\n'
         '        If attempt = 2 And SameStateText(mSharedState, "MO") And Not rebuiltMissouri Then\n'
         '            RebuildMissouriTrial book, rebuiltMissouri\n'
         '        Else\n            FinishTrialCalculation\n        End If\n'),
        ('        source.Calculate\n        CheckCancelled\n',
         '        source.Calculate\n'
         '        If attempt = 2 And primary And SameStateText(mSharedState, "MO") Then\n'
         '            RefreshMissouriUnpaidCapture book, code\n'
         '        End If\n        CheckCancelled\n'),
        ('    If Not AnnualClosingsAgree(book, years, detail) Then Exit Function\n',
         '    If Not AnnualClosingsAgree(book, years, detail) Then Exit Function\n'
         '    If primary And SameStateText(mSharedState, "MO") Then\n'
         '        If Not MissouriUnpaidCaptureAgrees(book, values, years, detail) Then Exit Function\n'
         '    End If\n'),
        ('        If SameStateText(mSharedState, "KS") Then RequireKansasTrialYears book',
         '        If SameStateText(mSharedState, "MO") Then RequireMissouriRetirement book, code, rebuiltMissouri\n'
         '        If SameStateText(mSharedState, "KS") Then RequireKansasTrialYears book'),
        ('Private Sub FinishTrialCalculation()\n    Dim started As Double, elapsed As Double\n'
         '    started = Timer\n    Application.CalculateFull\n',
         'Private Sub FinishTrialCalculation(Optional ByVal rebuild As Boolean = False)\n'
         '    Dim started As Double, elapsed As Double\n    started = Timer\n'
         '    If rebuild Then\n        Application.CalculateFullRebuild\n'
         '    Else\n        Application.CalculateFull\n    End If\n'),
        ('    Dim expected As Long, currentDay As Double\n',
         '    Dim expected As Long, currentDay As Double\n'
         '    If SameStateText(mSharedState, "MO") Then Exit Function\n'),
    )
    for previous, replacement in changes:
        writer = _edit(writer, previous, replacement)
    writer = oregon.adapt_runner(writer)
    price = BODY_COLUMNS.index('Price index')
    tax = BODY_COLUMNS.index('Closing tax due')
    bills = BODY_COLUMNS.index('Closing bills due')
    debt_start = f'{get_column_letter(CAPTURE_FIRST_COL + price)}{CAPTURE_FIRST_ROW}'
    writer += f'''
Private Sub RequireMissouriRetirement(ByVal book As Workbook, ByVal code As Long, _
                                      Optional ByRef rebuilt As Boolean = False)
    Dim receipt As Worksheet, selected As Long
    Set receipt = book.Worksheets("{MO_RECEIPT}")
    RequireStateLiteral receipt.Range("B2"), "{MO_SCHEMA}", "Use the matching Missouri retirement receipt."
    If Not receipt.Range("B4").HasFormula Then RaiseRunError "Restore the Missouri batch qualification."
    RequireOregonBoolean receipt.Range("B4").Value2, "Review the dated Missouri retirement inputs."
    If code = 0 Then Exit Sub

    selected = ReadMissouriTrial(book, receipt, code)
    If selected = code Then Exit Sub
    If rebuilt Then RaiseRunError "The Missouri trial selector changed again after recalculation."

    RebuildMissouriTrial book, rebuilt
    selected = ReadMissouriTrial(book, receipt, code)
    If selected <> code Then RaiseRunError "Recalculate the current Missouri trial before saving."
End Sub

Private Sub RebuildMissouriTrial(ByVal book As Workbook, ByRef rebuilt As Boolean)
    RequirePrivateRoute book
    CheckCancelled
    rebuilt = True
    FinishTrialCalculation True
    CheckCancelled
    RequirePrivateRoute book
End Sub

Private Sub RefreshMissouriUnpaidCapture(ByVal book As Workbook, ByVal code As Long)
    Dim receipt As Worksheet, projection As Worksheet, years As Long, period As Long
    Dim valuation As Range, closing As Range, nominal As Range, displayed As Range, aggregate As Range
    Dim annual As Variant, prices As Variant, obligations As Variant
    Dim price As Variant, tax As Variant, bills As Variant
    Const staleTrial As String = "Recalculate the current Missouri trial before refreshing unpaid balances."

    Set receipt = book.Worksheets("{MO_RECEIPT}")
    If ReadMissouriTrial(book, receipt, code) <> code Then RaiseRunError staleTrial
    years = WholeNumber(book.Worksheets("Trial_Inputs").Range("B70").Value2, 2, ANNUAL_CAPACITY, _
                        "The Missouri trial horizon is invalid.")
    If Not SameCaptureValue(receipt.Range("B5").Value2, CDbl(years)) Then _
        RaiseRunError "The Missouri annual debt rows do not match the verified trial horizon."

    Set projection = book.Worksheets("Trial_Projection")
    Set valuation = projection.Range("G5").Resize(years, 1)
    Set closing = book.Worksheets("Trial_Cash_Flow").Range("O6").Resize(years - 1, 3)
    Set nominal = projection.Range("BR5").Resize(years, 1)
    Set displayed = projection.Range("CJ5").Resize(ANNUAL_CAPACITY, 1)
    Set aggregate = book.Worksheets("Risk_Trials").Range("F7")
    RequireMissouriDebtFormulas valuation
    RequireMissouriDebtFormulas closing
    RequireMissouriDebtFormulas nominal
    RequireMissouriDebtFormulas displayed
    RequireMissouriDebtFormulas aggregate

    annual = receipt.Range("{debt_start}").Resize(years - 1, {bills - price + 1}).Value2
    prices = valuation.Value2
    obligations = closing.Value2
    For period = 1 To years - 1
        price = annual(period, 1)
        tax = annual(period, {tax - price + 1})
        bills = annual(period, {bills - price + 1})
        If Not IsNumericInput(price) Or Not IsNumericInput(tax) Or Not IsNumericInput(bills) _
           Or Not SameCaptureValue(price, prices(period + 1, 1)) _
           Or Not SameCaptureValue(tax, obligations(period, 1)) _
           Or Not SameCaptureValue(bills, obligations(period, 3)) Then _
            RaiseRunError "The Missouri unpaid balance operands differ from the current cash receipt."
    Next period

    CheckCancelled
    nominal.Calculate
    displayed.Calculate
    aggregate.Calculate
    CheckCancelled
    If ReadMissouriTrial(book, receipt, code) <> code Then RaiseRunError staleTrial
End Sub

Private Sub RequireMissouriDebtFormulas(ByVal area As Range)
    If Not area.Parent.ProtectContents Or Not SameCaptureValue(area.Locked, True) _
       Or Not SameCaptureValue(area.HasFormula, True) Then _
        RaiseRunError "Restore the protected Missouri unpaid balance calculations."
End Sub

Private Function MissouriUnpaidCaptureAgrees(ByVal book As Workbook, ByRef values As Variant, _
                                             ByVal years As Long, ByRef detail As String) As Boolean
    Dim receipt As Worksheet, annual As Variant, displayed As Variant
    Dim mathFunctions As WorksheetFunction
    Dim price As Variant, tax As Variant, bills As Variant, period As Long
    Dim nominalDebt As Double, realDebt As Double, largestDebt As Double

    Set receipt = book.Worksheets("{MO_RECEIPT}")
    detail = "The Missouri annual debt rows do not match the verified trial horizon."
    If Not SameCaptureValue(receipt.Range("B5").Value2, CDbl(years)) Then Exit Function
    annual = receipt.Range("{debt_start}").Resize(years - 1, {bills - price + 1}).Value2
    displayed = book.Worksheets("Trial_Projection").Range("CJ5").Resize(years, 1).Value2
    detail = "Recalculate the Missouri opening unpaid balance."
    If Not SameCaptureValue(displayed(1, 1), 0#) Then Exit Function

    Set mathFunctions = Application.WorksheetFunction
    For period = 2 To years
        price = annual(period - 1, 1)
        tax = annual(period - 1, {tax - price + 1})
        bills = annual(period - 1, {bills - price + 1})
        If Not IsNumericInput(price) Or Not IsNumericInput(tax) Or Not IsNumericInput(bills) Then Exit For
        If CDbl(price) <= 0 Or CDbl(tax) < 0 Or CDbl(bills) < 0 Then Exit For
        nominalDebt = mathFunctions.Sum(CDbl(tax), CDbl(bills))
        realDebt = nominalDebt / CDbl(price)
        If Not SameCaptureValue(displayed(period, 1), realDebt) Then Exit For
        If realDebt > largestDebt Then largestDebt = realDebt
    Next period
    If period <= years Then
        detail = AtTrialAge(book, period, "The unpaid balance compared with the Missouri cash receipt")
        Exit Function
    End If
    detail = "The largest unpaid balance differs from the Missouri cash receipts."
    If Not SameCaptureValue(values(1, MAX_UNPAID_FIELD), largestDebt) Then Exit Function
    detail = ""
    MissouriUnpaidCaptureAgrees = True
End Function

Private Function ReadMissouriTrial(ByVal book As Workbook, ByVal receipt As Worksheet, ByVal code As Long) As Long
    Dim physical As Range, market As Range, first As Range, last As Range
    Dim selected As Long, periods As Long, firstCode As Long, lastCode As Long
    Set physical = book.Worksheets("Risk_Trials").Range("B3")
    RequireNoFormulas physical
    If WholeNumber(physical.Value2, 1, 2207, "The Missouri trial input must be a numeric selector.") <> code Then _
        RaiseRunError "The Missouri trial input does not match the requested trial."

    Set market = book.Worksheets("Market_Paths").Range("B3")
    If Not market.Parent.ProtectContents Or Not market.Locked Or Not market.HasFormula Then _
        RaiseRunError "Restore the protected Missouri market selector."
    RequireText market.Formula, "=Risk_Trials!$B$3", "Restore the protected Missouri market selector."
    If WholeNumber(market.Value2, 1, 2207, "The Missouri market selector is incomplete.") <> code Then _
        RaiseRunError "The Missouri market selector does not match the requested trial."

    If Not receipt.ProtectContents Or Not receipt.Range("B5").HasFormula Or Not receipt.Range("B6").HasFormula Then _
        RaiseRunError "Restore the protected Missouri trial receipt."
    RequireOregonBoolean receipt.Range("B6").Value2, "The Missouri retirement trial is incomplete."
    selected = MissouriReceiptTrialID(receipt.Range("B3"))
    periods = WholeNumber(receipt.Range("B5").Value2, 2, ANNUAL_CAPACITY, "The Missouri trial horizon is invalid.")
    Set first = receipt.Range("{get_column_letter(CAPTURE_FIRST_COL)}{CAPTURE_FIRST_ROW}")
    Set last = first.Offset(periods - 2, 0)
    firstCode = MissouriReceiptTrialID(first)
    lastCode = MissouriReceiptTrialID(last)
    ' The endpoints can identify the new path or the same coherent stale path.
    ' No stale or mixed path is accepted into a capture.
    If firstCode <> lastCode Or (firstCode <> code And firstCode <> selected) Then _
        RaiseRunError "The Missouri annual receipts do not match the selected trial."
    ReadMissouriTrial = selected
End Function

Private Function MissouriReceiptTrialID(ByVal cell As Range) As Long
    Dim observed As Long
    If Not cell.Locked Or Not cell.HasFormula Then RaiseRunError "Restore the protected Missouri receipt formulas."
    observed = WholeNumber(cell.Value2, 1, 2207, "The Missouri trial receipt has no valid numeric selector.")
    Select Case observed
        Case 1 To 2013, 2101 To 2113, 2201 To 2207
            MissouriReceiptTrialID = observed
        Case Else
            RaiseRunError "The Missouri trial receipt has an unapproved selector."
    End Select
End Function
'''
    if receipt_recovery:
        writer = _recover_pending_missouri_receipt(writer)
    audit_vba_declarations(writer)
    return writer


def _editable_missouri_runner(writer: str) -> str:
    """Validate the selected live path before the shared capture reads it."""
    entry = '    ReadPrivateRoute = CStr(selected) & "|" & CStr(code) & "|" & CStr(profile)'
    writer = _edit(writer, entry, '    If SameStateText(code, "MO") Then RequireEditableMissouriPolicy book\n' + entry)
    writer = _edit(writer, '        source.Calculate\n        CheckCancelled\n',
                   '        If SameStateText(mSharedState, "MO") Then RequireEditableMissouriTrial book, code\n'
                   '        source.Calculate\n        CheckCancelled\n')
    writer = oregon.adapt_runner(writer)
    writer += f'''
Private Sub RequireEditableMissouriPolicy(ByVal book As Workbook)
    Dim policy As Worksheet
    Set policy = book.Worksheets("{EDITABLE_MISSOURI_POLICY}")
    If Not policy.ProtectContents Or policy.Visible = xlSheetVisible Then _
        RaiseRunError "Restore the protected Missouri tax policy."
    If Not policy.Range("B2").Locked Or Not policy.Range("B4").Locked Or Not policy.Range("B4").HasFormula Then _
        RaiseRunError "Restore the protected Missouri tax policy formulas."
    RequireStateLiteral policy.Range("B2"), "{EDITABLE_MISSOURI_POLICY_VERSION}", "Use the matching Missouri tax policy."
End Sub

Private Sub RequireEditableMissouriTrial(ByVal book As Workbook, ByVal code As Long)
    Dim physical As Range, current As Range, periods As Long
    Set physical = book.Worksheets("Risk_Trials").Range("B3")
    Set current = book.Worksheets("Market_Paths").Range("B3")
    RequireNoFormulas physical
    If Not current.Parent.ProtectContents Or Not current.Locked Or Not current.HasFormula Then _
        RaiseRunError "Restore the protected Missouri market selector."
    RequireText current.Formula, "=Risk_Trials!$B$3", "Restore the protected Missouri market selector."
    If WholeNumber(physical.Value2, 1, 2207, "Choose a numeric Missouri trial.") <> code Or _
       WholeNumber(current.Value2, 1, 2207, "The Missouri trial did not calculate.") <> code Then _
        RaiseRunError "The calculated Missouri trial differs from the selected trial."
    periods = WholeNumber(current.Offset(0, 2).Value2, 2, ANNUAL_CAPACITY, "The Missouri market horizon is invalid.")
    If WholeNumber(book.Worksheets("Trial_Inputs").Range("B70").Value2, 2, ANNUAL_CAPACITY, _
        "The Missouri trial horizon is invalid.") <> periods Then _
        RaiseRunError "The Missouri trial and market horizons differ."
End Sub
'''
    audit_vba_declarations(writer)
    return writer


def _recover_pending_missouri_receipt(writer: str) -> str:
    """Retry only a pending protected receipt before the existing one-rebuild limit."""
    changes = (
        ('    selected = ReadMissouriTrial(book, receipt, code)\n    If selected = code Then Exit Sub',
         '    selected = ReadMissouriTrial(book, receipt, code, Not rebuilt)\n    If selected = code Then Exit Sub'),
        ('Private Function ReadMissouriTrial(ByVal book As Workbook, ByVal receipt As Worksheet, ByVal code As Long) As Long',
         'Private Function ReadMissouriTrial(ByVal book As Workbook, ByVal receipt As Worksheet, ByVal code As Long, _\n'
         '                                   Optional ByVal allowPending As Boolean = False) As Long'),
        ('MissouriReceiptTrialID(receipt.Range("B3"))', 'MissouriReceiptTrialID(receipt.Range("B3"), code, allowPending)'),
        ('MissouriReceiptTrialID(first)', 'MissouriReceiptTrialID(first, code, allowPending)'),
        ('MissouriReceiptTrialID(last)', 'MissouriReceiptTrialID(last, code, allowPending)'),
        ('    If firstCode <> lastCode Or (firstCode <> code And firstCode <> selected) Then _',
         '    If allowPending And (selected = 0 Or firstCode = 0 Or lastCode = 0) Then Exit Function\n'
         '    If firstCode <> lastCode Or (firstCode <> code And firstCode <> selected) Then _'),
        ('Private Function MissouriReceiptTrialID(ByVal cell As Range) As Long\n    Dim observed As Long',
         'Private Function MissouriReceiptTrialID(ByVal cell As Range, ByVal code As Long, ByVal allowPending As Boolean) As Long\n'
         '    Dim observed As Long, value As Variant'),
        ('    observed = WholeNumber(cell.Value2, 1, 2207, "The Missouri trial receipt has no valid numeric selector.")',
         '    value = cell.Value2\n'
         '    If allowPending And VarType(value) = vbString Then\n'
         '        If Len(value) = 0 Then Exit Function\n'
         '    End If\n'
         '    observed = WholeNumber(value, 1, 2207, "Trial " & CStr(code) & _\n'
         '                            " has no valid Missouri receipt selector at " & cell.Address(False, False) & ".")'),
    )
    for previous, replacement in changes:
        writer = _edit(writer, previous, replacement)
    return writer
