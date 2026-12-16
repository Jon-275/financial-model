"""Compare the two ways of pricing a path: the v1.7.0 route and facts computed at the path's prices.

The v1.7.0 route (``price_path``) rescaled the facts a workbook had saved at the entered
inflation rate. The engine now computes each path's facts from the entered inputs at the
path's own prices. The two differ in the last digits, never by a cent; this file measures
that for every recorded household and writes the measurement as a record:

- every household, on six price paths: the entered rate, 4%, 5%, a medical reserve of
  18,000 and of 25,000, and one inflation path drawn by the market generator;
- the Example plan's 33 stress codes. Codes 2203, 2204 and 2205 run to ages 100 and 105,
  which the v1.7.0 route could price only on a second recalculated workbook, so their
  v1.7.0 values are the ones the seed commit's release run stored.

Run ``python tests/price_routes.py`` to write the record again. No LibreOffice is started.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import python_baseline as baseline
import saved_ledger
from risk_engine.annual import PathResult
from risk_engine.facts import assumptions
from risk_engine.market import PathSpec, base_returns, path_model, path_specs, plan_ages, run_path
from risk_engine.native_annual import NativeAnnualModel, price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.plan_inputs import PlanInputs

RECORD = Path(__file__).resolve().parent / 'golden' / 'price_routes_v170.json'
CENT = 0.005
# The drawn inflation path: the generator's first trial with the Example plan's seed and variation settings.
VARIED = {'vary_inflation': True, 'inflation_sd': .015, 'persistence': .5, 'lower': -.02, 'upper': .10}
SEED = 2026
FIRST_STRESS = 2001
# Codes whose v1.7.0 value is the release run's: (first shortfall age, real ending balance).
RELEASE_RUN: dict[int, tuple[int | None, float]] = {
    2203: (None, 2174782.062840372),
    2204: (None, 2430152.8268083697),
    2205: (64, 0.0),
}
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


def old_model(plan: NativeAnnualModel, spec: PathSpec) -> NativeAnnualModel:
    """Price a path by the v1.7.0 route."""
    priced: NativeAnnualModel = price_path(plan, spec.inflation, end_age=spec.end_age, medical_floor=spec.medical_floor)
    return priced


def differences(old: PathResult, new: PathResult) -> tuple[int, float]:
    """Count the audited yearly amounts two runs share and return the largest difference among them."""
    count, largest = 0, 0.0
    for before, after in zip(old.years, new.years, strict=True):
        if before.audit is None or after.audit is None or before.audit.keys() != after.audit.keys():
            raise ValueError('Both runs must be audited on the same sheets.')
        for sheet, cells in before.audit.items():
            if cells.keys() != after.audit[sheet].keys():
                raise ValueError(f'The two routes audit different {sheet} columns.')
            for column, value in cells.items():
                count += 1
                largest = max(largest, abs(value - after.audit[sheet][column]))
    return count, largest


def ending(path: PathResult) -> Entry:
    """Return a run's first shortfall age and real ending balance by hex."""
    return {'first_shortfall_age': path.first_failure_age, 'end': float(path.ending_balance_real).hex()}


def facts_household(name: str) -> dict[str, Entry]:
    """Run a household's six price paths on facts computed at each path's prices."""
    inputs = saved_ledger.plan_inputs(baseline.read(name))
    return {label: ending(path_model(inputs, spec).run(spec.returns)) for label, spec in price_cases(inputs)}


def compared_household(name: str) -> dict[str, Entry]:
    """Run a household's six price paths on both routes and measure every audited amount."""
    record = baseline.read(name)
    inputs, plan = saved_ledger.plan_inputs(record), saved_ledger.model(record)
    entries = {}
    for label, spec in price_cases(inputs):
        old = old_model(plan, spec).run(spec.returns, audit=True)
        new = path_model(inputs, spec).run(spec.returns, audit=True)
        count, largest = differences(old, new)
        entries[label] = {'v170': ending(old), 'facts': ending(new), 'amounts': count, 'largest_difference': largest}
    return entries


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


def v170_stresses() -> dict[str, Entry]:
    """Run the 30 stress codes the v1.7.0 route can price, and name the release run's three."""
    record = baseline.read(baseline.EXAMPLE)
    inputs, plan = saved_ledger.plan_inputs(record), saved_ledger.model(record)
    entered = (float(inputs.values[14]),) * len(plan.periods)
    base = price_path(plan, entered, end_age=plan.ages[-1])
    flexible: Mapping[str, Any] = {'guardrail': Guardrail(*inputs.risk.guardrail),
                                   'planned_openings': base.planned_openings(base.run(base.baseline_returns))}
    entries: dict[str, Entry] = {}
    for code, spec in example_specs(inputs).items():
        if code in RELEASE_RUN:
            age, end = RELEASE_RUN[code]
            entries[str(code)] = {'first_shortfall_age': age, 'end': end.hex(), 'source': 'release run'}
            continue
        path = old_model(plan, spec).run(spec.returns, **(flexible if spec.flexible else {}))
        entries[str(code)] = {**ending(path), 'cut_years': cut_years(path), 'source': 'price_path'}
    return entries


def measured() -> dict[str, Any]:
    """Measure both routes for every household and the Example plan's stresses."""
    return {
        'schema': 1, 'machine': baseline.machine(),
        'households': {household.name: compared_household(household.name) for household in baseline.households()},
        'example_stresses': {'v170': v170_stresses(), 'facts': facts_stresses()},
    }


def text(record: Mapping[str, Any]) -> str:
    """Write the record with one line for each household path and each stress code."""
    def lines(entries: Mapping[str, Any], indent: str) -> str:
        """Write a group of entries, one a line."""
        return ',\n'.join(f'{indent}{json.dumps(key)}: {json.dumps(entry)}' for key, entry in entries.items())

    households = ',\n'.join(f'  {json.dumps(name)}: {{\n{lines(entries, "   ")}\n  }}'
                            for name, entries in record['households'].items())
    stresses = ',\n'.join(f'  {json.dumps(route)}: {{\n{lines(entries, "   ")}\n  }}'
                          for route, entries in record['example_stresses'].items())
    return (f'{{\n "schema": {record["schema"]},\n "machine": {json.dumps(record["machine"])},\n'
            f' "households": {{\n{households}\n }},\n "example_stresses": {{\n{stresses}\n }}\n}}\n')


def main() -> None:
    """Write the record."""
    RECORD.write_text(text(measured()))
    print(f'wrote {RECORD}')


if __name__ == '__main__':
    main()
