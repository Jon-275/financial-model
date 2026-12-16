Attribute VB_Name = "EngineWriter"
Option Explicit

' The Writer. Excel only. It is the only code that assigns a cell, and the only code that
' names the stored-context ranges.
'
' Excel has no transaction, so a write can fail between two sheets. The rule:
'   1. EngineWriter_Open keeps the prior values of every range a run may write, and the
'      prior stored context. It changes nothing.
'   2. EngineWriter_Commit clears the stored context first. From then on the result
'      cannot show as current.
'   3. It writes the ledgers, one assignment per range.
'   4. It writes the new context last, and requires the status formula to show current.
'   5. If any step from 2 to 4 fails, it restores the prior values and then the prior
'      context, and reads them back: the results count as restored only when every cell
'      holds what it held. A cell that was blank is cleared, because a host may ignore
'      an empty value in an assignment. If the restore fails, the context is cleared
'      again, and the message says so; a clear that fails is reported as such.
' A path view writes its one ledger the same way and has no stored context, so a path
' view that can be neither written nor restored is reported as a path ledger to view again.
'
' Each sheet it writes is unprotected for the write and protected again on every exit,
' with the settings it had. The write is short and yields to nobody, so the sheets are
' not protected in between. When the detailed settings of a sheet cannot be read, the
' sheet is protected again without them and the run's message says how many sheets that
' was: never silently. LibreOffice (in CI) has no Protection object, so every run there
' carries that note; in Excel it means the read failed.

Private Const SHEET_LIMIT As Long = 12
' How a failed write was left: the prior values and context are back, or the stored
' context is empty, or even the clear failed.
Private Const PRIOR_RESTORED As Long = 1
Private Const PRIOR_CLEARED As Long = 2
Private Const PRIOR_LEFT As Long = 3

Private mOpen As Boolean
Private mRunKind As Long
Private mFirst As Long
Private mLast As Long
Private mPrior(1 To 11) As Variant
Private mRowTotal(1 To 11) As Long
Private mColumnTotal(1 To 11) As Long
Private mPriorContext As Variant
Private mPrepared(1 To 12) As Boolean
Private mDetailed(1 To 12) As Boolean
Private mGuard(1 To 12, 0 To 14) As Boolean
Private mSelection(1 To 12) As Long

' Stop with the engine's error number and a plain reason.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EngineWriter", reason
End Sub

' The name of one ledger's result range.
Private Function LedgerLabel(ByVal ledgerIndex As Long) As String
    Select Case ledgerIndex
        Case 1
            LedgerLabel = "Engine_Out_Projection"
        Case 2
            LedgerLabel = "Engine_Out_Cash_Flow"
        Case 3
            LedgerLabel = "Engine_Out_Healthcare"
        Case 4
            LedgerLabel = "Engine_Out_Roth_Access"
        Case 5
            LedgerLabel = "Engine_Out_Checks"
        Case 6
            LedgerLabel = "Engine_Out_Year_Policy"
        Case 7
            LedgerLabel = "Engine_Out_Funding_Detail"
        Case 8
            LedgerLabel = "Engine_Out_Conversion_Detail"
        Case 9
            LedgerLabel = "Engine_Out_Risk_Data"
        Case 10
            LedgerLabel = "Engine_Out_Funding_Path_Data"
        Case 11
            LedgerLabel = "Engine_Out_Path_Ledger"
        Case Else
            Refuse "No such ledger."
    End Select
End Function

' The result range of one ledger.
Private Function LedgerArea(ByVal ledgerIndex As Long) As Range
    Set LedgerArea = EngineSheetRead_Area(LedgerLabel(ledgerIndex))
End Function

' True when the open write has a stored context: a path view has none.
Private Function HasContext() As Boolean
    HasContext = (mRunKind = ENGINE_RUN_BASE Or mRunKind = ENGINE_RUN_MARKET)
End Function

' The stored context of the open write. These two names appear nowhere else.
Private Function ContextArea() As Range
    If mRunKind = ENGINE_RUN_BASE Then
        Set ContextArea = EngineSheetRead_Area("Engine_BaseContext")
    Else
        Set ContextArea = EngineSheetRead_Area("Engine_MarketContext")
    End If
End Function

' Empty the stored context of the open write, so its result cannot show as current.
Private Sub ClearContext()
    Dim stored As Range
    If Not HasContext() Then Exit Sub
    Set stored = ContextArea()
    stored.ClearContents
End Sub

' The sheet one protection slot stands for: a ledger's sheet, or the sheet of the context.
Private Function SheetOf(ByVal slot As Long) As Worksheet
    If slot = SHEET_LIMIT Then
        Set SheetOf = ContextArea().Worksheet
    Else
        Set SheetOf = LedgerArea(slot).Worksheet
    End If
End Function

' Refuse a result range that holds a formula: the Writer only ever replaces values.
Private Sub RequireValuesOnly(ByVal area As Range, ByVal areaLabel As String)
    Dim held As Variant
    Dim r As Long
    Dim c As Long
    held = area.Formula
    For r = 1 To UBound(held, 1)
        For c = 1 To UBound(held, 2)
            If Mid$(held(r, c), 1, 1) = "=" Then
                Refuse "The result area " & areaLabel & " overlaps a formula. Use the current workbook release."
            End If
        Next c
    Next r
End Sub

' Forget the open write.
Public Sub EngineWriter_Close()
    Dim k As Long
    For k = 1 To ENGINE_LEDGER_TOTAL
        mPrior(k) = Empty
    Next k
    mPriorContext = Empty
    mRunKind = 0
    mOpen = False
End Sub

' Find the ranges one run may write and keep their prior values. Changes nothing.
Public Sub EngineWriter_Open(ByVal runKind As Long)
    Dim k As Long
    Dim held As Variant
    EngineWriter_Close
    Select Case runKind
        Case ENGINE_RUN_BASE
            mFirst = ENGINE_BASE_FIRST
            mLast = ENGINE_BASE_LAST
        Case ENGINE_RUN_MARKET
            mFirst = ENGINE_MARKET_RESULTS
            mLast = ENGINE_MARKET_PATHS
        Case ENGINE_RUN_VIEW
            mFirst = ENGINE_VIEW_LEDGER
            mLast = ENGINE_VIEW_LEDGER
        Case Else
            Refuse "No such run."
    End Select
    mRunKind = runKind
    For k = mFirst To mLast
        held = LedgerArea(k).Value2
        If Not IsArray(held) Then Refuse "The result area " & LedgerLabel(k) & " must hold more than one cell."
        mRowTotal(k) = UBound(held, 1)
        mColumnTotal(k) = UBound(held, 2)
        mPrior(k) = held
        RequireValuesOnly LedgerArea(k), LedgerLabel(k)
    Next k
    If HasContext() Then
        mPriorContext = ContextArea().Value2
        If IsArray(mPriorContext) Then Refuse "A stored context must be one cell."
    End If
    mOpen = True
End Sub

' The rows of one result range of the open write.
Public Function EngineWriter_RowTotal(ByVal ledgerIndex As Long) As Long
    If Not mOpen Then Refuse "No write is open."
    If ledgerIndex < mFirst Then Refuse "The ledger is not part of this run."
    If ledgerIndex > mLast Then Refuse "The ledger is not part of this run."
    EngineWriter_RowTotal = mRowTotal(ledgerIndex)
End Function

' The columns of one result range of the open write.
Public Function EngineWriter_ColumnTotal(ByVal ledgerIndex As Long) As Long
    If Not mOpen Then Refuse "No write is open."
    If ledgerIndex < mFirst Then Refuse "The ledger is not part of this run."
    If ledgerIndex > mLast Then Refuse "The ledger is not part of this run."
    EngineWriter_ColumnTotal = mColumnTotal(ledgerIndex)
End Function

' Read the detailed protection settings. False when the host has none to read.
Private Function ReadDetail(ByVal slot As Long, ByVal target As Worksheet) As Boolean
    On Error GoTo NoDetail
    mGuard(slot, 4) = target.Protection.AllowFormattingCells
    mGuard(slot, 5) = target.Protection.AllowFormattingColumns
    mGuard(slot, 6) = target.Protection.AllowFormattingRows
    mGuard(slot, 7) = target.Protection.AllowInsertingColumns
    mGuard(slot, 8) = target.Protection.AllowInsertingRows
    mGuard(slot, 9) = target.Protection.AllowInsertingHyperlinks
    mGuard(slot, 10) = target.Protection.AllowDeletingColumns
    mGuard(slot, 11) = target.Protection.AllowDeletingRows
    mGuard(slot, 12) = target.Protection.AllowSorting
    mGuard(slot, 13) = target.Protection.AllowFiltering
    mGuard(slot, 14) = target.Protection.AllowUsingPivotTables
    ReadDetail = True
    Exit Function
NoDetail:
    Resume Undetailed
Undetailed:
    ReadDetail = False
End Function

' Protect one sheet with the settings it had.
Private Sub ApplyProtection(ByVal slot As Long, ByVal target As Worksheet, ByVal macrosOnly As Boolean)
    If mDetailed(slot) Then
        target.Protect Password:="", DrawingObjects:=mGuard(slot, 0), Contents:=mGuard(slot, 1), _
            Scenarios:=mGuard(slot, 2), UserInterfaceOnly:=macrosOnly, AllowFormattingCells:=mGuard(slot, 4), _
            AllowFormattingColumns:=mGuard(slot, 5), AllowFormattingRows:=mGuard(slot, 6), _
            AllowInsertingColumns:=mGuard(slot, 7), AllowInsertingRows:=mGuard(slot, 8), _
            AllowInsertingHyperlinks:=mGuard(slot, 9), AllowDeletingColumns:=mGuard(slot, 10), _
            AllowDeletingRows:=mGuard(slot, 11), AllowSorting:=mGuard(slot, 12), _
            AllowFiltering:=mGuard(slot, 13), AllowUsingPivotTables:=mGuard(slot, 14)
    Else
        target.Protect Password:="", DrawingObjects:=mGuard(slot, 0), Contents:=mGuard(slot, 1), _
            Scenarios:=mGuard(slot, 2), UserInterfaceOnly:=macrosOnly
    End If
    target.EnableSelection = mSelection(slot)
End Sub

' Remember one sheet's protection and open it for the write.
Private Sub PrepareSheet(ByVal slot As Long, ByVal target As Worksheet)
    mGuard(slot, 0) = target.ProtectDrawingObjects
    mGuard(slot, 1) = target.ProtectContents
    mGuard(slot, 2) = target.ProtectScenarios
    mGuard(slot, 3) = target.ProtectionMode
    mSelection(slot) = target.EnableSelection
    mDetailed(slot) = ReadDetail(slot, target)
    If mGuard(slot, 0) Or mGuard(slot, 1) Or mGuard(slot, 2) Then
        target.Unprotect Password:=""
        mPrepared(slot) = True
    End If
End Sub

' Open every sheet of the open write: each ledger's sheet, then the sheet of the context.
Private Sub PrepareSheets()
    Dim k As Long
    For k = 1 To SHEET_LIMIT
        mPrepared(k) = False
    Next k
    For k = mFirst To mLast
        PrepareSheet k, SheetOf(k)
    Next k
    If HasContext() Then PrepareSheet SHEET_LIMIT, SheetOf(SHEET_LIMIT)
End Sub

' Give every opened sheet its protection back, last opened first. Returns what failed,
' and how many sheets were protected again without their detailed settings.
Private Function RestoreSheets() As String
    Dim k As Long
    Dim lost As Long
    Dim plain As Long
    Dim target As Worksheet
    On Error Resume Next
    For k = SHEET_LIMIT To 1 Step -1
        If mPrepared(k) Then
            If Not mDetailed(k) Then plain = plain + 1
            Set target = SheetOf(k)
            ApplyProtection k, target, mGuard(k, 3)
            If Err.Number <> 0 Then
                lost = lost + 1
                Err.Clear
            End If
            mPrepared(k) = False
        End If
    Next k
    On Error GoTo 0
    If lost > 0 Then RestoreSheets = "The protection of " & CStr(lost) & " sheets could not be restored."
    If plain > 0 Then
        If lost > 0 Then RestoreSheets = RestoreSheets & " "
        RestoreSheets = RestoreSheets & "The detailed protection settings of " & CStr(plain) & _
            " sheets could not be read, so they were protected again without them."
    End If
End Function

' True when two cell values are the same: both blank, or the same type and equal.
Private Function SameCell(ByVal held As Variant, ByVal wanted As Variant) As Boolean
    If IsError(held) Or IsError(wanted) Then
        SameCell = (IsError(held) And IsError(wanted))
    ElseIf VarType(held) <> VarType(wanted) Then
        SameCell = False
    ElseIf VarType(held) = vbString Then
        SameCell = (StrComp(held, wanted, vbBinaryCompare) = 0)
    Else
        SameCell = (held = wanted)
    End If
End Function

' Refuse unless every cell of one result range holds its prior value again.
Private Sub RequirePrior(ByVal ledgerIndex As Long)
    Dim held As Variant
    Dim wanted As Variant
    Dim r As Long
    Dim c As Long
    held = LedgerArea(ledgerIndex).Value2
    wanted = mPrior(ledgerIndex)
    For r = 1 To mRowTotal(ledgerIndex)
        For c = 1 To mColumnTotal(ledgerIndex)
            If Not SameCell(held(r, c), wanted(r, c)) Then
                Refuse "The prior values of " & LedgerLabel(ledgerIndex) & " did not come back."
            End If
        Next c
    Next r
End Sub

' Put the prior values back, then the prior context, and read them back. If any of that
' fails the stored context is cleared again, so the result cannot show as current.
' Returns how the write was left.
Private Function RestorePrior(ByVal faultStage As Long) As Long
    Dim k As Long
    On Error GoTo CouldNot
    If faultStage = ENGINE_FAULT_RESTORE Then Refuse "Injected fault: the restore stopped."
    For k = mFirst To mLast
        ' Cleared first: a cell that was blank must be blank again on every host.
        LedgerArea(k).ClearContents
        LedgerArea(k).Value2 = mPrior(k)
    Next k
    If HasContext() Then
        ClearContext
        If Not IsEmpty(mPriorContext) Then ContextArea().Value2 = mPriorContext
    End If
    Application.Calculate
    For k = mFirst To mLast
        RequirePrior k
    Next k
    If HasContext() Then
        If Not SameCell(ContextArea().Value2, mPriorContext) Then Refuse "The prior stored context did not come back."
    End If
    RestorePrior = PRIOR_RESTORED
    Exit Function
CouldNot:
    Resume Cleared
Cleared:
    RestorePrior = PRIOR_CLEARED
    On Error Resume Next
    ClearContext
    If Err.Number <> 0 Then
        RestorePrior = PRIOR_LEFT
        Err.Clear
    End If
    Application.Calculate
    On Error GoTo 0
End Function

' What to tell the user after a write that failed, by how it was left. A path view has no
' stored context, so nothing marks its ledger: the message says to view the path again.
Private Function WriteFailureText(ByVal ended As Long, ByVal stored As Boolean) As String
    If ended = PRIOR_RESTORED Then
        WriteFailureText = "The results could not be written, and the prior results were restored."
    ElseIf Not stored Then
        WriteFailureText = "The path could not be written and the prior path could not be restored. " & _
            "The path ledger may hold part of each. View the path again."
    ElseIf ended = PRIOR_CLEARED Then
        WriteFailureText = "The results could not be written and the prior results could not be restored. " & _
            "The results are marked as not current."
    Else
        WriteFailureText = "The results could not be written, the prior results could not be restored, and the " & _
            "results could not be marked as not current. Do not use them. Calculate again."
    End If
End Function

' Write the ledgers of the open write and mark them current. All or nothing: after a
' failure the prior results are back, or the result is marked not current. Returns a
' note when the results are written but a sheet's protection could not be restored, or
' was restored without its detailed settings. The run kind must be the one that was opened.
Public Function EngineWriter_Commit(ByVal runKind As Long, ByRef ledgers() As Variant, ByVal context As String, _
                                    ByVal faultStage As Long, ByVal faultCount As Long) As String
    Dim k As Long
    Dim written As Long
    Dim stops As Boolean
    Dim reason As String
    Dim ended As Long
    Dim stored As Boolean
    Dim note As String
    Dim began As Boolean
    If Not mOpen Then Refuse "No write is open."
    If runKind <> mRunKind Then Refuse "The open write belongs to another run, so nothing was changed."
    If Len(context) = 0 Then Refuse "A result needs the context it was calculated from."
    stops = (faultStage = ENGINE_FAULT_WRITE Or faultStage = ENGINE_FAULT_RESTORE Or faultStage = ENGINE_FAULT_ABANDON)
    For k = mFirst To mLast
        If Not IsArray(ledgers(k)) Then Refuse "A result of this run is missing, so nothing was changed."
    Next k
    On Error GoTo Failed
    PrepareSheets
    began = True
    ClearContext
    For k = mFirst To mLast
        If stops And written = faultCount Then Refuse "Injected fault: the write stopped after " & CStr(written) & " sheets."
        LedgerArea(k).Value2 = ledgers(k)
        written = written + 1
    Next k
    If stops And written = faultCount Then Refuse "Injected fault: the write stopped after " & CStr(written) & " sheets."
    If HasContext() Then ContextArea().Value2 = context
    Application.Calculate
    If HasContext() Then
        If EngineSheetRead_Status(mRunKind) <> "current" Then
            Refuse "The written results did not pass the workbook's own check."
        End If
    End If
    On Error GoTo 0
    EngineWriter_Commit = RestoreSheets()
    EngineWriter_Close
    Exit Function
Failed:
    reason = Err.Description
    Resume Recover
Recover:
    On Error GoTo 0
    stored = HasContext()
    If began And faultStage <> ENGINE_FAULT_ABANDON Then ended = RestorePrior(faultStage)
    note = RestoreSheets()
    EngineWriter_Close
    If Not began Then
        reason = "The sheets could not be opened for writing, so nothing was changed. " & reason
    ElseIf faultStage = ENGINE_FAULT_ABANDON Then
        reason = "Injected fault: nothing was put back. " & reason
    Else
        reason = WriteFailureText(ended, stored) & " " & reason
    End If
    If Len(note) > 0 Then reason = reason & " " & note
    Refuse reason
End Function
