"""Facts computed from entered inputs equal the cells a recalculated v1.7.0 workbook saved.

Every household's inputs are read from the tracked workbook's formula view with the record's
entered values laid over it. The tracked file was never recalculated for those values: its
own calculated cells are the Example plan's. The comparison is by hex, for every cell the
v1.7.0 engine read, for all 52 households of the frozen record.

A saved cell holds 15 significant digits and the engine computes at full precision, so each
comparison with a saved cell or with the v1.7.0 record runs with the v1.7.0 arithmetic put
back (``v170_precision.reapplied``): the engine's value, rounded as its cell was saved, is
the cell. ``test_risk_precision_moves`` counts what the engine gives without it.
"""

from __future__ import annotations

import h2_undone
import json
import math
from collections import Counter
from contextlib import nullcontext
from dataclasses import fields, replace
from functools import cache
from pathlib import Path
from typing import Any
from unittest import TestCase, mock

import python_baseline as baseline
import saved_ledger
import test_python_baseline as gate
import v170_precision
from risk_engine import facts
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.plan_inputs import PlanInputs

PINNED = Path(__file__).parent / 'golden' / 'facts_reconciliation.json'
CONSUMED_FACT_CELLS = 55_097


@cache
def record(name: str) -> Any:
    """Read one household's frozen record once."""
    return baseline.read(name)


@cache
def inputs_of(name: str) -> PlanInputs:
    """Load one household's entered inputs from the tracked, never recalculated workbook."""
    return saved_ledger.plan_inputs(record(name))


@cache
def saved_model_of(name: str) -> NativeAnnualModel:
    """Build one household's model with the v1.7.0 arithmetic put back: its facts are the saved cells."""
    inputs = inputs_of(name)
    with v170_precision.reapplied():
        return NativeAnnualModel.from_facts(inputs, facts.plan_facts(inputs))


@v170_precision.reapplied()
def reconcile(name: str) -> tuple[Counter[str], list[str]]:
    """Compare every saved cell of one household with its computed value, rounded as saved; count by field, name each mismatch."""
    stored, inputs = record(name), inputs_of(name)
    counts: Counter[str] = Counter()
    wrong: list[str] = []

    def compare(field: str, where: str, computed: object, saved: object) -> None:
        """Count one comparison and name it when the two differ."""
        counts[field] += 1
        if not saved_ledger.same(computed, saved):
            wrong.append(f'{name} {where}: computed {computed!r}, saved {saved!r}')

    rows = facts.input_rows(inputs)
    for row, saved in saved_ledger.calculated_inputs(stored):
        if row in saved_ledger.GATE_ROWS:
            counts['not computed: Inputs validation result'] += 1
        else:
            compare('Inputs calculated rows', f'Inputs row {row}', rows.get(row), saved)
    tax = facts.law_cells(inputs)
    for place, saved in saved_ledger.tax_formulas(stored):
        compare('Tax_Tables formula cells', f'Tax_Tables!{place}', tax.get(place), saved)
    opening, years = facts.saved_rows(inputs)
    for sheet, column, saved in saved_ledger.opening_cells(stored):
        compare(f'opening {sheet}!{column}', f'opening {sheet}!{column}', opening.get((sheet, column)), saved)
    simple_budget = inputs.values[101] == 0
    for sheet, column, position, saved in saved_ledger.year_cells(stored):
        if simple_budget and (sheet, column) in saved_ledger.SURCHARGE_CELLS:
            continue
        compare(f'{sheet}!{column}', f'{sheet}!{column} year {position + 1}', years[position].get((sheet, column)), saved)
    if simple_budget:
        surcharge, budget = (stored['facts']['years']['Healthcare'][column] for column in 'LP')
        plan = facts.plan_facts(inputs)
        periods = saved_model_of(name).periods
        for position, year in enumerate(plan.years):
            # The budget cell held the surcharge, a result of the year's income two years back.
            saved_l, saved_p = float(baseline.uncell(surcharge[position])), float(baseline.uncell(budget[position]))
            tiers = v170_precision.saved_budget_by_tier(inputs, year)
            used = saved_p - saved_l
            if tiers is None:
                compare('Healthcare!L (simple budget, no surcharge)', f'Healthcare!L year {position + 1}', 0.0, saved_l)
                compare('Healthcare!P (simple budget, no surcharge)', f'Healthcare!P year {position + 1}',
                        years[position]['Healthcare', 'P'], saved_p)
            else:
                counts['Healthcare!L and P (simple budget, by surcharge tier)'] += 2
                if (used, saved_l) not in tiers:
                    wrong.append(f'{name} Healthcare!L, P year {position + 1}: {saved_l!r}, {saved_p!r} fit no tier')
                if float(periods[position].medical).hex() != used.hex():
                    wrong.append(f'{name} year {position + 1}: the model costs {periods[position].medical!r}, '
                                 f'v1.7.0 read {used!r}')
    return counts, wrong


def reconciliation() -> dict[str, Any]:
    """Reconcile all 52 households and describe the result in the pinned form."""
    counts: Counter[str] = Counter()
    wrong: list[str] = []
    households = baseline.households()
    for household in households:
        found, named = reconcile(household.name)
        counts.update(found)
        wrong.extend(named)
    compared = {field: count for field, count in sorted(counts.items()) if not field.startswith('not computed')}
    facts_compared = sum(count for field, count in compared.items()
                         if not field.startswith(('Inputs', 'Tax_Tables')))
    return {
        'households': len(households), 'comparison': 'hex equality of the 64-bit number, or equal text',
        'compared': compared, 'compared_cells': sum(compared.values()), 'consumed_fact_cells': facts_compared,
        'not_computed': {field.partition(': ')[2]: count for field, count in counts.items()
                         if field.startswith('not computed')},
        'mismatches': len(wrong), 'mismatched_cells': wrong,
    }


class ReconciliationTests(TestCase):
    """Every cell the v1.7.0 engine read is recomputed from entered inputs, to the last bit."""

    maxDiff = None

    def test_every_saved_cell_of_the_52_households_is_reproduced_by_hex(self) -> None:
        """No cell differs, every consumed fact cell is compared, and the counts are the pinned ones."""
        found = reconciliation()
        print(f"\nfacts reconciliation: {found['compared_cells']} cells compared for {found['households']} households, "
              f"{found['consumed_fact_cells']} of them consumed fact cells, {found['mismatches']} mismatches, "
              f"{sum(found['not_computed'].values())} validation results not computed")
        self.assertEqual(found['mismatched_cells'], [])
        self.assertEqual(found['consumed_fact_cells'], CONSUMED_FACT_CELLS)
        self.assertEqual(found['consumed_fact_cells'], sum(baseline.counts(record(h.name))['fact_cells']
                                                          for h in baseline.households()))
        self.assertEqual(found, json.loads(PINNED.read_text()))

    def test_a_fact_without_its_saved_rounding_is_caught(self) -> None:
        """Computing at full precision moves cells in the last place, and the comparison names them."""
        saved_model_of('audit-age-67')
        with mock.patch.object(v170_precision, 'saved_precision', float):
            _, wrong = reconcile('audit-age-67')
        self.assertTrue(wrong)

    def test_a_changed_entered_value_is_caught(self) -> None:
        """One more dollar of Social Security is named in the benefit cells."""
        name = 'audit-age-67'
        inputs = inputs_of(name)
        changed = replace(inputs, values={**inputs.values, 44: float(inputs.values[44] or 0) + 1})
        with mock.patch.object(saved_ledger, 'plan_inputs', return_value=changed):
            inputs_of.cache_clear()
            try:
                _, wrong = reconcile(name)
            finally:
                inputs_of.cache_clear()
        self.assertTrue(any('Projection!N' in line for line in wrong), wrong[:3])


class LedgerTests(TestCase):
    """A model built from computed facts, rounded as saved, prices the plan as the model built from saved cells did."""

    def test_the_ledger_and_funding_of_the_52_households_are_reproduced_by_hex(self) -> None:
        """The recorded ledger, results and funding traces come back from facts alone, rounded as saved."""
        for household in baseline.households():
            stored = record(household.name)
            # The model holds the saved facts; the run puts back the v1.7.0 brokerage income rule too.
            with h2_undone.undone():
                ledger, funding = baseline.computed(saved_model_of(household.name))
            found = gate.differences(stored['ledger'], ledger, 'ledger') + gate.differences(stored['funding'], funding, 'funding')
            self.assertEqual(found, [], household.name)

    def test_the_2000_market_endings_of_the_example_are_reproduced(self) -> None:
        """The Example plan's market trials end where the record says, on a model built from facts."""
        stored = record(baseline.EXAMPLE)
        with h2_undone.undone():
            found = baseline.market(saved_model_of(baseline.EXAMPLE), stored['risk_settings'])
        self.assertEqual((found['endings'], found['fixed_failed'], found['flexible_failed']), (2000, 4, 1))
        if baseline.machine() != stored['market']['machine']:
            self.skipTest(f'2000 market endings not compared by hex: they were recorded on {stored["market"]["machine"]} '
                          f'and depend on the host power function and exponential. The failed counts above were '
                          f'compared, and test_baseline_diff compares the endings to the cent.')
        self.assertEqual({'machine': baseline.machine(), **found}, stored['market'])

    def test_the_periods_equal_the_saved_cell_periods(self) -> None:
        """Each year's period is the one the v1.7.0 model built, field by field, but for the saved row itself."""
        for name in ('ca-joint', 'audit-age-67', 'x-ca-single-high-conv'):
            old, new = saved_ledger.model(record(name)), saved_model_of(name)
            with v170_precision.reapplied():
                years = facts.plan_facts(inputs_of(name)).years
            self.assertEqual(len(old.periods), len(new.periods))
            for before, after, year in zip(old.periods, new.periods, years, strict=True):
                for field in fields(before):
                    if field.name not in ('sheet', 'medical', 'qualified_medical'):
                        self.assertEqual(getattr(before, field.name), getattr(after, field.name), (name, field.name))
                self.assertEqual(before.sheet.year, after.sheet.year)
                # The three amounts the v1.7.0 ``price_path`` read by their v1.7.0 cell are facts of the year; no other cell is held.
                self.assertEqual((before.sheet.projection['BT'], before.sheet.projection['BU'], before.sheet.health['K']),
                                 (year.primary_wages, year.spouse_wages, year.long_term_care))
                self.assertEqual((after.sheet.projection, after.sheet.cash, after.sheet.health, after.sheet.roth),
                                 ({'BT': year.primary_wages, 'BU': year.spouse_wages}, {}, {'K': year.long_term_care}, {}))


class FactTests(TestCase):
    """What the facts are, apart from their agreement with a saved workbook."""

    def setUp(self) -> None:
        """Use the Example plan and a detailed-healthcare audit household."""
        self.inputs = inputs_of(baseline.EXAMPLE)
        self.plan = facts.plan_facts(self.inputs)

    def test_the_same_inputs_give_the_same_facts(self) -> None:
        """Facts depend on nothing but their arguments."""
        self.assertEqual(self.plan, facts.plan_facts(self.inputs))

    def test_a_path_that_repeats_the_entered_rate_is_the_base_plan(self) -> None:
        """Naming the entered inflation rate for every year changes nothing."""
        rate = float(self.inputs.values[14] or 0)
        self.assertEqual(facts.plan_facts(self.inputs, (rate,) * len(self.plan.years)), self.plan)

    def test_an_inflation_path_must_cover_the_plan(self) -> None:
        """A path of the wrong length, or a rate of -100% or less, is refused."""
        with self.assertRaises(ValueError):
            facts.plan_facts(self.inputs, (0.02,))
        with self.assertRaises(ValueError):
            facts.plan_facts(self.inputs, (-1.0,) * len(self.plan.years))

    def test_an_inflation_rate_that_is_not_finite_is_refused(self) -> None:
        """Infinity and NaN are refused with the message the VBA engine gives for them."""
        for rate in (float('inf'), float('-inf'), float('nan')):
            with self.subTest(rate=rate), self.assertRaisesRegex(
                    ValueError, r'^Each inflation rate must be finite and greater than -100%\.$'):
                facts.plan_facts(self.inputs, (0.02,) * (len(self.plan.years) - 1) + (rate,))

    def test_an_entered_rate_that_is_not_finite_or_not_above_minus_100_percent_is_refused(self) -> None:
        """The entered rate is refused on its own path and on a price path, with the VBA engine's reason.

        Before the refusal an entered rate of -100% on a price path divided by zero, and an
        entered rate of infinity or NaN on a price path gave facts.
        """
        count = len(self.plan.years)
        path = tuple(0.02 + 0.01 * (position % 3) for position in range(count))
        for rate in (-1, -1.0, -2.5, float('inf'), float('-inf'), float('nan')):
            entered = replace(self.inputs, values={**self.inputs.values, 14: rate})
            for rates in (None, path, (0.02,) * count):
                with self.subTest(rate=rate, path=rates is not None), self.assertRaisesRegex(
                        ValueError, r'^The entered inflation rate must be finite and greater than -100%\.$'):
                    facts.plan_facts(entered, rates)
        # The smallest rate above -100% is read: one plus it is not zero, so nothing divides by zero.
        least = replace(self.inputs, values={**self.inputs.values, 14: math.nextafter(-1.0, 0.0)})
        self.assertEqual(len(facts.plan_facts(least, path).years), count)

    def test_the_account_owner_must_be_the_primary_or_the_spouse(self) -> None:
        """Inputs row 97 is 1 or 2; anything else is refused, as the VBA engine refuses it.

        Before the refusal 3 was an ``IndexError``, 0 and -1 read the spouse and the primary
        through a negative index, and 1.5 read as 1.
        """
        for owner in (0, -1, -2, 3, 1.5, 2.5, float('nan')):
            with self.subTest(owner=owner), self.assertRaisesRegex(
                    ValueError, r'^The account owner must be the primary or the spouse\.$'):
                facts.plan_facts(replace(self.inputs, values={**self.inputs.values, 97: owner}))
        for owner in (1, 2):
            entered = replace(self.inputs, values={**self.inputs.values, 97: owner})
            self.assertEqual(facts.plan_facts(replace(entered, values={**entered.values, 97: float(owner)})),
                             facts.plan_facts(entered))

    def test_an_entered_coverage_choice_must_be_a_whole_number_from_0_to_4(self) -> None:
        """A negative or fractional choice is refused, as the VBA engine refuses it; a whole one in a float is read.

        Before the refusal -1 read as Marketplace (``COVERAGE[-1]``) and 2.5 as Other (``int``).
        """
        inputs = inputs_of('x-mo-joint-o2-conv-aca')

        def with_choice(choice: float) -> PlanInputs:
            """The household with the primary's entered coverage choice replaced."""
            return replace(inputs, values={**inputs.values, 102: choice})

        for choice in (-1, -5, 2.5, 0.5, 5, float('nan')):
            with self.subTest(choice=choice), self.assertRaisesRegex(
                    ValueError, r'^An entered coverage choice must be a whole number from 0 to 4\.$'):
                facts.plan_facts(with_choice(choice))
        self.assertEqual(facts.plan_facts(with_choice(2.0)), facts.plan_facts(with_choice(2)))
        self.assertEqual(facts.plan_facts(with_choice(-0.0)), facts.plan_facts(with_choice(0)))

    def test_higher_inflation_raises_prices_and_not_ages(self) -> None:
        """A varying path moves the price index and the amounts priced with it; the calendar stays."""
        count = len(self.plan.years)
        path = tuple(0.02 + 0.01 * (position % 3) for position in range(count))
        moved = facts.plan_facts(self.inputs, path)
        index = 1.0
        for base, year, rate in zip(self.plan.years, moved.years, path):
            index *= 1 + rate
            self.assertEqual((year.year, year.age, year.working), (base.year, base.age, base.working))
            self.assertAlmostEqual(year.cpi / index, 1, places=12)

    def test_the_oracle_rounds_only_the_entered_rate_as_a_saved_cell(self) -> None:
        """v1.7.0 had saved cells at the entered rate only: on another path the oracle rounds no year."""
        count = len(self.plan.years)
        for path in ((.04,) * count, tuple(0.02 + 0.01 * (position % 3) for position in range(count))):
            with v170_precision.reapplied():
                rows, rounded = facts.saved_rows(self.inputs, path), facts.plan_facts(self.inputs, path).years
            # The same power and sum without the rounding: the rounding is all that may differ.
            with v170_precision.one_rule_undone():
                unrounded, exact = facts.saved_rows(self.inputs, path), facts.plan_facts(self.inputs, path).years
            self.assertEqual(rows[1], unrounded[1])
            self.assertEqual([(year.cpi, year.wages, year.core_spending, year.medical) for year in rounded],
                             [(year.cpi, year.wages, year.core_spending, year.medical) for year in exact])
        with v170_precision.reapplied():
            rows = facts.saved_rows(self.inputs)
        with v170_precision.one_rule_undone():
            self.assertNotEqual(rows, facts.saved_rows(self.inputs))

    def test_an_opening_roth_balance_goes_where_its_type_says_and_nowhere_otherwise(self) -> None:
        """Type 1 is a Roth IRA with its contribution basis, type 2 a workplace Roth; any other type is zero, as in the workbook."""
        def placed(kind: int) -> tuple[float, float, float]:
            """Return the Roth IRA balance, the workplace Roth balance and the basis for an opening Roth type."""
            values = {**self.inputs.values, 27: 80_000, 28: kind, 30: 30_000}
            opening, _ = facts.saved_rows(replace(self.inputs, values=values))
            both = [sum(float(opening['Roth_Access', column]) for column in pair) for pair in (('AI', 'AJ'), ('AK', 'AL'), ('AC', 'AD'))]
            return both[0], both[1], both[2]

        self.assertEqual(placed(1), (80_000, 0, 30_000))
        self.assertEqual(placed(2), (0, 80_000, 0))
        for other in (0, 3):
            self.assertEqual(placed(other), (0, 0, 0), other)

    def test_a_later_end_age_adds_years_and_keeps_the_earlier_ones(self) -> None:
        """A longer calendar starts with the same years; no second recalculation is needed."""
        last = self.plan.years[-1].age
        longer = facts.plan_facts(self.inputs, end_age=last + 5)
        self.assertEqual(len(longer.years), len(self.plan.years) + 5)
        self.assertEqual(longer.years[:len(self.plan.years)], self.plan.years)
        self.assertEqual(longer.assumptions.years, self.plan.assumptions.years + 5)
        self.assertEqual(longer.years[-1].age, last + 5)

    def test_spending_and_pay_add_up(self) -> None:
        """Fixed and flexible spending make core spending; the two people's pay makes household pay."""
        for name in ('ca-joint', 'audit-age-67', baseline.EXAMPLE):
            for arithmetic in (nullcontext, v170_precision.reapplied):
                with arithmetic():
                    years = facts.plan_facts(inputs_of(name)).years
                for year in years:
                    self.assertEqual(year.fixed_spending + year.flexible_base, year.core_spending)
                    self.assertGreaterEqual(year.flexible_base, 0)
                    self.assertAlmostEqual(year.primary_wages + year.spouse_wages, year.wages, places=6)
                    self.assertEqual(year.owner_age, (year.age, year.spouse_age)[int(inputs_of(name).values[97] or 1) - 1])

    def test_facts_differ_from_saved_ones_only_in_the_last_digits(self) -> None:
        """Without the saved rounding every amount stays within one part in 10**13, and some move."""
        moved = 0
        with v170_precision.reapplied():
            as_saved = facts.plan_facts(self.inputs)
        for saved, exact in zip(as_saved.years, self.plan.years):
            for field in fields(saved):
                before, after = getattr(saved, field.name), getattr(exact, field.name)
                if isinstance(before, float) and before != after:
                    moved += 1
                    self.assertLess(abs(before - after), 1e-13 * max(1.0, abs(before)), field.name)
        self.assertGreater(moved, 0)

    def test_the_tax_table_is_computed_not_read(self) -> None:
        """The 44 formula cells of the tax tables come from their literals."""
        tax = facts.law_cells(self.inputs)
        self.assertEqual(len(tax) - len(self.inputs.law), 44)
        self.assertEqual(tax['D6'], tax['B6'])
        self.assertEqual(tax['E89'], (float(tax['C89'] or 0) + float(tax['D89'] or 0)) * 12)

    def test_no_fact_depends_on_the_years_draw(self) -> None:
        """A simple-budget year's healthcare cost carries no Medicare surcharge: the model adds it."""
        name = 'audit-age-67'
        inputs = inputs_of(name)
        with v170_precision.reapplied():
            plan = facts.plan_facts(inputs)
        tiered = [year for year in plan.years if v170_precision.saved_budget_by_tier(inputs, year) is not None]
        self.assertTrue(tiered)
        self.assertEqual(v170_precision.tiers_of(inputs, facts.plan_facts(inputs).years), {})
        for year in tiered:
            costs = v170_precision.saved_budget_by_tier(inputs, year)
            assert costs is not None
            self.assertEqual(len(costs), 6)
            self.assertEqual(costs[0][1], 0)
            self.assertEqual(costs[0][0], year.medical)
            for cost, surcharge in costs:
                self.assertAlmostEqual(cost, year.medical, places=6)
                self.assertGreaterEqual(surcharge, 0)
