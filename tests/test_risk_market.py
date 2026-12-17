"""Hold the market path specifications to v1.7.0: codes, return tapes, stresses and the guardrail.

The oracle is the v1.7.0 route: ``price_path`` on the cells a v1.7.0 workbook saved
(``saved_ledger.SavedModel``) and the unchanged generator. Its values were recorded by hex
from the unchanged v1.7.0 code. Stage S1c of the precision change deleted ``price_path``
from the engine: ``run_path`` prices each path from facts computed at the path's own
prices. ``RunPathTests`` puts the v1.7.0 arithmetic and route back
(``v170_precision.reapplied``, with the test-side copy ``v170_price_path``) and compares
with the v1.7.0 values by hex. ``FactRouteTests`` holds the engine as it is: every stress
keeps its first shortfall age and cut years, and its ending is the v1.7.0 pin carried by
the precision stages, by hex: the engine at stage S1b (``precision_moves.ENGINE``) moved
by the stage S1c file is the engine. No test starts LibreOffice.

Stresses 2203, 2204 and 2205 run to ages 100 and 105. The v1.7.0 route priced them on a
second workbook recalculated to age 105, so their recorded values are those the v1.7.0
release run of the seed commit stored; here they run from the entered inputs.

Host arithmetic: the price indexes use the host's power function and the random returns its
exponential, so a value compared by hex is compared on the recording machine only. On any
other machine each such test compares to the cent or skips, and says how many it did.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from functools import cache
from hashlib import sha256
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import precision_moves
import python_baseline
import v170_precision
import python_baseline_model
import saved_ledger
from baseline_diff import ROOT, TEXAS_FILE
from native_bootstrap import MarketTapeReceipt
from risk_engine import market
from risk_engine.annual import PathResult
from risk_engine.facts import Assumptions, PlanFacts, compound, plan_facts
from risk_engine.market import PathSpec, base_returns, path_model, path_specs, plan_ages, run_path
from risk_engine.native_annual import NativeAnnualModel
from v170_price_path import price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.plan_inputs import Conventions, PlanInputs, RiskSettings
from risk_engine.scenario import Scenario, load_state_runtime_scenario
from xlsx_read import Workbook


WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
PAIRS = 1000
# Recorded from the v1.7.0 loader and the v1.7.0 route before market.py was written.
SCENARIO_DIGEST = '1a22fd107bd2ba221b7d0f2fad61fb9625fba3329b3555cc5bf1d5a41ce7584f'
OUTCOMES_SHA256 = 'f18a2dc35990960d48452ab90b95d1f5441c944f9c5902f27dab466a757269a8'
# Return and inflation tapes of the example, hashed as the release run hashes them. The first
# two rows were the v1.7.0 route's own output. The third adds the seven fixed stresses; its
# years past age 95 follow the v1.7.0 rule (retired returns, compounded entered rate).
TAPES = {
    2000: ('4f49dd898f5b9ede063cdfb3829f478e19f8f8b6aede250182a84d5380e34b37',
           'da7db8a317198ac8d8dbd453f4ac23adb114cdc893ba28ce21170c9d58e0c108'),
    2026: ('57db618604806bc9a41549f4591a057b8a7aa3b225a83b7377cf43c6f4492b68',
           '980ccd71921dd5d0c60c517307e0206ce5dc1a36a1616a7bb523af2ed8b610b0'),
    2033: ('ff80a7b4481f937e7157dc6413d02f1da3d804b0e85b49a4c0b3ef159ec7a0d2',
           'f30c3d251b1ed9c1b8ecebf9092ad3194323b303e87471824ab44e95da100ec4'),
}
# The same tapes as the engine prices them after stage S1c: the returns are unchanged and each
# price factor is the facts' ``compound(1 + rate, n)``, the factor the path's ledger ran on.
TAPES_S1C = {
    2000: (TAPES[2000][0], '1695d0ee521abd10278d2ac28a3d22bc0cdae428dbfb432494d36339663c3d0a'),
    2026: (TAPES[2026][0], 'f00f98cfedc6e01524b74da382238169bb6957e10bb8f92eda22b1674c569406'),
    2033: (TAPES[2033][0], 'b279e5aa3936bf14dff809319c1205cb911fcf59dde27d140086eaea98bc9d67'),
}
# Guardrail cut years of the 1,000 flexible paths: digest, cut years and trials with a cut.
CUTS = ('141cf8253cfa9f791ffb809fbc2195ca225f3153f5a028d790ac875a4ea9a05c', 10_071, 483)
# The machine whose power function and exponential produced the values pinned by hex in this file.
RECORDED_ON = 'darwin-arm64'
CENT = 0.005
# Stress code: first shortfall age, real ending balance, years with a spending cut.
# Recorded by hex from the v1.7.0 route on darwin-arm64, before any v1.8.0 engine change; each
# equals the v1.7.0 release run of the seed commit.
STRESSES: dict[int, tuple[int | None, str, int]] = {
    2001: (None, '0x1.a92fc8da8f996p+18', 0),
    2002: (None, '0x1.f944358346573p+18', 0),
    2003: (None, '0x1.25f626e7e1742p+19', 0),
    2004: (None, '0x1.5077a10766cd9p+19', 0),
    2005: (None, '0x1.7d494151674fcp+19', 0),
    2006: (None, '0x1.adae37fff2e7fp+19', 0),
    2007: (None, '0x1.e13036ea1a43cp+19', 0),
    2008: (None, '0x1.0bb2e62e02a58p+20', 0),
    2009: (None, '0x1.274b0ff5b1823p+20', 0),
    2010: (None, '0x1.43de91222f069p+20', 0),
    2011: (None, '0x1.61cceafb26a59p+20', 0),
    2012: (None, '0x1.9121b889528b7p+20', 0),
    2013: (None, '0x1.c384a1e4810d3p+20', 0),
    2101: (None, '0x1.09755027f67b4p+19', 34),
    2102: (None, '0x1.3177136920810p+19', 34),
    2103: (None, '0x1.5a75dcd830981p+19', 34),
    2104: (None, '0x1.85113ecf891ffp+19', 34),
    2105: (None, '0x1.b0566ed79d74ap+19', 33),
    2106: (None, '0x1.e15c622677a98p+19', 33),
    2107: (None, '0x1.0aa289a37d065p+20', 33),
    2108: (None, '0x1.254fb3d5c4e41p+20', 33),
    2109: (None, '0x1.3fa4207eceef9p+20', 32),
    2110: (None, '0x1.5b30f3897df51p+20', 31),
    2111: (None, '0x1.77f6c777893a7p+20', 30),
    2112: (None, '0x1.9121b889528b7p+20', 0),
    2113: (None, '0x1.c384a1e4810d3p+20', 0),
    2201: (None, '0x1.95889c801ee5dp+15', 0),
    2202: (66, '0x0.0p+0', 0),
    2206: (None, '0x1.5007a1622eca3p+20', 0),
    2207: (None, '0x1.c204920320b10p+19', 0),
}
# The three stresses the v1.7.0 route priced on a workbook recalculated to age 105: first
# shortfall age and real ending balance as the v1.7.0 release run of the seed commit stored
# them. They are fixed-spending paths, so no year has a cut.
RELEASE_RUN_STRESSES: dict[int, tuple[int | None, str, int]] = {
    2203: (None, 2174782.062840372.hex(), 0),
    2204: (None, 2430152.8268083697.hex(), 0),
    2205: (64, 0.0.hex(), 0),
}
# The example with a long-term care cost of 12,000 a year from age 85 as a fact of each year:
# real ending balance of stresses 2206 and 2207, recorded by hex from the v1.7.0 route, which
# had the cost written into its saved cells.
# Long-term care is outside the reserve, so these differ from the example's own 2206 and 2207.
CARE_FROM_AGE, CARE_COST = 85, 12_000.0
CARE_STRESSES = {2206: (None, '0x1.4572b167bc910p+20', 0), 2207: (None, '0x1.acb6df4744a3ep+19', 0)}
# The same plan with an 18,000 reserve at 3% inflation, where the care cost is repriced: not
# a v1.7.0 stress code, recorded from the v1.7.0 route to hold that repricing.
CARE_AT_THREE_PERCENT = (None, '0x1.c0ae08a768e06p+18', 0)
COMPARED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say what was compared, and count what was compared to the cent or not at all on this machine."""
    print(f'\nmarket paths: {COMPARED["specs"]} specifications and {COMPARED["returns"]} yearly return sets equal '
          f'to the v1.7.0 route by hex; {COMPARED["households"]} household calendars equal; '
          f'{COMPARED["stress_hex"]} of 33 stresses equal to their v1.7.0 value by hex, {COMPARED["stress_cent"]} to the '
          f'cent only; {COMPARED["live"]} of 30 stresses equal to the v1.7.0 route on saved cells, run here, by hex; '
          f'{COMPARED["stress_stages"]} of 33 stresses carried from their pins through stages S1a to S1c by hex; '
          f'{COMPARED["cut_years"]} guardrail cut years in {COMPARED["cut_trials"]} trials equal; '
          f'skipped on a machine other than {RECORDED_ON}: {COMPARED["skipped"]} hex comparisons '
          f'({", ".join(SKIPPED) or "none"})')


SKIPPED: list[str] = []


def exact() -> bool:
    """Say whether this is the machine whose host arithmetic produced the values pinned by hex."""
    return python_baseline.machine() == RECORDED_ON


def skip_elsewhere(test: TestCase, name: str, count: int) -> None:
    """Skip a comparison of host-arithmetic values by hex on another machine, and count it by name."""
    if not exact():
        COMPARED['skipped'] += count
        SKIPPED.append(f'{name}: {count}')
        test.skipTest(f'{count} {name} not compared by hex: recorded on {RECORDED_ON}, and they depend on the '
                      f'host power function or exponential.')


def plan_inputs(scenario: Scenario, risk: RiskSettings | None = None) -> PlanInputs:
    """Hold a loaded scenario's entered values in the shape the path specifications read."""
    return PlanInputs(
        values=scenario.inputs, one_offs={}, allocation=scenario.allocation, law=scenario.tax,
        risk=risk or RiskSettings(
            stress_years=int(scenario.sequence[5]), guardrail=(scenario.sequence[6], scenario.sequence[7], scenario.sequence[8]),
            return_basis=scenario.return_basis, stress_returns=scenario.stress_returns, pairs=PAIRS, seed=2026,
            volatility=1.0, vary_inflation=False, inflation_sd=.015, persistence=.5, inflation_lower=-.02,
            inflation_upper=.10),
        state_policy=scenario.state_policy, conventions=Conventions(False, False, scenario.retained_investment_basis),
        digest=scenario.digest)


def assumptions(scenario: Scenario) -> Assumptions:
    """Hold a loaded scenario's base account returns; the yields are not read by a path."""
    return Assumptions(scenario.account_returns(False), scenario.account_returns(True), (0.0, 0.0), (0.0, 0.0),
                       int(scenario.inputs[70]))


@cache
def example() -> tuple[Scenario, PlanInputs, Assumptions]:
    """Load the shipped example once, with its run settings from ``Risk_Settings``."""
    scenario = load_state_runtime_scenario(WORKBOOK)
    with Workbook(WORKBOOK) as book:
        pairs, seed, volatility, vary, deviation, persistence, lower, upper = (
            book['Risk_Settings'][f'B{row}'].value for row in range(29, 37))
    stand_in = plan_inputs(scenario)
    risk = replace(stand_in.risk, pairs=int(pairs), seed=int(seed), volatility=volatility, vary_inflation=bool(vary),
                   inflation_sd=deviation, persistence=persistence, inflation_lower=lower, inflation_upper=upper)
    return scenario, replace(stand_in, risk=risk), assumptions(scenario)


@cache
def example_specs() -> tuple[PathSpec, ...]:
    """Specify the example's 2,033 paths once."""
    _, inputs, base = example()
    return tuple(path_specs(inputs, base, pairs=PAIRS))


@cache
def old_plan() -> NativeAnnualModel:
    """Return the v1.7.0 model of the example, built from saved cells."""
    return saved_ledger.SavedModel(example()[0])


def entered() -> PlanInputs:
    """Load the shipped example's entered inputs, as a market run reads them."""
    return saved_ledger.plan_inputs(python_baseline.read(python_baseline.EXAMPLE))


@cache
def planned_openings() -> tuple[float, ...]:
    """Return the example's opening balance of each year on its own returns, priced as the release run prices it."""
    inputs = entered()
    ages = plan_ages(inputs)
    plan = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(ages), ages[-1], 0.0, False))
    return tuple(plan.planned_openings(plan.run(plan.baseline_returns)))


@cache
def care_plan() -> NativeAnnualModel:
    """Return the v1.7.0 model of the example with a long-term care cost in its later saved cells."""
    scenario = example()[0]
    years = tuple(replace(year, health={**year.health, 'K': CARE_COST}) if year.projection['C'] >= CARE_FROM_AGE else year
                  for year in scenario.years)
    return saved_ledger.SavedModel(replace(scenario, years=years))


def old_priced(rate: float | None = None, floor: float = 0, plan: NativeAnnualModel | None = None) -> NativeAnnualModel:
    """Price a plan's saved cells by the v1.7.0 route at one inflation rate, to its entered last age."""
    plan = plan or old_plan()
    rates = (plan.inputs[14] if rate is None else rate,) * len(plan.periods)
    priced = price_path(plan, rates, end_age=plan.ages[-1], medical_floor=floor)
    assert isinstance(priced, NativeAnnualModel)
    return priced


class Asked:
    """Count the facts a run asks for, and optionally give each late year the test's long-term care cost.

    The care cost is the one the v1.7.0 test wrote into saved cells: 12,000 from age 85 at the
    entered prices. On the v1.7.0 route facts are asked for at the entered rate only and
    ``price_path`` reprices them; on the engine's route they are asked for at each path's prices.
    """

    def __init__(self, *, care: bool = False) -> None:
        """Start with nothing asked."""
        self.asked: list[int] = []
        self.care = care

    def plan_facts(self, inputs: PlanInputs, inflation: Sequence[float] | None = None, *, end_age: int) -> PlanFacts:
        """Record the last age asked for and compute the facts at the prices asked for."""
        self.asked.append(end_age)
        computed = plan_facts(inputs, inflation, end_age=end_age)
        if not self.care:
            return computed
        return replace(computed, years=tuple(
            replace(year, long_term_care=CARE_COST) if year.age >= CARE_FROM_AGE else year for year in computed.years))

    def __enter__(self) -> Asked:
        """Replace the call ``path_model`` makes, and forget any model kept from another test."""
        self._forget()
        self._patch = patch.object(market, 'plan_facts', self.plan_facts)
        self._patch.start()
        return self

    def __exit__(self, *unused: object) -> None:
        """Put the facts back and forget the models built on the test's own."""
        self._patch.stop()
        self._forget()

    @staticmethod
    def _forget() -> None:
        """Forget the models ``path_model`` and the v1.7.0 route kept."""
        v170_precision.forget_priced_plans()


def old_generator() -> NativeReturnModel:
    """Return the unchanged v1.7.0 return generator for the example's allocation."""
    mix = example()[0].allocation
    return NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))


def old_returns() -> Iterator[tuple[int, Sequence[Sequence[float]]]]:
    """Yield the v1.7.0 route's return path of each code it can price: 2,000 pairs and 26 return stresses."""
    scenario, inputs, _ = example()
    plan, generator = old_plan(), old_generator()
    drawn = [generator.market_path(plan.ages, plan.retirement_age, inputs.risk.seed, trial, inputs.risk.volatility,
                                   scenario.return_basis, plan.baseline_returns, inflation=scenario.inputs[14]).returns
             for trial in range(PAIRS)]
    yield from ((trial + 1, returns) for trial, returns in enumerate(drawn))
    yield from ((1001 + trial, returns) for trial, returns in enumerate(drawn))
    stressed = [generator.sequence_path(plan.ages, max(plan.opening_age + 1, plan.retirement_age),
                                        int(scenario.sequence[5]), stock, plan.baseline_returns)
                for stock in scenario.stress_returns]
    yield from ((2001 + index, returns) for index, returns in enumerate(stressed))
    yield from ((2101 + index, returns) for index, returns in enumerate(stressed))


def tapes(specs: Sequence[PathSpec]) -> tuple[str, str]:
    """Hash the specifications' returns and the priced models' price factors in saved order, as the release run does."""
    receipt = MarketTapeReceipt()
    for index, spec in enumerate(specs):
        prices = tuple((period.sheet.year, period.cpi) for period in path_model(entered(), spec).periods)
        receipt.record(index, spec.code, prices, spec.returns)
    hashes = receipt.fingerprints(len(specs))
    return hashes['return_tape_sha256'], hashes['inflation_tape_sha256']


def hexes(path: Sequence[Sequence[float]]) -> list[str]:
    """Write a return path as hex floats so that comparison is exact."""
    return [rate.hex() for year in path for rate in year]


def outcome(path: PathResult) -> tuple[int | None, str, int]:
    """Return a path's first shortfall age, real ending balance by hex and count of cut years."""
    return path.first_failure_age, path.ending_balance_real.hex(), sum(year.real_cut > 0 for year in path.years)


def pinned(code: int) -> tuple[int | None, str, int]:
    """Return a stress code's v1.7.0 outcome: first shortfall age, real ending balance by hex, cut years."""
    return STRESSES[code] if code in STRESSES else RELEASE_RUN_STRESSES[code]


class PinTests(TestCase):
    """The identities of the example that a market change must not move."""

    def test_the_scenario_digest_of_the_shipped_example_is_unchanged(self) -> None:
        """The input digest printed in the report and stored by the release run keeps its v1.7.0 value."""
        self.assertEqual(example()[0].digest, SCENARIO_DIGEST)

    def test_the_recorded_outcomes_are_the_v170_ones(self) -> None:
        """The Texas record still holds 996 and 999 successes and the v1.7.0 outcomes digest.

        ``test_baseline_diff`` prices the example again and compares it with this record.
        """
        record = json.loads(TEXAS_FILE.read_text())
        self.assertEqual(record['outcomes_sha256'], OUTCOMES_SHA256)
        self.assertEqual((record['fixed_successes'], record['flexible_successes']), (996, 999))
        self.assertEqual((record['fixed_failed'], record['flexible_failed']), ([154, 403, 734, 849], [403]))


class SpecificationTests(TestCase):
    """A run's paths carry the v1.7.0 codes and the v1.7.0 route's returns, bit for bit."""

    def test_a_run_holds_the_v170_codes_in_order(self) -> None:
        """1 to n, 1001 to 1000 + n, 2001 to 2013, 2101 to 2113 and 2201 to 2207: 2n + 33 paths."""
        codes = [spec.code for spec in example_specs()]
        self.assertEqual(codes, [*range(1, 1001), *range(1001, 2001), *range(2001, 2014), *range(2101, 2114),
                                 *range(2201, 2208)])
        _, inputs, base = example()
        self.assertEqual([spec.code for spec in path_specs(inputs, base, pairs=2)],
                         [1, 2, 1001, 1002, *range(2001, 2014), *range(2101, 2114), *range(2201, 2208)])

    def test_each_path_keeps_the_invariants_of_its_kind(self) -> None:
        """Pairs share one path, lengths match the calendar, and only the named codes differ in policy."""
        specs = {spec.code: spec for spec in example_specs()}
        opening = int(example()[1].values[8])
        for code, spec in specs.items():
            with self.subTest(code=code):
                self.assertEqual(len(spec.returns), spec.end_age - opening)
                self.assertEqual(len(spec.inflation), spec.end_age - opening)
                self.assertEqual(spec.flexible, 1001 <= code <= 2000 or 2101 <= code <= 2113)
                self.assertEqual(spec.medical_floor, {2206: 18_000, 2207: 25_000}.get(code, 0))
                self.assertEqual(spec.end_age, {2203: 100, 2204: 105, 2205: 105}.get(code, 95))
                self.assertEqual(set(spec.inflation), {{2201: .04, 2202: .05, 2205: .05}.get(code, .025)})
        for code in (*range(1, 1001), *range(2001, 2014)):
            pair = specs[code + (1000 if code <= 1000 else 100)]
            self.assertIs(pair.returns, specs[code].returns)
            self.assertIs(pair.inflation, specs[code].inflation)
        plan = specs[2206].returns
        self.assertEqual(specs[2201].returns, plan)
        self.assertEqual(specs[2203].returns[:60], plan)
        self.assertEqual(set(specs[2204].returns[60:]), {example()[2].returns_retired})
        self.assertTrue(all(low < base for low, base in zip(rates(specs[2205].returns[:60]), rates(plan))))

    def test_each_return_path_equals_the_v170_route_by_hex(self) -> None:
        """All 2,026 paths the v1.7.0 route can price have its returns in every year and account."""
        specs = {spec.code: spec for spec in example_specs()}
        compared = 0
        for code, returns in old_returns():
            if hexes(specs[code].returns) != hexes(returns):
                self.fail(f'Path {code} does not have the v1.7.0 returns.')
            compared += 1
            COMPARED['returns'] += len(returns)
        self.assertEqual(compared, 2026)
        COMPARED['specs'] += compared

    def test_the_return_and_inflation_tapes_have_the_v170_hashes(self) -> None:
        """With the v1.7.0 route put back, the tapes of the 2,000 pairs, then 26 and then all 33 stresses hash as recorded."""
        skip_elsewhere(self, 'tape hashes', 2 * len(TAPES))
        specs = example_specs()
        with v170_precision.old_route():
            for outcomes, expected in TAPES.items():
                with self.subTest(outcomes=outcomes):
                    self.assertEqual(tapes(specs[:outcomes]), expected)

    def test_the_tapes_of_the_engine_move_only_in_their_price_factors(self) -> None:
        """As the engine is: the return tapes keep the v1.7.0 hashes and the inflation tapes have the stage S1c ones."""
        skip_elsewhere(self, 'tape hashes', 2 * len(TAPES_S1C))
        specs = example_specs()
        for outcomes, expected in TAPES_S1C.items():
            with self.subTest(outcomes=outcomes):
                found = tapes(specs[:outcomes])
                self.assertEqual(found, expected)
                self.assertEqual(found[0], TAPES[outcomes][0])
                self.assertNotEqual(found[1], TAPES[outcomes][1])

    def test_the_tape_holds_the_price_factors_the_path_was_priced_with(self) -> None:
        """One source: a repeated rate is taped as ``compound(1 + rate, n)``, a varied path as its running product."""
        _, inputs, base = example()
        fixed = example_specs()[2026]
        self.assertEqual((fixed.code, set(fixed.inflation)), (2201, {.04}))
        priced = path_model(entered(), fixed)
        self.assertEqual([(period.sheet.year, period.cpi) for period in priced.periods],
                         [(2026 + step, compound(1.04, step)) for step in range(1, 61)])
        facts = plan_facts(entered(), fixed.inflation, end_age=fixed.end_age)
        self.assertEqual([period.cpi for period in priced.periods], [year.cpi for year in facts.years])
        varied = next(iter(path_specs(replace(inputs, risk=replace(inputs.risk, vary_inflation=True)), base, pairs=1)))
        factor, expected = 1.0, []
        for year, rate in enumerate(varied.inflation, 2027):
            factor *= 1 + rate
            expected.append((year, factor))
        self.assertGreater(len(set(varied.inflation)), 1)
        self.assertEqual([(period.sheet.year, period.cpi) for period in path_model(entered(), varied).periods], expected)

    def test_fewer_pairs_and_a_shorter_plan_draw_the_same_trials(self) -> None:
        """Trial 7 has the same returns in a run of 7 pairs, and its first 45 years in a plan ending at 80."""
        _, inputs, base = example()
        full = example_specs()[6]
        few = list(path_specs(inputs, base, pairs=7))[6]
        self.assertEqual((few.code, hexes(few.returns)), (7, hexes(full.returns)))
        shorter = replace(inputs, values={**inputs.values, 53: 80})
        short = list(path_specs(shorter, base, pairs=7))[6]
        self.assertEqual((short.end_age, hexes(short.returns)), (80, hexes(full.returns[:45])))

    def test_varied_inflation_is_the_generators_own_path(self) -> None:
        """With inflation varied, each pair carries the generator's inflation path, inside its bounds."""
        scenario, inputs, base = example()
        varied = replace(inputs, risk=replace(inputs.risk, vary_inflation=True))
        specs = list(path_specs(varied, base, pairs=3))
        plan = old_plan()
        for spec in specs[:3]:
            expected = old_generator().market_path(
                plan.ages, plan.retirement_age, 2026, spec.code - 1, 1, scenario.return_basis, plan.baseline_returns,
                inflation=.025, vary_inflation=True, inflation_sd=.015, persistence=.5, lower=-.02, upper=.10)
            self.assertEqual(hexes(spec.returns), hexes(expected.returns))
            self.assertEqual([rate.hex() for rate in spec.inflation], [rate.hex() for rate in expected.inflation])
            self.assertGreater(len(set(spec.inflation)), 50)
            self.assertTrue(all(-.02 <= rate <= .10 for rate in spec.inflation))
        self.assertEqual([spec.inflation for spec in specs[3:6]], [spec.inflation for spec in specs[:3]])
        self.assertEqual(hexes(specs[0].returns), hexes(example_specs()[0].returns))
        self.assertEqual({rate for spec in specs[6:32] for rate in spec.inflation}, {.025})

    def test_a_plan_that_opens_in_retirement_is_stressed_from_its_first_year(self) -> None:
        """Opening at 70 with retirement at 60, the five stress years are the plan's first five."""
        _, inputs, base = example()
        retired = replace(inputs, values={**inputs.values, 8: 70})
        specs = {spec.code: spec for spec in path_specs(retired, base, pairs=1)}
        plan = base_returns(retired, base, plan_ages(retired))
        self.assertEqual(set(plan), {base.returns_retired})
        stressed = specs[2001].returns
        self.assertEqual([year != base.returns_retired for year in stressed], [True] * 5 + [False] * 20)
        self.assertEqual(specs[2011].returns[5:], plan[5:])

    def test_a_run_needs_1_to_1000_pairs_and_13_stress_returns(self) -> None:
        """A count the trial seeds or the codes cannot hold is refused before any path is drawn."""
        _, inputs, base = example()
        refused: tuple[Any, ...] = (0, 1001, 2.0, True)
        for pairs in refused:
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                next(path_specs(inputs, base, pairs=pairs))
        twelve = replace(inputs, risk=replace(inputs.risk, stress_returns=inputs.risk.stress_returns[:12]))
        with self.assertRaises(ValueError):
            next(path_specs(twelve, base, pairs=1))


def rates(path: Sequence[Sequence[float]]) -> list[float]:
    """Flatten a return path to one list of rates."""
    return [rate for year in path for rate in year]


class CalendarTests(TestCase):
    """The ages and base returns a specification is built on are the model's own, for every recorded household."""

    def test_each_recorded_household_has_the_models_ages_and_base_returns(self) -> None:
        """All 52 households: the same ages and, by hex, the same base account returns each year."""
        for household in python_baseline.households():
            with self.subTest(household=household.name):
                model = python_baseline_model.model(python_baseline.read(household.name))
                inputs, base = plan_inputs(model.scenario), assumptions(model.scenario)
                ages = plan_ages(inputs)
                self.assertEqual(ages, model.ages)
                self.assertEqual(hexes(base_returns(inputs, base, ages)), hexes(model.baseline_returns))
                COMPARED['households'] += 1
        self.assertEqual(COMPARED["households"], 52)

    def test_a_calendar_needs_whole_ages_and_a_year_to_plan(self) -> None:
        """A missing or fractional age, or a last age at the opening age, is refused by row, not by value."""
        _, inputs, _ = example()
        for row, value in ((8, None), (8, 35.5), (53, 35), (10, 'sixty')):
            with self.subTest(row=row, value=value):
                with self.assertRaises(ValueError) as refused:
                    list(path_specs(replace(inputs, values={**inputs.values, row: value}), example()[2], pairs=1))
                self.assertNotIn('35', str(refused.exception))
                self.assertNotIn('sixty', str(refused.exception))


class WholeOutcomeTests(TestCase):
    """Without the v1.7.0 arithmetic a stress still ends in the same year and cuts in as many."""

    def test_no_stress_changes_its_first_shortfall_age_or_cut_years(self) -> None:
        """All 33 codes on the engine as it is: the v1.7.0 first shortfall age and count of cut years."""
        inputs = entered()
        planned_openings.cache_clear()
        self.addCleanup(planned_openings.cache_clear)
        compared = 0
        for spec in example_specs()[2000:]:
            with self.subTest(code=spec.code):
                found = outcome(run_path(inputs, spec, planned_openings() if spec.flexible else None))
                self.assertEqual((found[0], found[2]), (pinned(spec.code)[0], pinned(spec.code)[2]))
                compared += 1
        self.assertEqual(compared, 33)


class FactRouteTests(TestCase):
    """As the engine is: each path is priced from facts at its own prices, and the stresses are the pins carried by the stages."""

    def test_a_path_at_the_entered_rate_is_the_base_plan(self) -> None:
        """One fact source: the entered rate prices a path exactly as the plan's own facts, by hex."""
        inputs = entered()
        spec = {spec.code: spec for spec in example_specs()}[2011]
        model = path_model(inputs, spec)
        plain = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
        self.assertEqual(model.periods, plain.periods)
        self.assertEqual([period.cpi for period in model.periods], [compound(1.025, step) for step in range(1, 61)])

    def test_a_path_is_priced_from_facts_at_its_own_prices(self) -> None:
        """A path at 4% to age 105 with a reserve: its periods are the facts at 4% to 105, and its reserve their prices."""
        inputs = entered()
        spec = replace({spec.code: spec for spec in example_specs()}[2206], inflation=(.04,) * 70, end_age=105,
                       returns=example_specs()[2026].returns + (example_specs()[2026].returns[-1],) * 10)
        facts = plan_facts(inputs, spec.inflation, end_age=105)
        model = path_model(inputs, spec)
        assert isinstance(model, NativeAnnualModel)
        self.assertEqual(model.periods, NativeAnnualModel.from_facts(inputs, facts).periods)
        retired = {year.age: (year.medical_index, year.long_term_care) for year in facts.years if not year.working}
        self.assertEqual((model.medical_floor, dict(model.medical_reserve)), (18_000, retired))
        self.assertGreater(len(retired), 30)
        # A reserve path is never kept for another path at the same prices.
        self.assertIsNot(path_model(inputs, replace(spec, medical_floor=0.0)), model)

    def test_each_stress_is_its_v170_pin_moved_by_the_precision_stages(self) -> None:
        """33 codes: the engine with every stage put back gives the pins, and the S1c file moves stage S1b's figures to the engine's."""
        skip_elsewhere(self, 'stress figures through the stages', 33)
        earlier, _ = precision_moves.market_at('S0', 'stress_codes', python_baseline.EXAMPLE)
        self.assertEqual({code: (earlier[f'{code}.first_shortfall_age'], earlier[f'{code}.end'],
                                 earlier[f'{code}.cut_years']) for code in sorted({*STRESSES, *RELEASE_RUN_STRESSES})},
                         {code: pinned(code) for code in sorted({*STRESSES, *RELEASE_RUN_STRESSES})})
        before, _ = precision_moves.market_at('S1b', 'stress_codes', python_baseline.EXAMPLE)
        shifts = precision_moves.stage_file('S1c')['stress_codes'][python_baseline.EXAMPLE]
        now, _ = precision_moves.market_at('S1c', 'stress_codes', python_baseline.EXAMPLE)
        self.assertEqual(precision_moves.moved_figures(before, shifts), now)
        self.assertEqual(len(shifts), 31)
        COMPARED['stress_stages'] += 33


class RunPathTests(TestCase):
    """With the v1.7.0 route put back, ``run_path`` prices a path's own inflation and last age as v1.7.0 did."""

    def setUp(self) -> None:
        """Compare with v1.7.0 values with the v1.7.0 arithmetic and route put back, on plans built under them."""
        planned_openings.cache_clear()
        self.enterContext(v170_precision.reapplied())
        self.addCleanup(planned_openings.cache_clear)

    def same(self, measured: tuple[int | None, str, int], expected: tuple[int | None, str, int]) -> bool:
        """Require a v1.7.0 outcome: by hex on the recording machine, to the cent on any other.

        The first shortfall age and the cut years are whole numbers and are required everywhere.
        Returns whether the ending balance was compared by hex.
        """
        self.assertEqual((measured[0], measured[2]), (expected[0], expected[2]))
        if exact():
            self.assertEqual(measured[1], expected[1])
            return True
        self.assertLessEqual(abs(float.fromhex(measured[1]) - float.fromhex(expected[1])), CENT)
        return False

    def test_each_of_the_33_stresses_runs_to_its_v170_result(self) -> None:
        """Each code gives the v1.7.0 first shortfall age, cut years and ending balance by hex: none moves."""
        inputs = entered()
        specs = {spec.code: spec for spec in example_specs()}
        self.assertEqual(sorted(set(specs) - set(range(1, 2001))), sorted({*STRESSES, *RELEASE_RUN_STRESSES}))
        with Asked() as facts:
            for code in sorted(set(specs) - set(range(1, 2001))):
                with self.subTest(code=code):
                    spec = specs[code]
                    by_hex = self.same(outcome(run_path(inputs, spec, planned_openings() if spec.flexible else None)),
                                       pinned(code))
                    COMPARED['stress_hex' if by_hex else 'stress_cent'] += 1
        self.assertEqual(COMPARED['stress_hex'] + COMPARED['stress_cent'], 33)
        # Facts are asked for at the entered rate only, once for each last age as the codes come to it.
        self.assertEqual(facts.asked, [95, 100, 105, 95])

    def test_the_v170_route_on_saved_cells_still_gives_the_pinned_stresses(self) -> None:
        """Run here: ``price_path`` on the cells a v1.7.0 workbook saved gives each of the 30 pins it can price.

        This is the live proof that the pins are v1.7.0's: the oracle model is built from saved
        cells by the v1.7.0 code, not from facts.
        """
        specs = {spec.code: spec for spec in example_specs()}
        base = old_priced()
        flexible = {'guardrail': Guardrail(*entered().risk.guardrail),
                    'planned_openings': base.planned_openings(base.run(base.baseline_returns))}
        for code, expected in STRESSES.items():
            with self.subTest(code=code):
                spec = specs[code]
                (rate,) = set(spec.inflation)
                priced = old_priced(rate=rate, floor=spec.medical_floor)
                measured = outcome(priced.run(spec.returns, **(flexible if spec.flexible else {})))
                COMPARED['live'] += self.same(measured, expected)
                # On any machine the two routes run on the same host arithmetic, so they agree by hex.
                self.assertEqual(outcome(run_path(entered(), spec, planned_openings() if spec.flexible else None)), measured)
        self.assertEqual(old_plan().medical_floor, 0)
        self.assertEqual(old_priced().medical_reserve, {})

    def test_the_guardrail_is_planned_on_the_plan_priced_at_its_entered_rate(self) -> None:
        """The opening balances a flexible path is held to are those of the v1.7.0 route's base plan, by hex."""
        base = old_priced()
        expected = base.planned_openings(base.run(base.baseline_returns))
        self.assertEqual([float(value).hex() for value in planned_openings()], [float(value).hex() for value in expected])

    def test_a_path_at_the_entered_prices_is_priced_like_any_other(self) -> None:
        """On the v1.7.0 route the entered rate goes through ``price_path`` too, as in its release run, and holds no reserve."""
        inputs = entered()
        spec = {spec.code: spec for spec in example_specs()}[2011]
        model = path_model(inputs, spec)
        assert isinstance(model, NativeAnnualModel)
        self.assertEqual((model.medical_floor, model.medical_reserve), (0, {}))
        plain = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
        self.assertEqual(model.periods, price_path(plain, spec.inflation, end_age=spec.end_age).periods)
        # The price index is the host power of the rate, not the saved cell's 15 digits.
        self.assertEqual([period.cpi for period in model.periods], [1.025 ** step for step in range(1, 61)])
        self.assertNotEqual([period.cpi for period in model.periods], [period.cpi for period in plain.periods])

    def test_a_fixed_path_ignores_the_guardrail_and_a_flexible_one_needs_openings(self) -> None:
        """Paths 1 and 1001 share returns; only 1001 cuts, and it is refused without the base plan's openings."""
        inputs, planned = entered(), planned_openings()
        base = old_priced()
        fixed, flexible = example_specs()[402], example_specs()[1402]
        self.assertEqual(outcome(run_path(inputs, fixed, planned)), outcome(base.run(fixed.returns)))
        self.assertEqual(outcome(run_path(inputs, flexible, planned)), outcome(base.run(
            fixed.returns, guardrail=Guardrail(*inputs.risk.guardrail), planned_openings=planned)))
        self.assertGreater(outcome(run_path(inputs, flexible, planned))[2], 0)
        self.assertEqual(outcome(run_path(inputs, fixed, None))[2], 0)
        with self.assertRaises(ValueError):
            run_path(inputs, flexible, None)
        for wrong in (replace(fixed, inflation=fixed.inflation[:-1]), replace(fixed, end_age=96)):
            with self.assertRaises(ValueError):
                run_path(inputs, wrong, None)

    def test_a_reserve_path_never_changes_the_model_other_paths_share(self) -> None:
        """After 2206 runs, a path at the base prices still runs with no reserve."""
        inputs = entered()
        specs = {spec.code: spec for spec in example_specs()}
        with Asked() as facts:
            before = outcome(run_path(inputs, specs[2011], None))
            self.same(outcome(run_path(inputs, specs[2206], None)), STRESSES[2206])
            self.assertEqual(outcome(run_path(inputs, specs[2011], None)), before)
        self.same(before, STRESSES[2011])
        self.assertNotEqual(STRESSES[2206][1], STRESSES[2011][1])
        # One plan to age 95 serves all three runs.
        self.assertEqual(facts.asked, [95])

    def test_long_term_care_stays_outside_the_reserve(self) -> None:
        """With care costs from age 85, 2206 and 2207 give the v1.7.0 route's results, on saved cells and on facts."""
        inputs = entered()
        specs = {spec.code: spec for spec in example_specs()}
        self.assertEqual(sum(cost == CARE_COST for _, cost in old_priced(floor=1, plan=care_plan()).medical_reserve.values()), 11)
        with Asked(care=True) as facts:
            cared = facts.plan_facts(inputs, end_age=95)
            self.assertEqual(sum(year.long_term_care > 0 for year in cared.years), 11)
            for code, expected in CARE_STRESSES.items():
                with self.subTest(code=code):
                    self.assertNotEqual(expected, STRESSES[code])
                    priced = old_priced(floor=specs[code].medical_floor, plan=care_plan())
                    self.same(outcome(priced.run(priced.baseline_returns)), expected)
                    self.same(outcome(run_path(inputs, specs[code], None)), expected)
            repriced = old_priced(rate=.03, floor=18_000, plan=care_plan())
            self.same(outcome(repriced.run(repriced.baseline_returns)), CARE_AT_THREE_PERCENT)
            self.same(outcome(run_path(inputs, replace(specs[2206], inflation=(.03,) * 60), None)), CARE_AT_THREE_PERCENT)

    def test_a_reserve_needs_a_price_for_every_year_after_work_ends(self) -> None:
        """A negative reserve and a year with no price are refused."""
        priced = NativeAnnualModel.from_facts(entered(), plan_facts(entered()))
        assert isinstance(priced, NativeAnnualModel)
        with self.assertRaises(ValueError):
            priced.hold_medical_reserve(-1, {})
        priced.hold_medical_reserve(18_000, {})
        with self.assertRaises(ValueError):
            priced.run(priced.baseline_returns)


class GuardrailTests(TestCase):
    """The flexible paths cut spending in the same years as v1.7.0."""

    def test_the_1000_flexible_paths_cut_in_the_recorded_years(self) -> None:
        """10,071 cut years in 483 trials, each at the recorded age, on the v1.7.0 model."""
        skip_elsewhere(self, 'guardrail cut digests', 1)
        _, inputs, _ = example()
        plan = old_plan()
        planned = plan.planned_openings(plan.run(plan.baseline_returns))
        guardrail = Guardrail(*inputs.risk.guardrail)
        digest, cut_years, cut_trials = sha256(), 0, 0
        for spec in example_specs()[1000:2000]:
            path = plan.run(spec.returns, guardrail=guardrail, planned_openings=planned)
            ages = [year.age for year in path.years if year.real_cut > 0]
            cut_years += len(ages)
            cut_trials += bool(ages)
            digest.update(f'{spec.code - 1000}:{",".join(map(str, ages))}\n'.encode())
        self.assertEqual((digest.hexdigest(), cut_years, cut_trials), CUTS)
        COMPARED['cut_years'], COMPARED['cut_trials'] = cut_years, cut_trials

    def test_a_cut_is_the_flexible_share_of_living_costs_when_the_balance_is_behind_plan(self) -> None:
        """Retired and under the trigger: living costs times the flexible share times the cut; otherwise nothing."""
        _, inputs, _ = example()
        guardrail = Guardrail(*inputs.risk.guardrail)
        self.assertEqual(inputs.risk.guardrail, (.8, .15, .3))
        self.assertEqual(guardrail.reduction(True, 79, 100, 1000), 1000 * .3 * .15)
        self.assertEqual(guardrail.reduction(True, 80, 100, 1000), 0)
        self.assertEqual(guardrail.reduction(False, 79, 100, 1000), 0)
