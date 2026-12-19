Option Explicit

' LibreOffice driver for the --calc route of tests/excel_digits_mac.py. This is LibreOffice
' Basic that uses the UNO API. It is not VBA, it is never packaged and it never runs in
' Excel, so it is not one of the modules the port-rule lint reads.
'
' Digits_Run takes its folder from EXCEL_DIGITS_DIR and one command from calc-command.txt
' there: "<workbook> <macro> <saved copy>". It opens the workbook hidden with its macros
' enabled, calls the macro of the workbook's own ExcelDigits module with the folder, saves a
' copy as a macro workbook and closes the workbook. With "-" for the macro it only opens
' and closes the workbook (the probe). It writes calc-started.txt first, calc-error.txt on
' a failure and calc-done.txt last, and shows no dialog.

Private mFolder As String
Private mDocument As Object

' Write one line of text to a new file.
Private Sub WriteText(ByVal path As String, ByVal content As String)
    Dim f As Integer
    f = FreeFile
    Open path For Output As #f
    Print #f, content
    Close #f
End Sub

' Open the workbook, call the macro, save the copy and close.
Private Sub RunCommand()
    Dim options(0 To 1) As New com.sun.star.beans.PropertyValue
    Dim store(0 To 0) As New com.sun.star.beans.PropertyValue
    Dim arguments(0 To 0) As Variant
    Dim outIndex() As Variant
    Dim outValues() As Variant
    Dim script As Object
    Dim words() As String
    Dim textLine As String
    Dim f As Integer
    Dim number As Long
    Dim reason As String
    f = FreeFile
    Open mFolder & "/calc-command.txt" For Input As #f
    Line Input #f, textLine
    Close #f
    words = Split(textLine, " ")
    options(0).Name = "Hidden"
    options(0).Value = True
    options(1).Name = "MacroExecutionMode"
    options(1).Value = 4
    mDocument = StarDesktop.loadComponentFromURL(ConvertToURL(mFolder & "/" & words(0)), "_blank", 0, options())
    If words(1) <> "-" Then
        script = mDocument.getScriptProvider().getScript("vnd.sun.star.script:VBAProject.ExcelDigits." & words(1) & _
            "?language=Basic&location=document")
        arguments(0) = mFolder
        ' A macro that handled an error of its own returns here with error 0 raised, so the
        ' call is trapped and only a real error number is passed on.
        On Error Resume Next
        script.invoke(arguments, outIndex, outValues)
        number = Err.Number
        reason = Err.Description
        On Error GoTo 0
        If number <> 0 Then Err.Raise number, "Digits", words(1) & ": " & reason
        store(0).Name = "FilterName"
        store(0).Value = "Calc MS Excel 2007 VBA XML"
        mDocument.storeToURL(ConvertToURL(mFolder & "/" & words(2)), store())
    End If
    mDocument.close(True)
End Sub

' Headless entry point: the folder comes from the environment.
Public Sub Digits_Run()
    Dim message As String
    mFolder = Environ("EXCEL_DIGITS_DIR")
    On Error GoTo Failed
    WriteText mFolder & "/calc-started.txt", "started"
    RunCommand
    WriteText mFolder & "/calc-done.txt", "done"
    Exit Sub
Failed:
    message = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Cleanup
Cleanup:
    On Error Resume Next
    Reset
    If Not IsNull(mDocument) Then mDocument.close(True)
    WriteText mFolder & "/calc-error.txt", message
    WriteText mFolder & "/calc-done.txt", "failed"
End Sub
