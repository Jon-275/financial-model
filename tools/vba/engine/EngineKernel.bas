Attribute VB_Name = "EngineKernel"
Option Explicit

' STUB kernel. It holds no financial rule. It exists so the Runner, the Writer and the
' sheet reader can be proven before the real kernel arrives: every value it returns is a
' whole number built from the loaded inputs, so a test knows every cell in advance.
' tests/engine_fixture_workbook.py holds the same arithmetic in Python.

' The seed: each plan number rounded down, a true flag as one, added in block order.
Public Function EngineKernel_Seed() As Double
    Dim total As Double
    Dim r As Long
    Dim c As Long
    Dim held As Long
    For r = 1 To EngineInputs_RowTotal(ENGINE_BLOCK_PLAN)
        For c = 1 To EngineInputs_ColumnTotal(ENGINE_BLOCK_PLAN)
            held = EngineInputs_Kind(ENGINE_BLOCK_PLAN, r, c)
            If held = ENGINE_CELL_NUMBER Then
                total = total + Int(EngineInputs_Number(ENGINE_BLOCK_PLAN, r, c))
            ElseIf held = ENGINE_CELL_FLAG Then
                If EngineInputs_Flag(ENGINE_BLOCK_PLAN, r, c) Then total = total + 1
            End If
        Next c
    Next r
    EngineKernel_Seed = total
End Function

' A whole number from one input cell, between the limits. Anything else is refused.
Private Function WholeInput(ByVal blockIndex As Long, ByVal r As Long, ByVal lowest As Long, _
                            ByVal highest As Long, ByVal reason As String) As Long
    Dim x As Double
    Dim allowed As Boolean
    If EngineInputs_Kind(blockIndex, r, 1) = ENGINE_CELL_NUMBER Then
        x = EngineInputs_Number(blockIndex, r, 1)
        If x >= lowest Then
            If x <= highest Then allowed = (x = Int(x))
        End If
    End If
    If Not allowed Then Err.Raise ENGINE_ERROR, "EngineKernel", reason
    WholeInput = CLng(x)
End Function

' How many market paths the inputs ask for, at most the capacity of the result area.
Public Function EngineKernel_PathTotal(ByVal capacity As Long) As Long
    EngineKernel_PathTotal = WholeInput(ENGINE_BLOCK_MARKET, 1, 1, capacity, _
                                        "Enter a whole number of market paths that fits the result area.")
End Function

' The path the inputs ask to view, among the paths of the batch.
Public Function EngineKernel_ViewPath(ByVal pathTotal As Long) As Long
    EngineKernel_ViewPath = WholeInput(ENGINE_BLOCK_VIEW, 1, 1, pathTotal, _
                                       "Enter the number of a calculated market path to view.")
End Function

' Fill one ledger for one path (the base plan is path 0) with known whole numbers.
Public Sub EngineKernel_FillLedger(ByVal ledgerIndex As Long, ByVal pathIndex As Long, ByVal rowTotal As Long, _
                                   ByVal columnTotal As Long, ByRef grid() As Double)
    Dim origin As Double
    Dim r As Long
    Dim c As Long
    origin = EngineKernel_Seed() + CDbl(ledgerIndex) * 100000# + CDbl(pathIndex) * 1000#
    ReDim grid(1 To rowTotal, 1 To columnTotal)
    For r = 1 To rowTotal
        For c = 1 To columnTotal
            grid(r, c) = origin + CDbl(r) * 10# + CDbl(c)
        Next c
    Next r
End Sub

' Run one market path and return how it ended. The summary holds the path number, its
' ending figure, how it ended and the size of the batch. The stub has no rule that can
' fail, so a path needs review only when the caller names it.
Public Function EngineKernel_RunPath(ByVal pathIndex As Long, ByVal pathTotal As Long, ByVal reviewPath As Long, _
                                     ByRef summary() As Double) As Long
    Dim ended As Long
    ended = ENGINE_PATH_POSTED
    If pathIndex = reviewPath Then ended = ENGINE_PATH_REVIEW
    ReDim summary(1 To ENGINE_PATH_FIELDS)
    summary(1) = pathIndex
    summary(2) = EngineKernel_Seed() + EngineInputs_Number(ENGINE_BLOCK_MARKET, 2, 1) + CDbl(pathIndex) * 7#
    summary(3) = ended
    summary(4) = pathTotal
    EngineKernel_RunPath = ended
End Function
