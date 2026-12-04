"""Independently verify private Missouri pairs and supported named stresses."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook

from missouri_age65_binding import missouri_ordered_layout
from missouri_fixed_batch import MissouriFixedBatch, _NATIVE_ID_LIMIT, _workbook_bytes, expected_missouri_fixed_trial
from missouri_market_path import (
    MissouriMarketPath, MissouriMarketResult, MissouriMarketYear, _YEARS, _price_missouri_market_path,
    price_missouri_market_path,
)
from missouri_trial1_proof import _rate
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualOpening
from risk_engine.missouri_ordered_inputs import _literal
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, ReturnPath
from risk_engine.scenario import RISK_STRESS_ROWS, _risk_inputs


_VERSION = 'private-mo-pairs-and-stresses-v1'
_EARLY_FIXED = range(2001, 2001 + len(RISK_STRESS_ROWS))
_EARLY_FLEXIBLE = range(2101, 2101 + len(RISK_STRESS_ROWS))
_INFLATION = {2201: .04, 2202: .05}
_MEDICAL_FLOORS = {2206: Decimal(18_000), 2207: Decimal(25_000)}
_LONGEVITY = {2203: 100, 2204: 105, 2205: 105}


@dataclass(frozen=True, slots=True)
class MissouriMarketTrials:
    """Bind a named pair and stress request to an approved fixed source."""

    snapshot_sha256: str
    trial_ids: tuple[int, ...]
    _fixed: MissouriFixedBatch
    _guardrail: Guardrail
    _early_years: int
    _stock_stresses: tuple[float, ...]
    _gross_healthcare_confirmed: bool = False


@dataclass(frozen=True, slots=True)
class MissouriMarketTrialWitness:
    """Record the exact selected trial, market rows and any random words it uses."""

    snapshot_sha256: str
    trial_id: int
    random_trial_id: int | None
    words: tuple[int, ...]
    path: MissouriMarketPath


@dataclass(frozen=True, slots=True)
class MissouriMarketTrialResult:
    """Keep the verified market source and complete policy result together."""

    witness: MissouriMarketTrialWitness
    result: MissouriMarketResult
    spending_cuts: tuple[Decimal, ...]

    @property
    def trial_id(self) -> int:
        """Return the common fixed, flexible or stress name."""
        return self.witness.trial_id


@dataclass(frozen=True, slots=True)
class MissouriMarketTrialsReceipt:
    """Return all requested paths in their named order after complete verification."""

    snapshot_sha256: str
    trials: tuple[MissouriMarketTrialResult, ...]


def _living_cut(
    guardrail: Guardrail, retired: bool, balance: Decimal, planned: Decimal, living: Decimal,
) -> Decimal:
    """Apply the common strict threshold to exact-cent opening IRA balances."""
    if not retired or balance >= Decimal(str(guardrail.trigger)) * planned:
        return Decimal(0)
    return living * Decimal(str(guardrail.flexible_share)) * Decimal(str(guardrail.cut))


def _request_digest(
    fixed: MissouriFixedBatch, codes: tuple[int, ...], guardrail: Guardrail, early_years: int, stock: tuple[float, ...],
    gross_healthcare_confirmed: bool,
) -> str:
    """Bind the typed guardrails and stress controls to the original fixed request."""
    controls: tuple[object, ...] = (guardrail.trigger, guardrail.cut, guardrail.flexible_share, early_years, stock)
    floors = tuple((code, str(_MEDICAL_FLOORS[code])) for code in codes if code in _MEDICAL_FLOORS)
    if floors:
        controls = (*controls, ('nominal-gross-healthcare-v1', gross_healthcare_confirmed, floors))
    joined = json.dumps((_VERSION, fixed.snapshot_sha256, codes, controls), separators=(',', ':'), allow_nan=False).encode()
    return sha256(joined).hexdigest()


def prepare_missouri_market_trials(
    source: Path, fixed: MissouriFixedBatch, stress_ids: tuple[int, ...] = (), *, confirm_gross_healthcare: bool = False,
    retirement: bool = False,
) -> MissouriMarketTrials:
    """Bind common paired and named stress IDs to the same reviewed five-year source."""
    if not isinstance(fixed, MissouriFixedBatch):
        raise ValueError('Supply the exact approved Missouri fixed snapshot.')
    if (type(stress_ids) is not tuple or any(type(code) is not int for code in stress_ids)
            or len(stress_ids) != len(set(stress_ids))):
        raise ValueError('Provide unique, whole numbered Missouri stress IDs.')
    wants_medical = any(code in _MEDICAL_FLOORS for code in stress_ids)
    if wants_medical and confirm_gross_healthcare is not True:
        raise ValueError('Confirm each dated gross non-LTC healthcare amount before using a Missouri medical reserve.')
    for code in stress_ids:
        if code in _LONGEVITY and retirement is not True:
            raise ValueError(f'Missouri trial {code} extends past the reviewed 2031 fiscal calendar.')
        if (code not in _EARLY_FIXED and code not in _EARLY_FLEXIBLE
                and code not in _INFLATION and code not in _MEDICAL_FLOORS and code not in _LONGEVITY):
            raise ValueError(f'Missouri trial {code} is not a supported named stress.')
    raw = _workbook_bytes(source)
    if sha256(raw).hexdigest() != fixed._case.identity.source_sha256:
        raise ValueError('Use the same approved shared Missouri source for the named trials.')
    with closing(load_workbook(BytesIO(raw), read_only=True, keep_links=False)) as workbook:
        sequence, stock, _ = _risk_inputs(workbook)
        if wants_medical:
            editor = OrderedInputWorkbook(workbook, expected_layout=missouri_ordered_layout(workbook)).inputs
            growth = _literal(editor, 'B132', 'Healthcare growth')
            if (fixed._market.inflation != 0
                    or growth is not None and (type(growth) not in (int, float) or growth != 0)):
                raise ValueError('The reviewed Missouri medical reserve requires zero medical growth and baseline inflation.')
    guardrail = Guardrail(*(sequence[row] for row in (6, 7, 8)))
    codes = (*fixed.trial_ids, *(code + _NATIVE_ID_LIMIT for code in fixed.trial_ids), *stress_ids)
    early_years = int(sequence[5])
    digest = _request_digest(fixed, codes, guardrail, early_years, stock, wants_medical)
    return MissouriMarketTrials(digest, codes, fixed, guardrail, early_years, stock, wants_medical)


def _constant_path(
    request: MissouriMarketTrials, rates: ReturnPath, inflation: float,
) -> MissouriMarketPath:
    """Keep a deterministic named market on the five approved dates."""
    years = tuple(MissouriMarketYear(year, _rate(returns[1]), _rate(inflation))
                  for year, returns in zip(_YEARS, rates, strict=True))
    return MissouriMarketPath(request._fixed._case.identity, years)


def expected_missouri_market_trial(request: MissouriMarketTrials, trial_id: int) -> MissouriMarketTrialWitness:
    """Reproduce the approved five-year paired or named trial witness."""
    if type(trial_id) is not int or trial_id not in request.trial_ids:
        raise ValueError('Name one of the approved Missouri paired or stress trial IDs.')
    if trial_id in _LONGEVITY:
        raise ValueError(f'Missouri trial {trial_id} requires the full retirement horizon; use the retirement stress tape.')
    market = request._fixed._market
    if trial_id <= 2 * _NATIVE_ID_LIMIT:
        random_id = (trial_id - 1) % _NATIVE_ID_LIMIT + 1
        base = expected_missouri_fixed_trial(request._fixed, random_id)
        return MissouriMarketTrialWitness(request.snapshot_sha256, trial_id, random_id, base.words, base.path)
    rates, inflation = _named_rates(request, trial_id, market.ages, market.baseline)
    path = _constant_path(request, rates, inflation)
    return MissouriMarketTrialWitness(request.snapshot_sha256, trial_id, None, (), path)


def expected_missouri_retirement_stress(
    request: MissouriMarketTrials, trial_id: int, plan_end_age: int,
) -> tuple[MissouriMarketYear, ...]:
    """Extend the original named stress tape using the same dated allocation and policy."""
    if (not isinstance(request, MissouriMarketTrials) or type(trial_id) is not int
            or trial_id not in (*_EARLY_FIXED, *_EARLY_FLEXIBLE, *_INFLATION, *_LONGEVITY, *_MEDICAL_FLOORS)):
        raise ValueError('Choose one of the 33 standard Missouri stresses.')
    _require_request_digest(request)
    market = request._fixed._market
    if type(plan_end_age) is not int or not market.ages[-1] < plan_end_age <= 105:
        raise ValueError('Supply a confirmed Missouri retirement horizon through primary age 105.')
    if trial_id in _MEDICAL_FLOORS and (not request._gross_healthcare_confirmed or market.inflation != 0):
        raise ValueError('Confirm dated gross Missouri medical cash and zero baseline inflation before pricing its floor.')
    age = max(plan_end_age, _LONGEVITY.get(trial_id, 0))
    later = tuple(range(market.ages[-1] + 1, age + 1))
    if market.ages != tuple(range(market.ages[0], market.ages[-1] + 1)) or later[0] < market.retirement:
        raise ValueError('Use a continuous market calendar through the confirmed retirement allocation.')
    ages = market.ages + later
    baseline = market.baseline + (market.retirement_baseline,) * len(later)
    returns, inflation = _named_rates(request, trial_id, ages, baseline)
    return tuple(MissouriMarketYear(year, _rate(annual[1]), _rate(inflation))
                 for year, annual in enumerate(returns, _YEARS[0]))


def _named_rates(
    request: MissouriMarketTrials, trial_id: int, ages: tuple[int, ...], baseline: ReturnPath,
) -> tuple[ReturnPath, float]:
    """Share the standard named market rules across inspection and retirement."""
    market = request._fixed._market
    if trial_id in _EARLY_FIXED or trial_id in _EARLY_FLEXIBLE:
        stock = request._stock_stresses[(trial_id - 1) % 100]
        first = max(market.ages[0], market.retirement)
        generator = NativeReturnModel(market.inputs)
        return generator.sequence_path(ages, first, request._early_years, stock, baseline), market.inflation
    if trial_id == 2205:
        generator = NativeReturnModel(market.inputs)
        gross = tuple(1 + max(-1, mean - .02) for mean in market.inputs.asset_returns)
        returns = tuple(generator._apply(age >= market.retirement, rate, gross)
                        for age, rate in zip(ages, baseline, strict=True))
        return returns, .05
    return baseline, _INFLATION.get(trial_id, market.inflation)


def _reserve(opening: MissouriAnnualOpening) -> Decimal:
    """Compare invested account balances as in the common guardrail."""
    return sum((owner.balance for owner in opening.owners), Decimal(0))


def _is_flexible(code: int) -> bool:
    """Identify the common flexible side of random and early-loss pairs."""
    return _NATIVE_ID_LIMIT < code <= 2 * _NATIVE_ID_LIMIT or code in _EARLY_FLEXIBLE


def _medical_reserves(request: MissouriMarketTrials, code: int) -> tuple[Decimal, ...] | None:
    """Use the common retirement gate and top up only the confirmed nominal healthcare gap."""
    if code not in _MEDICAL_FLOORS:
        return None
    if request._gross_healthcare_confirmed is not True:
        raise ValueError('The reviewed gross healthcare confirmation is missing.')
    market = request._fixed._market
    floor = _MEDICAL_FLOORS[code]
    return tuple(
        max(Decimal(0), floor - sum(period.healthcare)) if age >= market.retirement else Decimal(0)
        for age, period in zip(market.ages, request._fixed._case._periods, strict=True)
    )


def _require_request_digest(request: MissouriMarketTrials) -> None:
    """Verify the typed controls and requested IDs against the original context."""
    digest = _request_digest(request._fixed, request.trial_ids, request._guardrail, request._early_years,
                             request._stock_stresses, request._gross_healthcare_confirmed)
    if request.snapshot_sha256 != digest:
        raise ValueError('The Missouri paired trial controls differ from the approved snapshot.')


def _verify_witness(request: MissouriMarketTrials, captured: MissouriMarketTrialWitness) -> None:
    """Match a selected capture to its exact approved stream, rates and calendar."""
    code = captured.trial_id
    approved = expected_missouri_market_trial(request, code)
    if captured.snapshot_sha256 != request.snapshot_sha256:
        raise ValueError(f'Missouri trial {code} differs from the approved snapshot.')
    if (type(captured.random_trial_id) is not type(approved.random_trial_id)
            or captured.random_trial_id != approved.random_trial_id or type(captured.words) is not tuple
            or any(type(word) is not int for word in captured.words) or captured.words != approved.words):
        raise ValueError(f'Missouri trial {code} differs at a random word or its paired stream ID.')
    if not isinstance(captured.path, MissouriMarketPath) or captured.path != approved.path:
        raise ValueError(f'Missouri trial {code} differs from the approved market rates, source or dates.')


def _baseline_reserves(request: MissouriMarketTrials) -> tuple[Decimal, ...]:
    """Price the deterministic reference used for the annual guardrail."""
    case, market = request._fixed._case, request._fixed._market
    try:
        baseline = price_missouri_market_path(case, _constant_path(request, market.baseline, market.inflation))
    except (ValueError, OverflowError) as error:
        raise ValueError(f'The Missouri guardrail baseline is outside the reviewed scope: {error}') from error
    return tuple(_reserve(year.settlement.opening) for year in baseline.years)


def _price_verified_trial(
    request: MissouriMarketTrials, captured: MissouriMarketTrialWitness, planned: tuple[Decimal, ...],
) -> MissouriMarketTrialResult:
    """Price one admitted witness and preserve the common policy for its ID."""
    case, market = request._fixed._case, request._fixed._market

    def flexible(index: int, opening: MissouriAnnualOpening, living: Decimal) -> Decimal:
        """Base each decision on the actual reserve before current withdrawals and return."""
        retired = market.ages[index] >= market.retirement
        return _living_cut(request._guardrail, retired, _reserve(opening), planned[index], living)

    code = captured.trial_id
    try:
        result, cuts = _price_missouri_market_path(
            case, captured.path, living_cut=flexible if _is_flexible(code) else None,
            medical_reserves=_medical_reserves(request, code),
        )
    except (ValueError, OverflowError) as error:
        raise ValueError(f'Missouri trial {code}: {error}') from error
    return MissouriMarketTrialResult(captured, result, cuts)


def verify_missouri_market_trial(
    request: MissouriMarketTrials, captured: MissouriMarketTrialWitness,
) -> MissouriMarketTrialResult:
    """Verify one actual inspection without certifying the rest of its requested batch."""
    _require_request_digest(request)
    if not isinstance(captured, MissouriMarketTrialWitness):
        raise ValueError('Supply the requested Missouri trial witness.')
    _verify_witness(request, captured)
    return _price_verified_trial(request, captured, _baseline_reserves(request))


def verify_missouri_market_trials(
    request: MissouriMarketTrials, witnesses: tuple[MissouriMarketTrialWitness, ...],
) -> MissouriMarketTrialsReceipt:
    """Return a complete private receipt only after all lineage and dated settlements pass."""
    _require_request_digest(request)
    if (type(witnesses) is not tuple or len(witnesses) != len(request.trial_ids)
            or any(not isinstance(item, MissouriMarketTrialWitness) or type(item.trial_id) is not int for item in witnesses)
            or {item.trial_id for item in witnesses} != set(request.trial_ids)):
        raise ValueError('Supply every requested Missouri paired or stress witness exactly once.')
    by_id = {item.trial_id: item for item in witnesses}
    for code in request.trial_ids:
        _verify_witness(request, by_id[code])
    planned = _baseline_reserves(request)
    complete = tuple(_price_verified_trial(request, by_id[code], planned) for code in request.trial_ids)
    return MissouriMarketTrialsReceipt(request.snapshot_sha256, complete)
