Option Explicit

' Entry points of the parity harness. Never packaged into the product workbook. Needs ParityCodec
' and no engine module: every name used here is declared in these two harness modules,
' so the codec and transform modes run where the engine is not installed.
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
' The modes loader and facts need the engine's modules, so they live in ParityLoader and
' ParityFacts and start at ParityLoader_Run and ParityFacts_Run; they are refused here. The
' modes base, audit, paths and full wait for the real kernel and are refused by name until then.

Private Const PARITY_NOT_BUILT As Long = 20702
Private Const PARITY_OTHER_FIELDS As Long = 20703
' The next two lines are written by tests/parity_fields.py: run it and paste its output
' here when a field list changes. A test fails while the lines differ.
Private Const FIELDS_DIGEST As String = "53a355c675e94306a26b08668fd943f660b58cd3673ea5667e31f34dc2534444"
Private Const STUB_FIELDS_DIGEST As String = "3008f8d9eae8e6e357571d3e629622282ed40b20f322d45d5a1d2c976d67b1aa"
Private Const FACT_FIELDS_DIGEST As String = "aea5f12ea9e6908d528fde0fa961f37bed9ca2a12ffb005d2d3435d1ed57df48"
Private Const FIELD_ECHO As Long = 1
Private Const FIELD_SQR As Long = 2
Private Const FIELD_LOG As Long = 3
Private Const FIELD_EXP As Long = 4
Private Const FIELD_SUM As Long = 5
Private Const SUM_LIMIT_DOUBLINGS As Long = 40
Private Const EXP_LIMIT As Long = 700

' Write one line of text to a new file. Public for ParityLoader.
Public Sub Parity_WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' The mode named in manifest.txt. The manifest must carry the digest of the field list
' this module holds for that mode: the stub list for codec and transform, the facts list
' for facts, the ledger list for every other mode. A manifest with another digest, or with none, is refused.
' Public for ParityLoader.
Public Function Parity_ReadMode(ByVal folderName As String) As String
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
    If found = "facts" Then held = FACT_FIELDS_DIGEST
    If carried <> held Then
        Err.Raise PARITY_OTHER_FIELDS, "ParityHarness", "manifest.txt was written for another field list: " & _
            "its digest is not the one this harness holds for mode " & found & "."
    End If
    Parity_ReadMode = found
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

' Run the mode the manifest names. A mode that is not built yet is an error, not a pass.
Private Sub RunMode(ByVal folderName As String)
    Dim modeName As String
    modeName = Parity_ReadMode(folderName)
    ParityCodec_Begin folderName
    If modeName = "codec" Then
        RunCodec folderName
    ElseIf modeName = "transform" Then
        RunTransform folderName
    ElseIf modeName = "loader" Then
        Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Parity mode loader starts at ParityLoader_Run, not here."
    ElseIf modeName = "facts" Then
        Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Parity mode facts starts at ParityFacts_Run, not here."
    Else
        Err.Raise PARITY_NOT_BUILT, "ParityHarness", "Parity mode " & modeName & " is not built yet."
    End If
    ParityCodec_End
End Sub

' Run in the given folder. Always leaves done.txt; error.txt names a failure.
Public Sub Parity_RunIn(ByVal folderName As String)
    Dim message As String
    On Error GoTo Failed
    Parity_WriteText folderName & "/started.txt", "started"
    RunMode folderName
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
Public Sub Parity_Run()
    Parity_RunIn Environ("ENGINE_PARITY_DIR")
End Sub
