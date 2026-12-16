Option Explicit

' The facts mode of the parity harness. Never packaged into a workbook. Needs ParityCodec,
' ParityHarness and ParityLoader, and the engine's kernel modules, so it is installed only
' where those are.
'
' ParityFacts_Run takes its folder from the ENGINE_PARITY_DIR environment variable (headless
' LibreOffice in CI). ParityFacts_RunIn takes it as an argument (the Mac route). Both follow
' the rules of Parity_RunIn: started.txt first, every run-time error trapped, error.txt on
' a failure, done.txt last ("done" or "failed"), and no dialog (port rule 17). The
' manifest must name the mode facts and carry the digest ParityHarness holds for the facts
' field list.
'
'   facts      for each household folder households.txt lists, read inputs.txt into the
'              typed store, load the plan (EnginePlan_Load), compute its facts on the
'              entered inflation rate (path 0) and on the Samples path (path 1), price each
'              year's federal policy, and write every value to actual_facts.txt keyed as
'              expected_facts.txt is: "path 0 year field" and the number in the exact
'              transport. Year facts and policy values go under the calendar year; the
'              opening facts, the assumptions and the computed law cells under year 0.
'              The field is the group's FACTS_BASE constant plus the value's own.

Private Const PARITY_FACTS_REFUSED As Long = 20705
Private Const ENTERED_PATH As Long = 0
Private Const SAMPLES_PATH As Long = 1

Private mHousehold As String

' Write every value of one path of the plan now loaded to an open file.
' Python: engine_fixture.expected_facts, one path.
Private Sub WritePath(ByVal f As Integer, ByVal pathIndex As Long)
    Dim k As Long
    Dim place As Long
    Dim calendarYear As Long
    EngineFacts_Build (pathIndex = SAMPLES_PATH)
    EnginePolicy_Build
    For k = 1 To EngineFacts_YearTotal()
        calendarYear = CLng(EngineFacts_Year(k, FACT_YEAR))
        For place = 1 To FACT_TOTAL
            Print #f, ParityCodec_LedgerLine(pathIndex, 0, calendarYear, FACTS_BASE_YEAR + place, EngineFacts_Year(k, place))
        Next place
        For place = 1 To POLICY_TOTAL
            Print #f, ParityCodec_LedgerLine(pathIndex, 0, calendarYear, FACTS_BASE_POLICY + place, _
                EnginePolicy_Value(k, place))
        Next place
    Next k
    For place = 1 To OPENING_TOTAL
        Print #f, ParityCodec_LedgerLine(pathIndex, 0, 0, FACTS_BASE_OPENING + place, EngineFacts_Opening(place))
    Next place
    For place = 1 To ASSUME_TOTAL
        Print #f, ParityCodec_LedgerLine(pathIndex, 0, 0, FACTS_BASE_ASSUMPTIONS + place, EngineFacts_Assume(place))
    Next place
    For place = 1 To LAW_TOTAL
        Print #f, ParityCodec_LedgerLine(pathIndex, 0, 0, FACTS_BASE_LAW + place, EnginePolicy_Law(place))
    Next place
End Sub

' Compute and write the facts of one household folder.
' Python: engine_fixture.export_facts_household, which writes the expected file.
Private Sub RunHousehold(ByVal folderName As String)
    Dim f As Integer
    mHousehold = folderName
    ParityLoader_ReadBlocks folderName & "/inputs.txt"
    EnginePlan_Load
    f = FreeFile
    Open folderName & "/actual_facts.txt" For Output As #f
    WritePath f, ENTERED_PATH
    WritePath f, SAMPLES_PATH
    Close #f
End Sub

' Mode facts: every listed household, in list order.
' Python: engine_parity.compare_facts, which reads the same households.txt.
Private Sub RunFacts(ByVal folderName As String)
    Dim f As Integer
    Dim listed() As String
    Dim total As Long
    Dim k As Long
    Dim textLine As String
    total = 0
    ReDim listed(1 To 1)
    f = FreeFile
    Open folderName & "/households.txt" For Input As #f
    Do While Not EOF(f)
        Line Input #f, textLine
        If textLine = "" Then Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "The household list holds a blank line."
        total = total + 1
        ReDim Preserve listed(1 To total)
        listed(total) = textLine
    Loop
    Close #f
    For k = 1 To total
        RunHousehold folderName & "/" & listed(k)
    Next k
End Sub

' Run the facts mode in the given folder. Always leaves done.txt; error.txt names a failure.
Public Sub ParityFacts_RunIn(ByVal folderName As String)
    Dim message As String
    Dim modeName As String
    On Error GoTo Failed
    mHousehold = ""
    Parity_WriteText folderName & "/started.txt", "started"
    modeName = Parity_ReadMode(folderName)
    If modeName <> "facts" Then
        Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "ParityFacts_Run runs the mode facts only, not " & modeName & "."
    End If
    ParityCodec_Begin folderName
    RunFacts folderName
    ParityCodec_End
    Parity_WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    If mHousehold <> "" Then message = message & " (household " & mHousehold & ")"
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    Parity_WriteText folderName & "/error.txt", message
    Parity_WriteText folderName & "/done.txt", "failed"
End Sub

' Headless entry point: the folder comes from the environment.
' Python: engine_parity.run_facts starts it.
Public Sub ParityFacts_Run()
    ParityFacts_RunIn Environ("ENGINE_PARITY_DIR")
End Sub
