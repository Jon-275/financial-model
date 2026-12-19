Option Explicit

' The facts mode of the parity harness. Never packaged into the product workbook. Needs ParityCodec,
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
'              A year with confirmed payroll also has its payroll values.
'              The field is the group's FACTS_BASE constant plus the value's own.
'
'   refusals   when the manifest counts refusal cases (count_refusals above zero), after the
'              households: for each line of refusals/cases.txt, "label file samples block
'              row bits", read that file of the refusals folder into the typed store, put
'              one number into row "row" of block "block" unless the block is 0 (row 0 is
'              the block's last row; the number is the double with the top 32 bits "bits"
'              and a zero low half, so infinity and NaN can be given), load the plan and
'              build the facts on the entered rate or, with samples 1, on the Samples path.
'              refusals/actual.txt gets one line a case: the label, then "none" or the
'              error's number and reason. Python wrote its own answers to expected.txt.
'
' A household whose facts stop with a run-time error (an overflow in Excel, or a refusal)
' does not stop the run: errors.txt gets one line naming the household, the path and the
' error, its actual_facts.txt is deleted (so the comparison counts its values as missing),
' and the next household runs. A path's facts are built for every year at once, so an
' error names no year or field. When any household stopped, the run ends failed and
' error.txt gives the count.

Private Const PARITY_FACTS_REFUSED As Long = 20705
Private Const ENTERED_PATH As Long = 0
Private Const SAMPLES_PATH As Long = 1

Private mHousehold As String
Private mPath As Long
Private mFile As Integer

' Write every value of one path of the plan now loaded to an open file.
' Python: engine_fixture.expected_facts, one path.
Private Sub WritePath(ByVal f As Integer, ByVal pathIndex As Long)
    Dim k As Long
    Dim place As Long
    Dim calendarYear As Long
    mPath = pathIndex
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
        If EngineFacts_PayConfirmed(k) Then
            For place = 1 To PAY_TOTAL
                Print #f, ParityCodec_LedgerLine(pathIndex, 0, calendarYear, FACTS_BASE_PAYROLL + place, _
                    EngineFacts_Pay(k, place))
            Next place
        End If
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
    mHousehold = folderName
    mPath = -1
    ParityLoader_ReadBlocks folderName & "/inputs.txt"
    EnginePlan_Load
    mFile = FreeFile
    Open folderName & "/actual_facts.txt" For Output As #mFile
    WritePath mFile, ENTERED_PATH
    WritePath mFile, SAMPLES_PATH
    Close #mFile
    mFile = 0
End Sub

' Run one household; on a run-time error name it in errors.txt, delete its actual file and
' return False. Python: engine_facts_mac.read_errors reads errors.txt.
Private Function TryHousehold(ByVal folderName As String, ByVal householdName As String) As Boolean
    Dim message As String
    Dim f As Integer
    On Error GoTo Failed
    mFile = 0
    RunHousehold folderName & "/" & householdName
    TryHousehold = True
    Exit Function
Failed:
    message = householdName & " path " & CStr(mPath) & ": Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    If mFile <> 0 Then Close #mFile
    mFile = 0
    Kill folderName & "/" & householdName & "/actual_facts.txt"
    f = FreeFile
    Open folderName & "/errors.txt" For Append As #f
    Print #f, message
    Close #f
    TryHousehold = False
End Function

' Mode facts: every listed household, in list order. Returns how many stopped with an error.
' Python: engine_parity.compare_facts, which reads the same households.txt.
Private Function RunFacts(ByVal folderName As String) As Long
    Dim f As Integer
    Dim listed() As String
    Dim total As Long
    Dim k As Long
    Dim stopped As Long
    total = ParityCodec_ReadLines(folderName & "/households.txt", listed)
    For k = 1 To total
        If listed(k) = "" Then Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "The household list holds a blank line."
    Next k
    f = FreeFile
    Open folderName & "/errors.txt" For Output As #f
    Close #f
    stopped = 0
    For k = 1 To total
        If Not TryHousehold(folderName, listed(k)) Then stopped = stopped + 1
    Next k
    mHousehold = ""
    RunFacts = stopped
End Function

' The double with these top 32 bits and a zero low half, through a scratch file of its own
' that it deletes: no arithmetic makes it, so infinity and NaN arrive as they are.
' Python: engine_fixture.RefusalCase.line writes the bits.
Private Function FromBits(ByVal folderName As String, ByVal highWord As Long) As Double
    Dim f As Integer
    Dim lowBits As Long
    Dim x As Double
    f = FreeFile
    Open folderName & "/bits.bin" For Binary As #f
    Put #f, 1, lowBits
    Put #f, 5, highWord
    Get #f, 1, x
    Close #f
    Kill folderName & "/bits.bin"
    FromBits = x
End Function

' One refusal case: the facts' answer to one file of blocks with one number put into it.
' No file is open when the plan is loaded or the facts are built, so a refusal leaves none
' open; the codec's scratch file stays open for the run.
' Python: engine_fixture.refusal_answer.
Private Function Tried(ByVal folderName As String, ByVal fileName As String, ByVal onSamples As Boolean, _
                       ByVal blockIndex As Long, ByVal r As Long, ByVal highWord As Long) As String
    Dim x As Double
    On Error GoTo Refused
    ParityLoader_ReadBlocks folderName & "/" & fileName
    If blockIndex > 0 Then
        x = FromBits(folderName, highWord)
        If r = 0 Then r = EngineInputs_RowTotal(blockIndex)
        EngineInputs_PutNumber blockIndex, r, 1, x
    End If
    EnginePlan_Load
    EngineFacts_Build onSamples
    Tried = "none"
    Exit Function
Refused:
    Tried = "Error " & CStr(Err.Number) & ": " & Err.Description
End Function

' How many refusal cases the manifest counts; none when it has no such line.
' Python: the count engine_fixture.export_facts writes.
Private Function RefusalTotal(ByVal folderName As String) As Long
    Dim lines() As String
    Dim total As Long
    Dim k As Long
    RefusalTotal = 0
    total = ParityCodec_ReadLines(folderName & "/manifest.txt", lines)
    For k = 1 To total
        If Left(lines(k), 15) = "count_refusals " Then RefusalTotal = ParityCodec_Whole(Mid(lines(k), 16))
    Next k
End Function

' The refusal cases of the refusals folder, each answered into actual.txt.
' Python: engine_fixture.export_refusals wrote the cases; compare_refusals reads the answers.
Private Sub RunRefusals(ByVal folderName As String, ByVal expected As Long)
    Dim lines() As String
    Dim tokens() As String
    Dim answers() As String
    Dim total As Long
    Dim k As Long
    Dim f As Integer
    total = ParityCodec_ReadLines(folderName & "/cases.txt", lines)
    If total <> expected Then Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "cases.txt does not hold the count of the manifest."
    ReDim answers(1 To total)
    For k = 1 To total
        tokens = Split(lines(k), " ")
        If UBound(tokens) <> 5 Then Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "Not a refusal case: " & lines(k)
        answers(k) = tokens(0) & ": " & Tried(folderName, tokens(1), (ParityCodec_Whole(tokens(2)) = 1), _
            ParityCodec_Whole(tokens(3)), ParityCodec_Whole(tokens(4)), ParityCodec_Whole(tokens(5)))
    Next k
    f = FreeFile
    Open folderName & "/actual.txt" For Output As #f
    For k = 1 To total
        Print #f, answers(k)
    Next k
    Close #f
End Sub

' Run the facts mode in the given folder. Always leaves done.txt; error.txt names a failure.
Public Sub ParityFacts_RunIn(ByVal folderName As String)
    Dim message As String
    Dim modeName As String
    Dim refusalCases As Long
    Dim stopped As Long
    On Error GoTo Failed
    mHousehold = ""
    Parity_WriteText folderName & "/started.txt", "started"
    modeName = Parity_ReadMode(folderName)
    If modeName <> "facts" Then
        Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", "ParityFacts_Run runs the mode facts only, not " & modeName & "."
    End If
    refusalCases = RefusalTotal(folderName)
    ParityCodec_Begin folderName
    stopped = RunFacts(folderName)
    If refusalCases > 0 Then RunRefusals folderName & "/refusals", refusalCases
    If stopped > 0 Then
        Err.Raise PARITY_FACTS_REFUSED, "ParityFacts", CStr(stopped) & " households stopped with an error; errors.txt names each."
    End If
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
