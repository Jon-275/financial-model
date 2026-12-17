Option Explicit

' The loader mode of the parity harness. Never packaged into the product workbook. Needs ParityCodec
' and ParityHarness, and the engine's kernel modules EngineTypes and EngineInputs, so it
' is installed only where those are. It is a module of its own so that ParityHarness
' names nothing of the engine and still compiles without it.
'
' ParityLoader_Run takes its folder from the ENGINE_PARITY_DIR environment variable
' (headless LibreOffice in CI). ParityLoader_RunIn takes it as an argument (the Mac
' route). Both follow the rules of Parity_RunIn: started.txt first, every run-time error
' trapped, error.txt on a failure, done.txt last ("done" or "failed"), and no dialog
' (port rule 17). The manifest must name the mode loader and carry the digest
' ParityHarness holds for the ledger field list.
'
'   loader     read inputs.txt into the typed store of EngineInputs and write the store
'              back to inputs_echo.txt, so the two files must be equal.

Private Const PARITY_LOADER_REFUSED As Long = 20704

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
        Err.Raise PARITY_LOADER_REFUSED, "ParityLoader", "Not a cell token: " & token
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

' Read a file of input blocks into the typed store of EngineInputs, replacing what it held.
' Public for ParityFacts. It traps no error: its callers run under an entry point's trap.
Public Sub ParityLoader_ReadBlocks(ByVal path As String)
    Dim lines() As String
    Dim total As Long
    Dim k As Long
    Dim tokens() As String
    Dim blockIndex As Long
    Dim r As Long
    Dim c As Long
    EngineInputs_Clear
    total = ParityCodec_ReadLines(path, lines)
    k = 1
    Do While k <= total
        tokens = Split(lines(k), " ")
        If UBound(tokens) <> 3 Then Err.Raise PARITY_LOADER_REFUSED, "ParityLoader", "Not a block header: " & lines(k)
        If tokens(0) <> "block" Then Err.Raise PARITY_LOADER_REFUSED, "ParityLoader", "Not a block header: " & lines(k)
        blockIndex = EngineInputs_AddBlock(tokens(1), ParityCodec_Whole(tokens(2)), ParityCodec_Whole(tokens(3)))
        k = k + 1
        For r = 1 To EngineInputs_RowTotal(blockIndex)
            For c = 1 To EngineInputs_ColumnTotal(blockIndex)
                If k > total Then Err.Raise PARITY_LOADER_REFUSED, "ParityLoader", "The block " & tokens(1) & " ends early."
                LoadToken blockIndex, r, c, lines(k)
                k = k + 1
            Next c
        Next r
    Loop
End Sub

' Mode loader: every block is read into the typed store, then written back from it.
Private Sub RunLoader(ByVal folderName As String)
    Dim f As Integer
    Dim blockIndex As Long
    Dim r As Long
    Dim c As Long
    ParityLoader_ReadBlocks folderName & "/inputs.txt"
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

' Run the loader in the given folder. Always leaves done.txt; error.txt names a failure.
Public Sub ParityLoader_RunIn(ByVal folderName As String)
    Dim message As String
    Dim modeName As String
    On Error GoTo Failed
    Parity_WriteText folderName & "/started.txt", "started"
    modeName = Parity_ReadMode(folderName)
    If modeName <> "loader" Then
        Err.Raise PARITY_LOADER_REFUSED, "ParityLoader", "ParityLoader_Run runs the mode loader only, not " & modeName & "."
    End If
    ParityCodec_Begin folderName
    RunLoader folderName
    ParityCodec_End
    Parity_WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    Parity_WriteText folderName & "/error.txt", message
    Parity_WriteText folderName & "/done.txt", "failed"
End Sub

' Headless entry point: the folder comes from the environment.
Public Sub ParityLoader_Run()
    ParityLoader_RunIn Environ("ENGINE_PARITY_DIR")
End Sub
