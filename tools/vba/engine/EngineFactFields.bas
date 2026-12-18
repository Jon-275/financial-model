Attribute VB_Name = "EngineFactFields"
Option Explicit

' Facts field indexes, text codes and input block layouts. Written by tools/engine_fields.py
' from contracts/engine_facts.json: do not edit by hand. This module holds constants only.
'
' A fact travels as a Double. A whole number, a flag (0 or 1) and a code are whole values.
' Zero is never a code. A constant is a value's place in its group, from 1. Its index in the
' facts field list of the parity harness is the group's FACTS_BASE constant plus its own.
'
' The input blocks load in this order: Plan, Law, Mix, OneOffs, Rules, Market, View, Samples.
' A plan with confirmed payroll has one more after them: Payroll.

' Codes: household
Public Const CODE_HOUSEHOLD_SINGLE As Long = 1
Public Const CODE_HOUSEHOLD_JOINT As Long = 2
Public Const CODE_HOUSEHOLD_SURVIVOR As Long = 3

' Codes: filing_status
Public Const CODE_FILING_STATUS_SINGLE As Long = 1
Public Const CODE_FILING_STATUS_MFJ As Long = 2

' Codes: phase
Public Const CODE_PHASE_START As Long = 1
Public Const CODE_PHASE_WORKING As Long = 2
Public Const CODE_PHASE_BRIDGE As Long = 3
Public Const CODE_PHASE_PRE_MEDICARE As Long = 4
Public Const CODE_PHASE_MEDICARE As Long = 5

' Codes: coverage
Public Const CODE_COVERAGE_NONE As Long = 1
Public Const CODE_COVERAGE_MARKETPLACE As Long = 2
Public Const CODE_COVERAGE_OTHER As Long = 3
Public Const CODE_COVERAGE_COBRA As Long = 4
Public Const CODE_COVERAGE_MEDICARE As Long = 5
Public Const CODE_COVERAGE_LEGACY_BUDGET As Long = 6
Public Const CODE_COVERAGE_WORKING_BUDGET As Long = 7
Public Const CODE_COVERAGE_NOT_COVERED As Long = 8

' Input block layouts
Public Const PLAN_ROW_TOTAL As Long = 141
Public Const LAW_ROW_TOTAL As Long = 265
Public Const LAW_COLUMN_TOTAL As Long = 8
Public Const MIX_ROW_ASSET_NAMES As Long = 1
Public Const MIX_ROW_MEANS As Long = 2
Public Const MIX_ROW_VOLATILITIES As Long = 3
Public Const MIX_ROW_ORDINARY_YIELDS As Long = 4
Public Const MIX_ROW_QUALIFIED_YIELDS As Long = 5
Public Const MIX_ROW_CORRELATION As Long = 6
Public Const MIX_ACCOUNT_TOTAL As Long = 4
Public Const MIX_FIXED_ROWS As Long = 13
Public Const ONEOFF_COLUMN_YEAR As Long = 1
Public Const ONEOFF_COLUMN_AMOUNT As Long = 2
Public Const RULE_REAL_WAGE_GROWTH As Long = 1
Public Const RULE_BENEFIT_FLOOR As Long = 2
Public Const RULE_RETAINED_BASIS As Long = 3
Public Const RULE_DATED_HISTORY As Long = 4
Public Const RULE_TOTAL As Long = 4
Public Const MARKET_ROW_STRESS_YEARS As Long = 1
Public Const MARKET_ROW_GUARDRAIL_1 As Long = 2
Public Const MARKET_ROW_GUARDRAIL_2 As Long = 3
Public Const MARKET_ROW_GUARDRAIL_3 As Long = 4
Public Const MARKET_ROW_RETURN_BASIS As Long = 5
Public Const MARKET_ROW_PAIRS As Long = 6
Public Const MARKET_ROW_SEED As Long = 7
Public Const MARKET_ROW_VOLATILITY As Long = 8
Public Const MARKET_ROW_VARY_INFLATION As Long = 9
Public Const MARKET_ROW_INFLATION_SD As Long = 10
Public Const MARKET_ROW_PERSISTENCE As Long = 11
Public Const MARKET_ROW_INFLATION_LOWER As Long = 12
Public Const MARKET_ROW_INFLATION_UPPER As Long = 13
Public Const MARKET_ROW_STRESS_RETURNS As Long = 14
Public Const MARKET_FIXED_ROWS As Long = 13
Public Const PAYROLL_COLUMN_STATE As Long = 1
Public Const PAYROLL_COLUMN_YEAR As Long = 2
Public Const PAYROLL_COLUMN_QUOTE_YEAR As Long = 3
Public Const PAYROLL_COLUMN_FILING_STATUS As Long = 4
Public Const PAYROLL_COLUMN_NET_CASH As Long = 5
Public Const PAYROLL_COLUMN_SOCIAL_SECURITY As Long = 6
Public Const PAYROLL_COLUMN_MEDICARE As Long = 7
Public Const PAYROLL_COLUMN_ADDITIONAL_MEDICARE As Long = 8
Public Const PAYROLL_COLUMN_SDI As Long = 9
Public Const PAYROLL_COLUMN_DIRECT_HSA As Long = 10
Public Const PAYROLL_COLUMN_SPOUSE As Long = 11
Public Const PAYROLL_COLUMN_PRIMARY_AGE As Long = 12
Public Const PAYROLL_COLUMN_PRIMARY_GROSS As Long = 13
Public Const PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES As Long = 14
Public Const PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES As Long = 15
Public Const PAYROLL_COLUMN_PRIMARY_WORKPLACE As Long = 16
Public Const PAYROLL_COLUMN_PRIMARY_COMMITTED As Long = 17
Public Const PAYROLL_COLUMN_PRIMARY_FIXED_EMPLOYER As Long = 18
Public Const PAYROLL_COLUMN_PRIMARY_ROTH As Long = 19
Public Const PAYROLL_COLUMN_PRIMARY_TRADITIONAL As Long = 20
Public Const PAYROLL_COLUMN_PRIMARY_MATCH As Long = 21
Public Const PAYROLL_COLUMN_PRIMARY_HSA As Long = 22
Public Const PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT As Long = 23
Public Const PAYROLL_OWNER_COLUMNS As Long = 12
Public Const PAYROLL_COLUMN_TOTAL As Long = 35

' Where each group starts in the facts field list
Public Const FACTS_BASE_YEAR As Long = 0
Public Const FACTS_BASE_POLICY As Long = 51
Public Const FACTS_BASE_OPENING As Long = 105
Public Const FACTS_BASE_ASSUMPTIONS As Long = 127
Public Const FACTS_BASE_LAW As Long = 140
Public Const FACTS_BASE_PAYROLL As Long = 184
Public Const FACTS_FIELD_TOTAL As Long = 198

' Year: risk_engine.facts.YearFacts
Public Const FACT_YEAR As Long = 1
Public Const FACT_STEP As Long = 2
Public Const FACT_HOUSEHOLD As Long = 3
Public Const FACT_AGE As Long = 4
Public Const FACT_SPOUSE_AGE As Long = 5
Public Const FACT_OWNER_AGE As Long = 6
Public Const FACT_WORKING As Long = 7
Public Const FACT_FILING_STATUS As Long = 8
Public Const FACT_SURVIVOR As Long = 9
Public Const FACT_HAS_SPOUSE As Long = 10
Public Const FACT_CPI As Long = 11
Public Const FACT_TAX_INDEX As Long = 12
Public Const FACT_MEDICAL_INDEX As Long = 13
Public Const FACT_BASELINE_TAXABLE As Long = 14
Public Const FACT_BASELINE_TRADITIONAL As Long = 15
Public Const FACT_BASELINE_ROTH As Long = 16
Public Const FACT_BASELINE_HSA As Long = 17
Public Const FACT_WAGES As Long = 18
Public Const FACT_PRIMARY_WAGES As Long = 19
Public Const FACT_SPOUSE_WAGES As Long = 20
Public Const FACT_DEFERRAL As Long = 21
Public Const FACT_HSA_CONTRIBUTION As Long = 22
Public Const FACT_MATCH As Long = 23
Public Const FACT_SOCIAL_SECURITY As Long = 24
Public Const FACT_OTHER_INCOME As Long = 25
Public Const FACT_EXEMPT As Long = 26
Public Const FACT_CASH_INCOME As Long = 27
Public Const FACT_CORE_SPENDING As Long = 28
Public Const FACT_FIXED_SPENDING As Long = 29
Public Const FACT_FLEXIBLE_BASE As Long = 30
Public Const FACT_ONE_OFF As Long = 31
Public Const FACT_MEDICAL As Long = 32
Public Const FACT_QUALIFIED_MEDICAL As Long = 33
Public Const FACT_LONG_TERM_CARE As Long = 34
Public Const FACT_MEDICARE_COUNT As Long = 35
Public Const FACT_SURCHARGE_QUALIFIES As Long = 36
Public Const FACT_LEGACY_IRMAA_COUNT As Long = 37
Public Const FACT_IRMAA_SINGLE As Long = 38
Public Const FACT_ACA_ACTUAL As Long = 39
Public Const FACT_ACA_BENCHMARK As Long = 40
Public Const FACT_ACA_GUIDELINE As Long = 41
Public Const FACT_ROTH_TARGET As Long = 42
Public Const FACT_SAVINGS_CAPACITY_PRIMARY As Long = 43
Public Const FACT_SAVINGS_CAPACITY_SPOUSE As Long = 44
Public Const FACT_ROTH_PHASEOUT_PRESENT As Long = 45
Public Const FACT_ROTH_PHASEOUT_LOW As Long = 46
Public Const FACT_ROTH_PHASEOUT_HIGH As Long = 47
Public Const FACT_SAVINGS_SHARE As Long = 48
Public Const FACT_RMD_DIVISOR As Long = 49
Public Const FACT_SEPP_WINDOW As Long = 50
Public Const FACT_DATING_RATE As Long = 51
Public Const FACT_TOTAL As Long = 51

' Policy: engine_fixture.federal_policy over risk_engine.tax.TaxTables.for_year
Public Const POLICY_FEDERAL_DEDUCTION As Long = 1
Public Const POLICY_LOSS_LIMIT As Long = 2
Public Const POLICY_SS_LOW As Long = 3
Public Const POLICY_SS_HIGH As Long = 4
Public Const POLICY_SS_LOW_RATE As Long = 5
Public Const POLICY_SS_HIGH_RATE As Long = 6
Public Const POLICY_NIIT_RATE As Long = 7
Public Const POLICY_NIIT_THRESHOLD As Long = 8
Public Const POLICY_AMT_EXEMPTION As Long = 9
Public Const POLICY_AMT_PHASEOUT As Long = 10
Public Const POLICY_AMT_PHASEOUT_RATE As Long = 11
Public Const POLICY_AMT_THRESHOLD As Long = 12
Public Const POLICY_AMT_RATE As Long = 13
Public Const POLICY_AMT_UPPER_RATE As Long = 14
Public Const POLICY_PAYROLL_WAGE_CAP As Long = 15
Public Const POLICY_PAYROLL_SS_RATE As Long = 16
Public Const POLICY_PAYROLL_MEDICARE_RATE As Long = 17
Public Const POLICY_PAYROLL_ADD_MEDICARE_RATE As Long = 18
Public Const POLICY_PAYROLL_ADD_MEDICARE_THRESHOLD As Long = 19
Public Const POLICY_SENIOR_DEDUCTION_COUNT As Long = 20
Public Const POLICY_ORDINARY_FLOOR_1 As Long = 21
Public Const POLICY_ORDINARY_FLOOR_2 As Long = 22
Public Const POLICY_ORDINARY_FLOOR_3 As Long = 23
Public Const POLICY_ORDINARY_FLOOR_4 As Long = 24
Public Const POLICY_ORDINARY_FLOOR_5 As Long = 25
Public Const POLICY_ORDINARY_FLOOR_6 As Long = 26
Public Const POLICY_ORDINARY_FLOOR_7 As Long = 27
Public Const POLICY_GAINS_FLOOR_1 As Long = 28
Public Const POLICY_GAINS_FLOOR_2 As Long = 29
Public Const POLICY_GAINS_FLOOR_3 As Long = 30
Public Const POLICY_ACA_BAND_1_START As Long = 31
Public Const POLICY_ACA_BAND_1_END As Long = 32
Public Const POLICY_ACA_BAND_1_LOW As Long = 33
Public Const POLICY_ACA_BAND_1_HIGH As Long = 34
Public Const POLICY_ACA_BAND_2_START As Long = 35
Public Const POLICY_ACA_BAND_2_END As Long = 36
Public Const POLICY_ACA_BAND_2_LOW As Long = 37
Public Const POLICY_ACA_BAND_2_HIGH As Long = 38
Public Const POLICY_ACA_BAND_3_START As Long = 39
Public Const POLICY_ACA_BAND_3_END As Long = 40
Public Const POLICY_ACA_BAND_3_LOW As Long = 41
Public Const POLICY_ACA_BAND_3_HIGH As Long = 42
Public Const POLICY_ACA_BAND_4_START As Long = 43
Public Const POLICY_ACA_BAND_4_END As Long = 44
Public Const POLICY_ACA_BAND_4_LOW As Long = 45
Public Const POLICY_ACA_BAND_4_HIGH As Long = 46
Public Const POLICY_ACA_BAND_5_START As Long = 47
Public Const POLICY_ACA_BAND_5_END As Long = 48
Public Const POLICY_ACA_BAND_5_LOW As Long = 49
Public Const POLICY_ACA_BAND_5_HIGH As Long = 50
Public Const POLICY_ACA_BAND_6_START As Long = 51
Public Const POLICY_ACA_BAND_6_END As Long = 52
Public Const POLICY_ACA_BAND_6_LOW As Long = 53
Public Const POLICY_ACA_BAND_6_HIGH As Long = 54
Public Const POLICY_TOTAL As Long = 54

' Opening: risk_engine.facts.OpeningFacts
Public Const OPENING_YEAR As Long = 1
Public Const OPENING_TAXABLE As Long = 2
Public Const OPENING_BASIS As Long = 3
Public Const OPENING_TRADITIONAL As Long = 4
Public Const OPENING_HSA As Long = 5
Public Const OPENING_ROTH_IRA_PRIMARY As Long = 6
Public Const OPENING_ROTH_IRA_SPOUSE As Long = 7
Public Const OPENING_ROTH_PLAN_PRIMARY As Long = 8
Public Const OPENING_ROTH_PLAN_SPOUSE As Long = 9
Public Const OPENING_REGULAR_PRIMARY As Long = 10
Public Const OPENING_REGULAR_SPOUSE As Long = 11
Public Const OPENING_CONVERSIONS_PRIMARY As Long = 12
Public Const OPENING_CONVERSIONS_SPOUSE As Long = 13
Public Const OPENING_SEASONED_PRIMARY As Long = 14
Public Const OPENING_SEASONED_SPOUSE As Long = 15
Public Const OPENING_FIRST_IRA_YEAR_PRIMARY As Long = 16
Public Const OPENING_FIRST_IRA_YEAR_SPOUSE As Long = 17
Public Const OPENING_FEDERAL_LOSS As Long = 18
Public Const OPENING_STATE_LOSS As Long = 19
Public Const OPENING_IRMAA_LOOKBACK_PRIOR_YEAR As Long = 20
Public Const OPENING_IRMAA_LOOKBACK_OPENING_YEAR As Long = 21
Public Const OPENING_TAX_PAYABLE As Long = 22
Public Const OPENING_TOTAL As Long = 22

' Assume: risk_engine.facts.Assumptions
Public Const ASSUME_RETURNS_WORKING_TAXABLE As Long = 1
Public Const ASSUME_RETURNS_WORKING_TRADITIONAL As Long = 2
Public Const ASSUME_RETURNS_WORKING_ROTH As Long = 3
Public Const ASSUME_RETURNS_WORKING_HSA As Long = 4
Public Const ASSUME_RETURNS_RETIRED_TAXABLE As Long = 5
Public Const ASSUME_RETURNS_RETIRED_TRADITIONAL As Long = 6
Public Const ASSUME_RETURNS_RETIRED_ROTH As Long = 7
Public Const ASSUME_RETURNS_RETIRED_HSA As Long = 8
Public Const ASSUME_YIELDS_WORKING_QUALIFIED As Long = 9
Public Const ASSUME_YIELDS_WORKING_INTEREST As Long = 10
Public Const ASSUME_YIELDS_RETIRED_QUALIFIED As Long = 11
Public Const ASSUME_YIELDS_RETIRED_INTEREST As Long = 12
Public Const ASSUME_YEARS As Long = 13
Public Const ASSUME_TOTAL As Long = 13

' Law: risk_engine.facts.law_cells formula cells
Public Const LAW_D6 As Long = 1
Public Const LAW_D7 As Long = 2
Public Const LAW_D8 As Long = 3
Public Const LAW_D9 As Long = 4
Public Const LAW_D10 As Long = 5
Public Const LAW_D11 As Long = 6
Public Const LAW_D12 As Long = 7
Public Const LAW_D17 As Long = 8
Public Const LAW_D18 As Long = 9
Public Const LAW_D19 As Long = 10
Public Const LAW_D30 As Long = 11
Public Const LAW_D31 As Long = 12
Public Const LAW_D32 As Long = 13
Public Const LAW_D33 As Long = 14
Public Const LAW_D34 As Long = 15
Public Const LAW_D35 As Long = 16
Public Const LAW_D36 As Long = 17
Public Const LAW_D37 As Long = 18
Public Const LAW_D38 As Long = 19
Public Const LAW_D144 As Long = 20
Public Const LAW_D145 As Long = 21
Public Const LAW_D146 As Long = 22
Public Const LAW_D147 As Long = 23
Public Const LAW_D148 As Long = 24
Public Const LAW_D149 As Long = 25
Public Const LAW_D150 As Long = 26
Public Const LAW_D154 As Long = 27
Public Const LAW_D155 As Long = 28
Public Const LAW_D156 As Long = 29
Public Const LAW_D160 As Long = 30
Public Const LAW_D161 As Long = 31
Public Const LAW_D162 As Long = 32
Public Const LAW_D163 As Long = 33
Public Const LAW_D164 As Long = 34
Public Const LAW_D165 As Long = 35
Public Const LAW_D166 As Long = 36
Public Const LAW_D167 As Long = 37
Public Const LAW_D168 As Long = 38
Public Const LAW_E89 As Long = 39
Public Const LAW_E90 As Long = 40
Public Const LAW_E91 As Long = 41
Public Const LAW_E92 As Long = 42
Public Const LAW_E93 As Long = 43
Public Const LAW_E94 As Long = 44
Public Const LAW_TOTAL As Long = 44

' Pay: risk_engine.annual_payroll.AnnualPay of a confirmed year
Public Const PAY_PRE_TAX_CASH As Long = 1
Public Const PAY_FEDERAL_INCOME As Long = 2
Public Const PAY_FEDERAL_COMPENSATION As Long = 3
Public Const PAY_CALIFORNIA_ADDBACK As Long = 4
Public Const PAY_FEDERAL_PAYROLL_TAX As Long = 5
Public Const PAY_SDI As Long = 6
Public Const PAY_TRADITIONAL_DEFERRAL As Long = 7
Public Const PAY_EMPLOYER_MATCH As Long = 8
Public Const PAY_HSA_DEPOSIT As Long = 9
Public Const PAY_WORKPLACE_ROTH_PRIMARY As Long = 10
Public Const PAY_WORKPLACE_ROTH_SPOUSE As Long = 11
Public Const PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT As Long = 12
Public Const PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY As Long = 13
Public Const PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_SPOUSE As Long = 14
Public Const PAY_TOTAL As Long = 14
