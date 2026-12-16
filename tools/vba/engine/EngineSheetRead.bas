Attribute VB_Name = "EngineSheetRead"
Option Explicit

' The sheet reader. Excel only: this is the one module that reads the workbook.
'
' Each input block is read with one Range.Value2 and copied cell by cell into the typed
' store of EngineInputs, so the kernel never holds a Variant (port rules 2 and 15). The
' live context is one text cell that the workbook's own formulas build; nothing here
' turns a number into text (port rule 16). This module assigns no cell.

' Stop with the engine's error number and a plain reason.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EngineSheetRead", reason
End Sub

' The one continuous area a workbook name refers to. A missing name is refused.
Public Function EngineSheetRead_Area(ByVal areaLabel As String) As Range
    Dim found As Range
    On Error GoTo Missing
    Set found = ThisWorkbook.Names(areaLabel).RefersToRange
    On Error GoTo 0
    If InStr(found.Address, ",") > 0 Then Refuse "The engine name " & areaLabel & " must refer to one continuous area."
    Set EngineSheetRead_Area = found
    Exit Function
Missing:
    Resume Refused
Refused:
    On Error GoTo 0
    Refuse "A required engine name is missing: " & areaLabel & ". Use the current workbook release."
End Function

' The text one named cell holds. A blank, a number or a calculation error is refused.
Public Function EngineSheetRead_Text(ByVal areaLabel As String) As String
    Dim held As Variant
    held = EngineSheetRead_Area(areaLabel).Value2
    If IsArray(held) Then Refuse "The engine name " & areaLabel & " must refer to one cell."
    If IsError(held) Then Refuse "The cell " & areaLabel & " holds a calculation error."
    If VarType(held) <> vbString Then Refuse "The cell " & areaLabel & " holds no text."
    EngineSheetRead_Text = held
End Function

' The live context: one text for every driving input and the engine version.
Public Function EngineSheetRead_LiveContext() As String
    Dim context As String
    context = EngineSheetRead_Text("Engine_LiveContext")
    If Len(context) = 0 Then Refuse "The live context is empty."
    EngineSheetRead_LiveContext = context
End Function

' The status the workbook's formula shows for the base result or the market batch.
Public Function EngineSheetRead_Status(ByVal runKind As Long) As String
    If runKind = ENGINE_RUN_BASE Then
        EngineSheetRead_Status = EngineSheetRead_Text("Engine_BaseStatus")
    Else
        EngineSheetRead_Status = EngineSheetRead_Text("Engine_MarketStatus")
    End If
End Function

' The label of one input block. Its range is named Engine_In_<label>.
Private Function BlockTitle(ByVal blockIndex As Long) As String
    Select Case blockIndex
        Case ENGINE_BLOCK_PLAN
            BlockTitle = "Plan"
        Case ENGINE_BLOCK_MARKET
            BlockTitle = "Market"
        Case ENGINE_BLOCK_VIEW
            BlockTitle = "View"
        Case ENGINE_BLOCK_SAMPLES
            BlockTitle = "Samples"
        Case Else
            Refuse "No such input block."
    End Select
End Function

' Copy one cell into the typed store as the type the cell holds.
Private Sub LoadCell(ByVal blockIndex As Long, ByVal r As Long, ByVal c As Long, ByVal held As Variant)
    If IsError(held) Then Refuse "An input cell holds a calculation error."
    Select Case VarType(held)
        Case vbEmpty
            ' A blank cell stays blank.
        Case vbDouble
            EngineInputs_PutNumber blockIndex, r, c, held
        Case vbString
            EngineInputs_PutText blockIndex, r, c, held
        Case vbBoolean
            EngineInputs_PutFlag blockIndex, r, c, held
        Case Else
            Refuse "An input cell holds a value that is not a number, a text or a logical value."
    End Select
End Sub

' Read one block with one Range.Value2 and copy it into the typed store.
Private Sub LoadBlock(ByVal blockLabel As String)
    Dim held As Variant
    Dim blockIndex As Long
    Dim rowTotal As Long
    Dim columnTotal As Long
    Dim r As Long
    Dim c As Long
    held = EngineSheetRead_Area("Engine_In_" & blockLabel).Value2
    If Not IsArray(held) Then
        blockIndex = EngineInputs_AddBlock(blockLabel, 1, 1)
        LoadCell blockIndex, 1, 1, held
        Exit Sub
    End If
    rowTotal = UBound(held, 1)
    columnTotal = UBound(held, 2)
    blockIndex = EngineInputs_AddBlock(blockLabel, rowTotal, columnTotal)
    For r = 1 To rowTotal
        For c = 1 To columnTotal
            LoadCell blockIndex, r, c, held(r, c)
        Next c
    Next r
End Sub

' Load every input block into the typed store and return the live context they belong to.
' The workbook's version cell must equal this engine's version.
Public Function EngineSheetRead_Load() As String
    Dim blockIndex As Long
    If StrComp(EngineSheetRead_Text("Engine_Version"), ENGINE_VERSION, vbBinaryCompare) <> 0 Then
        Refuse "The workbook's engine version does not match its macros. Use the workbook and macros from the same release."
    End If
    EngineInputs_Clear
    For blockIndex = 1 To ENGINE_BLOCK_TOTAL
        LoadBlock BlockTitle(blockIndex)
    Next blockIndex
    EngineSheetRead_Load = EngineSheetRead_LiveContext()
End Function
