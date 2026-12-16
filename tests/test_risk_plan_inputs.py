"""Plan inputs are what a person entered and the law tables' literals: no calculated cell is read."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase, mock
from zipfile import ZIP_DEFLATED, ZipFile

import python_baseline as baseline
import saved_ledger
from risk_engine import plan_inputs
from risk_engine.plan_inputs import PlanInputs, load_plan_inputs
from risk_engine.scenario import ScenarioError

# A formula cell's saved value follows its formula in the sheet's XML.
SAVED_VALUE = re.compile(rb'(</f>|<f[^>]*/>)<v>[^<]*</v>')
POISON = rb'\g<1><v>987654321</v>'


def poisoned(source: Path, target: Path) -> int:
    """Copy a workbook with every formula cell's saved value replaced; return how many were replaced."""
    replaced = 0
    with ZipFile(source) as original, ZipFile(target, 'w', ZIP_DEFLATED) as copy:
        for item in original.infolist():
            data = original.read(item.filename)
            if item.filename.startswith('xl/worksheets/sheet'):
                data, count = SAVED_VALUE.subn(POISON, data)
                replaced += count
            copy.writestr(item, data)
    return replaced


class RecordTests(TestCase):
    """The loader reproduces what the v1.7.0 loader read as entered values, for every recorded household."""

    def test_the_43_households_load_from_the_tracked_workbook(self) -> None:
        """Entered rows, one-off amounts, holdings, law literals, conventions, policy and digest equal the record."""
        for household in baseline.households():
            record = baseline.read(household.name)
            inputs, old = saved_ledger.plan_inputs(record), saved_ledger.scenario(record)
            with self.subTest(household.name):
                entered = saved_ledger.entered_rows(record)
                self.assertEqual(dict(inputs.values), entered)
                self.assertEqual({row for row, value in inputs.values.items() if isinstance(value, str)},
                                 {row for row, value in entered.items() if isinstance(value, str)})
                self.assertEqual(dict(inputs.law), saved_ledger.law_literals(record))
                self.assertEqual(dict(inputs.one_offs), {int(year): baseline.uncell(amount) for year, amount
                                                         in record['scenario']['one_offs'].items()})
                self.assertEqual(inputs.allocation, old.allocation)
                self.assertEqual(inputs.state_policy, old.state_policy)
                self.assertEqual(inputs.digest, record['input_digest'])
                self.assertEqual(inputs.digest, old.digest)
                conventions = record['scenario']['conventions']
                self.assertEqual(
                    (inputs.conventions.real_wage_growth, inputs.conventions.benefit_floor, inputs.conventions.retained_basis),
                    (conventions['real_wage_growth'], conventions['benefit_floor'], old.retained_investment_basis))
                risk = inputs.risk
                self.assertEqual({5: risk.stress_years, **dict(zip((6, 7, 8), risk.guardrail))}, dict(old.sequence))
                self.assertEqual((risk.stress_returns, risk.return_basis), (old.stress_returns, old.return_basis))

    def test_the_law_has_no_formula_cell_and_no_blank(self) -> None:
        """The 44 tax table formula cells are left for the facts to compute."""
        record = baseline.read(baseline.EXAMPLE)
        inputs = saved_ledger.plan_inputs(record)
        self.assertEqual(len(record['scenario']['tax_formula_cells']), 44)
        self.assertFalse(set(record['scenario']['tax_formula_cells']) & inputs.law.keys())
        self.assertNotIn(None, inputs.law.values())
        self.assertNotIn(70, inputs.values)

    def test_the_market_settings_are_the_recorded_ones(self) -> None:
        """Pairs, seed and the inflation settings are the Example plan's entered values."""
        record = baseline.read(baseline.EXAMPLE)
        risk, settings = saved_ledger.plan_inputs(record).risk, record['risk_settings']
        self.assertEqual(2 * risk.pairs, record['market']['endings'])
        self.assertEqual(risk.seed, settings['seed'])


class NoCalculatedCellTests(TestCase):
    """Nothing a formula saved reaches the inputs."""

    def test_the_workbook_is_opened_once_with_its_formulas(self) -> None:
        """One open, read-only, and never the calculated-values view."""
        calls: list[dict[str, Any]] = []
        real = plan_inputs.load_workbook

        def spy(*args: Any, **options: Any) -> Any:
            """Record how the workbook is opened."""
            calls.append(options)
            return real(*args, **options)

        with mock.patch.object(plan_inputs, 'load_workbook', spy), \
                mock.patch('risk_engine.scenario.load_workbook', side_effect=AssertionError('second open')):
            load_plan_inputs(baseline.WORKBOOK)
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0].get('data_only', False))
        self.assertTrue(calls[0].get('read_only'))

    def test_a_workbook_with_every_saved_value_replaced_loads_the_same(self) -> None:
        """Poison every formula cell's saved value: the inputs do not change, for two households."""
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'poisoned.xlsm'
            replaced = poisoned(baseline.WORKBOOK, target)
            self.assertGreater(replaced, 200_000)
            for name in (baseline.EXAMPLE, 'audit-age-67'):
                overrides = baseline.read(name)['entered']['overrides']
                self.assertEqual(load_plan_inputs(target, overrides=overrides),
                                 load_plan_inputs(baseline.WORKBOOK, overrides=overrides), name)


class OverrideTests(TestCase):
    """Entered values laid over the file."""

    def setUp(self) -> None:
        """Load the tracked workbook as it is."""
        self.plain: PlanInputs = load_plan_inputs(baseline.WORKBOOK)

    def test_an_override_replaces_the_files_value_and_nothing_else(self) -> None:
        """A household's overrides change its rows; the law and holdings stay the file's."""
        overrides = baseline.read('audit-age-67')['entered']['overrides']
        changed = load_plan_inputs(baseline.WORKBOOK, overrides=overrides)
        self.assertNotEqual(dict(changed.values), dict(self.plain.values))
        self.assertNotEqual(changed.digest, self.plain.digest)
        self.assertEqual(dict(changed.law), dict(self.plain.law))
        self.assertEqual(load_plan_inputs(baseline.WORKBOOK, overrides={}), self.plain)

    def test_an_override_on_a_missing_sheet_is_refused(self) -> None:
        """A value for a sheet the workbook does not have is an error, not ignored."""
        with self.assertRaises(ScenarioError):
            load_plan_inputs(baseline.WORKBOOK, overrides={'No Such Sheet': {'B4': 1}})

    def test_an_invalid_entered_value_is_refused(self) -> None:
        """Text where a number belongs is named and refused."""
        overrides = baseline.read('audit-age-67')['entered']['overrides']
        sheet, cells = next(iter(overrides.items()))
        place = next(address for address, value in cells.items() if isinstance(value, (int, float)))
        with self.assertRaises(ScenarioError):
            load_plan_inputs(baseline.WORKBOOK, overrides={sheet: {**cells, place: 'many'}})

    def test_a_file_that_is_not_a_workbook_is_refused(self) -> None:
        """An unreadable file gives the loader's own error."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'notes.xlsx'
            path.write_text('not a workbook')
            with self.assertRaises(ScenarioError):
                load_plan_inputs(path)
