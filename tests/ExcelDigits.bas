Option Explicit

' The Excel for Mac 17-digit measurement (tests/excel_digits_mac.py). A harness module of a
' throwaway test workbook: it is never packaged into the product. It needs ParityCodec.
'
' ExcelDigits_Measure and ExcelDigits_ReadBack take the session folder as their argument.
' Each runs under one error trap, writes <phase>-start.txt first (with what
' ThisWorkbook.PrecisionAsDisplayed says), <phase>-error.txt on a failure and
' <phase>-done.txt last ("done" or "failed"), and shows no dialog (port rule 17).
'
' Every number leaves this module through ParityCodec, as four integers. A back file has one
' line for each value, "index v sign high low exponent", or "index r number" when the host
' raised that error for the value, or "index t type" when a cell held no number (the type
' is what VarType gives: 0 for an empty cell).
'
'   M1   back_transport.txt   each value of values.txt, read and written by the exact codec;
'   M7   topword.txt          the top 32 bits of each value, by Put and Get as the codec
'                             reads them (its own TopBits is private);
'   M6   ends.txt             each line-end file as the raw pieces Line Input returns and
'                             as the lines ParityCodec_ReadLines returns; print-end.bin
'                             holds one line written by Print #;
'   M2   back_cells.txt       each value written to Scratch!A (one Range.Value2 of a block
'                             for each class, the edges cell by cell) and read back by one
'                             Range.Value2; fallback.txt names a class whose block the host
'                             refused and that was then written cell by cell;
'   M3   back_opened.txt      Written!A as the host read the exact text of the file;
'   M10  back_val.txt         Val of each line of decimal.txt;
'   M11  back_cdbl.txt        CDbl of each line of decimal.txt;
'   M5   back_reopened_written.txt, back_reopened_scratch.txt   both columns after the save
'                             and the reopening; Marker!A1 is then written, so the second
'                             save has something to save.

Private Const DIGITS_REFUSED As Long = 20720
Private Const DOUBLE_TYPE As Long = 5

Private mFolder As String
Private mTotal As Long
Private mValues() As Double
Private mRefused() As Long

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' Write the start file of a phase. Refuse a workbook that rounds its cells to what they display.
Private Sub StartPhase(ByVal phase As String)
    Dim asDisplayed As Boolean
    Dim raised As Long
    On Error Resume Next
    asDisplayed = ThisWorkbook.PrecisionAsDisplayed
    raised = Err.Number
    On Error GoTo 0
    If raised <> 0 Then
        WriteText mFolder & "/" & phase & "-start.txt", "PrecisionAsDisplayed unread " & CStr(raised)
    ElseIf asDisplayed Then
        WriteText mFolder & "/" & phase & "-start.txt", "PrecisionAsDisplayed 1"
        Err.Raise DIGITS_REFUSED, "ExcelDigits", "Set precision as displayed is on."
    Else
        WriteText mFolder & "/" & phase & "-start.txt", "PrecisionAsDisplayed 0"
    End If
End Sub

' One back-file line for a number: its exact text, or the error the codec raised for it.
Private Function ValueLine(ByVal k As Long, ByVal x As Double) As String
    Dim encoded As String
    Dim raised As Long
    On Error Resume Next
    encoded = ParityCodec_Encode(x)
    raised = Err.Number
    On Error GoTo 0
    If raised = 0 Then
        ValueLine = CStr(k) & " v " & encoded
    Else
        ValueLine = CStr(k) & " r " & CStr(raised)
    End If
End Function

' M1: every value as the codec read it, written back by the codec.
Private Sub Transport()
    Dim f As Integer
    Dim k As Long
    f = FreeFile
    Open mFolder & "/back_transport.txt" For Output As #f
    For k = 1 To mTotal
        Print #f, ValueLine(k, mValues(k))
    Next k
    Close #f
End Sub

' M7: the top 32 bits of every value, read as ParityCodec's TopBits reads them.
Private Sub TopWords()
    Dim scratch As Integer
    Dim f As Integer
    Dim k As Long
    Dim x As Double
    Dim topHalf As Long
    scratch = FreeFile
    Open mFolder & "/digits-scratch.bin" For Binary As #scratch
    f = FreeFile
    Open mFolder & "/topword.txt" For Output As #f
    For k = 1 To mTotal
        x = mValues(k)
        Put #scratch, 1, x
        Get #scratch, 5, topHalf
        Print #f, CStr(k) & " v " & CStr(topHalf)
    Next k
    Close #f
    Close #scratch
    Kill mFolder & "/digits-scratch.bin"
End Sub

' M6: each line-end file as Line Input's raw pieces and as ParityCodec_ReadLines' lines,
' and one line written by Print #.
Private Sub LineEnds()
    Dim endNames() As String
    Dim found() As String
    Dim piece As String
    Dim path As String
    Dim report As Integer
    Dim f As Integer
    Dim n As Long
    Dim k As Long
    Dim total As Long
    endNames = Split("lf cr crlf mixed nofinal", " ")
    report = FreeFile
    Open mFolder & "/ends.txt" For Output As #report
    For n = LBound(endNames) To UBound(endNames)
        path = mFolder & "/ends-" & endNames(n) & ".txt"
        f = FreeFile
        Open path For Input As #f
        k = 0
        Do While Not EOF(f)
            Line Input #f, piece
            k = k + 1
            Print #report, "piece " & endNames(n) & " " & CStr(k) & " " & CStr(Len(piece)) & " " & ParityCodec_Quote(piece)
        Loop
        Close #f
        total = ParityCodec_ReadLines(path, found)
        For k = 1 To total
            Print #report, "line " & endNames(n) & " " & CStr(k) & " " & ParityCodec_Quote(found(k))
        Next k
    Next n
    Close #report
    f = FreeFile
    Open mFolder & "/print-end.bin" For Output As #f
    Print #f, ParityCodec_LedgerLine(1, 0, 2026, 1, mValues(1))
    Close #f
End Sub

' Write the values first to last to column A in one assignment, as EngineWriter writes a
' ledger. Returns the error the host raised, or 0 when it took the block.
Private Function WriteBlock(ByVal target As Worksheet, ByVal first As Long, ByVal last As Long) As Long
    Dim block() As Variant
    Dim k As Long
    ReDim block(1 To last - first + 1, 1 To 1)
    For k = first To last
        block(k - first + 1, 1) = mValues(k)
    Next k
    On Error Resume Next
    target.Range("A" & CStr(first) & ":A" & CStr(last)).Value2 = block
    WriteBlock = Err.Number
    On Error GoTo 0
End Function

' Write one value to its cell of column A. Returns the error the host raised, or 0.
Private Function WriteCell(ByVal target As Worksheet, ByVal k As Long) As Long
    On Error Resume Next
    target.Cells(k, 1).Value2 = mValues(k)
    WriteCell = Err.Number
    On Error GoTo 0
End Function

' M2: write every value to Scratch!A, class by class. The edges go cell by cell; another
' class goes as one block, and cell by cell only when the host refuses the block.
Private Sub WriteScratch()
    Dim target As Worksheet
    Dim classLines() As String
    Dim words() As String
    Dim report As Integer
    Dim total As Long
    Dim c As Long
    Dim k As Long
    Dim first As Long
    Dim last As Long
    Dim raised As Long
    Set target = ThisWorkbook.Worksheets("Scratch")
    report = FreeFile
    Open mFolder & "/fallback.txt" For Output As #report
    total = ParityCodec_ReadLines(mFolder & "/classes.txt", classLines)
    For c = 1 To total
        words = Split(classLines(c), " ")
        If UBound(words) <> 3 Then Err.Raise DIGITS_REFUSED, "ExcelDigits", "Not a class line: " & classLines(c)
        first = ParityCodec_Whole(words(2))
        last = ParityCodec_Whole(words(3))
        If first < 1 Or last > mTotal Or last < first Then Err.Raise DIGITS_REFUSED, "ExcelDigits", "A class is out of range."
        raised = 1
        If words(1) <> "edge" Then
            raised = WriteBlock(target, first, last)
            If raised <> 0 Then Print #report, words(1) & " " & CStr(raised)
        End If
        If raised <> 0 Then
            For k = first To last
                mRefused(k) = WriteCell(target, k)
            Next k
        End If
    Next c
    Close #report
End Sub

' Read column A of a sheet with one Range.Value2 and write every cell to a back file.
Private Sub DumpColumn(ByVal sheetLabel As String, ByVal fileName As String, ByVal written As Boolean)
    Dim held As Variant
    Dim f As Integer
    Dim k As Long
    Dim x As Double
    held = ThisWorkbook.Worksheets(sheetLabel).Range("A1:A" & CStr(mTotal)).Value2
    f = FreeFile
    Open mFolder & "/" & fileName For Output As #f
    For k = 1 To mTotal
        If written And mRefused(k) <> 0 Then
            Print #f, CStr(k) & " r " & CStr(mRefused(k))
        ElseIf VarType(held(k, 1)) <> DOUBLE_TYPE Then
            Print #f, CStr(k) & " t " & CStr(VarType(held(k, 1)))
        Else
            x = held(k, 1)
            Print #f, ValueLine(k, x)
        End If
    Next k
    Close #f
End Sub

' One back-file line for a decimal text read by Val or by CDbl: the number, or the error raised.
Private Function ParsedLine(ByVal k As Long, ByVal decimalText As String, ByVal useVal As Boolean) As String
    Dim x As Double
    Dim raised As Long
    On Error Resume Next
    If useVal Then
        x = Val(decimalText)
    Else
        x = CDbl(decimalText)
    End If
    raised = Err.Number
    On Error GoTo 0
    If raised = 0 Then
        ParsedLine = ValueLine(k, x)
    Else
        ParsedLine = CStr(k) & " r " & CStr(raised)
    End If
End Function

' M10 and M11: Val and CDbl of the shortest exact decimal text of every value.
Private Sub Parsed()
    Dim decimals() As String
    Dim f As Integer
    Dim g As Integer
    Dim k As Long
    If ParityCodec_ReadLines(mFolder & "/decimal.txt", decimals) <> mTotal Then
        Err.Raise DIGITS_REFUSED, "ExcelDigits", "decimal.txt does not hold one line for each value."
    End If
    f = FreeFile
    Open mFolder & "/back_val.txt" For Output As #f
    g = FreeFile
    Open mFolder & "/back_cdbl.txt" For Output As #g
    For k = 1 To mTotal
        Print #f, ParsedLine(k, decimals(k), True)
        Print #g, ParsedLine(k, decimals(k), False)
    Next k
    Close #g
    Close #f
End Sub

' Run one phase on the folder under one error trap.
Private Sub RunPhase(ByVal folderName As String, ByVal phase As String)
    Dim message As String
    mFolder = folderName
    On Error GoTo Failed
    StartPhase phase
    ParityCodec_Begin mFolder
    mTotal = ParityCodec_ReadValues(mFolder & "/values.txt", mValues)
    ReDim mRefused(1 To mTotal)
    If phase = "measure" Then
        Transport
        TopWords
        LineEnds
        WriteScratch
        DumpColumn "Scratch", "back_cells.txt", True
        DumpColumn "Written", "back_opened.txt", False
        Parsed
    Else
        DumpColumn "Written", "back_reopened_written.txt", False
        DumpColumn "Scratch", "back_reopened_scratch.txt", False
        ThisWorkbook.Worksheets("Marker").Range("A1").Value2 = 1
    End If
    ParityCodec_End
    WriteText mFolder & "/" & phase & "-done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    WriteText mFolder & "/" & phase & "-error.txt", message
    WriteText mFolder & "/" & phase & "-done.txt", "failed"
End Sub

' Phase 1: the transport, the top words, the line ends, the cells in memory, the cells as
' opened, and Val and CDbl.
Public Sub ExcelDigits_Measure(ByVal folderName As String)
    RunPhase folderName, "measure"
End Sub

' Phase 3: both columns after the save and the reopening, then the marker cell.
Public Sub ExcelDigits_ReadBack(ByVal folderName As String)
    RunPhase folderName, "readback"
End Sub
