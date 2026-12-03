"""Verify private Missouri fixed trials against independent random words and rates."""

from contextlib import closing
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter

import input_order
from missouri_age65_binding import BINDING, BINDING_VERSION, SHARED_LAYOUT
from missouri_market_path import (
    MissouriMarketCase, MissouriMarketPath, MissouriMarketResult, MissouriMarketYear, _YEARS, _market_assumptions_digest,
    price_missouri_market_path,
)
from missouri_market_source import (
    _MarketSettings, _NATIVE_ID_LIMIT, _typed_numeric, _workbook_bytes, require_market_source_inputs,
)
from missouri_trial1_proof import CALIBRATION, CONTEXT, RECEIPT, REUSABLE, _SAMPLED_INPUTS, _rate, _raw_path_formulas
from native_random import MASK, configure as configure_random, next_word, seed_state
from package_model import paths, read, x
from risk_engine.missouri_ordered_inputs import _tables
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import AccountReturns


_VERSION = 'private-missouri-fixed-batch-v1'
_MAX_TRIALS = 25
_WORDS_PER_YEAR = 6
_PATH_COLUMNS = ('A', 'F', 'AB', *_SAMPLED_INPUTS)


@dataclass(frozen=True, slots=True)
class MissouriFixedTrialControls:
    """Capture the three editable market controls for this request."""

    seed: int
    volatility: Decimal
    vary_inflation: bool

    def __post_init__(self) -> None:
        """Require exact types and the reviewed range."""
        if type(self.seed) is not int or not 0 <= self.seed <= MASK:
            raise ValueError('Use an unsigned 32-bit seed for Missouri fixed trials.')
        if not isinstance(self.volatility, Decimal) or not self.volatility.is_finite() or not 0 <= self.volatility <= 1:
            raise ValueError('Use a Decimal return variation multiplier from zero to one.')
        if Decimal(str(float(self.volatility))) != self.volatility:
            raise ValueError('The return variation multiplier must fit a workbook numeric value.')
        if type(self.vary_inflation) is not bool:
            raise ValueError('Use a Boolean inflation switch for Missouri fixed trials.')


@dataclass(frozen=True, slots=True)
class MissouriFixedBatch:
    """Bind the source, dated donor and ordered fixed IDs for one verification."""

    snapshot_sha256: str
    aged_sha256: str
    trial_ids: tuple[int, ...]
    controls: MissouriFixedTrialControls
    _case: MissouriMarketCase
    _market: _MarketSettings
    _shape: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class MissouriFixedTrialWitness:
    """Carry ordered random words and live rates for one named fixed path."""

    snapshot_sha256: str
    trial_id: int
    words: tuple[int, ...]
    path: MissouriMarketPath


@dataclass(frozen=True, slots=True)
class MissouriFixedTrialResult:
    """Retain the trial identity with its complete independent result."""

    trial_id: int
    result: MissouriMarketResult


@dataclass(frozen=True, slots=True)
class MissouriFixedBatchReceipt:
    """Return all paths together for a complete in-memory dry run."""

    snapshot_sha256: str
    trials: tuple[MissouriFixedTrialResult, ...]


def _approved_donor(payload: bytes, case: MissouriMarketCase) -> None:
    """Require the dated private donor for the exact source and selected profile."""
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        identity = case.identity
        profile = 'Single' if identity.filing == 'Single' else 'Joint'
        if (BINDING not in book or any(f'Missouri {year}' not in book for year in _YEARS)
                or any(book[BINDING][cell].value != expected for cell, expected in {
                    'B2': identity.source_sha256, 'B4': identity.scenario_number, 'B5': profile,
                    'B8': _YEARS[0], 'B9': 2028, 'B10': BINDING_VERSION,
                }.items())):
            raise ValueError('Use the dated Missouri aged donor that matches the approved shared source.')


@lru_cache(maxsize=1)
def _fixed_rng_cells() -> dict[str, tuple[str, str]]:
    """Pin selector one's seed cells and the five years of executed random formulas."""
    addresses = {'B3', 'T5', *(f'{get_column_letter(col)}5' for col in range(21, 45))}
    addresses.update(f'{col}{row}' for col in 'ABCDEFGHIJKLMNOP' for row in range(5, 5 + _WORDS_PER_YEAR * len(_YEARS)))
    expected = {}

    def collect(_sheet: str, address: str, value: str | int, _style: str | None) -> None:
        if address in addresses:
            expected[address] = ('formula', value[1:]) if isinstance(value, str) else ('n', str(value))

    configure_random(collect)
    return expected


def _require_fixed_rng(payload: bytes) -> None:
    """Reject changed seed, transition and uniform formulas even with their old caches."""
    expected = _fixed_rng_cells()
    with ZipFile(BytesIO(payload)) as archive:
        rng = read(archive, paths(archive)['Random_Numbers'])
        cells = [(cell.get('r'), cell) for cell in rng.iter(x('c')) if cell.get('r') in expected]
    actual = {}
    for address, cell in cells:
        expression = cell.findtext(x('f'))
        actual[address] = ('formula', expression) if expression is not None else (cell.get('t', 'n'), cell.findtext(x('v')))
    if len(cells) != len(expected) or actual != expected:
        raise ValueError('Use the reviewed Missouri fixed-trial random number formulas.')


def prepare_missouri_fixed_batch(
    source: Path, aged: Path, case: MissouriMarketCase, trial_ids: tuple[int, ...], controls: MissouriFixedTrialControls,
    *, approved_aged_sha256: str,
) -> MissouriFixedBatch:
    """Bind an ordered request of at most 25 IDs to the reviewed workbook and case."""
    if (type(trial_ids) is not tuple or not 1 <= len(trial_ids) <= _MAX_TRIALS
            or any(type(code) is not int or not 1 <= code <= _NATIVE_ID_LIMIT for code in trial_ids)
            or len(set(trial_ids)) != len(trial_ids)):
        raise ValueError('Supply 1 to 25 unique fixed trial IDs from 1 to 1,000 in the desired receipt order.')
    if not isinstance(controls, MissouriFixedTrialControls) or not isinstance(case, MissouriMarketCase):
        raise ValueError('Supply the reviewed Missouri case and typed fixed trial controls.')
    raw, donor = _workbook_bytes(source), _workbook_bytes(aged)
    identity = case.identity
    aged_digest = sha256(donor).hexdigest()
    if sha256(raw).hexdigest() != identity.source_sha256:
        raise ValueError('Use the exact approved shared source for the Missouri batch.')
    if aged_digest != approved_aged_sha256:
        raise ValueError('The Missouri aged donor SHA-256 differs from the pinned approval.')
    if (type(identity.scenario_number) is not int or identity.scenario_number not in (1, 2, 3)
            or identity.filing not in ('Single', 'MFJ')
            or tuple(period.policy.year for period in case._periods) != _YEARS
            or _market_assumptions_digest(identity.source_sha256, identity.scenario_number, identity.filing,
                                          case.traditional_owner, case._periods) != identity.assumptions_sha256):
        raise ValueError('Use the exact approved Missouri dated fiscal and owner facts.')
    _approved_donor(donor, case)
    _require_fixed_rng(raw)
    with closing(load_workbook(BytesIO(raw), read_only=True, keep_links=False)) as source_book:
        market = require_market_source_inputs(source_book, case)
        if case._tables != _tables(source_book['Tax_Tables']):
            raise ValueError('Use the approved federal tables from the exact shared Missouri source.')
    if max(trial_ids) > market.available:
        raise ValueError('Requested fixed trial IDs must fit the reviewed workbook trial count.')
    request = json.dumps((_VERSION, asdict(case.identity), aged_digest, trial_ids, controls.seed,
                          str(float(controls.volatility)) if controls.volatility else '0', controls.vary_inflation),
                         sort_keys=True, separators=(',', ':')).encode()
    return MissouriFixedBatch(sha256(request).hexdigest(), aged_digest, trial_ids, controls, case, market,
                              tuple(sorted(_raw_path_formulas(raw, columns=_PATH_COLUMNS, opening=('F6',)).items())))


def _sample_fixed_rates(
    batch: MissouriFixedBatch, trial_id: int, years: tuple[int, ...], ages: tuple[int, ...],
    baseline: tuple[AccountReturns, ...],
) -> tuple[tuple[int, ...], tuple[MissouriMarketYear, ...]]:
    """Derive consecutive market rows and random words from the bound per-trial stream."""
    if type(trial_id) is not int or trial_id not in batch.trial_ids:
        raise ValueError('Name one requested fixed Missouri trial ID.')
    return _sample_rates(batch._market, batch.controls, trial_id, years, ages, baseline)


def _sample_rates(
    market: _MarketSettings, controls: MissouriFixedTrialControls, trial_id: int, years: tuple[int, ...],
    ages: tuple[int, ...], baseline: tuple[AccountReturns, ...],
) -> tuple[tuple[int, ...], tuple[MissouriMarketYear, ...]]:
    """Generate one complete tape within the original workbook's enabled pair count."""
    if type(trial_id) is not int or not 1 <= trial_id <= min(market.available, _NATIVE_ID_LIMIT):
        raise ValueError('Use a Missouri trial ID within the reviewed workbook pair count.')
    state, words = seed_state(controls.seed, trial_id), []
    for _ in range(_WORDS_PER_YEAR * len(years)):
        word, state = next_word(state)
        words.append(word)
    sampled = NativeReturnModel(market.inputs).market_path(
        ages, market.retirement, controls.seed, trial_id - 1, float(controls.volatility), market.return_basis,
        baseline, inflation=market.inflation, vary_inflation=controls.vary_inflation,
        inflation_sd=market.inflation_sd, persistence=market.persistence, lower=market.lower, upper=market.upper,
    )
    rates = tuple(MissouriMarketYear(year, _rate(returns[1]), _rate(cpi))
                  for year, returns, cpi in zip(years, sampled.returns, sampled.inflation, strict=True))
    return tuple(words), rates


def expected_missouri_fixed_trial(batch: MissouriFixedBatch, trial_id: int) -> MissouriFixedTrialWitness:
    """Derive the exact thirty words and five dated return and inflation pairs from the named ID."""
    market = batch._market
    words, rates = _sample_fixed_rates(batch, trial_id, _YEARS, market.ages, market.baseline)
    return MissouriFixedTrialWitness(batch.snapshot_sha256, trial_id, words, MissouriMarketPath(batch._case.identity, rates))


def verify_missouri_fixed_batch(
    batch: MissouriFixedBatch, witnesses: tuple[MissouriFixedTrialWitness, ...],
) -> MissouriFixedBatchReceipt:
    """Require exactly the requested named paths and withhold the receipt on any discrepancy."""
    if (type(witnesses) is not tuple or len(witnesses) != len(batch.trial_ids)
            or any(not isinstance(item, MissouriFixedTrialWitness) or type(item.trial_id) is not int for item in witnesses)
            or {item.trial_id for item in witnesses} != set(batch.trial_ids)):
        raise ValueError('Supply every requested fixed trial witness exactly once.')
    captured = {item.trial_id: item for item in witnesses}
    staged = []
    for code in batch.trial_ids:
        witness = captured[code]
        if witness.snapshot_sha256 != batch.snapshot_sha256:
            raise ValueError(f'Fixed Missouri trial {code} differs from the approved snapshot.')
        try:
            expected = expected_missouri_fixed_trial(batch, code)
            if (type(witness.words) is not tuple or len(witness.words) != len(expected.words)
                    or any(type(value) is not int for value in witness.words) or witness.words != expected.words):
                raise ValueError('The random words differ from the seed, trial ID or draw position.')
            if not isinstance(witness.path, MissouriMarketPath) or witness.path != expected.path:
                raise ValueError('The source identity, fiscal years or annual return and inflation rates differ.')
            result = price_missouri_market_path(batch._case, expected.path)
        except (ValueError, OverflowError) as error:
            raise ValueError(f'Fixed Missouri trial {code}: {error}') from error
        staged.append(MissouriFixedTrialResult(code, result))
    return MissouriFixedBatchReceipt(batch.snapshot_sha256, tuple(staged))


def read_missouri_fixed_trial_witness(saved: Path, batch: MissouriFixedBatch) -> MissouriFixedTrialWitness:
    """Read the existing reusable selector 1 only from a complete guarded desktop save."""
    if 1 not in batch.trial_ids:
        raise ValueError('The reviewed workbook supports only an approved fixed trial 1 witness.')
    return _read_fixed_witness(_workbook_bytes(saved), batch, REUSABLE)


def verify_missouri_fixed_calibration(
    case: MissouriMarketCase, source: Path, aged: Path, calibrated: Path, *, approved_aged_sha256: str,
) -> MissouriMarketResult:
    """Verify the documented selector-one calibration before authoring an inspection donor."""
    payload = _workbook_bytes(calibrated)
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as raw:
        risk = raw['Risk_Settings']
        seed, variation, inflation = (_typed_numeric(risk, f'B{row}') for row in range(30, 33))
    if type(inflation) is not int or inflation not in (0, 1):
        raise ValueError('Use a literal zero or one for the Missouri calibration inflation switch.')
    controls = MissouriFixedTrialControls(seed, Decimal(str(variation)), bool(inflation))
    batch = prepare_missouri_fixed_batch(source, aged, case, (1,), controls, approved_aged_sha256=approved_aged_sha256)
    witness = _read_fixed_witness(payload, batch, CALIBRATION)
    return verify_missouri_fixed_batch(batch, (witness,)).trials[0].result


def _read_fixed_witness(payload: bytes, batch: MissouriFixedBatch, stage: str) -> MissouriFixedTrialWitness:
    """Read the physical formulas and typed caches in either supported selector-one stage."""
    if dict(batch._shape) != _raw_path_formulas(payload, columns=_PATH_COLUMNS, opening=('F6',)):
        raise ValueError('The saved common date and rate formulas differ from the approved fixed trial.')
    _require_fixed_rng(payload)
    case, controls = batch._case, batch.controls
    with (closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as raw,
          closing(load_workbook(BytesIO(payload), read_only=True, data_only=True, keep_links=False)) as book):
        context, market = book[CONTEXT], book['Market_Paths']
        status = context if stage == CALIBRATION else book[RECEIPT]
        risk, rng = book['Risk_Settings'], book['Random_Numbers']
        expected_settings = {'B30': controls.seed, 'B31': controls.volatility, 'B32': int(controls.vary_inflation)}
        expected_status = {'B2': case.identity.source_sha256, 'B3': batch.aged_sha256, 'B4': stage}
        inactive_caches = (('Risk_Trials', 'C7'), ('Trial_Inputs', 'B70'), ('Inputs', 'B70'))
        if (any(status[cell].value != value for cell, value in expected_status.items())
                or _typed_numeric(status, 'B8') != 1
                or status['B5'].value is not True or (stage == REUSABLE and status['B9'].value is not True)
                or context['B5'].value is not True or book['Risk_Data']['Z2'].value != stage
                or _typed_numeric(context, 'B6') != case.identity.scenario_number
                or context['B7'].value != ('Single' if case.identity.filing == 'Single' else 'Joint')
                or book['Risk_Data']['Z6'].value is not None
                or any(_typed_numeric(book[sheet], cell) != 0 for sheet, cell in inactive_caches)
                or _typed_numeric(raw['Risk_Trials'], 'B3') != 1
                or _typed_numeric(market, 'B3') != 1 or _typed_numeric(rng, 'B3') != 1
                or _typed_numeric(market, 'D3') != len(_YEARS) + 1 or market['J3'].value != 'OK'
                or _typed_numeric(market, 'A6') != _YEARS[0] - 1
                or _typed_numeric(raw[input_order.SHEET], 'B4') != case.identity.scenario_number
                or require_market_source_inputs(raw, case) != batch._market
                or any(Decimal(str(_typed_numeric(raw['Risk_Settings'], cell))) != value
                       or Decimal(str(_typed_numeric(risk, cell))) != value for cell, value in expected_settings.items())):
            raise ValueError('Use a complete reviewed save of the approved fixed trial and market controls.')
        captured = []
        last_word_row = 4 + _WORDS_PER_YEAR * len(_YEARS)
        for index, row in enumerate(rng.iter_rows(min_row=5, max_row=last_word_row, max_col=8, values_only=True)):
            year, draw = divmod(index, _WORDS_PER_YEAR)
            number, fiscal_row, position = row[:3]
            word = row[7]
            if (any(type(value) is not int for value in (number, fiscal_row, position, word))
                    or (number, fiscal_row, position) != (index + 1, year + 1, draw + 1) or not 0 <= word <= MASK):
                raise ValueError('The approved fixed trial save needs actual random words in fiscal draw order.')
            captured.append(word)
        if len(captured) != _WORDS_PER_YEAR * len(_YEARS):
            raise ValueError('The approved fixed trial save lacks a complete random stream.')
        rates = tuple(MissouriMarketYear(row[0], _rate(row[27]), _rate(row[5]))
                      for row in market.iter_rows(min_row=7, max_row=11, max_col=28, values_only=True))
    return MissouriFixedTrialWitness(batch.snapshot_sha256, 1, tuple(captured), MissouriMarketPath(case.identity, rates))
