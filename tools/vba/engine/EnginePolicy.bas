Attribute VB_Name = "EnginePolicy"
Option Explicit

' The tax table's 44 computed cells and each year's federal policy values. Kernel code: it
' touches no sheet and no file.
'
' EnginePolicy_LawCells ports facts.law_cells: each bracket table's rate steps (column D)
' and the six annual Medicare surcharges (column E), computed from the literals beside
' them and put in place in the plan's law cells. EnginePolicy_Build ports the federal part
' of risk_engine.tax.TaxTables.for_year as tests/engine_fixture.federal_policy reads it:
' the indexed and literal scalars, the count of senior deductions, the floors of the
' ordinary and capital gains brackets and the six premium contribution bands. The state
' quote, and the bracket rates and bases that follow from the floors, belong to the quote
' unit (K-4). So does the Kansas candidate's own federal factor: no fact or federal value
' of a plan on the Kansas planning policy depends on it, and the blocks carry no state policy.
'
' Values are kept for one path: the facts of the path EngineFacts_Build last computed.

Private Const COLUMN_A As Long = 1
Private Const COLUMN_B As Long = 2
Private Const COLUMN_C As Long = 3
Private Const COLUMN_D As Long = 4
Private Const COLUMN_E As Long = 5
Private Const BASE_YEAR As Long = 2026
Private Const FIRST_PUBLISHED_YEAR As Long = 2027

Private mLawCell(1 To 44) As Double
Private mYearTotal As Long
Private mPolicy() As Double

' Stop with the engine's error number and a plain reason.
' Python: the ValueError TaxTables.for_year raises.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EnginePolicy", reason
End Sub

' One bracket table's rate steps: the first rate, then each rate less the one before (facts.law_cells).
Private Sub RateSteps(ByVal firstRow As Long, ByVal length As Long, ByRef place As Long)
    Dim r As Long
    Dim rate As Double
    Dim prior As Double
    For r = firstRow To firstRow + length - 1
        rate = EnginePlan_Law(r, COLUMN_B)
        If r = firstRow Then
            mLawCell(place) = rate
        Else
            mLawCell(place) = rate - prior
        End If
        EnginePlan_SetLaw r, COLUMN_D, mLawCell(place)
        prior = rate
        place = place + 1
    Next r
End Sub

' Port of facts.law_cells: compute the 44 formula cells in registry order and put each in place.
Public Sub EnginePolicy_LawCells()
    Dim place As Long
    Dim r As Long
    place = 1
    RateSteps 6, 7, place
    RateSteps 17, 3, place
    RateSteps 30, 9, place
    RateSteps 144, 7, place
    RateSteps 154, 3, place
    RateSteps 160, 9, place
    For r = 89 To 94
        mLawCell(place) = (EnginePlan_Law(r, COLUMN_C) + EnginePlan_Law(r, COLUMN_D)) * 12
        EnginePlan_SetLaw r, COLUMN_E, mLawCell(place)
        place = place + 1
    Next r
    If place - 1 <> LAW_TOTAL Then Refuse "The law cells do not number 44."
End Sub

' One computed law cell by its registry place, LAW_D6 to LAW_E94.
' Python: facts.law_cells, the computed cells.
Public Function EnginePolicy_Law(ByVal place As Long) As Double
    EnginePolicy_Law = mLawCell(place)
End Function

' The floors of one bracket table, the literals of column C (or E when published) times the factor,
' each with its rate step read as a number; they must start at zero and ascend (_Brackets.from_slopes).
Private Sub Floors(ByVal k As Long, ByVal firstRow As Long, ByVal length As Long, ByVal published As Boolean, _
                   ByVal factor As Double, ByVal firstField As Long)
    Dim r As Long
    Dim c As Long
    Dim slope As Double
    c = COLUMN_C
    If published Then c = COLUMN_E
    For r = firstRow To firstRow + length - 1
        mPolicy(k, firstField + r - firstRow) = EnginePlan_Law(r, c) * factor
        slope = EnginePlan_Law(r, COLUMN_D)
    Next r
    If mPolicy(k, firstField) <> 0 Then Refuse "Tax bracket floors must start at zero and ascend."
    For r = firstField + 1 To firstField + length - 1
        If mPolicy(k, r - 1) > mPolicy(k, r) Then Refuse "Tax bracket floors must start at zero and ascend."
    Next r
End Sub

' An amount the table publishes for the year: the published row from 2027, else the older row,
' times the federal factor (the fed helper of TaxTables.for_year).
Private Function Indexed(ByVal oldRow As Long, ByVal newRow As Long, ByVal published As Boolean, _
                         ByVal factor As Double) As Double
    If published Then
        Indexed = EnginePlan_Law(newRow, COLUMN_B) * factor
    Else
        Indexed = EnginePlan_Law(oldRow, COLUMN_B) * factor
    End If
End Function

' One literal of column B (the b helper of TaxTables.for_year).
Private Function Literal(ByVal r As Long) As Double
    Literal = EnginePlan_Law(r, COLUMN_B)
End Function

' Pick the single filer's row or the joint row.
' Python: the single or joint choice inside TaxTables.for_year.
Private Function RowFor(ByVal singleFiler As Boolean, ByVal singleRow As Long, ByVal jointRow As Long) As Long
    If singleFiler Then
        RowFor = singleRow
    Else
        RowFor = jointRow
    End If
End Function

' Port of TaxTables.for_year, federal part, for plan year k: priced from the year's own facts.
Private Sub YearPolicy(ByVal k As Long)
    Dim singleFiler As Boolean
    Dim published As Boolean
    Dim factor As Double
    Dim seniors As Double
    Dim calendarYear As Double
    Dim age As Double
    Dim spouseAge As Double
    Dim taxIndex As Double
    Dim inflation As Double
    Dim first As Long
    Dim band As Long
    Dim r As Long
    calendarYear = EngineFacts_Year(k, FACT_YEAR)
    inflation = EngineFacts_Year(k, FACT_DATING_RATE)
    taxIndex = EngineFacts_Year(k, FACT_TAX_INDEX)
    age = EngineFacts_Year(k, FACT_AGE)
    spouseAge = EngineFacts_Year(k, FACT_SPOUSE_AGE)
    singleFiler = (EngineFacts_Year(k, FACT_FILING_STATUS) = CODE_FILING_STATUS_SINGLE)
    published = False
    If Literal(219) = 1 Then
        If calendarYear >= FIRST_PUBLISHED_YEAR Then published = True
    End If
    If published Then
        If 1 + inflation = 0 Then Refuse "The dating rate cannot be -100%."
        factor = taxIndex / (1 + inflation)
    Else
        factor = taxIndex
    End If
    seniors = 0
    If age >= 65 Then seniors = 1
    If Not singleFiler Then
        If spouseAge >= 65 Then seniors = seniors + 1
    End If
    If singleFiler Then
        mPolicy(k, POLICY_FEDERAL_DEDUCTION) = Indexed(171, 232, published, factor) + _
            seniors * Indexed(172, 234, published, factor)
    Else
        mPolicy(k, POLICY_FEDERAL_DEDUCTION) = Indexed(23, 231, published, factor) + _
            seniors * Indexed(24, 233, published, factor)
    End If
    mPolicy(k, POLICY_LOSS_LIMIT) = Literal(190)
    mPolicy(k, POLICY_SS_LOW) = Literal(RowFor(singleFiler, 176, 135))
    mPolicy(k, POLICY_SS_HIGH) = Literal(RowFor(singleFiler, 177, 136))
    mPolicy(k, POLICY_SS_LOW_RATE) = Literal(137)
    mPolicy(k, POLICY_SS_HIGH_RATE) = Literal(138)
    mPolicy(k, POLICY_NIIT_RATE) = Literal(74)
    mPolicy(k, POLICY_NIIT_THRESHOLD) = Literal(RowFor(singleFiler, 173, 75))
    If singleFiler Then
        mPolicy(k, POLICY_AMT_EXEMPTION) = Indexed(174, 236, published, factor)
        mPolicy(k, POLICY_AMT_PHASEOUT) = Indexed(175, 238, published, factor)
    Else
        mPolicy(k, POLICY_AMT_EXEMPTION) = Indexed(80, 235, published, factor)
        mPolicy(k, POLICY_AMT_PHASEOUT) = Indexed(81, 237, published, factor)
    End If
    mPolicy(k, POLICY_AMT_PHASEOUT_RATE) = Literal(82)
    mPolicy(k, POLICY_AMT_THRESHOLD) = Indexed(85, 239, published, factor)
    mPolicy(k, POLICY_AMT_RATE) = Literal(83)
    mPolicy(k, POLICY_AMT_UPPER_RATE) = Literal(84)
    mPolicy(k, POLICY_PAYROLL_WAGE_CAP) = Indexed(51, 240, published, factor)
    mPolicy(k, POLICY_PAYROLL_SS_RATE) = Literal(50)
    mPolicy(k, POLICY_PAYROLL_MEDICARE_RATE) = Literal(52)
    mPolicy(k, POLICY_PAYROLL_ADD_MEDICARE_RATE) = Literal(53)
    mPolicy(k, POLICY_PAYROLL_ADD_MEDICARE_THRESHOLD) = Literal(RowFor(singleFiler, 191, 54))
    mPolicy(k, POLICY_SENIOR_DEDUCTION_COUNT) = seniors
    Floors k, RowFor(singleFiler, 144, 6), 7, published, factor, POLICY_ORDINARY_FLOOR_1
    Floors k, RowFor(singleFiler, 154, 17), 3, published, factor, POLICY_GAINS_FLOOR_1
    first = 204
    If calendarYear >= FIRST_PUBLISHED_YEAR Then first = 221
    r = POLICY_ACA_BAND_1_START
    For band = 0 To 5
        mPolicy(k, r) = EnginePlan_Law(first + band, COLUMN_A)
        mPolicy(k, r + 1) = EnginePlan_Law(first + band, COLUMN_B)
        mPolicy(k, r + 2) = EnginePlan_Law(first + band, COLUMN_C)
        mPolicy(k, r + 3) = EnginePlan_Law(first + band, COLUMN_D)
        r = r + 4
    Next band
End Sub

' Price every plan year of the facts EngineFacts_Build last computed.
' Python: engine_fixture.federal_policy for every year of facts.plan_facts.
Public Sub EnginePolicy_Build()
    Dim k As Long
    mYearTotal = EngineFacts_YearTotal()
    If mYearTotal < 1 Then Exit Sub
    ReDim mPolicy(1 To mYearTotal, 1 To POLICY_TOTAL)
    For k = 1 To mYearTotal
        YearPolicy k
    Next k
End Sub

' One federal policy value of plan year k by its place, POLICY_FEDERAL_DEDUCTION to POLICY_ACA_BAND_6_HIGH.
' Python: engine_fixture.federal_policy, one value.
Public Function EnginePolicy_Value(ByVal k As Long, ByVal place As Long) As Double
    If k < 1 Or k > mYearTotal Then Refuse "No such plan year."
    EnginePolicy_Value = mPolicy(k, place)
End Function
