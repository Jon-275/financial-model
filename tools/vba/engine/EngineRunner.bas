Attribute VB_Name = "EngineRunner"
Option Explicit

' The Runner. Excel only. It owns the run states, cancellation and Excel's settings.
'
' A run reads the inputs once, computes in memory, and hands the finished ledgers to the
' Writer. Until the Writer starts, a run changes no cell: a run that fails, is cancelled
' or ends with a path that needs review leaves every ledger, status and stored context
' as it was. No "running" status is written to a cell; progress goes to the status bar.
' Cancel is seen only between market paths, and never once the write has begun.
'
' Buttons call CalculatePlan, CalculateMarket, CancelCalculate and ViewPath. Each request
' is claimed first: a request made while a run is in progress is refused as busy and
' leaves the running request as it is. RunEngine is the test seam: only EngineTest_Run
' may pass it a fault, and no code calls EngineTest_Run (tools/vba_lint.py checks both).

Private mRunning As Boolean
Private mCancelRequested As Boolean
Private mRequest As Long
Private mOutcome As String
Private mMessage As String
Private mCalculation As Long
Private mEventsEnabled As Boolean
Private mScreenUpdating As Boolean
Private mCancelKey As Long
Private mStatusVisible As Boolean
Private mStatusText As Variant
Private mCursor As Long

' Stop with the engine's error number and a plain reason.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EngineRunner", reason
End Sub

' Take the run for one request. While a run is in progress the request is refused as busy,
' and the request of the running calculation is left as it is.
Private Function Claim(ByVal runKind As Long) As Boolean
    If mRunning Then
        mOutcome = ENGINE_OUTCOME_BUSY
        mMessage = "A calculation is already running. Use Cancel to stop it."
        Exit Function
    End If
    mRunning = True
    mRequest = runKind
    Claim = True
End Function

' Calculate the base plan. The Calculate button runs this.
Public Sub CalculatePlan()
    If Claim(ENGINE_RUN_BASE) Then RunEngine 0, 0
    Announce
End Sub

' Calculate the market batch for the current base plan.
Public Sub CalculateMarket()
    If Claim(ENGINE_RUN_MARKET) Then RunEngine 0, 0
    Announce
End Sub

' Show one market path of the current batch in the path ledger.
Public Sub ViewPath()
    If Claim(ENGINE_RUN_VIEW) Then RunEngine 0, 0
    Announce
End Sub

' Ask the running calculation to stop. It stops between two market paths.
Public Sub CancelCalculate()
    If mRunning Then mCancelRequested = True
End Sub

' Test entry point: run with a fault at one stage, and show no dialog. The stage is a
' fault stage of EngineTypes, plus 100 for a market run or 200 for a path view.
Public Sub EngineTest_Run(ByVal stage As Long, ByVal faultCount As Long)
    If Claim(ENGINE_RUN_BASE + stage \ ENGINE_FAULT_RUN_STEP) Then RunEngine stage Mod ENGINE_FAULT_RUN_STEP, faultCount
End Sub

' How the last run ended: the outcome, a bar, and the message for the user.
Public Function EngineRunner_LastOutcome() As String
    EngineRunner_LastOutcome = mOutcome & "|" & mMessage
End Function

' Tell the user how the run ended, unless it finished with nothing to report.
Private Sub Announce()
    If Len(mMessage) > 0 Then MsgBox mMessage, vbInformation, "Retirement Planner"
End Sub

' Test seam: a second request arrives while this run is in progress. It must be refused
' as busy, and this run goes on as it was requested.
Private Sub SecondRequest()
    If Claim(ENGINE_RUN_VIEW) Then Refuse "Injected fault: a second request was not refused while a run was in progress."
    If mOutcome <> ENGINE_OUTCOME_BUSY Then Refuse "Injected fault: a second request was not reported as busy."
End Sub

' Stop the run when Cancel was requested.
Private Sub CheckCancelled()
    If mCancelRequested Then Err.Raise ENGINE_CANCELLED, "EngineRunner", "Calculation cancelled."
End Sub

' Remember the Excel settings a run changes.
Private Sub SaveExcelState()
    mCalculation = Application.Calculation
    mEventsEnabled = Application.EnableEvents
    mScreenUpdating = Application.ScreenUpdating
    mCancelKey = Application.EnableCancelKey
    mStatusVisible = Application.DisplayStatusBar
    mStatusText = Application.StatusBar
    mCursor = Application.Cursor
End Sub

' Give Excel its settings back. Returns how many could not be restored.
Private Function RestoreExcelState() As Long
    Dim lost As Long
    On Error Resume Next
    Application.Calculation = mCalculation
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    Application.Cursor = mCursor
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    If VarType(mStatusText) = vbBoolean Then
        ' False gives the status bar back to Excel after it showed progress.
        Application.StatusBar = False
    Else
        Application.StatusBar = mStatusText
    End If
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    Application.DisplayStatusBar = mStatusVisible
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    Application.ScreenUpdating = mScreenUpdating
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    Application.EnableEvents = mEventsEnabled
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    Application.EnableCancelKey = mCancelKey
    If Err.Number <> 0 Then
        lost = lost + 1
        Err.Clear
    End If
    On Error GoTo 0
    RestoreExcelState = lost
End Function

' A market batch needs a current base plan, and a path view needs a current batch.
Private Sub RequireReady()
    If mRequest = ENGINE_RUN_MARKET Then
        If EngineSheetRead_Status(ENGINE_RUN_BASE) <> "current" Then
            Refuse "Calculate the plan before the market results."
        End If
    ElseIf mRequest = ENGINE_RUN_VIEW Then
        If EngineSheetRead_Status(ENGINE_RUN_MARKET) <> "current" Then
            Refuse "Calculate the market results before viewing a path."
        End If
    End If
End Sub

' Copy a typed grid into a block the Writer can assign in one step.
Private Function AsBlock(ByRef grid() As Double, ByVal rowTotal As Long, ByVal columnTotal As Long) As Variant
    Dim block() As Variant
    Dim r As Long
    Dim c As Long
    ReDim block(1 To rowTotal, 1 To columnTotal)
    For r = 1 To rowTotal
        For c = 1 To columnTotal
            block(r, c) = grid(r, c)
        Next c
    Next r
    AsBlock = block
End Function

' Compute every base ledger in memory.
Private Sub ComputeBase(ByRef ledgers() As Variant, ByVal faultStage As Long)
    Dim k As Long
    Dim grid() As Double
    If faultStage = ENGINE_FAULT_CANCEL Then CancelCalculate
    If faultStage = ENGINE_FAULT_BUSY Then SecondRequest
    DoEvents
    CheckCancelled
    If faultStage = ENGINE_FAULT_COMPUTE Then Refuse "Injected fault: the base plan stopped."
    For k = ENGINE_BASE_FIRST To ENGINE_BASE_LAST
        EngineKernel_FillLedger k, 0, EngineWriter_RowTotal(k), EngineWriter_ColumnTotal(k), grid
        ledgers(k) = AsBlock(grid, EngineWriter_RowTotal(k), EngineWriter_ColumnTotal(k))
    Next k
End Sub

' Compute the market batch in memory, one path at a time. Returns how many paths need
' review. Every path is run and counted, so none drops out of the denominator.
Private Function ComputeMarket(ByRef ledgers() As Variant, ByVal faultStage As Long, ByVal faultCount As Long) As Long
    Dim capacity As Long
    Dim pathTotal As Long
    Dim pathIndex As Long
    Dim reviewPath As Long
    Dim review As Long
    Dim shown As Long
    Dim c As Long
    Dim columnTotal As Long
    Dim summary() As Double
    Dim grid() As Double
    Dim batch() As Variant
    Dim paths() As Variant
    capacity = EngineWriter_RowTotal(ENGINE_MARKET_RESULTS)
    If EngineWriter_ColumnTotal(ENGINE_MARKET_RESULTS) <> ENGINE_PATH_FIELDS Then
        Refuse "The market result area has an unsupported layout."
    End If
    If EngineWriter_RowTotal(ENGINE_MARKET_PATHS) <> ENGINE_SHOWN_PATHS Then
        Refuse "The market path area has an unsupported layout."
    End If
    pathTotal = EngineKernel_PathTotal(capacity)
    If faultStage = ENGINE_FAULT_REVIEW Then reviewPath = faultCount
    ReDim batch(1 To capacity, 1 To ENGINE_PATH_FIELDS)
    For pathIndex = 1 To pathTotal
        If faultStage = ENGINE_FAULT_CANCEL And pathIndex = faultCount Then CancelCalculate
        If faultStage = ENGINE_FAULT_BUSY And pathIndex = faultCount Then SecondRequest
        Application.StatusBar = "Market paths: " & CStr(pathIndex) & " of " & CStr(pathTotal) & ". Use Cancel to stop."
        DoEvents
        CheckCancelled
        If faultStage = ENGINE_FAULT_COMPUTE And pathIndex = faultCount Then
            Refuse "Injected fault: market path " & CStr(pathIndex) & " stopped."
        End If
        If EngineKernel_RunPath(pathIndex, pathTotal, reviewPath, summary) = ENGINE_PATH_REVIEW Then review = review + 1
        For c = 1 To ENGINE_PATH_FIELDS
            batch(pathIndex, c) = summary(c)
        Next c
    Next pathIndex
    ' A row with no path holds no figure. An empty text clears the cell on every host.
    For pathIndex = pathTotal + 1 To capacity
        For c = 1 To ENGINE_PATH_FIELDS
            batch(pathIndex, c) = ""
        Next c
    Next pathIndex
    ledgers(ENGINE_MARKET_RESULTS) = batch
    columnTotal = EngineWriter_ColumnTotal(ENGINE_MARKET_PATHS)
    ReDim paths(1 To ENGINE_SHOWN_PATHS, 1 To columnTotal)
    For shown = 1 To ENGINE_SHOWN_PATHS
        pathIndex = 1
        If shown = 2 Then pathIndex = (pathTotal + 1) \ 2
        If shown = 3 Then pathIndex = pathTotal
        EngineKernel_FillLedger ENGINE_MARKET_PATHS, pathIndex, 1, columnTotal, grid
        For c = 1 To columnTotal
            paths(shown, c) = grid(1, c)
        Next c
    Next shown
    ledgers(ENGINE_MARKET_PATHS) = paths
    ComputeMarket = review
End Function

' Compute the one path the inputs ask to view.
Private Sub ComputeView(ByRef ledgers() As Variant)
    Dim pathIndex As Long
    Dim grid() As Double
    pathIndex = EngineKernel_ViewPath(EngineKernel_PathTotal(ENGINE_PATH_LIMIT))
    EngineKernel_FillLedger ENGINE_VIEW_LEDGER, pathIndex, EngineWriter_RowTotal(ENGINE_VIEW_LEDGER), _
        EngineWriter_ColumnTotal(ENGINE_VIEW_LEDGER), grid
    ledgers(ENGINE_VIEW_LEDGER) = AsBlock(grid, EngineWriter_RowTotal(ENGINE_VIEW_LEDGER), _
        EngineWriter_ColumnTotal(ENGINE_VIEW_LEDGER))
End Sub

' Run the request that Claim took. A fault stage other than zero comes only from the test
' entry point. Sets the outcome and the message, shows no dialog, and always gives the
' run back, so the next request can be claimed.
Private Sub RunEngine(ByVal faultStage As Long, ByVal faultCount As Long)
    Dim ledgers(1 To 11) As Variant
    Dim context As String
    Dim note As String
    Dim review As Long
    Dim unrestored As Long
    Dim saved As Boolean
    mCancelRequested = False
    mOutcome = ENGINE_OUTCOME_FAILED
    mMessage = ""
    On Error GoTo RunFailed
    If mRequest < ENGINE_RUN_BASE Then Refuse "No such run."
    If mRequest > ENGINE_RUN_VIEW Then Refuse "No such run."
    SaveExcelState
    saved = True
    Application.EnableCancelKey = xlDisabled
    Application.EnableEvents = False
    Application.ScreenUpdating = False
    Application.DisplayStatusBar = True
    Application.Cursor = xlWait
    Application.Calculation = xlCalculationManual
    Application.StatusBar = "Calculating. Use Cancel to stop."
    Application.Calculate
    context = EngineSheetRead_Load()
    If faultStage = ENGINE_FAULT_READ Then Refuse "Injected fault: the run stopped after reading the inputs."
    RequireReady
    EngineWriter_Open mRequest
    Select Case mRequest
        Case ENGINE_RUN_BASE
            ComputeBase ledgers, faultStage
        Case ENGINE_RUN_MARKET
            review = ComputeMarket(ledgers, faultStage, faultCount)
        Case Else
            ComputeView ledgers
    End Select
    CheckCancelled
    If review > 0 Then
        mOutcome = ENGINE_OUTCOME_INCOMPLETE
        mMessage = CStr(review) & " market paths need review, so the batch is incomplete. " & _
            "The prior market results are unchanged."
        GoTo CleanExit
    End If
    ' The run set manual calculation, so the live context is recalculated before it is
    ' compared: an input edited while the run yielded to Excel is seen here, before any
    ' cell is written.
    Application.Calculate
    If EngineSheetRead_LiveContext() <> context Then Refuse "The inputs changed during the run. Calculate again."
    note = EngineWriter_Commit(mRequest, ledgers, context, faultStage, faultCount)
    mOutcome = ENGINE_OUTCOME_DONE
    mMessage = note
    GoTo CleanExit
RunFailed:
    If Err.Number = ENGINE_CANCELLED Then
        mOutcome = ENGINE_OUTCOME_CANCELLED
        mMessage = "Calculation cancelled. The prior results are unchanged."
    Else
        mOutcome = ENGINE_OUTCOME_FAILED
        mMessage = "Calculation stopped. " & Err.Description
    End If
    Resume CleanExit
CleanExit:
    On Error Resume Next
    EngineWriter_Close
    If saved Then
        Application.Calculate
        unrestored = RestoreExcelState()
        If unrestored > 0 Then
            mMessage = mMessage & " " & CStr(unrestored) & " Excel settings could not be restored."
        End If
    End If
    mRunning = False
    mCancelRequested = False
    On Error GoTo 0
End Sub
