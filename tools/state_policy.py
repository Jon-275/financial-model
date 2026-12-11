"""Identify supported state tax rules and their published data vintages."""

from collections.abc import Mapping
from dataclasses import dataclass, replace


WORKBOOK_STATE_POLICY_SCHEMA = 'workbook-state-policy-v1'
WORKBOOK_STATE_POLICY_NATIVE_SCHEMA = 'retirement-risk-native-v2'
WORKBOOK_STATE_POLICY_NATIVE_CONTEXT = 'native-risk-v2|'
MULTI_STATE_WORKBOOK_SCHEMA = 'workbook-state-policy-v2'
MULTI_STATE_NATIVE_SCHEMA = 'retirement-risk-native-v4'
MULTI_STATE_NATIVE_CONTEXT = 'native-risk-v4|'
MULTI_STATE_PREVIEW_MARKET_DISABLED = 'Saved market results are disabled in the Florida state pilot.'
WORKBOOK_STATE_POLICY_SCHEMA_CELL = 'B266'
KANSAS_PREVIEW_SCHEMA = 'workbook-kansas-annual-preview-v1'
KANSAS_DATED_PREVIEW_SCHEMA = 'workbook-kansas-dated-preview-v1'
KANSAS_HORIZON_PREVIEW_SCHEMA = 'workbook-kansas-horizon-preview-v1'
KANSAS_TRIAL_PREVIEW_SCHEMA = 'workbook-kansas-trial-preview-v1'
KANSAS_RECEIPT_PREVIEW_SCHEMA = 'workbook-kansas-receipt-preview-v1'
KANSAS_STRESS_PREVIEW_SCHEMA = 'workbook-kansas-stress-preview-v1'
KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA = 'workbook-kansas-variable-cpi-preview-v1'
KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA = 'workbook-kansas-social-security-preview-v1'
KANSAS_POSITIVE_BROKERAGE_PREVIEW_SCHEMA = 'workbook-kansas-positive-brokerage-preview-v1'
KANSAS_SIGNED_BROKERAGE_PREVIEW_SCHEMA = 'workbook-kansas-signed-brokerage-preview-v1'
KANSAS_INVESTED_LIVE_PREVIEW_SCHEMA = 'workbook-kansas-invested-live-trial-v1'
KANSAS_INVESTED_STRESS_PREVIEW_SCHEMA = 'workbook-kansas-invested-stresses-v1'
KANSAS_INVESTED_SOCIAL_SECURITY_PREVIEW_SCHEMA = 'workbook-kansas-invested-social-security-preview-v1'
KANSAS_INVESTED_BENEFIT_TRIAL_SCHEMA = 'workbook-kansas-invested-benefit-trials-v1'
KANSAS_BROKERAGE_PREVIEW_SCHEMAS = (
    KANSAS_POSITIVE_BROKERAGE_PREVIEW_SCHEMA, KANSAS_SIGNED_BROKERAGE_PREVIEW_SCHEMA,
    KANSAS_INVESTED_LIVE_PREVIEW_SCHEMA, KANSAS_INVESTED_STRESS_PREVIEW_SCHEMA,
    KANSAS_INVESTED_SOCIAL_SECURITY_PREVIEW_SCHEMA, KANSAS_INVESTED_BENEFIT_TRIAL_SCHEMA,
)
KANSAS_MARKET_WORKBOOK_SCHEMA = 'workbook-kansas-native-market-v1'
KANSAS_MARKET_NATIVE_SCHEMA = 'retirement-risk-native-ks-v1'
KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA = 'workbook-kansas-native-market-v2'
KANSAS_VARIABLE_CPI_NATIVE_SCHEMA = 'retirement-risk-native-ks-v2'
KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA = 'workbook-kansas-invested-native-v3'
KANSAS_INVESTED_NATIVE_SCHEMA = 'retirement-risk-native-ks-v3'
KANSAS_MARKET_WORKBOOK_SCHEMAS = (
    KANSAS_MARKET_WORKBOOK_SCHEMA, KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA,
)
KANSAS_MARKET_NATIVE_SCHEMAS = (
    KANSAS_MARKET_NATIVE_SCHEMA, KANSAS_VARIABLE_CPI_NATIVE_SCHEMA, KANSAS_INVESTED_NATIVE_SCHEMA,
)
KANSAS_PREVIEW_SCHEMAS = (
    KANSAS_PREVIEW_SCHEMA, KANSAS_DATED_PREVIEW_SCHEMA, KANSAS_HORIZON_PREVIEW_SCHEMA, KANSAS_TRIAL_PREVIEW_SCHEMA,
    KANSAS_RECEIPT_PREVIEW_SCHEMA, KANSAS_STRESS_PREVIEW_SCHEMA, KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA,
    KANSAS_SOCIAL_SECURITY_PREVIEW_SCHEMA, *KANSAS_BROKERAGE_PREVIEW_SCHEMAS,
)
KANSAS_PREVIEW_INPUT_ROWS = (148, 149)
KANSAS_BROKERAGE_FACTS_ROW = 150
WORKBOOK_CA_POLICY_VERSION_CELL = 'B267'
WORKBOOK_FLORIDA_POLICY_VERSION_CELL = 'B269'
WORKBOOK_FLORIDA_POLICY_VERSION_LABEL = 'Florida state tax policy version'
WORKBOOK_STATE_POLICY_TABLE_LABELS = (
    ('A266', 'State tax workbook schema'),
    ('A267', 'California state tax policy version'),
)
WORKBOOK_JURISDICTION_ROW = 136
WORKBOOK_JURISDICTION_LABEL = 'State tax jurisdiction'
WORKBOOK_STATE_POLICY_SELECTION = f'INDEX($D${WORKBOOK_JURISDICTION_ROW}:$F${WORKBOOK_JURISDICTION_ROW},1,$B$4)'
WORKBOOK_STATE_POLICY_SELECTOR_FORMULA = (
    f'IFERROR(IF(ISBLANK({WORKBOOK_STATE_POLICY_SELECTION}),"",{WORKBOOK_STATE_POLICY_SELECTION}),"")'
)
WORKBOOK_JURISDICTION_ERROR = 'Check state tax jurisdiction'
WORKBOOK_JURISDICTION_NOTE = 'Use CA for a full-year California household.'
LEGACY_CA_POLICY_HEADERS = (
    ('Inputs', 'A128', 'Opening California capital loss carryforward'),
    ('Projection', 'BY4', 'California capital loss carryforward'),
)


@dataclass(frozen=True, slots=True)
class StatePolicy:
    """Versioned state rules. A missing publication year means no corresponding modeled charge."""

    jurisdiction: str
    version: str
    published_income_year: int | None
    published_sdi_year: int | None
    income_source: str
    sdi_source: str


CALIFORNIA_POLICY = StatePolicy(
    jurisdiction='CA',
    version='ca-individual-v2',
    published_income_year=2026,
    published_sdi_year=2027,
    income_source='https://www.ftb.ca.gov/about-ftb/newsroom/tax-news/2026/10.html',
    sdi_source='https://edd.ca.gov/en/Payroll_Taxes/Rates_and_Withholding/',
)

# A saved workbook names the California policy it was built for. New workbooks are built for
# ca-individual-v2, which applies the Form 540 exemption credit steps. A workbook built for
# ca-individual-v1 still loads and is checked against its own continuous phaseout.
CALIFORNIA_POLICY_V1 = replace(CALIFORNIA_POLICY, version='ca-individual-v1')
CALIFORNIA_POLICIES = {policy.version: policy for policy in (CALIFORNIA_POLICY, CALIFORNIA_POLICY_V1)}

FLORIDA_POLICY = StatePolicy(
    jurisdiction='FL',
    version='fl-individual-v1',
    published_income_year=None,
    published_sdi_year=None,
    income_source='https://floridarevenue.com/forms_library/current/brochure/gt800025.pdf',
    sdi_source='https://floridarevenue.com/Forms_library/current/guides/rt800002.pdf',
)

TEXAS_POLICY = StatePolicy(
    jurisdiction='TX',
    version='tx-individual-v1',
    published_income_year=None,
    published_sdi_year=None,
    income_source='https://comptroller.texas.gov/transparency/revenue/docs/96-1774.pdf',
    sdi_source='https://apps.twc.texas.gov/UBS/afbfaq.do',
)

# The independent annual candidate has its own identity outside the workbook catalog.
KANSAS_CANDIDATE_POLICY = StatePolicy(
    jurisdiction='KS',
    version='ks-individual-2027-candidate-v1',
    published_income_year=2027,
    published_sdi_year=None,
    income_source='https://www.ksrevenue.gov/taxnotices/notice26-11.pdf',
    sdi_source='https://www.kslegislature.gov/b2023_24/laws/044_000_0000_chapter/044_007_0000_article/044_007_0018_section/044_007_0018_k/',
)

KANSAS_PLANNING_POLICY = replace(KANSAS_CANDIDATE_POLICY, version='ks-individual-2027-nominal-v1')

# Priced every year in the shared candidate rows from the household's own figures
# (tools/kansas_state_quote.py), with no Kansas-only entries.
KANSAS_SHARED_POLICY = replace(KANSAS_CANDIDATE_POLICY, version='ks-individual-v1')

# Priced every year in the shared candidate rows from the household's own figures
# (tools/oregon_shared_quote.py), with no Oregon-only entries.
OREGON_SHARED_POLICY = StatePolicy(
    jurisdiction='OR',
    version='or-individual-v1',
    published_income_year=2026,
    published_sdi_year=None,
    income_source='https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf',
    sdi_source='',
)

# Priced every year in the shared candidate rows (tools/missouri_state_quote.py).
MISSOURI_POLICY = StatePolicy(
    jurisdiction='MO',
    version='mo-individual-v1',
    published_income_year=2026,
    published_sdi_year=None,
    income_source='https://dor.mo.gov/forms/MO-1040ES_2026.pdf',
    sdi_source='',
)

_MULTI_STATE_POLICIES = {policy.jurisdiction: policy for policy in (CALIFORNIA_POLICY, FLORIDA_POLICY)}
_ENGINE_POLICIES = {**_MULTI_STATE_POLICIES, TEXAS_POLICY.jurisdiction: TEXAS_POLICY}
# The states the Python annual model can price; the others are priced by the workbook alone.
ENGINE_JURISDICTIONS = frozenset(_ENGINE_POLICIES)
# Every state of the shared state tax table on Tax_Tables, in its column order (CA to MO).
TABLE_POLICIES = (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY, KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY,
                  MISSOURI_POLICY)
_TABLE_POLICIES = {policy.jurisdiction: policy for policy in TABLE_POLICIES}
# Where that table names each state (its header row) and the state's policy version (its first row).
STATE_TABLE_HEADER_ROW = 282
STATE_TABLE_VERSION_ROW = STATE_TABLE_HEADER_ROW + 1
STATE_TABLE_COLUMNS = dict(zip(_TABLE_POLICIES, 'BCDEFG', strict=True))


def state_table_code_cell(state: str) -> str:
    """Return the table header cell that names ``state``, for example ``B282`` for CA."""
    return f'{STATE_TABLE_COLUMNS[state]}{STATE_TABLE_HEADER_ROW}'


def state_table_admission_note() -> str:
    """Return the Inputs note that lists every state in the table."""
    codes = tuple(_TABLE_POLICIES)
    return f'Choose {", ".join(codes[:-1])} or {codes[-1]} for a full-year resident.'


def state_table_version_cell(state: str) -> str:
    """Return the table cell that holds ``state``'s policy version."""
    return f'{STATE_TABLE_COLUMNS[state]}{STATE_TABLE_VERSION_ROW}'

def native_suffix(california: StatePolicy = CALIFORNIA_POLICY) -> str:
    """Return the California identity tail of a native assumption record built for this policy."""
    return f't{california.jurisdiction}|t{WORKBOOK_STATE_POLICY_SCHEMA}|t{california.version}|'


def saved_california(version: object) -> StatePolicy:
    """Return the California policy a saved workbook names, or the current one when it names none."""
    return CALIFORNIA_POLICIES[version] if isinstance(version, str) and version in CALIFORNIA_POLICIES \
        else CALIFORNIA_POLICY


def runner_for(text: str, california: StatePolicy) -> str:
    """Return generated runner text as it was written for a workbook built under ``california``.

    A runner names the California version it checks; the runner saved in a workbook built for an
    earlier version is the same text with that version's literal, which is all that differs.
    """
    return text if california is CALIFORNIA_POLICY else text.replace(CALIFORNIA_POLICY.version, california.version)


WORKBOOK_STATE_POLICY_NATIVE_SUFFIX = native_suffix()


def resolve_state_policy(jurisdiction: object, version: object) -> StatePolicy:
    """Resolve explicit canonical values without a fallback for unknown input."""
    if type(jurisdiction) is not str or jurisdiction != CALIFORNIA_POLICY.jurisdiction:
        raise ValueError('Unsupported state tax jurisdiction.')
    if type(version) is not str or version not in CALIFORNIA_POLICIES:
        raise ValueError('Unsupported state tax policy version.')
    return CALIFORNIA_POLICIES[version]


def _resolve_policy(
    jurisdiction: object, version: object, policies: Mapping[str, StatePolicy],
) -> StatePolicy:
    """Require an exact code and policy version from the intended catalog."""
    if type(jurisdiction) is not str or jurisdiction not in policies:
        raise ValueError('Unsupported state tax jurisdiction.')
    policy = policies[jurisdiction]
    if jurisdiction == CALIFORNIA_POLICY.jurisdiction and type(version) is str and version in CALIFORNIA_POLICIES:
        return CALIFORNIA_POLICIES[version]
    if type(version) is not str or version != policy.version:
        raise ValueError('Unsupported state tax policy version.')
    return policy


def resolve_multi_state_policy(jurisdiction: object, version: object) -> StatePolicy:
    """Resolve a state admitted by the California and Florida workbook formats."""
    return _resolve_policy(jurisdiction, version, _MULTI_STATE_POLICIES)


def resolve_engine_state_policy(jurisdiction: object, version: object) -> StatePolicy:
    """Resolve the exact policy for an independent tax quote."""
    return _resolve_policy(jurisdiction, version, _ENGINE_POLICIES)


def resolve_table_state_policy(jurisdiction: object, version: object) -> StatePolicy:
    """Resolve a state the shared state tax table lists, with the version the table names."""
    return _resolve_policy(jurisdiction, version, _TABLE_POLICIES)
