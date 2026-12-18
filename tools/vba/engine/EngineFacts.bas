Attribute VB_Name = "EngineFacts"
Option Explicit

' The facts of a plan: everything about a year that does not depend on its withdrawal, tax,
' balances or returns. Kernel code: it touches no sheet and no file. A port of
' tools/risk_engine/facts.py, procedure by procedure; each header names the function it ports.
'
' The facts are one Double grid, plan year by field, indexed by the constants of
' EngineFactFields: a whole number, a flag (0 or 1) and a code are whole values. The opening
' facts and the assumptions are one row each. Text is a code: household, filing status,
' phase and coverage. Arrays hold one path: the one EngineFacts_Build last computed.
'
' Arithmetic follows the rules both engines share (docs/decisions/engine-architecture.md):
'   a price index is Compound(base, n): start at 1 and multiply by base n times, in order;
'   a total adds left to right from zero, as facts._total does;
'   Python's int() is EnginePlan_Whole (Fix), and a count is a Long only once proven whole;
'   max and min return the first argument on a tie (MaxOf, MinOf);
'   each expression keeps the order of its Python formula, including where a product is
'   divided (entered(38) * entered(40) / 12 and entered(38) * (entered(40) / 12) differ);
'   Python's "and" and "or" stop early, so an Inputs row is read only where Python reads it,
'   and a row Python never reads may be blank here as there.
'
' What is not ported: saved_rows (no fact), the portfolio returns of input_rows (rows 23
' and 24, which no fact reads), the end_age argument of plan_facts (the longevity stresses,
' K-4) and scenario_inputs (the older-layout reader, which runs in Python).
'
' Refused here and in Python with one reason each: an entered inflation rate or a rate of
' the Samples path that is not finite or not above -100%; a Samples path that is not one
' rate a plan year; an opening year before 2026; an account owner (Inputs row 97) that is
' not 1 or 2; and an entered coverage choice that is not a whole number from 0 to 4. One
' plus a rate is never zero once the rate is above -100%, so the three divisions by it need
' no guard of their own.
'
' Refused in both, but worded differently: a blank, a text or a logical value where a number
' is read. Python names the Inputs row or the Tax_Tables cell; the kernel turns no number
' into text (port rule 16), so EnginePlan gives one reason for any row and one for any law
' cell. Known differences: a plan whose selected life-expectancy divisor is blank is refused
' here as a law cell and in Python as "The distribution period"; an unselected divisor cell or
' a direct Roth contribution cell that is blank is not refused here, where Python's table
' lookup stops with a KeyError.
'
' Confirmed payroll (the last section) ports tools/risk_engine/annual_payroll.py and the
' binding of AnnualModel._bind: a plan with a Payroll block must confirm every working year
' and no other, each receipt is checked as AnnualPay.from_quote checks it, with Python's
' reasons in Python's order, and a confirmed year has the PAY values of EngineFactFields.
' Amounts are whole cents below 10^15, so every sum of cents is exact and cents / 100 is the
' one correctly rounded division Python makes. A plan without the block has no confirmed
' payroll. An empty mapping (confirmed, for no year) has no block: Python refuses it for a
' plan with a working year, and here it cannot be told from no payroll.

Private Const BASE_YEAR As Long = 2026
Private Const FIRST_PUBLISHED_YEAR As Long = 2027
Private Const FIXED_POSTING_YEAR As Long = 2027
Private Const PROFILE_ROW As Long = 137
Private Const HISTORY_FIRST_STATUS_ROW As Long = 138
Private Const HISTORY_SECOND_STATUS_ROW As Long = 139
Private Const NEVER_ENROLLED As Long = 126
Private Const COLUMN_A As Long = 1
Private Const COLUMN_B As Long = 2
Private Const COLUMN_C As Long = 3
Private Const COLUMN_H As Long = 8

' One plan year's cells, as facts._year_cells and facts._health name them by sheet and column.
Private Const P_STEP As Long = 1
Private Const P_YEAR As Long = 2
Private Const P_AGE As Long = 3
Private Const P_SPOUSE_AGE As Long = 4
Private Const P_PHASE As Long = 5
Private Const P_FILING As Long = 6
Private Const P_CPI As Long = 7
Private Const P_TAX_INDEX As Long = 8
Private Const P_WAGES As Long = 9
Private Const P_DEFERRAL As Long = 10
Private Const P_HSA As Long = 11
Private Const P_MATCH As Long = 12
Private Const P_SOCIAL_SECURITY As Long = 13
Private Const P_OTHER As Long = 14
Private Const P_EXEMPT As Long = 15
Private Const P_SPENDING As Long = 16
Private Const P_ONE_OFF As Long = 17
Private Const P_CARE As Long = 18
Private Const P_PRIMARY_WAGES As Long = 19
Private Const P_SPOUSE_WAGES As Long = 20
Private Const P_HOUSEHOLD As Long = 21
Private Const H_FIRST As Long = 22
Private Const H_SECOND As Long = 23
Private Const H_OWN As Long = 24
Private Const H_PARTNER As Long = 25
Private Const H_DENTAL As Long = 26
Private Const H_PARTNER_DENTAL As Long = 27
Private Const H_OUT_OF_POCKET As Long = 28
Private Const H_CARE As Long = 29
Private Const H_ACTUAL As Long = 30
Private Const H_BENCHMARK As Long = 31
Private Const H_GUIDELINE As Long = 32
Private Const H_PRIMARY_MEDICARE As Long = 33
Private Const H_SPOUSE_MEDICARE As Long = 34
Private Const H_BUDGET As Long = 35
Private Const CELL_TOTAL As Long = 35

Private mYearTotal As Long
Private mYearOf() As Double
Private mAge() As Double
Private mSpouseAge() As Double
Private mHousehold() As Long
Private mPhase() As Long
Private mCpi() As Double
Private mTaxIndex() As Double
Private mPriorTaxIndex() As Double
Private mMedicalIndex() As Double
Private mBenefitIndex() As Double
Private mWageIndex() As Double
Private mDatingRate() As Double
Private mReturn(1 To 2, 1 To 4) As Double
Private mQualifiedYield(1 To 2) As Double
Private mInterestYield(1 To 2) As Double
Private mOpening(1 To 22) As Double
Private mAssume(1 To 13) As Double
Private mFact() As Double
Private mCell(1 To 35) As Double
Private mBudgetHeld As Boolean
Private mPayHeld() As Boolean
Private mPay() As Double
Private mLargest As Double
Private mLargestReady As Boolean

' Stop with the engine's error number and a plain reason.
' Python: the ValueError facts raises.
Private Sub Refuse(ByVal reason As String)
    Err.Raise ENGINE_ERROR, "EngineFacts", reason
End Sub

' Port of facts._number for one Inputs row.
Private Function Entered(ByVal r As Double) As Double
    Entered = EnginePlan_Number(r)
End Function

' Port of Python's max(a, b): the first argument unless the second is strictly greater.
Private Function MaxOf(ByVal a As Double, ByVal b As Double) As Double
    MaxOf = a
    If b > a Then MaxOf = b
End Function

' Port of Python's min(a, b): the first argument unless the second is strictly smaller.
Private Function MinOf(ByVal a As Double, ByVal b As Double) As Double
    MinOf = a
    If b < a Then MinOf = b
End Function

' Twelve, the divisor of a monthly amount, built from a variable (port rule 10).
' Python: the 12 of facts._year_cells.
Private Function MonthsInYear() As Double
    Dim months As Double
    months = 12
    MonthsInYear = months
End Function

' A truth value as Python's int() of it: 1 or 0.
Private Function OneIf(ByVal truth As Boolean) As Double
    OneIf = 0
    If truth Then OneIf = 1
End Function

' The largest finite double, built once from exact steps and kept; it makes no infinity, so
' Excel raises no overflow for it. Python: sys.float_info.max, the bound of math.isfinite.
Private Function LargestNumber() As Double
    Dim k As Long
    Dim unit As Double
    If Not mLargestReady Then
        mLargest = 1
        For k = 1 To 1023
            mLargest = mLargest * 2
        Next k
        unit = 1
        For k = 1 To 52
            unit = unit / 2
        Next k
        mLargest = mLargest * (2 - unit)
        mLargestReady = True
    End If
    LargestNumber = mLargest
End Function

' True for a finite number: not infinity and not NaN. Python: math.isfinite in facts._calendar.
' The test is two comparisons with the largest finite double. A NaN fails both comparisons.
Private Function IsFiniteNumber(ByVal x As Double) As Boolean
    Dim bound As Double
    bound = LargestNumber()
    IsFiniteNumber = (x >= -bound And x <= bound)
End Function

' Port of facts.compound: start at 1 and multiply by the factor n times, left to right; n < 0 is refused.
Public Function EngineFacts_Compound(ByVal factor As Double, ByVal n As Double) As Double
    Dim k As Long
    Dim times As Long
    Dim result As Double
    If n < 0 Then Refuse "A price index cannot be compounded a negative number of times."
    times = EnginePlan_Count(n)
    result = 1
    For k = 1 To times
        result = result * factor
    Next k
    EngineFacts_Compound = result
End Function

' Port of facts._phase: the code of a year's plan phase after the opening row.
Private Function Phase(ByVal age As Double, ByVal retirementAge As Double) As Long
    If age < retirementAge Then
        Phase = CODE_PHASE_WORKING
    ElseIf age < 60 Then
        Phase = CODE_PHASE_BRIDGE
    ElseIf age < 65 Then
        Phase = CODE_PHASE_PRE_MEDICARE
    Else
        Phase = CODE_PHASE_MEDICARE
    End If
End Function

' Port of facts._calendar: every plan row's calendar and price indexes, the opening row first.
' On the entered rate every plan year has that rate; on the Samples path each has its own.
Private Sub Calendar(ByVal onSamples As Boolean)
    Dim openingAge As Double
    Dim openingYear As Double
    Dim years As Double
    Dim baseRate As Double
    Dim medical As Double
    Dim singleProfile As Boolean
    Dim constant As Boolean
    Dim rateTotal As Long
    Dim rates() As Double
    Dim indexes() As Double
    Dim openingIndex As Double
    Dim firstClaim As Double
    Dim datingRate As Double
    Dim cpi As Double
    Dim medicalIndex As Double
    Dim medicalRate As Double
    Dim rate As Double
    Dim best As Double
    Dim fromStep As Long
    Dim stepAt As Long
    Dim k As Long
    openingAge = EnginePlan_Whole(Entered(8))
    years = EnginePlan_Whole(Entered(53)) - openingAge
    If EnginePlan_Has(130) Then
        openingYear = EnginePlan_Whole(Entered(130))
    Else
        openingYear = BASE_YEAR
    End If
    baseRate = Entered(14)
    If Not IsFiniteNumber(baseRate) Then Refuse "The entered inflation rate must be finite and greater than -100%."
    If baseRate <= -1 Then Refuse "The entered inflation rate must be finite and greater than -100%."
    If EnginePlan_Has(132) Then
        medical = Entered(132)
    Else
        medical = baseRate
    End If
    singleProfile = EnginePlan_IsText(PROFILE_ROW, "Single")
    If onSamples Then
        rateTotal = EnginePlan_SampleTotal()
    ElseIf years > 0 Then
        rateTotal = EnginePlan_Count(years)
    Else
        rateTotal = 0
    End If
    If rateTotal <> years Then Refuse "The inflation path must give one rate for each plan year."
    ReDim rates(0 To rateTotal)
    constant = True
    For k = 1 To rateTotal
        If onSamples Then
            rates(k) = EnginePlan_Sample(k)
        Else
            rates(k) = baseRate
        End If
        If Not IsFiniteNumber(rates(k)) Then Refuse "Each inflation rate must be finite and greater than -100%."
        If rates(k) <= -1 Then Refuse "Each inflation rate must be finite and greater than -100%."
        If rates(k) <> rates(1) Then constant = False
    Next k
    openingIndex = EngineFacts_Compound(1 + baseRate, openingYear - BASE_YEAR)
    firstClaim = MaxOf(0, EnginePlan_Whole(Entered(45)) - openingAge)
    mYearTotal = rateTotal
    ReDim mYearOf(0 To rateTotal)
    ReDim mAge(0 To rateTotal)
    ReDim mSpouseAge(0 To rateTotal)
    ReDim mHousehold(0 To rateTotal)
    ReDim mPhase(0 To rateTotal)
    ReDim mCpi(0 To rateTotal)
    ReDim mTaxIndex(0 To rateTotal)
    ReDim mPriorTaxIndex(0 To rateTotal)
    ReDim mMedicalIndex(0 To rateTotal)
    ReDim mBenefitIndex(0 To rateTotal)
    ReDim mWageIndex(0 To rateTotal)
    ReDim mDatingRate(0 To rateTotal)
    ReDim indexes(0 To rateTotal)
    mYearOf(0) = openingYear
    mAge(0) = openingAge
    If singleProfile Then
        mSpouseAge(0) = 0
        mHousehold(0) = CODE_HOUSEHOLD_SINGLE
    Else
        mSpouseAge(0) = EnginePlan_Whole(Entered(9))
        mHousehold(0) = CODE_HOUSEHOLD_JOINT
    End If
    mPhase(0) = CODE_PHASE_START
    mCpi(0) = 1
    mTaxIndex(0) = openingIndex
    mPriorTaxIndex(0) = openingIndex
    mMedicalIndex(0) = 1
    mBenefitIndex(0) = 1
    mWageIndex(0) = 1
    mDatingRate(0) = baseRate
    datingRate = baseRate
    If rateTotal > 0 Then
        If openingYear = BASE_YEAR Then datingRate = rates(1)
    End If
    indexes(0) = 1
    cpi = 1
    medicalIndex = 1
    For stepAt = 1 To rateTotal
        rate = rates(stepAt)
        mAge(stepAt) = openingAge + stepAt
        mYearOf(stepAt) = openingYear + stepAt
        If rate = baseRate Then
            medicalRate = medical
        Else
            medicalRate = (1 + medical) * (1 + rate) / (1 + baseRate) - 1
        End If
        If constant Then
            cpi = EngineFacts_Compound(1 + rate, stepAt)
            medicalIndex = EngineFacts_Compound(1 + medicalRate, stepAt)
        Else
            cpi = cpi * (1 + rate)
            medicalIndex = medicalIndex * (1 + medicalRate)
        End If
        mTaxIndex(stepAt) = cpi * openingIndex
        If constant Then
            If rate = baseRate Then mTaxIndex(stepAt) = EngineFacts_Compound(1 + baseRate, mYearOf(stepAt) - BASE_YEAR)
        End If
        indexes(stepAt) = cpi
        If singleProfile Then
            mHousehold(stepAt) = CODE_HOUSEHOLD_SINGLE
            mSpouseAge(stepAt) = 0
        Else
            If mAge(stepAt) > Entered(54) Then
                mHousehold(stepAt) = CODE_HOUSEHOLD_SURVIVOR
            Else
                mHousehold(stepAt) = CODE_HOUSEHOLD_JOINT
            End If
            mSpouseAge(stepAt) = EnginePlan_Whole(Entered(9)) + stepAt
        End If
        mPhase(stepAt) = Phase(mAge(stepAt), Entered(10))
        mCpi(stepAt) = cpi
        mPriorTaxIndex(stepAt) = mTaxIndex(stepAt - 1)
        mMedicalIndex(stepAt) = medicalIndex
        fromStep = stepAt
        If firstClaim < stepAt Then fromStep = EnginePlan_Count(firstClaim)
        best = indexes(fromStep)
        For k = fromStep + 1 To stepAt
            If indexes(k) > best Then best = indexes(k)
        Next k
        mBenefitIndex(stepAt) = best
        mWageIndex(stepAt) = 1
        If EnginePlan_Rule(RULE_REAL_WAGE_GROWTH) Then mWageIndex(stepAt) = EngineFacts_Compound(1 + baseRate, stepAt)
        mDatingRate(stepAt) = datingRate
    Next stepAt
End Sub

' Port of facts._sum_product: add the products in sheet order from zero, as SUMPRODUCT does.
Private Function SumProduct(ByVal weightRow As Long, ByVal amountRow As Long) As Double
    Dim c As Long
    Dim total As Double
    total = 0
    For c = 1 To EnginePlan_AssetTotal()
        total = total + EnginePlan_Mix(weightRow, c) * EnginePlan_Mix(amountRow, c)
    Next c
    SumProduct = total
End Function

' Port of facts.input_rows: the account returns after the fee and the brokerage yields of
' each phase. The Mix block holds four working rows and then four retired rows, after the
' correlation rows; the first row of each phase is the taxable account.
Private Sub InputRows()
    Dim fee As Double
    Dim phaseAt As Long
    Dim account As Long
    Dim weightRow As Long
    fee = 0
    If EnginePlan_Has(131) Then fee = Entered(131)
    weightRow = MIX_ROW_CORRELATION + EnginePlan_AssetTotal()
    For phaseAt = 1 To 2
        For account = 1 To MIX_ACCOUNT_TOTAL
            mReturn(phaseAt, account) = (1 + SumProduct(weightRow + account - 1, MIX_ROW_MEANS)) * (1 - fee) - 1
        Next account
        mQualifiedYield(phaseAt) = SumProduct(weightRow, MIX_ROW_QUALIFIED_YIELDS)
        mInterestYield(phaseAt) = SumProduct(weightRow, MIX_ROW_ORDINARY_YIELDS)
        weightRow = weightRow + MIX_ACCOUNT_TOTAL
    Next phaseAt
End Sub

' Port of facts._opening_cells and facts._opening_facts: the balances and carried amounts at
' the start of the first plan year.
Private Sub OpeningPosition()
    Dim singleProfile As Boolean
    Dim share As Double
    Dim balance As Double
    Dim basis As Double
    Dim kind As Double
    Dim ira As Double
    Dim plan As Double
    Dim regular As Double
    singleProfile = (mHousehold(0) = CODE_HOUSEHOLD_SINGLE)
    share = 1
    If Not singleProfile Then share = Entered(90)
    balance = Entered(27)
    basis = Entered(30)
    kind = Entered(28)
    ira = 0
    plan = 0
    regular = 0
    If kind = 1 Then ira = balance
    If kind = 2 Then plan = balance
    If kind = 1 Then regular = basis
    mOpening(OPENING_YEAR) = mYearOf(0)
    mOpening(OPENING_TAXABLE) = Entered(25)
    mOpening(OPENING_BASIS) = Entered(51)
    mOpening(OPENING_TRADITIONAL) = Entered(26)
    mOpening(OPENING_HSA) = Entered(31)
    mOpening(OPENING_FEDERAL_LOSS) = Entered(127)
    mOpening(OPENING_STATE_LOSS) = Entered(128)
    mOpening(OPENING_FIRST_IRA_YEAR_PRIMARY) = EnginePlan_Whole(Entered(29))
    mOpening(OPENING_FIRST_IRA_YEAR_SPOUSE) = 0
    If Not singleProfile Then mOpening(OPENING_FIRST_IRA_YEAR_SPOUSE) = EnginePlan_Whole(Entered(92))
    mOpening(OPENING_REGULAR_PRIMARY) = regular * share
    mOpening(OPENING_REGULAR_SPOUSE) = regular * (1 - share)
    mOpening(OPENING_ROTH_IRA_PRIMARY) = ira * share
    mOpening(OPENING_ROTH_IRA_SPOUSE) = ira * (1 - share)
    mOpening(OPENING_ROTH_PLAN_PRIMARY) = plan * share
    mOpening(OPENING_ROTH_PLAN_SPOUSE) = plan * (1 - share)
    mOpening(OPENING_CONVERSIONS_PRIMARY) = 0
    mOpening(OPENING_CONVERSIONS_SPOUSE) = 0
    mOpening(OPENING_SEASONED_PRIMARY) = 0
    mOpening(OPENING_SEASONED_SPOUSE) = 0
    If Entered(101) = 1 Then
        mOpening(OPENING_IRMAA_LOOKBACK_PRIOR_YEAR) = Entered(122)
        mOpening(OPENING_IRMAA_LOOKBACK_OPENING_YEAR) = Entered(123)
    Else
        mOpening(OPENING_IRMAA_LOOKBACK_PRIOR_YEAR) = 0
        mOpening(OPENING_IRMAA_LOOKBACK_OPENING_YEAR) = 0
    End If
    mOpening(OPENING_TAX_PAYABLE) = 0
End Sub

' Port of facts.assumptions, with the plan length plan_facts gives it: the count of plan years.
Private Sub Assumptions()
    Dim account As Long
    For account = 1 To MIX_ACCOUNT_TOTAL
        mAssume(ASSUME_RETURNS_WORKING_TAXABLE + account - 1) = mReturn(1, account)
        mAssume(ASSUME_RETURNS_RETIRED_TAXABLE + account - 1) = mReturn(2, account)
    Next account
    mAssume(ASSUME_YIELDS_WORKING_QUALIFIED) = mQualifiedYield(1)
    mAssume(ASSUME_YIELDS_WORKING_INTEREST) = mInterestYield(1)
    mAssume(ASSUME_YIELDS_RETIRED_QUALIFIED) = mQualifiedYield(2)
    mAssume(ASSUME_YIELDS_RETIRED_INTEREST) = mInterestYield(2)
    mAssume(ASSUME_YEARS) = mYearTotal
End Sub

' Port of facts._budget: the simple healthcare budget of a retired year before any surcharge.
Private Function Budget(ByVal k As Long) As Double
    Dim mix As Double
    If mHousehold(k) = CODE_HOUSEHOLD_SINGLE Then
        mix = PersonBudget(mAge(k))
    ElseIf mHousehold(k) = CODE_HOUSEHOLD_SURVIVOR Then
        mix = PersonBudget(mAge(k)) * Entered(57)
    Else
        mix = (PersonBudget(mAge(k)) + PersonBudget(mSpouseAge(k))) / 2
    End If
    Budget = mix * mMedicalIndex(k)
End Function

' Port of person() inside facts._budget: the budget before age 65 or from it.
Private Function PersonBudget(ByVal years As Double) As Double
    If years < 65 Then
        PersonBudget = Entered(42)
    Else
        PersonBudget = Entered(43)
    End If
End Function

' Port of facts._care: the long-term care cost of a year inside the care window.
Private Function Care(ByVal k As Long) As Double
    Dim start As Double
    start = Entered(58)
    Care = 0
    If start <= mAge(k) Then
        If mAge(k) < start + Entered(60) Then Care = Entered(59) * mMedicalIndex(k)
    End If
End Function

' Port of coverage() inside facts._health: the code of a person's coverage for the year.
Private Function Coverage(ByVal k As Long, ByVal detailed As Boolean, ByVal medicare As Double, _
                          ByVal choiceRow As Long) As Long
    Dim choice As Double
    If Not detailed Then
        Coverage = CODE_COVERAGE_LEGACY_BUDGET
    ElseIf mPhase(k) = CODE_PHASE_WORKING Then
        Coverage = CODE_COVERAGE_WORKING_BUDGET
    ElseIf medicare <> 0 Then
        Coverage = CODE_COVERAGE_MEDICARE
    Else
        choice = Entered(choiceRow)
        If choice <> EnginePlan_Whole(choice) Then Refuse "An entered coverage choice must be a whole number from 0 to 4."
        If choice = 0 Then
            Coverage = CODE_COVERAGE_NONE
        ElseIf choice = 1 Then
            Coverage = CODE_COVERAGE_MARKETPLACE
        ElseIf choice = 2 Then
            Coverage = CODE_COVERAGE_OTHER
        ElseIf choice = 3 Then
            Coverage = CODE_COVERAGE_COBRA
        ElseIf choice = 4 Then
            Coverage = CODE_COVERAGE_MARKETPLACE
        Else
            Refuse "An entered coverage choice must be a whole number from 0 to 4."
        End If
    End If
End Function

' Port of premium() inside facts._health: the Medicare parts, or the entered quote unless uncovered.
Private Function Premium(ByVal k As Long, ByVal medicare As Double, ByVal partARow As Long, ByVal partBRow As Long, _
                         ByVal choiceRow As Long, ByVal quoteRow As Long) As Double
    Dim quote As Double
    If medicare <> 0 Then
        Premium = (Entered(partARow) + Entered(partBRow)) * mMedicalIndex(k)
    Else
        quote = 0
        If Entered(choiceRow) <> 0 Then quote = Entered(quoteRow)
        Premium = quote * mMedicalIndex(k)
    End If
End Function

' Port of facts._health: one year's Healthcare cells (coverage, premiums, Marketplace amounts,
' Medicare counts) and, with the simple budget, the budget and care cost (column P).
Private Sub HealthCells(ByVal k As Long, ByVal careCost As Double)
    Dim detailed As Boolean
    Dim joint As Boolean
    Dim priced As Boolean
    Dim working As Boolean
    Dim primary As Double
    Dim spouse As Double
    Dim exchange As Double
    Dim partnerExchange As Double
    Dim own As Double
    Dim partner As Double
    Dim actual As Double
    Dim benchmark As Double
    Dim guideline As Double
    Dim quoteRow As Long
    Dim priceColumn As Long
    Dim budgetAmount As Double
    Dim index As Double
    index = mMedicalIndex(k)
    detailed = (Entered(101) = 1)
    joint = (mHousehold(k) = CODE_HOUSEHOLD_JOINT)
    working = (mPhase(k) = CODE_PHASE_WORKING)
    priced = detailed And Not working
    primary = 0
    If priced Then
        If Entered(104) < NEVER_ENROLLED Then
            If mAge(k) >= Entered(104) Then primary = 1
        End If
    End If
    spouse = 0
    If joint And priced Then
        If Entered(105) < NEVER_ENROLLED Then
            If mSpouseAge(k) >= Entered(105) Then spouse = 1
        End If
    End If
    mCell(H_FIRST) = Coverage(k, detailed, primary, 102)
    mCell(H_SECOND) = CODE_COVERAGE_NOT_COVERED
    If joint Then mCell(H_SECOND) = Coverage(k, detailed, spouse, 103)
    own = 0
    If priced Then own = Premium(k, primary, 108, 110, 102, 106)
    partner = 0
    If priced And joint Then partner = Premium(k, spouse, 109, 111, 103, 107)
    exchange = 0
    If mCell(H_FIRST) = CODE_COVERAGE_MARKETPLACE Then
        If Entered(116) = 1 Then
            If mAge(k) < 65 Then
                exchange = 1
            ElseIf Entered(102) = 4 Then
                exchange = 1
            End If
        End If
    End If
    partnerExchange = 0
    If joint And mCell(H_SECOND) = CODE_COVERAGE_MARKETPLACE Then
        If Entered(117) = 1 Then
            If mSpouseAge(k) < 65 Then
                If mSpouseAge(k) >= Entered(72) Then partnerExchange = 1
            ElseIf Entered(103) = 4 Then
                If mSpouseAge(k) >= Entered(72) Then partnerExchange = 1
            End If
        End If
    End If
    actual = 0
    If exchange <> 0 Then actual = own
    If partnerExchange <> 0 Then
        actual = actual + partner
    Else
        actual = actual + 0
    End If
    If exchange + partnerExchange = 2 Then
        quoteRow = 118
    ElseIf exchange <> 0 Then
        quoteRow = 119
    Else
        quoteRow = 120
    End If
    benchmark = 0
    If exchange <> 0 Or partnerExchange <> 0 Then benchmark = Entered(quoteRow)
    benchmark = benchmark * index
    guideline = 0
    If actual > 0 And benchmark > 0 Then
        priceColumn = COLUMN_B
        If joint Then priceColumn = COLUMN_C
        If mYearOf(k) <= EnginePlan_Law(214, COLUMN_A) Then
            guideline = EnginePlan_Law(214, priceColumn)
        Else
            guideline = EnginePlan_Law(215, priceColumn) * mPriorTaxIndex(k)
        End If
    End If
    mCell(H_OWN) = own
    mCell(H_PARTNER) = partner
    mCell(H_DENTAL) = 0
    If priced Then mCell(H_DENTAL) = Entered(112) * index
    mCell(H_PARTNER_DENTAL) = 0
    If priced And joint Then mCell(H_PARTNER_DENTAL) = Entered(113) * index
    mCell(H_OUT_OF_POCKET) = 0
    If priced Then
        If joint Then
            mCell(H_OUT_OF_POCKET) = (Entered(114) + Entered(115)) * index
        Else
            mCell(H_OUT_OF_POCKET) = (Entered(114) + 0) * index
        End If
    End If
    mCell(H_CARE) = careCost
    mCell(H_ACTUAL) = actual
    mCell(H_BENCHMARK) = benchmark
    mCell(H_GUIDELINE) = guideline
    mCell(H_PRIMARY_MEDICARE) = primary
    mCell(H_SPOUSE_MEDICARE) = spouse
    mBudgetHeld = Not detailed
    mCell(H_BUDGET) = 0
    If Not detailed Then
        budgetAmount = Budget(k)
        If working Then
            mCell(H_BUDGET) = 0 + careCost
        Else
            mCell(H_BUDGET) = (budgetAmount + 0) + careCost
        End If
    End If
End Sub

' Port of facts._year_cells: one plan year's cells, each in its workbook formula's order.
Private Sub YearCells(ByVal k As Long)
    Dim working As Boolean
    Dim survivor As Boolean
    Dim joint As Boolean
    Dim wages As Double
    Dim primary As Double
    Dim deferral As Double
    Dim ownerFirst As Boolean
    Dim medicareAge As Double
    Dim maySave As Boolean
    Dim fixed As Double
    Dim spending As Double
    Dim careCost As Double
    Dim cpi As Double
    Dim survivorShare As Double
    cpi = mCpi(k)
    working = (mPhase(k) = CODE_PHASE_WORKING)
    survivor = (mHousehold(k) = CODE_HOUSEHOLD_SURVIVOR)
    joint = (mHousehold(k) = CODE_HOUSEHOLD_JOINT)
    wages = 0
    If working Then wages = Entered(12) * mWageIndex(k) * EngineFacts_Compound(1 + Entered(13), k)
    If Not joint Then
        primary = wages
    ElseIf Entered(11) = 1 Then
        primary = wages
    Else
        primary = wages * Entered(126)
    End If
    deferral = 0
    If working Then deferral = MinOf(MaxOf(0, wages), Entered(32) * cpi)
    ownerFirst = (Entered(121) = 1)
    If ownerFirst Then
        medicareAge = Entered(104)
    Else
        medicareAge = Entered(105)
    End If
    If Entered(101) = 0 Then
        maySave = True
    ElseIf ownerFirst Or joint Then
        If medicareAge = NEVER_ENROLLED Then
            maySave = True
        ElseIf ownerFirst Then
            maySave = (mAge(k) < medicareAge)
        Else
            maySave = (mSpouseAge(k) < medicareAge)
        End If
    Else
        maySave = False
    End If
    If mYearOf(k) < Entered(39) Then
        fixed = Entered(38)
    ElseIf mYearOf(k) = Entered(39) Then
        fixed = Entered(38) * Entered(40) / MonthsInYear()
    Else
        fixed = 0
    End If
    survivorShare = 1
    If survivor Then survivorShare = Entered(56)
    If working Then
        spending = (MaxOf(0, Entered(36) - Entered(38)) * cpi + fixed) * survivorShare
    Else
        spending = (MaxOf(0, Entered(37) - Entered(38)) * cpi + fixed) * survivorShare
    End If
    careCost = Care(k)
    mCell(P_STEP) = k
    mCell(P_YEAR) = mYearOf(k)
    mCell(P_AGE) = mAge(k)
    mCell(P_SPOUSE_AGE) = mSpouseAge(k)
    mCell(P_PHASE) = mPhase(k)
    mCell(P_FILING) = CODE_FILING_STATUS_SINGLE
    If joint Then mCell(P_FILING) = CODE_FILING_STATUS_MFJ
    mCell(P_CPI) = cpi
    mCell(P_TAX_INDEX) = mTaxIndex(k)
    mCell(P_WAGES) = wages
    mCell(P_DEFERRAL) = deferral
    mCell(P_HSA) = 0
    If working And maySave Then mCell(P_HSA) = MinOf(MaxOf(0, wages - deferral), Entered(34) * cpi)
    mCell(P_MATCH) = 0
    If working Then mCell(P_MATCH) = Entered(33) * cpi
    mCell(P_SOCIAL_SECURITY) = 0
    If mAge(k) >= Entered(45) Then
        If survivor Then
            mCell(P_SOCIAL_SECURITY) = Entered(55) * mBenefitIndex(k)
        Else
            mCell(P_SOCIAL_SECURITY) = Entered(44) * mBenefitIndex(k)
        End If
    End If
    mCell(P_OTHER) = 0
    If Entered(87) <= mAge(k) Then
        If mAge(k) <= Entered(88) Then mCell(P_OTHER) = Entered(52) * cpi
    End If
    mCell(P_EXEMPT) = Entered(46) * cpi
    mCell(P_SPENDING) = spending
    mCell(P_ONE_OFF) = EnginePlan_OneOff(mYearOf(k)) * cpi
    mCell(P_CARE) = careCost
    mCell(P_PRIMARY_WAGES) = primary
    mCell(P_SPOUSE_WAGES) = wages - primary
    mCell(P_HOUSEHOLD) = mHousehold(k)
    HealthCells k, careCost
End Sub

' Port of irmaa_history.projected_return_status, as "== 'Single'": True when the lookback
' return two years before the premium year is a single return. The first two years read the
' dated returns (rows 138 and 139); a later year follows the household.
Private Function ProjectedSingle(ByVal stepAt As Long) As Boolean
    If stepAt < 1 Then Refuse "A plan year comes after the opening row."
    If stepAt = 1 Then
        ProjectedSingle = EnginePlan_IsText(HISTORY_FIRST_STATUS_ROW, "Single")
    ElseIf stepAt = 2 Then
        ProjectedSingle = EnginePlan_IsText(HISTORY_SECOND_STATUS_ROW, "Single")
    ElseIf EnginePlan_IsText(PROFILE_ROW, "Single") Then
        ProjectedSingle = True
    Else
        ProjectedSingle = (EnginePlan_Whole(Entered(8)) + (stepAt - 2) > EnginePlan_Whole(Entered(54)))
    End If
End Function

' Port of irmaa_history.older_return_status, as "== 'Single'": for a layout without the dated
' returns, no status in a year when nobody has Medicare, and otherwise the household's.
Private Function OlderSingle(ByVal stepAt As Long, ByVal covered As Boolean) As Boolean
    If Not covered Then
        OlderSingle = False
    ElseIf EnginePlan_IsText(PROFILE_ROW, "Single") Then
        OlderSingle = True
    Else
        OlderSingle = (EnginePlan_Whole(Entered(8)) + stepAt - 2 > EnginePlan_Whole(Entered(54)))
    End If
End Function

' The life-expectancy divisor at a place of facts._year_facts' table: 27.4, then B99 to B131,
' then H99 to H113.
Private Function Divisor(ByVal place As Double) As Double
    Dim tenths As Double
    Dim ten As Double
    If place = 0 Then
        tenths = 274
        ten = 10
        Divisor = tenths / ten
    ElseIf place <= 33 Then
        Divisor = EnginePlan_Law(EnginePlan_Count(98 + place), COLUMN_B)
    Else
        Divisor = EnginePlan_Law(EnginePlan_Count(65 + place), COLUMN_H)
    End If
End Function

' Port of facts._year_facts: one plan year's facts from its cells, with the arithmetic of the
' v1.7.0 engine's period, into row k of the facts grid.
Private Sub YearFacts(ByVal k As Long)
    Dim working As Boolean
    Dim survivor As Boolean
    Dim hasSpouse As Boolean
    Dim primaryOnly As Boolean
    Dim singleFiler As Boolean
    Dim ownerAlive As Boolean
    Dim surcharge As Boolean
    Dim irmaaSingle As Boolean
    Dim retired As Long
    Dim owner As Double
    Dim ownerAge As Double
    Dim age As Double
    Dim spouseAge As Double
    Dim fixedFactor As Double
    Dim fixed As Double
    Dim cashIncome As Double
    Dim medicareCount As Double
    Dim medical As Double
    Dim qualified As Double
    Dim legacy As Double
    Dim divisorValue As Double
    Dim seppOwnerAge As Double
    Dim sepp As Boolean
    Dim limit As Double
    Dim catchup As Double
    Dim low As Double
    Dim high As Double
    Dim present As Double
    Dim factor As Double
    Dim startRow As Long
    Dim core As Double
    Dim flexible As Double
    Dim account As Long
    age = mCell(P_AGE)
    spouseAge = mCell(P_SPOUSE_AGE)
    owner = Entered(97)
    If owner = 1 Then
        ownerAge = age
    ElseIf owner = 2 Then
        ownerAge = spouseAge
    Else
        Refuse "The account owner must be the primary or the spouse."
    End If
    working = (mCell(P_PHASE) = CODE_PHASE_WORKING)
    singleFiler = (mCell(P_FILING) = CODE_FILING_STATUS_SINGLE)
    primaryOnly = EnginePlan_IsText(PROFILE_ROW, "Single")
    survivor = False
    If Not primaryOnly And mCell(P_STEP) > 0 Then survivor = (age > Entered(54))
    hasSpouse = Not (primaryOnly Or survivor)
    retired = 1
    If working Then retired = 0
    For account = 1 To MIX_ACCOUNT_TOTAL
        mFact(k, FACT_BASELINE_TAXABLE + account - 1) = mReturn(retired + 1, account)
    Next account
    If mCell(P_YEAR) < Entered(39) Then
        fixedFactor = 1
    ElseIf mCell(P_YEAR) = Entered(39) Then
        fixedFactor = Entered(40) / MonthsInYear()
    Else
        fixedFactor = 0
    End If
    fixed = Entered(38) * fixedFactor
    If survivor Then
        fixed = fixed * Entered(56)
    Else
        fixed = fixed * 1
    End If
    cashIncome = mCell(P_WAGES) - mCell(P_DEFERRAL) - mCell(P_HSA) + mCell(P_SOCIAL_SECURITY) + _
        mCell(P_OTHER) * Entered(86) + mCell(P_EXEMPT) * Entered(89)
    If Entered(101) = 1 Then
        medicareCount = mCell(H_PRIMARY_MEDICARE) + mCell(H_SPOUSE_MEDICARE)
        If EnginePlan_Rule(RULE_DATED_HISTORY) Then
            irmaaSingle = ProjectedSingle(k)
        Else
            irmaaSingle = OlderSingle(k, medicareCount > 0)
        End If
        medical = 0
        medical = medical + mCell(H_OWN)
        medical = medical + mCell(H_PARTNER)
        medical = medical + mCell(H_DENTAL)
        medical = medical + mCell(H_PARTNER_DENTAL)
        medical = medical + mCell(H_OUT_OF_POCKET)
        medical = medical + mCell(H_CARE)
        ownerAlive = (Entered(121) = 1)
        If Not ownerAlive Then ownerAlive = hasSpouse
        surcharge = False
        If Not working And ownerAlive Then
            If Entered(121) = 1 Then
                surcharge = (age >= 65)
            Else
                surcharge = (spouseAge >= 65)
            End If
        End If
        qualified = 0
        If Not working And ownerAlive Then
            qualified = mCell(H_DENTAL) + mCell(H_PARTNER_DENTAL) + mCell(H_CARE) * Entered(124)
            If mCell(H_FIRST) = CODE_COVERAGE_COBRA Then
                qualified = qualified + mCell(H_OWN)
            Else
                qualified = qualified + 0
            End If
            If mCell(H_SECOND) = CODE_COVERAGE_COBRA Then
                qualified = qualified + mCell(H_PARTNER)
            Else
                qualified = qualified + 0
            End If
            If surcharge Then
                qualified = qualified + (mCell(H_PRIMARY_MEDICARE) * Entered(108) + _
                    mCell(H_SPOUSE_MEDICARE) * Entered(109)) * mMedicalIndex(k)
            End If
        End If
        legacy = 0
    Else
        medicareCount = 0
        irmaaSingle = singleFiler
        legacy = 0
        If age >= 65 Then legacy = 1 + OneIf(hasSpouse And spouseAge >= 65)
        If EnginePlan_Has(130) Then
            legacy = OneIf(Not working) * (OneIf(age >= 65) + OneIf(hasSpouse And spouseAge >= 65))
        End If
        If working Then
            medical = mCell(P_CARE)
        Else
            If Not mBudgetHeld Then Refuse "The simple healthcare budget was not computed."
            medical = mCell(H_BUDGET)
        End If
        If working Then
            qualified = 0
            surcharge = False
        Else
            qualified = medical
            surcharge = True
        End If
    End If
    divisorValue = 0
    If ownerAge >= MaxOf(72, Entered(67)) Then divisorValue = Divisor(MinOf(ownerAge, 120) - 72)
    seppOwnerAge = EnginePlan_Whole(Entered(7 + owner)) + _
        MaxOf(1, EnginePlan_Whole(Entered(10)) - EnginePlan_Whole(Entered(8)))
    sepp = False
    If Entered(68) = 1 And Not working Then
        If seppOwnerAge < 60 Then sepp = (ownerAge < MaxOf(60, seppOwnerAge + 5))
    End If
    present = 0
    low = 0
    high = 0
    If EnginePlan_LawHas(254, COLUMN_B) Then
        present = 1
        If mCell(P_YEAR) >= FIRST_PUBLISHED_YEAR Then
            startRow = 260
            If singleFiler Then startRow = 262
            factor = mCell(P_TAX_INDEX) / (1 + mDatingRate(k))
            limit = EnginePlan_Law(254, COLUMN_B) * factor
            catchup = EnginePlan_Law(255, COLUMN_B) * factor
        Else
            startRow = 256
            If singleFiler Then startRow = 258
            factor = mCell(P_TAX_INDEX)
            limit = EnginePlan_Law(61, COLUMN_B) * factor
            catchup = EnginePlan_Law(62, COLUMN_B) * factor
        End If
        low = EnginePlan_Law(startRow, COLUMN_B) * factor
        high = EnginePlan_Law(startRow + 1, COLUMN_B) * factor
    Else
        limit = EnginePlan_Law(61, COLUMN_B) * mCell(P_CPI)
        catchup = EnginePlan_Law(62, COLUMN_B) * mCell(P_CPI)
    End If
    core = mCell(P_SPENDING)
    flexible = MaxOf(0, core - fixed)
    mFact(k, FACT_YEAR) = mCell(P_YEAR)
    mFact(k, FACT_STEP) = mCell(P_STEP)
    mFact(k, FACT_HOUSEHOLD) = mCell(P_HOUSEHOLD)
    mFact(k, FACT_AGE) = age
    mFact(k, FACT_SPOUSE_AGE) = spouseAge
    mFact(k, FACT_OWNER_AGE) = ownerAge
    mFact(k, FACT_WORKING) = OneIf(working)
    mFact(k, FACT_FILING_STATUS) = mCell(P_FILING)
    mFact(k, FACT_SURVIVOR) = OneIf(survivor)
    mFact(k, FACT_HAS_SPOUSE) = OneIf(hasSpouse)
    mFact(k, FACT_CPI) = mCell(P_CPI)
    mFact(k, FACT_TAX_INDEX) = mCell(P_TAX_INDEX)
    mFact(k, FACT_MEDICAL_INDEX) = mMedicalIndex(k)
    mFact(k, FACT_WAGES) = mCell(P_WAGES)
    mFact(k, FACT_PRIMARY_WAGES) = mCell(P_PRIMARY_WAGES)
    mFact(k, FACT_SPOUSE_WAGES) = mCell(P_SPOUSE_WAGES)
    mFact(k, FACT_DEFERRAL) = mCell(P_DEFERRAL)
    mFact(k, FACT_HSA_CONTRIBUTION) = mCell(P_HSA)
    mFact(k, FACT_MATCH) = mCell(P_MATCH)
    mFact(k, FACT_SOCIAL_SECURITY) = mCell(P_SOCIAL_SECURITY)
    mFact(k, FACT_OTHER_INCOME) = mCell(P_OTHER)
    mFact(k, FACT_EXEMPT) = mCell(P_EXEMPT)
    mFact(k, FACT_CASH_INCOME) = cashIncome
    mFact(k, FACT_CORE_SPENDING) = core
    mFact(k, FACT_FIXED_SPENDING) = core - flexible
    mFact(k, FACT_FLEXIBLE_BASE) = flexible
    mFact(k, FACT_ONE_OFF) = mCell(P_ONE_OFF)
    mFact(k, FACT_MEDICAL) = medical
    mFact(k, FACT_QUALIFIED_MEDICAL) = qualified
    mFact(k, FACT_LONG_TERM_CARE) = mCell(H_CARE)
    mFact(k, FACT_MEDICARE_COUNT) = medicareCount
    mFact(k, FACT_SURCHARGE_QUALIFIES) = OneIf(surcharge)
    mFact(k, FACT_LEGACY_IRMAA_COUNT) = legacy
    mFact(k, FACT_IRMAA_SINGLE) = OneIf(irmaaSingle)
    mFact(k, FACT_ACA_ACTUAL) = mCell(H_ACTUAL)
    mFact(k, FACT_ACA_BENCHMARK) = mCell(H_BENCHMARK)
    mFact(k, FACT_ACA_GUIDELINE) = mCell(H_GUIDELINE)
    mFact(k, FACT_ROTH_TARGET) = 0
    If working Then mFact(k, FACT_ROTH_TARGET) = Entered(35) * mCell(P_CPI)
    If age >= 50 Then
        mFact(k, FACT_SAVINGS_CAPACITY_PRIMARY) = limit + catchup
    Else
        mFact(k, FACT_SAVINGS_CAPACITY_PRIMARY) = limit + 0
    End If
    mFact(k, FACT_SAVINGS_CAPACITY_SPOUSE) = 0
    If hasSpouse Then
        If spouseAge >= 50 Then
            mFact(k, FACT_SAVINGS_CAPACITY_SPOUSE) = limit + catchup
        Else
            mFact(k, FACT_SAVINGS_CAPACITY_SPOUSE) = limit + 0
        End If
    End If
    mFact(k, FACT_ROTH_PHASEOUT_PRESENT) = present
    mFact(k, FACT_ROTH_PHASEOUT_LOW) = low
    mFact(k, FACT_ROTH_PHASEOUT_HIGH) = high
    mFact(k, FACT_SAVINGS_SHARE) = 1
    If hasSpouse Then mFact(k, FACT_SAVINGS_SHARE) = Entered(91)
    mFact(k, FACT_RMD_DIVISOR) = divisorValue
    mFact(k, FACT_SEPP_WINDOW) = OneIf(sepp)
    mFact(k, FACT_DATING_RATE) = mDatingRate(k)
End Sub

' Port of facts.plan_facts: every year's facts at full precision. With onSamples False every
' plan year has the entered inflation rate; with it True each has its rate in the Samples
' block. The 44 computed law cells are put in place first (EnginePolicy_LawCells).
Public Sub EngineFacts_Build(ByVal onSamples As Boolean)
    Dim k As Long
    EnginePolicy_LawCells
    Calendar onSamples
    InputRows
    Assumptions
    OpeningPosition
    If mYearTotal > 0 Then ReDim mFact(1 To mYearTotal, 1 To FACT_TOTAL)
    For k = 1 To mYearTotal
        YearCells k
        YearFacts k
    Next k
    BindPayroll
End Sub

' How many plan years the facts hold.
' Python: len(PlanFacts.years) of facts.plan_facts.
Public Function EngineFacts_YearTotal() As Long
    EngineFacts_YearTotal = mYearTotal
End Function

' One fact of plan year k (1 to EngineFacts_YearTotal) by its place, FACT_YEAR to FACT_DATING_RATE.
' Python: the fields of facts.YearFacts, as engine_fixture.expected_facts writes them.
Public Function EngineFacts_Year(ByVal k As Long, ByVal place As Long) As Double
    If k < 1 Or k > mYearTotal Then Refuse "No such plan year."
    EngineFacts_Year = mFact(k, place)
End Function

' One opening fact by its place, OPENING_YEAR to OPENING_TAX_PAYABLE.
' Python: the fields of facts.OpeningFacts.
Public Function EngineFacts_Opening(ByVal place As Long) As Double
    EngineFacts_Opening = mOpening(place)
End Function

' One assumption by its place, ASSUME_RETURNS_WORKING_TAXABLE to ASSUME_YEARS.
' Python: the fields of facts.Assumptions.
Public Function EngineFacts_Assume(ByVal place As Long) As Double
    EngineFacts_Assume = mAssume(place)
End Function

' ---- Confirmed payroll: tools/risk_engine/annual_payroll.py ----

' Whole cents as dollars: one division by 100, as each amount of AnnualPay.from_quote is made.
Private Function Dollars(ByVal cents As Double) As Double
    Dollars = cents / 100
End Function

' Port of annual_payroll._cents for a wage below WAGE_LIMIT: Decimal(str(x)) rounded half up
' at two places. str(x) is the shortest decimal text that reads back as x, so it is at or past a
' half-cent bound (2c + 1) / 200 exactly when x is at or past the double nearest that bound: the
' bound has at most 15 digits, so it is the shortest text of its own double, and the shortest
' text rises with x. The cents are therefore the first c whose upper bound is above |x|. The
' search starts one below Int(|x| * 100), which the product's rounding cannot push past the
' answer. A negative wage rounds away from zero, and a zero result is the plain zero, as int() gives.
Private Function WageCents(ByVal x As Double) As Double
    Dim size As Double
    Dim c As Double
    size = Abs(x)
    c = MaxOf(0, Int(size * 100) - 1)
    Do While size >= (2 * c + 1) / 200
        c = c + 1
    Loop
    If x < 0 Then
        If c > 0 Then c = -c
    End If
    WageCents = c
End Function

' The payroll column of one owner: the primary's, or the spouse's PAYROLL_OWNER_COLUMNS further on.
' Python: the attribute of quote.primary or quote.spouse.
Private Function OwnerColumn(ByVal owner As Long, ByVal primaryColumn As Long) As Long
    OwnerColumn = primaryColumn
    If owner = 2 Then OwnerColumn = primaryColumn + PAYROLL_OWNER_COLUMNS
End Function

' One whole amount of one owner's receipt in payroll row r.
' Python: an int attribute of a PayrollEarnerQuote or of its workplace or hsa quote.
Private Function OwnerCents(ByVal r As Long, ByVal owner As Long, ByVal primaryColumn As Long) As Double
    OwnerCents = EnginePlan_PayrollWhole(r, OwnerColumn(owner, primaryColumn))
End Function

' Whether one owner of payroll row r has a workplace plan, or a health savings account.
' Python: "earner.workplace is not None" and "earner.hsa is not None".
Private Function OwnerHas(ByVal r As Long, ByVal owner As Long, ByVal primaryColumn As Long) As Boolean
    OwnerHas = EnginePlan_PayrollFlag(r, OwnerColumn(owner, primaryColumn))
End Function

' Port of AnnualPay.from_quote: check the receipt in payroll row r against plan year k, then
' compute the year's payroll values. Each refusal has Python's reason and comes in Python's order.
Private Sub YearPay(ByVal k As Long, ByVal r As Long)
    Dim california As Boolean
    Dim joint As Boolean
    Dim hasFixed As Boolean
    Dim unverified As Boolean
    Dim owners As Long
    Dim owner As Long
    Dim quoteYear As Double
    Dim limit As Double
    Dim wage(1 To 2) As Double
    Dim observed(1 To 2) As Double
    Dim federal As Double
    Dim ordinary As Double
    Dim stateWages As Double
    Dim payroll As Double
    Dim sdi As Double
    Dim traditional As Double
    Dim match As Double
    Dim hsa As Double
    california = EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_STATE, "CA")
    If Not california Then
        If Not EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_STATE, "FL") Then
            If Not EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_STATE, "KS") Then
                If Not EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_STATE, "TX") Then
                    Refuse "The annual payroll adapter requires a reviewed state."
                End If
            End If
        End If
    End If
    joint = (mFact(k, FACT_FILING_STATUS) = CODE_FILING_STATUS_MFJ)
    quoteYear = EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_QUOTE_YEAR)
    If quoteYear <> mFact(k, FACT_YEAR) Then Refuse "Payroll must match the annual return year, filing status and state."
    If joint Then
        If Not EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_FILING_STATUS, "MFJ") Then
            Refuse "Payroll must match the annual return year, filing status and state."
        End If
    ElseIf Not EnginePlan_PayrollIsText(r, PAYROLL_COLUMN_FILING_STATUS, "Single") Then
        Refuse "Payroll must match the annual return year, filing status and state."
    End If
    If EnginePlan_PayrollHas(r, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES) <> california Then
        Refuse "Payroll must match the annual return year, filing status and state."
    End If
    owners = 1
    If EnginePlan_PayrollFlag(r, PAYROLL_COLUMN_SPOUSE) Then owners = 2
    If (owners = 2) <> joint Then Refuse "Payroll must match the confirmed year-end ages for each active owner."
    For owner = 1 To owners
        If Not EnginePlan_PayrollHas(r, OwnerColumn(owner, PAYROLL_COLUMN_PRIMARY_AGE)) Then
            Refuse "Payroll must match the confirmed year-end ages for each active owner."
        End If
    Next owner
    If OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_AGE) <> mFact(k, FACT_AGE) Then
        Refuse "Payroll must match the confirmed year-end ages for each active owner."
    End If
    If joint Then
        If OwnerCents(r, 2, PAYROLL_COLUMN_PRIMARY_AGE) <> mFact(k, FACT_SPOUSE_AGE) Then
            Refuse "Payroll must match the confirmed year-end ages for each active owner."
        End If
    End If
    wage(1) = mFact(k, FACT_PRIMARY_WAGES)
    wage(2) = mFact(k, FACT_SPOUSE_WAGES)
    limit = 1000000
    limit = limit * 1000000
    observed(2) = 0
    For owner = 1 To 2
        If Not (Abs(wage(owner)) < limit) Then
            Refuse "Payroll cannot be matched with projected wages of a trillion dollars or more."
        End If
        If owner <= owners Then observed(owner) = OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_GROSS)
    Next owner
    If observed(1) <> WageCents(wage(1)) Then Refuse "Payroll must match the projected wages for each earner."
    If observed(2) <> WageCents(wage(2)) Then Refuse "Payroll must match the projected wages for each earner."
    hasFixed = False
    unverified = (quoteYear <> FIXED_POSTING_YEAR Or california)
    For owner = 1 To owners
        If OwnerHas(r, owner, PAYROLL_COLUMN_PRIMARY_WORKPLACE) Then
            If OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_COMMITTED) <> 0 Then
                Refuse "Payroll must classify existing committed contributions before posting them."
            End If
            If EnginePlan_PayrollHas(r, OwnerColumn(owner, PAYROLL_COLUMN_PRIMARY_FIXED_EMPLOYER)) Then hasFixed = True
            If OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_ROTH) <> 0 Then unverified = True
        End If
        If OwnerHas(r, owner, PAYROLL_COLUMN_PRIMARY_HSA) Then unverified = True
    Next owner
    If hasFixed And unverified Then Refuse "Confirmed fixed employer deposits require a verified annual posting."
    federal = 0
    stateWages = 0
    traditional = 0
    match = 0
    hsa = 0
    For owner = 1 To owners
        federal = federal + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES)
        If california Then
            If EnginePlan_PayrollHas(r, OwnerColumn(owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)) Then
                stateWages = stateWages + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)
            End If
        End If
        If OwnerHas(r, owner, PAYROLL_COLUMN_PRIMARY_WORKPLACE) Then
            traditional = traditional + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_TRADITIONAL)
            match = match + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_MATCH)
            mPay(k, PAY_WORKPLACE_ROTH_PRIMARY + owner - 1) = Dollars(OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_ROTH))
            If hasFixed Then
                If EnginePlan_PayrollHas(r, OwnerColumn(owner, PAYROLL_COLUMN_PRIMARY_FIXED_EMPLOYER)) Then
                    mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY + owner - 1) = _
                        OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_FIXED_EMPLOYER)
                End If
            End If
        End If
        If OwnerHas(r, owner, PAYROLL_COLUMN_PRIMARY_HSA) Then
            hsa = hsa + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT)
        End If
    Next owner
    ordinary = federal - EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_DIRECT_HSA)
    payroll = EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_SOCIAL_SECURITY) + EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_MEDICARE) _
        + EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_ADDITIONAL_MEDICARE)
    sdi = EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_SDI)
    mPay(k, PAY_PRE_TAX_CASH) = Dollars(EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_NET_CASH) + payroll + sdi)
    mPay(k, PAY_FEDERAL_INCOME) = Dollars(ordinary)
    mPay(k, PAY_FEDERAL_COMPENSATION) = Dollars(federal)
    If california Then mPay(k, PAY_CALIFORNIA_ADDBACK) = Dollars(stateWages - ordinary)
    mPay(k, PAY_FEDERAL_PAYROLL_TAX) = Dollars(payroll)
    mPay(k, PAY_SDI) = Dollars(sdi)
    mPay(k, PAY_TRADITIONAL_DEFERRAL) = Dollars(traditional)
    mPay(k, PAY_EMPLOYER_MATCH) = Dollars(match)
    mPay(k, PAY_HSA_DEPOSIT) = Dollars(hsa)
    mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT) = OneIf(hasFixed)
    mPayHeld(k) = True
End Sub

' Port of the payroll part of AnnualModel._bind: with a Payroll block, every working year has
' its row and every row its working year, then each receipt is bound in year order.
Private Sub BindPayroll()
    Dim k As Long
    Dim r As Long
    Dim total As Long
    Dim bound As Long
    If mYearTotal < 1 Then Exit Sub
    ReDim mPayHeld(1 To mYearTotal)
    ReDim mPay(1 To mYearTotal, 1 To PAY_TOTAL)
    total = EnginePlan_PayrollTotal()
    If total = 0 Then Exit Sub
    bound = 0
    For k = 1 To mYearTotal
        If mFact(k, FACT_WORKING) = 1 Then
            bound = bound + 1
            If bound > total Then Refuse "Confirm dated payroll for every working year."
            If EnginePlan_PayrollWhole(bound, PAYROLL_COLUMN_YEAR) <> mFact(k, FACT_YEAR) Then
                Refuse "Confirm dated payroll for every working year."
            End If
        End If
    Next k
    If bound <> total Then Refuse "Confirm dated payroll for every working year."
    r = 0
    For k = 1 To mYearTotal
        If mFact(k, FACT_WORKING) = 1 Then
            r = r + 1
            YearPay k, r
        End If
    Next k
End Sub

' True when plan year k has confirmed payroll.
' Python: "year in AnnualModel.confirmed_payroll", the test of AnnualModel._payroll_for_period.
Public Function EngineFacts_PayConfirmed(ByVal k As Long) As Boolean
    If k < 1 Or k > mYearTotal Then Refuse "No such plan year."
    EngineFacts_PayConfirmed = mPayHeld(k)
End Function

' One payroll value of a confirmed plan year k by its place, PAY_PRE_TAX_CASH to PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_SPOUSE.
' Python: the fields of annual_payroll.AnnualPay, as engine_fixture.payroll_values writes them. The fixed
' employer deposits are a present flag and one amount an owner, zero for an owner with none.
Public Function EngineFacts_Pay(ByVal k As Long, ByVal place As Long) As Double
    If Not EngineFacts_PayConfirmed(k) Then Refuse "The plan year has no confirmed payroll."
    EngineFacts_Pay = mPay(k, place)
End Function
