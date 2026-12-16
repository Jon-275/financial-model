"""Hold the engine to facts from entered inputs: no calculated cell of a saved workbook is read.

Two checks, neither starts LibreOffice.

The source check walks every module of ``tools/risk_engine`` and names each read of a saved
annual cell: an opening row, a saved sheet of a year, a scenario's saved rows, or a cell of
a row by its column. The only reads allowed are the workbook loader's own validation of a
recalculated file and ``reconcile``, which compares results with the saved rows. Each allowed
function is named with its count, so a new read fails even inside an allowed function.

The run check poisons every calculated cell a loaded scenario holds and requires the model
built from it to reproduce the frozen v1.7.0 record by hex. The source check cannot see a
read of a calculated ``Inputs`` row or tax table cell, which look like entered ones; the run
check does.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import replace
from decimal import localcontext
from pathlib import Path
from typing import Any
from unittest import TestCase

import python_baseline as baseline
import saved_ledger
import test_python_baseline as gate
from risk_engine.facts import plan_facts, scenario_inputs
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import Scenario, YearSnapshot

ENGINE = Path(__file__).resolve().parents[1] / 'tools' / 'risk_engine'
OPENING_ROWS = ('opening_projection', 'opening_cash', 'opening_health', 'opening_roth')
SAVED_SHEETS = ('projection', 'health')
# ``cash`` is also the funding request and ``roth`` the running Roth balances, so they count only on a saved row.
SHARED_SHEETS = ('cash', 'roth')
SAVED_ROW_NAMES = ('sheet', 'source', 'row', 'snapshot')
CELL_ROWS = ('projection', 'cash', 'health', 'roth', 'p', 'h', 'r')
LOADER_FUNCTIONS = ('_model_rows', '_validate_year', '_validate_irmaa_year')
# Module and function: the reads it may hold. Seven functions, 41 reads; nothing else may hold one.
ALLOWED: dict[tuple[str, str], int] = {
    # Compares results with the saved rows; computes nothing from them.
    ('annual', 'reconcile'): 5,
    # The loader: checks a recalculated file's saved rows against its inputs and keeps them for ``reconcile``.
    ('scenario', '_validate_year'): 5,
    ('scenario', '_validate_irmaa_year'): 5,
    ('scenario', '_model_rows'): 4,
    ('scenario', '_read'): 3,
    # The v1.7.0 price path, until the market paths stop calling it.
    ('native_annual', 'price_path'): 3,
    # Not saved cells: the engine's own audited results of a year, kept under the workbook's column letters.
    ('report', '_first_shortfall'): 16,
}
POISON = float('nan')


def _terminal(node: ast.expr) -> str | None:
    """Return the last name of ``a.b.c`` or ``c``."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None


def saved_reads(tree: ast.AST) -> Iterator[tuple[str, int, str]]:
    """Yield the function, line and kind of each saved-cell read in a module."""
    def walk(node: ast.AST, function: str) -> Iterator[tuple[str, int, str]]:
        """Visit one node inside the named function."""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            if node.attr in OPENING_ROWS:
                yield function, node.lineno, f'opening row .{node.attr}'
            elif node.attr in SAVED_SHEETS or node.attr in SHARED_SHEETS and _terminal(node.value) in SAVED_ROW_NAMES:
                yield function, node.lineno, f'saved sheet .{node.attr}'
            elif node.attr == 'years' and _terminal(node.value) == 'scenario':
                yield function, node.lineno, 'saved rows scenario.years'
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            if isinstance(node.value, ast.Name) and node.value.id in CELL_ROWS:
                yield function, node.lineno, f'saved cell {node.value.id}[...]'
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in LOADER_FUNCTIONS:
            yield function, node.lineno, f'saved row loader {node.id}'
        for child in ast.iter_child_nodes(node):
            yield from walk(child, function)

    yield from walk(tree, '<module>')


def engine_reads() -> dict[tuple[str, str], list[str]]:
    """Name every saved-cell read in the engine's modules, by module and function."""
    found: dict[tuple[str, str], list[str]] = {}
    for path in sorted(ENGINE.glob('*.py')):
        for function, line, kind in saved_reads(ast.parse(path.read_text(), str(path))):
            found.setdefault((path.stem, function), []).append(f'{path.name}:{line} {kind}')
    return found


class _Poisoned(Mapping[str, Any]):
    """A saved row that fails the test when any cell of it is read."""

    def __getitem__(self, key: str) -> Any:
        """Refuse the read."""
        raise AssertionError(f'The engine read saved cell {key}.')

    def __iter__(self) -> Iterator[str]:
        """Refuse a walk of the row."""
        raise AssertionError('The engine walked a saved row.')

    def __len__(self) -> int:
        """Refuse to size the row."""
        raise AssertionError('The engine sized a saved row.')


def poisoned(scenario: Scenario) -> Scenario:
    """Replace every calculated cell a scenario holds with one that cannot be used."""
    plan = scenario_inputs(scenario)
    row: Mapping[str, Any] = _Poisoned()
    inputs = {key: value if key in plan.values else POISON for key, value in scenario.inputs.items()}
    tax = {place: value if place in plan.law else POISON for place, value in scenario.tax.items()}
    years = tuple(YearSnapshot(year.row, year.year, row, row, row, row) for year in scenario.years)
    return replace(scenario, inputs=inputs, tax=tax, years=years, opening_projection=row, opening_cash=row,
                   opening_health=row, opening_roth=row)


class SourceTests(TestCase):
    """No engine module reads a saved annual cell outside the named functions."""

    def test_only_the_named_functions_read_saved_cells_and_no_more_than_counted(self) -> None:
        """Every read is in an allowed function, and each allowed function holds exactly its count."""
        found = engine_reads()
        unexpected = {place: reads for place, reads in found.items() if place not in ALLOWED}
        self.assertEqual(unexpected, {}, 'A saved cell is read outside the allowed functions.')
        self.assertEqual({place: len(reads) for place, reads in found.items()}, ALLOWED)
        print(f'\nsaved-cell reads: {sum(ALLOWED.values())} in {len(ALLOWED)} allowed functions '
              f'({", ".join(f"{module}.{function} {count}" for (module, function), count in ALLOWED.items())}); '
              f'0 elsewhere in {len(list(ENGINE.glob("*.py")))} modules')

    def test_the_check_sees_each_kind_of_read(self) -> None:
        """A seeded read of each kind is named, and the engine's own names for other things are not."""
        seeded = '''
def period(scenario, row):
    year = scenario.years[0]
    opening = scenario.opening_projection
    wages = row.projection["I"]
    care = year.sheet.health["K"]
    layer = row.roth["AC"] + row.cash["AB"]
    p = row.projection
    return p["AW"], _model_rows(scenario)
'''
        kinds = Counter(kind.split()[0] + ' ' + kind.split()[1] for _, _, kind in saved_reads(ast.parse(seeded)))
        self.assertEqual(kinds, {'saved rows': 1, 'opening row': 1, 'saved sheet': 5, 'saved cell': 1, 'saved row': 1})
        clean = '''
def advance(self, state, period, facts, first):
    return state.roth[0] + first.roth[1] + period.sheet.year + facts.years[0].cpi + period.cash_income + self.cash.order
'''
        self.assertEqual(list(saved_reads(ast.parse(clean))), [])


class RunTests(TestCase):
    """A model built from a loaded scenario uses none of the scenario's calculated cells."""

    def test_a_scenario_with_every_calculated_cell_poisoned_reproduces_the_record(self) -> None:
        """Five households: poisoned rows, calculated inputs and tax formula cells; the ledger is the record's by hex."""
        compared = 0
        for name in (baseline.EXAMPLE, 'ca-joint', 'mo-single', 'audit-age-67', 'x-ca-single-high-conv'):
            with self.subTest(household=name):
                record = baseline.read(name)
                scenario = saved_ledger.scenario(record)
                spoiled = poisoned(scenario)
                changed = sum(value != value for value in (*spoiled.inputs.values(), *spoiled.tax.values())
                              if isinstance(value, float))
                self.assertEqual(changed, len(record['scenario']['calculated_input_rows'])
                                 + len(record['scenario']['tax_formula_cells']))
                ledger, funding = baseline.computed(NativeAnnualModel(spoiled))
                found = gate.differences(record['ledger'], ledger, 'ledger') + gate.differences(record['funding'], funding, 'funding')
                self.assertEqual(found, [], name)
                compared += baseline.count_numbers(record['ledger']) + baseline.count_numbers(record['funding'])
        print(f'\npoisoned scenarios: {compared} ledger and funding numbers of 5 households equal the record by hex')

    def test_a_poisoned_row_fails_the_oracle_that_reads_it(self) -> None:
        """The same poison stops the v1.7.0 model, which reads saved cells: the poison is not inert."""
        scenario = saved_ledger.scenario(baseline.read(baseline.EXAMPLE))
        with self.assertRaises(AssertionError):
            saved_ledger.SavedModel(poisoned(scenario))

    def test_a_model_from_a_scenario_is_the_model_from_its_entered_inputs(self) -> None:
        """The scenario route and ``from_facts`` on the loaded inputs build the same periods."""
        record = baseline.read('ks-joint')
        inputs = saved_ledger.plan_inputs(record)
        direct = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
        loaded = NativeAnnualModel(saved_ledger.scenario(record))
        self.assertEqual(scenario_inputs(saved_ledger.scenario(record)).values, dict(inputs.values))
        self.assertEqual(loaded.periods, direct.periods)
        self.assertEqual(loaded.run(loaded.baseline_returns, audit=True), direct.run(direct.baseline_returns, audit=True))


class ScenarioInputsTests(TestCase):
    """What a loaded scenario gives the facts: entered values only, and a refusal where they cannot say enough."""

    def setUp(self) -> None:
        """Use the Example plan's loaded scenario."""
        self.scenario = saved_ledger.scenario(baseline.read(baseline.EXAMPLE))

    def test_no_calculated_row_or_formula_cell_is_passed_on(self) -> None:
        """The 19 calculated rows and the 44 tax formula cells are left behind; everything entered is kept."""
        record = baseline.read(baseline.EXAMPLE)
        plan = scenario_inputs(self.scenario)
        self.assertEqual(set(self.scenario.inputs) - set(plan.values), set(record['scenario']['calculated_input_rows']))
        self.assertEqual(set(self.scenario.tax) - set(plan.law), set(record['scenario']['tax_formula_cells']))
        self.assertEqual((plan.digest, plan.one_offs, plan.state_policy),
                         (self.scenario.digest, self.scenario.one_offs, self.scenario.state_policy))
        self.assertEqual((plan.risk.pairs, plan.risk.seed, plan.risk.vary_inflation), (0, 0, False))

    def test_an_older_layout_whose_figures_do_not_follow_from_inputs_is_refused(self) -> None:
        """No benefit index with falling prices, and no account return for a differently invested HSA."""
        falling = replace(self.scenario, benefit_floor=False, inputs={**self.scenario.inputs, 14: -.01})
        with self.assertRaisesRegex(ValueError, 'rebuild'):
            scenario_inputs(falling)
        scenario_inputs(replace(self.scenario, benefit_floor=False))
        mix = self.scenario.allocation
        without = {row: value for row, value in self.scenario.inputs.items() if row not in (134, 135)}
        other = (*mix.working[:3], (1., 0., 0., 0., 0.))
        self.assertNotEqual(other[3], other[2])
        with self.assertRaisesRegex(ValueError, 'rebuild'):
            scenario_inputs(replace(self.scenario, inputs=without, allocation=replace(mix, working=other)))
        same = replace(mix, working=(*mix.working[:3], mix.working[2]), retirement=(*mix.retirement[:3], mix.retirement[2]))
        scenario_inputs(replace(self.scenario, inputs=without, allocation=same))

    def test_facts_do_not_depend_on_the_callers_decimal_precision(self) -> None:
        """A caller that lowered its decimal precision gets the same facts."""
        plan = scenario_inputs(self.scenario)
        expected = plan_facts(plan)
        with localcontext() as caller:
            caller.prec = 5
            self.assertEqual(plan_facts(plan), expected)
