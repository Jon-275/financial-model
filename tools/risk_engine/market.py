"""Market paths, the 33 stresses and the guardrail, each run on facts from entered inputs.

Path codes are v1.7.0's: 1 to n for fixed spending, 1001 to 1000 + n for flexible spending,
2001 to 2013 and 2101 to 2113 for the return stresses and 2201 to 2207 for the fixed
stresses. The random paths use the v1.7.0 generator (``native_random``) and seed unchanged:
a trial draws the same words whatever the plan's length.

States of a path: specified (``PathSpec``), then run (``PathResult``). Invariants:

- A specification depends only on entered inputs and the plan's base returns, never on a result.
- A fixed path and its flexible pair share one return path and one inflation path.
- Every path of a run but 2203, 2204 and 2205 ends at the plan's last age; those end at
  100, 105 and 105, or at the plan's last age when it is later.
- ``len(spec.returns) == len(spec.inflation) == spec.end_age - opening age``.
- Only 2206 and 2207 hold a medical reserve, and only flexible paths apply the guardrail.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from .annual import AnnualModel, PathResult
from .facts import BASE_YEAR, Assumptions, plan_facts
from .native_annual import NativeAnnualModel
from .native_paths import NativeReturnModel
from .paths import Guardrail, ReturnPath, RiskInputs
from .plan_inputs import PlanInputs


MAX_PAIRS = 1000
FLEXIBLE_PAIR = 1000
RETURN_STRESS = 2001
FLEXIBLE_RETURN_STRESS = 2101
RETURN_STRESSES = 13
OPENING_AGE_ROW, RETIREMENT_AGE_ROW, INFLATION_ROW, END_AGE_ROW, OPENING_YEAR_ROW = 8, 10, 14, 53, 130


@dataclass(frozen=True, slots=True)
class PathSpec:
    """One market path: its code, account returns and inflation by year, and its policy."""

    code: int
    returns: ReturnPath
    inflation: tuple[float, ...]
    end_age: int
    medical_floor: float
    flexible: bool


@dataclass(frozen=True, slots=True)
class FixedStress:
    """One of the seven fixed stresses: what it changes from the base plan.

    ``inflation`` replaces the entered rate in every year, ``end_age`` is the least last age,
    ``return_shift`` is added to each asset's expected return and ``medical_floor`` is the
    yearly medical cash reserve in today's dollars.
    """

    code: int
    inflation: float | None = None
    end_age: int | None = None
    return_shift: float = 0.0
    medical_floor: float = 0.0


FIXED_STRESSES = (
    FixedStress(2201, inflation=.04),
    FixedStress(2202, inflation=.05),
    FixedStress(2203, end_age=100),
    FixedStress(2204, end_age=105),
    FixedStress(2205, inflation=.05, end_age=105, return_shift=-.02),
    FixedStress(2206, medical_floor=18_000),
    FixedStress(2207, medical_floor=25_000),
)


def _entered(inputs: PlanInputs, row: int) -> float:
    """Return one entered number; the message names the row, never its value."""
    value = inputs.values.get(row)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'Inputs row {row} must hold a number.')
    return float(value)


def _age(inputs: PlanInputs, row: int) -> int:
    """Return one entered age as a whole number."""
    value = _entered(inputs, row)
    if value != int(value):
        raise ValueError(f'Inputs row {row} must hold a whole age.')
    return int(value)


def plan_ages(inputs: PlanInputs, end_age: int | None = None) -> tuple[int, ...]:
    """Return the age in each plan year, from the year after the opening age to the last age."""
    last = _age(inputs, END_AGE_ROW) if end_age is None else end_age
    first = _age(inputs, OPENING_AGE_ROW) + 1
    if last < first:
        raise ValueError('The last age must be later than the opening age.')
    return tuple(range(first, last + 1))


def base_returns(inputs: PlanInputs, base: Assumptions, ages: Sequence[int]) -> ReturnPath:
    """Return the plan's own account returns by year: working rates before retirement, retired after."""
    retirement = _age(inputs, RETIREMENT_AGE_ROW)
    return tuple(base.returns_retired if age >= retirement else base.returns_working for age in ages)


def _stress_end(inputs: PlanInputs, stress: FixedStress) -> int:
    """Return a fixed stress's last age: never earlier than the plan's own."""
    entered = _age(inputs, END_AGE_ROW)
    return entered if stress.end_age is None else max(entered, stress.end_age)


def path_specs(inputs: PlanInputs, base: Assumptions, *, pairs: int) -> Iterator[PathSpec]:
    """Yield every path of a run in code order, with the v1.7.0 generator, seed and codes."""
    risk, mix = inputs.risk, inputs.allocation
    if type(pairs) is not int or not 1 <= pairs <= MAX_PAIRS:
        raise ValueError('Paired paths must be a whole number from 1 to 1,000.')
    if len(risk.stress_returns) != RETURN_STRESSES:
        raise ValueError('A run needs 13 stress returns.')
    model = NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))
    rate = _entered(inputs, INFLATION_ROW)
    retirement = _age(inputs, RETIREMENT_AGE_ROW)
    ages = plan_ages(inputs)
    end_age = ages[-1]
    plan_returns = base_returns(inputs, base, ages)
    entered_inflation = (rate,) * len(ages)
    varied = ({'vary_inflation': True, 'inflation_sd': risk.inflation_sd, 'persistence': risk.persistence,
               'lower': risk.inflation_lower, 'upper': risk.inflation_upper} if risk.vary_inflation else {})

    fixed = []
    for code in range(1, pairs + 1):
        drawn = model.market_path(ages, retirement, risk.seed, code - 1, risk.volatility, risk.return_basis,
                                  plan_returns, inflation=rate, **varied)
        fixed.append(PathSpec(code, drawn.returns, drawn.inflation, end_age, 0.0, False))
    yield from fixed
    yield from (replace(spec, code=FLEXIBLE_PAIR + spec.code, flexible=True) for spec in fixed)

    first_retired_age = max(ages[0], retirement)
    stressed = [model.sequence_path(ages, first_retired_age, risk.stress_years, stock_return, plan_returns)
                for stock_return in risk.stress_returns]
    for first, flexible in ((RETURN_STRESS, False), (FLEXIBLE_RETURN_STRESS, True)):
        yield from (PathSpec(first + index, returns, entered_inflation, end_age, 0.0, flexible)
                    for index, returns in enumerate(stressed))

    for stress in FIXED_STRESSES:
        stress_ages = plan_ages(inputs, _stress_end(inputs, stress))
        returns = base_returns(inputs, base, stress_ages)
        if stress.return_shift:
            gross = tuple(1 + max(-1, mean + stress.return_shift) for mean in mix.means)
            returns = tuple(model._apply(age >= retirement, plan_rates, gross)
                            for age, plan_rates in zip(stress_ages, returns, strict=True))
        inflation = (rate if stress.inflation is None else stress.inflation,) * len(stress_ages)
        yield PathSpec(stress.code, returns, inflation, stress_ages[-1], stress.medical_floor, False)


def price_tape(inputs: PlanInputs, spec: PathSpec) -> tuple[tuple[int, float], ...]:
    """Return each year of a path and its cumulative price factor, for the run's tape fingerprint.

    These are the factors v1.7.0 fingerprinted: a power of the rate when the path repeats one
    rate, otherwise the running product, in both cases unrounded. The ledger itself is priced
    by ``plan_facts``, whose factors are rounded as a saved cell held them; the fingerprint
    keeps the unrounded ones so that the same paths keep the same fingerprint.
    """
    opening_year = int(_entered(inputs, OPENING_YEAR_ROW)) if OPENING_YEAR_ROW in inputs.values else BASE_YEAR
    constant = len(set(spec.inflation)) == 1
    factor, tape = 1.0, []
    for step, rate in enumerate(spec.inflation, 1):
        factor = (1 + rate) ** step if constant else factor * (1 + rate)
        tape.append((opening_year + step, factor))
    return tuple(tape)


@dataclass(frozen=True, slots=True)
class _Priced:
    """The last model built from facts, kept so that paths sharing prices share one model."""

    inputs: PlanInputs
    inflation: tuple[float, ...]
    model: AnnualModel


_last_priced: list[_Priced] = []


def path_model(inputs: PlanInputs, spec: PathSpec) -> AnnualModel:
    """Build the annual model for a path's prices, reusing the last one when the prices are the same.

    The paths of a run with inflation held fixed share one set of facts, so one model serves
    all of them. A path with a medical reserve gets its own model, which is never reused.
    ``run_path`` runs this model; a caller that needs the audited ledger of a path runs it
    with ``audit=True`` on ``spec.returns``.
    """
    for kept in _last_priced:
        # One rate a year, so equal inflation paths also end at the same age.
        if not spec.medical_floor and kept.inputs is inputs and kept.inflation == spec.inflation:
            return kept.model
    facts = plan_facts(inputs, spec.inflation, end_age=spec.end_age)
    model = NativeAnnualModel.from_facts(inputs, facts)
    if not spec.medical_floor:
        _last_priced[:] = [_Priced(inputs, spec.inflation, model)]
        return model
    if not isinstance(model, NativeAnnualModel):
        raise TypeError('A medical reserve needs the model that holds it.')
    model.hold_medical_reserve(spec.medical_floor, {
        year.age: (year.medical_index, year.long_term_care) for year in facts.years if not year.working})
    return model


def run_path(inputs: PlanInputs, spec: PathSpec, planned_openings: Sequence[float] | None) -> PathResult:
    """Compute the path's facts and roll the annual ledger over it.

    ``planned_openings`` is the base plan's opening balance of each year; a flexible path
    needs it for the guardrail and a fixed path passes ``None``.
    """
    if not len(spec.returns) == len(spec.inflation) == len(plan_ages(inputs, spec.end_age)):
        raise ValueError('A path needs one inflation rate and one set of returns for each year to its last age.')
    model = path_model(inputs, spec)
    if not spec.flexible:
        return model.run(spec.returns)
    if planned_openings is None:
        raise ValueError('A flexible path needs the base plan\'s opening balances.')
    return model.run(spec.returns, guardrail=Guardrail(*inputs.risk.guardrail), planned_openings=planned_openings)
