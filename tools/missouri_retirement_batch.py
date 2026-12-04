"""Reprice every standard long-horizon Missouri market path for saved-result verification."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from missouri_fixed_batch import _NATIVE_ID_LIMIT, _WORDS_PER_YEAR, _sample_rates
from missouri_later_ira import (
    MissouriLaterCashInputs, MissouriLaterCashYear, _LaterSource, _bind_later_source, _require_joint_case,
    _dated_retirement_cash, _require_single_case, _settle_after_prefix,
)
from missouri_market_path import MissouriMarketPath, MissouriMarketResult, MissouriMarketYear, _YEARS, price_missouri_market_path
from missouri_market_trials import (
    MissouriMarketTrialResult, MissouriMarketTrialWitness, MissouriMarketTrials, _EARLY_FIXED,
    _EARLY_FLEXIBLE, _INFLATION, _LONGEVITY, _MEDICAL_FLOORS, _constant_path, _is_flexible,
    _price_verified_trial, _require_request_digest, _reserve, expected_missouri_retirement_stress,
)
from missouri_trial1_proof import _rate


@dataclass(frozen=True, slots=True)
class MissouriRetirementOutcome:
    """Report one common trial ID and its verified opening cash and later receipts."""

    trial_id: int
    words: tuple[int, ...]
    early: MissouriMarketTrialResult
    later: tuple[MissouriLaterCashYear, ...]

    @property
    def final_ira(self) -> Decimal:
        """Return the final exact amount for the owned traditional account."""
        return _reserve(self.later[-1].closing)


def _retirement_calendar(
    request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], end_age: int,
) -> Fraction:
    """Validate the dated household and full horizon before reading its source workbook."""
    market, case = request._fixed._market, request._fixed._case
    if type(end_age) is not int or not market.ages[-1] < end_age <= 105:
        raise ValueError('Supply the active Missouri retirement horizon through primary age 105.')
    inflation = Fraction(str(market.inflation))
    if case.opening.filing == 'Single':
        _require_single_case(case, years, inflation)
    else:
        _require_joint_case(case, years)
    if len(years) != 105 - market.ages[-1] or market.ages[-1] + 1 < market.retirement:
        raise ValueError('Supply the complete continuing Missouri retirement calendar through age 105.')
    return inflation


def _retirement_reference(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], inflation: Fraction,
) -> tuple[_LaterSource, MissouriMarketResult, tuple[MissouriLaterCashYear, ...]]:
    """Reprice the fixed reference through the complete validated retirement horizon."""
    market, case = request._fixed._market, request._fixed._case
    bound = _bind_later_source(source, case, years, retirement_age=market.retirement)
    steady_return, steady_cpi = _rate(market.retirement_baseline[1]), _rate(market.inflation)
    baseline = tuple(replace(row, rates=MissouriMarketYear(row.policy.year, steady_return, steady_cpi))
                     for row in years)
    prefix = price_missouri_market_path(case, _constant_path(request, market.baseline, market.inflation))
    planned = _settle_after_prefix(bound, prefix, baseline, baseline_inflation=inflation)
    return bound, prefix, planned


def expected_missouri_retirement_batch(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], *,
    pairs: int, end_age: int,
) -> Iterator[MissouriRetirementOutcome]:
    """Reprice both spending policies on identical streams followed by all 33 stresses."""
    if not isinstance(request, MissouriMarketTrials):
        raise ValueError('Supply an authenticated Missouri market request.')
    _require_request_digest(request)
    fixed = request._fixed
    case, market = fixed._case, fixed._market
    if type(pairs) is not int or not 1 <= pairs <= min(_NATIVE_ID_LIMIT, market.available):
        raise ValueError('Use a pair count within the original Missouri workbook settings.')
    inflation = _retirement_calendar(request, years, end_age)
    # Validate every named tape and its medical confirmation before yielding any results.
    stresses = {
        code: expected_missouri_retirement_stress(request, code, end_age)
        for code in (*_EARLY_FIXED, *_EARLY_FLEXIBLE, *_INFLATION, *_LONGEVITY, *_MEDICAL_FLOORS)
    }
    bound, prefix, planned = _retirement_reference(source, request, years, inflation)
    thresholds = tuple(_reserve(year.settlement.opening) for year in prefix.years)
    first = len(prefix.years)
    count = end_age - market.ages[-1]
    ages = market.ages + tuple(range(market.ages[-1] + 1, end_age + 1))
    dates = (*_YEARS, *bound.years[:count])
    baseline_returns = market.baseline + (market.retirement_baseline,) * count

    def price(code: int, tape: tuple[MissouriMarketYear, ...], words: tuple[int, ...],
              random_id: int | None) -> MissouriRetirementOutcome:
        """Attach the exact prefix and pass the remaining observations to the shared settlement."""
        prefix_witness = MissouriMarketTrialWitness(
            request.snapshot_sha256, code, random_id, words[:first * _WORDS_PER_YEAR],
            MissouriMarketPath(case.identity, tape[:first]),
        )
        early = _price_verified_trial(request, prefix_witness, thresholds)
        length = len(tape) - first
        source_years = replace(bound, years=bound.years[:length], expenses=bound.expenses[:length])
        floor = _MEDICAL_FLOORS.get(code, Decimal(0))
        later = tuple(_dated_retirement_cash(row, rates, floor)
                      for row, rates in zip(years[:length], tape[first:], strict=True))
        flexible = _is_flexible(code)
        final = _settle_after_prefix(source_years, early.result, later, baseline_inflation=inflation,
                                     guardrail=request._guardrail if flexible else None,
                                     planned=planned[:length] if flexible else ())
        return MissouriRetirementOutcome(code, words, early, final)

    for number in range(1, pairs + 1):
        words, tape = _sample_rates(market, fixed.controls, number, dates, ages, baseline_returns)
        yield price(number, tape, words, number)
        yield price(number + _NATIVE_ID_LIMIT, tape, words, number)
    for code, tape in stresses.items():
        yield price(code, tape, (), None)
