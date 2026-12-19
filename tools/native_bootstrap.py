"""Populate a freshly built template from the independent annual model.

Desktop Excel refreshes the same output areas with its VBA runner. The release
bootstrap prepares its initial example. The opt-in filing comparator emits
independent expected values while the candidate remains guarded.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
import os
from pathlib import Path
from struct import pack
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import get_column_letter
from openpyxl.utils.datetime import to_excel

import native_capture as trial
import native_funding_paths as funding_paths
import state_catalog
import state_filing
from filing_profile import MARKET_DISABLED_REASON
from native_results import ENGINE, SCHEMA
from prepare_native_cache import prepare_cache_copy
from risk_engine.annual import SHORTFALL, AnnualModel, PathResult, reconcile, reconciled_line
from risk_engine.facts import assumptions
from risk_engine.market import FIXED_STRESSES, PathSpec, path_model, path_specs
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.paths import Guardrail, ReturnPath
from risk_engine.plan_inputs import PlanInputs
from risk_engine.report import _first_shortfall, _outcome, _representative_trials
from risk_engine.scenario import (
    Scenario, load_scenario, load_state_runtime_scenario, read_filing_candidate_scenario, validate_native_state_policy_format,
    validate_state_catalog_layout, validate_state_filing_layout, validate_state_runtime_layout,
)
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, MULTI_STATE_NATIVE_CONTEXT, MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_WORKBOOK_SCHEMA,
    WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_NATIVE_SCHEMA, WORKBOOK_STATE_POLICY_NATIVE_SUFFIX,
)
from state_policy_runner import verify_pairing
from workbook_recalc import clear_formula_results, recalculate
from xlsx_values import write_values


@dataclass(frozen=True)
class RunSettings:
    count: int
    seed: int
    volatility: float
    vary_inflation: bool
    inflation_sd: float
    persistence: float
    lower: float
    upper: float


FILING_QUALIFICATION_PAIRS = (100, trial.CAPACITY)
# The longest existing longevity stresses (2204 and 2205) run to this age.
MAX_STRESS_END_AGE = 105


@dataclass(frozen=True)
class FilingCandidate:
    """A guarded v3 archive with verified inputs and saved annual results."""

    scenario: Scenario
    settings: RunSettings
    context_sha256: str
    filing_identity: tuple[str | int | None, ...]


def _entered_number(value: object) -> float:
    """Return an entered number; a cell that holds none is refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('The plan needs a number in an entered cell that holds none.')
    return value


def _filing_run_settings(raw: Workbook, cached: Workbook, inflation: float) -> RunSettings:
    """Read the literal run controls for diagnostic and release-size qualification."""
    def settings(book: Workbook) -> tuple:
        """Read the consecutive run controls in their workbook order."""
        return tuple(row[0] for row in book['Risk_Settings'].iter_rows(
            min_col=2, max_col=2, min_row=29, max_row=36, values_only=True))

    values, saved = settings(raw), settings(cached)
    if (len(values) != 8 or len(saved) != 8
            or any(type(v) not in (int, float) or not isfinite(v) for v in (*values, *saved))
            or values != saved):
        raise ValueError('Risk_Settings!B29:B36 need matching literal and saved run controls.')
    count, seed, volatility, vary, deviation, persistence, lower, upper = values
    if count not in FILING_QUALIFICATION_PAIRS:
        raise ValueError('Set Risk_Settings!B29 to 100 or 1,000 paired paths for filing qualification.')
    if not 0 <= seed <= 2**32 - 1 or int(seed) != seed:
        raise ValueError('Enter a whole 32-bit random seed.')
    if volatility < 0 or vary not in (0, 1):
        raise ValueError('Check market variation and the inflation mode.')
    if vary and not (deviation >= 0 and 0 <= persistence < 1 and -1 < lower <= inflation <= upper):
        raise ValueError('Check the variable inflation settings.')
    return RunSettings(int(count), int(seed), volatility, bool(vary), deviation, persistence, lower, upper)


def _require_empty_filing_results(raw: Workbook, cached: Workbook) -> None:
    """Reject earlier captures and require the verify-only workbook gates."""
    for book in (raw, cached):
        results = book['Risk_Data']
        if any(results[f'Z{row}'].value not in (None, '') for row in range(6, 12)):
            raise ValueError('Use a fresh filing candidate with empty market result areas.')
    for name, first, last, width in (
        (trial.SHEET, trial.FIRST, trial.LAST, trial.SIGNATURE_COLUMN),
        (funding_paths.DATA_SHEET, funding_paths.FIRST_ROW, funding_paths.LAST_ROW, funding_paths.SIGNATURE_COLUMN),
    ):
        if any(value not in (None, '') for row in raw[name].iter_rows(
            min_row=first, max_row=last, max_col=width, values_only=True,
        ) for value in row):
            raise ValueError('Use a fresh filing candidate with empty market result areas.')
    market = raw['Market_Paths']
    if (market['AL3'].value != MARKET_DISABLED_REASON or cached['Market_Paths']['AL3'].value != MARKET_DISABLED_REASON
            or raw[trial.SHEET]['C7'].value != '=0' or cached[trial.SHEET]['C7'].value != 0
            or cached[funding_paths.DATA_SHEET]['C7'].value != 0 or cached['Risk_Data']['Z1'].value != 'invalid'):
        raise ValueError('The filing candidate must keep the market capture and publication guards active.')


def read_filing_candidate(path: Path) -> FilingCandidate:
    """Admit an exact, freshly calculated Single v3 workbook snapshot for comparison."""
    try:
        from filing_risk_identity import (
            FILING_NATIVE_SCHEMA, FILING_ROWS, WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL_CELL,
            read_selected_filing_identity, validate_native_filing_context,
        )
    except ModuleNotFoundError as error:
        if error.name != 'filing_risk_identity':
            raise
        raise ValueError('Install the v3 filing workbook identity before running its comparator.') from None
    data = path.read_bytes()
    with (BytesIO(data) as raw_file, BytesIO(data) as cached_file,
          closing(load_workbook(raw_file, read_only=True, keep_links=False)) as raw,
          closing(load_workbook(cached_file, read_only=True, data_only=True, keep_links=False)) as cached):
        required = {'Inputs', 'Tax_Tables', 'Risk_Settings', 'Market_Paths', 'Risk_Data',
                    trial.SHEET, funding_paths.DATA_SHEET}
        if not required.issubset(raw.sheetnames):
            raise ValueError('Use an authored and calculated v3 filing candidate.')
        if any(book['Risk_Data']['Z2'].value != FILING_NATIVE_SCHEMA or book['Risk_Data']['Z4'].value != ENGINE
               for book in (raw, cached)):
            raise ValueError('Use an authored and calculated v3 filing candidate.')
        _require_empty_filing_results(raw, cached)
        addresses = ('B4', *(f'{column}{row}' for row in FILING_ROWS for column in 'BDEF'))
        raw_inputs, cached_inputs = raw['Inputs'], cached['Inputs']
        identity = read_selected_filing_identity(
            {address: raw_inputs[address].value for address in addresses},
            {address: cached_inputs[address].value for address in addresses if address.startswith('B')},
        )
        if identity.profile != 'Single':
            raise ValueError('Select Single in the active profile for this qualification.')
        marker_addresses = (WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_CELL)
        markers = {address: raw['Tax_Tables'][address].value for address in marker_addresses}
        if any(cached['Tax_Tables'][address].value != markers[address] for address in marker_addresses):
            raise ValueError('The saved filing schema markers do not match the workbook.')
        market = cached['Market_Paths']
        record = market['BB3'].value
        if raw['Market_Paths']['BB3'].data_type != 'f':
            raise ValueError('Market_Paths!BB3 needs its calculated assumption record.')
        validate_native_filing_context(FILING_NATIVE_SCHEMA, record, raw_tables=markers, filing_identity=identity)
        scenario = read_filing_candidate_scenario(raw, cached, sha256(data).hexdigest(), max_stress_age=MAX_STRESS_END_AGE)
        for address in ('AL4', 'AL5'):
            if raw['Market_Paths'][address].data_type != 'f' or market[address].value != 'OK':
                raise ValueError(f'Market_Paths!{address}: review the annual trial inputs.')
        settings = _filing_run_settings(raw, cached, _entered_number(scenario.inputs[14]))
        return FilingCandidate(scenario, settings, sha256(record.encode('utf-8')).hexdigest(), identity.values)


def _read_plan(calculated: Path, *, multi_state_candidate: bool = False,
               state_filing_candidate: bool = False,
               state_catalog_candidate: bool = False) -> tuple[RunSettings, str, int, int, datetime]:
    """Read fresh trial controls and verify the state context before pricing."""
    book = load_workbook(calculated, read_only=True, data_only=True, keep_links=False)
    try:
        schema = book['Risk_Data']['Z2'].value
        supported = (MULTI_STATE_NATIVE_SCHEMA,) if multi_state_candidate else (SCHEMA, WORKBOOK_STATE_POLICY_NATIVE_SCHEMA)
        if state_filing_candidate:
            supported = (state_filing.NATIVE_SCHEMA,)
        if state_catalog_candidate:
            supported = (state_catalog.NATIVE_SCHEMA,)
        if schema not in supported or book['Risk_Data']['Z4'].value != ENGINE:
            raise ValueError('Build the native template before preparing its market results.')
        market_check = book['Market_Paths']['AL3'].value
        if market_check != 'OK':
            raise ValueError(market_check or 'Review the market assumptions before building the template.')
        if book['Risk_Data']['Z1'].value != 'missing':
            raise ValueError('Build from a fresh template with empty market result areas.')
        raw = load_workbook(calculated, read_only=True, keep_links=False)
        try:
            if multi_state_candidate or state_filing_candidate or state_catalog_candidate:
                validate = validate_state_runtime_layout
                prefix = MULTI_STATE_NATIVE_CONTEXT
                if state_filing_candidate:
                    validate, prefix = validate_state_filing_layout, state_filing.NATIVE_CONTEXT
                if state_catalog_candidate:
                    validate, prefix = validate_state_catalog_layout, state_catalog.NATIVE_CONTEXT
                policy = validate(raw)
                # The v6 suffix includes typed filing history. The validated
                # scenario reader checks the complete suffix before pricing.
                suffix = '' if state_catalog_candidate else (
                    f't{policy.jurisdiction}|t{MULTI_STATE_WORKBOOK_SCHEMA}|'
                    f't{CALIFORNIA_POLICY.version}|t{FLORIDA_POLICY.version}|')
                if book['Inputs']['B136'].value != policy.jurisdiction:
                    raise ValueError('Inputs!B136: recalculate the selected state before the market run.')
                suffix_error = 'The market assumption record does not contain the active state policy.'
            else:
                explicit = validate_native_state_policy_format(raw, legacy_schema=SCHEMA)
                if explicit != (schema == WORKBOOK_STATE_POLICY_NATIVE_SCHEMA):
                    raise ValueError('The native schema cache does not match the workbook.')
                prefix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT if explicit else trial.CONTEXT_PREFIX
                suffix = WORKBOOK_STATE_POLICY_NATIVE_SUFFIX if explicit else ''
                suffix_error = 'The market assumption record does not contain the California policy.'
        finally:
            raw.close()
        context = book['Market_Paths']['BB3'].value
        if not isinstance(context, str) or not context.startswith(prefix):
            raise ValueError('The calculated market assumption record is missing.')
        if suffix and not context.endswith(suffix):
            raise ValueError(suffix_error)
        values = [row[0] for row in book['Risk_Settings'].iter_rows(
            min_col=2, max_col=2, min_row=29, max_row=36, values_only=True)]
        count, seed, volatility, vary, deviation, persistence, lower, upper = values
        if not 1 <= count <= trial.CAPACITY or int(count) != count:
            raise ValueError('Enter a whole number of paired paths between 1 and 1,000.')
        if not 0 <= seed <= 2**32 - 1 or int(seed) != seed:
            raise ValueError('Enter a whole 32-bit random seed.')
        settings = RunSettings(int(count), int(seed), volatility, bool(vary), deviation, persistence, lower, upper)
        return (settings, context, int(book['Inputs']['B4'].value),
                int(book['Inputs']['B53'].value), book.epoch)
    finally:
        book.close()


def _stored_row(cells, row, values):
    for column, value in enumerate(values, 1):
        if value is None:
            continue
        if isinstance(value, (int, float)) and not isfinite(value):
            raise ValueError('A captured financial result is not finite.')
        cells[f'{get_column_letter(column)}{row}'] = value


def _trial_row(code, annual, path, context, timestamp):
    years, last = path.years, path.years[-1]
    gap = _first_shortfall(path, annual.periods)
    end_cash = last.audit['Cash_Flow']
    end_index = annual.periods[-1].cpi
    gap_fields = (None,) * 17
    if gap:
        period = annual.periods[gap['age'] - annual.opening_age - 1]
        gap_fields = (gap['year'], period.cpi, *(gap[key] for key in (
            'total_real', 'unpaid_spending_real', 'unpaid_tax_real', 'required_spending_real', 'tax_due_real',
            'income_available_real', 'income_used_real', 'hsa_used_real', 'hsa_eligible_expense_real',
            'brokerage_available_real', 'brokerage_draw_real', 'traditional_available_real', 'traditional_draw_real',
            'roth_available_real', 'roth_draw_real')))
    positions = [code, context, 1, int(gap is None), path.first_failure_age, path.max_cash_shortfall,
                 path.ending_balance_real, last.nominal_balance, sum(y.real_cut > 0 for y in years),
                 sum(y.real_cut for y in years), *gap_fields, int(timestamp), end_cash['O'] / end_index,
                 end_cash['Q'] / end_index, end_index, gap['total_real'] * gap_fields[1] if gap else None,
                 last.age]
    if len(positions) != trial.ANNUAL_FIRST - 1:
        raise ValueError('Risk trial fields do not match the workbook layout.')
    for column in ('real_balance', 'nominal_balance'):
        positions.extend([path.opening_balance, *(getattr(y, column) for y in years)])
        positions.extend([None] * (trial.ANNUAL_CAPACITY - 1 - len(years)))
    return (*positions, context)


def _funding_year(p: Mapping[str, Any], cash: Mapping[str, Any], health: Mapping[str, Any], cut: float) -> tuple[Any, ...]:
    """Return one year's 38 funding ledger values from its audited amounts by column letter."""
    return (p['B'], p['C'], p['G'], cash['C'], min(cash['C'], cash['N'] + cash['P']),
            p['AW'], p['AX'], p['BA'], cash['D'], cash['F'] + cash['M'], health['Q'], cash['E'],
            cash['N'], cash['P'], cash['H'], cash['I'], cash['J'], p['V'], p['W'], p['Y'],
            p['AA'], p['M'], p['BB'], p['BC'], p['BE'], p['BF'], p['BG'], p['BH'],
            cash['O'], cash['Q'], cash['AU'], cash['AS'], cash['AV'], cut, p['N'], p['I'],
            cash['U'], cash['M'])


class _Unset(dict[str, float]):
    """Hold the amounts of a ledger row that has no flow: every amount not set is zero."""

    def __missing__(self, column: str) -> float:
        """Return zero for an amount the row does not set."""
        return 0


def _opening_year(annual: AnnualModel) -> tuple[object, ...]:
    """Return the opening row of a funding ledger: the year, the age, the balances and no flow.

    The workbook's opening row holds the same: its year, age, a price index of one, the four
    account balances and their total, and zero in every other amount.
    """
    opening = annual.opening_facts
    roth = sum(opening.roth)
    balances = {'BC': opening.taxable, 'BE': opening.traditional, 'BF': roth, 'BG': opening.hsa,
                'BH': opening.taxable + opening.traditional + roth + opening.hsa}
    return _funding_year(_Unset({'B': opening.year, 'C': annual.opening_age, 'G': 1, **balances}), _Unset(), _Unset(), 0)


def _funding_row(code: int, annual: AnnualModel, path: PathResult, context: str) -> tuple[object, ...]:
    """Lay out one funding ledger row: the path's opening year, then each year's audited amounts.

    The amounts are the engine's own results for the path, kept under the workbook's column
    letters; no saved cell is read. A year whose funding does not reconcile stops the run.
    """
    fields = [code, context, 1, *_opening_year(annual)]
    for year, period in zip(path.years, annual.periods, strict=True):
        cut = year.real_cut * period.cpi
        projection = {**year.audit['Projection'], 'B': year.year, 'C': year.age, 'G': period.cpi,
                      'AW': period.core_spending - cut, 'AX': period.one_off,
                      'N': period.social_security, 'I': period.wages}
        cash = year.audit['Cash_Flow']
        residual = cash['Y'] - cash['N'] - cash['P'] - cash['R'] - cash['T']
        if abs(residual) > SHORTFALL or abs(cash['AW']) > SHORTFALL:
            raise ValueError(f'Funding path {code} has an unreconciled year.')
        fields.extend(_funding_year(projection, {**cash, 'U': residual}, year.audit['Healthcare'], cut))
    years = len(path.years) + 1
    if len(fields) != 3 + funding_paths.FIELD_COUNT * years:
        raise ValueError('Funding path fields do not match the workbook layout.')
    fields.extend([None] * (funding_paths.FIELD_COUNT * (trial.ANNUAL_CAPACITY - years)))
    return (*fields, context)


class MarketTapeReceipt:
    """Fingerprint the typed account returns and CPI factors priced in each outcome."""

    def __init__(self) -> None:
        """Keep both leg digests by their saved capture position."""
        self._legs: dict[int, tuple[bytes, bytes]] = {}

    def record(
        self, index: int, code: int, price_tape: Sequence[tuple[int, float]], market: ReturnPath,
    ) -> None:
        """Include the stored position, trial code, calendar year and horizon."""
        if index in self._legs:
            raise ValueError('A market tape already exists for this capture position.')
        header = pack('!III', index, code, len(price_tape))
        account_returns = sha256(header)
        inflation = sha256(header)
        for (year, cpi), rates in zip(price_tape, market, strict=True):
            if len(rates) != 4 or not all(isfinite(rate) for rate in rates):
                raise ValueError('The market tape needs four finite account returns per year.')
            if not isfinite(cpi) or cpi <= 0:
                raise ValueError('The market tape needs a positive finite CPI factor per year.')
            # Both IEEE representations of zero price a zero return.
            account_returns.update(pack('!I4d', year, *(rate or 0.0 for rate in rates)))
            inflation.update(pack('!Id', year, cpi))
        self._legs[index] = (account_returns.digest(), inflation.digest())

    def fingerprints(self, outcomes: int) -> dict[str, str]:
        """Hash every leg in its saved order, independently of calculation order."""
        positions = range(outcomes)
        if outcomes < 1 or self._legs.keys() != set(positions):
            raise ValueError('Market tapes must cover every saved outcome exactly once.')
        account_returns = sha256(b'account-returns-v1\0')
        inflation = sha256(b'cumulative-cpi-v1\0')
        for position in positions:
            return_leg, inflation_leg = self._legs[position]
            account_returns.update(return_leg)
            inflation.update(inflation_leg)
        return {
            'return_tape_sha256': account_returns.hexdigest(),
            'inflation_tape_sha256': inflation.hexdigest(),
        }


def _run_inputs(calendar: NativeAnnualModel, settings: RunSettings) -> PlanInputs:
    """Return the plan's entered inputs with the settings of this market run."""
    inputs = calendar.plan_inputs
    return replace(inputs, risk=replace(
        inputs.risk, pairs=settings.count, seed=settings.seed, volatility=settings.volatility,
        vary_inflation=settings.vary_inflation, inflation_sd=settings.inflation_sd, persistence=settings.persistence,
        inflation_lower=settings.lower, inflation_upper=settings.upper))


def planned_openings(inputs: PlanInputs, calendar: AnnualModel) -> tuple[float, ...]:
    """Return the opening balance of each year of the plan priced at its entered rate, the guardrail's base.

    The base plan is priced like every other path, from the plan's facts at the entered rate,
    which are the plan's own facts: the balances are those of the plan on its base returns.
    """
    entered = PathSpec(0, calendar.baseline_returns, (float(_entered_number(inputs.values[14])),) * len(calendar.ages),
                       calendar.ages[-1], 0.0, False)
    baseline = path_model(inputs, entered)
    return tuple(baseline.planned_openings(baseline.run(baseline.baseline_returns)))


def build_captures(
    calendar: NativeAnnualModel, settings: RunSettings, end_age: int, context: str, timestamp: float,
    progress: Callable[[str], None] | None = print, *, tape: MarketTapeReceipt | None = None,
) -> dict[str, dict[str, object]]:
    """Capture each paired path, required stress and ranked funding ledger.

    ``calendar`` is the plan on its entered prices to ``end_age``. Each path is one of
    ``market.path_specs``. ``market.path_model`` prices it from the plan's facts at the path's
    own prices, to the path's own last age. The stresses to ages 100 and 105 take their later
    years from facts computed from the entered inputs, so no second recalculation is needed.
    The tape holds each priced year and the price factor its ledger ran on: one source, the
    facts' ``compound`` rule, for the tape and the ledger.
    """
    if end_age != calendar.ages[-1]:
        raise ValueError('The market run must end at the plan\'s own last age.')
    inputs = _run_inputs(calendar, settings)
    n = settings.count
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=n))
    flexible = {'guardrail': Guardrail(*inputs.risk.guardrail), 'planned_openings': planned_openings(inputs, calendar)}

    primary: dict[str, object] = {}
    secondary: dict[str, object] = {}
    outcomes = []

    def capture(index: int, spec: PathSpec, annual: AnnualModel) -> PathResult:
        """Run one path on its priced model and store its row and tape."""
        path = annual.run(spec.returns, audit=True, **(flexible if spec.flexible else {}))
        if tape is not None:
            tape.record(index, spec.code, tuple((period.sheet.year, period.cpi) for period in annual.periods), spec.returns)
        _stored_row(primary, trial.FIRST + index, _trial_row(spec.code, annual, path, context, timestamp))
        return path

    for index in range(n):
        spec = specs[index]
        # A fixed path and its flexible pair share prices, so one model serves both.
        annual = path_model(inputs, spec)
        outcomes.append(_outcome(capture(index, spec, annual), spec.code))
        capture(n + index, specs[n + index], annual)
        if progress and (spec.code % 100 == 0 or spec.code == n):
            progress(f'Calculated {spec.code:,} of {n:,} paired paths.')
    for index in range(2 * n, len(specs)):
        capture(index, specs[index], path_model(inputs, specs[index]))
    for offset, (_, _, code) in enumerate(_representative_trials(outcomes)):
        spec = specs[code - 1]
        annual = path_model(inputs, spec)
        path = annual.run(spec.returns, audit=True)
        _stored_row(secondary, funding_paths.FIRST_ROW + offset, _funding_row(code, annual, path, context))
    return {trial.SHEET: primary, funding_paths.DATA_SHEET: secondary, 'Risk_Data': {
        'Z6': 'complete', 'Z7': timestamp, 'Z8': context,
        'Z9': f'Updated {n:,} paired {"path" if n == 1 else "paths"} and 33 stress cases.', 'Z10': n, 'Z11': settings.seed}}


def _calculate(source, work, name, executable, timeout):
    clean, calculated = work / f'{name}-clean', work / f'{name}-calculated'
    clean.mkdir()
    calculated.mkdir()
    temporary = clean / 'model.xlsx'
    clear_formula_results(source, temporary)
    return recalculate(temporary, calculated, work / f'{name}-profile', executable, timeout)


def verify_calculated(path, settings, context):
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        results = book['Risk_Data']
        expected = {'Z1': 'current', 'Z5': 'current', 'Z6': 'complete', 'Z8': context,
                    'Z10': settings.count, 'Z11': settings.seed, 'AB3': 2 * settings.count + 33}
        for cell, value in expected.items():
            if results[cell].value != value:
                raise ValueError(f'The recalculated example failed its {cell} release check.')
        ids = [row[0] for row in results.iter_rows(min_col=50, max_col=50, min_row=5, max_row=7, values_only=True)]
        funding_ids = [row[0] for row in book[funding_paths.DATA_SHEET].iter_rows(
            min_col=1, max_col=1, min_row=8, max_row=10, values_only=True)]
        if ids != funding_ids:
            raise ValueError('The three full funding paths do not match the report ranks.')
    finally:
        book.close()


EMPTY_STATUS = {'Z1': 'missing', 'Z5': 'incomplete', 'AB3': 0,
                **{f'Z{row}': None for row in range(6, 12)}}
NOT_RUN = 'Market risk has not been run. Run market risk to include results.'


def verify_empty_results(path: Path) -> None:
    """Require a workbook that opens with no stored market run and asks the user to run it (R1)."""
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        results = book['Risk_Data']
        for cell, value in EMPTY_STATUS.items():
            if results[cell].value not in ((None, '') if value is None else (value,)):
                raise ValueError(f'The release must ship with empty market results; Risk_Data!{cell} is not.')
        for name, first, last, width in (
            (trial.SHEET, trial.FIRST, trial.LAST, trial.SIGNATURE_COLUMN),
            (funding_paths.DATA_SHEET, funding_paths.FIRST_ROW, funding_paths.LAST_ROW, funding_paths.SIGNATURE_COLUMN),
        ):
            for row in book[name].iter_rows(min_row=first, max_row=last, max_col=width, values_only=True):
                if any(value not in (None, '') for value in row):
                    raise ValueError(f'The release must ship with empty market results; {name} has a stored path.')
        for name, cell in (('Summary', 'B31'), ('Risk Results', 'B3')):
            if book[name][cell].value != NOT_RUN:
                raise ValueError(f'{name}!{cell} must ask the user to run the market analysis.')
    finally:
        book.close()


def bootstrap(source: Path, destination: Path, executable: str, timeout: int,
              *, multi_state_candidate: bool = False, state_filing_candidate: bool = False,
              state_catalog_candidate: bool = False, tape: MarketTapeReceipt | None = None,
              empty_results: bool = False) -> None:
    """Build independent results for one guarded workbook layout, fingerprinting its tapes if asked.

    With empty_results the annual plan is still reconciled with the independent model, but no
    market run is stored: the release opens with empty market results (R1).
    """
    source, destination = Path(source), Path(destination)
    if destination.exists() or source.resolve() == destination.resolve():
        raise ValueError('Use a new output path for the release workbook.')
    if sum((multi_state_candidate, state_filing_candidate, state_catalog_candidate)) > 1:
        raise ValueError('Choose one workbook layout for the independent reference.')
    if state_catalog_candidate:
        verify_pairing(source, with_state_catalog=True)
    elif state_filing_candidate:
        verify_pairing(source, with_state_filing_runtime=True)
    elif multi_state_candidate:
        verify_pairing(source, with_multi_state_runtime=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        baseline = _calculate(source, work, 'baseline', executable, timeout)
        settings, context, _, end_age, epoch = _read_plan(
            baseline, multi_state_candidate=multi_state_candidate, state_filing_candidate=state_filing_candidate,
            state_catalog_candidate=state_catalog_candidate,
        )
        if state_filing_candidate or state_catalog_candidate:
            load_state_runtime_scenario(baseline)
        guarded = multi_state_candidate or state_filing_candidate or state_catalog_candidate
        read = load_state_runtime_scenario if guarded else load_scenario
        # The stresses to ages 100 and 105 are priced from the entered inputs: no second recalculation.
        model = NativeAnnualModel(read(baseline))
        reconciled = reconcile(model, model.run(model.baseline_returns, audit=True))
        print(f'Checked {reconciled["values_compared"]:,} annual amounts against the workbook. '
              f'{reconciled_line(reconciled)}', flush=True)
        if empty_results:
            final = work / 'release.xlsx'
            subprocess.run([sys.executable, str(Path(__file__).with_name('cache_model.py')), str(source),
                            str(baseline), str(final)], check=True)
            verify_empty_results(final)
            os.link(final, destination)
            return
        changes = build_captures(model, settings, end_age, context, to_excel(datetime.now(), epoch), tape=tape)
        filled = work / 'captured.xlsx'
        numbers = write_values(source, filled, changes, shared_strings=(context,))
        print(f'Captured results: {numbers.report()}', flush=True)
        cache_input = work / 'cache-input.xlsx'
        records = prepare_cache_copy(filled, cache_input, settings.count, context)
        print(f'Checked {records:,} complete assumption records before report recalculation.', flush=True)
        report = _calculate(cache_input, work, 'report', executable, timeout)
        verify_calculated(report, settings, context)
        final = work / 'release.xlsx'
        subprocess.run([sys.executable, str(Path(__file__).with_name('cache_model.py')), str(filled),
                        str(report), str(final)], check=True)
        verify_calculated(final, settings, context)
        os.link(final, destination)


def _stress_years_past(end_age: int) -> int:
    """Count the stress years after the plan's last age: those of the three codes that run to age 100 or 105."""
    return sum(max(0, stress.end_age - end_age) for stress in FIXED_STRESSES if stress.end_age is not None)


def filing_base_fields(receipt: Mapping[str, Any]) -> dict[str, Any]:
    """Name the base plan's reconcile figures as the filing receipt carries them, each from its own key."""
    return {
        'base_years': receipt['years'],
        'base_values_compared': receipt['values_compared'],
        # Owner ruling of 2026-12-16: the years from the first brokerage sale with a yield are
        # known H2 differences, counted here and not compared.
        'base_first_yielding_sale_year': receipt['first_yielding_sale_year'],
        'base_known_h2_years': receipt['known_h2_years'],
        'base_known_h2_values': receipt['known_h2_values'],
        'base_known_h2_values_differing': receipt['known_h2_values_differing'],
        # Lead ruling of 2026-12-17, until unit K-5: the base years are held to the engine under the
        # workbook's own cent requests; what the whole-dollar walk moves is counted here.
        'base_held_to': receipt['held_to'],
        'base_known_walk_values': receipt['known_walk_values'],
        'base_known_walk_values_differing': receipt['known_walk_values_differing'],
        'base_known_walk_max_difference': receipt['known_walk_max_difference'],
    }


def compare_filing_candidate(source: Path, destination: Path, executable: str, timeout: int) -> None:
    """Write expected capture values without opening the workbook publication path."""
    source, destination = Path(source), Path(destination)
    if source.suffix.lower() != '.xlsx':
        raise ValueError('Use a disposable .xlsx filing candidate for comparison.')
    if destination.suffix.lower() != '.json' or destination.exists() or source.resolve() == destination.resolve():
        raise ValueError('Use a new .json path for the filing comparison.')
    data = source.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        frozen = work / 'candidate.xlsx'
        frozen.write_bytes(data)
        base = read_filing_candidate(_calculate(frozen, work, 'baseline', executable, timeout))
        end_age = int(_entered_number(base.scenario.inputs[53]))
        horizon = max(end_age, MAX_STRESS_END_AGE)
        model = NativeAnnualModel(base.scenario)
        baseline_receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
        # The stress years past the plan's last age are computed from the entered inputs and no
        # recalculated workbook holds them, so none of their amounts is compared with Calc.
        unreconciled = _stress_years_past(end_age)

        # Use a hash for context comparisons and omit clock-dependent capture dates.
        tape = MarketTapeReceipt()
        captures = build_captures(model, base.settings, end_age, base.context_sha256, timestamp=0, tape=tape)
        rows = captures[trial.SHEET]
        date_column = get_column_letter(trial.FIELDS.index('Refresh date') + 2)
        expected_trials = 2 * base.settings.count + 33
        for row in range(trial.FIRST, trial.FIRST + expected_trials):
            del rows[f'{date_column}{row}']
        receipt = {
            'schema': 'filing-candidate-comparison-v1',
            'source_sha256': sha256(data).hexdigest(),
            'scenario_digest': base.scenario.digest,
            'context_sha256': base.context_sha256,
            'paired_paths': base.settings.count,
            'seed': base.settings.seed,
            'base_end_age': end_age,
            'stress_end_age': horizon,
            **filing_base_fields(baseline_receipt),
            'stress_values_compared': 0,
            'stress_years_not_reconciled': unreconciled,
            'trial_count': expected_trials,
            **tape.fingerprints(expected_trials),
            'cells': {
                trial.SHEET: rows,
                funding_paths.DATA_SHEET: captures[funding_paths.DATA_SHEET],
            },
        }
        staged = work / 'expected.json'
        staged.write_text(json.dumps(receipt, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n',
                          encoding='utf-8')
        os.link(staged, destination)


def main(argv: Sequence[str] | None = None) -> None:
    """Select the release bootstrap or the explicit filing comparator."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--soffice', default='soffice')
    parser.add_argument('--timeout', type=int, default=600)
    candidate = parser.add_mutually_exclusive_group()
    candidate.add_argument('--test-filing-candidate', action='store_true',
                           help='Write expected values for 100 or 1,000 pairs to a new .json file from a guarded Single v3 draft.')
    candidate.add_argument('--test-multi-state-runtime', action='store_true',
                           help='Build the independent references for a disposable CA or FL native candidate.')
    candidate.add_argument('--test-state-filing-runtime', action='store_true',
                           help='Build the independent reference for the combined state and filing workbook.')
    candidate.add_argument('--test-state-catalog-runtime', action='store_true',
                           help='Build the independent reference for the native state catalog workbook.')
    parser.add_argument('--empty-market-results', action='store_true',
                        help='Reconcile the annual plan but store no market run, as the release ships (R1).')
    args = parser.parse_args(argv)
    if args.test_filing_candidate:
        try:
            compare_filing_candidate(args.source, args.destination, args.soffice, args.timeout)
        except ValueError as error:
            parser.exit(1, f'{error}\n')
    else:
        bootstrap(args.source, args.destination, args.soffice, args.timeout,
                  multi_state_candidate=args.test_multi_state_runtime,
                  state_filing_candidate=args.test_state_filing_runtime,
                  state_catalog_candidate=args.test_state_catalog_runtime,
                  empty_results=args.empty_market_results)


if __name__ == '__main__':
    main()
