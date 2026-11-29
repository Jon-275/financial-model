"""Define the state catalog used by the guarded Texas workbook preview."""

from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY


POLICIES = (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY)
WORKBOOK_SCHEMA = 'workbook-state-policy-v3'
CATALOG = 'state-policy-catalog-v1'
PREVIEW_SCHEMA = 'retirement-risk-state-catalog-preview-v1'
PREVIEW_MARKET_DISABLED = 'This state preview can inspect trials. It cannot save market results.'
TEXAS_VERSION_CELL = 'B272'
MARKERS = (
    ('A270', 'State tax policy catalog'), ('B270', CATALOG),
    ('A271', 'State tax policy count'), ('B271', len(POLICIES)),
    ('A272', 'Texas state tax policy version'), (TEXAS_VERSION_CELL, TEXAS_POLICY.version),
)
