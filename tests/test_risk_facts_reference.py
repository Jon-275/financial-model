"""The engine's facts, at full precision, equal facts priced by hand in ``tests/reference/facts.py``.

The reference imports nothing from the planner. Each reference household is one of the
recorded fictional households: its typed values are first compared with the entered inputs
the loader reads, then three years of facts are compared within one part in a billion.
"""

from __future__ import annotations

import importlib.util
import sys
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from unittest import TestCase

import python_baseline as baseline
import saved_ledger
import v170_precision
from risk_engine import facts
from risk_engine.plan_inputs import PlanInputs

TOLERANCE = 1e-9
RECORDED = {'working couple': 'mo-joint', 'retired couple': 'x-or-joint-retry'}
# Reference field -> Inputs row of the selected scenario.
ROWS = {'opening_year': 130, 'age': 8, 'spouse_age': 9, 'retirement_age': 10, 'inflation': 14, 'medical_inflation': 132,
        'salary': 12, 'wage_growth': 13, 'primary_pay_share': 126, 'deferral': 32, 'employer_match': 33, 'roth_saving': 35,
        'working_spending': 36, 'retired_spending': 37, 'budget_before_65': 42, 'budget_from_65': 43, 'benefit': 44,
        'claim_age': 45}
# Reference fact -> engine fact.
FACTS = {'price_index': 'cpi', 'wages': 'wages', 'primary_wages': 'primary_wages', 'spouse_wages': 'spouse_wages',
         'deferral': 'deferral', 'employer_match': 'match', 'roth_target': 'roth_target',
         'social_security': 'social_security', 'core_spending': 'core_spending', 'cash_income': 'cash_income'}
YEARS = (1, 2, 3)


def reference() -> ModuleType:
    """Load the hand formulas by path; the reference folder is not on the import path."""
    spec = importlib.util.spec_from_file_location('reference_facts', Path(__file__).parent / 'reference' / 'facts.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ReferenceFactTests(TestCase):
    """Two households, three years, ten facts each, plus the calendar and the healthcare budget."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the hand formulas and each household's entered inputs."""
        cls.hand = reference()
        cls.inputs: dict[str, PlanInputs] = {
            name: saved_ledger.plan_inputs(baseline.read(recorded)) for name, recorded in RECORDED.items()}

    def test_the_reference_households_are_the_recorded_ones(self) -> None:
        """Every typed value equals the entered input, and the formulas' conditions hold."""
        for name, household in self.hand.HOUSEHOLDS.items():
            values = self.inputs[name].values
            for field, row in ROWS.items():
                self.assertEqual(Fraction(str(values[row])), Fraction(getattr(household, field)), (name, field))
            # Outside the hand formulas: detailed healthcare, fixed spending, other and exempt income, care, one-offs.
            self.assertEqual([values[row] for row in (101, 38, 52, 46, 59, 34)], [0] * 6, name)
            self.assertEqual(dict(self.inputs[name].one_offs), {}, name)
            self.assertGreater(float(values[54] or 0), household.age + max(YEARS), name)
            # With one earner the pay split is not used: such a household must have no pay to split.
            self.assertTrue(values[11] == 2 or household.salary == 0, name)

    def test_three_years_of_facts_equal_the_hand_figures(self) -> None:
        """Unrounded engine facts are within one part in a billion of the exact fractions."""
        compared = 0
        for name, household in self.hand.HOUSEHOLDS.items():
            plan = facts.plan_facts(self.inputs[name])
            for step in YEARS:
                by_hand, found = self.hand.year(household, step), plan.years[step - 1]
                self.assertEqual((found.year, found.age, found.spouse_age, found.working),
                                 (by_hand.year, by_hand.age, by_hand.spouse_age, by_hand.working), (name, step))
                pairs = [(float(getattr(by_hand, mine)), getattr(found, theirs), mine) for mine, theirs in FACTS.items()]
                pairs.append((float(by_hand.healthcare), 0 if found.working else found.medical, 'healthcare'))
                for expected, actual, fact in pairs:
                    compared += 1
                    self.assertLessEqual(abs(actual - expected), TOLERANCE * max(1.0, abs(expected)), (name, step, fact))
        self.assertEqual(compared, 2 * 3 * 11)

    def test_saved_precision_facts_stay_within_the_same_bound(self) -> None:
        """The facts a v1.7.0 workbook saved differ from the hand figures only in the last digits."""
        for name, household in self.hand.HOUSEHOLDS.items():
            with v170_precision.reapplied():
                plan = facts.plan_facts(self.inputs[name])
            for step in YEARS:
                by_hand, found = self.hand.year(household, step), plan.years[step - 1]
                for mine, theirs in FACTS.items():
                    expected = float(getattr(by_hand, mine))
                    self.assertLessEqual(abs(getattr(found, theirs) - expected), TOLERANCE * max(1.0, abs(expected)))

    def test_a_wrong_engine_fact_is_caught(self) -> None:
        """A hand figure one dollar away from the engine's is outside the bound."""
        household = self.hand.HOUSEHOLDS['working couple']
        found = facts.plan_facts(self.inputs['working couple']).years[0]
        expected = float(self.hand.year(household, 1).wages) + 1
        self.assertGreater(abs(found.wages - expected), TOLERANCE * expected)
