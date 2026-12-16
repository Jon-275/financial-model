Option Explicit

' LibreOffice driver for the engine state tests. This is LibreOffice Basic that uses the
' UNO API. It is not VBA, it is never packaged, and it never runs in Excel, so it is not
' one of the modules the port-rule lint reads. tests/engine_state_calc.py installs it in
' a throwaway profile beside ParityCodec and starts State_Run with a macro:/// URL.
'
' State_Run opens the fixture workbook from ENGINE_STATE_DIR with its macros enabled and
' runs commands.txt, one command per line:
'   run <stage> <count>           call EngineTest_Run and log how the run ended;
'   call <macro>                  call a macro of EngineRunner that takes no argument;
'   set <sheet> <column> <row> <cell token>   type a value into a cell, then recalculate;
'   formula <sheet> <column> <row> <formula>  type a formula with no space into a cell,
'                                 then recalculate;
'   inputs <file>                 load the inputs with the sheet reader and write the
'                                 typed store in the exact transport;
'   cells <sheet> <column> <first row> <last row> <file>   write the numbers LibreOffice
'                                 holds in one column, in the exact transport;
'   save <file>                   save a copy as .xlsx for the test to read.
' It writes started.txt first, results.txt as it goes, error.txt on a failure and
' done.txt last, and shows no dialog.

Private mFolder As String
Private mDocument As Object
Private mProvider As Object

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' Add one line to results.txt.
Private Sub LogLine(ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open mFolder & "/results.txt" For Append As #f
    Print #f, content
    Close #f
End Sub

' Call a macro of the workbook's own VBA project and return what it returns.
Private Function CallEngine(ByVal moduleName As String, ByVal macroName As String, ByRef arguments() As Variant) As Variant
    Dim script As Object
    Dim outIndex() As Variant
    Dim outValues() As Variant
    Dim number As Long
    Dim reason As String
    script = mProvider.getScript("vnd.sun.star.script:VBAProject." & moduleName & "." & macroName & _
        "?language=Basic&location=document")
    ' A macro that handled an error of its own returns here with error 0 raised, so the
    ' call is trapped and only a real error number is passed on.
    On Error Resume Next
    CallEngine = script.invoke(arguments, outIndex, outValues)
    number = Err.Number
    reason = Err.Description
    On Error GoTo 0
    If number <> 0 Then Err.Raise number, "State", macroName & ": " & reason
End Function

' Type one value into a cell as a user would, then recalculate.
Private Sub SetCell(ByRef words() As String)
    Dim cell As Object
    cell = mDocument.Sheets.getByName(words(1)).getCellByPosition(CLng(words(2)) - 1, CLng(words(3)) - 1)
    Select Case words(4)
        Case "n"
            cell.setValue(ParityCodec_FromTokens(words, 5))
        Case "t"
            cell.setString(ParityCodec_Unquote(words(5)))
        Case "b"
            cell.clearContents(1 + 2 + 4 + 16)
        Case Else
            Err.Raise 20820, "State", "Not a cell token: " & words(4)
    End Select
    mDocument.calculateAll()
End Sub

' Type one formula into a cell as a user would, then recalculate.
Private Sub SetFormula(ByRef words() As String)
    Dim cell As Object
    If UBound(words) <> 4 Then Err.Raise 20820, "State", "A formula command takes a formula with no space."
    cell = mDocument.Sheets.getByName(words(1)).getCellByPosition(CLng(words(2)) - 1, CLng(words(3)) - 1)
    cell.setFormula(words(4))
    mDocument.calculateAll()
End Sub

' Load the inputs with the sheet reader and write the typed store in the exact transport.
Private Sub DumpInputs(ByVal fileName As String)
    Dim none() As Variant
    Dim place(0 To 2) As Variant
    Dim one(0 To 0) As Variant
    Dim f As Integer
    Dim blockIndex As Long
    Dim r As Long
    Dim c As Long
    Dim held As Long
    Dim token As String
    CallEngine "EngineSheetRead", "EngineSheetRead_Load", none
    f = FreeFile
    Open mFolder & "/" & fileName For Output As #f
    For blockIndex = 1 To CallEngine("EngineInputs", "EngineInputs_BlockTotal", none)
        one(0) = blockIndex
        Print #f, "block " & CallEngine("EngineInputs", "EngineInputs_BlockLabel", one) & " " & _
            CStr(CallEngine("EngineInputs", "EngineInputs_RowTotal", one)) & " " & _
            CStr(CallEngine("EngineInputs", "EngineInputs_ColumnTotal", one))
        For r = 1 To CallEngine("EngineInputs", "EngineInputs_RowTotal", one)
            For c = 1 To CallEngine("EngineInputs", "EngineInputs_ColumnTotal", one)
                place(0) = blockIndex
                place(1) = r
                place(2) = c
                held = CallEngine("EngineInputs", "EngineInputs_Kind", place)
                Select Case held
                    Case 0
                        token = "b"
                    Case 1
                        token = "n " & ParityCodec_Encode(CallEngine("EngineInputs", "EngineInputs_Number", place))
                    Case 2
                        token = "t " & ParityCodec_Quote(CallEngine("EngineInputs", "EngineInputs_Text", place))
                    Case Else
                        If CallEngine("EngineInputs", "EngineInputs_Flag", place) Then
                            token = "l 1"
                        Else
                            token = "l 0"
                        End If
                End Select
                Print #f, token
            Next c
        Next r
    Next blockIndex
    Close #f
End Sub

' Write the numbers LibreOffice holds in one column of cells, in the exact transport.
Private Sub DumpCells(ByRef words() As String)
    Dim sheet As Object
    Dim f As Integer
    Dim r As Long
    sheet = mDocument.Sheets.getByName(words(1))
    f = FreeFile
    Open mFolder & "/" & words(5) For Output As #f
    Print #f, "count " & CStr(CLng(words(4)) - CLng(words(3)) + 1)
    For r = CLng(words(3)) To CLng(words(4))
        Print #f, ParityCodec_Encode(sheet.getCellByPosition(CLng(words(2)) - 1, r - 1).getValue())
    Next r
    Close #f
End Sub

' Save a copy of the workbook as .xlsx.
Private Sub SaveCopy(ByVal fileName As String)
    Dim options(0 To 0) As New com.sun.star.beans.PropertyValue
    options(0).Name = "FilterName"
    options(0).Value = "Calc MS Excel 2007 XML"
    mDocument.storeToURL(ConvertToURL(mFolder & "/" & fileName), options())
End Sub

' Run one command line.
Private Sub RunCommand(ByVal textLine As String)
    Dim words() As String
    Dim none() As Variant
    Dim pair(0 To 1) As Variant
    words = Split(textLine, " ")
    Select Case words(0)
        Case "run"
            pair(0) = CLng(words(1))
            pair(1) = CLng(words(2))
            CallEngine "EngineRunner", "EngineTest_Run", pair
            LogLine textLine & " -> " & CallEngine("EngineRunner", "EngineRunner_LastOutcome", none)
        Case "call"
            CallEngine "EngineRunner", words(1), none
            LogLine textLine & " -> " & CallEngine("EngineRunner", "EngineRunner_LastOutcome", none)
        Case "set"
            SetCell words
        Case "formula"
            SetFormula words
        Case "inputs"
            DumpInputs words(1)
        Case "cells"
            DumpCells words
        Case "save"
            SaveCopy words(1)
            LogLine textLine & " -> automatic calculation " & CStr(mDocument.isAutomaticCalculationEnabled())
        Case Else
            Err.Raise 20820, "State", "Unknown command: " & textLine
    End Select
End Sub

' Open the workbook with its macros enabled and run every command.
Private Sub RunCommands()
    Dim options(0 To 1) As New com.sun.star.beans.PropertyValue
    Dim f As Integer
    Dim textLine As String
    Dim lines() As String
    Dim total As Long
    Dim k As Long
    f = FreeFile
    Open mFolder & "/commands.txt" For Input As #f
    Do While Not EOF(f)
        Line Input #f, textLine
        total = total + 1
        ReDim Preserve lines(1 To total)
        lines(total) = textLine
    Loop
    Close #f
    options(0).Name = "Hidden"
    options(0).Value = True
    options(1).Name = "MacroExecutionMode"
    options(1).Value = 4
    mDocument = StarDesktop.loadComponentFromURL(ConvertToURL(mFolder & "/" & lines(1)), "_blank", 0, options())
    mProvider = mDocument.getScriptProvider()
    ParityCodec_Begin mFolder
    For k = 2 To total
        RunCommand lines(k)
    Next k
    ParityCodec_End
    mDocument.close(True)
End Sub

' Headless entry point: the folder comes from the environment.
Public Sub State_Run()
    Dim message As String
    mFolder = Environ("ENGINE_STATE_DIR")
    On Error GoTo Failed
    WriteText mFolder & "/started.txt", "started"
    RunCommands
    WriteText mFolder & "/done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    ParityCodec_End
    If Not IsNull(mDocument) Then mDocument.close(True)
    WriteText mFolder & "/error.txt", message
    WriteText mFolder & "/done.txt", "failed"
End Sub
