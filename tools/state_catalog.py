"""Define the guarded workbook state catalog and versioned risk contracts."""

from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_PLANNING_POLICY, TABLE_POLICIES, TEXAS_POLICY, StatePolicy,
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL, state_table_code_cell,
    state_table_version_cell,
)


# The CA, FL and TX catalog that the Oregon and Kansas previews extend.
PREVIEW_POLICIES = (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY)
# The catalog workbook admits every state of the shared state tax table, so its list,
# count and versions are the table's header and version row (state_tax_table).
POLICIES = TABLE_POLICIES
WORKBOOK_SCHEMA = 'workbook-state-policy-v3'
CATALOG = 'state-policy-catalog-table-v1'
PREVIEW_SCHEMA = 'retirement-risk-state-catalog-preview-v1'
PREVIEW_MARKET_DISABLED = 'This state preview can inspect trials. It cannot save market results.'
NATIVE_SCHEMA = 'retirement-risk-native-v6'
NATIVE_CONTEXT = 'native-risk-v6|'
TEXAS_VERSION_CELL = 'B272'
TEXAS_MARKERS = (
    ('A272', 'Texas state tax policy version'), (TEXAS_VERSION_CELL, TEXAS_POLICY.version),
)
# The preview catalogs' version cells for CA, FL and TX.
POLICY_VERSION_CELLS = (
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL, TEXAS_VERSION_CELL,
)
COUNT_CELL = 'B271'
STATES_CELL = 'B272'
STATES_LABEL = 'State tax policy states'
TABLE_STATES = ','.join(policy.jurisdiction for policy in POLICIES)
TABLE_CODE_CELLS = tuple(state_table_code_cell(policy.jurisdiction) for policy in POLICIES)
TABLE_VERSION_CELLS = tuple(state_table_version_cell(policy.jurisdiction) for policy in POLICIES)
CONTEXT_VALUES = (CATALOG, len(POLICIES), *(value for policy in POLICIES
                                         for value in (policy.jurisdiction, policy.version)))
MARKERS = (
    ('A270', 'State tax policy catalog'), ('B270', CATALOG),
    ('A271', 'State tax policy count'), (COUNT_CELL, len(POLICIES)),
    ('A272', STATES_LABEL), (STATES_CELL, TABLE_STATES),
)

OREGON_POLICY = StatePolicy(
    jurisdiction='OR',
    version='or-annual-preview-v1',
    published_income_year=2026,
    published_sdi_year=None,
    income_source='https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf',
    sdi_source='',
)
OREGON_POLICIES = (*PREVIEW_POLICIES, OREGON_POLICY)
OREGON_WORKBOOK_SCHEMA = 'workbook-state-policy-v4'
KANSAS_PREVIEW_POLICIES = (*OREGON_POLICIES, KANSAS_PLANNING_POLICY)
KANSAS_WORKBOOK_SCHEMA = 'workbook-state-policy-five-state-preview-v1'
KANSAS_RISK_SCHEMA = 'retirement-risk-ordered-five-state-preflight-v1'
KANSAS_TRIAL_SCHEMA = 'retirement-risk-ordered-five-state-trials-v1'
KANSAS_MARKETPLACE_TRIAL_SCHEMA = 'retirement-risk-ordered-five-state-marketplace-trials-v1'
KANSAS_MARKETPLACE_EDITOR = 'ordered-five-state-marketplace-trials-v1'
KANSAS_RECEIPT_SCHEMA = 'retirement-risk-ordered-five-state-receipt-preview-v1'
KANSAS_INVESTED_ANNUAL_SCHEMA = 'retirement-risk-ordered-kansas-invested-annual-preview-v1'
KANSAS_INVESTED_TRIAL_SCHEMA = 'retirement-risk-ordered-kansas-invested-trial-preview-v1'
KANSAS_INVESTED_STRESS_SCHEMA = 'retirement-risk-ordered-kansas-invested-stress-preview-v1'
KANSAS_INVESTED_SETTLEMENT_SCHEMA = 'retirement-risk-ordered-kansas-invested-settlement-preview-v1'
KANSAS_EDITOR = 'ordered-five-state-preflight-v1'
KANSAS_CATALOG = 'state-policy-catalog-five-state-preview-v1'
KANSAS_CANONICAL_ROWS = (156, 157)
KANSAS_ENTRY_ROWS = (17, 18)
KANSAS_BASIS_ROW = 158
KANSAS_BASIS_ENTRY = 19
KANSAS_INVESTED_SCOPE_CELL = 'B159'
OREGON_CATALOG = 'state-policy-catalog-v2'
OREGON_PREVIEW_SCHEMA = 'retirement-risk-oregon-annual-preview-v1'
ORDERED_PREVIEW_SCHEMA = 'retirement-risk-ordered-state-catalog-preview-v1'
ORDERED_PREVIEW_EDITOR = 'ordered-state-catalog-preview-v1'
ORDERED_PREVIEW_MARKET_DISABLED = 'Saved market results are unavailable in this state catalog preview.'
ORDERED_MARKETPLACE_PREVIEW_SCHEMA = 'retirement-risk-ordered-catalog-marketplace-preview-v1'
ORDERED_MARKETPLACE_PREVIEW_EDITOR = 'ordered-catalog-marketplace-preview-v1'
ORDERED_IRA_CREDIT_PREVIEW_SCHEMA = 'retirement-risk-ordered-catalog-ira-credit-preview-v1'
ORDERED_IRA_CREDIT_PREVIEW_EDITOR = 'ordered-catalog-ira-credit-preview-v1'
ORDERED_COMBINED_CREDIT_EDITOR = 'ordered-catalog-combined-credit-intake-v1'
ORDERED_SHARED_OR_KS_LIVE_EDITOR = 'ordered-catalog-oregon-kansas-live-annual-v1'
ORDERED_SHARED_OR_KS_LIVE_SCHEMA = 'retirement-risk-ordered-catalog-oregon-kansas-live-annual-v1'
ORDERED_SHARED_OR_KS_TRIAL_EDITOR = 'ordered-catalog-oregon-kansas-live-trial-v1'
ORDERED_SHARED_OR_KS_TRIAL_SCHEMA = 'retirement-risk-ordered-catalog-oregon-kansas-live-trial-v1'
ORDERED_SHARED_OR_KS_MEDICARE_EDITOR = 'ordered-catalog-oregon-kansas-live-medicare-v1'
ORDERED_SHARED_OR_KS_MEDICARE_SCHEMA = 'retirement-risk-ordered-catalog-oregon-kansas-live-medicare-v1'
ORDERED_SHARED_CASH_SETTLEMENT_EDITOR = 'ordered-catalog-private-cash-settlement-v1'
ORDERED_SHARED_CASH_SETTLEMENT_SCHEMA = 'retirement-risk-ordered-catalog-private-cash-settlement-v1'
ORDERED_SHARED_NATIVE_SOURCE_EDITOR = 'ordered-catalog-private-six-state-native-source-v1'
ORDERED_SHARED_NATIVE_SOURCE_SCHEMA = 'retirement-risk-private-six-state-native-source-v1'
ORDERED_OR_KS_MEDICARE_SCHEMAS = (
    ORDERED_SHARED_OR_KS_MEDICARE_SCHEMA, ORDERED_SHARED_CASH_SETTLEMENT_SCHEMA, ORDERED_SHARED_NATIVE_SOURCE_SCHEMA,
)
ORDERED_OREGON_SAMPLED_CPI_EDITOR = 'ordered-catalog-private-oregon-sampled-cpi-comparison-v1'
ORDERED_OREGON_SAMPLED_CPI_SCHEMA = 'retirement-risk-ordered-catalog-private-oregon-sampled-cpi-comparison-v1'
ORDERED_OREGON_AUTOMATIC_CPI_EDITOR = 'ordered-catalog-private-oregon-sampled-cpi-funding-v1'
ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA = 'retirement-risk-ordered-catalog-private-oregon-sampled-cpi-funding-v1'
ORDERED_OREGON_COMMON_CPI_EDITOR = 'ordered-catalog-private-oregon-sampled-cpi-common-v1'
ORDERED_OREGON_COMMON_CPI_SCHEMA = 'retirement-risk-ordered-catalog-private-oregon-sampled-cpi-common-v1'
ORDERED_OREGON_COMMON_MEDICARE_EDITOR = 'ordered-catalog-private-oregon-sampled-cpi-medicare-v1'
ORDERED_OREGON_COMMON_MEDICARE_SCHEMA = 'retirement-risk-ordered-catalog-private-oregon-sampled-cpi-medicare-v1'
OREGON_SAMPLED_OPENING_AGE = 62
OREGON_SAMPLED_LAST_AGE = 105
OREGON_SAMPLED_PERIODS = OREGON_SAMPLED_LAST_AGE - OREGON_SAMPLED_OPENING_AGE + 1
ORDERED_COMBINED_CREDIT_SCHEMA = 'retirement-risk-ordered-catalog-combined-credit-intake-v1'
ORDERED_COMBINED_CREDIT_BOUND_SCHEMA = 'retirement-risk-ordered-catalog-combined-credit-bound-v1'
ORDERED_COMBINED_CREDIT_LIVE_SPENDING_SCHEMA = 'retirement-risk-ordered-catalog-combined-credit-live-spending-v1'
ORDERED_SHARED_COMBINED_CREDIT_SCHEMA = 'retirement-risk-ordered-catalog-shared-combined-credit-v1'
ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA = 'retirement-risk-ordered-catalog-shared-combined-credit-133-v1'
ORDERED_SHARED_CREDIT_TRIAL_SCHEMA = 'retirement-risk-ordered-catalog-shared-combined-credit-trial-v1'
ORDERED_SHARED_CREDIT_UPPER_SCHEMA = 'retirement-risk-ordered-catalog-shared-combined-credit-upper-v1'
ORDERED_RETIREMENT_GUARD_SCHEMA = 'retirement-risk-ordered-catalog-retirement-credit-guard-v1'
ORDERED_RETIREMENT_GUARD_EDITOR = 'ordered-catalog-retirement-credit-guard-v1'
ORDERED_MARKETPLACE_NATIVE_SCHEMA = 'retirement-risk-native-v9-ordered-catalog-marketplace'
ORDERED_MARKETPLACE_NATIVE_EDITOR = 'ordered-catalog-marketplace-native-v1'
ORDERED_MARKETPLACE_NATIVE_CONTEXT = 'native-risk-v9-ordered-catalog-marketplace|'
ORDERED_FIVE_STATE_NATIVE_SCHEMA = 'retirement-risk-native-v10-ordered-five-state'
ORDERED_FIVE_STATE_NATIVE_EDITOR = 'ordered-five-state-native-v1'
ORDERED_FIVE_STATE_NATIVE_CONTEXT = 'native-risk-v10-ordered-five-state|'
ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA = 'retirement-risk-native-v11-ordered-invested-kansas'
ORDERED_FIVE_STATE_INVESTED_NATIVE_EDITOR = 'ordered-invested-kansas-native-v1'
ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT = 'native-risk-v11-ordered-invested-kansas|'
ORDERED_NATIVE_SCHEMA = 'retirement-risk-native-v8-ordered-catalog'
ORDERED_NATIVE_EDITOR = 'ordered-state-catalog-native-v1'
ORDERED_NATIVE_CONTEXT = 'native-risk-v8-ordered-catalog|'
ORDERED_NATIVE_BATCH_GATE = (
    '=IF(EXACT(Inputs!$B$136,"OR"),IF(IFERROR(Oregon_Market_Receipt!$B$2,FALSE()),'
    'IF(AL6="OK",AL4,AL6),"Review the Oregon policy calendar through the required stress years."),IF(AL6="OK",AL4,AL6))'
)
ORDERED_NATIVE_VALUES = (OREGON_CATALOG, len(OREGON_POLICIES), *(value for policy in OREGON_POLICIES
                                                               for value in (policy.jurisdiction, policy.version)))
OREGON_MARKET_DISABLED = 'Saved market results are unavailable in the Oregon annual preview.'
OREGON_TRIAL_DISABLED = 'Oregon annual preview. Return to the base plan to see Oregon results.'
OREGON_VERSION_CELL = 'B273'
OREGON_PAYROLL_ROWS = (143, 144, 145, 146)
OREGON_STATUS = 'B147'
OREGON_MARKETPLACE_ROWS = {2027: (148, 150), 2028: (149, 151)}
OREGON_MARKETPLACE_INPUT_ROWS = tuple(sorted(row for pair in OREGON_MARKETPLACE_ROWS.values() for row in pair))
OREGON_STATE_MARKERS = (
    ('A273', 'Oregon state tax policy version'), (OREGON_VERSION_CELL, OREGON_POLICY.version),
)
OREGON_MARKERS = (
    ('A270', 'State tax policy catalog'), ('B270', OREGON_CATALOG),
    ('A271', 'State tax policy count'), ('B271', len(OREGON_POLICIES)),
    *TEXAS_MARKERS, *OREGON_STATE_MARKERS,
)
KANSAS_CATALOG_MARKERS = (
    ('A270', 'State tax policy catalog'), ('B270', KANSAS_CATALOG),
    ('A271', 'State tax policy count'), ('B271', len(KANSAS_PREVIEW_POLICIES)),
    *TEXAS_MARKERS, *OREGON_STATE_MARKERS,
)

KANSAS_VERSION_CELL = 'B275'
ORDERED_FIVE_STATE_NATIVE_VALUES = (KANSAS_CATALOG, len(KANSAS_PREVIEW_POLICIES),
                                    *(value for policy in KANSAS_PREVIEW_POLICIES
                                      for value in (policy.jurisdiction, policy.version)))
ORDERED_FIVE_STATE_NATIVE_MARKERS = (
    *KANSAS_CATALOG_MARKERS, ('A275', 'Kansas state tax policy version'),
    (KANSAS_VERSION_CELL, KANSAS_PLANNING_POLICY.version),
)
ORDERED_FIVE_STATE_NATIVE_BATCH_GATE = (
    '=IF(EXACT(Inputs!$B$136,"KS"),IF(IFERROR(Kansas_Market_Receipt!$B$4,FALSE()),'
    'IF(AL6="OK",AL4,AL6),"Review the Kansas policy calendar and inputs through the required stress years."),'
    + ORDERED_NATIVE_BATCH_GATE[1:] + ')'
)
