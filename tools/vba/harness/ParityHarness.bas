Option Explicit

' Entry points of the parity harness. Never packaged into a workbook. Needs ParityCodec
' and, for the loader mode, the engine's kernel modules EngineTypes and EngineInputs.
'
' Parity_Run takes its folder from the ENGINE_PARITY_DIR environment variable (headless
' LibreOffice in CI). Parity_RunIn takes it as an argument (the Mac route). Both read the
' mode from manifest.txt in that folder, write started.txt first, trap every run-time
' error, write error.txt on a failure and always write done.txt last ("done" or
' "failed"). Neither shows a dialog (port rule 17). A compile error in any module stops
' the run before any handler exists: no started.txt appears, and the Python runner
' reports that as a failure at its start limit.
'
' A ledger line names its field by a 1-based index into an ordered list, so both sides
' must hold the same list. The manifest carries the digest of the list its writer used.
' This module holds the digests of its own two lists and refuses any other manifest.
'
' Modes built so far:
'   codec      read values.txt and write the same numbers to echo.txt;
'   transform  a stub kernel: read values.txt and write to actual.txt each number, its
'              square root, logarithm and exponential, and a running sum in file order.
'   loader     read inputs.txt into the typed store of EngineInputs and write the store
'              back to inputs_echo.txt, so the two files must be equal.
' The modes base, audit, paths and full wait for the real kernel and are refused by name
' until then.

Private Const PARITY_NOT_BUILT As Long = 20702
Private Const PARITY_OTHER_FIELDS As Long = 20703
' The next two lines are written by tests/parity_fields.py: run it and paste its output
' here when a field list changes. A test fails while the lines differ.
Private Const FIELDS_DIGEST As String = "53a355c675e94306a26b08668fd943f660b58cd3673ea5667e31f34dc2534444"
Private Const STUB_FIELDS_DIGEST As String = "3008f8d9eae8e6e357571d3e629622282ed40b20f322d45d5a1d2c976d67b1aa"
Private Const FIELD_ECHO As Long = 1
Private Const FIELD_SQR As Long = 2
Private Const FIELD_LOG As Long = 3
Private Const FIELD_EXP As Long = 4
Private Const FIELD_SUM As Long = 5
Private Const SUM_LIMIT_DOUBLINGS As Long = 40
Private Const EXP_LIMIT As Long = 700

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' The mode named in manifest.txt. The manifest must carry the digest of the field list
' this module holds for that mode: the stub list for codec and transform, the ledger
' list for every other mode. A manifest with another digest, or with none, is refused.
Private Function ReadMode(ByVal folderName As String) As String
    Dim f As Integer
    Dim textLine As String
    Dim found As String
    Dim carried As String
    Dim held As String
    f = FreeFile
    Open folderName & "/manifest.txt" For Input As #f
    Do While Not EOF(f)
        Line Input #f, textLine
        If Left(textLine, 5) = "mode " Then found = Mid(textLine, 6)
        If Left(textLine, 14) = "fields_digest " Then carried = Mid(textLine, 15)
    Loop
    Close #f
    If found = "" Then Err.Raise PARITY_NOT_BUILT, "ParityHarness", "manifest.txt names no mode."
    held = FIELDS_DIGEST
    If found = "codec" Then held = STUB_FIELDS_DIGEST
    If found = "transform" Then held = STUB_FIELDS_DIGEST
    If carried <> held Then
        Err.Raise PARITY_OTHER_FIELDS, "ParityHarness", "manifest.txt was written for another field list: " & _
            "its digest is not the one this harness holds for mode " & found & "."
    End If
    ReadMode = found
End Function

' Mode codec: every number read is written back, so the two files must be equal.
Private Sub RunCodec(ByVal folderName As String)
    Dim v() As Double
    Dim n As Long
    Dim k As Long
    Dim f As Integer
    n = ParityCodec_ReadValues(folderName & "/values.txt", v)
    f = FreeFile
    Open folderName & "/echo.txt" For Output As #f
    Print #f, "count " & CStr(n)
    For k = 1 To n
        Print #f, ParityCodec_Encode(v(k))
    Next k
    Close #f
End Sub

' Mode transform: the stub kernel. The sum adds, in file order, each number smaller in
' size than 2^40, so it cannot overflow and its last bits depend on the order. The
' exponential is taken where the size is at most 700, and the logarithm where the
' number is not zero.
Private Sub RunTransform(ByVal folderName As String)
    Dim v() As Double
    Dim n As Long
    Dim k As Long
    Dim f As Integer
    Dim a As Double
    Dim total As Double
    Dim sumLimit As Double
    n = ParityCodec_ReadValues(folderName & "/values.txt", v)
    sumLimit = 1
    For k = 1 To SUM_LIMIT_DOUBLINGS
        sumLimit = sumLimit * 2
    Next k
    f = FreeFile
    Open folderName & "/actual.txt" For Output As #f
    For k = 1 To n
        a = Abs(v(k))
        Print #f, ParityCodec_LedgerLine(0, 0, k, FIELD_ECHO, v(k))
        Print #f, ParityCodec_LedgerLine(0, 0, k, FIELD_SQR, Sqr(a))
        If a > 0 Then Print #f, ParityCodec_LedgerLine(0, 0, k, FIELD_LOG, Log(a))
        If a <= EXP_LIMIT Then Print #f, ParityCodec_LedgerLine(0, 0, k, FIELD_EXP, Exp(v(k)))
        If a < sumLimit Then total = total + v(k)
    Next k
    Print #f, ParityCodec_LedgerLine(0, 0, 0, FIELD_SUM, total)
    Close #f
End Sub

' One input cell from its token: b, l 0|1, t <quoted text> or n and four integers.
Private Sub LoadToken(ByVal blockIndex As Long, ByVal r As Long, ByVal c As Long, ByVal token As String)
    Dim tokens() As String
    tokens = Split(token, " ")
    If token = "b" Then
        ' A blank cell stays blank.
    ElseIf token = "l 1" Then
        EngineInputs_PutFlag blockIndex, r, c, True
    ElseIf token = "l 0" Then
        EngineInputs_PutFlag blockIndex, r, c, False
    ElseIf Left(token, 2) = "t " Then
        EngineInputs_PutText blockIndex, r, c, ParityCodec_Unquote(Mid(token, 3))
    ElseIf Left(token, 2) = "n " And UBound(tokens) = 4 Then
        EngineInputs_PutNumber blockIndex, r, c, ParityCodec_FromTokens(tokens, 1)
    Else
        Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Not a cell token: " & token
    End If
End Sub

' The token of one cell of the typed store.
Private Function StoreToken(ByVal blockIndex As Long, ByVal r As Long, ByVal c As Long) As String
    Select Case EngineInputs_Kind(blockIndex, r, c)
        Case ENGINE_CELL_BLANK
            StoreToken = "b"
        Case ENGINE_CELL_NUMBER
            StoreToken = "n " & ParityCodec_Encode(EngineInputs_Number(blockIndex, r, c))
        Case ENGINE_CELL_TEXT
            StoreToken = "t " & ParityCodec_Quote(EngineInputs_Text(blockIndex, r, c))
        Case Else
            If EngineInputs_Flag(blockIndex, r, c) Then
                StoreToken = "l 1"
            Else
                StoreToken = "l 0"
            End If
    End Select
End Function

' Mode loader: every block is read into the typed store, then written back from it.
Private Sub RunLoader(ByVal folderName As String)
    Dim f As Integer
    Dim textLine As String
    Dim tokens() As String
    Dim blockIndex As Long
    Dim r As Long
    Dim c As Long
    EngineInputs_Clear
    f = FreeFile
    Open folderName & "/inputs.txt" For Input As #f
    Do While Not EOF(f)
        Line Input #f, textLine
        tokens = Split(textLine, " ")
        If UBound(tokens) <> 3 Then Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Not a block header: " & textLine
        If tokens(0) <> "block" Then Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Not a block header: " & textLine
        blockIndex = EngineInputs_AddBlock(tokens(1), ParityCodec_Whole(tokens(2)), ParityCodec_Whole(tokens(3)))
        For r = 1 To EngineInputs_RowTotal(blockIndex)
            For c = 1 To EngineInputs_ColumnTotal(blockIndex)
                Line Input #f, textLine
                LoadToken blockIndex, r, c, textLine
            Next c
        Next r
    Loop
    Close #f
    f = FreeFile
    Open folderName & "/inputs_echo.txt" For Output As #f
    For blockIndex = 1 To EngineInputs_BlockTotal()
        Print #f, "block " & EngineInputs_BlockLabel(blockIndex) & " " & CStr(EngineInputs_RowTotal(blockIndex)) & _
            " " & CStr(EngineInputs_ColumnTotal(blockIndex))
        For r = 1 To EngineInputs_RowTotal(blockIndex)
            For c = 1 To EngineInputs_ColumnTotal(blockIndex)
                Print #f, StoreToken(blockIndex, r, c)
            Next c
        Next r
    Next blockIndex
    Close #f
End Sub

' Run the mode the manifest names. A mode that is not built yet is an error, not a pass.
Private Sub RunMode(ByVal folderName As String)
    Dim modeName As String
    modeName = ReadMode(folderName)
    ParityCodec_Begin folderName
    If modeName = "codec" Then
        RunCodec folderName
    ElseIf modeName = "transform" Then
        RunTransform folderName
    ElseIf modeName = "loader" Then
        RunLoader folderName
    Else
        Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Parity mode " & modeName & " is not built yet."
    End If
    ParityCodec_End
End Sub

' Run in the given folder. Always leaves done.txt; error.txt names a failure.
Public Sub Parity_RunIn(ByVal folderName As String)
    Dim message As String
    On Error GoTo Failed
    WriteText folderName & "/started.txt", "started"
    RunMode folderName
    WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    WriteText folderName & "/error.txt", message
    WriteText folderName & "/done.txt", "failed"
End Sub

' Headless entry point: the folder comes from the environment.
Public Sub Parity_Run()
    Parity_RunIn Environ("ENGINE_PARITY_DIR")
End Sub
