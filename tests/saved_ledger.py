"""Read the calculated cells of a v1.7.0 workbook: the oracle for facts computed from entered inputs.

Test-only. The engine computes its facts from entered inputs; the cells a recalculated
workbook saved are what those facts are compared with. ``SavedModel`` is the v1.7.0 model:
it builds each year from the saved cells with the code the engine used until it moved to
facts, and is kept here as the oracle for that move. The cells come from the frozen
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
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import python_baseline as baseline
from filing_profile import PROFILE_ROW
from irmaa_history import HISTORY, projected_return_status
from payroll_policy import PayrollReturnQuote
from risk_engine.annual import Period, State
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.plan_inputs import PlanInputs, load_plan_inputs
from risk_engine.scenario import Cell, Scenario, YearSnapshot, is_joint_plan_survivor, load_state_runtime_scenario
from roth_contributions import annual_limits

Record = Mapping[str, Any]
# Validation results the v1.7.0 loader required to read OK; they have no value to compute.
GATE_ROWS = (71, 99, 125, 129)
# Simple-budget healthcare cells that hold the year's Medicare surcharge: a result, not a fact.
SURCHARGE_CELLS = (('Healthcare', 'L'), ('Healthcare', 'P'))


_LOADED: dict[str, PlanInputs] = {}


def plan_inputs(record: Record) -> PlanInputs:
    """Load a recorded household's entered inputs from the tracked workbook, never recalculated.

    Each household is read from the file once in a test run; the inputs cannot be changed.
    """
    name = record['household']
    if name not in _LOADED:
        _LOADED[name] = load_plan_inputs(baseline.WORKBOOK, overrides=record['entered']['overrides'])
    return _LOADED[name]


def forget_inputs() -> None:
    """Forget every household's kept inputs, so the next read loads them from the workbook again."""
    _LOADED.clear()


def scenario(record: Record) -> Scenario:
    """Return the scenario the v1.7.0 loader produced, holding the saved cells the engine read."""
    stored = record['scenario']
    one_offs = {int(year): baseline.unnumber(amount) for year, amount in stored['one_offs'].items()}
    return replace(baseline.scenario_from(record), one_offs=MappingProxyType(one_offs), **stored['conventions'])


def load(workbook: Path) -> Scenario:
    """Read a recalculated workbook's saved cells; a file whose cells do not fit its inputs is refused."""
    return load_state_runtime_scenario(workbook)


class SavedModel(NativeAnnualModel):
    """The v1.7.0 model: every year and the opening position read from a workbook's saved cells."""

    def __init__(self, scenario: Scenario, *,
                 confirmed_payroll: Mapping[int, PayrollReturnQuote] | None = None) -> None:
        """Build the annual ledger from the saved rows of a scenario, as v1.7.0 did."""
        self.scenario = scenario
        inputs, tax = scenario.inputs, scenario.tax
        self.inputs = inputs
        opening_year = int(_number(scenario.opening_projection['B']))
        self.tables = self._tax_tables(scenario, tuple(row.year for row in scenario.years), opening_year)
        self.owner = int(inputs[97]) - 1
        self.detailed_health = inputs[101] == 1
        self.retirement_age = int(inputs[10])
        self.opening_year = opening_year
        self.opening_age = int(inputs[8])
        self.sepp_start = max(1, self.retirement_age - self.opening_age)
        self.sepp_owner_age = int(inputs[8 + self.owner]) + self.sepp_start
        self.surcharges = tuple(tax[f'E{row}'] for row in range(89, 95))
        self.irmaa_single = tuple(tax[f'B{row}'] for row in range(182, 188))
        self.irmaa_joint = tuple(tax[f'B{row}'] for row in range(89, 95))
        self.rmd_divisors = (27.4, *(tax[f'B{row}'] for row in range(99, 132)),
                             *(tax[f'H{row}'] for row in range(99, 114)))
        wages = {row.year: (_number(row.projection['BT']), _number(row.projection['BU'])) for row in scenario.years}
        self._bind(tuple(self._period(row) for row in scenario.years), wages, confirmed_payroll)

    def _opening_state(self) -> State:
        """Start a run from the saved opening row."""
        p, r = self.scenario.opening_projection, self.scenario.opening_roth
        ownership = self.scenario.brokerage_ownership
        lookback = ((self.inputs[122], self.inputs[123]) if self.detailed_health
                    else (p['AK'] + p['AG'],) * 2)
        if ownership is not None and any((p['BE'], p['BG'], *(r[c] for c in ('AI', 'AJ', 'AK', 'AL')))):
            raise ValueError('The owned brokerage check requires zero opening retirement and HSA balances.')
        workplace_years = None
        if self.confirmed_payroll:
            first, second = (int(self.inputs[row]) for row in (93, 94))
            workplace_years = (first or (None if r['AK'] else 0), second or (None if r['AL'] else 0))
        return State(p['BC'], p['BD'], p['BE'], p['BG'],
                     tuple(r[c] for c in ('AI', 'AJ', 'AK', 'AL')),
                     (r['AC'], r['AD']), (r['AE'], r['AF']), (r['AG'], r['AH']),
                     (int(r['N']), int(r['O'])), p['BW'], p['BY'], lookback,
                     brokerage_ownership=ownership, first_workplace_roth_year=workplace_years)

    def _period(self, row: YearSnapshot) -> Period:
        """Build one year from its saved cells, with the arithmetic of the v1.7.0 engine."""
        i, p, h = self.inputs, row.projection, row.health
        age, spouse_age = int(p['C']), int(p['D'])
        owner_age = (age, spouse_age)[self.owner]
        working, filing_status = p['E'] == 'Working', p['F']
        year_tax = self.tables.for_year(row.year, i[14], p['H'], filing_status, age, spouse_age)
        single_filer = filing_status == 'Single'
        primary_only = i.get(PROFILE_ROW) == 'Single'
        survivor = not primary_only and is_joint_plan_survivor(int(p['A']), age, i[54])
        has_spouse = not (primary_only or survivor)
        baseline_returns = self.scenario.account_returns(retired=not working)
        fixed = i[38] * (1 if row.year < i[39] else i[40] / 12 if row.year == i[39] else 0)
        fixed *= i[56] if survivor else 1
        wages, deferral, hsa_contribution, match = (p[c] for c in ('I', 'J', 'K', 'L'))
        ss, other, exempt = (p[c] for c in ('N', 'O', 'AG'))
        payroll, sdi = year_tax.payroll_taxes(p['BT'], p['BU'])
        cash_income = wages - deferral - hsa_contribution + ss + other * i[86] + exempt * i[89]
        if self.detailed_health:
            medicare_count = int(h['W'] + h['X'])
            return_status = projected_return_status(i, int(p['A'])) if HISTORY[0].status in i else h['Z']
            irmaa_single = return_status == 'Single'
            medical = sum(h[c] for c in 'FGHIJK')
            owner_alive = i[121] == 1 or has_spouse
            surcharge_qualifies = not working and owner_alive and (age if i[121] == 1 else spouse_age) >= 65
            qualified = 0
            if not working and owner_alive:
                qualified = h['H'] + h['I'] + h['K'] * i[124]
                qualified += (h['F'] if h['D'] == 'COBRA' else 0)
                qualified += (h['G'] if h['E'] == 'COBRA' else 0)
                if surcharge_qualifies:
                    medical_index = (1 + i.get(132, i[14])) ** p['A']
                    qualified += (h['W'] * i[108] + h['X'] * i[109]) * medical_index
            legacy_irmaa_count = 0
        else:
            medicare_count = 0
            irmaa_single = single_filer
            legacy_irmaa_count = (1 + int(has_spouse and spouse_age >= 65)) if age >= 65 else 0
            if 130 in i:
                legacy_irmaa_count = int(not working) * (int(age >= 65) + int(has_spouse and spouse_age >= 65))
            medical = p['AY'] if working else h['P'] - h['L']
            qualified, surcharge_qualifies = (medical, True) if not working else (0, False)
        divisor = (self.rmd_divisors[min(owner_age, 120) - 72]
                   if owner_age >= max(72, i[67]) else 0)
        sepp = (i[68] == 1 and not working and self.sepp_owner_age < 60
                and owner_age < max(60, self.sepp_owner_age + 5))
        limits = annual_limits(self.scenario.tax, row.year, p['H'], i[14], single_filer)
        if limits is None:
            limit, catchup = (self.scenario.tax[c] * p['G'] for c in ('B61', 'B62'))
            roth_phaseout = None
        else:
            limit, catchup, low, high = limits
            roth_phaseout = (low, high)
        return Period(
            row, year_tax, age, spouse_age, owner_age, working, filing_status, survivor, has_spouse,
            p['G'], p['H'], baseline_returns,
            wages, deferral, hsa_contribution, match, ss, other, exempt, payroll, sdi, cash_income,
            p['AW'], max(0, p['AW'] - fixed), p['AX'], medical, qualified, medicare_count,
            surcharge_qualifies, legacy_irmaa_count, irmaa_single, (h['M'], h['N'], h['O']),
            i[35] * p['G'] if working else 0,
            (limit + (catchup if age >= 50 else 0),
             limit + (catchup if spouse_age >= 50 else 0) if has_spouse else 0), roth_phaseout,
            i[91] if has_spouse else 1, divisor, sepp, p['BT'], i[14],
        )


def _number(value: object) -> float:
    """Return a saved numeric cell."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('Expected a saved number.')
    return value


def model(record: Record) -> SavedModel:
    """Build the v1.7.0 model of a recorded household from its saved cells."""
    return SavedModel(scenario(record))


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
