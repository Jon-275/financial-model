"""Read a Phase 2 workbook without editing it or trusting uncached calculations."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, NoReturn, TYPE_CHECKING
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import investment_results
import input_order
from ordered_input_reader import OrderedInputWorkbook
from release_workbook import RETIREMENT_INSTALL_MARKER, RETIREMENT_RECOVERY_MARKER
import irmaa_history
import state_catalog
import state_filing
from filing_profile import (
    HOUSEHOLD_COLUMN, HOUSEHOLD_LABEL, MARKET_DISABLED_REASON, PROFILE_ACTIVE_FORMULA, PROFILE_LABEL,
    PROFILE_ROW, SINGLE_DORMANT_INPUTS,
)
from filing_risk_identity import (
    FILING_ROWS, FILING_SELECTOR_FORMULAS, WORKBOOK_FILING_SCHEMA_CELL,
    WORKBOOK_FILING_SCHEMA_LABEL, WORKBOOK_FILING_SCHEMA_LABEL_CELL, read_selected_filing_identity,
)
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_MARKET_NATIVE_SCHEMAS, KANSAS_MARKET_WORKBOOK_SCHEMAS,
    KANSAS_PREVIEW_SCHEMAS, LEGACY_CA_POLICY_HEADERS,
    MULTI_STATE_NATIVE_CONTEXT, MULTI_STATE_NATIVE_SCHEMA,
    MULTI_STATE_PREVIEW_MARKET_DISABLED, MULTI_STATE_WORKBOOK_SCHEMA, CALIFORNIA_POLICIES, saved_california,
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_LABEL,
    WORKBOOK_JURISDICTION_ERROR, WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_NOTE, WORKBOOK_JURISDICTION_ROW,
    WORKBOOK_STATE_POLICY_NATIVE_SCHEMA,
    WORKBOOK_STATE_POLICY_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_TABLE_LABELS,
    WORKBOOK_STATE_POLICY_SELECTOR_FORMULA, ENGINE_JURISDICTIONS, StatePolicy, resolve_table_state_policy,
    resolve_multi_state_policy, resolve_state_policy,
)

if TYPE_CHECKING:
    from .missouri_editable_tax import MissouriAtParFacts
    from .owned_brokerage import BrokerageOwnership
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet
    from openpyxl.worksheet.worksheet import Worksheet


Cell = int | float | str | None
Cells = Mapping[str, Cell]
Matrix = tuple[tuple[float, ...], ...]
_OPENING_YEAR = 2026
_FIRST_ROW = 5
_LAST_ROW = 130
SCENARIO_INPUT_ROWS = (*range(7, 17), *range(25, 63), 67, 68, 69, input_order.SPOUSE_MARKETPLACE_START_ROW,
                       *range(86, 99), *range(101, 125), 126, 127, 128)
CACHED_INPUT_ROWS = (*range(17, 25), *range(63, 67), 70, 71, 99, 125, 129)
HSA_RETURN_ROWS = (134, 135)
ONE_TIME_EXPENSE_ROWS = range(75, 83)
ASSET_ROWS = range(6, 11)
CORRELATION_HEADER_ROW = 15
CORRELATION_ROWS = range(16, 21)
TAX_TABLE_LAST_ROW = 265
RISK_CONTROL_ROWS = range(5, 9)
RISK_RETURN_BASIS_ROW = 9
RISK_STRESS_ROWS = range(14, 27)
_MODEL_RANGES = {'Projection': 84, 'Cash_Flow': 49, 'Healthcare': 32,
                 'Roth_Access': 42, 'Checks': 13}
_MODEL_TEXT = {'Projection': frozenset(('E', 'F')), 'Cash_Flow': frozenset(('L', 'AM')),
               'Healthcare': frozenset(('D', 'E', 'T', 'Z')), 'Roth_Access': frozenset()}
_MULTI_STATE_CA_LOSS_FORMULA = '=IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)'
_CALIFORNIA_ONLY_OUTPUTS = ('AS', 'AT', 'AU', 'BX', 'BY', 'CC', 'CD')
_FLORIDA_POLICY_LABEL_CELL = f'A{WORKBOOK_FLORIDA_POLICY_VERSION_CELL[1:]}'
_MULTI_STATE_SHEETS = ('Inputs', 'Tax_Tables', 'Risk_Data', 'Market_Paths')
_MULTI_STATE_MARKERS = (
    *WORKBOOK_STATE_POLICY_TABLE_LABELS,
    (WORKBOOK_STATE_POLICY_SCHEMA_CELL, MULTI_STATE_WORKBOOK_SCHEMA),
    (WORKBOOK_CA_POLICY_VERSION_CELL, CALIFORNIA_POLICY.version),
    (_FLORIDA_POLICY_LABEL_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_LABEL),
    (WORKBOOK_FLORIDA_POLICY_VERSION_CELL, FLORIDA_POLICY.version),
)
_EXCEL_CELL_TEXT_LIMIT = 32_767


class ScenarioError(ValueError):
    """Workbook validation failed. Messages name locations, never input values."""


@dataclass(frozen=True, slots=True)
class Allocation:
    asset_names: tuple[str, ...]
    means: tuple[float, ...]
    volatilities: tuple[float, ...]
    ordinary_yields: tuple[float, ...]
    qualified_yields: tuple[float, ...]
    correlation: Matrix
    # Account rows are taxable, traditional, Roth and HSA, in that order.
    working: Matrix
    retirement: Matrix


@dataclass(frozen=True, slots=True)
class YearSnapshot:
    row: int
    year: int
    projection: Cells
    cash: Cells
    health: Cells
    roth: Cells


@dataclass(frozen=True, slots=True)
class Scenario:
    selected: int
    inputs: Mapping[int, Cell]
    tax: Cells
    allocation: Allocation
    sequence: Mapping[int, float]
    stress_returns: tuple[float, ...]
    return_basis: int
    opening_projection: Cells
    opening_cash: Cells
    opening_health: Cells
    opening_roth: Cells
    years: tuple[YearSnapshot, ...]
    digest: str
    workbook_sha256: str
    retained_investment_basis: bool = False
    state_policy: StatePolicy = CALIFORNIA_POLICY
    state_pilot: bool = False
    state_filing: bool = False
    brokerage_ownership: BrokerageOwnership | None = None
    missouri_at_par: MissouriAtParFacts | None = None

    @property
    def tax_tables(self) -> Cells:
        return self.tax

    def account_returns(self, retired: bool) -> tuple[float, float, float, float]:
        """Read the base rates in taxable, pre-tax, Roth and HSA order."""
        offset = int(retired)
        roth = self.inputs[21 + offset]
        # Earlier workbooks applied the Roth rate to the HSA.
        return (self.inputs[17 + offset], self.inputs[19 + offset], roth,
                self.inputs.get(HSA_RETURN_ROWS[offset], roth))


def _invalid(location: str, reason: str) -> NoReturn:
    raise ScenarioError(f'{location}: {reason}.')


def _number(value: Cell, location: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        _invalid(location, 'expected a finite number')
    return float(value)


def _integer(value: Cell, location: str, low: int, high: int) -> int:
    number = _number(value, location)
    if not number.is_integer() or not low <= number <= high:
        _invalid(location, 'integer outside the supported range')
    return int(number)


def _matches(actual: Cell, expected: Cell, location: str) -> None:
    if type(expected) in (int, float):
        if math.isclose(_number(actual, location), expected, rel_tol=2e-12, abs_tol=1e-7):
            return
    elif actual == expected:
        return
    _invalid(location, 'saved calculation differs from the active assumptions; recalculate the workbook')


def _cell(cell, location: str) -> Cell:
    if cell.data_type in ('e', 'f'):
        _invalid(location, 'formula error or expected a literal value')
    value = cell.value
    if value is not None and type(value) not in (int, float, str):
        _invalid(location, 'unsupported cell type')
    if type(value) is float and not math.isfinite(value):
        _invalid(location, 'expected a finite number')
    return value


def workbook_has_state_catalog(raw: Workbook) -> bool:
    """Recognize the catalog even when some of its markers are missing."""
    if 'Risk_Data' in raw.sheetnames and raw['Risk_Data']['Z2'].value in (
            state_catalog.PREVIEW_SCHEMA, state_catalog.NATIVE_SCHEMA, state_catalog.OREGON_PREVIEW_SCHEMA,
            state_catalog.KANSAS_RISK_SCHEMA, state_catalog.KANSAS_TRIAL_SCHEMA,
            state_catalog.KANSAS_MARKETPLACE_TRIAL_SCHEMA, state_catalog.KANSAS_RECEIPT_SCHEMA,
            state_catalog.KANSAS_INVESTED_ANNUAL_SCHEMA, state_catalog.KANSAS_INVESTED_TRIAL_SCHEMA,
            state_catalog.KANSAS_INVESTED_STRESS_SCHEMA, state_catalog.KANSAS_INVESTED_SETTLEMENT_SCHEMA,
            state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA):
        return True
    if 'Market_Paths' in raw.sheetnames:
        market = raw['Market_Paths']
        context = market['BB3'].value
        if (market['AL3'].value in (state_catalog.PREVIEW_MARKET_DISABLED, state_catalog.OREGON_MARKET_DISABLED)
                or isinstance(context, str) and context.startswith((
                    state_catalog.NATIVE_CONTEXT, f'="{state_catalog.NATIVE_CONTEXT}"',
                ))):
            return True
    if 'Tax_Tables' in raw.sheetnames:
        tables = raw['Tax_Tables']
        return (tables[WORKBOOK_STATE_POLICY_SCHEMA_CELL].value in (
                    state_catalog.WORKBOOK_SCHEMA, state_catalog.OREGON_WORKBOOK_SCHEMA,
                    state_catalog.KANSAS_WORKBOOK_SCHEMA)
                or any(isinstance(value, str) and tables[cell].value == value
                       for cell, value in (*state_catalog.MARKERS, *state_catalog.OREGON_MARKERS)))
    return False


def workbook_has_state_filing(raw: Workbook) -> bool:
    """Detect the combined layout before a legacy runner can be attached."""
    sheets = raw.sheetnames
    if 'Risk_Data' in sheets and raw['Risk_Data']['Z2'].value in (
            state_filing.NATIVE_SCHEMA, state_catalog.NATIVE_SCHEMA):
        return True
    if 'Tax_Tables' in sheets and raw['Tax_Tables'][WORKBOOK_FILING_SCHEMA_CELL].value == state_filing.FILING_SCHEMA:
        return True
    if 'Inputs' in sheets and raw['Inputs'][f'A{PROFILE_ROW}'].value == state_filing.PROFILE_LABEL:
        return True
    if 'Market_Paths' in sheets:
        market = raw['Market_Paths']
        context = market['BB3'].value
        return (market['AL3'].value == state_filing.PREVIEW_MARKET_DISABLED
                or isinstance(context, str) and context.startswith((
                    state_filing.NATIVE_CONTEXT, f'="{state_filing.NATIVE_CONTEXT}"',
                )))
    return False


def workbook_has_multi_state_policy(raw: Workbook) -> bool:
    """Detect surviving state registry or native markers before legacy admission."""
    sheets = raw.sheetnames
    if 'Risk_Data' in sheets and raw['Risk_Data']['Z2'].value in (MULTI_STATE_NATIVE_SCHEMA, state_filing.NATIVE_SCHEMA):
        return True
    if 'Inputs' in sheets and raw['Inputs']['B128'].value == _MULTI_STATE_CA_LOSS_FORMULA:
        return True
    if 'Market_Paths' in sheets:
        context = raw['Market_Paths']['BB3'].value
        if isinstance(context, str) and context.startswith((
            MULTI_STATE_NATIVE_CONTEXT, f'="{MULTI_STATE_NATIVE_CONTEXT}"',
            state_filing.NATIVE_CONTEXT, f'="{state_filing.NATIVE_CONTEXT}"',
        )):
            return True
    if 'Tax_Tables' not in sheets:
        return False
    tables = raw['Tax_Tables']
    return (tables[WORKBOOK_STATE_POLICY_SCHEMA_CELL].value == MULTI_STATE_WORKBOOK_SCHEMA
            or tables[_FLORIDA_POLICY_LABEL_CELL].value == WORKBOOK_FLORIDA_POLICY_VERSION_LABEL
            or tables[WORKBOOK_FLORIDA_POLICY_VERSION_CELL].value is not None)


def workbook_has_explicit_state_policy(raw: Workbook) -> bool:
    """Recognize both a complete state schema and a partially removed one."""
    if workbook_has_multi_state_policy(raw):
        return True
    sheets = raw.sheetnames
    if 'Risk_Data' in sheets and raw['Risk_Data']['Z2'].value == WORKBOOK_STATE_POLICY_NATIVE_SCHEMA:
        return True
    if 'Inputs' in sheets:
        inputs = raw['Inputs']
        row = WORKBOOK_JURISDICTION_ROW
        tax_check = inputs['B129'].value
        references_jurisdiction = (isinstance(tax_check, str)
                                   and re.search(rf'\b[B-F]{row}\b', tax_check.upper().replace('$', '')) is not None)
        if (references_jurisdiction or inputs[f'G{row}'].value == WORKBOOK_JURISDICTION_NOTE
                or any(inputs[f'{column}{row}'].value is not None for column in 'ABDEF')):
            return True
    if 'Tax_Tables' not in sheets:
        return False
    tables = raw['Tax_Tables']
    return (
        any(tables[address].value is not None
            for address in (WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_CA_POLICY_VERSION_CELL))
        or any(tables[address].value == label for address, label in WORKBOOK_STATE_POLICY_TABLE_LABELS)
    )


def _require_legacy_california_layout(raw: Workbook) -> None:
    """Require both literal California ledger headings in a legacy workbook."""
    for sheet, cell, expected in LEGACY_CA_POLICY_HEADERS:
        if sheet not in raw.sheetnames or raw[sheet][cell].value != expected:
            _invalid(f'{sheet}!{cell}', 'cannot identify the legacy California tax layout')


def validate_native_state_policy_format(raw: Workbook, *, legacy_schema: str) -> bool:
    """Enforce raw native schema agreement and return whether the policy is explicit."""
    if workbook_has_multi_state_policy(raw):
        raise ScenarioError('Use the explicit multi-state reader for this native workbook.')
    schema = raw['Risk_Data']['Z2'].value
    if schema == WORKBOOK_STATE_POLICY_NATIVE_SCHEMA:
        expected = (*WORKBOOK_STATE_POLICY_TABLE_LABELS,
                    (WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SCHEMA),
                    (WORKBOOK_CA_POLICY_VERSION_CELL, None))
        if 'Tax_Tables' not in raw.sheetnames or any(
                raw['Tax_Tables'][cell].value not in CALIFORNIA_POLICIES if value is None
                else raw['Tax_Tables'][cell].value != value for cell, value in expected):
            raise ScenarioError('The v2 draft needs complete state tax schema and policy markers.')
        return True
    if schema != legacy_schema or workbook_has_explicit_state_policy(raw):
        raise ScenarioError('Use a supported native schema for this workbook layout.')
    _require_legacy_california_layout(raw)
    return False


def _require_multi_state_sheets(book: Workbook) -> None:
    """Ensure the required state sheets exist before resolving their markers."""
    for sheet in _MULTI_STATE_SHEETS:
        if sheet not in book.sheetnames:
            _invalid(sheet, 'the multi-state workbook requires this worksheet')


def workbook_policy(explicit: StatePolicy | None) -> StatePolicy:
    """Return the policy a workbook names; one without state policy markers is a current California build."""
    return explicit or CALIFORNIA_POLICY


def _saved_california(tables: 'Worksheet | ReadOnlyWorksheet') -> StatePolicy:
    """Return the California policy a workbook names: the current one, or ca-individual-v1 it was built for."""
    return saved_california(tables[WORKBOOK_CA_POLICY_VERSION_CELL].value)


def _multi_state_markers(with_state_catalog: bool,
                         california: StatePolicy = CALIFORNIA_POLICY) -> tuple[tuple[str, Cell], ...]:
    """Return the published CA and FL markers or the preview catalog markers."""
    markers = tuple((cell, california.version if cell == WORKBOOK_CA_POLICY_VERSION_CELL else value)
                    for cell, value in _MULTI_STATE_MARKERS)
    if not with_state_catalog:
        return markers
    state_markers = tuple((cell, state_catalog.WORKBOOK_SCHEMA if cell == WORKBOOK_STATE_POLICY_SCHEMA_CELL else value)
                          for cell, value in markers)
    return state_markers + state_catalog.MARKERS


def _multi_state_layout(raw: Workbook, *, selected: int, with_state_filing: bool = False,
                        catalog_schema: str | None = None) -> StatePolicy:
    """Resolve the authored state schema, selectors, and literal jurisdiction."""
    tables = raw['Tax_Tables']
    with_state_catalog = catalog_schema is not None
    california = _saved_california(tables)
    for address, expected in _multi_state_markers(with_state_catalog, california):
        if _cell(tables[address], f'Tax_Tables!{address}') != expected:
            _invalid(f'Tax_Tables!{address}', 'missing or unsupported multi-state policy marker')
    for address, value in ((WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_LABEL),
                           (WORKBOOK_FILING_SCHEMA_CELL, state_filing.FILING_SCHEMA)):
        actual = _cell(tables[address], f'Tax_Tables!{address}')
        if with_state_filing and actual != value:
            _invalid(f'Tax_Tables!{address}', 'expected the combined filing profile marker')
        if not with_state_filing and actual not in (None, ''):
            _invalid(f'Tax_Tables!{address}', 'incompatible filing profile marker in a state-only workbook')
    schema = state_filing.NATIVE_SCHEMA if with_state_filing else MULTI_STATE_NATIVE_SCHEMA
    if catalog_schema is not None:
        schema = catalog_schema
    if _cell(raw['Risk_Data']['Z2'], 'Risk_Data!Z2') != schema:
        _invalid('Risk_Data!Z2', 'expected the multi-state native schema')
    inputs = raw['Inputs']
    row = WORKBOOK_JURISDICTION_ROW
    if _cell(inputs[f'A{row}'], f'Inputs!A{row}') != WORKBOOK_JURISDICTION_LABEL:
        _invalid(f'Inputs!A{row}', 'missing state tax jurisdiction label')
    for address, expected in ((f'B{row}', '=' + WORKBOOK_STATE_POLICY_SELECTOR_FORMULA),
                              ('B128', _MULTI_STATE_CA_LOSS_FORMULA)):
        if inputs[address].data_type != 'f' or inputs[address].value != expected:
            _invalid(f'Inputs!{address}', 'expected the authored selection formula')
    location = f'{get_column_letter(selected + 3)}{row}'
    jurisdiction = _cell(inputs[location], f'Inputs!{location}')
    policies = state_catalog.POLICIES if with_state_catalog else (CALIFORNIA_POLICY, FLORIDA_POLICY)
    versions = {policy.jurisdiction: policy.version for policy in policies} | {'CA': california.version}
    if not isinstance(jurisdiction, str) or jurisdiction not in versions:
        _invalid(f'Inputs!{location}', 'unsupported or missing state tax jurisdiction')
    resolve = resolve_table_state_policy if with_state_catalog else resolve_multi_state_policy
    return resolve(jurisdiction, versions[jurisdiction])


def require_engine_state(policy: StatePolicy, location: str) -> StatePolicy:
    """Refuse a table state the Python annual model cannot price; the workbook alone prices it."""
    if policy.jurisdiction not in ENGINE_JURISDICTIONS:
        priced = ', '.join(sorted(ENGINE_JURISDICTIONS))
        _invalid(location, f'Python analysis prices {priced} only; run market risk for this state in desktop Excel')
    return policy


def _state_filing_controls(raw: Workbook, selected: int) -> None:
    """Require canonical selectors and literal supported household inputs."""
    inputs = raw['Inputs']
    location = f'Inputs!A{PROFILE_ROW}'
    if (_cell(inputs[f'A{PROFILE_ROW}'], location) != state_filing.PROFILE_LABEL
            or raw['Projection'][f'{HOUSEHOLD_COLUMN}4'].value != HOUSEHOLD_LABEL):
        _invalid(location, 'expected the combined household filing profile')
    for row, formula in FILING_SELECTOR_FORMULAS:
        if inputs[f'B{row}'].value != formula:
            _invalid(f'Inputs!B{row}', 'expected the authored filing selection formula')
    column = get_column_letter(selected + 3)
    address = f'{column}{PROFILE_ROW}'
    if _cell(inputs[address], f'Inputs!{address}') not in ('Joint', 'Single'):
        _invalid(f'Inputs!{address}', 'expected Joint or Single')
    _has_irmaa_history(inputs, inputs[address].value)


def _validate_saved_multi_state_selection(cached: Workbook, *, selected: int, policy: StatePolicy) -> None:
    """Verify the saved selection and suppress California loss outside California."""
    saved_inputs = cached['Inputs']
    _matches(_integer(_cell(saved_inputs['B4'], 'Inputs!B4'), 'Inputs!B4', 1, 3), selected, 'Inputs!B4')
    active = f'B{WORKBOOK_JURISDICTION_ROW}'
    _matches(_cell(saved_inputs[active], f'Inputs!{active}'), policy.jurisdiction, f'Inputs!{active}')
    if policy not in CALIFORNIA_POLICIES.values() and _number(_cell(saved_inputs['B128'], 'Inputs!B128'), 'Inputs!B128') != 0:
        _invalid('Inputs!B128', f'{policy.jurisdiction} requires zero effective California loss')


def _state_pilot_policy(raw: Workbook, cached: Workbook, *, selected: int, with_state_filing: bool = False,
                        with_state_catalog: bool = False) -> StatePolicy:
    """Check the independent-calculation-only preview and its saved state selection."""
    for book in (raw, cached):
        _require_multi_state_sheets(book)
    policy = _multi_state_layout(raw, selected=selected, with_state_filing=with_state_filing,
                                 catalog_schema=state_catalog.PREVIEW_SCHEMA if with_state_catalog else None)
    if with_state_filing:
        _state_filing_controls(raw, selected)
    risk, saved_risk = raw['Risk_Data'], cached['Risk_Data']
    if risk['Z1'].data_type != 'f' or _cell(saved_risk['Z1'], 'Risk_Data!Z1') != 'invalid':
        _invalid('Risk_Data!Z1', 'the preview requires a calculated invalid market status')
    for view in (risk, saved_risk):
        for row, (cell,) in enumerate(view['Z6:Z11'], 6):
            location = f'Risk_Data!Z{row}'
            if _cell(cell, location) not in (None, ''):
                _invalid(location, 'the preview must not carry saved run metadata')
    market, saved_market = raw['Market_Paths'], cached['Market_Paths']
    disabled = state_filing.PREVIEW_MARKET_DISABLED if with_state_filing else MULTI_STATE_PREVIEW_MARKET_DISABLED
    if with_state_catalog:
        from native_risk import BATCH_HISTORY_HORIZON

        disabled = state_catalog.PREVIEW_MARKET_DISABLED
        for address, expected in _multi_state_markers(with_state_catalog, _saved_california(raw['Tax_Tables'])):
            location = f'Tax_Tables!{address}'
            if _cell(cached['Tax_Tables'][address], location) != expected:
                _invalid(location, 'saved state policy marker differs from the catalog')
        _matches(_cell(saved_risk['Z2'], 'Risk_Data!Z2'), state_catalog.PREVIEW_SCHEMA, 'Risk_Data!Z2')
        for address, expected in (
            ('AL4', catalog_trial_gates(with_state_catalog=True)),
            ('AL5', {irmaa_history.workbook_status_formula(end_age='$F$3', prefix='Inputs!')}),
            ('AL6', {irmaa_history.workbook_status_formula(end_age=BATCH_HISTORY_HORIZON, prefix='Inputs!')}),
        ):
            if market[address].value not in expected:
                _invalid(f'Market_Paths!{address}', 'expected the authored catalog inspection check formula')
    if _cell(market['AL3'], 'Market_Paths!AL3') != disabled:
        _invalid('Market_Paths!AL3', 'the preview must block saved market runs')
    _matches(_cell(saved_market['AL3'], 'Market_Paths!AL3'), disabled, 'Market_Paths!AL3')
    if market['AL4'].data_type != 'f':
        _invalid('Market_Paths!AL4', 'expected the preview annual inspection check formula')
    for view in (market, saved_market):
        if _cell(view['BB3'], 'Market_Paths!BB3') not in (None, ''):
            _invalid('Market_Paths!BB3', 'the preview must not carry a saved risk assumption record')

    _validate_saved_multi_state_selection(cached, selected=selected, policy=policy)
    return policy


def catalog_trial_gates(*, with_state_catalog: bool) -> set[str]:
    """Return the annual trial gate a combined workbook carries.

    A catalog workbook admits every state the shared state tax table lists.
    """
    from native_risk import filing_inspection_formula

    return {filing_inspection_formula(with_state_policy=True, with_irmaa_history=True, with_state_filing=True,
                                      with_state_catalog=with_state_catalog, with_state_table=with_state_catalog)}


def _state_runtime_layout(raw: Workbook, *, with_state_filing: bool = False,
                          with_state_catalog: bool = False) -> tuple[int, StatePolicy]:
    """Read the authored registry and screen the connected market formulas."""
    _require_multi_state_sheets(raw)
    if not with_state_catalog and workbook_has_state_catalog(raw):
        _invalid('Risk_Data!Z2', 'the state catalog preview or runtime requires a matching native layout')
    selected = _integer(_cell(raw['Inputs']['B4'], 'Inputs!B4'), 'Inputs!B4', 1, 3)
    policy = _multi_state_layout(raw, selected=selected, with_state_filing=with_state_filing,
                                 catalog_schema=state_catalog.NATIVE_SCHEMA if with_state_catalog else None)
    market = raw['Market_Paths']
    gate = market['AL3']
    gate_start = f'=IF(Inputs!B129="{WORKBOOK_JURISDICTION_ERROR}",Inputs!B129,'
    gate_inputs = ('Inputs!B70', 'Risk_Settings!B29', 'Risk_Settings!B30', 'Risk_Settings!B35', '"OK"')
    if with_state_filing:
        from native_risk import BATCH_HISTORY_HORIZON

        _state_filing_controls(raw, selected)
        inspections = catalog_trial_gates(with_state_catalog=with_state_catalog)
        for address, formulas in (
            ('AL3', {state_filing.BATCH_STATUS_FORMULA}),
            ('AL4', inspections),
            ('AL5', {irmaa_history.workbook_status_formula(end_age='$F$3', prefix='Inputs!')}),
            ('AL6', {irmaa_history.workbook_status_formula(end_age=BATCH_HISTORY_HORIZON, prefix='Inputs!')}),
        ):
            if isinstance(raw, OrderedInputWorkbook):
                formulas = {input_order.editor_instructions(input_order.entry_checks(formula)) for formula in formulas}
            if market[address].value not in formulas:
                _invalid(f'Market_Paths!{address}', 'expected the authored combined market validation formula')
    elif (gate.data_type != 'f' or not isinstance(gate.value, str) or not gate.value.startswith(gate_start)
          or any(reference not in gate.value for reference in gate_inputs)):
        _invalid('Market_Paths!AL3', 'expected the authored state and market validation formula')
    context = market['BB3']
    chunks = context.value.split('&') if context.data_type == 'f' and isinstance(context.value, str) else []
    prefix = state_filing.NATIVE_CONTEXT if with_state_filing else MULTI_STATE_NATIVE_CONTEXT
    if with_state_catalog:
        prefix = state_catalog.NATIVE_CONTEXT
    if (len(chunks) < 2 or chunks[0] != f'="{prefix}"'
            or any(chunk != f'BD{row}' for row, chunk in enumerate(chunks[1:], 5))):
        _invalid('Market_Paths!BB3', 'expected the authored assumption record formula')
    return selected, policy


def validate_state_runtime_layout(raw: Workbook) -> StatePolicy:
    """Screen a trusted v4 source layout before it has calculated values."""
    _, policy = _state_runtime_layout(raw)
    return policy


def _ordered_workbook(raw: Workbook) -> OrderedInputWorkbook:
    """Report a damaged ordered layout through the scenario validation contract."""
    try:
        return OrderedInputWorkbook(raw)
    except ValueError as error:
        _invalid(input_order.SHEET, str(error))


def _native_inputs(raw: Workbook) -> Workbook | OrderedInputWorkbook:
    """Read verified literal entries for an ordered native workbook."""
    if input_order.SHEET in raw.sheetnames:
        ordered = _ordered_workbook(raw)
        if ordered.version != input_order.NATIVE_VERSION:
            _invalid(input_order.SHEET, 'build the ordered native layout to run market risk')
        return ordered
    return raw


def validate_state_filing_layout(raw: Workbook) -> StatePolicy:
    """Screen a combined workbook before any native market settings change."""
    _, policy = _state_runtime_layout(_native_inputs(raw), with_state_filing=True)
    return policy


def validate_state_catalog_layout(raw: Workbook) -> StatePolicy:
    """Screen the native catalog layout before any market settings change."""
    _, policy = _state_runtime_layout(_native_inputs(raw), with_state_filing=True, with_state_catalog=True)
    return policy


def _state_runtime_policy(raw: Workbook, cached: Workbook, *, native_market: bool,
                          with_state_filing: bool = False, with_state_catalog: bool = False) -> StatePolicy:
    """Bind the native assumption record to its recalculated state and selection."""
    selected, policy = _state_runtime_layout(raw, with_state_filing=with_state_filing,
                                            with_state_catalog=with_state_catalog)
    _require_multi_state_sheets(cached)
    _validate_saved_multi_state_selection(cached, selected=selected, policy=policy)
    schema = state_filing.NATIVE_SCHEMA if with_state_filing else MULTI_STATE_NATIVE_SCHEMA
    if with_state_catalog:
        schema = state_catalog.NATIVE_SCHEMA
    _matches(_cell(cached['Risk_Data']['Z2'], 'Risk_Data!Z2'), schema, 'Risk_Data!Z2')
    saved_tables = cached['Tax_Tables']
    california = _saved_california(raw['Tax_Tables'])
    for address, expected in _multi_state_markers(with_state_catalog, california):
        location = f'Tax_Tables!{address}'
        _matches(_cell(saved_tables[address], location), expected, location)
    market = cached['Market_Paths']
    # Independent Python analysis uses the base horizon and its own market settings.
    if native_market and _cell(market['AL3'], 'Market_Paths!AL3') != 'OK':
        _invalid('Market_Paths!AL3', 'recalculate and review the market assumptions')
    if with_state_filing and native_market:
        for address in ('AL4', 'AL5', 'AL6'):
            if _cell(market[address], f'Market_Paths!{address}') != 'OK':
                _invalid(f'Market_Paths!{address}', 'recalculate and review the dated returns before running risk')
    record = _cell(market['BB3'], 'Market_Paths!BB3')
    version = state_filing.NATIVE_CONTEXT if with_state_filing else MULTI_STATE_NATIVE_CONTEXT
    if with_state_catalog:
        version = state_catalog.NATIVE_CONTEXT
    prefix = f'{version}n{selected}.00000000000000E+00|'
    suffix = (f't{policy.jurisdiction}|t{MULTI_STATE_WORKBOOK_SCHEMA}|'
              f't{california.version}|t{FLORIDA_POLICY.version}|')
    if with_state_filing:
        for address, value in ((WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_LABEL),
                               (WORKBOOK_FILING_SCHEMA_CELL, state_filing.FILING_SCHEMA)):
            location = f'Tax_Tables!{address}'
            _matches(_cell(saved_tables[address], location), value, location)
        fields = ('B4', *(f'{column}{row}' for row in FILING_ROWS for column in 'BDEF'))
        raw_values = {field: raw['Inputs'][field].value for field in fields}
        cached_values = {field: cached['Inputs'][field].value for field in fields if field.startswith('B')}
        try:
            identity = read_selected_filing_identity(raw_values, cached_values)
        except ValueError as error:
            raise ScenarioError(str(error)) from None
        context_suffix = (identity.state_catalog_context_suffix if with_state_catalog
                          else identity.state_filing_context_suffix)
        suffix = context_suffix(policy.jurisdiction, california)
    if (not isinstance(record, str) or not len(prefix) + len(suffix) < len(record) <= _EXCEL_CELL_TEXT_LIMIT
            or not record.startswith(prefix) or not record.endswith('|' + suffix)):
        _invalid('Market_Paths!BB3', 'the record does not match the selected scenario and policy versions')
    return policy


def _workbook_state_policy(raw: Workbook, cached: Workbook, *, selected: int,
                           allow_state_pilot: bool = False) -> StatePolicy | None:
    """Read explicit state inputs or recognize the known legacy California layout."""
    if workbook_has_multi_state_policy(raw):
        if not allow_state_pilot:
            _invalid(f'Tax_Tables!{WORKBOOK_STATE_POLICY_SCHEMA_CELL}',
                     'use an explicit multi-state preview or runtime reader')
        return _state_pilot_policy(raw, cached, selected=selected)
    if not workbook_has_explicit_state_policy(raw):
        _require_legacy_california_layout(raw)
        return None

    inputs, tax_tables = raw['Inputs'], raw['Tax_Tables']
    row = WORKBOOK_JURISDICTION_ROW
    label, active = f'A{row}', f'B{row}'
    schema, version = WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_CA_POLICY_VERSION_CELL
    if _cell(tax_tables[schema], f'Tax_Tables!{schema}') != WORKBOOK_STATE_POLICY_SCHEMA:
        _invalid(f'Tax_Tables!{schema}', 'unsupported or missing state tax workbook schema')
    if inputs[label].value != WORKBOOK_JURISDICTION_LABEL:
        _invalid(f'Inputs!{label}', 'missing state tax jurisdiction label')
    if inputs[active].data_type != 'f':
        _invalid(f'Inputs!{active}', 'expected the active state jurisdiction formula')
    policy_version = _cell(tax_tables[version], f'Tax_Tables!{version}')
    if policy_version not in CALIFORNIA_POLICIES:
        _invalid(f'Tax_Tables!{version}', 'unsupported or missing California policy version')
    address = f'{get_column_letter(selected + 3)}{row}'
    jurisdiction = _cell(inputs[address], f'Inputs!{address}')
    try:
        policy = resolve_state_policy(jurisdiction, policy_version)
    except ValueError:
        _invalid(f'Inputs!{address}', 'unsupported or missing state tax jurisdiction')
    _matches(_cell(cached['Inputs'][active], f'Inputs!{active}'), policy.jurisdiction, f'Inputs!{active}')
    return policy


def _grid(sheet, min_row: int, max_row: int, max_column: int) -> dict[int, dict[str, Cell]]:
    columns = [get_column_letter(i) for i in range(1, max_column + 1)]
    return {
        row: {col: _cell(cell, f'{sheet.title}!{col}{row}') for col, cell in zip(columns, cells)}
        for row, cells in enumerate(
            sheet.iter_rows(min_row=min_row, max_row=max_row, max_col=max_column), min_row
        )
    }


def _one_offs(raw) -> dict[int, float]:
    inputs = raw['Inputs']
    if any(_cell(inputs[address], f'Inputs!{address}') not in (None, '') for address in ('B83', 'C83')):
        _invalid('Inputs!B83:C83', 'move one-time expenses to rows 75–82')
    entries: dict[int, float] = {}
    for row, (_, year_cell, amount_cell) in enumerate(
        inputs.iter_rows(min_row=ONE_TIME_EXPENSE_ROWS.start,
                         max_row=ONE_TIME_EXPENSE_ROWS.stop - 1, max_col=3),
        ONE_TIME_EXPENSE_ROWS.start,
    ):
        year = _cell(year_cell, f'Inputs!B{row}')
        amount = _cell(amount_cell, f'Inputs!C{row}')
        if year in (None, '') and amount in (None, '', 0):
            continue
        year = _integer(year, f'Inputs!B{row}', 1900, 9999)
        amount = _number(amount, f'Inputs!C{row}') if amount not in (None, '') else 0.0
        if amount < 0:
            _invalid(f'Inputs!C{row}', 'expected a nonnegative expense')
        entries[year] = entries.get(year, 0.0) + amount
    return entries


def _filing_profile(raw: Workbook, cached: Workbook, selected: int, *, allow_diagnostic: bool,
                    with_state_filing: bool = False) -> str | None:
    """Validate the authored household profile and its saved active selection."""
    inputs = raw['Inputs']
    annual_label = raw['Projection'][f'{HOUSEHOLD_COLUMN}4'].value
    cells = {column: inputs[f'{column}{PROFILE_ROW}'] for column in 'ABDEF'}
    present = (annual_label is not None or raw['Projection'][f'{HOUSEHOLD_COLUMN}5'].value is not None
               or any(cell.value is not None for cell in cells.values()))
    if not present:
        return None
    if with_state_filing:
        _state_filing_controls(raw, selected)
    elif not allow_diagnostic:
        raise ScenarioError(MARKET_DISABLED_REASON)
    elif (cells['A'].value != PROFILE_LABEL or cells['B'].value != PROFILE_ACTIVE_FORMULA
          or annual_label != HOUSEHOLD_LABEL or raw['Market_Paths']['AL3'].value != MARKET_DISABLED_REASON):
        _invalid(f'Inputs!A{PROFILE_ROW}:F{PROFILE_ROW}', 'unsupported or incomplete diagnostic household format')
    position = get_column_letter(selected + 3)
    profile = _cell(cells[position], f'Inputs!{position}{PROFILE_ROW}')
    if profile not in ('Joint', 'Single'):
        _invalid(f'Inputs!{position}{PROFILE_ROW}', 'expected Joint or Single')
    active = f'B{PROFILE_ROW}'
    _matches(_cell(cached['Inputs'][active], f'Inputs!{active}'), profile, f'Inputs!{active}')
    return profile


def _has_irmaa_history(raw_inputs: ReadOnlyWorksheet, profile: str | None) -> bool:
    """Require the dated history layout whenever its controls appear."""
    rows = (*irmaa_history.HISTORY_ENTRY_ROWS, irmaa_history.HISTORY_CHECK_ROW)
    entries = dict(enumerate(raw_inputs.iter_rows(min_row=rows[0], max_row=rows[-1], max_col=6), rows[0]))
    check = irmaa_history.HISTORY_CHECK_ROW
    if not any(cells[index].value is not None for cells in entries.values() for index in (0, 1, 3, 4, 5)):
        return False
    if profile is None and (check not in entries or entries[check][0].value != irmaa_history.HISTORY_LABEL):
        return False
    if (profile is None or set(rows) != entries.keys()
            or entries[check][0].value != irmaa_history.HISTORY_LABEL or entries[check][1].data_type != 'f'
            or any(entries[row][1].value != irmaa_history.selector_formula(row)
                   for row in irmaa_history.HISTORY_ENTRY_ROWS)):
        _invalid(f'Inputs!A{check}:B{check}', 'unsupported or incomplete Medicare return history layout')
    return True


def _read_irmaa_history(raw_inputs: ReadOnlyWorksheet, cached_inputs: ReadOnlyWorksheet,
                        inputs: dict[int, Cell], selected_col: str, *, end_age: int | None = None) -> None:
    """Read the exact returns needed by the two-year lookback and verify their caches."""
    horizon = int(inputs[53]) if end_age is None else end_age
    for entry in irmaa_history.HISTORY:
        rows = (entry.magi, entry.status, entry.year)
        inputs.update({entry.magi: -1, entry.status: None, entry.year: None})
        coverage = irmaa_history.covered_beneficiaries(inputs, entry.year_offset + 2, end_age=horizon)
        if not any(coverage):
            continue
        locations = tuple(f'Inputs!{selected_col}{row}' for row in rows)
        values = tuple(_cell(raw_inputs[f'{selected_col}{row}'], location)
                       for row, location in zip(rows, locations, strict=True))
        reason = irmaa_history.record_error(*values, int(inputs[130]) + entry.year_offset, sum(coverage))
        if reason:
            index = ('magi', 'status', 'year').index('status' if reason == 'joint' else reason)
            _invalid(locations[index], irmaa_history.error_message(entry, reason))
        for row, value in zip(rows, values, strict=True):
            location = f'Inputs!B{row}'
            _matches(_cell(cached_inputs[f'B{row}'], location), value, location)
            inputs[row] = value
    check = irmaa_history.HISTORY_CHECK_ROW
    if _cell(cached_inputs[f'B{check}'], f'Inputs!B{check}') != 'OK':
        _invalid(f'Inputs!B{check}', 'Medicare return history has not passed validation')


def _inputs(raw, cached, *, allow_household_diagnostic: bool = False, with_state_filing: bool = False,
            california_loss_applies: bool = True) -> tuple[int, dict[int, Cell], dict[int, float]]:
    source = list(raw['Inputs'].iter_rows(min_row=4, max_row=129, max_col=6))
    selected = _integer(_cell(source[0][1], 'Inputs!B4'), 'Inputs!B4', 1, 3)
    data = _grid(cached['Inputs'], 4, 129, 2)
    selected_col = get_column_letter(selected + 3)
    profile = _filing_profile(raw, cached, selected, allow_diagnostic=allow_household_diagnostic,
                              with_state_filing=with_state_filing)
    dated_history = _has_irmaa_history(raw['Inputs'], profile)
    detailed_cell = source[101 - 4][selected + 2]
    detailed = _integer(_cell(detailed_cell, f'Inputs!{selected_col}101'), 'Inputs!B101', 0, 1)
    inputs = {4: selected}
    if profile is not None:
        inputs[PROFILE_ROW] = profile
    # The planning-fields validation formula identifies workbooks with the
    # opening-year, fee and healthcare-inflation settings regardless of labels.
    modern = raw['Inputs']['B133'].data_type == 'f'
    if dated_history and not modern:
        _invalid('Inputs!B133', 'dated Medicare returns require an opening year')
    ages = []
    for row in (8, 10, 53):
        location = f'Inputs!{selected_col}{row}'
        ages.append(_integer(_cell(source[row - 4][selected + 2], location), location, 0, 125))
    opening_age, retirement_age, last_age = ages
    unused = {12, 36} if last_age <= opening_age or retirement_age <= opening_age + 1 else set()
    if last_age < max(retirement_age, opening_age + 1):
        unused.add(37)
    for row in SCENARIO_INPUT_ROWS:
        if dated_history and row in (122, 123):
            continue
        if profile == 'Single' and row in SINGLE_DORMANT_INPUTS:
            inputs[row] = SINGLE_DORMANT_INPUTS[row]
            continue
        if row == 128 and not california_loss_applies:
            # The pilot already verified its canonical formula and exact zero cache.
            inputs[row] = 0
            continue
        location = f'Inputs!{selected_col}{row}'
        value = _cell(source[row - 4][selected + 2], location)
        saved = data[row]['B']
        if row == 7:
            if not isinstance(value, str) or not value.strip():
                _invalid(location, 'expected a scenario name')
        elif row in unused and value is None:
            value = 0
            # Excel and Calc can save a reference to an empty input as blank or zero.
            if saved not in (None, '', 0):
                _invalid(f'Inputs!B{row}', 'saved calculation differs from the empty input; recalculate the workbook')
            saved = 0
        elif value is None and not detailed and 102 <= row <= 124:
            # INDEX returns zero for an unused blank legacy healthcare input.
            value = 0
        elif value is None and row == input_order.SPOUSE_MARKETPLACE_START_ROW:
            # Blank means the spouse's Marketplace credit starts at retirement; the selector shows 0.
            value = 0
        else:
            _number(value, location)
        if modern and row == 55:
            if not 0 <= value <= 1:
                _invalid(location, 'expected a share from zero to one')
            value *= inputs[44]
        _matches(saved, value, f'Inputs!B{row}')
        inputs[row] = value

    selected_rates = raw['Asset_Allocation']['B99'].data_type == 'f'
    if selected_rates:
        grid = _grid(cached['Asset_Allocation'], 99, 105, 3)
        for row, address in investment_results.CELLS.items():
            value = grid[int(address[1:])][address[0]]
            inputs[row] = _number(value, f'Asset_Allocation!{address}')

    for row in CACHED_INPUT_ROWS:
        if selected_rates and row in investment_results.CELLS:
            continue
        value = data[row]['B']
        if row in (71, 99, 125, 129):
            if dated_history and row == 71:
                # Validate the dated raw returns below before reporting a generic status.
                inputs[row] = value
                continue
            if value != 'OK':
                _invalid(f'Inputs!B{row}', 'scenario validation has not passed')
        else:
            _number(value, f'Inputs!B{row}')
        inputs[row] = value

    if modern:
        raw_inputs = raw['Inputs']
        inputs[130] = _integer(_cell(raw_inputs['B130'], 'Inputs!B130'), 'Inputs!B130', _OPENING_YEAR, 9874)
        inputs[131] = _number(_cell(raw_inputs['B131'], 'Inputs!B131'), 'Inputs!B131')
        medical = _cell(raw_inputs['B132'], 'Inputs!B132')
        inputs[132] = inputs[14] if medical in (None, '') else _number(medical, 'Inputs!B132')
        if not 0 <= inputs[131] < 1 or inputs[132] <= -1:
            _invalid('Inputs!B131:B132', 'fee or healthcare inflation is outside the supported range')
        if _cell(cached['Inputs']['B133'], 'Inputs!B133') != 'OK':
            _invalid('Inputs!B133', 'planning assumptions have not passed validation')
    if dated_history:
        _read_irmaa_history(raw['Inputs'], cached['Inputs'], inputs, selected_col)
        if inputs[71] != 'OK':
            _invalid('Inputs!B71', 'scenario validation has not passed')
    if not selected_rates and raw['Inputs']['B134'].data_type == 'f':
        for row in HSA_RETURN_ROWS:
            location = f'Inputs!B{row}'
            inputs[row] = _number(_cell(cached['Inputs'][f'B{row}'], location), location)
    _validate_assumptions(inputs)
    return selected, inputs, _one_offs(raw)


def _validate_assumptions(inputs: Mapping[int, Cell]) -> None:
    def integer(row, low, high):
        return _integer(inputs[row], f'Inputs!B{row}', low, high)

    start = integer(8, 0, 125)
    end = integer(53, start, 125)
    _matches(inputs[70], end - start + 1, 'Inputs!B70')
    for row in (9, 10, 45, 50, 67, 87, 88):
        integer(row, 0, 125)
    # Like the workbook's healthcare check, judge the spouse credit start age only for a
    # two-person plan with detailed healthcare; elsewhere the field is unused.
    if inputs.get(101) == 1 and inputs.get(PROFILE_ROW) != 'Single':
        integer(input_order.SPOUSE_MARKETPLACE_START_ROW, 0, 125)
    for row in (54, 58):
        if inputs[row] != 999:
            integer(row, 0, 125)
    for row in (11, 28, 48, 97):
        integer(row, 1, 2)
    for row in (15, 16):
        integer(row, 1, 3)
    for row in (29, 92, 93, 94):
        integer(row, 0, int(inputs.get(130, _OPENING_YEAR)))
    for row in (95, 96):
        integer(row, 0, 126)
    for row in (68, 98):
        integer(row, 0, 1)
    integer(39, 0, 9999)
    integer(40, 0, 12)
    integer(60, 0, 125)

    for row in (12, *range(25, 28), *range(30, 39), 41, 42, 43, 44,
                46, 47, 49, 51, 52, 55, 56, 57, 59, 62, 127, 128):
        if inputs[row] < 0:
            _invalid(f'Inputs!B{row}', 'expected a nonnegative amount')
    for row in (61, 69, 86, 89, 90, 91, 126):
        if not 0 <= inputs[row] <= 1:
            _invalid(f'Inputs!B{row}', 'expected a fraction from zero to one')
    if inputs[14] <= -1 or inputs[13] < -1:
        _invalid('Inputs!B13:B14', 'wage growth or inflation is outside the supported range')
    if inputs[87] > inputs[88]:
        _invalid('Inputs!B87:B88', 'outside income ends before it starts')
    if inputs[28] == 1 and inputs[30] > inputs[27]:
        _invalid('Inputs!B27:B30', 'accessible Roth IRA basis exceeds its opening balance')
    if inputs[25] == 0 and inputs[51] > 0:
        _invalid('Inputs!B25/B51', 'taxable basis requires an opening taxable account')
    if inputs.get(PROFILE_ROW) == 'Single':
        for row in (97, 121):
            if inputs[row] != 1:
                _invalid(f'Inputs!B{row}', 'a Single plan requires the primary account owner')


def asset_profile_start(number: int) -> int:
    return 26 + 9 * (number - 1)


def _allocation(raw, inputs, *, reconcile_yields: bool = True) -> Allocation:
    sheet = raw['Asset_Allocation']
    rows = _grid(sheet, ASSET_ROWS.start, ASSET_ROWS.stop - 1, 5) | _grid(
        sheet, CORRELATION_HEADER_ROW, CORRELATION_ROWS.stop - 1, 6)
    for number in {int(inputs[15]), int(inputs[16])}:
        start = asset_profile_start(number)
        rows.update(_grid(sheet, start, start + 4, 5))

    def numbers(col, indexes):
        return tuple(_number(rows[row][col], f'Asset_Allocation!{col}{row}') for row in indexes)

    selected_rates = sheet['B99'].data_type == 'f'

    def rate_location(row):
        if selected_rates:
            return f'Asset_Allocation!{investment_results.CELLS[row]}'
        return f'Inputs!B{row}'

    asset_rows = ASSET_ROWS
    names = tuple(rows[row]['A'] for row in asset_rows)
    if any(not isinstance(name, str) or not name.strip() for name in names) or len(set(names)) != 5:
        _invalid('Asset_Allocation!A6:A10', 'expected five distinct asset labels')
    means, vols, ordinary, qualified = (numbers(col, asset_rows) for col in 'BCDE')
    if min(means) <= -1 or min(*vols, *ordinary, *qualified) < 0:
        _invalid('Asset_Allocation!B6:E10', 'return, volatility or yield is outside the supported range')
    corr = tuple(tuple(numbers(col, (row,))[0] for col in 'BCDEF') for row in CORRELATION_ROWS)
    if any(rows[row]['A'] != name or rows[CORRELATION_HEADER_ROW][col] != name
           for row, col, name in zip(CORRELATION_ROWS, 'BCDEF', names)):
        _invalid('Asset_Allocation!A15:F20', 'correlation labels differ from the asset order')
    for i, values in enumerate(corr):
        if not math.isclose(values[i], 1, abs_tol=1e-10) or any(
            abs(value) > 1 or not math.isclose(value, corr[j][i], abs_tol=1e-10)
            for j, value in enumerate(values)
        ):
            _invalid('Asset_Allocation!B16:F20', 'correlations must be symmetric with unit diagonals')

    def profile(number):
        start = asset_profile_start(int(number))
        profile_rows = range(start, start + 5)
        if tuple(rows[row]['A'] for row in profile_rows) != names:
            _invalid('Asset_Allocation', 'profile labels differ from the asset order')
        weights = tuple(numbers(col, profile_rows) for col in 'BCDE')
        for col, account in zip('BCDE', weights):
            if min(account) < 0 or not math.isclose(sum(account), 1, abs_tol=1e-9):
                _invalid(f'Asset_Allocation!{col}{start}:{col}{start + 4}',
                         'allocation weights must be nonnegative and total 100%')
        return weights

    working = profile(inputs[15])
    retirement = profile(inputs[16])
    for weights, return_rows, qualified_row, ordinary_row in (
        (working, (17, 19, 21, HSA_RETURN_ROWS[0]), 63, 65),
        (retirement, (18, 20, 22, HSA_RETURN_ROWS[1]), 64, 66),
    ):
        for row, weight in zip(return_rows, weights):
            if row not in inputs:
                continue
            gross = math.fsum(x * y for x, y in zip(weight, means))
            net = (1 + gross) * (1 - inputs.get(131, 0)) - 1
            _matches(inputs[row], net, rate_location(row))
        if reconcile_yields:
            for row, yields in ((qualified_row, qualified), (ordinary_row, ordinary)):
                _matches(inputs[row], math.fsum(x * y for x, y in zip(weights[0], yields)), rate_location(row))
    return Allocation(names, means, vols, ordinary, qualified, corr, working, retirement)


def _tax_tables(raw, cached) -> tuple[dict[str, Cell], dict[str, Cell]]:
    last = TAX_TABLE_LAST_ROW if raw['Tax_Tables']['A253'].value == 'DIRECT ROTH IRA CONTRIBUTIONS' else 252
    rows = _grid(cached['Tax_Tables'], 1, last, 8)
    cached_values = {f'{col}{row}': value for row, cells in rows.items() for col, value in cells.items()
                     if value not in (None, '')}
    literal_numbers = {}
    for row, cells in enumerate(raw['Tax_Tables'].iter_rows(min_row=1, max_row=last, max_col=8), 1):
        for col, cell in enumerate(cells, 1):
            loc = f'{get_column_letter(col)}{row}'
            if cell.data_type == 'f':
                _number(cached_values.get(loc), f'Tax_Tables!{loc}')
            elif type(cell.value) in (int, float):
                literal_numbers[loc] = _cell(cell, f'Tax_Tables!{loc}')

    for start, length in ((6, 7), (17, 3), (30, 9), (144, 7), (154, 3), (160, 9)):
        prior_floor = 0.0
        for row in range(start, start + length):
            floor = _number(cached_values.get(f'B{row}'), f'Tax_Tables!B{row}')
            _matches(cached_values.get(f'D{row}'), floor - prior_floor, f'Tax_Tables!D{row}')
            prior_floor = floor
    for row in range(89, 95):
        amounts = [_number(cached_values.get(f'{col}{row}'), f'Tax_Tables!{col}{row}') for col in 'CD']
        _matches(cached_values.get(f'E{row}'), sum(amounts) * 12, f'Tax_Tables!E{row}')
    return cached_values, literal_numbers


def is_joint_plan_survivor(step: int, age: int | float, first_death_age: int | float) -> bool:
    """Start survivor household assumptions after the modeled first death."""
    return step > 0 and age > first_death_age


def _validate_irmaa_year(row: int, health: Cells, inputs: Mapping[int, Cell],
                        lookback_projection: Cells | None) -> None:
    """Reconcile each beneficiary and the income and status used by the stored calculation."""
    step = row - _FIRST_ROW
    primary, spouse = irmaa_history.covered_beneficiaries(inputs, step, end_age=int(inputs[53]))
    for column, expected in (('W', primary), ('X', spouse)):
        _matches(health[column], expected, f'Healthcare!{column}{row}')
    if not primary and not spouse:
        if health['Z'] not in (None, ''):
            _invalid(f'Healthcare!Z{row}', 'saved Medicare filing status is present without Medicare coverage')
        _matches(health['Y'], 0, f'Healthcare!Y{row}')
        return
    filing = irmaa_history.projected_return_status(inputs, step)
    if lookback_projection is None:
        magi = inputs[irmaa_history.HISTORY[step - 1].magi]
    else:
        magi = lookback_projection['AK'] + lookback_projection['AG']
    _matches(health['Z'], filing, f'Healthcare!Z{row}')
    _matches(health['Y'], magi, f'Healthcare!Y{row}')


def _projection_phase(step: int, age: int | float, retirement_age: int | float) -> str:
    """Name the workbook phase for the elapsed projection year."""
    if step == 0:
        return 'Start'
    if age < retirement_age:
        return 'Working'
    if age < 60:
        return 'Bridge'
    return 'Pre-Medicare' if age < 65 else 'Medicare'


def _validate_year(row, p, cash, health, roth, checks, inputs, one_offs, real_wage_growth, *,
                   lookback_projection: Cells | None = None) -> None:
    step = row - _FIRST_ROW
    year = int(inputs.get(130, _OPENING_YEAR)) + step
    primary_only = inputs.get(PROFILE_ROW) == 'Single'
    age = inputs[8] + step
    spouse = 0 if primary_only else inputs[9] + step
    index = (1 + inputs[14]) ** step
    working = age < inputs[10]
    survivor = not primary_only and is_joint_plan_survivor(step, age, inputs[54])
    filing = 'Single' if primary_only or survivor else 'MFJ'
    phase = _projection_phase(step, age, inputs[10])
    projection_expected = dict(A=step, B=year, C=age, D=spouse, E=phase, F=filing, G=index, H=(1 + inputs[14]) ** (year - _OPENING_YEAR))
    if PROFILE_ROW in inputs:
        projection_expected[HOUSEHOLD_COLUMN] = 'Single' if primary_only else 'Survivor' if survivor else 'Joint'
    benefit_index = index
    if 'CG' in p:
        # After claiming, deflation holds the nominal benefit at its prior high.
        # With constant CPI the peak is either today's index or the claim-year index.
        first_claim_step = min(step, max(0, int(inputs[45] - inputs[8])))
        benefit_index = max(index, (1 + inputs[14]) ** first_claim_step)
        projection_expected['CG'] = benefit_index
    if step == 0:
        projection_expected.update(BC=inputs[25], BD=inputs[51], BE=inputs[26], BF=inputs[27],
                                   BG=inputs[31], BW=inputs[127], BY=inputs[128])
        split = inputs[90]
        ira = inputs[27] if inputs[28] == 1 else 0
        plan = inputs[27] - ira
        basis = inputs[30] if inputs[28] == 1 else 0
        for col, expected in dict(D=ira * split, E=ira * (1 - split), F=plan * split,
                                  G=plan * (1 - split), H=basis * split, I=basis * (1 - split),
                                  N=inputs[29], O=inputs[92]).items():
            _matches(roth[col], expected, f'Roth_Access!{col}{row}')
    else:
        if irmaa_history.HISTORY[0].status in inputs:
            _validate_irmaa_year(row, health, inputs, lookback_projection)
        wage_index = index if real_wage_growth else 1
        wages = inputs[12] * wage_index * (1 + inputs[13]) ** step if working else 0
        primary = wages if primary_only or survivor or inputs[11] == 1 else wages * inputs[126]
        deferral = min(wages, inputs[32] * index) if working else 0
        owner = int(inputs[121]) if inputs[101] == 1 else 1
        owner_age = age if owner == 1 else spouse
        medicare_age = inputs[104] if owner == 1 else inputs[105]
        hsa_eligible = inputs[101] == 0 or ((owner == 1 or not survivor)
                                            and (medicare_age == 126 or owner_age < medicare_age))
        hsa = min(wages - deferral, inputs[34] * index) if working and hsa_eligible else 0
        social_security = (inputs[55] if survivor else inputs[44]) * benefit_index if age >= inputs[45] else 0
        other = inputs[52] * index if inputs[87] <= age <= inputs[88] else 0
        exempt = inputs[46] * index
        fixed = inputs[38] if year < inputs[39] else 0
        if year == inputs[39]:
            fixed = inputs[38] * inputs[40] / 12
        spending = max(0, inputs[36 if working else 37] - inputs[38]) * index + fixed
        spending *= inputs[56] if survivor else 1
        care = inputs[59] * (1 + inputs.get(132, inputs[14])) ** step if inputs[58] <= age < inputs[58] + inputs[60] else 0
        projection_expected.update(I=wages, J=deferral, K=hsa, L=inputs[33] * index if working else 0,
                                   N=social_security, O=other, AG=exempt, AW=spending,
                                   AX=one_offs.get(year, 0) * index, AY=care, BT=primary, BU=wages - primary)
        _matches(cash['AB'], wages - deferral - hsa + social_security + other * inputs[86]
                 + exempt * inputs[89], f'Cash_Flow!AB{row}')

    for col, expected in projection_expected.items():
        _matches(p[col], expected, f'Projection!{col}{row}')
    for sheet, cells in (('Cash_Flow', cash), ('Healthcare', health), ('Roth_Access', roth), ('Checks', checks)):
        _matches(cells['A'], year, f'{sheet}!A{row}')
        _matches(cells['B'], age, f'{sheet}!B{row}')
    for sheet, cells in (('Healthcare', health), ('Roth_Access', roth)):
        _matches(cells['C'], spouse, f'{sheet}!C{row}')
    if checks['J'] != 'OK':
        _invalid(f'Checks!J{row}', 'annual workbook reconciliation has not passed')
    if health['T'] not in ('Opening balances', 'Legacy budget', 'OK'):
        _invalid(f'Healthcare!T{row}', 'healthcare assumptions need review')


def _model_rows(cached, inputs, one_offs, *, real_wage_growth, benefit_floor,
                non_california: bool = False) -> tuple[YearSnapshot, ...]:
    household_profile = PROFILE_ROW in inputs
    columns_by_sheet = dict(_MODEL_RANGES)
    columns_by_sheet['Projection'] += int(benefit_floor) + int(household_profile)
    ranges = {sheet: _grid(cached[sheet], _FIRST_ROW, _LAST_ROW, columns)
              for sheet, columns in columns_by_sheet.items()}
    active_last = int(inputs[70]) + _FIRST_ROW - 1
    snapshots = []
    for row in range(_FIRST_ROW, _LAST_ROW + 1):
        p, cash, health, roth, checks = (rows[row] for rows in ranges.values())
        if row > active_last:
            for sheet, values in zip(_MODEL_RANGES, (p, cash, health, roth, checks)):
                if any(value not in (None, '') for value in values.values()):
                    _invalid(f'{sheet}!{row}', 'saved results extend beyond the active horizon')
            continue
        if non_california:
            columns = ('BY',) if row == _FIRST_ROW else _CALIFORNIA_ONLY_OUTPUTS
            for column in columns:
                if _number(p[column], f'Projection!{column}{row}') != 0:
                    _invalid(f'Projection!{column}{row}', 'expected zero California amounts outside California')
        for (sheet, text_columns), cells in zip(_MODEL_TEXT.items(), (p, cash, health, roth)):
            for col, value in cells.items():
                location = f'{sheet}!{col}{row}'
                if sheet == 'Healthcare' and col == 'Z' and value in (None, ''):
                    continue
                if value in (None, ''):
                    _invalid(location, 'missing saved calculation; recalculate the workbook')
                if col in text_columns or (sheet == 'Projection' and col == HOUSEHOLD_COLUMN):
                    if not isinstance(value, str):
                        _invalid(location, 'expected saved text')
                else:
                    _number(value, location)
        try:
            _validate_year(row, p, cash, health, roth, checks, inputs, one_offs, real_wage_growth,
                           lookback_projection=snapshots[-2].projection if row >= 8 else None)
        except OverflowError:
            _invalid(f'Projection!{row}', 'assumptions exceed the supported numeric range')
        snapshots.append(YearSnapshot(row, int(p['B']), *(MappingProxyType(x) for x in (p, cash, health, roth))))
    return tuple(snapshots)


def _risk_inputs(raw) -> tuple[dict[int, float], tuple[float, ...], int]:
    current_layout = 'Risk_Settings' in raw.sheetnames
    sequence_sheet = raw['Risk_Settings' if current_layout else 'Sequence_Risk']
    name = sequence_sheet.title
    settings = _grid(sequence_sheet, RISK_CONTROL_ROWS.start, RISK_CONTROL_ROWS.stop - 1, 2)
    sequence = {row: _number(settings[row]['B'], f'{name}!B{row}') for row in RISK_CONTROL_ROWS}
    sequence[5] = _integer(sequence[5], f'{name}!B5', 0, 125)
    for row in range(6, 9):
        if not 0 <= sequence[row] <= 1:
            _invalid(f'{name}!B{row}', 'expected a fraction from zero to one')
    if current_layout:
        returns = _grid(sequence_sheet, RISK_STRESS_ROWS.start, RISK_STRESS_ROWS.stop - 1, 2)
        stress_returns = tuple(_number(returns[row]['B'], f'{name}!B{row}') for row in RISK_STRESS_ROWS)
        stress_range = f'{name}!B14:B26'
        basis_sheet, basis_row = sequence_sheet, RISK_RETURN_BASIS_ROW
    else:
        headings = _grid(sequence_sheet, 13, 13, 19)[13]
        columns = [get_column_letter(i) for i in range(7, 20)]
        stress_returns = tuple(_number(headings[col], f'{name}!{col}13') for col in columns)
        stress_range = f'{name}!G13:S13'
        basis_sheet, basis_row = raw['Monte_Carlo'], 8
    if min(stress_returns) < -1 or sorted(set(stress_returns)) != list(stress_returns):
        _invalid(stress_range, 'expected strictly increasing returns of at least minus 100%')
    basis = _grid(basis_sheet, basis_row, basis_row, 2)[basis_row]['B']
    return sequence, stress_returns, _integer(basis, f'{basis_sheet.title}!B{basis_row}', 1, 2)


def _digest(inputs, one_offs, tax, allocation, sequence, stress_returns, return_basis, *,
            real_wage_growth, benefit_floor, retained_basis, explicit_policy: StatePolicy | None = None,
            state_pilot: bool = False, state_runtime: bool = False, with_state_filing: bool = False,
            california: StatePolicy = CALIFORNIA_POLICY,
            with_state_catalog: bool = False) -> str:
    # Numeric cells are canonicalized across engines that distinguish 1 and 1.0.
    payload = {
        'schema': 'risk-scenario-v1',
        'inputs': {row: float(inputs[row]) for row in (4, *SCENARIO_INPUT_ROWS) if row != 7},
        'one_offs': one_offs,
        'tax': {coordinate: float(value) for coordinate, value in tax.items()},
        'allocation': [allocation.means, allocation.volatilities, allocation.ordinary_yields,
                       allocation.qualified_yields, allocation.correlation, allocation.working,
                       allocation.retirement],
        'sequence': [sequence, stress_returns],
        'return_basis': return_basis,
    }
    if 130 in inputs:
        payload['planning'] = [inputs[row] for row in (130, 131, 132)]
    if not real_wage_growth:
        payload['wage_growth_includes_inflation'] = True
    if benefit_floor:
        payload['social_security_deflation_floor'] = True
    if retained_basis:
        payload['basis_on_retained_investments'] = True
    if explicit_policy is not None:
        payload['schema'] = 'risk-scenario-v3' if state_pilot else 'risk-scenario-v2'
        payload['state_policy'] = {
            'schema': MULTI_STATE_WORKBOOK_SCHEMA if state_pilot else WORKBOOK_STATE_POLICY_SCHEMA,
            'jurisdiction': explicit_policy.jurisdiction,
            'version': explicit_policy.version,
        }
        if state_runtime:
            payload['schema'] = 'risk-scenario-v4'
            payload['state_policy']['schema'] = MULTI_STATE_WORKBOOK_SCHEMA
            payload['state_policy']['registry'] = [california.version, FLORIDA_POLICY.version]
    if with_state_filing:
        payload['schema'] = 'risk-scenario-v5-preview' if state_pilot else 'risk-scenario-v5'
        payload['filing_schema'] = state_filing.FILING_SCHEMA
    if with_state_catalog:
        payload['schema'] = 'risk-scenario-v6' if state_runtime else 'risk-scenario-state-catalog-preview-v1'
        payload['state_policy']['schema'] = state_catalog.WORKBOOK_SCHEMA
        payload['state_policy']['registry'] = state_catalog.CATALOG
    if PROFILE_ROW in inputs:
        key = 'household_profile' if with_state_filing else 'household_profile_diagnostic'
        payload[key] = inputs[PROFILE_ROW]
    if irmaa_history.HISTORY[0].status in inputs:
        key = 'irmaa_return_history' if with_state_filing else 'irmaa_return_history_diagnostic'
        payload[key] = {row: inputs[row] for row in irmaa_history.HISTORY_ENTRY_ROWS}
    canonical = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def load_scenario(path: str | Path, *, allow_household_diagnostic: bool = False,
                  allow_state_pilot: bool = False, allow_state_filing_preview: bool = False) -> Scenario:
    """Validate a saved scenario, including runnable v4, for independent analysis."""
    return _load_scenario(path, allow_household_diagnostic=allow_household_diagnostic,
                          allow_state_pilot=allow_state_pilot, allow_state_filing_preview=allow_state_filing_preview)


def load_state_runtime_scenario(path: str | Path) -> Scenario:
    """Read recalculated native run inputs from an admitted workbook file."""
    return _load_scenario(path, native_state_runtime=True)


def _has_state_runtime_schema(raw: Workbook) -> bool:
    """Route native layouts to strict validation unless their market gate is disabled."""
    if ('Risk_Data' not in raw.sheetnames or raw['Risk_Data']['Z2'].value not in (
            MULTI_STATE_NATIVE_SCHEMA, state_filing.NATIVE_SCHEMA, state_catalog.NATIVE_SCHEMA)):
        return False
    return ('Market_Paths' not in raw.sheetnames or raw['Market_Paths']['AL3'].value not in (
        MULTI_STATE_PREVIEW_MARKET_DISABLED, state_filing.PREVIEW_MARKET_DISABLED, state_catalog.PREVIEW_MARKET_DISABLED))


def _load_scenario(path: str | Path, *, allow_household_diagnostic: bool = False,
                   allow_state_pilot: bool = False, native_state_runtime: bool = False,
                   allow_state_filing_preview: bool = False) -> Scenario:
    """Open the formula and cached views of the same immutable file bytes."""
    try:
        workbook = Path(path).read_bytes()
        with BytesIO(workbook) as source:
            raw = load_workbook(source, read_only=True, keep_links=False)
            try:
                with BytesIO(workbook) as calculated_source:
                    cached = load_workbook(calculated_source, read_only=True, data_only=True, keep_links=False)
                    try:
                        return _read(raw, cached, hashlib.sha256(workbook).hexdigest(),
                                     allow_household_diagnostic=allow_household_diagnostic,
                                     allow_state_pilot=allow_state_pilot, native_state_runtime=native_state_runtime,
                                     allow_state_filing_preview=allow_state_filing_preview)
                    finally:
                        cached.close()
            finally:
                raw.close()
    except ScenarioError:
        raise
    except (BadZipFile, InvalidFileException, OSError, KeyError, ParseError, ValueError, OverflowError):
        raise ScenarioError('Could not read the required Phase 2 workbook sheets.') from None


def read_filing_candidate_scenario(raw: Workbook, cached: Workbook, workbook_sha256: str, *,
                                   max_stress_age: int) -> Scenario:
    """Reconcile the guarded base inputs and independently validate the complete stress horizon."""
    return _read(raw, cached, workbook_sha256, allow_household_diagnostic=True, max_stress_age=max_stress_age)


def read_state_runtime_scenario(raw: Workbook, cached: Workbook, workbook_sha256: str) -> Scenario:
    """Read a recalculated v4 runtime from same-file formula and cached workbook views."""
    return _read(raw, cached, workbook_sha256, native_state_runtime=True)


def _read(raw, cached, workbook_sha256: str, *, allow_household_diagnostic: bool = False,
          max_stress_age: int | None = None, allow_state_pilot: bool = False,
          native_state_runtime: bool = False, allow_state_filing_preview: bool = False) -> Scenario:
    if ('Risk_Data' in raw.sheetnames
            and raw['Risk_Data']['Z2'].value == state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA
            and raw['Risk_Data']['Z12'].value in (RETIREMENT_INSTALL_MARKER, RETIREMENT_RECOVERY_MARKER)):
        _invalid('Risk_Data!Z2', 'use Run market risk on Summary in desktop Excel for this workbook')
    if input_order.SHEET in raw.sheetnames:
        raw = _ordered_workbook(raw)
        if raw.version == input_order.VERSION and (not allow_state_filing_preview or native_state_runtime):
            _invalid(input_order.SHEET, 'the ordered Inputs preview cannot produce a market run')
        if raw.version == input_order.NATIVE_VERSION and (allow_state_filing_preview or not _has_state_runtime_schema(raw)):
            _invalid(input_order.SHEET, 'use the native market route for this ordered workbook')
    if (('Tax_Tables' in raw.sheetnames
         and raw['Tax_Tables'][WORKBOOK_STATE_POLICY_SCHEMA_CELL].value in KANSAS_PREVIEW_SCHEMAS)
            or ('Risk_Data' in raw.sheetnames and raw['Risk_Data']['Z2'].value in KANSAS_PREVIEW_SCHEMAS)):
        _invalid('Risk_Data!Z2', 'the Kansas annual preview cannot produce a market run')
    if (('Tax_Tables' in raw.sheetnames
         and raw['Tax_Tables'][WORKBOOK_STATE_POLICY_SCHEMA_CELL].value in KANSAS_MARKET_WORKBOOK_SCHEMAS)
            or ('Risk_Data' in raw.sheetnames and raw['Risk_Data']['Z2'].value in KANSAS_MARKET_NATIVE_SCHEMAS)):
        _invalid('Risk_Data!Z2', 'use the Kansas desktop qualification route for this candidate')
    # Stable model headers guard fixed-coordinate reads against moved or replaced sheets.
    for sheet, cell, expected in (
        ('Roth_Access', 'AP4', 'Roth net transfer'),
        ('Healthcare', 'AF4', 'Healthcare paid from cash'), ('Cash_Flow', 'AC4', 'ACA premium credit'),
        ('Cash_Flow', 'AR4', 'Opening unpaid spending'),
        ('Checks', 'M4', 'Taxable basis reconciliation'), ('Inputs', 'A129', 'Tax inputs'),
        ('Tax_Tables', 'A230', 'PUBLISHED TAX-YEAR AMOUNTS'),
    ):
        if raw[sheet][cell].value != expected:
            _invalid(f'{sheet}!{cell}', 'workbook layout is incompatible with this risk engine')
    basis_header = raw['Projection']['CF4'].value
    if basis_header not in ('Taxable basis added', 'Basis added to retained investments'):
        _invalid('Projection!CF4', 'unknown taxable basis treatment')
    retained_basis = basis_header == 'Basis added to retained investments'
    with_state_catalog = workbook_has_state_catalog(raw)
    catalog_runtime = ('Risk_Data' in raw.sheetnames
                       and raw['Risk_Data']['Z2'].value == state_catalog.NATIVE_SCHEMA)
    if with_state_catalog and not catalog_runtime and (not allow_state_filing_preview or native_state_runtime):
        _invalid('Risk_Data!Z2', 'the state catalog preview cannot produce a market run')
    if catalog_runtime and allow_state_filing_preview:
        _invalid('Risk_Data!Z2', 'use the native state catalog reader for market results')
    with_state_filing = with_state_catalog or workbook_has_state_filing(raw)
    if with_state_filing and (allow_state_pilot or allow_household_diagnostic):
        _invalid('Risk_Data!Z2', 'use the combined workbook reader for the state and filing profile')
    if allow_state_filing_preview and not with_state_filing:
        _invalid('Risk_Data!Z2', 'expected a combined workbook preview')
    state_runtime = native_state_runtime or (
        not (allow_state_pilot or allow_household_diagnostic or allow_state_filing_preview)
        and _has_state_runtime_schema(raw))
    state_pilot = not state_runtime and (with_state_filing or workbook_has_multi_state_policy(raw))
    multi_state = state_pilot or state_runtime
    explicit_policy = None
    if state_runtime:
        explicit_policy = _state_runtime_policy(raw, cached, native_market=native_state_runtime,
                                                with_state_filing=with_state_filing, with_state_catalog=catalog_runtime)
        if catalog_runtime:
            # Layout checks admit every table state; the annual model prices only its own states.
            require_engine_state(explicit_policy, f'Inputs!B{WORKBOOK_JURISDICTION_ROW}')
    elif state_pilot:
        selected = _integer(_cell(raw['Inputs']['B4'], 'Inputs!B4'), 'Inputs!B4', 1, 3)
        if with_state_filing:
            if not allow_state_filing_preview:
                _invalid('Risk_Data!Z2', 'the combined preview cannot produce a market run')
            explicit_policy = _state_pilot_policy(raw, cached, selected=selected, with_state_filing=True,
                                                  with_state_catalog=with_state_catalog)
            if with_state_catalog:
                require_engine_state(explicit_policy, f'Inputs!B{WORKBOOK_JURISDICTION_ROW}')
        else:
            explicit_policy = _workbook_state_policy(raw, cached, selected=selected, allow_state_pilot=allow_state_pilot)
    non_california = explicit_policy is not None and explicit_policy not in CALIFORNIA_POLICIES.values()
    selected, inputs, one_offs = _inputs(
        raw, cached, allow_household_diagnostic=allow_household_diagnostic and not multi_state,
        california_loss_applies=not non_california, with_state_filing=with_state_filing,
    )
    if not multi_state:
        explicit_policy = _workbook_state_policy(raw, cached, selected=selected)
    if max_stress_age is not None:
        if explicit_policy not in CALIFORNIA_POLICIES.values() or any(
            raw['Tax_Tables'][address].value != label for address, label in WORKBOOK_STATE_POLICY_TABLE_LABELS
        ):
            _invalid('Tax_Tables', 'the filing candidate needs the complete explicit California policy')
        if inputs.get(PROFILE_ROW) != 'Single' or irmaa_history.HISTORY[0].status not in inputs:
            _invalid('Inputs', 'the filing candidate needs Single and the dated Medicare return layout')
        selected_col = get_column_letter(selected + 3)
        horizon = max(max_stress_age, int(inputs[53]))
        if horizon >= max(inputs[10], inputs[8] + 1):
            location = f'Inputs!{selected_col}37'
            value = _number(_cell(raw['Inputs'][f'{selected_col}37'], location), location)
            if value < 0:
                _invalid(location, 'enter retirement spending for the longer market tests')
        # The input status on the sheet may cover a shorter selected plan.
        # Apply the same raw return rules to the largest independent stress horizon.
        _read_irmaa_history(raw['Inputs'], cached['Inputs'], dict(inputs), selected_col, end_age=horizon)
    if with_state_filing and native_state_runtime:
        selected_col = get_column_letter(selected + 3)
        horizon = max(int(inputs[53]), state_filing.MAX_STRESS_END_AGE)
        _read_irmaa_history(raw['Inputs'], cached['Inputs'], dict(inputs), selected_col, end_age=horizon)
    wage_label = raw['Inputs']['A13'].value
    if wage_label not in ('Real wage growth', 'Annual wage growth'):
        _invalid('Inputs!A13', 'unknown wage growth convention')
    real_wage_growth = wage_label == 'Real wage growth'
    allocation = _allocation(raw, inputs)
    sequence, stress_returns, return_basis = _risk_inputs(raw)
    tax, tax_source = _tax_tables(raw, cached)
    if not real_wage_growth and not 0 <= _number(tax_source.get('B251'), 'Tax_Tables!B251') <= 1:
        _invalid('Tax_Tables!B251', 'expected a fraction from zero to one')
    benefit_header = raw['Projection']['CG4'].value
    if benefit_header not in (None, 'Social Security price index'):
        _invalid('Projection!CG4', 'unknown Social Security benefit index')
    if PROFILE_ROW in inputs and benefit_header is None:
        _invalid('Projection!CG4', 'missing Social Security benefit index for the diagnostic household profile')
    benefit_floor = benefit_header is not None
    opening, *years = _model_rows(cached, inputs, one_offs, real_wage_growth=real_wage_growth,
                                 benefit_floor=benefit_floor, non_california=non_california)
    return Scenario(selected, MappingProxyType(inputs), MappingProxyType(tax), allocation,
                    MappingProxyType(sequence), stress_returns, return_basis,
                    opening.projection, opening.cash, opening.health, opening.roth, tuple(years),
                    _digest(inputs, one_offs, tax_source, allocation, sequence, stress_returns, return_basis,
                            real_wage_growth=real_wage_growth, benefit_floor=benefit_floor, retained_basis=retained_basis,
                            explicit_policy=explicit_policy, state_pilot=state_pilot, state_runtime=state_runtime,
                            with_state_filing=with_state_filing, with_state_catalog=with_state_catalog,
                            california=(_saved_california(raw['Tax_Tables']) if 'Tax_Tables' in raw.sheetnames
                                        else CALIFORNIA_POLICY)),
                    workbook_sha256, retained_basis, state_policy=workbook_policy(explicit_policy),
                    state_pilot=state_pilot, state_filing=with_state_filing)
