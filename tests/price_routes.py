"""Run the paths of the price-route record on facts computed at each path's own prices.

``golden/price_routes_v170.json`` was measured while the v1.7.0 price route still existed.
That route (``price_path``) rescaled the facts a workbook had saved at the entered inflation
rate; the engine now computes each path's facts from the entered inputs at the path's own
prices. The two differ in the last digits, never by a cent. The record holds, for both routes:

- every recorded household on six price paths: the entered rate, 4%, 5%, a medical reserve
  of 18,000 and of 25,000, and one inflation path drawn by the market generator, each with
  the number of audited yearly amounts compared and the largest difference among them;
- the Example plan's 33 stress codes. Codes 2203, 2204 and 2205 run to ages 100 and 105,
  which the v1.7.0 route could price only on a second recalculated workbook, so their
  v1.7.0 values are the ones the seed commit's release run stored.

The v1.7.0 side of the record can no longer be measured: ``price_path`` is deleted. This file
runs the facts side again, which ``test_risk_price_routes`` holds to the record. No
LibreOffice is started.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import python_baseline as baseline
import saved_ledger
from risk_engine.annual import PathResult
from risk_engine.facts import assumptions
from risk_engine.market import PathSpec, base_returns, path_model, path_specs, plan_ages, run_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import RiskInputs
from risk_engine.plan_inputs import PlanInputs

RECORD = Path(__file__).resolve().parent / 'golden' / 'price_routes_v170.json'
CENT = 0.005
# The drawn inflation path: the generator's first trial with the Example plan's seed and variation settings.
VARIED = {'vary_inflation': True, 'inflation_sd': .015, 'persistence': .5, 'lower': -.02, 'upper': .10}
SEED = 2026
FIRST_STRESS = 2001
# The three codes whose v1.7.0 value in the record is the release run's.
RELEASE_RUN = (2203, 2204, 2205)
Entry = dict[str, Any]


def price_cases(inputs: PlanInputs) -> Iterator[tuple[str, PathSpec]]:
    """Yield a household's six price paths, each on the plan's own returns but the drawn one."""
    ages = plan_ages(inputs)
    returns = base_returns(inputs, assumptions(inputs), ages)
    entered = float(inputs.values[14])
    for label, rate, floor in (('entered', entered, 0.0), ('4%', .04, 0.0), ('5%', .05, 0.0),
                               ('reserve 18,000', entered, 18_000.0), ('reserve 25,000', entered, 25_000.0)):
        yield label, PathSpec(0, returns, (rate,) * len(ages), ages[-1], floor, False)
    mix = inputs.allocation
    generator = NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))
    drawn = generator.market_path(ages, int(inputs.values[10]), SEED, 0, 1.0, inputs.risk.return_basis, returns,
                                  inflation=entered, **VARIED)
    yield 'drawn', PathSpec(0, drawn.returns, drawn.inflation, ages[-1], 0.0, False)


def ending(path: PathResult) -> Entry:
    """Return a run's first shortfall age and real ending balance by hex."""
    return {'first_shortfall_age': path.first_failure_age, 'end': float(path.ending_balance_real).hex()}


def facts_household(name: str) -> dict[str, Entry]:
    """Run a household's six price paths on facts computed at each path's prices."""
    inputs = saved_ledger.plan_inputs(baseline.read(name))
    return {label: ending(path_model(inputs, spec).run(spec.returns)) for label, spec in price_cases(inputs)}


def cut_years(path: PathResult) -> int:
    """Count the years with a spending cut."""
    return sum(year.real_cut > 0 for year in path.years)


def example_specs(inputs: PlanInputs) -> dict[int, PathSpec]:
    """Return the Example plan's 33 stress specifications by code."""
    return {spec.code: spec for spec in path_specs(inputs, assumptions(inputs), pairs=1) if spec.code >= FIRST_STRESS}


def facts_stresses() -> dict[str, Entry]:
    """Run the Example plan's 33 stress codes through ``run_path``."""
    inputs = saved_ledger.plan_inputs(baseline.read(baseline.EXAMPLE))
    base = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(plan_ages(inputs)), plan_ages(inputs)[-1],
                                       0.0, False))
    planned = base.planned_openings(base.run(base.baseline_returns))
    entries = {}
    for code, spec in example_specs(inputs).items():
        path = run_path(inputs, spec, planned if spec.flexible else None)
        entries[str(code)] = {**ending(path), 'cut_years': cut_years(path)}
    return entries


def measured() -> dict[str, Any]:
    """Run every household path and stress code of the record on facts."""
    return {'households': {household.name: facts_household(household.name) for household in baseline.households()},
            'example_stresses': facts_stresses()}
