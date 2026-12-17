"""Hold the release run's capture to the v1.7.0 route over facts from the plan's entered inputs.

Invariants:

1. A capture stores one row for each path of ``market.path_specs``, in code order, and each
   row holds what ``run_path`` gives for that path.
2. Stresses 2203, 2204 and 2205 run to ages 100 and 105 from a plan that ends at 95: no
   second recalculated workbook is read.
3. The tape fingerprints are those of the specifications' returns and of the price factors
   each path's ledger ran on: the facts' ``compound`` rule, one source for both.
4. A funding ledger opens with the workbook's own opening row: its year, age and balances.
5. A capture ends at the plan's own last age and nowhere else.
6. The guardrail's base is the plan priced at its entered rate. As the engine is, that is the
   plan itself, by hex. With the v1.7.0 arithmetic and price route put back
   (``v170_precision.reapplied``) it equals the v1.7.0 route on saved cells by hex.

No test starts LibreOffice.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from typing import Any
from unittest import TestCase

import native_bootstrap
import saved_ledger
import v170_precision
import native_capture as trial
import native_funding_paths as funding_paths
from baseline_diff import ROOT
from native_bootstrap import MarketTapeReceipt, RunSettings, build_captures
from risk_engine.facts import assumptions, compound
from risk_engine.market import path_model, path_specs, run_path
from risk_engine.native_annual import NativeAnnualModel
from v170_price_path import price_path
from risk_engine.scenario import load_state_runtime_scenario

WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
PAIRS = 3
SETTINGS = RunSettings(PAIRS, 2026, 1.0, False, .015, .5, -.02, .10)
LAST_AGES = {2203: 100, 2204: 105, 2205: 105}


@cache
def plan() -> NativeAnnualModel:
    """Load the shipped example, which ends at age 95."""
    return NativeAnnualModel(load_state_runtime_scenario(WORKBOOK))


@cache
def captured() -> tuple[dict[str, dict[str, Any]], MarketTapeReceipt]:
    """Capture a run of three pairs once."""
    tape = MarketTapeReceipt()
    return build_captures(plan(), SETTINGS, 95, 'context', 0, progress=None, tape=tape), tape


class CaptureTests(TestCase):
    """What a capture stores for each path."""

    def test_each_row_holds_its_path_run_from_entered_inputs(self) -> None:
        """39 rows in code order, each with the first shortfall age, ending balance and last age of its path."""
        rows = captured()[0][trial.SHEET]
        inputs = native_bootstrap._run_inputs(plan(), SETTINGS)
        specs = tuple(path_specs(inputs, assumptions(inputs), pairs=PAIRS))
        planned = native_bootstrap.planned_openings(inputs, plan())
        last_age = trial.ANNUAL_FIRST - 1
        self.assertEqual(len(specs), 2 * PAIRS + 33)
        for index, spec in enumerate(specs):
            with self.subTest(code=spec.code):
                row = trial.FIRST + index
                path = run_path(inputs, spec, planned if spec.flexible else None)
                self.assertEqual(rows[f'A{row}'], spec.code)
                self.assertEqual(rows.get(f'E{row}'), path.first_failure_age)
                self.assertEqual(rows[f'G{row}'], path.ending_balance_real)
                self.assertEqual(rows[f'{trial.L(last_age)}{row}'], LAST_AGES.get(spec.code, 95))
        self.assertEqual(plan().ages[-1], 95)

    def test_the_tapes_are_the_specifications_returns_and_the_prices_they_ran_on(self) -> None:
        """The fingerprints equal those of each path's returns and its priced model's price factors."""
        inputs = native_bootstrap._run_inputs(plan(), SETTINGS)
        expected = MarketTapeReceipt()
        for index, spec in enumerate(path_specs(inputs, assumptions(inputs), pairs=PAIRS)):
            prices = tuple((period.sheet.year, period.cpi) for period in path_model(inputs, spec).periods)
            expected.record(index, spec.code, prices, spec.returns)
            self.assertEqual(prices[0], (2027, 1 + spec.inflation[0]))
            if len(set(spec.inflation)) == 1:
                self.assertEqual([cpi for _, cpi in prices],
                                 [compound(1 + spec.inflation[0], step) for step in range(1, len(prices) + 1)])
        count = 2 * PAIRS + 33
        self.assertEqual(captured()[1].fingerprints(count), expected.fingerprints(count))

    def test_the_guardrail_base_is_the_v170_routes_priced_plan(self) -> None:
        """The planned opening balances equal, by hex, those of ``price_path`` on the workbook's saved cells."""
        inputs = native_bootstrap._run_inputs(plan(), SETTINGS)
        # A saved cell held 15 digits and the facts are at full precision: by hex with the v1.7.0 arithmetic put back.
        # The v1.7.0 route ran the v1.7.0 brokerage income rule, so H2 is put back for both sides.
        with v170_precision.reapplied():
            old = saved_ledger.SavedModel(load_state_runtime_scenario(WORKBOOK))
            priced = price_path(old, (old.inputs[14],) * len(old.periods), end_age=95)
            expected = priced.planned_openings(priced.run(priced.baseline_returns))
            as_v170 = NativeAnnualModel(load_state_runtime_scenario(WORKBOOK))
            self.assertEqual([float(value).hex() for value in native_bootstrap.planned_openings(inputs, as_v170)],
                             [float(value).hex() for value in expected])
        found = native_bootstrap.planned_openings(inputs, plan())
        self.assertNotEqual([float(value).hex() for value in found], [float(value).hex() for value in expected])
        # One fact source: the plan priced at its entered rate is the plan itself.
        unpriced = plan().planned_openings(plan().run(plan().baseline_returns))
        self.assertEqual([float(value).hex() for value in found], [float(value).hex() for value in unpriced])

    def test_the_run_settings_reach_the_paths(self) -> None:
        """The seed, pairs and inflation variation of the run are the ones the paths are drawn with."""
        varied = replace(SETTINGS, seed=7, vary_inflation=True)
        risk = native_bootstrap._run_inputs(plan(), varied).risk
        self.assertEqual((risk.pairs, risk.seed, risk.volatility, risk.vary_inflation, risk.inflation_sd,
                          risk.persistence, risk.inflation_lower, risk.inflation_upper),
                         (PAIRS, 7, 1.0, True, .015, .5, -.02, .10))
        rows = build_captures(plan(), replace(varied, count=1), 95, 'context', 0, progress=None)[trial.SHEET]
        self.assertNotEqual(rows[f'G{trial.FIRST}'], captured()[0][trial.SHEET][f'G{trial.FIRST}'])

    def test_a_funding_ledger_opens_with_the_workbooks_opening_row(self) -> None:
        """The opening year computed from entered inputs equals the saved opening row, amount for amount."""
        saved = load_state_runtime_scenario(WORKBOOK)
        expected = native_bootstrap._funding_year(saved.opening_projection, saved.opening_cash, saved.opening_health, 0)
        opening = native_bootstrap._opening_year(plan())
        self.assertEqual(opening, expected)
        self.assertEqual(len(opening), funding_paths.FIELD_COUNT)
        self.assertGreater(sum(amount != 0 for amount in opening), 5)
        ledger = captured()[0][funding_paths.DATA_SHEET]
        self.assertEqual(len({address for address in ledger if address.endswith(str(funding_paths.FIRST_ROW))}),
                         3 + funding_paths.FIELD_COUNT * 61 + 1)

    def test_a_capture_ends_at_the_plans_last_age(self) -> None:
        """Another last age is refused: longer calendars come from the paths, not from the plan."""
        with self.assertRaisesRegex(ValueError, 'last age'):
            build_captures(plan(), SETTINGS, 105, 'context', 0, progress=None)
