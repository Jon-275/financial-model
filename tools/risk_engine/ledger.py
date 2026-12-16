"""Ledger field constants, written by ``tools/ledger_fields.py``; do not edit by hand.

Change ``contracts/ledger_fields.json`` and run ``python tools/ledger_fields.py``. There is one
constant a field (``PROJECTION_GROSS_WAGES`` for ``projection.gross_wages``), ``BY_NAME`` finds a
field by its name and ``COLUMNS`` lists each sheet's fields from the left.
"""

from __future__ import annotations

from ledger_fields import Field

HEADER_ROW, FIRST_ROW, LAST_ROW = 4, 5, 130

PROJECTION_YEAR_INDEX = Field('projection.year_index', 'Projection', 'A', 'A', 1, 'Yr', 'count', 'integer', 'facts')
PROJECTION_CALENDAR_YEAR = Field('projection.calendar_year', 'Projection', 'B', 'B', 2, 'Calendar year', 'year', 'integer', 'facts')
PROJECTION_PRIMARY_AGE = Field('projection.primary_age', 'Projection', 'C', 'C', 3, 'Age You', 'age', 'integer', 'facts')
PROJECTION_SPOUSE_AGE = Field('projection.spouse_age', 'Projection', 'D', 'D', 4, 'Age Sp.', 'age', 'integer', 'facts')
PROJECTION_PHASE = Field('projection.phase', 'Projection', 'E', 'E', 5, 'Phase', 'text', 'text', 'facts')
PROJECTION_FILING_STATUS = Field('projection.filing_status', 'Projection', 'F', 'F', 6, 'Filing status', 'text', 'text', 'facts')
PROJECTION_INFLATION_INDEX = Field('projection.inflation_index', 'Projection', 'G', 'G', 7, 'Inflation index', 'index', 'number', 'facts')
PROJECTION_TAX_INDEX_FACTOR = Field('projection.tax_index_factor', 'Projection', 'H', 'H', 8, 'Tax index factor', 'index', 'number', 'facts')
PROJECTION_GROSS_WAGES = Field('projection.gross_wages', 'Projection', 'I', 'I', 9, 'Gross wages', 'usd_nominal', 'number', 'facts')
PROJECTION_401K_DEFERRALS = Field('projection.401k_deferrals', 'Projection', 'J', 'J', 10, '401(k) deferrals', 'usd_nominal', 'number', 'facts')
PROJECTION_HSA_CONTRIBUTION = Field('projection.hsa_contribution', 'Projection', 'K', 'K', 11, 'HSA contrib.', 'usd_nominal', 'number', 'facts')
PROJECTION_EMPLOYER_MATCH = Field('projection.employer_match', 'Projection', 'L', 'L', 12, 'Employer match', 'usd_nominal', 'number', 'facts')
PROJECTION_ROTH_IRA_SAVINGS_FUNDED = Field('projection.roth_ira_savings_funded', 'Projection', 'M', 'M', 13, 'Roth IRA savings funded', 'usd_nominal', 'number', 'settle')
PROJECTION_SOCIAL_SECURITY = Field('projection.social_security', 'Projection', 'N', 'N', 14, 'Social Security', 'usd_nominal', 'number', 'facts')
PROJECTION_OTHER_TAXABLE_INCOME = Field('projection.other_taxable_income', 'Projection', 'O', 'O', 15, 'Other taxable income', 'usd_nominal', 'number', 'facts')
PROJECTION_HSA_REIMBURSEMENT_FOR_ELIGIBLE_HEALTHCARE = Field('projection.hsa_reimbursement_for_eligible_healthcare', 'Projection', 'P', 'P', 16, 'HSA reimbursement for eligible healthcare', 'usd_nominal', 'number', 'facts')
PROJECTION_CASH_NEED_BEFORE_CURRENT_TAX = Field('projection.cash_need_before_current_tax', 'Projection', 'Q', 'Q', 17, 'Cash need before current tax', 'usd_nominal', 'number', 'facts')
PROJECTION_72T_SEPP_PAYMENT = Field('projection.72t_sepp_payment', 'Projection', 'R', 'R', 18, '72(t) SEPP payment', 'usd_nominal', 'number', 'facts')
PROJECTION_RMD_REQUIRED = Field('projection.rmd_required', 'Projection', 'S', 'S', 19, 'RMD required', 'usd_nominal', 'number', 'facts')
PROJECTION_FORCED_DISTRIBUTIONS = Field('projection.forced_distributions', 'Projection', 'T', 'T', 20, 'Forced distributions', 'usd_nominal', 'number', 'facts')
PROJECTION_ORDINARY_INCOME_HEADROOM = Field('projection.ordinary_income_headroom', 'Projection', 'U', 'U', 21, 'Ordinary income headroom', 'usd_nominal', 'number', 'facts')
PROJECTION_TAXABLE_WITHDRAWAL = Field('projection.taxable_withdrawal', 'Projection', 'V', 'V', 22, 'Taxable withdrawal', 'usd_nominal', 'number', 'funding')
PROJECTION_TRADITIONAL_WITHDRAWAL = Field('projection.traditional_withdrawal', 'Projection', 'W', 'W', 23, 'Traditional withdrawal', 'usd_nominal', 'number', 'funding')
PROJECTION_ACCESSIBLE_ROTH_AT_YEAR_START = Field('projection.accessible_roth_at_year_start', 'Projection', 'X', 'X', 24, 'Accessible Roth at year start', 'usd_nominal', 'number', 'facts')
PROJECTION_ROTH_WITHDRAWAL = Field('projection.roth_withdrawal', 'Projection', 'Y', 'Y', 25, 'Roth withdrawal', 'usd_nominal', 'number', 'funding')
PROJECTION_ESSENTIAL_FUNDING_SHORTFALL = Field('projection.essential_funding_shortfall', 'Projection', 'Z', 'Z', 26, 'Essential funding shortfall', 'usd_nominal', 'number', 'settle')
PROJECTION_ROTH_CONVERSION = Field('projection.roth_conversion', 'Projection', 'AA', 'AA', 27, 'Roth conversion', 'usd_nominal', 'number', 'funding')
PROJECTION_BASIS_PER_TAXABLE_DOLLAR = Field('projection.basis_per_taxable_dollar', 'Projection', 'AB', 'AB', 28, 'Basis per taxable dollar', 'rate', 'number', 'facts')
PROJECTION_TAXABLE_ACCOUNT_INTEREST = Field('projection.taxable_account_interest', 'Projection', 'AC', 'AC', 29, 'Taxable a/c interest', 'usd_nominal', 'number', 'facts')
PROJECTION_NON_SOCIAL_SECURITY_ORDINARY_INCOME = Field('projection.non_social_security_ordinary_income', 'Projection', 'AD', 'AD', 30, 'Non-SS ordinary income', 'usd_nominal', 'number', 'funding')
PROJECTION_REALIZED_GAIN_OR_LOSS = Field('projection.realized_gain_or_loss', 'Projection', 'AE', 'AE', 31, 'Realized gain or loss', 'usd_nominal', 'number', 'funding')
PROJECTION_QUALIFIED_DIVIDENDS = Field('projection.qualified_dividends', 'Projection', 'AF', 'AF', 32, 'Qualified dividends', 'usd_nominal', 'number', 'facts')
PROJECTION_TAX_EXEMPT_INTEREST = Field('projection.tax_exempt_interest', 'Projection', 'AG', 'AG', 33, 'Tax-exempt interest', 'usd_nominal', 'number', 'facts')
PROJECTION_PROVISIONAL_INCOME = Field('projection.provisional_income', 'Projection', 'AH', 'AH', 34, 'Provisional income', 'usd_nominal', 'number', 'funding')
PROJECTION_TAXABLE_SOCIAL_SECURITY = Field('projection.taxable_social_security', 'Projection', 'AI', 'AI', 35, 'Taxable Social Security', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_ORDINARY_INCOME = Field('projection.federal_ordinary_income', 'Projection', 'AJ', 'AJ', 36, 'Fed ordinary income', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_AGI = Field('projection.federal_agi', 'Projection', 'AK', 'AK', 37, 'Fed AGI', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_STANDARD_DEDUCTION = Field('projection.federal_standard_deduction', 'Projection', 'AL', 'AL', 38, 'Fed std deduction', 'usd_nominal', 'number', 'policy')
PROJECTION_FEDERAL_ORDINARY_TAXABLE = Field('projection.federal_ordinary_taxable', 'Projection', 'AM', 'AM', 39, 'Fed ordinary taxable', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_ORDINARY_TAX = Field('projection.federal_ordinary_tax', 'Projection', 'AN', 'AN', 40, 'Fed ordinary tax', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_LTCG_TAX = Field('projection.federal_ltcg_tax', 'Projection', 'AO', 'AO', 41, 'Fed LTCG tax', 'usd_nominal', 'number', 'funding')
PROJECTION_NIIT = Field('projection.niit', 'Projection', 'AP', 'AP', 42, 'NIIT', 'usd_nominal', 'number', 'funding')
PROJECTION_ADDITIONAL_FEDERAL_AMT = Field('projection.additional_federal_amt', 'Projection', 'AQ', 'AQ', 43, 'Additional federal AMT', 'usd_nominal', 'number', 'funding')
PROJECTION_PAYROLL_TAX_BY_EARNER = Field('projection.payroll_tax_by_earner', 'Projection', 'AR', 'AR', 44, 'Payroll tax by earner', 'usd_nominal', 'number', 'funding')
PROJECTION_STATE_TAXABLE_INCOME = Field('projection.state_taxable_income', 'Projection', 'AS', 'AS', 45, 'State taxable income', 'usd_nominal', 'number', 'funding')
PROJECTION_STATE_INCOME_TAX = Field('projection.state_income_tax', 'Projection', 'AT', 'AT', 46, 'State income tax', 'usd_nominal', 'number', 'funding')
PROJECTION_STATE_PAYROLL_TAX = Field('projection.state_payroll_tax', 'Projection', 'AU', 'AU', 47, 'State payroll tax', 'usd_nominal', 'number', 'funding')
PROJECTION_CURRENT_YEAR_TAX = Field('projection.current_year_tax', 'Projection', 'AV', 'AV', 48, 'Current-year tax', 'usd_nominal', 'number', 'funding')
PROJECTION_SPENDING = Field('projection.spending', 'Projection', 'AW', 'AW', 49, 'Spending', 'usd_nominal', 'number', 'facts')
PROJECTION_ONE_OFF_EXPENSES = Field('projection.one_off_expenses', 'Projection', 'AX', 'AX', 50, 'One-off expenses', 'usd_nominal', 'number', 'facts')
PROJECTION_LONG_TERM_CARE = Field('projection.long_term_care', 'Projection', 'AY', 'AY', 51, 'Long-term care', 'usd_nominal', 'number', 'facts')
PROJECTION_IRMAA_SURCHARGE = Field('projection.irmaa_surcharge', 'Projection', 'AZ', 'AZ', 52, 'IRMAA surcharge', 'usd_nominal', 'number', 'facts')
PROJECTION_GROSS_HEALTHCARE_BEFORE_MARKETPLACE_CREDIT = Field('projection.gross_healthcare_before_marketplace_credit', 'Projection', 'BA', 'BA', 53, 'Gross healthcare before Marketplace credit', 'usd_nominal', 'number', 'facts')
PROJECTION_TAXABLE_SAVINGS_DEPOSITED = Field('projection.taxable_savings_deposited', 'Projection', 'BB', 'BB', 54, 'Taxable savings deposited', 'usd_nominal', 'number', 'settle')
PROJECTION_TAXABLE_BALANCE = Field('projection.taxable_balance', 'Projection', 'BC', 'BC', 55, 'Taxable balance', 'usd_nominal', 'number', 'settle')
PROJECTION_TAXABLE_COST_BASIS = Field('projection.taxable_cost_basis', 'Projection', 'BD', 'BD', 56, 'Taxable cost basis', 'usd_nominal', 'number', 'settle')
PROJECTION_TRADITIONAL_BALANCE = Field('projection.traditional_balance', 'Projection', 'BE', 'BE', 57, 'Traditional balance', 'usd_nominal', 'number', 'settle')
PROJECTION_ROTH_BALANCE = Field('projection.roth_balance', 'Projection', 'BF', 'BF', 58, 'Roth balance', 'usd_nominal', 'number', 'settle')
PROJECTION_HSA_BALANCE = Field('projection.hsa_balance', 'Projection', 'BG', 'BG', 59, 'HSA balance', 'usd_nominal', 'number', 'settle')
PROJECTION_TOTAL_PORTFOLIO = Field('projection.total_portfolio', 'Projection', 'BH', 'BH', 60, 'TOTAL PORTFOLIO', 'usd_nominal', 'number', 'settle')
PROJECTION_DEFERRED_TAX_ON_TRADITIONAL = Field('projection.deferred_tax_on_traditional', 'Projection', 'BI', 'BI', 61, 'Deferred tax on traditional', 'usd_nominal', 'number', 'settle')
PROJECTION_AFTER_TAX_NET_WORTH = Field('projection.after_tax_net_worth', 'Projection', 'BJ', 'BJ', 62, 'AFTER-TAX NET WORTH', 'usd_nominal', 'number', 'settle')
PROJECTION_FI_TARGET = Field('projection.fi_target', 'Projection', 'BK', 'BK', 63, 'FI target', 'usd_nominal', 'number', 'facts')
PROJECTION_ACA_MAGI = Field('projection.aca_magi', 'Projection', 'BL', 'BL', 64, 'ACA MAGI', 'usd_nominal', 'number', 'funding')
PROJECTION_MAGI_TO_FPL = Field('projection.magi_to_fpl', 'Projection', 'BM', 'BM', 65, 'MAGI as % of FPL', 'rate', 'number', 'funding')
PROJECTION_PORTFOLIO_IN_TODAYS_DOLLARS = Field('projection.portfolio_in_todays_dollars', 'Projection', 'BN', 'BN', 66, "Portfolio in today's $", 'usd_real', 'number', 'settle')
PROJECTION_NET_PORTFOLIO_CASH_FLOW = Field('projection.net_portfolio_cash_flow', 'Projection', 'BO', 'BO', 67, 'Net portfolio cash flow', 'usd_nominal', 'number', 'settle')
PROJECTION_IMPLIED_PORTFOLIO_RETURN = Field('projection.implied_portfolio_return', 'Projection', 'BP', 'BP', 68, 'Implied portfolio return', 'rate', 'number', 'settle')
PROJECTION_PORTFOLIO_IN_HORIZON = Field('projection.portfolio_in_horizon', 'Projection', 'BQ', 'BQ', 69, 'Portfolio in horizon', 'usd_nominal', 'number', 'settle')
PROJECTION_SHORTFALL_IN_HORIZON = Field('projection.shortfall_in_horizon', 'Projection', 'BR', 'BR', 70, 'Shortfall in horizon', 'usd_nominal', 'number', 'settle')
PROJECTION_FI_REACHED_FLAG = Field('projection.fi_reached_flag', 'Projection', 'BS', 'BS', 71, 'FI reached flag', 'flag', 'integer', 'settle')
PROJECTION_PRIMARY_WAGES = Field('projection.primary_wages', 'Projection', 'BT', 'BT', 72, 'Primary wages', 'usd_nominal', 'number', 'facts')
PROJECTION_SPOUSE_WAGES = Field('projection.spouse_wages', 'Projection', 'BU', 'BU', 73, 'Spouse wages', 'usd_nominal', 'number', 'facts')
PROJECTION_FEDERAL_CAPITAL_INCOME_IN_AGI = Field('projection.federal_capital_income_in_agi', 'Projection', 'BV', 'BV', 74, 'Federal capital income in AGI', 'usd_nominal', 'number', 'funding')
PROJECTION_FEDERAL_CAPITAL_LOSS_CARRYFORWARD = Field('projection.federal_capital_loss_carryforward', 'Projection', 'BW', 'BW', 75, 'Federal capital loss carryforward', 'usd_nominal', 'number', 'funding')
PROJECTION_CALIFORNIA_CAPITAL_INCOME_IN_AGI = Field('projection.california_capital_income_in_agi', 'Projection', 'BX', 'BX', 76, 'California capital income in AGI', 'usd_nominal', 'number', 'funding')
PROJECTION_CALIFORNIA_CAPITAL_LOSS_CARRYFORWARD = Field('projection.california_capital_loss_carryforward', 'Projection', 'BY', 'BY', 77, 'California capital loss carryforward', 'usd_nominal', 'number', 'funding')
PROJECTION_AMT_TAXABLE_AFTER_EXEMPTION = Field('projection.amt_taxable_after_exemption', 'Projection', 'BZ', 'BZ', 78, 'AMT taxable after exemption', 'usd_nominal', 'number', 'funding')
PROJECTION_AMT_INCOME_ELIGIBLE_FOR_GAIN_RATES = Field('projection.amt_income_eligible_for_gain_rates', 'Projection', 'CA', 'CA', 79, 'AMT income eligible for gain rates', 'usd_nominal', 'number', 'funding')
PROJECTION_TENTATIVE_MINIMUM_TAX = Field('projection.tentative_minimum_tax', 'Projection', 'CB', 'CB', 80, 'Tentative minimum tax', 'usd_nominal', 'number', 'funding')
PROJECTION_STATE_ADJUSTED_GROSS_INCOME = Field('projection.state_adjusted_gross_income', 'Projection', 'CC', 'CC', 81, 'State adjusted gross income', 'usd_nominal', 'number', 'funding')
PROJECTION_STATE_EXEMPTION_CREDIT = Field('projection.state_exemption_credit', 'Projection', 'CD', 'CD', 82, 'State exemption credit', 'usd_nominal', 'number', 'funding')
PROJECTION_TAXABLE_BASIS_REMOVED = Field('projection.taxable_basis_removed', 'Projection', 'CE', 'CE', 83, 'Taxable basis removed', 'usd_nominal', 'number', 'settle')
PROJECTION_BASIS_ADDED_TO_RETAINED_INVESTMENTS = Field('projection.basis_added_to_retained_investments', 'Projection', 'CF', 'CF', 84, 'Basis added to retained investments', 'usd_nominal', 'number', 'settle')
PROJECTION_SOCIAL_SECURITY_PRICE_INDEX = Field('projection.social_security_price_index', 'Projection', 'CG', 'CG', 85, 'Social Security price index', 'index', 'number', 'facts')
PROJECTION_HOUSEHOLD_PROFILE = Field('projection.household_profile', 'Projection', 'CH', 'CH', 86, 'Household profile', 'text', 'text', 'facts')
CASH_FLOW_YEAR = Field('cash_flow.year', 'Cash_Flow', 'A', 'A', 1, 'Year', 'year', 'integer', 'facts')
CASH_FLOW_AGE = Field('cash_flow.age', 'Cash_Flow', 'B', 'B', 2, 'Age', 'age', 'integer', 'facts')
CASH_FLOW_CASH_INCOME = Field('cash_flow.cash_income', 'Cash_Flow', 'C', 'C', 3, 'Cash income', 'usd_nominal', 'number', 'funding')
CASH_FLOW_REQUIRED_SPENDING = Field('cash_flow.required_spending', 'Cash_Flow', 'D', 'D', 4, 'Required spending', 'usd_nominal', 'number', 'facts')
CASH_FLOW_HSA_PAID = Field('cash_flow.hsa_paid', 'Cash_Flow', 'E', 'E', 5, 'HSA paid', 'usd_nominal', 'number', 'facts')
CASH_FLOW_OPENING_TAX_PAYABLE = Field('cash_flow.opening_tax_payable', 'Cash_Flow', 'F', 'F', 6, 'Opening tax payable', 'usd_nominal', 'number', 'facts')
CASH_FLOW_ROTH_TARGET = Field('cash_flow.roth_target', 'Cash_Flow', 'G', 'G', 7, 'Roth target', 'usd_nominal', 'number', 'facts')
CASH_FLOW_TAXABLE_AVAILABLE = Field('cash_flow.taxable_available', 'Cash_Flow', 'H', 'H', 8, 'Taxable available', 'usd_nominal', 'number', 'facts')
CASH_FLOW_TRADITIONAL_AVAILABLE = Field('cash_flow.traditional_available', 'Cash_Flow', 'I', 'I', 9, 'Traditional available', 'usd_nominal', 'number', 'facts')
CASH_FLOW_ROTH_AVAILABLE = Field('cash_flow.roth_available', 'Cash_Flow', 'J', 'J', 10, 'Roth available', 'usd_nominal', 'number', 'facts')
CASH_FLOW_GROSS_DRAW_CAPACITY = Field('cash_flow.gross_draw_capacity', 'Cash_Flow', 'K', 'K', 11, 'Gross draw capacity', 'usd_nominal', 'number', 'facts')
CASH_FLOW_FUNDING_STATUS = Field('cash_flow.funding_status', 'Cash_Flow', 'L', 'L', 12, 'Funding status', 'text', 'text', 'funding')
CASH_FLOW_CURRENT_TAX = Field('cash_flow.current_tax', 'Cash_Flow', 'M', 'M', 13, 'Current tax', 'usd_nominal', 'number', 'funding')
CASH_FLOW_TAX_PAID = Field('cash_flow.tax_paid', 'Cash_Flow', 'N', 'N', 14, 'Tax paid', 'usd_nominal', 'number', 'settle')
CASH_FLOW_ENDING_TAX_PAYABLE = Field('cash_flow.ending_tax_payable', 'Cash_Flow', 'O', 'O', 15, 'Ending tax payable', 'usd_nominal', 'number', 'settle')
CASH_FLOW_SPENDING_PAID = Field('cash_flow.spending_paid', 'Cash_Flow', 'P', 'P', 16, 'Spending paid', 'usd_nominal', 'number', 'settle')
CASH_FLOW_UNPAID_SPENDING = Field('cash_flow.unpaid_spending', 'Cash_Flow', 'Q', 'Q', 17, 'Unpaid spending', 'usd_nominal', 'number', 'settle')
CASH_FLOW_ROTH_CONTRIBUTION = Field('cash_flow.roth_contribution', 'Cash_Flow', 'R', 'R', 18, 'Roth contribution', 'usd_nominal', 'number', 'settle')
CASH_FLOW_UNFUNDED_ROTH_TARGET = Field('cash_flow.unfunded_roth_target', 'Cash_Flow', 'S', 'S', 19, 'Unfunded Roth target', 'usd_nominal', 'number', 'settle')
CASH_FLOW_TAXABLE_DEPOSIT = Field('cash_flow.taxable_deposit', 'Cash_Flow', 'T', 'T', 20, 'Taxable deposit', 'usd_nominal', 'number', 'settle')
CASH_FLOW_CASH_RESIDUAL = Field('cash_flow.cash_residual', 'Cash_Flow', 'U', 'U', 21, 'Cash residual', 'usd_nominal', 'number', 'identity')
CASH_FLOW_ESSENTIAL_SHORTFALL = Field('cash_flow.essential_shortfall', 'Cash_Flow', 'V', 'V', 22, 'Essential shortfall', 'usd_nominal', 'number', 'settle')
CASH_FLOW_NET_CASH_NEED_BEFORE_TAX = Field('cash_flow.net_cash_need_before_tax', 'Cash_Flow', 'W', 'W', 23, 'Net cash need before tax', 'usd_nominal', 'number', 'facts')
CASH_FLOW_ELIGIBLE_ROTH_SAVINGS_CAP = Field('cash_flow.eligible_roth_savings_cap', 'Cash_Flow', 'X', 'X', 24, 'Eligible Roth savings cap', 'usd_nominal', 'number', 'settle')
CASH_FLOW_CASH_BEFORE_PAYMENTS = Field('cash_flow.cash_before_payments', 'Cash_Flow', 'Y', 'Y', 25, 'Cash before payments', 'usd_nominal', 'number', 'settle')
CASH_FLOW_DRAW_SEARCH_WIDTH = Field('cash_flow.draw_search_width', 'Cash_Flow', 'Z', 'Z', 26, 'Draw search width', 'usd_nominal', 'number', 'funding')
CASH_FLOW_ELIGIBLE_ASSETS_BEFORE_DRAWS = Field('cash_flow.eligible_assets_before_draws', 'Cash_Flow', 'AA', 'AA', 27, 'Eligible assets before draws', 'usd_nominal', 'number', 'facts')
CASH_FLOW_CASH_INCOME_BEFORE_PREMIUM_CREDIT = Field('cash_flow.cash_income_before_premium_credit', 'Cash_Flow', 'AB', 'AB', 28, 'Cash income before premium credit', 'usd_nominal', 'number', 'facts')
CASH_FLOW_ACA_PREMIUM_CREDIT = Field('cash_flow.aca_premium_credit', 'Cash_Flow', 'AC', 'AC', 29, 'ACA premium credit', 'usd_nominal', 'number', 'funding')
CASH_FLOW_CASH_BALANCE_ERROR = Field('cash_flow.cash_balance_error', 'Cash_Flow', 'AD', 'AD', 30, 'Cash balance error', 'usd_nominal', 'number', 'identity')
CASH_FLOW_TAX_BALANCE_ERROR = Field('cash_flow.tax_balance_error', 'Cash_Flow', 'AE', 'AE', 31, 'Tax balance error', 'usd_nominal', 'number', 'identity')
CASH_FLOW_ROTH_BALANCE_ERROR = Field('cash_flow.roth_balance_error', 'Cash_Flow', 'AF', 'AF', 32, 'Roth balance error', 'usd_nominal', 'number', 'identity')
CASH_FLOW_PORTFOLIO_FLOW_ERROR = Field('cash_flow.portfolio_flow_error', 'Cash_Flow', 'AG', 'AG', 33, 'Portfolio flow error', 'usd_nominal', 'number', 'identity')
CASH_FLOW_ROTH_DRAW_OVER_ACCESS = Field('cash_flow.roth_draw_over_access', 'Cash_Flow', 'AH', 'AH', 34, 'Roth draw over access', 'usd_nominal', 'number', 'identity')
CASH_FLOW_NEGATIVE_ACCOUNT_BALANCE = Field('cash_flow.negative_account_balance', 'Cash_Flow', 'AI', 'AI', 35, 'Negative account balance', 'usd_nominal', 'number', 'identity')
CASH_FLOW_ACA_CREDIT_RECONCILIATION = Field('cash_flow.aca_credit_reconciliation', 'Cash_Flow', 'AJ', 'AJ', 36, 'ACA credit reconciliation', 'usd_nominal', 'number', 'identity')
CASH_FLOW_HSA_OVER_ELIGIBLE_COSTS = Field('cash_flow.hsa_over_eligible_costs', 'Cash_Flow', 'AK', 'AK', 37, 'HSA over eligible costs', 'usd_nominal', 'number', 'identity')
CASH_FLOW_TAXABLE_BASIS_RECONCILIATION = Field('cash_flow.taxable_basis_reconciliation', 'Cash_Flow', 'AL', 'AL', 38, 'Taxable basis reconciliation', 'usd_nominal', 'number', 'identity')
CASH_FLOW_RECONCILIATION = Field('cash_flow.reconciliation', 'Cash_Flow', 'AM', 'AM', 39, 'Reconciliation', 'text', 'text', 'identity')
CASH_FLOW_PAY_AFTER_PRE_TAX_SAVINGS = Field('cash_flow.pay_after_pre_tax_savings', 'Cash_Flow', 'AN', 'AN', 40, 'Pay after pre-tax savings', 'usd_nominal', 'number', 'facts')
CASH_FLOW_SOCIAL_SECURITY = Field('cash_flow.social_security', 'Cash_Flow', 'AO', 'AO', 41, 'Social Security', 'usd_nominal', 'number', 'facts')
CASH_FLOW_OTHER_SPENDABLE_INCOME = Field('cash_flow.other_spendable_income', 'Cash_Flow', 'AP', 'AP', 42, 'Other spendable income', 'usd_nominal', 'number', 'facts')
CASH_FLOW_OUTSIDE_CASH_INTEREST = Field('cash_flow.outside_cash_interest', 'Cash_Flow', 'AQ', 'AQ', 43, 'Outside cash interest', 'usd_nominal', 'number', 'facts')
CASH_FLOW_OPENING_UNPAID_SPENDING = Field('cash_flow.opening_unpaid_spending', 'Cash_Flow', 'AR', 'AR', 44, 'Opening unpaid spending', 'usd_nominal', 'number', 'facts')
CASH_FLOW_PRIOR_SPENDING_REPAID = Field('cash_flow.prior_spending_repaid', 'Cash_Flow', 'AS', 'AS', 45, 'Prior spending repaid', 'usd_nominal', 'number', 'settle')
CASH_FLOW_CURRENT_SPENDING_PAID = Field('cash_flow.current_spending_paid', 'Cash_Flow', 'AT', 'AT', 46, 'Current spending paid', 'usd_nominal', 'number', 'settle')
CASH_FLOW_NEWLY_UNPAID_SPENDING = Field('cash_flow.newly_unpaid_spending', 'Cash_Flow', 'AU', 'AU', 47, 'Newly unpaid spending', 'usd_nominal', 'number', 'settle')
CASH_FLOW_CUMULATIVE_NEWLY_UNPAID_SPENDING = Field('cash_flow.cumulative_newly_unpaid_spending', 'Cash_Flow', 'AV', 'AV', 48, 'Cumulative newly unpaid spending', 'usd_nominal', 'number', 'settle')
CASH_FLOW_SPENDING_OBLIGATION_RECONCILIATION = Field('cash_flow.spending_obligation_reconciliation', 'Cash_Flow', 'AW', 'AW', 49, 'Spending obligation reconciliation', 'usd_nominal', 'number', 'identity')
HEALTHCARE_YEAR = Field('healthcare.year', 'Healthcare', 'A', 'A', 1, 'Year', 'year', 'integer', 'facts')
HEALTHCARE_PRIMARY_AGE = Field('healthcare.primary_age', 'Healthcare', 'B', 'B', 2, 'Primary age', 'age', 'integer', 'facts')
HEALTHCARE_SPOUSE_AGE = Field('healthcare.spouse_age', 'Healthcare', 'C', 'C', 3, 'Spouse age', 'age', 'integer', 'facts')
HEALTHCARE_PRIMARY_COVERAGE = Field('healthcare.primary_coverage', 'Healthcare', 'D', 'D', 4, 'Primary coverage', 'text', 'text', 'facts')
HEALTHCARE_SPOUSE_COVERAGE = Field('healthcare.spouse_coverage', 'Healthcare', 'E', 'E', 5, 'Spouse coverage', 'text', 'text', 'facts')
HEALTHCARE_PRIMARY_PREMIUMS = Field('healthcare.primary_premiums', 'Healthcare', 'F', 'F', 6, 'Primary premiums', 'usd_nominal', 'number', 'facts')
HEALTHCARE_SPOUSE_PREMIUMS = Field('healthcare.spouse_premiums', 'Healthcare', 'G', 'G', 7, 'Spouse premiums', 'usd_nominal', 'number', 'facts')
HEALTHCARE_PRIMARY_QUALIFIED_EXPENSES = Field('healthcare.primary_qualified_expenses', 'Healthcare', 'H', 'H', 8, 'Primary qualified expenses', 'usd_nominal', 'number', 'facts')
HEALTHCARE_SPOUSE_QUALIFIED_EXPENSES = Field('healthcare.spouse_qualified_expenses', 'Healthcare', 'I', 'I', 9, 'Spouse qualified expenses', 'usd_nominal', 'number', 'facts')
HEALTHCARE_OTHER_EXPENSES = Field('healthcare.other_expenses', 'Healthcare', 'J', 'J', 10, 'Other expenses', 'usd_nominal', 'number', 'facts')
HEALTHCARE_LONG_TERM_CARE = Field('healthcare.long_term_care', 'Healthcare', 'K', 'K', 11, 'Long-term care', 'usd_nominal', 'number', 'facts')
HEALTHCARE_MEDICARE_INCOME_SURCHARGE = Field('healthcare.medicare_income_surcharge', 'Healthcare', 'L', 'L', 12, 'Medicare income surcharge', 'usd_nominal', 'number', 'facts')
HEALTHCARE_ELIGIBLE_MARKETPLACE_PREMIUMS = Field('healthcare.eligible_marketplace_premiums', 'Healthcare', 'M', 'M', 13, 'Eligible Marketplace premiums', 'usd_nominal', 'number', 'facts')
HEALTHCARE_ELIGIBLE_MARKETPLACE_BENCHMARK = Field('healthcare.eligible_marketplace_benchmark', 'Healthcare', 'N', 'N', 14, 'Eligible Marketplace benchmark', 'usd_nominal', 'number', 'facts')
HEALTHCARE_APPLICABLE_POVERTY_GUIDELINE = Field('healthcare.applicable_poverty_guideline', 'Healthcare', 'O', 'O', 15, 'Applicable poverty guideline', 'usd_nominal', 'number', 'policy')
HEALTHCARE_GROSS_HEALTHCARE_COST = Field('healthcare.gross_healthcare_cost', 'Healthcare', 'P', 'P', 16, 'Gross healthcare cost', 'usd_nominal', 'number', 'facts')
HEALTHCARE_HSA_QUALIFIED_HEALTHCARE = Field('healthcare.hsa_qualified_healthcare', 'Healthcare', 'Q', 'Q', 17, 'HSA-qualified healthcare', 'usd_nominal', 'number', 'facts')
HEALTHCARE_MARKETPLACE_TAX_CREDIT = Field('healthcare.marketplace_tax_credit', 'Healthcare', 'R', 'R', 18, 'Marketplace tax credit', 'usd_nominal', 'number', 'funding')
HEALTHCARE_NET_HEALTHCARE_COST = Field('healthcare.net_healthcare_cost', 'Healthcare', 'S', 'S', 19, 'Net healthcare cost', 'usd_nominal', 'number', 'funding')
HEALTHCARE_HEALTHCARE_STATUS = Field('healthcare.healthcare_status', 'Healthcare', 'T', 'T', 20, 'Healthcare status', 'text', 'text', 'facts')
HEALTHCARE_PRIMARY_CREDIT_ELIGIBLE = Field('healthcare.primary_credit_eligible', 'Healthcare', 'U', 'U', 21, 'Primary credit eligible', 'flag', 'integer', 'facts')
HEALTHCARE_SPOUSE_CREDIT_ELIGIBLE = Field('healthcare.spouse_credit_eligible', 'Healthcare', 'V', 'V', 22, 'Spouse credit eligible', 'flag', 'integer', 'facts')
HEALTHCARE_PRIMARY_MEDICARE = Field('healthcare.primary_medicare', 'Healthcare', 'W', 'W', 23, 'Primary Medicare', 'flag', 'integer', 'facts')
HEALTHCARE_SPOUSE_MEDICARE = Field('healthcare.spouse_medicare', 'Healthcare', 'X', 'X', 24, 'Spouse Medicare', 'flag', 'integer', 'facts')
HEALTHCARE_IRMAA_LOOKBACK_MAGI = Field('healthcare.irmaa_lookback_magi', 'Healthcare', 'Y', 'Y', 25, 'IRMAA lookback MAGI', 'usd_nominal', 'number', 'facts')
HEALTHCARE_IRMAA_LOOKBACK_FILING_STATUS = Field('healthcare.irmaa_lookback_filing_status', 'Healthcare', 'Z', 'Z', 26, 'IRMAA lookback filing status', 'text', 'text', 'facts')
HEALTHCARE_IRMAA_PER_BENEFICIARY = Field('healthcare.irmaa_per_beneficiary', 'Healthcare', 'AA', 'AA', 27, 'IRMAA per beneficiary', 'usd_nominal', 'number', 'facts')
HEALTHCARE_QUALIFIED_INSURANCE_PREMIUMS = Field('healthcare.qualified_insurance_premiums', 'Healthcare', 'AB', 'AB', 28, 'Qualified insurance premiums', 'usd_nominal', 'number', 'facts')
HEALTHCARE_MARKETPLACE_HOUSEHOLD_MAGI = Field('healthcare.marketplace_household_magi', 'Healthcare', 'AC', 'AC', 29, 'Marketplace household MAGI', 'usd_nominal', 'number', 'funding')
HEALTHCARE_MARKETPLACE_MAGI_TO_FPL = Field('healthcare.marketplace_magi_to_fpl', 'Healthcare', 'AD', 'AD', 30, 'Marketplace MAGI / FPL', 'rate', 'number', 'funding')
HEALTHCARE_HSA_REIMBURSEMENT = Field('healthcare.hsa_reimbursement', 'Healthcare', 'AE', 'AE', 31, 'HSA reimbursement', 'usd_nominal', 'number', 'facts')
HEALTHCARE_HEALTHCARE_PAID_FROM_CASH = Field('healthcare.healthcare_paid_from_cash', 'Healthcare', 'AF', 'AF', 32, 'Healthcare paid from cash', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_YEAR = Field('roth_access.year', 'Roth_Access', 'A', 'A', 1, 'Year', 'year', 'integer', 'facts')
ROTH_ACCESS_PRIMARY_AGE = Field('roth_access.primary_age', 'Roth_Access', 'B', 'B', 2, 'Primary age', 'age', 'integer', 'facts')
ROTH_ACCESS_SPOUSE_AGE = Field('roth_access.spouse_age', 'Roth_Access', 'C', 'C', 3, 'Spouse age', 'age', 'integer', 'facts')
ROTH_ACCESS_PRIMARY_ROTH_IRA_OPENING = Field('roth_access.primary_roth_ira_opening', 'Roth_Access', 'D', 'D', 4, 'Primary Roth IRA opening', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_ROTH_IRA_OPENING = Field('roth_access.spouse_roth_ira_opening', 'Roth_Access', 'E', 'E', 5, 'Spouse Roth IRA opening', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_OPENING = Field('roth_access.primary_workplace_roth_opening', 'Roth_Access', 'F', 'F', 6, 'Primary workplace Roth opening', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_OPENING = Field('roth_access.spouse_workplace_roth_opening', 'Roth_Access', 'G', 'G', 7, 'Spouse workplace Roth opening', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_ELIGIBLE_OPENING_BASIS = Field('roth_access.primary_eligible_opening_basis', 'Roth_Access', 'H', 'H', 8, 'Primary eligible opening basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_ELIGIBLE_OPENING_BASIS = Field('roth_access.spouse_eligible_opening_basis', 'Roth_Access', 'I', 'I', 9, 'Spouse eligible opening basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_CONVERSION_BASIS = Field('roth_access.primary_conversion_basis', 'Roth_Access', 'J', 'J', 10, 'Primary conversion basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_CONVERSION_BASIS = Field('roth_access.spouse_conversion_basis', 'Roth_Access', 'K', 'K', 11, 'Spouse conversion basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_SEASONED_BASIS = Field('roth_access.primary_seasoned_basis', 'Roth_Access', 'L', 'L', 12, 'Primary seasoned basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_SEASONED_BASIS = Field('roth_access.spouse_seasoned_basis', 'Roth_Access', 'M', 'M', 13, 'Spouse seasoned basis', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_ROTH_IRA_FIRST_YEAR = Field('roth_access.primary_roth_ira_first_year', 'Roth_Access', 'N', 'N', 14, 'Primary Roth IRA first year', 'year', 'integer', 'facts')
ROTH_ACCESS_SPOUSE_ROTH_IRA_FIRST_YEAR = Field('roth_access.spouse_roth_ira_first_year', 'Roth_Access', 'O', 'O', 15, 'Spouse Roth IRA first year', 'year', 'integer', 'facts')
ROTH_ACCESS_PRIMARY_ROTH_IRA_ACCESSIBLE = Field('roth_access.primary_roth_ira_accessible', 'Roth_Access', 'P', 'P', 16, 'Primary Roth IRA accessible', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_ROTH_IRA_ACCESSIBLE = Field('roth_access.spouse_roth_ira_accessible', 'Roth_Access', 'Q', 'Q', 17, 'Spouse Roth IRA accessible', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_ACCESSIBLE = Field('roth_access.primary_workplace_roth_accessible', 'Roth_Access', 'R', 'R', 18, 'Primary workplace Roth accessible', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_ACCESSIBLE = Field('roth_access.spouse_workplace_roth_accessible', 'Roth_Access', 'S', 'S', 19, 'Spouse workplace Roth accessible', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_ROTH_ACCESSIBLE = Field('roth_access.roth_accessible', 'Roth_Access', 'T', 'T', 20, 'Roth accessible', 'usd_nominal', 'number', 'facts')
ROTH_ACCESS_PRIMARY_ROTH_IRA_DRAW = Field('roth_access.primary_roth_ira_draw', 'Roth_Access', 'U', 'U', 21, 'Primary Roth IRA draw', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_SPOUSE_ROTH_IRA_DRAW = Field('roth_access.spouse_roth_ira_draw', 'Roth_Access', 'V', 'V', 22, 'Spouse Roth IRA draw', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_DRAW = Field('roth_access.primary_workplace_roth_draw', 'Roth_Access', 'W', 'W', 23, 'Primary workplace Roth draw', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_DRAW = Field('roth_access.spouse_workplace_roth_draw', 'Roth_Access', 'X', 'X', 24, 'Spouse workplace Roth draw', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_PRIMARY_SAVINGS = Field('roth_access.primary_savings', 'Roth_Access', 'Y', 'Y', 25, 'Primary savings', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_SAVINGS = Field('roth_access.spouse_savings', 'Roth_Access', 'Z', 'Z', 26, 'Spouse savings', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_CONVERSION = Field('roth_access.primary_conversion', 'Roth_Access', 'AA', 'AA', 27, 'Primary conversion', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_SPOUSE_CONVERSION = Field('roth_access.spouse_conversion', 'Roth_Access', 'AB', 'AB', 28, 'Spouse conversion', 'usd_nominal', 'number', 'funding')
ROTH_ACCESS_PRIMARY_BASIS_REMAINING = Field('roth_access.primary_basis_remaining', 'Roth_Access', 'AC', 'AC', 29, 'Primary basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_BASIS_REMAINING = Field('roth_access.spouse_basis_remaining', 'Roth_Access', 'AD', 'AD', 30, 'Spouse basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_CONVERSION_BASIS_REMAINING = Field('roth_access.primary_conversion_basis_remaining', 'Roth_Access', 'AE', 'AE', 31, 'Primary conversion basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_CONVERSION_BASIS_REMAINING = Field('roth_access.spouse_conversion_basis_remaining', 'Roth_Access', 'AF', 'AF', 32, 'Spouse conversion basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_SEASONED_BASIS_REMAINING = Field('roth_access.primary_seasoned_basis_remaining', 'Roth_Access', 'AG', 'AG', 33, 'Primary seasoned basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_SEASONED_BASIS_REMAINING = Field('roth_access.spouse_seasoned_basis_remaining', 'Roth_Access', 'AH', 'AH', 34, 'Spouse seasoned basis remaining', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_ROTH_IRA_CLOSING = Field('roth_access.primary_roth_ira_closing', 'Roth_Access', 'AI', 'AI', 35, 'Primary Roth IRA closing', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_ROTH_IRA_CLOSING = Field('roth_access.spouse_roth_ira_closing', 'Roth_Access', 'AJ', 'AJ', 36, 'Spouse Roth IRA closing', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_CLOSING = Field('roth_access.primary_workplace_roth_closing', 'Roth_Access', 'AK', 'AK', 37, 'Primary workplace Roth closing', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_CLOSING = Field('roth_access.spouse_workplace_roth_closing', 'Roth_Access', 'AL', 'AL', 38, 'Spouse workplace Roth closing', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_ROTH_CLOSING = Field('roth_access.roth_closing', 'Roth_Access', 'AM', 'AM', 39, 'Roth closing', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_PRIMARY_SAVINGS_CAPACITY = Field('roth_access.primary_savings_capacity', 'Roth_Access', 'AN', 'AN', 40, 'Primary savings capacity', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_SPOUSE_SAVINGS_CAPACITY = Field('roth_access.spouse_savings_capacity', 'Roth_Access', 'AO', 'AO', 41, 'Spouse savings capacity', 'usd_nominal', 'number', 'settle')
ROTH_ACCESS_ROTH_NET_TRANSFER = Field('roth_access.roth_net_transfer', 'Roth_Access', 'AP', 'AP', 42, 'Roth net transfer', 'usd_nominal', 'number', 'settle')
CHECKS_YEAR = Field('checks.year', 'Checks', 'A', 'A', 1, 'Year', 'year', 'integer', 'facts')
CHECKS_AGE = Field('checks.age', 'Checks', 'B', 'B', 2, 'Age', 'age', 'integer', 'facts')
CHECKS_CASH_BALANCE_ERROR = Field('checks.cash_balance_error', 'Checks', 'C', 'C', 3, 'Cash balance error', 'usd_nominal', 'number', 'identity')
CHECKS_TAX_BALANCE_ERROR = Field('checks.tax_balance_error', 'Checks', 'D', 'D', 4, 'Tax balance error', 'usd_nominal', 'number', 'identity')
CHECKS_ROTH_BALANCE_ERROR = Field('checks.roth_balance_error', 'Checks', 'E', 'E', 5, 'Roth balance error', 'usd_nominal', 'number', 'identity')
CHECKS_PORTFOLIO_FLOW_ERROR = Field('checks.portfolio_flow_error', 'Checks', 'F', 'F', 6, 'Portfolio flow error', 'usd_nominal', 'number', 'identity')
CHECKS_ROTH_DRAW_OVER_ACCESS = Field('checks.roth_draw_over_access', 'Checks', 'G', 'G', 7, 'Roth draw over access', 'usd_nominal', 'number', 'identity')
CHECKS_NEGATIVE_ACCOUNT_BALANCE = Field('checks.negative_account_balance', 'Checks', 'H', 'H', 8, 'Negative account balance', 'usd_nominal', 'number', 'identity')
CHECKS_FUNDING_CALCULATION = Field('checks.funding_calculation', 'Checks', 'I', 'I', 9, 'Funding calculation', 'text', 'text', 'funding')
CHECKS_RECONCILIATION = Field('checks.reconciliation', 'Checks', 'J', 'J', 10, 'Reconciliation', 'text', 'text', 'identity')
CHECKS_ACA_CREDIT_RECONCILIATION = Field('checks.aca_credit_reconciliation', 'Checks', 'K', 'K', 11, 'ACA credit reconciliation', 'usd_nominal', 'number', 'identity')
CHECKS_HSA_OVER_ELIGIBLE_COSTS = Field('checks.hsa_over_eligible_costs', 'Checks', 'L', 'L', 12, 'HSA over eligible costs', 'usd_nominal', 'number', 'identity')
CHECKS_TAXABLE_BASIS_RECONCILIATION = Field('checks.taxable_basis_reconciliation', 'Checks', 'M', 'M', 13, 'Taxable basis reconciliation', 'usd_nominal', 'number', 'identity')

COLUMNS: dict[str, tuple[Field, ...]] = {
    'Projection': (
        PROJECTION_YEAR_INDEX,
        PROJECTION_CALENDAR_YEAR,
        PROJECTION_PRIMARY_AGE,
        PROJECTION_SPOUSE_AGE,
        PROJECTION_PHASE,
        PROJECTION_FILING_STATUS,
        PROJECTION_INFLATION_INDEX,
        PROJECTION_TAX_INDEX_FACTOR,
        PROJECTION_GROSS_WAGES,
        PROJECTION_401K_DEFERRALS,
        PROJECTION_HSA_CONTRIBUTION,
        PROJECTION_EMPLOYER_MATCH,
        PROJECTION_ROTH_IRA_SAVINGS_FUNDED,
        PROJECTION_SOCIAL_SECURITY,
        PROJECTION_OTHER_TAXABLE_INCOME,
        PROJECTION_HSA_REIMBURSEMENT_FOR_ELIGIBLE_HEALTHCARE,
        PROJECTION_CASH_NEED_BEFORE_CURRENT_TAX,
        PROJECTION_72T_SEPP_PAYMENT,
        PROJECTION_RMD_REQUIRED,
        PROJECTION_FORCED_DISTRIBUTIONS,
        PROJECTION_ORDINARY_INCOME_HEADROOM,
        PROJECTION_TAXABLE_WITHDRAWAL,
        PROJECTION_TRADITIONAL_WITHDRAWAL,
        PROJECTION_ACCESSIBLE_ROTH_AT_YEAR_START,
        PROJECTION_ROTH_WITHDRAWAL,
        PROJECTION_ESSENTIAL_FUNDING_SHORTFALL,
        PROJECTION_ROTH_CONVERSION,
        PROJECTION_BASIS_PER_TAXABLE_DOLLAR,
        PROJECTION_TAXABLE_ACCOUNT_INTEREST,
        PROJECTION_NON_SOCIAL_SECURITY_ORDINARY_INCOME,
        PROJECTION_REALIZED_GAIN_OR_LOSS,
        PROJECTION_QUALIFIED_DIVIDENDS,
        PROJECTION_TAX_EXEMPT_INTEREST,
        PROJECTION_PROVISIONAL_INCOME,
        PROJECTION_TAXABLE_SOCIAL_SECURITY,
        PROJECTION_FEDERAL_ORDINARY_INCOME,
        PROJECTION_FEDERAL_AGI,
        PROJECTION_FEDERAL_STANDARD_DEDUCTION,
        PROJECTION_FEDERAL_ORDINARY_TAXABLE,
        PROJECTION_FEDERAL_ORDINARY_TAX,
        PROJECTION_FEDERAL_LTCG_TAX,
        PROJECTION_NIIT,
        PROJECTION_ADDITIONAL_FEDERAL_AMT,
        PROJECTION_PAYROLL_TAX_BY_EARNER,
        PROJECTION_STATE_TAXABLE_INCOME,
        PROJECTION_STATE_INCOME_TAX,
        PROJECTION_STATE_PAYROLL_TAX,
        PROJECTION_CURRENT_YEAR_TAX,
        PROJECTION_SPENDING,
        PROJECTION_ONE_OFF_EXPENSES,
        PROJECTION_LONG_TERM_CARE,
        PROJECTION_IRMAA_SURCHARGE,
        PROJECTION_GROSS_HEALTHCARE_BEFORE_MARKETPLACE_CREDIT,
        PROJECTION_TAXABLE_SAVINGS_DEPOSITED,
        PROJECTION_TAXABLE_BALANCE,
        PROJECTION_TAXABLE_COST_BASIS,
        PROJECTION_TRADITIONAL_BALANCE,
        PROJECTION_ROTH_BALANCE,
        PROJECTION_HSA_BALANCE,
        PROJECTION_TOTAL_PORTFOLIO,
        PROJECTION_DEFERRED_TAX_ON_TRADITIONAL,
        PROJECTION_AFTER_TAX_NET_WORTH,
        PROJECTION_FI_TARGET,
        PROJECTION_ACA_MAGI,
        PROJECTION_MAGI_TO_FPL,
        PROJECTION_PORTFOLIO_IN_TODAYS_DOLLARS,
        PROJECTION_NET_PORTFOLIO_CASH_FLOW,
        PROJECTION_IMPLIED_PORTFOLIO_RETURN,
        PROJECTION_PORTFOLIO_IN_HORIZON,
        PROJECTION_SHORTFALL_IN_HORIZON,
        PROJECTION_FI_REACHED_FLAG,
        PROJECTION_PRIMARY_WAGES,
        PROJECTION_SPOUSE_WAGES,
        PROJECTION_FEDERAL_CAPITAL_INCOME_IN_AGI,
        PROJECTION_FEDERAL_CAPITAL_LOSS_CARRYFORWARD,
        PROJECTION_CALIFORNIA_CAPITAL_INCOME_IN_AGI,
        PROJECTION_CALIFORNIA_CAPITAL_LOSS_CARRYFORWARD,
        PROJECTION_AMT_TAXABLE_AFTER_EXEMPTION,
        PROJECTION_AMT_INCOME_ELIGIBLE_FOR_GAIN_RATES,
        PROJECTION_TENTATIVE_MINIMUM_TAX,
        PROJECTION_STATE_ADJUSTED_GROSS_INCOME,
        PROJECTION_STATE_EXEMPTION_CREDIT,
        PROJECTION_TAXABLE_BASIS_REMOVED,
        PROJECTION_BASIS_ADDED_TO_RETAINED_INVESTMENTS,
        PROJECTION_SOCIAL_SECURITY_PRICE_INDEX,
        PROJECTION_HOUSEHOLD_PROFILE,
    ),
    'Cash_Flow': (
        CASH_FLOW_YEAR,
        CASH_FLOW_AGE,
        CASH_FLOW_CASH_INCOME,
        CASH_FLOW_REQUIRED_SPENDING,
        CASH_FLOW_HSA_PAID,
        CASH_FLOW_OPENING_TAX_PAYABLE,
        CASH_FLOW_ROTH_TARGET,
        CASH_FLOW_TAXABLE_AVAILABLE,
        CASH_FLOW_TRADITIONAL_AVAILABLE,
        CASH_FLOW_ROTH_AVAILABLE,
        CASH_FLOW_GROSS_DRAW_CAPACITY,
        CASH_FLOW_FUNDING_STATUS,
        CASH_FLOW_CURRENT_TAX,
        CASH_FLOW_TAX_PAID,
        CASH_FLOW_ENDING_TAX_PAYABLE,
        CASH_FLOW_SPENDING_PAID,
        CASH_FLOW_UNPAID_SPENDING,
        CASH_FLOW_ROTH_CONTRIBUTION,
        CASH_FLOW_UNFUNDED_ROTH_TARGET,
        CASH_FLOW_TAXABLE_DEPOSIT,
        CASH_FLOW_CASH_RESIDUAL,
        CASH_FLOW_ESSENTIAL_SHORTFALL,
        CASH_FLOW_NET_CASH_NEED_BEFORE_TAX,
        CASH_FLOW_ELIGIBLE_ROTH_SAVINGS_CAP,
        CASH_FLOW_CASH_BEFORE_PAYMENTS,
        CASH_FLOW_DRAW_SEARCH_WIDTH,
        CASH_FLOW_ELIGIBLE_ASSETS_BEFORE_DRAWS,
        CASH_FLOW_CASH_INCOME_BEFORE_PREMIUM_CREDIT,
        CASH_FLOW_ACA_PREMIUM_CREDIT,
        CASH_FLOW_CASH_BALANCE_ERROR,
        CASH_FLOW_TAX_BALANCE_ERROR,
        CASH_FLOW_ROTH_BALANCE_ERROR,
        CASH_FLOW_PORTFOLIO_FLOW_ERROR,
        CASH_FLOW_ROTH_DRAW_OVER_ACCESS,
        CASH_FLOW_NEGATIVE_ACCOUNT_BALANCE,
        CASH_FLOW_ACA_CREDIT_RECONCILIATION,
        CASH_FLOW_HSA_OVER_ELIGIBLE_COSTS,
        CASH_FLOW_TAXABLE_BASIS_RECONCILIATION,
        CASH_FLOW_RECONCILIATION,
        CASH_FLOW_PAY_AFTER_PRE_TAX_SAVINGS,
        CASH_FLOW_SOCIAL_SECURITY,
        CASH_FLOW_OTHER_SPENDABLE_INCOME,
        CASH_FLOW_OUTSIDE_CASH_INTEREST,
        CASH_FLOW_OPENING_UNPAID_SPENDING,
        CASH_FLOW_PRIOR_SPENDING_REPAID,
        CASH_FLOW_CURRENT_SPENDING_PAID,
        CASH_FLOW_NEWLY_UNPAID_SPENDING,
        CASH_FLOW_CUMULATIVE_NEWLY_UNPAID_SPENDING,
        CASH_FLOW_SPENDING_OBLIGATION_RECONCILIATION,
    ),
    'Healthcare': (
        HEALTHCARE_YEAR,
        HEALTHCARE_PRIMARY_AGE,
        HEALTHCARE_SPOUSE_AGE,
        HEALTHCARE_PRIMARY_COVERAGE,
        HEALTHCARE_SPOUSE_COVERAGE,
        HEALTHCARE_PRIMARY_PREMIUMS,
        HEALTHCARE_SPOUSE_PREMIUMS,
        HEALTHCARE_PRIMARY_QUALIFIED_EXPENSES,
        HEALTHCARE_SPOUSE_QUALIFIED_EXPENSES,
        HEALTHCARE_OTHER_EXPENSES,
        HEALTHCARE_LONG_TERM_CARE,
        HEALTHCARE_MEDICARE_INCOME_SURCHARGE,
        HEALTHCARE_ELIGIBLE_MARKETPLACE_PREMIUMS,
        HEALTHCARE_ELIGIBLE_MARKETPLACE_BENCHMARK,
        HEALTHCARE_APPLICABLE_POVERTY_GUIDELINE,
        HEALTHCARE_GROSS_HEALTHCARE_COST,
        HEALTHCARE_HSA_QUALIFIED_HEALTHCARE,
        HEALTHCARE_MARKETPLACE_TAX_CREDIT,
        HEALTHCARE_NET_HEALTHCARE_COST,
        HEALTHCARE_HEALTHCARE_STATUS,
        HEALTHCARE_PRIMARY_CREDIT_ELIGIBLE,
        HEALTHCARE_SPOUSE_CREDIT_ELIGIBLE,
        HEALTHCARE_PRIMARY_MEDICARE,
        HEALTHCARE_SPOUSE_MEDICARE,
        HEALTHCARE_IRMAA_LOOKBACK_MAGI,
        HEALTHCARE_IRMAA_LOOKBACK_FILING_STATUS,
        HEALTHCARE_IRMAA_PER_BENEFICIARY,
        HEALTHCARE_QUALIFIED_INSURANCE_PREMIUMS,
        HEALTHCARE_MARKETPLACE_HOUSEHOLD_MAGI,
        HEALTHCARE_MARKETPLACE_MAGI_TO_FPL,
        HEALTHCARE_HSA_REIMBURSEMENT,
        HEALTHCARE_HEALTHCARE_PAID_FROM_CASH,
    ),
    'Roth_Access': (
        ROTH_ACCESS_YEAR,
        ROTH_ACCESS_PRIMARY_AGE,
        ROTH_ACCESS_SPOUSE_AGE,
        ROTH_ACCESS_PRIMARY_ROTH_IRA_OPENING,
        ROTH_ACCESS_SPOUSE_ROTH_IRA_OPENING,
        ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_OPENING,
        ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_OPENING,
        ROTH_ACCESS_PRIMARY_ELIGIBLE_OPENING_BASIS,
        ROTH_ACCESS_SPOUSE_ELIGIBLE_OPENING_BASIS,
        ROTH_ACCESS_PRIMARY_CONVERSION_BASIS,
        ROTH_ACCESS_SPOUSE_CONVERSION_BASIS,
        ROTH_ACCESS_PRIMARY_SEASONED_BASIS,
        ROTH_ACCESS_SPOUSE_SEASONED_BASIS,
        ROTH_ACCESS_PRIMARY_ROTH_IRA_FIRST_YEAR,
        ROTH_ACCESS_SPOUSE_ROTH_IRA_FIRST_YEAR,
        ROTH_ACCESS_PRIMARY_ROTH_IRA_ACCESSIBLE,
        ROTH_ACCESS_SPOUSE_ROTH_IRA_ACCESSIBLE,
        ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_ACCESSIBLE,
        ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_ACCESSIBLE,
        ROTH_ACCESS_ROTH_ACCESSIBLE,
        ROTH_ACCESS_PRIMARY_ROTH_IRA_DRAW,
        ROTH_ACCESS_SPOUSE_ROTH_IRA_DRAW,
        ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_DRAW,
        ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_DRAW,
        ROTH_ACCESS_PRIMARY_SAVINGS,
        ROTH_ACCESS_SPOUSE_SAVINGS,
        ROTH_ACCESS_PRIMARY_CONVERSION,
        ROTH_ACCESS_SPOUSE_CONVERSION,
        ROTH_ACCESS_PRIMARY_BASIS_REMAINING,
        ROTH_ACCESS_SPOUSE_BASIS_REMAINING,
        ROTH_ACCESS_PRIMARY_CONVERSION_BASIS_REMAINING,
        ROTH_ACCESS_SPOUSE_CONVERSION_BASIS_REMAINING,
        ROTH_ACCESS_PRIMARY_SEASONED_BASIS_REMAINING,
        ROTH_ACCESS_SPOUSE_SEASONED_BASIS_REMAINING,
        ROTH_ACCESS_PRIMARY_ROTH_IRA_CLOSING,
        ROTH_ACCESS_SPOUSE_ROTH_IRA_CLOSING,
        ROTH_ACCESS_PRIMARY_WORKPLACE_ROTH_CLOSING,
        ROTH_ACCESS_SPOUSE_WORKPLACE_ROTH_CLOSING,
        ROTH_ACCESS_ROTH_CLOSING,
        ROTH_ACCESS_PRIMARY_SAVINGS_CAPACITY,
        ROTH_ACCESS_SPOUSE_SAVINGS_CAPACITY,
        ROTH_ACCESS_ROTH_NET_TRANSFER,
    ),
    'Checks': (
        CHECKS_YEAR,
        CHECKS_AGE,
        CHECKS_CASH_BALANCE_ERROR,
        CHECKS_TAX_BALANCE_ERROR,
        CHECKS_ROTH_BALANCE_ERROR,
        CHECKS_PORTFOLIO_FLOW_ERROR,
        CHECKS_ROTH_DRAW_OVER_ACCESS,
        CHECKS_NEGATIVE_ACCOUNT_BALANCE,
        CHECKS_FUNDING_CALCULATION,
        CHECKS_RECONCILIATION,
        CHECKS_ACA_CREDIT_RECONCILIATION,
        CHECKS_HSA_OVER_ELIGIBLE_COSTS,
        CHECKS_TAXABLE_BASIS_RECONCILIATION,
    ),
}
BY_NAME: dict[str, Field] = {field.name: field for fields in COLUMNS.values() for field in fields}
