"""Hold ``annual.reconcile`` to the lead ruling of 2026-12-17: the workbook is held to the walk undone.

TRANSITIONAL: unit K-5 deletes this module with ``risk_engine.workbook_cent_requests``.

The workbook's formulas choose each year's draw to the cent; the engine walks whole dollars
of total draw (P-5, stage S4). Three sets of annual rows exist for one plan and one path:

- **W**, the workbook's saved rows;
- **U**, this engine under the workbook's own request rule (``workbook_cent_requests.run``),
  computed inside ``reconcile``, compared and dropped;
- **S**, the engine as it runs (the walk): every figure a user sees.

Invariants (the design's T1 to T11, as built):

T1. U is the engine of stage S3 by hex: for all 55 base plans of the frozen stage S3 record,
    ``workbook_cent_requests.run`` with no patch gives the record's audited rows.
T2. A run is refused exactly when W differs from U in the compared prefix, or U ended in a
    year that must be held. No difference between S and W or between S and U refuses a run.
T3. The first-yielding-sale rule is unchanged; its "engine" side is U.
T4. ``values_compared + known_h2_values + unmeasured_values`` is every audited value of every
    year; ``known_walk_values`` is every measured one; the year counts add up likewise.
T5. What the walk moves is in every receipt and every line, zero included; the first
    shortfall ages of W and of S are named, and a line names them when they differ.
T6. The receipt holds numbers, text and ``None`` only. Shown figures come from S.
T7. One caller: only ``annual.reconcile`` imports the transitional module.
T8. ``reconcile`` does not change the model.
T9. Only audited rows are read from U.
T10. Inside ``funding_s3.undone()`` S is U, so every walk count is 0; a run made in such a
     block and reconciled outside it is refused as not the plan's own run.
T11. ``base`` must be the model's own run of the reconciled path.

The workbook rows of the 52 households are the v1.7.0 record's audited rows, which equal the
workbooks to a cent. They price Oregon on the Legislative Revenue Office amounts, so the whole
module runs with them put back (``or1_undone.undone``, entered in ``setUpModule``): this
module holds the walk against the workbook's rule, not the Oregon basis, which unit OR-1
moved and ``precision_moves`` counts. Without it the four recorded Oregon households are
refused (or-single, 267 values), as a saved v1.7.0 Oregon workbook would be until the
release rebuilds it; the Calc tests (``test_audit_cases``, ``test_shared_state_baseline``,
``test_risk_state_reconcile_calc``) print the same counts from recalculated workbooks.
"""

from __future__ import annotations

import ast
import copy
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import ExitStack
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import funding_s3
import h2_undone
import or1_undone
import python_baseline as baseline
import python_baseline_model
import precision_moves
import s3_record
import state_plain
from risk_engine import annual, report, workbook_cent_requests
from risk_engine.annual import SHORTFALL, AnnualModel, held_to_workbook, reconcile, reconciled_line
from risk_engine.missouri_editable_tax import MISSOURI_OWNER_PREVIEW
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.paths import Guardrail
from risk_engine.scenario import load_scenario
from risk_engine.state_quote import CaliforniaQuote

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
SHIPPED = ROOT / 'workbook' / 'retirement-model.xlsm'
SHEETS = ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access')
MODULE = 'workbook_cent_requests'
# The search's own names: defined in the transitional module and named by no other tools file.
SEARCH_NAMES = ('select_funding_cent', '_legacy_selection', 'bisected', 'LegacyGrid', 'SearchBoundaries',
                'FundingCutoff', 'funding_requirements', 'search_boundaries', 'tax_floor', 'request_to_the_cent',
                'HeldRun', '_FundingSearch')
# What K-5 deletes outside the transitional module: each is used by that module (or by reconcile) alone.
K5_LEFT_BEHIND = ('certify_federal_search', 'bad_rates', 'chart_rates', 'marketplace_magi_at_agi')
K5_SEAM = ('_request_rule', 'RequestRuleEnded')
RECEIPT_KEYS = (
    'years', 'values_compared', 'max_difference', 'tolerance_dollars', 'first_yielding_sale_year',
    'first_yielding_sale_years', 'years_reconciled', 'known_h2_years', 'known_h2_values', 'known_h2_values_differing',
    'known_h2_max_difference', 'held_to', 'known_walk_values', 'known_walk_values_differing',
    'known_walk_years_differing', 'known_walk_first_year', 'known_walk_max_difference', 'known_walk_largest_cell',
    'first_shortfall_ages', 'shortfall_years_differing', 'shown_values_differing_from_workbook',
    'shown_max_difference_from_workbook', 'request_rule_ended_year', 'request_rule_ended_reason', 'unmeasured_years',
    'unmeasured_values')
# Plan: (years held, years, values held, H2 values differing, walk values differing, of, years, first year, largest, cell).
PINNED = {
    'audit-edge-oregon': (5, 5, 500, 0, 168, 500, 5, 2027, '748.73', 'Projection!BH6'),
    'audit-other-oregon': (5, 5, 500, 0, 85, 500, 5, 2027, '2609.47', 'Cash_Flow!AV10'),
    'audit-control-smaller': (5, 5, 500, 0, 39, 500, 5, 2027, '0.74', 'Projection!BE6'),
    'or-single': (36, 36, 3600, 0, 90, 3600, 15, 2029, '0.99', 'Projection!V10'),
    'or-joint': (36, 36, 3600, 0, 180, 3600, 30, 2029, '0.96', 'Projection!V38'),
    'x-ks-joint-survivor-health': (29, 29, 2900, 0, 934, 2900, 29, 2027, '10.38', 'Projection!BE21'),
    'texas-example': (24, 60, 2304, 551, 335, 5760, 36, 2051, '1.38', 'Projection!BD44'),
}
# The households the old rule (the walk held to the workbook) refused, with the values it named.
OLD_RULE_REFUSED = {'or-single': 90, 'or-joint': 180, 'audit-edge-oregon': 168, 'audit-other-oregon': 85,
                    'audit-control-smaller': 39, 'x-ks-joint-survivor-health': 934}
# The walk's values past the tolerance in the twelve shipped state baselines, from their v1.7.0 records.
BASELINE_WALK = {'ca-single': 348, 'ca-joint': 288, 'fl-single': 384, 'fl-joint': 372, 'tx-single': 384,
                 'tx-joint': 372, 'ks-single': 41, 'ks-joint': 41, 'or-single': 90, 'or-joint': 180,
                 'mo-single': 360, 'mo-joint': 307}
NOT_MOVED = ('audit-age-all', 'audit-edge-senior', 'audit-edge-liquidate', 'audit-other-large',
             'audit-cohort-default75', 'audit-cohort-cohort73', 'audit-control-nonqualified', 'audit-control-medicare')
# First shortfall age (the workbook's rows, the results shown) where the two differ. The walk moves the two
# Oregon ages (movement S4); the other two moved at H2 (stage S2) and the walk leaves them.
AGES = {'audit-edge-oregon': (66, None), 'audit-other-large': (36, 37), 'audit-other-oregon': (66, 67),
        'x-ca-single-high-conv': (84, 85)}
WALK_AGES = ('audit-edge-oregon', 'audit-other-oregon')
REPORT: list[str] = []
OREGON_BASIS = ExitStack()


def setUpModule() -> None:
    """Put back the v1.7.0 Oregon amounts that the recorded workbook rows priced, for the whole module."""
    OREGON_BASIS.enter_context(or1_undone.undone())


def tearDownModule() -> None:
    """Restore the engine's Oregon amounts, then print each figure the pull request quotes."""
    OREGON_BASIS.close()
    for line in REPORT:
        print(f'\nreconcile, walk undone: {line}')


def saved_rows(record: dict[str, Any]) -> tuple[SimpleNamespace, ...]:
    """Return a v1.7.0 record's audited rows in the shape of a workbook's saved rows."""
    rows = []
    for position, year in enumerate(record['ledger']['years']):
        cells = {sheet: {column: float.fromhex(value) for column, value in year['audit'][sheet].items()}
                 for sheet in SHEETS}
        rows.append(SimpleNamespace(row=6 + position, year=year['year'], projection=cells['Projection'],
                                    cash=cells['Cash_Flow'], health=cells['Healthcare'], roth=cells['Roth_Access']))
    return tuple(rows)


def with_rows(model: Any, rows: Sequence[Any]) -> Any:
    """Return a copy of a model whose scenario holds ``rows`` as the workbook's saved rows."""
    held = copy.copy(model)
    held.scenario = replace(model.scenario, years=tuple(rows))
    return held


@cache
def household(name: str) -> tuple[Any, Any]:
    """Return a recorded household's model, holding its v1.7.0 rows as the workbook's, and its run with the walk."""
    record = baseline.read(name)
    model = with_rows(python_baseline_model.model(record), saved_rows(record))
    return model, model.run(model.baseline_returns, audit=True)


@cache
def receipt(name: str) -> dict[str, Any]:
    """Reconcile one recorded household."""
    return reconcile(*household(name))


def names() -> tuple[str, ...]:
    """Name the 52 recorded households."""
    return tuple(item.name for item in baseline.households())


def as_rows(years: Sequence[Any], audits: Sequence[dict[str, dict[str, float]]] | None = None) -> tuple[Any, ...]:
    """Return saved rows built from a run's audited years, or from ``audits`` in their place."""
    rows = []
    for position, year in enumerate(years):
        cells = year.audit if audits is None else audits[position]
        rows.append(SimpleNamespace(row=6 + position, year=year.year, projection=cells['Projection'],
                                    cash=cells['Cash_Flow'], health=cells['Healthcare'], roth=cells['Roth_Access']))
    return tuple(rows)


def shifted(years: Sequence[Any], amount: float, only: tuple[int, str, str] | None = None) -> list[dict[str, dict[str, float]]]:
    """Return the audited cells of ``years`` with every value, or the one at ``only``, moved by ``amount``."""
    return [{sheet: {column: value + amount if only in (None, (position, sheet, column)) else value
                     for column, value in cells.items()} for sheet, cells in year.audit.items()}
            for position, year in enumerate(years)]


def tools_trees() -> Iterator[tuple[Path, ast.Module]]:
    """Parse every Python file under tools."""
    for path in sorted(TOOLS.rglob('*.py')):
        yield path, ast.parse(path.read_text())


def named_in(tree: ast.AST) -> set[str]:
    """Return every name a module's code uses, imports, defines or reads as an attribute (text and comments excluded)."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            found.update(part for alias in node.names for part in alias.name.split('.'))
            if isinstance(node, ast.ImportFrom) and node.module:
                found.update(node.module.split('.'))
    return found


def importers(trees: Sequence[tuple[Path, ast.Module]]) -> list[tuple[str, str | None]]:
    """List each import of the transitional module under tools as (file, enclosing function or None)."""
    found = []
    for path, tree in trees:
        if path.stem == MODULE:
            continue
        inside: dict[ast.AST, str | None] = {}
        for function in ast.walk(tree):
            if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(function):
                    inside.setdefault(node, function.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)) and (
                    any(MODULE in alias.name.split('.') for alias in node.names)
                    or (isinstance(node, ast.ImportFrom) and MODULE in (node.module or '').split('.'))):
                found.append((path.name, inside.get(node)))
    return found


class RecordedHouseholdTests(TestCase):
    """The 52 recorded households: each reconciles under the workbook's rule, and the walk's moves are counted."""

    def test_every_household_reconciles_and_the_walk_s_moves_are_counted_and_named(self) -> None:
        """52 of 52 pass; the pinned plans, the totals, the 8 unmoved plans and the T4 identities."""
        moved = total = 0
        unmoved, ended = [], []
        for name in names():
            with self.subTest(household=name):
                found = receipt(name)
                model, shown = household(name)
                audited = sum(len(cells) for year in shown.years for cells in year.audit.values())
                self.assertEqual(found['values_compared'] + found['known_h2_values'] + found['unmeasured_values'], audited)
                self.assertEqual(found['known_walk_values'] + found['unmeasured_values'], audited)
                self.assertEqual(found['years_reconciled'] + found['known_h2_years'] + found['unmeasured_years'],
                                 found['years'])
                self.assertLessEqual(found['known_walk_values_differing'], found['known_walk_values'])
                self.assertLessEqual(found['known_walk_years_differing'], found['years'])
                self.assertEqual(tuple(found), RECEIPT_KEYS)
                self.assertEqual(found['held_to'], 'cent requests')
                moved += found['known_walk_values_differing']
                total += found['known_walk_values']
                if not found['known_walk_values_differing']:
                    unmoved.append(name)
                    self.assertEqual((found['known_walk_first_year'], found['known_walk_max_difference'],
                                      found['known_walk_largest_cell']), (None, 0.0, None))
                if found['request_rule_ended_year'] is not None:
                    ended.append(name)
                if name in PINNED:
                    self.assertEqual(
                        (found['years_reconciled'], found['years'], found['values_compared'],
                         found['known_h2_values_differing'], found['known_walk_values_differing'],
                         found['known_walk_values'], found['known_walk_years_differing'], found['known_walk_first_year'],
                         f'{found["known_walk_max_difference"]:.2f}', found['known_walk_largest_cell']), PINNED[name])
                if name in BASELINE_WALK:
                    self.assertEqual(found['known_walk_values_differing'], BASELINE_WALK[name])
        self.assertEqual((moved, total, len(names()) - len(unmoved)), (20895, 210164, 44))
        self.assertEqual(tuple(unmoved), NOT_MOVED)
        self.assertEqual(ended, [])
        REPORT.append(f'{len(names())} of {len(names())} recorded households reconcile under the workbook\'s own request '
                      f'rule; the walk moves {moved:,} of {total:,} audited values by more than {SHORTFALL} in '
                      f'{len(names()) - len(unmoved)} households and none in {len(unmoved)} ({", ".join(unmoved)}); 0 '
                      'households where the request rule ended early')
        REPORT.append('walk values past a cent in the twelve shipped baselines (v1.7.0 rows): '
                      + ', '.join(f'{name} {count}' for name, count in BASELINE_WALK.items()))

    def test_the_old_rule_refused_exactly_six_households(self) -> None:
        """Holding the workbook's rows to the walk itself refuses the six named plans, with their counts, and no other."""
        refused = {}
        for name in names():
            model, shown = household(name)
            try:
                held_to_workbook(model.scenario.years, shown.years, shown.years)
            except ValueError as error:
                refused[name] = int(str(error).split(' values')[0].rsplit(' ', 1)[1])
        self.assertEqual(refused, OLD_RULE_REFUSED)
        REPORT.append(f'the old rule (the walk held to the workbook) refused {len(refused)} of {len(names())}: '
                      + ', '.join(f'{name} ({count} values)' for name, count in refused.items()))

    def test_the_first_shortfall_ages_are_named_where_the_walk_moves_them(self) -> None:
        """Four plans differ, by name, two of them by the walk; in the other 48 the two sides give one age."""
        differ = {name: (found['first_shortfall_ages']['workbook'], found['first_shortfall_ages']['shown'])
                  for name in names() if (found := receipt(name))['first_shortfall_ages']['workbook']
                  != found['first_shortfall_ages']['shown']}
        self.assertEqual(differ, AGES)
        by_walk = []
        for name in differ:
            model, shown = household(name)
            with funding_s3.undone():
                cents = model.run(model.baseline_returns, audit=True).first_failure_age
            if cents != shown.first_failure_age:
                by_walk.append(name)
                self.assertEqual(cents, differ[name][0], name)
        self.assertEqual(tuple(by_walk), WALK_AGES)
        for name in names():
            shown = household(name)[1]
            self.assertEqual(receipt(name)['first_shortfall_ages']['shown'], shown.first_failure_age, name)
            # The workbook's age is the released rule on its own rows, which is the v1.7.0 record's age.
            self.assertEqual(receipt(name)['first_shortfall_ages']['workbook'],
                             baseline.read(name)['ledger']['first_failure_age'], name)
        line = reconciled_line(receipt('audit-edge-oregon'))
        self.assertIn("; the workbook's rows first show a shortfall at age 66 and the results shown at age none "
                      '(5 years differ in shortfall state).', line)
        self.assertIn("; the workbook's rows first show a shortfall at age 66 and the results shown at age 67 "
                      '(1 years differ in shortfall state).', reconciled_line(receipt('audit-other-oregon')))
        self.assertNotIn('first show a shortfall', reconciled_line(receipt('or-single')))
        REPORT.append(f'first shortfall age (workbook rows, results shown) differs in {len(differ)} of {len(names())} '
                      f'households: {differ}; equal in {len(names()) - len(differ)}. The walk moves {len(by_walk)} of '
                      f'them ({", ".join(by_walk)}: the cent run gives the workbook\'s age); the other '
                      f'{len(differ) - len(by_walk)} moved at H2 and the cent run gives the shown age')

    def test_the_run_under_the_workbook_s_rule_is_the_stage_s3_record_by_hex(self) -> None:
        """T1: all 55 base plans of the frozen stage S3 record, every audited value, with no patch; the paths named."""
        kinds: Counter[str] = Counter()
        plans = values = 0
        for population in precision_moves.RECORDED:
            for name in precision_moves.names(population):
                with self.subTest(population=population, plan=name):
                    if population == 'households':
                        model = python_baseline_model.model(baseline.read(name))
                    else:
                        import older_layout_baseline as older  # noqa: PLC0415 - only this population needs it
                        import saved_ledger  # noqa: PLC0415
                        model = NativeAnnualModel(saved_ledger.scenario(baseline.read(name, older.GOLDEN)))
                    held = workbook_cent_requests.run(model, model.baseline_returns)
                    self.assertIsNone(held.ended_year)
                    recorded = s3_record.read(population, name)['ledger']['years']
                    self.assertEqual([baseline.number(year.audit) for year in held.years],
                                     [year['audit'] for year in recorded])
                    plans += 1
                    values += sum(len(cells) for year in held.years for cells in year.audit.values())
                    for period in model.periods:
                        state = period.year_tax.state
                        kinds[type(state).__name__ + (
                            (' with a dated exemption' if state.exemption is not None else ' forecast')
                            if isinstance(state, CaliforniaQuote) else '')] += 1
                    kinds['owned brokerage plans'] += model.scenario.brokerage_ownership is not None
                    kinds['Missouri at-par plans'] += model.scenario.state_policy == MISSOURI_OWNER_PREVIEW
        self.assertEqual(plans, 55)
        covered = {kind for kind, count in kinds.items() if count}
        self.assertEqual(covered, {'CaliforniaQuote forecast', 'NoStateIncomeTax', 'SharedStateQuote'})
        REPORT.append(f'T1: {plans} base plans of the stage S3 record, {values:,} audited values, equal by hex with no '
                      f'patch; plan years by state quote {dict(sorted(kinds.items()))}. Not covered by the record, and '
                      'held by the search\'s own tests instead: the Kansas candidate quote (test_risk_state_quote, '
                      'test_risk_brokerage_transaction), California with a dated exemption (the certified cent '
                      'search: test_risk_cent_selector_sweep, test_risk_h3_cent_oracle), owned brokerage and '
                      'Missouri at par (test_risk_missouri_brokerage_settlement and the owned-brokerage tests)')


class RefusalTests(TestCase):
    """T2 and T11: what refuses a run, and what never does."""

    def test_a_workbook_that_differs_from_the_walk_undone_is_refused_whatever_the_walk_shows(self) -> None:
        """One prefix cell off by two tolerances from U, with S equal to W: refused. The reverse: passes and counts."""
        model, shown = household('or-single')
        held = workbook_cent_requests.run(model, model.baseline_returns).years
        workbook = as_rows(held, shifted(held, 2 * SHORTFALL, (3, 'Projection', 'BH')))
        agreeing = [SimpleNamespace(audit=cells, short=year.short, age=year.age)
                    for cells, year in zip(shifted(held, 2 * SHORTFALL, (3, 'Projection', 'BH')), held)]
        with self.assertRaisesRegex(ValueError, r'No-shock reconciliation failed for 1 values.\n  Projection!BH9'):
            held_to_workbook(workbook, held, agreeing)
        far = [SimpleNamespace(audit=cells, short=year.short, age=year.age)
               for cells, year in zip(shifted(held, 1000.0), held)]
        found = held_to_workbook(as_rows(held), held, far)
        self.assertEqual((found['years_reconciled'], found['known_walk_values_differing'], found['known_walk_values'],
                          found['shown_values_differing_from_workbook']), (36, 3600, 3600, 3600))

    def test_a_recorded_plan_with_one_prefix_cell_moved_is_refused_naming_the_cell(self) -> None:
        """or-single's workbook rows with Cash_Flow!M of its fourth year moved by two cents."""
        model, shown = household('or-single')
        rows = list(model.scenario.years)
        rows[3] = replace_cell(rows[3], 'cash', 'M', 0.02)
        with self.assertRaisesRegex(ValueError, r'No-shock reconciliation failed for 1 values.\n  Cash_Flow!M9'):
            reconcile(with_rows(model, rows), shown)

    def test_a_workbook_that_asked_whole_dollars_is_refused(self) -> None:
        """The held run is the cent run, not the walk: or-single's rows replaced by the walk's own are refused (90 values)."""
        model, shown = household('or-single')
        with self.assertRaisesRegex(ValueError, 'No-shock reconciliation failed for 90 values'):
            reconcile(with_rows(model, as_rows(shown.years)), shown)

    def test_a_run_that_is_not_the_plan_s_own_is_refused(self) -> None:
        """A guardrail run, a run of a shifted path, and a run made under the stage S3 engine and reconciled outside it."""
        model, shown = household('texas-example')
        message = "The run passed is not this plan's own run of the path it is reconciled on"
        openings = model.planned_openings(shown)
        cut = model.run(model.baseline_returns, guardrail=Guardrail(0.9, 0.5, 1.0),
                        planned_openings=tuple(2 * opening for opening in openings), audit=True)
        self.assertNotEqual([year.audit for year in cut.years], [year.audit for year in shown.years])
        lower = tuple((rates[0] - 0.01, *rates[1:]) for rates in model.baseline_returns)
        other = model.run(lower, audit=True)
        with funding_s3.undone():
            staged = model.run(model.baseline_returns, audit=True)
        for name, run in (('guardrail', cut), ('shifted path', other), ('stage S3 run', staged)):
            with self.subTest(run=name), self.assertRaisesRegex(ValueError, message):
                reconcile(model, run)
        # The shifted path's own run reconciles on that path only when the workbook's rows are that path's.
        with self.assertRaisesRegex(ValueError, message):
            reconcile(model, shown, lower)
        short = SimpleNamespace(years=shown.years[:-1])
        with self.assertRaisesRegex(ValueError, 'do not hold the same plan years'):
            reconcile(model, short)

    def test_inside_a_stage_engine_the_run_is_the_cent_run_and_no_walk_value_moves(self) -> None:
        """T10: under ``funding_s3.undone``, ``state_plain.undone`` and ``h2_undone.undone`` every walk count is 0."""
        for name in ('or-single', 'audit-edge-oregon', 'texas-example'):
            model, _ = household(name)
            for stage in (funding_s3.undone, state_plain.undone, h2_undone.undone):
                with self.subTest(household=name, stage=stage.__module__), stage():
                    found = reconcile(model, model.run(model.baseline_returns, audit=True))
                    self.assertEqual((found['known_walk_values_differing'], found['known_walk_years_differing'],
                                      found['known_walk_first_year'], found['known_walk_max_difference'],
                                      found['known_walk_largest_cell']), (0, 0, None, 0.0, None))
                    self.assertIn('not to the results shown, which differ from that run in none of '
                                  f'{found["known_walk_values"]:,} values by more than 0.01', reconciled_line(found))


def replace_cell(row: Any, sheet: str, column: str, amount: float) -> SimpleNamespace:
    """Return a saved row with one cell moved by ``amount``."""
    cells = {name: dict(vars(row)[name]) for name in ('projection', 'cash', 'health', 'roth')}
    cells[sheet][column] += amount
    return SimpleNamespace(row=row.row, year=row.year, **cells)


class EndedRuleTests(TestCase):
    """Outcome 3: the workbook's rule could not finish a year."""

    def ending(self, model: Any, year: int, fail: Any) -> Any:
        """Patch the search so that it ends in ``year`` as ``fail`` says, and return the patch."""
        original = workbook_cent_requests.solve_funding
        years = {id(period.year_tax): period.sheet.year for period in model.periods}
        self.assertEqual(len(years), len(model.periods))

        def solving(year_tax: Any, income: Any, cash: Any) -> Any:
            """Search as usual, except in the chosen year."""
            if years[id(year_tax)] == year:
                return fail(original(year_tax, income, cash))
            return original(year_tax, income, cash)
        return patch.object(workbook_cent_requests, 'solve_funding', solving)

    def test_each_way_the_rule_can_end_names_the_year_and_the_rule_s_own_reason(self) -> None:
        """Convergence, the certified input check, the settlement check, a type error and an overflow, in a held year."""
        model, shown = household('or-single')

        def raising(error: Exception) -> Any:
            """Return a search that raises ``error``."""
            def fail(result: Any) -> Any:
                raise error
            return fail
        cases = (
            (lambda result: replace(result, status='Check funding convergence'), 'the search ended in Check funding convergence'),
            (raising(ValueError('Certified funding requires monotone tax charts.')), 'Certified funding requires monotone tax charts.'),
            (raising(ValueError('The settlement does not match the certified funding quote.')),
             'The settlement does not match the certified funding quote.'),
            (raising(TypeError('The grid search takes scalar cash amounts.')), 'The grid search takes scalar cash amounts.'),
            (raising(OverflowError('cannot convert float infinity to integer')), 'cannot convert float infinity to integer'),
        )
        for fail, reason in cases:
            with self.subTest(reason=reason), self.ending(model, 2031, fail):
                held = workbook_cent_requests.run(model, model.baseline_returns)
                self.assertEqual((len(held.years), held.ended_year, held.ended_reason), (4, 2031, reason))
                with self.assertRaises(ValueError) as refused:
                    reconcile(model, shown)
                self.assertEqual(str(refused.exception),
                                 "The run under the workbook's own request rule could not be completed: it ended in "
                                 f'2031 ({reason}), a year that must be held to the workbook, so nothing certifies the '
                                 'workbook there.')
        # A fault that is not the rule's own is not relabelled.
        with self.ending(model, 2031, raising(KeyError('a fault'))), self.assertRaises(KeyError):
            reconcile(model, shown)
        REPORT.append(f'outcome 3: {len(cases)} ways the request rule can end (convergence status, two ValueErrors of '
                      'the certified search, TypeError, ArithmeticError) each refuse a held year naming the year and '
                      'the reason; another error is not relabelled')

    def test_no_report_is_made_when_the_rule_ends_in_a_held_year(self) -> None:
        """The shipped example with the rule ending in 2030: ``run_analysis`` raises and returns no figure."""
        scenario = load_scenario(SHIPPED)
        model = AnnualModel(scenario)
        years = {period.sheet.year for period in model.periods}
        self.assertIn(2030, years)
        original = workbook_cent_requests.request_to_the_cent
        calls = [0]

        def ending(year_tax: Any, income: Any, cash: Any) -> Any:
            """End in the fourth year asked."""
            calls[0] += 1
            if calls[0] == 4:
                raise annual.RequestRuleEnded('the search ended in Check funding convergence')
            return original(year_tax, income, cash)
        with patch.object(workbook_cent_requests, 'request_to_the_cent', ending), \
                self.assertRaisesRegex(ValueError, r'it ended in 2030 \(the search ended in Check funding convergence\)'):
            report.run_analysis(scenario, trials=1, seed=1, volatility=1, source_sha256=scenario.workbook_sha256,
                                workbook_calculation='Test')

    def test_a_rule_that_ends_at_or_after_the_first_yielding_sale_is_counted_not_refused(self) -> None:
        """The shipped example: ending in 2051 (its first sale year) or 2060 holds the 24 years; in 2050 it is refused."""
        scenario = load_scenario(SHIPPED)
        model = NativeAnnualModel(scenario)
        shown = model.run(model.baseline_returns, audit=True)
        whole = reconcile(model, shown)
        per_year = whole['known_walk_values'] // whole['years']

        def converge(result: Any) -> Any:
            """End the search as the released bisection does."""
            return replace(result, status='Check funding convergence')
        for year, unmeasured in ((2051, 36), (2060, 27)):
            with self.subTest(year=year), self.ending(model, year, converge):
                found = reconcile(model, shown)
                self.assertEqual((found['years_reconciled'], found['values_compared'], found['unmeasured_years'],
                                  found['unmeasured_values'], found['known_h2_years'], found['request_rule_ended_year'],
                                  found['request_rule_ended_reason']),
                                 (24, 2304, unmeasured, unmeasured * per_year, 36 - unmeasured, year,
                                  'the search ended in Check funding convergence'))
                self.assertEqual(found['known_walk_values'], (60 - unmeasured) * per_year)
                self.assertEqual(found['first_yielding_sale_years']['workbook'], 2051)
                line = reconciled_line(found)
                self.assertIn(f'; that run ended in {year} (the search ended in Check funding convergence), so '
                              f'{unmeasured} years and {unmeasured * per_year:,} values from {year} are held to nothing '
                              'and not measured', line)
                self.assertNotIn('in no year', line)
        with self.ending(model, 2050, converge), self.assertRaisesRegex(ValueError, 'it ended in 2050'):
            reconcile(model, shown)
        REPORT.append('outcome 3 on the shipped example: the rule ending in 2051 (the workbook\'s first yielding sale) '
                      f'or 2060 holds 24 years and 2,304 values and names {36 * per_year:,} or {27 * per_year:,} values '
                      'as held to nothing; ending in 2050, a held year, is refused')

    def test_the_three_plans_at_the_money_cap_whose_cent_run_ends_are_pinned(self) -> None:
        """The Example with one money row at $1e12: rows 25, 26 and 27 run with the walk and end under the cent rule."""
        import test_risk_input_cap as capped  # noqa: PLC0415 - the population lives with the cap tests
        from risk_engine import money_cap  # noqa: PLC0415
        from risk_engine.facts import plan_facts  # noqa: PLC0415
        from risk_engine.plan_inputs import load_plan_inputs  # noqa: PLC0415
        from risk_engine.scenario import ScenarioError  # noqa: PLC0415

        ended, finished, stopped, refused = {}, [], [], []
        for row in money_cap.MONEY_ROWS:
            sheet, place = capped.entry(row)
            try:
                inputs = load_plan_inputs(baseline.WORKBOOK, overrides={sheet: {place: capped.CAP}})
            except ScenarioError:
                refused.append(row)
                continue
            model = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
            try:
                model.run(model.baseline_returns, audit=True)
            except ValueError:
                stopped.append(row)
                continue
            held = workbook_cent_requests.run(model, model.baseline_returns)
            if held.ended_year is None:
                finished.append(row)
            else:
                ended[row] = (held.ended_year, held.ended_reason)
        reason = 'the search ended in Check funding convergence'
        self.assertEqual(ended, {25: (2048, reason), 26: (2051, reason), 27: (2051, reason)})
        self.assertEqual((tuple(stopped), len(finished), refused), (capped.FUNDING_STOPS, 31, [30]))
        REPORT.append(f'at the $1e12 cap on the Example, one money row at a time: {len(stopped)} rows stop in the walk '
                      f'(rows {", ".join(map(str, stopped))}), {len(refused)} is refused at load (row 30), '
                      f'{len(finished)} finish under both rules, and {len(ended)} run with the walk while the cent rule '
                      f'ends: {ended}. No workbook was recalculated for these (not checked with Calc): a plan whose '
                      'rule ends before its first yielding sale is refused, one whose rule ends at or after it is '
                      'reconciled to that sale and the later years named as held to nothing')


class LineTests(TestCase):
    """T5: the line always says what the workbook was held to and what the walk moved."""

    def test_both_forms_of_the_walk_clause_word_for_word(self) -> None:
        """A plan the walk moves and one it does not."""
        self.assertEqual(
            reconciled_line(receipt('or-single')),
            "No-shock reconciliation passed for 36 of 36 years and 3,600 values; the workbook is held to the engine run "
            "under the workbook's own requests to the cent, not to the results shown: 90 of 3,600 values of the results "
            'shown differ from that run by more than 0.01, in 15 years from 2029, the largest by 0.99 at Projection!V10.')
        self.assertEqual(
            reconciled_line(receipt('audit-control-medicare')),
            "No-shock reconciliation passed for 5 of 5 years and 480 values; the workbook is held to the engine run "
            "under the workbook's own requests to the cent, not to the results shown, which differ from that run in "
            'none of 480 values by more than 0.01.')

    def test_the_receipt_holds_numbers_text_and_none_only(self) -> None:
        """T6: no row, run or model leaves ``reconcile``."""
        def plain(value: object) -> bool:
            """Say whether a value is a number, text, ``None`` or a dict of those."""
            if isinstance(value, dict):
                return all(isinstance(key, str) and plain(item) for key, item in value.items())
            return value is None or type(value) in (int, float, str)
        for name in names():
            self.assertTrue(plain(receipt(name)), name)

    def test_the_shown_against_workbook_count_is_kept(self) -> None:
        """The shipped example's 614 values of the results shown past a cent from the workbook stay in the receipt."""
        found = receipt('texas-example')
        self.assertEqual((found['shown_values_differing_from_workbook'], found['known_h2_values_differing'],
                          found['known_walk_values_differing']), (614, 551, 335))
        self.assertEqual(f'{found["shown_max_difference_from_workbook"]:.2f}', '3718.67')


class ShownResultsTests(TestCase):
    """T6, T7 (calls) and T8: nothing of the cent run reaches a shown figure, and the model is not changed."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the shipped example once."""
        cls.scenario = load_scenario(SHIPPED)

    def analysed(self, trials: int) -> dict[str, Any]:
        """Run the report on the shipped example."""
        return report.run_analysis(self.scenario, trials=trials, seed=1, volatility=1,
                                   source_sha256=self.scenario.workbook_sha256, workbook_calculation='Test')

    def test_the_cent_search_runs_once_per_reconciliation_whatever_the_trial_count(self) -> None:
        """One and five trials call the cent search the same number of times: the plan's years plus the retries."""
        original = workbook_cent_requests.solve_funding
        calls = [0]

        def counted(*arguments: Any, **options: Any) -> Any:
            """Count a cent search and make it."""
            calls[0] += 1
            return original(*arguments, **options)
        counts = []
        with patch.object(workbook_cent_requests, 'solve_funding', counted):
            for trials in (1, 5):
                calls[0] = 0
                self.analysed(trials)
                counts.append(calls[0])
            model = AnnualModel(self.scenario)
            calls[0] = 0
            model.run(model.baseline_returns, audit=True)
            walk_alone = calls[0]
            workbook_cent_requests.run(model, model.baseline_returns)
        self.assertEqual((counts[0], counts[1], walk_alone, calls[0]), (60, 60, 0, 60))
        self.assertEqual(len(model.periods), 60)
        REPORT.append(f'the cent search is called {counts[0]} times in a report of 1 trial and {counts[1]} in a report of '
                      '5 (60 plan years, one request each); 0 times by a run with the walk')

    def test_the_rule_is_set_on_a_copy_and_the_model_runs_the_same_before_and_after(self) -> None:
        """T8: no ``_request_rule`` on the model or the class after ``reconcile``; the run is equal by hex."""
        model = NativeAnnualModel(self.scenario)
        before = model.run(model.baseline_returns, audit=True)
        reconcile(model, before)
        after = model.run(model.baseline_returns, audit=True)
        self.assertEqual(baseline.number([year.audit for year in after.years]),
                         baseline.number([year.audit for year in before.years]))
        self.assertNotIn('_request_rule', vars(model))
        self.assertIsNone(AnnualModel._request_rule)
        self.assertIsNone(NativeAnnualModel._request_rule)

    def test_a_rule_left_on_the_model_would_be_seen(self) -> None:
        """Planted: the run setting the rule on the model itself, not a copy, leaves it there and moves the next run."""
        model = NativeAnnualModel(self.scenario)
        before = model.run(model.baseline_returns, audit=True)
        with patch.object(workbook_cent_requests.copy, 'copy', lambda given: given):
            workbook_cent_requests.run(model, model.baseline_returns)
        self.assertIn('_request_rule', vars(model))
        after = model.run(model.baseline_returns, audit=True)
        self.assertNotEqual([year.audit for year in after.years], [year.audit for year in before.years])

    def test_the_report_s_figures_do_not_depend_on_the_cent_run(self) -> None:
        """Every part of the report but its reconciliation equals a report whose model was never reconciled."""
        real = self.analysed(2)
        with patch.object(report, 'reconcile', lambda model, base, returns=None: dict(real['reconciliation'])) as _:
            never = self.analysed(2)
        self.assertEqual({key: value for key, value in real.items() if key != 'reconciliation'},
                         {key: value for key, value in never.items() if key != 'reconciliation'})
        self.assertEqual(real['reconciliation']['statement'], reconciled_line(real['reconciliation']))
        model = AnnualModel(self.scenario)
        self.assertEqual(real['baseline']['first_shortfall_age'],
                         model.run(model.baseline_returns, audit=True).first_failure_age)
        original = workbook_cent_requests.run

        def moved(model: Any, returns: Any) -> Any:
            """Return the cent run with every audited value a dollar higher."""
            held = original(model, returns)
            return replace(held, years=tuple(replace(year, audit=cells)
                                             for year, cells in zip(held.years, shifted(held.years, 1.0))))
        with patch.object(workbook_cent_requests, 'run', moved), \
                self.assertRaisesRegex(ValueError, 'The workbook first sells from the brokerage account with a yield in '
                                       '2051 and the engine in 2027'):
            self.analysed(1)


class OnlyCallerTests(TestCase):
    """T7 and the K-5 delete list, as a census of ``tools``."""

    def test_only_reconcile_imports_the_transitional_module(self) -> None:
        """One import under tools, inside ``annual.reconcile``; a planted second importer is found."""
        trees = list(tools_trees())
        self.assertEqual(importers(trees), [('annual.py', 'reconcile')])
        planted = (TOOLS / 'risk_engine' / 'planted.py',
                   ast.parse('from .workbook_cent_requests import run\n'))
        self.assertEqual(importers([*trees, planted]), [('annual.py', 'reconcile'), ('planted.py', None)])
        at_top = (TOOLS / 'risk_engine' / 'annual.py', ast.parse('from . import workbook_cent_requests\n'))
        self.assertEqual(importers([at_top]), [('annual.py', None)])

    def test_the_search_s_names_live_in_the_transitional_module_alone(self) -> None:
        """No other tools file defines, imports or reads a name of the search."""
        for path, tree in tools_trees():
            used = named_in(tree)
            if path.stem == MODULE:
                self.assertEqual([name for name in SEARCH_NAMES if name not in used], [])
                continue
            self.assertEqual(sorted(used.intersection(SEARCH_NAMES)), [], path.name)
        text = (TOOLS / 'risk_engine' / f'{MODULE}.py').read_text()
        self.assertTrue(text.startswith('"""TRANSITIONAL, deleted by unit K-5'))

    def test_what_k5_deletes_outside_the_module_has_no_other_reader(self) -> None:
        """Each left-behind function is read by the transitional module (and its own file) only; the seam by annual."""
        owners = {'certify_federal_search': {'tax.py'}, 'bad_rates': {'tax.py'},
                  'chart_rates': {'state_quote.py', 'shared_state_quote.py'}, 'marketplace_magi_at_agi': {'tax.py'},
                  '_request_rule': {'annual.py'}, 'RequestRuleEnded': {'annual.py'}}
        readers: dict[str, set[str]] = {name: set() for name in owners}
        for path, tree in tools_trees():
            used = named_in(tree)
            for name in owners:
                if name in used:
                    readers[name].add(path.name)
        for name, files in owners.items():
            self.assertEqual(readers[name], files | {f'{MODULE}.py'}, name)
        assigned = [path.name for path, tree in tools_trees() for node in ast.walk(tree)
                    if isinstance(node, ast.Attribute) and node.attr == '_request_rule'
                    and isinstance(node.ctx, ast.Store)]
        self.assertEqual(assigned, [f'{MODULE}.py'])
        bootstrap = (TOOLS / 'native_bootstrap.py').read_text()
        for key in ('base_held_to', 'base_known_walk_values', 'base_known_walk_values_differing',
                    'base_known_walk_max_difference'):
            self.assertEqual(bootstrap.count(f"'{key}'"), 1, key)
        REPORT.append('K-5 delete list: workbook_cent_requests.py whole; in annual.py RequestRuleEnded, '
                      '_request_rule, the returns parameter and the second run of reconcile, the held/shown split of '
                      'held_to_workbook and the walk, age and ended keys and clauses; in tax.py '
                      'certify_federal_search, bad_rates and marketplace_magi_at_agi (if the jump inventory no longer '
                      'reads it); every chart_rates; the four base_held_to / base_known_walk_* keys of '
                      'native_bootstrap; this test module and the walk pins of the Calc tests')


# Every file outside the unit tests that runs the engine with audited rows, or calls one of the holders:
# what it holds a workbook to. RECONCILE: through ``annual.reconcile`` (the cent run held, the walk counted).
# SHEET: the trial sheets or worksheet rows to the engine with the cent search put back, the walk counted
# beside it. NONE: no workbook cell is held to an engine value a request rule can move. WAITS: a Mac Excel
# capture against the Python reference, which cannot run until Excel may be driven again; the Excel runner
# asks cents and the reference walks, so it waits for unit K-5 (named in the pull request, not verified here).
RECONCILE, SHEET, NONE, WAITS = 'reconcile', 'sheet to the cent run', 'none', 'waits for K-5'
HOLDERS = {
    'tests/audit_cases.py': (RECONCILE,),
    'tests/brokerage_reference_check.py': (NONE,),
    'tests/california_policy_parity.py': (RECONCILE, SHEET),
    'tests/engine_fixture.py': (NONE,),
    'tests/florida_policy_parity.py': (RECONCILE, SHEET),
    'tests/irmaa_return_history_acceptance.py': (RECONCILE,),
    'tests/jump_inventory.py': (NONE,),
    'tests/multi_state_native_acceptance.py': (RECONCILE, WAITS),
    'tests/native_capture_acceptance.py': (SHEET,),
    'tests/native_excel_acceptance.py': (WAITS,),
    'tests/native_filing_bootstrap_acceptance.py': (RECONCILE,),
    'tests/native_model_acceptance.py': (SHEET,),
    'tests/one_time_expense_acceptance.py': (SHEET,),
    'tests/ordered_inputs_acceptance.py': (RECONCILE,),
    'tests/parity_fields.py': (NONE,),
    'tests/precision_moves.py': (NONE,),
    'tests/price_routes.py': (NONE,),
    'tests/python_baseline.py': (NONE,),
    'tests/schedule_cases.py': (NONE,),
    'tests/shared_state_verify.py': (RECONCILE, WAITS),
    'tests/single_native_profile_acceptance.py': (SHEET,),
    'tests/single_profile_acceptance.py': (RECONCILE,),
    'tests/state_filing_preview_acceptance.py': (RECONCILE, SHEET),
    'tests/survivor_floor_acceptance.py': (NONE,),
    'tests/texas_annual_preview_acceptance.py': (RECONCILE, SHEET),
    'tools/native_bootstrap.py': (RECONCILE,),
    'tools/risk_engine/annual.py': (RECONCILE,),
    'tools/risk_engine/market.py': (NONE,),
    'tools/risk_engine/report.py': (RECONCILE,),
    'tools/risk_engine/workbook_cent_requests.py': (NONE,),
}
# What a file of each kind must name: the route by which the cent run is what the workbook is held to.
ROUTES = {RECONCILE: ('reconcile(', 'reconcile_current(', 'bootstrap('),
          SHEET: ('funding_s3.undone()', 'h2_undone.undone()', 'validate_trial(')}
CALLS = ('audit=True', 'validate_trial(', 'compare_h2_rows(', 'reconcile(', 'reconcile_current(')


class HolderCensusTests(TestCase):
    """Every place that compares workbook cells with an engine run is listed with the run it holds."""

    def test_every_holder_is_listed_and_names_its_route_to_the_cent_run(self) -> None:
        """A file that runs audited rows or calls a holder must be in ``HOLDERS``; each kind names its route."""
        found = sorted(
            str(path.relative_to(ROOT)) for folder in ('tests', 'tools', 'tools/risk_engine')
            for path in (ROOT / folder).glob('*.py')
            if not path.name.startswith('test_') and any(call in path.read_text() for call in CALLS))
        self.assertEqual(found, sorted(HOLDERS))
        for name, kinds in HOLDERS.items():
            text = (ROOT / name).read_text()
            for kind in kinds:
                if kind in ROUTES:
                    self.assertTrue(any(route in text for route in ROUTES[kind]), (name, kind))
        # The three holders the council named hold the sheet to the cent run and count the walk beside it.
        for name in ('tests/native_model_acceptance.py', 'tests/single_native_profile_acceptance.py',
                     'tests/native_capture_acceptance.py'):
            text = (ROOT / name).read_text()
            self.assertIn('funding_s3.undone()', text, name)
            self.assertTrue('walk_moves(' in text or 'walked' in text, name)
        # The conversion check prices its year inside ``h2_undone.undone``; taking the solver by module attribute
        # lets that stage engine's cent search reach it. Imported by name it ran the walk on the rule before H2 and
        # stopped at a missed knot (seen in Calc: texas_annual_preview_acceptance and florida_policy_parity).
        conversions = (ROOT / 'tests' / 'florida_policy_parity.py').read_text()
        self.assertIn('funding_rules.solve_funding(', conversions)
        self.assertNotRegex(conversions, r'from risk_engine\.funding import [^\n]*\bsolve_funding\b')
        counts = Counter(kind for kinds in HOLDERS.values() for kind in kinds)
        waiting = sorted(name for name, kinds in HOLDERS.items() if WAITS in kinds)
        REPORT.append(f'holder census: {len(HOLDERS)} files outside the unit tests run audited rows or call a holder: '
                      f'{counts[RECONCILE]} hold through reconcile, {counts[SHEET]} hold sheets to the cent run, '
                      f'{counts[NONE]} hold no workbook cell a request rule can move, and {counts[WAITS]} compare a Mac '
                      f'Excel capture with the Python reference and wait for K-5 ({", ".join(waiting)})')
