"""Bind the versioned native risk record to the selected household and return history."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from filing_profile import HOUSEHOLD_LABEL, PROFILE_ACTIVE_FORMULA, PROFILE_ROW
from irmaa_history import HISTORY, HISTORY_CHECK_ROW, selector_formula
import state_catalog
from state_filing import FILING_SCHEMA as STATE_FILING_SCHEMA
from state_policy import (
    CALIFORNIA_POLICIES, CALIFORNIA_POLICY, FLORIDA_POLICY, MULTI_STATE_WORKBOOK_SCHEMA,
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_NATIVE_SCHEMA,
    StatePolicy, native_suffix, saved_california,
)


FILING_NATIVE_SCHEMA = 'retirement-risk-native-v3'
FILING_NATIVE_CONTEXT = 'native-risk-v3|'
WORKBOOK_FILING_SCHEMA_ROW = 268
WORKBOOK_FILING_SCHEMA_LABEL_CELL = f'A{WORKBOOK_FILING_SCHEMA_ROW}'
WORKBOOK_FILING_SCHEMA_LABEL = 'Household filing workbook schema'
WORKBOOK_FILING_SCHEMA_CELL = f'B{WORKBOOK_FILING_SCHEMA_ROW}'
WORKBOOK_FILING_SCHEMA = 'workbook-filing-profile-v1'

PRIOR_FILING_STATUS_ROW, OPENING_FILING_STATUS_ROW = (entry.status for entry in HISTORY)
PRIOR_RETURN_YEAR_ROW, OPENING_RETURN_YEAR_ROW = (entry.year for entry in HISTORY)
FILING_ROWS = (
    PROFILE_ROW, PRIOR_FILING_STATUS_ROW, OPENING_FILING_STATUS_ROW, PRIOR_RETURN_YEAR_ROW, OPENING_RETURN_YEAR_ROW,
)

_LEGACY_NATIVE_SCHEMA = 'retirement-risk-native-v1'
_LEGACY_NATIVE_CONTEXT = 'native-risk-v1|'
_CONTEXT_LIMIT = 32767


FILING_SELECTOR_FORMULAS = (
    (PROFILE_ROW, PROFILE_ACTIVE_FORMULA),
    *((row, selector_formula(row)) for row in FILING_ROWS[1:]),
)

FILING_CONTEXT_REFS = (
    ('Household filing profile', f'Inputs!$B${PROFILE_ROW}'),
    ('Medicare prior-year filing status', f'Inputs!$B${PRIOR_FILING_STATUS_ROW}'),
    ('Medicare opening-year filing status', f'Inputs!$B${OPENING_FILING_STATUS_ROW}'),
    ('Medicare prior return year', f'Inputs!$B${PRIOR_RETURN_YEAR_ROW}'),
    ('Medicare opening return year', f'Inputs!$B${OPENING_RETURN_YEAR_ROW}'),
    (WORKBOOK_FILING_SCHEMA_LABEL, f'Tax_Tables!$B${WORKBOOK_FILING_SCHEMA_ROW}'),
)


def _typed(value: str | int | None) -> str:
    """Use the workbook's blank, text, or scientific-format number representation."""
    if value is None:
        return 'b|'
    if isinstance(value, str):
        return f't{value}|'
    coefficient, exponent = f'{Decimal(value):.14E}'.split('E')
    return f'n{coefficient}E{int(exponent):+03d}|'


@dataclass(frozen=True, slots=True)
class FilingRiskIdentity:
    """Record the active profile and the two literal return-year facts."""

    selected: int
    profile: str
    prior_status: str | None
    opening_status: str | None
    prior_year: int | None
    opening_year: int | None

    @property
    def values(self) -> tuple[str, str | None, str | None, int | None, int | None]:
        """Return the same field order used by the workbook assumption record."""
        return self.profile, self.prior_status, self.opening_status, self.prior_year, self.opening_year

    @property
    def context_suffix(self) -> str:
        """Return the exact ordered filing and unchanged California identity tail."""
        return self.context_suffix_for(CALIFORNIA_POLICY)

    def context_suffix_for(self, california: StatePolicy) -> str:
        """Return the filing tail of a record built for the named California policy."""
        return ''.join(_typed(value) for value in self.values) + f't{WORKBOOK_FILING_SCHEMA}|{native_suffix(california)}'

    def state_filing_context_suffix(self, jurisdiction: str, california: StatePolicy = CALIFORNIA_POLICY) -> str:
        """Bind the same filed facts and both versioned state policies to a v5 record."""
        if jurisdiction not in (CALIFORNIA_POLICY.jurisdiction, FLORIDA_POLICY.jurisdiction):
            raise ValueError('Choose the literal state tax jurisdiction CA or FL.')
        state = (jurisdiction, MULTI_STATE_WORKBOOK_SCHEMA, california.version, FLORIDA_POLICY.version)
        return ''.join(_typed(value) for value in (*self.values, STATE_FILING_SCHEMA, *state))


    def state_catalog_context_suffix(self, jurisdiction: str, california: StatePolicy = CALIFORNIA_POLICY) -> str:
        """Bind the selected jurisdiction and every approved policy to a v6 record."""
        if jurisdiction not in {policy.jurisdiction for policy in state_catalog.POLICIES}:
            raise ValueError('Choose a literal state tax jurisdiction in the workbook catalog.')
        registry = tuple(california.version if value == CALIFORNIA_POLICY.version else value
                         for value in state_catalog.CONTEXT_VALUES)
        state = (jurisdiction, state_catalog.WORKBOOK_SCHEMA, *registry)
        return ''.join(_typed(value) for value in (*self.values, STATE_FILING_SCHEMA, *state))


def _scenario(value: object) -> int:
    """Require the workbook's literal scenario number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value not in (1, 2, 3):
        raise ValueError('Inputs!B4 must be a literal scenario number from 1 to 3.')
    return int(value)


def _profile(value: object, address: str) -> str:
    """Accept only the exact supported household structures."""
    if not isinstance(value, str) or value not in ('Joint', 'Single'):
        raise ValueError(f'Inputs!{address} must contain Joint or Single.')
    return value


def _status(value: object, address: str) -> str | None:
    """Accept an exact historical filing code or a blank fact."""
    if value in (None, ''):
        return None
    if not isinstance(value, str) or value not in ('MFJ', 'Single'):
        raise ValueError(f'Inputs!{address} must contain MFJ, Single, or a blank historical status.')
    return value


def _year(value: object, address: str) -> int | None:
    """Accept a literal calendar year or a blank without inferring placement."""
    if value in (None, ''):
        return None
    if not isinstance(value, (int, float)) or not 1900 <= value <= 9999 or value != int(value):
        raise ValueError(f'Inputs!{address} must contain a whole calendar year or be blank.')
    return int(value)


def _read_values(inputs: Mapping[str, object], column: str, selected: int) -> FilingRiskIdentity:
    """Read typed values from the selected source column or effective cache."""
    profile, prior_status, opening_status, prior_year, opening_year = (f'{column}{row}' for row in FILING_ROWS)
    return FilingRiskIdentity(
        selected,
        _profile(inputs.get(profile), profile),
        _status(inputs.get(prior_status), prior_status),
        _status(inputs.get(opening_status), opening_status),
        _year(inputs.get(prior_year), prior_year),
        _year(inputs.get(opening_year), opening_year),
    )


def read_selected_filing_identity(raw_inputs: Mapping[str, object],
                                  cached_inputs: Mapping[str, object]) -> FilingRiskIdentity:
    """Require canonical selectors and saved effective values matching the raw active scenario.

    The raw mapping contains formula text and literal values keyed by cell address.
    The cached mapping contains calculated values. Medicare applicability and the
    relation between the historical years and the opening year are checked elsewhere.
    """
    selected = _scenario(raw_inputs.get('B4'))
    if _scenario(cached_inputs.get('B4')) != selected:
        raise ValueError('Inputs!B4 saved selection differs from the raw scenario number.')
    for row, formula in FILING_SELECTOR_FORMULAS:
        if raw_inputs.get(f'B{row}') != formula:
            raise ValueError(f'Inputs!B{row} is missing its canonical selected filing formula.')
    raw = _read_values(raw_inputs, 'DEF'[selected - 1], selected)
    cached = _read_values(cached_inputs, 'B', selected)
    for row, literal, effective in zip(FILING_ROWS, raw.values, cached.values, strict=True):
        if literal != effective:
            raise ValueError(f'Inputs!B{row} saved filing value differs from the raw selected scenario.')
    return raw


def has_filing_layout_markers(raw_inputs: Mapping[str, object], raw_tables: Mapping[str, object], *,
                              projection_header: object = None) -> bool:
    """Recognize complete and partially removed filing layouts before legacy admission."""
    return (
        projection_header == HOUSEHOLD_LABEL
        or any(raw_inputs.get(f'{col}{row}') not in (None, '') for row in FILING_ROWS for col in 'ABDEF')
        or any(raw_inputs.get(f'{col}{HISTORY_CHECK_ROW}') not in (None, '') for col in 'AB')
        or any(raw_tables.get(cell) not in (None, '')
               for cell in (WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_CELL))
    )


def validate_native_filing_context(
    schema: object, context: object, *, raw_tables: Mapping[str, object],
    filing_identity: FilingRiskIdentity | None = None, filing_layout_present: bool = False,
) -> None:
    """Check the native header and typed identity against the read-only raw contract.

    Keep the existing v1 and v2 record formats. A v3 reader must also verify the
    existing California policy, financial drivers, and workbook gates before
    admitting a run. This check binds the header, selected scenario and suffix.
    """
    if schema == _LEGACY_NATIVE_SCHEMA:
        prefix = _LEGACY_NATIVE_CONTEXT
    elif schema == WORKBOOK_STATE_POLICY_NATIVE_SCHEMA:
        prefix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT
    elif schema == FILING_NATIVE_SCHEMA:
        prefix = FILING_NATIVE_CONTEXT
    else:
        raise ValueError('Risk_Data!Z2 has an unsupported native risk schema.')
    if not isinstance(context, str) or not len(prefix) < len(context) <= _CONTEXT_LIMIT:
        raise ValueError('Market_Paths!BB3 assumption record is missing or has an unsupported length.')
    if not context.startswith(prefix):
        raise ValueError('Market_Paths!BB3 assumption record version does not match the native risk schema.')

    if schema != FILING_NATIVE_SCHEMA:
        if (filing_layout_present or filing_identity is not None or has_filing_layout_markers({}, raw_tables)
                or any(context.endswith(f't{WORKBOOK_FILING_SCHEMA}|{native_suffix(policy)}')
                       for policy in CALIFORNIA_POLICIES.values())):
            raise ValueError('An older native risk schema cannot contain the filing profile layout or identity.')
        suffix = native_suffix(saved_california(raw_tables.get(WORKBOOK_CA_POLICY_VERSION_CELL)))
        explicit_ca = context.endswith(suffix)
        if explicit_ca != (schema == WORKBOOK_STATE_POLICY_NATIVE_SCHEMA):
            raise ValueError('Market_Paths!BB3 California policy identity does not match the native risk schema.')
        if explicit_ca and len(context) <= len(prefix) + len(suffix):
            raise ValueError('Market_Paths!BB3 California assumption record is incomplete.')
        return

    for cell, expected in (
        (WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_LABEL),
        (WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA),
    ):
        if raw_tables.get(cell) != expected:
            raise ValueError(f'Tax_Tables!{cell} must contain the literal filing schema marker.')
    if filing_identity is None:
        raise ValueError('A v3 record needs the validated selected filing identity.')
    start = prefix + _typed(filing_identity.selected)
    tail = filing_identity.context_suffix_for(saved_california(raw_tables.get(WORKBOOK_CA_POLICY_VERSION_CELL)))
    if not context.startswith(start) or not context.endswith(tail) or len(context) < len(start) + len(tail):
        raise ValueError('Market_Paths!BB3 does not match the selected filing and California identity.')
