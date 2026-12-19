"""Hold the engine to facts from entered inputs: no calculated cell of a saved workbook is read.

Two checks, neither starts LibreOffice.

The source check walks every Python file under ``tools``, in any folder, and names each read
of a saved annual cell: an opening row, a saved sheet of a year, a scenario's saved rows, a
cell taken by its column letter, or a loader function used or imported. A saved workbook's
calculated rows may be read in six functions: the loader's four (``_read``, ``_model_rows``,
``_validate_year``, ``_validate_irmaa_year``), which check a recalculated file, and
``reconcile`` with its comparison ``held_to_workbook``, which compare results with the saved
rows. Six more entries are listed because they read computed amounts under the workbook's
column letters or the years of the engine's own runs, which the check cannot tell from saved
cells: each is named with its count and its reason in ``ALLOWED`` and ``COMPUTED``. A new read
fails even inside a listed function.

The source check is a lint on names. It sees the written forms a reviewer used to get round
it (``getattr``, ``vars``, ``__dict__``, a column letter on ``cash`` or ``roth``, ``years``
on a new name, a renamed import, a new folder), and it counts each attribute whose name is
worked out at run time, which it cannot check. It does not follow a row passed on under a
new variable name.

The run check is the real guard. It poisons every calculated cell a loaded scenario holds
and requires the base plan of five households, one priced market path, and the whole capture
of a run (``build_captures``: paired paths, 33 stress codes and the funding ledgers) to come
out as they do without the poison. The source check cannot see a read of a calculated
``Inputs`` row or tax table cell, which look like entered ones; the run check does.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import replace
from decimal import localcontext
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import precision_moves
import python_baseline as baseline
import saved_ledger
import test_python_baseline as gate
import v170_precision
import native_bootstrap
from native_bootstrap import RunSettings, build_captures
from risk_engine.facts import assumptions, plan_facts, scenario_inputs
from risk_engine.market import path_specs, run_path
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import Scenario, YearSnapshot

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
OPENING_ROWS = ('opening_projection', 'opening_cash', 'opening_health', 'opening_roth')
SAVED_SHEETS = ('projection', 'health')
# ``cash`` is also the funding request and ``roth`` the running Roth balances, so they count on a saved row
# or when a cell is taken from them by a column letter.
SHARED_SHEETS = ('cash', 'roth')
SAVED_ROW_NAMES = ('sheet', 'source', 'row', 'snapshot')
CELL_ROWS = ('projection', 'cash', 'health', 'roth', 'p', 'h', 'r')
LOADER_FUNCTIONS = ('_model_rows', '_validate_year', '_validate_irmaa_year')
# ``.years`` is a scenario's saved rows unless it is taken from one of these names, which hold computed
# facts or the engine's own results. A new name fails until it is added here.
COMPUTED_YEARS = ('facts', 'path', 'self', 'base', 'baseline', 'a', 'b')
WATCHED = (*OPENING_ROWS, *SAVED_SHEETS, *SHARED_SHEETS, 'years', 'sheet', *LOADER_FUNCTIONS)
# File under ``tools`` and function: the reads it may hold. Nothing else may hold one, and no
# allowed function may hold more than its count.
ALLOWED: dict[tuple[str, str], int] = {
    # Compares runs with the saved rows; computes nothing from them. Five reads take the four saved sheets
    # (the cash sheet twice: its shortfall column gives the workbook's first shortfall age); the sixth finds
    # the first brokerage sale with a yield in the saved sale column (owner ruling of 2026-12-16).
    ('risk_engine/annual', 'held_to_workbook'): 6,
    # One read hands the scenario's saved rows to ``held_to_workbook``. The other two are not saved cells: the
    # years of the engine's own two runs (the plan run again, and the run under the workbook's cent requests).
    ('risk_engine/annual', 'reconcile'): 3,
    # Not saved cells: the years of the engine's own run under the workbook's cent requests (until unit K-5).
    ('risk_engine/workbook_cent_requests', 'run'): 1,
    # The loader: checks a recalculated file's saved rows against its inputs and keeps them for ``reconcile``.
    ('risk_engine/scenario', '_validate_year'): 5,
    ('risk_engine/scenario', '_validate_irmaa_year'): 5,
    ('risk_engine/scenario', '_model_rows'): 4,
    ('risk_engine/scenario', '_read'): 3,
    # Not saved cells: the engine's own audited results of a year, kept under the workbook's column letters.
    ('risk_engine/report', '_first_shortfall'): 16,
    # Not saved cells: a funding row is laid out from the engine's audited results of a path, by column letter.
    ('native_bootstrap', '_funding_year'): 40,
    ('native_bootstrap', '_funding_row'): 6,
    # Not a saved cell: the name of the packaged ``projection`` module.
    ('package_model', 'paths'): 1,
}
# An attribute taken by a name worked out at run time cannot be checked here, so each is counted.
DYNAMIC: dict[tuple[str, str], int] = {
    ('mfs_synthetic_manifest', '_return_result'): 1,
    ('native_bootstrap', '_trial_row'): 1,
    ('risk_engine/missouri_editable_tax', 'quote'): 1,
    ('risk_engine/missouri_editable_tax', 'quote_missouri_plan_tax'): 1,
    # The money cap reads only the fields ``money_cap.FIELDS`` names as money, and their records' fields;
    # every calculated field is classified as not money (``test_risk_input_cap``).
    ('risk_engine/money_cap', '_walk'): 1,
    ('risk_engine/money_cap', 'check_fields'): 1,
    ('risk_engine/quote', 'quote_facts'): 1,
    # Moved with ``FundingCutoff`` from ``funding_domain`` (transitional, until unit K-5).
    ('risk_engine/workbook_cent_requests', 'is_higher'): 1,
}
# Reads in the functions that load or compare a saved workbook which are not saved cells (the engine's own runs).
COMPUTED = {('risk_engine/annual', 'reconcile'): 2}
POISON = float('nan')


def _terminal(node: ast.expr) -> str | None:
    """Return the last name of ``a.b.c`` or ``c``."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None


def _text(node: ast.expr) -> str | None:
    """Return a string written in the source, or nothing."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _attribute(name: str, owner: ast.expr, subscripted: bool) -> str | None:
    """Name the kind of saved-cell read that taking ``owner.name`` is, if it is one."""
    if name in OPENING_ROWS:
        return f'opening row .{name}'
    if name in SAVED_SHEETS or name in SHARED_SHEETS and (_terminal(owner) in SAVED_ROW_NAMES or subscripted):
        return f'saved sheet .{name}'
    if name == 'years' and _terminal(owner) not in COMPUTED_YEARS:
        return f'saved rows {_terminal(owner)}.years'
    if name in LOADER_FUNCTIONS:
        return f'saved row loader {name}'
    return None


def saved_reads(tree: ast.AST) -> Iterator[tuple[str, int, str]]:
    """Yield the function, line and kind of each saved-cell read in a module.

    Seen: an attribute, the same attribute through ``getattr``, ``vars`` or ``__dict__`` with
    the name written out, a cell taken by column letter, and a loader function used or
    imported under any name. Not seen: a name worked out at run time (counted as ``dynamic``)
    and a row passed on under a new variable name; the run check is the guard for those.
    """
    def walk(node: ast.AST, function: str, subscripted: bool = False) -> Iterator[tuple[str, int, str]]:
        """Visit one node inside the named function."""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        kind = None
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            kind = 'dynamic __dict__' if node.attr == '__dict__' else _attribute(node.attr, node.value, subscripted)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('getattr', 'vars'):
            name = _text(node.args[1]) if node.func.id == 'getattr' and len(node.args) > 1 else None
            kind = (_attribute(name, node.args[0], subscripted) if name is not None and name != '__dict__'
                    else f'dynamic {node.func.id}')
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            name = _text(node.slice)
            if isinstance(node.value, ast.Name) and node.value.id in CELL_ROWS:
                kind = f'saved cell {node.value.id}[...]'
            elif name in WATCHED and (_terminal(node.value) == '__dict__' or isinstance(node.value, ast.Call)
                                      and isinstance(node.value.func, ast.Name) and node.value.func.id == 'vars'):
                kind = f'saved sheet [{name!r}] of an object\'s attributes'
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in LOADER_FUNCTIONS:
            kind = f'saved row loader {node.id}'
        elif isinstance(node, ast.alias) and node.name.rpartition('.')[2] in LOADER_FUNCTIONS:
            kind = f'saved row loader {node.name} imported'
        if kind is not None:
            yield function, node.lineno, kind
        for child in ast.iter_child_nodes(node):
            yield from walk(child, function, isinstance(node, ast.Subscript) and child is node.value
                            and _text(node.slice) is not None and bool(re.fullmatch(r'[A-Z]{1,2}', _text(node.slice) or '')))

    yield from walk(tree, '<module>')


def tool_files() -> list[Path]:
    """List every Python file under ``tools``, in any folder."""
    return sorted(TOOLS.rglob('*.py'))


def tool_reads(dynamic: bool = False) -> dict[tuple[str, str], list[str]]:
    """Name every saved-cell read under ``tools`` by file and function, or every run-time attribute name."""
    found: dict[tuple[str, str], list[str]] = {}
    for path in tool_files():
        place = path.relative_to(TOOLS).with_suffix('').as_posix()
        for function, line, kind in saved_reads(ast.parse(path.read_text(), str(path))):
            if kind.startswith('dynamic') == dynamic:
                found.setdefault((place, function), []).append(f'{path.name}:{line} {kind}')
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
    """No file under ``tools`` reads a saved annual cell outside the named functions."""

    def test_only_the_named_functions_read_saved_cells_and_no_more_than_counted(self) -> None:
        """Every read is in an allowed function, and each allowed function holds exactly its count."""
        found = tool_reads()
        unexpected = {place: reads for place, reads in found.items() if place not in ALLOWED}
        self.assertEqual(unexpected, {}, 'A saved cell is read outside the allowed functions.')
        self.assertEqual({place: len(reads) for place, reads in found.items()}, ALLOWED)
        dynamic = tool_reads(dynamic=True)
        self.assertEqual({place: len(reads) for place, reads in dynamic.items()}, DYNAMIC, dynamic)
        files = tool_files()
        self.assertGreater(len([path for path in files if path.parent == TOOLS]), 20, 'the tools folder itself is covered')
        self.assertGreater(len([path for path in files if path.parent != TOOLS]), 20, 'and every folder under it')
        saved = {place: count for place, count in ALLOWED.items() if place[0] in ('risk_engine/annual', 'risk_engine/scenario')}
        own = sum(COMPUTED.values())
        self.assertEqual((sum(saved.values()) - own, len(saved)), (24, 6))
        print(f'\nsaved-cell reads: {sum(saved.values()) - own} in {len(saved)} functions that load or compare a saved workbook; '
              f'{sum(ALLOWED.values()) - sum(saved.values()) + own} reads of computed amounts by column letter or of the '
              f"engine's own runs in {len(ALLOWED) - len(saved)} more functions and in reconcile "
              f'(total {len(ALLOWED) - len(saved) + len(COMPUTED)} entries) '
              f'({", ".join(f"{module}.{function} {count}" for (module, function), count in ALLOWED.items())}); '
              f'0 elsewhere in {len(files)} files; {sum(DYNAMIC.values())} attribute names worked out at run time, not checked')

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

    def test_the_cheap_ways_round_the_check_are_seen(self) -> None:
        """Each way a reviewer got a saved read past the first version of this check is now named."""
        ways = {
            "def f(plan):\n    return getattr(plan, 'years')": 'saved rows plan.years',
            "def f(y):\n    return vars(y)['projection']": 'dynamic vars',
            "def f(y):\n    return y.__dict__['health']": 'dynamic __dict__',
            'def f(y):\n    return y.cash["I"]': 'saved sheet .cash',
            'def f(y):\n    return y.roth["AC"]': 'saved sheet .roth',
            'def f(plan):\n    return plan.years': 'saved rows plan.years',
            'def f(loaded):\n    return loaded.years[0]': 'saved rows loaded.years',
            'from risk_engine.scenario import _model_rows as rows': 'saved row loader _model_rows imported',
            'import risk_engine.scenario as s\nrows = s._model_rows': 'saved row loader _model_rows',
            "def f(y):\n    return getattr(y, 'opening_cash')": 'opening row .opening_cash',
            'def f(y, name):\n    return getattr(y, name)': 'dynamic getattr',
        }
        for source, expected in ways.items():
            with self.subTest(source=source):
                self.assertIn(expected, [kind for _, _, kind in saved_reads(ast.parse(source))])

    def test_a_read_in_any_folder_under_tools_is_found(self) -> None:
        """The walk is recursive and starts at ``tools``: a file beside the engine or in a new folder is read."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'risk_engine' / 'inner').mkdir(parents=True)
            (root / 'risk_engine' / 'inner' / 'deep.py').write_text('def f(scenario):\n    return scenario.years\n')
            (root / 'beside.py').write_text('def g(row):\n    return row.projection\n')
            with patch.object(sys.modules[__name__], 'TOOLS', root):
                self.assertEqual(sorted(tool_reads()), [('beside', 'g'), ('risk_engine/inner/deep', 'f')])


class RunTests(TestCase):
    """A model built from a loaded scenario uses none of the scenario's calculated cells."""

    def test_a_scenario_with_every_calculated_cell_poisoned_reproduces_the_record(self) -> None:
        """Five households: poisoned rows, calculated inputs and tax formula cells; the ledger is the record's with its counted moves, by hex."""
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
                expected = precision_moves.at_stage('households', name, precision_moves.STAGES[-1])
                found = gate.differences(expected['ledger'], ledger, 'ledger') + gate.differences(expected['funding'], funding, 'funding')
                self.assertEqual(found, [], name)
                with v170_precision.reapplied():
                    ledger, funding = baseline.computed(NativeAnnualModel(spoiled))
                found = gate.differences(record['ledger'], ledger, 'ledger') + gate.differences(record['funding'], funding, 'funding')
                self.assertEqual(found, [], name)
                compared += baseline.count_numbers(record['ledger']) + baseline.count_numbers(record['funding'])
        print(f'\npoisoned scenarios: {compared} ledger and funding numbers of 5 households equal the record with its '
              f'counted moves by hex, and the record itself with the v1.7.0 arithmetic put back')

    def test_a_market_path_and_a_whole_capture_use_no_calculated_cell(self) -> None:
        """One priced path with drawn inflation, and ``build_captures`` for two pairs, are the same with the poison."""
        scenario = saved_ledger.scenario(baseline.read(baseline.EXAMPLE))
        clean, spoiled = NativeAnnualModel(scenario), NativeAnnualModel(poisoned(scenario))
        settings = RunSettings(2, 2026, 1.0, True, .015, .5, -.02, .10)
        inputs = native_bootstrap._run_inputs(spoiled, settings)
        self.assertEqual(inputs, native_bootstrap._run_inputs(clean, settings))
        spec = next(iter(path_specs(inputs, assumptions(inputs), pairs=2)))
        self.assertNotEqual(len(set(spec.inflation)), 1, 'the path has its own prices')
        ending = run_path(inputs, spec, None)
        self.assertEqual(ending, run_path(native_bootstrap._run_inputs(clean, settings), spec, None))
        captured = build_captures(spoiled, settings, 95, 'context', 0, progress=None)
        self.assertEqual(captured, build_captures(clean, settings, 95, 'context', 0, progress=None))
        values = sum(len(cells) for cells in captured.values())
        self.assertGreater(values, 5_000)
        print(f'\npoisoned run: 1 priced market path of {len(ending.years)} years and a capture of {values} '
              f'values (2 pairs, 33 stress codes, the funding ledgers) are unchanged by the poison')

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
