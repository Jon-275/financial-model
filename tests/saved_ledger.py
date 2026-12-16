"""Read the calculated cells of a v1.7.0 workbook: the oracle for facts computed from entered inputs.

Test-only. The engine computes its facts from entered inputs; the cells a recalculated
workbook saved are what those facts are compared with. The cells come from the frozen
record ``tests/golden/python_v170`` (no workbook, no LibreOffice) or from a recalculated
workbook file, which is read with the scenario loader and so is still refused when its
saved cells do not fit its inputs.

Every household's entered inputs are the tracked workbook's with the record's overrides laid
over them, read from the formula view only. The tracked file's own calculated cells belong
to the Example plan, so for every other household they are another household's: a fact that
was still read from a calculated cell could not match the record.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import python_baseline as baseline
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.plan_inputs import PlanInputs, load_plan_inputs
from risk_engine.scenario import Cell, Scenario, load_state_runtime_scenario

Record = Mapping[str, Any]
# Validation results the v1.7.0 loader required to read OK; they have no value to compute.
GATE_ROWS = (71, 99, 125, 129)
# Simple-budget healthcare cells that hold the year's Medicare surcharge: a result, not a fact.
SURCHARGE_CELLS = (('Healthcare', 'L'), ('Healthcare', 'P'))


def plan_inputs(record: Record) -> PlanInputs:
    """Load a recorded household's entered inputs from the tracked workbook, never recalculated."""
    return load_plan_inputs(baseline.WORKBOOK, overrides=record['entered']['overrides'])


def scenario(record: Record) -> Scenario:
    """Return the scenario the v1.7.0 loader produced, holding the saved cells the engine read."""
    return baseline.scenario_from(record)


def load(workbook: Path) -> Scenario:
    """Read a recalculated workbook's saved cells; a file whose cells do not fit its inputs is refused."""
    return load_state_runtime_scenario(workbook)


def model(record: Record) -> NativeAnnualModel:
    """Build the v1.7.0 model of a recorded household from its saved cells."""
    return NativeAnnualModel(scenario(record))


def entered_rows(record: Record) -> dict[int, Cell]:
    """Return the ``Inputs`` rows the v1.7.0 loader read as entered values."""
    stored = record['scenario']
    calculated = set(stored['calculated_input_rows'])
    return {int(row): baseline.uncell(value) for row, value in stored['inputs'].items() if int(row) not in calculated}


def law_literals(record: Record) -> dict[str, Cell]:
    """Return the tax table cells that are literals: everything the loader read but the formula cells."""
    stored = record['scenario']
    formulas = set(stored['tax_formula_cells'])
    return {place: baseline.uncell(value) for place, value in stored['tax'].items() if place not in formulas}


def calculated_inputs(record: Record) -> Iterator[tuple[int, Cell]]:
    """Yield each ``Inputs`` row the v1.7.0 loader read from a calculated cell."""
    stored = record['scenario']
    for row in stored['calculated_input_rows']:
        yield row, baseline.uncell(stored['inputs'][str(row)])


def tax_formulas(record: Record) -> Iterator[tuple[str, Cell]]:
    """Yield each tax table formula cell the v1.7.0 loader read."""
    stored = record['scenario']
    for place in stored['tax_formula_cells']:
        yield place, baseline.uncell(stored['tax'][place])


def opening_cells(record: Record) -> Iterator[tuple[str, str, Cell]]:
    """Yield each opening-row cell the v1.7.0 engine read: sheet, column and value."""
    for sheet, cells in record['facts']['opening'].items():
        for column, value in cells.items():
            yield sheet, column, baseline.uncell(value)


def year_cells(record: Record) -> Iterator[tuple[str, str, int, Cell]]:
    """Yield each annual cell the v1.7.0 engine read: sheet, column, position of the year and value."""
    for sheet, columns in record['facts']['years'].items():
        for column, values in columns.items():
            for position, value in enumerate(values):
                yield sheet, column, position, baseline.uncell(value)


def same(computed: object, saved: object) -> bool:
    """Say whether a computed value is the saved cell: numbers by hex, anything else by equality."""
    if isinstance(computed, (int, float)) and isinstance(saved, (int, float)):
        return not isinstance(computed, bool) and not isinstance(saved, bool) and float(computed).hex() == float(saved).hex()
    return not isinstance(computed, (int, float)) and not isinstance(saved, (int, float)) and computed == saved
