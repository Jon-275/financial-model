Option Explicit

' Entry points of the parity harness. Never packaged into a workbook. Needs ParityCodec.
'
' Parity_Run takes its folder from the ENGINE_PARITY_DIR environment variable (headless
' LibreOffice in CI). Parity_RunIn takes it as an argument (the Mac route). Both read the
' mode from manifest.txt in that folder, write started.txt first, trap every run-time
' error, write error.txt on a failure and always write done.txt last ("done" or
' "failed"). Neither shows a dialog (port rule 17). A compile error in any module stops
' the run before any handler exists: no started.txt appears, and the Python runner
' reports that as a failure at its start limit.
'
' Modes built so far:
'   codec      read values.txt and write the same numbers to echo.txt;
'   transform  a stub kernel: read values.txt and write to actual.txt each number, its
'              square root, logarithm and exponential, and a running sum in file order.
' The modes loader, base, audit, paths and full wait for the engine modules and are
' refused by name until then.

Private Const PARITY_NOT_BUILT As Long = 20702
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

' The mode named in manifest.txt.
Private Function ReadMode(ByVal folderName As String) As String
    Dim f As Integer
    Dim textLine As String
    Dim found As String
    f = FreeFile
    Open folderName & "/manifest.txt" For Input As #f
    Do While Not EOF(f)
        Line Input #f, textLine
        If Left(textLine, 5) = "mode " Then found = Mid(textLine, 6)
    Loop
    Close #f
    If found = "" Then Err.Raise PARITY_NOT_BUILT, "ParityHarness", "manifest.txt names no mode."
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

' Run the mode the manifest names. A mode that is not built yet is an error, not a pass.
Private Sub RunMode(ByVal folderName As String)
    Dim modeName As String
    modeName = ReadMode(folderName)
    ParityCodec_Begin folderName
    If modeName = "codec" Then
        RunCodec folderName
    ElseIf modeName = "transform" Then
        RunTransform folderName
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
