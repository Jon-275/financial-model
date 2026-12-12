"""Define the guarded workbook state catalog and versioned risk contracts."""

from state_policy import TABLE_POLICIES, state_table_code_cell, state_table_version_cell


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
