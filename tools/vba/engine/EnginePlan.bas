Attribute VB_Name = "EnginePlan"
Option Explicit

' The plan's input blocks as typed arrays. Kernel code: it touches no sheet and no file.
'
' EnginePlan_Load copies the blocks of the typed store (EngineInputs) into arrays once, in
' the load order of contracts/engine_facts.json: Plan, Law, Mix, OneOffs, Rules, Market,
' View, Samples. Market and View are checked for their place and not read: no fact uses
' them. A plan with confirmed payroll has a ninth block, Payroll, one row a confirmed year
' (tests/engine_fixture.payroll_block writes it); without it the plan has no confirmed
' payroll. The facts read the plan through the procedures here, which port the readers of
' tools/risk_engine/facts.py:
'
'   EnginePlan_Number   facts._number: an entered number; text, a logical value or a blank
'                       is refused, never read as zero;
'   EnginePlan_Has      "row in inputs.values": the cell is not blank. An absent Inputs row
'                       and a row that holds None are both blank, and the rule dated_history
'                       is the one place where the facts read the presence of a blank row;
'   EnginePlan_IsText   "inputs.values.get(row) == text", by a binary comparison;
'   EnginePlan_Law      facts._law: a numeric law literal, or a computed law cell once
'                       EnginePolicy_LawCells has put it in place.
'
' The payroll readers give a receipt's values as annual_payroll.AnnualPay.from_quote reads
' them: EnginePlan_PayrollHas is "is not None", EnginePlan_PayrollWhole a whole number of
' cents (or a year, or an age), EnginePlan_PayrollFlag whether a spouse, a workplace plan or
' a health savings account is there, and EnginePlan_PayrollIsText a text comparison.
'
' The Law block holds numbers only: the tax table's labels are blank here. A presence test
' on a law cell therefore sees only its numbers. No fact reads a label.

Private Const BLOCK_PLAN As Long = 1
Private Const BLOCK_LAW As Long = 2
Private Const BLOCK_MIX As Long = 3
Private Const BLOCK_ONEOFFS As Long = 4
Private Const BLOCK_RULES As Long = 5
Private Const BLOCK_MARKET As Long = 6
Private Const BLOCK_VIEW As Long = 7
Private Const BLOCK_SAMPLES As Long = 8
Private Const BLOCK_PAYROLL As Long = 9
Private Const BLOCK_TOTAL As Long = 8
Private Const BINARY_COMPARE As Long = 0
Private Const LONG_LIMIT As Long = 2147483647

Private mLoaded As Boolean
Private mPlanKind(1 To 141) As Long
Private mPlanNumber(1 To 141) As Double
Private mPlanText(1 To 141) As String
Private mLawHeld(1 To 265, 1 To 8) As Boolean
Private mLaw(1 To 265, 1 To 8) As Double
Private mAssetTotal As Long
Private mMix() As Double
Private mOneOffTotal As Long
Private mOneOffYear() As Double
Private mOneOffAmount() As Double
Private mRule(1 To 4) As Boolean
Private mSampleTotal As Long
Private mSample() As Double
Private mPayrollTotal As Long
Private mPayrollKind() As Long
Private mPayrollNumber() As Double
Private mPayrollText() As String

' Stop with the engine's error number and a plain reason.
' Python: the ValueError engine_fixture.load_blocks and facts._number raise.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EnginePlan", reason
End Sub

' Check that block k of the store carries its name, and return its index.
' Python: the block order and names engine_fixture.load_blocks checks.
Private Function BlockAt(ByVal k As Long, ByVal blockName As String) As Long
    If EngineInputs_BlockTotal() < BLOCK_TOTAL Then Refuse "The plan needs its eight input blocks."
    If StrComp(EngineInputs_BlockLabel(k), blockName, BINARY_COMPARE) <> 0 Then
        Refuse "The input blocks are not in their load order."
    End If
    BlockAt = k
End Function

' Copy the Plan block: Inputs rows 1 to 141, one cell a row, each kept as its own type.
' Python: engine_fixture.load_blocks, the Plan block into PlanInputs.values.
Private Sub LoadPlan()
    Dim b As Long
    Dim r As Long
    b = BlockAt(BLOCK_PLAN, "Plan")
    If EngineInputs_RowTotal(b) <> PLAN_ROW_TOTAL Then Refuse "The Plan block must be 141 rows."
    If EngineInputs_ColumnTotal(b) <> 1 Then Refuse "The Plan block must be one column."
    For r = 1 To PLAN_ROW_TOTAL
        mPlanKind(r) = EngineInputs_Kind(b, r, 1)
        mPlanNumber(r) = 0
        mPlanText(r) = ""
        If mPlanKind(r) = ENGINE_CELL_NUMBER Then mPlanNumber(r) = EngineInputs_Number(b, r, 1)
        If mPlanKind(r) = ENGINE_CELL_TEXT Then mPlanText(r) = EngineInputs_Text(b, r, 1)
    Next r
End Sub

' Copy the Law block: rows 1 to 265 by columns A to H, numbers and blanks only.
' Python: engine_fixture.load_blocks, the Law block into PlanInputs.law.
Private Sub LoadLaw()
    Dim b As Long
    Dim r As Long
    Dim c As Long
    Dim kind As Long
    b = BlockAt(BLOCK_LAW, "Law")
    If EngineInputs_RowTotal(b) <> LAW_ROW_TOTAL Then Refuse "The Law block must be 265 rows."
    If EngineInputs_ColumnTotal(b) <> LAW_COLUMN_TOTAL Then Refuse "The Law block must be eight columns."
    For r = 1 To LAW_ROW_TOTAL
        For c = 1 To LAW_COLUMN_TOTAL
            kind = EngineInputs_Kind(b, r, c)
            mLawHeld(r, c) = False
            mLaw(r, c) = 0
            If kind = ENGINE_CELL_NUMBER Then
                mLawHeld(r, c) = True
                mLaw(r, c) = EngineInputs_Number(b, r, c)
            ElseIf kind <> ENGINE_CELL_BLANK Then
                Refuse "The Law block holds numbers and blanks only."
            End If
        Next c
    Next r
End Sub

' Copy the Mix block: a row of asset names, then 12 + assets rows of numbers, one column an asset.
' Python: engine_fixture.load_blocks, the Mix block into PlanInputs.mix.
Private Sub LoadMix()
    Dim b As Long
    Dim r As Long
    Dim c As Long
    b = BlockAt(BLOCK_MIX, "Mix")
    mAssetTotal = EngineInputs_ColumnTotal(b)
    If EngineInputs_RowTotal(b) <> MIX_FIXED_ROWS + mAssetTotal Then
        Refuse "The Mix block must be 13 rows and one more for each asset."
    End If
    ReDim mMix(1 To MIX_FIXED_ROWS + mAssetTotal, 1 To mAssetTotal)
    For c = 1 To mAssetTotal
        If EngineInputs_Kind(b, MIX_ROW_ASSET_NAMES, c) <> ENGINE_CELL_TEXT Then Refuse "An asset name is text."
        For r = MIX_ROW_MEANS To MIX_FIXED_ROWS + mAssetTotal
            mMix(r, c) = EngineInputs_Number(b, r, c)
        Next r
    Next c
End Sub

' Copy the OneOffs block: one (year, amount) row an expense in year order, or one blank row for none.
' Python: engine_fixture.load_blocks, the OneOffs block into PlanInputs.one_offs.
Private Sub LoadOneOffs()
    Dim b As Long
    Dim r As Long
    Dim rowTotal As Long
    b = BlockAt(BLOCK_ONEOFFS, "OneOffs")
    rowTotal = EngineInputs_RowTotal(b)
    If EngineInputs_ColumnTotal(b) <> 2 Then Refuse "The OneOffs block must be two columns."
    mOneOffTotal = 0
    If rowTotal = 1 Then
        If EngineInputs_Kind(b, 1, ONEOFF_COLUMN_YEAR) = ENGINE_CELL_BLANK Then
            If EngineInputs_Kind(b, 1, ONEOFF_COLUMN_AMOUNT) = ENGINE_CELL_BLANK Then Exit Sub
        End If
    End If
    ReDim mOneOffYear(1 To rowTotal)
    ReDim mOneOffAmount(1 To rowTotal)
    For r = 1 To rowTotal
        mOneOffYear(r) = EngineInputs_Number(b, r, ONEOFF_COLUMN_YEAR)
        mOneOffAmount(r) = EngineInputs_Number(b, r, ONEOFF_COLUMN_AMOUNT)
        If EnginePlan_Whole(mOneOffYear(r)) <> mOneOffYear(r) Then Refuse "A one-time expense year is a whole number."
        If r > 1 Then
            If mOneOffYear(r) <= mOneOffYear(r - 1) Then Refuse "One-time expenses must be in year order, no year twice."
        End If
    Next r
    mOneOffTotal = rowTotal
End Sub

' Copy the Rules block: four logical values.
' Python: engine_fixture.load_blocks, the Rules block into PlanInputs.conventions.
Private Sub LoadRules()
    Dim b As Long
    Dim r As Long
    b = BlockAt(BLOCK_RULES, "Rules")
    If EngineInputs_RowTotal(b) <> RULE_TOTAL Then Refuse "The Rules block must be four rows."
    If EngineInputs_ColumnTotal(b) <> 1 Then Refuse "The Rules block must be one column."
    For r = 1 To RULE_TOTAL
        mRule(r) = EngineInputs_Flag(b, r, 1)
    Next r
End Sub

' Copy the Samples block: one inflation rate a plan year of the path the View block names.
' Python: engine_fixture.load_blocks, the Samples block as the inflation argument of facts.plan_facts.
Private Sub LoadSamples()
    Dim b As Long
    Dim r As Long
    b = BlockAt(BLOCK_SAMPLES, "Samples")
    If EngineInputs_ColumnTotal(b) <> 1 Then Refuse "The Samples block must be one column."
    mSampleTotal = EngineInputs_RowTotal(b)
    ReDim mSample(1 To mSampleTotal)
    For r = 1 To mSampleTotal
        mSample(r) = EngineInputs_Number(b, r, 1)
    Next r
End Sub

' Copy the Payroll block when the plan has one: each cell kept as its own type, a logical value
' as 1 or 0. The years must be whole and ascend, as the rows engine_fixture.payroll_block writes do,
' and every row must name the state of the first: the block's one state is the plan's, as Python
' passes one state for every receipt.
' Python: engine_fixture.payroll_quotes, which reads the block back and refuses the same two things.
Private Sub LoadPayroll()
    Dim b As Long
    Dim r As Long
    Dim c As Long
    mPayrollTotal = 0
    If EngineInputs_BlockTotal() = BLOCK_TOTAL Then Exit Sub
    b = BlockAt(BLOCK_PAYROLL, "Payroll")
    If EngineInputs_ColumnTotal(b) <> PAYROLL_COLUMN_TOTAL Then Refuse "The Payroll block must be 35 columns."
    mPayrollTotal = EngineInputs_RowTotal(b)
    ReDim mPayrollKind(1 To mPayrollTotal, 1 To PAYROLL_COLUMN_TOTAL)
    ReDim mPayrollNumber(1 To mPayrollTotal, 1 To PAYROLL_COLUMN_TOTAL)
    ReDim mPayrollText(1 To mPayrollTotal, 1 To PAYROLL_COLUMN_TOTAL)
    For r = 1 To mPayrollTotal
        For c = 1 To PAYROLL_COLUMN_TOTAL
            mPayrollKind(r, c) = EngineInputs_Kind(b, r, c)
            mPayrollNumber(r, c) = 0
            mPayrollText(r, c) = ""
            If mPayrollKind(r, c) = ENGINE_CELL_NUMBER Then
                mPayrollNumber(r, c) = EngineInputs_Number(b, r, c)
            ElseIf mPayrollKind(r, c) = ENGINE_CELL_TEXT Then
                mPayrollText(r, c) = EngineInputs_Text(b, r, c)
            ElseIf mPayrollKind(r, c) = ENGINE_CELL_FLAG Then
                If EngineInputs_Flag(b, r, c) Then mPayrollNumber(r, c) = 1
            End If
        Next c
        If r > 1 Then
            If PayrollWholeAt(r, PAYROLL_COLUMN_YEAR) <= PayrollWholeAt(r - 1, PAYROLL_COLUMN_YEAR) Then
                Refuse "The Payroll block must list its years in order, no year twice."
            End If
        End If
    Next r
    For r = 2 To mPayrollTotal
        If StrComp(mPayrollText(r, PAYROLL_COLUMN_STATE), mPayrollText(1, PAYROLL_COLUMN_STATE), _
                BINARY_COMPARE) <> 0 Then
            Refuse "The Payroll block must name one state."
        End If
    Next r
End Sub

' Load the input blocks of the typed store into the plan's arrays (engine_fixture.load_blocks).
Public Sub EnginePlan_Load()
    Dim b As Long
    mLoaded = False
    LoadPlan
    LoadLaw
    LoadMix
    LoadOneOffs
    LoadRules
    b = BlockAt(BLOCK_MARKET, "Market")
    If EngineInputs_RowTotal(b) < MARKET_FIXED_ROWS Then Refuse "The Market block must hold its 13 settings."
    b = BlockAt(BLOCK_VIEW, "View")
    LoadSamples
    LoadPayroll
    mLoaded = True
End Sub

' Refuse a read before the blocks are loaded.
' Python: none; a PlanInputs exists only once it is loaded.
Private Sub NeedLoaded()
    If Not mLoaded Then Refuse "The plan's input blocks are not loaded."
End Sub

' A row of the Plan block, checked: rows 1 to 141.
' Python: the row of facts._number, checked.
Private Function PlanRow(ByVal r As Double) As Long
    NeedLoaded
    If r < 1 Then Refuse "An Inputs row is outside the Plan block."
    If r > PLAN_ROW_TOTAL Then Refuse "An Inputs row is outside the Plan block."
    PlanRow = EnginePlan_Count(r)
End Function

' Port of "row in inputs.values": True when the Inputs row is not blank.
Public Function EnginePlan_Has(ByVal r As Double) As Boolean
    EnginePlan_Has = (mPlanKind(PlanRow(r)) <> ENGINE_CELL_BLANK)
End Function

' Port of facts._number: the entered number on an Inputs row; any other content is refused.
Public Function EnginePlan_Number(ByVal r As Double) As Double
    Dim k As Long
    k = PlanRow(r)
    If mPlanKind(k) <> ENGINE_CELL_NUMBER Then Refuse "An Inputs row that must be a number is not one."
    EnginePlan_Number = mPlanNumber(k)
End Function

' Port of "inputs.values.get(row) == text": True only for a text cell equal to it, by binary comparison.
Public Function EnginePlan_IsText(ByVal r As Double, ByVal content As String) As Boolean
    Dim k As Long
    k = PlanRow(r)
    EnginePlan_IsText = False
    If mPlanKind(k) = ENGINE_CELL_TEXT Then EnginePlan_IsText = (StrComp(mPlanText(k), content, BINARY_COMPARE) = 0)
End Function

' Port of "address in law_cells(inputs)" for a number: True when the law cell holds one.
Public Function EnginePlan_LawHas(ByVal r As Long, ByVal c As Long) As Boolean
    NeedLoaded
    EnginePlan_LawHas = mLawHeld(r, c)
End Function

' Port of facts._law: the number in a law cell, column 1 to 8 for A to H; a blank is refused.
Public Function EnginePlan_Law(ByVal r As Long, ByVal c As Long) As Double
    NeedLoaded
    If Not mLawHeld(r, c) Then Refuse "A law cell that must be a number is not one."
    EnginePlan_Law = mLaw(r, c)
End Function

' Put a computed law cell in place: facts.law_cells writes the 44 formula cells this way.
Public Sub EnginePlan_SetLaw(ByVal r As Long, ByVal c As Long, ByVal x As Double)
    NeedLoaded
    mLawHeld(r, c) = True
    mLaw(r, c) = x
End Sub

' The number of assets: the columns of the Mix block.
' Python: the asset count of PlanInputs.mix.
Public Function EnginePlan_AssetTotal() As Long
    NeedLoaded
    EnginePlan_AssetTotal = mAssetTotal
End Function

' One number of the Mix block by its row (2 to 13 + assets) and asset column.
' Python: PlanInputs.mix, read by facts.input_rows and facts.assumptions.
Public Function EnginePlan_Mix(ByVal r As Long, ByVal c As Long) As Double
    NeedLoaded
    EnginePlan_Mix = mMix(r, c)
End Function

' Port of "inputs.one_offs.get(year, 0)": the one-time expense of a calendar year, or zero.
Public Function EnginePlan_OneOff(ByVal calendarYear As Double) As Double
    Dim r As Long
    NeedLoaded
    EnginePlan_OneOff = 0
    For r = 1 To mOneOffTotal
        If mOneOffYear(r) = calendarYear Then
            EnginePlan_OneOff = mOneOffAmount(r)
            Exit Function
        End If
    Next r
End Function

' One rule of the Rules block: RULE_REAL_WAGE_GROWTH to RULE_DATED_HISTORY.
' Python: PlanInputs.conventions.
Public Function EnginePlan_Rule(ByVal k As Long) As Boolean
    NeedLoaded
    EnginePlan_Rule = mRule(k)
End Function

' How many inflation rates the Samples block holds.
' Python: len(inflation) in facts.plan_facts.
Public Function EnginePlan_SampleTotal() As Long
    NeedLoaded
    EnginePlan_SampleTotal = mSampleTotal
End Function

' The inflation rate of plan year k of the Samples path.
' Python: inflation[k] in facts.plan_facts.
Public Function EnginePlan_Sample(ByVal k As Long) As Double
    NeedLoaded
    EnginePlan_Sample = mSample(k)
End Function

' How many confirmed years the Payroll block holds: zero for a plan without the block.
' Python: len(confirmed_payroll), and None for zero.
Public Function EnginePlan_PayrollTotal() As Long
    NeedLoaded
    EnginePlan_PayrollTotal = mPayrollTotal
End Function

' Port of "value is not None" for one cell of a payroll row: True when the cell is not blank.
Public Function EnginePlan_PayrollHas(ByVal r As Long, ByVal c As Long) As Boolean
    NeedLoaded
    EnginePlan_PayrollHas = (mPayrollKind(r, c) <> ENGINE_CELL_BLANK)
End Function

' A payroll cell that must hold whole cents (or a year, or an age) of fewer than 16 digits; a zero
' is the plain zero. Python: the int of a receipt, which engine_fixture._payroll_cell holds to the same.
Private Function PayrollWholeAt(ByVal r As Long, ByVal c As Long) As Double
    Dim x As Double
    Dim limit As Double
    If mPayrollKind(r, c) <> ENGINE_CELL_NUMBER Then Refuse "A payroll amount that must be a number is not one."
    x = mPayrollNumber(r, c)
    limit = 1000000
    limit = limit * 1000000
    limit = limit * 1000
    If EnginePlan_Whole(x) <> x Then Refuse "A payroll amount must be whole cents below 10^15."
    If Abs(x) >= limit Then Refuse "A payroll amount must be whole cents below 10^15."
    PayrollWholeAt = EnginePlan_Whole(x)
End Function

' The whole number in one cell of a payroll row (see PayrollWholeAt); any other content is refused.
' Python: one int of the receipt AnnualPay.from_quote reads.
Public Function EnginePlan_PayrollWhole(ByVal r As Long, ByVal c As Long) As Double
    NeedLoaded
    EnginePlan_PayrollWhole = PayrollWholeAt(r, c)
End Function

' A payroll cell that says whether something is there: a logical value, or the cell is refused.
' Python: "quote.spouse is not None", "earner.workplace is not None" and "earner.hsa is not None".
Public Function EnginePlan_PayrollFlag(ByVal r As Long, ByVal c As Long) As Boolean
    NeedLoaded
    If mPayrollKind(r, c) <> ENGINE_CELL_FLAG Then Refuse "A payroll cell that must be a logical value is not one."
    EnginePlan_PayrollFlag = (mPayrollNumber(r, c) = 1)
End Function

' Port of "text == content" for a payroll cell: True only for a text cell equal to it, by binary comparison.
Public Function EnginePlan_PayrollIsText(ByVal r As Long, ByVal c As Long, ByVal content As String) As Boolean
    NeedLoaded
    EnginePlan_PayrollIsText = False
    If mPayrollKind(r, c) = ENGINE_CELL_TEXT Then
        EnginePlan_PayrollIsText = (StrComp(mPayrollText(r, c), content, BINARY_COMPARE) = 0)
    End If
End Function

' Port of Python's int() on a number: Fix rounds toward zero. A zero result is the plain zero,
' because int() returns 0 and never negative zero.
Public Function EnginePlan_Whole(ByVal x As Double) As Double
    Dim w As Double
    w = Fix(x)
    If w = 0 Then w = 0
    EnginePlan_Whole = w
End Function

' A whole number as a Long for a count or an index; a fraction or a size a Long cannot hold is refused.
' Python: int() of a whole number used as a count in facts.
Public Function EnginePlan_Count(ByVal x As Double) As Long
    If EnginePlan_Whole(x) <> x Then Refuse "A count must be a whole number."
    If x > LONG_LIMIT Then Refuse "A count is too large."
    If x < -LONG_LIMIT Then Refuse "A count is too large."
    EnginePlan_Count = CLng(x)
End Function
