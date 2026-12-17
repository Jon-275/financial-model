"""Record what the v1.7.0 price route gives every recorded household on six price paths.

The v1.7.0 route (``price_path``) rescales the facts a workbook saved at the entered
inflation rate for another inflation path. The engine still prices every market path with
it, over facts computed from the entered inputs, so each recorded figure must be reproduced
exactly: ``test_risk_price_routes`` is a zero-difference proof, by hex.

``golden/price_routes_v170.json`` holds, for each household of ``python_baseline`` and each
of six price paths (the entered rate, 4%, 5%, a medical reserve of 18,000 and of 25,000, and
one inflation path drawn by the market generator):

- the first shortfall age and the real ending balance by hex;
- the number of audited yearly amounts and a digest of all of them by hex;
- a digest of the path itself: its yearly account returns and inflation rates.

Recording runs the v1.7.0 engine on the saved cells of the frozen record, and nothing later:
this file imports only what v1.7.0 has, and ``--write`` refuses to run unless the ``tools``
folder of the checkout is the tree ``python_baseline.ENGINE_TREE`` names. Record in a scratch
checkout of the record's ``engine_commit``, with ``tests/python_baseline.py``, this file and
``tests/golden/python_v170`` copied in:

    PYTHONPATH=tools:tests python tests/price_routes.py --write

then copy ``tests/golden/price_routes_v170.json`` back and change ``RECORD_SHA256`` in
``tests/test_risk_price_routes.py`` in the same reviewed change. No LibreOffice is started.
"""

from __future__ import annotations

import json
from argparse import ArgumentParser
from collections.abc import Iterator, Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

import python_baseline as baseline
from risk_engine.annual import PathResult
from risk_engine.native_annual import NativeAnnualModel
try:  # The v1.7.0 engine this records with has its own ``price_path``; the engine after stage S1c has none.
    from risk_engine.native_annual import price_path
except ImportError:
    from v170_price_path import price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import RiskInputs

RECORD = Path(__file__).resolve().parent / 'golden' / 'price_routes_v170.json'
SCHEMA = 2
CENT = 0.005
LABELS = ('entered', '4%', '5%', 'reserve 18,000', 'reserve 25,000', 'drawn')
# The drawn inflation path: the generator's first trial with the Example plan's seed and variation settings.
VARIED = {'vary_inflation': True, 'inflation_sd': .015, 'persistence': .5, 'lower': -.02, 'upper': .10}
SEED = 2026
Entry = dict[str, Any]
Returns = Sequence[Sequence[float]]
# One price path: its label, yearly account returns, yearly inflation rates and medical reserve.
Case = tuple[str, Returns, tuple[float, ...], float]


def cases(ages: Sequence[int], retirement_age: int, returns: Returns, entered: float, generator: NativeReturnModel,
          return_basis: str) -> Iterator[Case]:
    """Yield a household's six price paths, each on the plan's own returns but the drawn one."""
    for label, rate, floor in (('entered', entered, 0.0), ('4%', .04, 0.0), ('5%', .05, 0.0),
                               ('reserve 18,000', entered, 18_000.0), ('reserve 25,000', entered, 25_000.0)):
        yield label, returns, (rate,) * len(ages), floor
    drawn = generator.market_path(ages, retirement_age, SEED, 0, 1.0, return_basis, returns, inflation=entered, **VARIED)
    yield 'drawn', drawn.returns, tuple(drawn.inflation), 0.0


def path_digest(returns: Returns, inflation: Sequence[float]) -> str:
    """Digest a path: each year's account returns and inflation rate, by hex."""
    digest = sha256()
    for rates, rate in zip(returns, inflation, strict=True):
        digest.update((','.join(float(value).hex() for value in (*rates, rate)) + '\n').encode())
    return digest.hexdigest()


def entry(path: PathResult, returns: Returns, inflation: Sequence[float]) -> Entry:
    """Describe an audited run: its outcome, a count and digest of every audited amount, and its path."""
    digest, count = sha256(), 0
    for year in path.years:
        if year.audit is None:
            raise ValueError('The run must be audited.')
        for sheet in sorted(year.audit):
            for column in sorted(year.audit[sheet]):
                digest.update(f'{year.year}:{sheet}:{column}:{float(year.audit[sheet][column]).hex()}\n'.encode())
                count += 1
    return {'first_shortfall_age': path.first_failure_age, 'end': float(path.ending_balance_real).hex(),
            'amounts': count, 'amounts_sha256': digest.hexdigest(), 'path_sha256': path_digest(returns, inflation)}


def v170_household(name: str) -> dict[str, Entry]:
    """Run a household's six price paths by the v1.7.0 route on the cells its v1.7.0 workbook saved."""
    scenario = baseline.scenario_from(baseline.read(name))
    plan = NativeAnnualModel(scenario)
    mix = scenario.allocation
    generator = NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))
    entries = {}
    for label, returns, inflation, floor in cases(plan.ages, plan.retirement_age, plan.baseline_returns,
                                                  float(scenario.inputs[14]), generator, scenario.return_basis):
        priced = price_path(plan, inflation, end_age=plan.ages[-1], medical_floor=floor)
        entries[label] = entry(priced.run(returns, audit=True), returns, inflation)
    return entries


def measured(engine_commit: str, tools_tree: str) -> dict[str, Any]:
    """Measure the v1.7.0 route for every recorded household."""
    return {'schema': SCHEMA, 'baseline': 'v1.7.0', 'engine_commit': engine_commit, 'tools_tree': tools_tree,
            'machine': baseline.machine(),
            'households': {household.name: v170_household(household.name) for household in baseline.households()}}


def text(record: Mapping[str, Any]) -> str:
    """Write the record with one line for each household path."""
    head = ''.join(f' {json.dumps(key)}: {json.dumps(value)},\n' for key, value in record.items() if key != 'households')
    households = ',\n'.join(
        f'  {json.dumps(name)}: {{\n' + ',\n'.join(f'   {json.dumps(label)}: {json.dumps(found)}'
                                                  for label, found in entries.items()) + '\n  }'
        for name, entries in record['households'].items())
    return f'{{\n{head} "households": {{\n{households}\n }}\n}}\n'


def main() -> None:
    """Print the record's counts, or with ``--write`` record it again with the v1.7.0 engine."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record with the v1.7.0 engine; refused on any other')
    if not parser.parse_args().write:
        households = json.loads(RECORD.read_text())['households']
        print(len(households), 'households,', sum(len(entries) for entries in households.values()), 'paths,',
              sum(found['amounts'] for entries in households.values() for found in entries.values()), 'audited amounts')
        return
    refused = baseline.refusal(baseline._git('rev-parse', 'HEAD:tools'), baseline._git('status', '--porcelain', '--', 'tools'))
    if refused:
        raise SystemExit(refused)
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(text(measured(baseline._git('rev-parse', 'HEAD'), baseline._git('rev-parse', 'HEAD:tools'))))
    print(f'wrote {RECORD}')


if __name__ == '__main__':
    main()
