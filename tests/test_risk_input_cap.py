"""Hold the cap on money inputs: one bound, one status, every site (owner ruling of 2026-12-16, round 3, item 2).

States: a money input is admitted or refused. Nothing else changes: an admitted plan runs as
before, and the populations of the stage S2 record are held to it by hex, with the count of
refusals, in ``test_risk_s2_record``.

Invariants:

1. A money value ``x`` is admitted exactly when ``abs(x) <= MONEY_CAP`` (1e12). Plus and minus
   1e12 are admitted; the next double above, one dollar above, minus one dollar beyond, NaN and
   both infinities are refused with ``InputAboveCap``, whose text names the field, the value and
   the cap. Text, a blank and a truth value are not numbers and are left to the other checks.
2. Every field of ``PlanInputs`` and ``Scenario``, read from their type annotations, is
   classified as money or not, with the reason. Each money field refuses a planted value
   through its constructor and names itself; so does each money row of a row mapping, and the
   survivor's benefit in row 55, which the reader stores in dollars (share times row 44).
3. The money rows are the ``Inputs`` rows the workbook shows in dollars, plus the named
   healthcare amounts, Marketplace benchmarks, dated Medicare incomes and loss carryforwards.
4. A one-time expense is capped cell by cell. The constructors hold yearly totals and bound
   each by the most eight admitted cells add to, so two expenses of one year below the cap load.
5. Each reading site refuses before anything else is read and names the workbook cell:
   ``read_plan_inputs``, ``load_scenario``, ``load_state_runtime_scenario``,
   ``read_filing_candidate_scenario`` and ``read_state_runtime_scenario``. Each admits the cap.
   The two constructors name the field. Seven sites in all. Each scenario column is read for
   its choice in ``B4``, and an ``Inputs`` sheet that ends early is a ``ScenarioError``, as before.
6. The Python run shows the status to the person who runs it: ``run_risk`` stops with
   "Risk analysis stopped. InputAboveCap: ...".
7. At the cap, the Example's base plan runs, or stops with a named error. Each money row that
   stops is named here. A run that ends holds no NaN or infinity in any number, its audited
   workings included. Each row that runs is compared with the Example's own run and counted as
   moving the result, moving only the workings, or not used by the Example, so a row the Example
   does not use is never counted as priced at the cap. Each stop has one cause, checked here:
   the released search brackets the draw between 0 and the year's full capacity and halves it
   at most 49 times, and the bracket ends wider than 0.005 dollars exactly when it starts wider
   than 0.005 x 2**49 (2.815e12). A 1e12 input grows the year's capacity past that, so the
   search reports that it did not converge. The cap admits these plans; it is not their cause.

8. The two workbook reader sites are counted on a population, the 23 audit cases, and refuse
   none; the S2 record's populations load from recorded files and reach only the constructors.

A workbook file cannot hold a NaN (openpyxl reads none), so the two readers that open a file
are given one dollar above, minus one dollar beyond and the cap; NaN reaches the two readers
that take open workbooks, ``read_plan_inputs`` and the constructors.
"""

from __future__ import annotations

import contextlib
import io
import importlib
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Any, ClassVar
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import audit_cases as audit
import input_order
import python_baseline as baseline
import run_risk
import saved_ledger
from risk_engine import money_cap as cap
from risk_engine.annual import _scenario_of
from risk_engine.facts import plan_facts
from risk_engine.funding import _FundingSearch
from risk_engine.missouri_editable_tax import MissouriAtParFacts
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.owned_brokerage import BrokerageAmounts, BrokerageOwnership
from risk_engine.plan_inputs import PlanInputs, _Book, load_plan_inputs
from risk_engine.scenario import (
    SCENARIO_INPUT_ROWS, Scenario, ScenarioError, load_scenario, load_state_runtime_scenario,
    read_filing_candidate_scenario, read_state_runtime_scenario,
)
from xlsx_values import write_values

CAP = cap.MONEY_CAP
ABOVE = CAP + 1
NEXT = math.nextafter(CAP, math.inf)
REFUSED = (ABOVE, NEXT, -ABOVE, -NEXT, math.nan, math.inf, -math.inf)
# The money rows that are not shown in dollars on the workbook, and a word each label holds.
NOT_SHOWN_IN_DOLLARS = {**dict.fromkeys(range(106, 112), 'premium'), **dict.fromkeys(range(112, 116), 'costs'),
                        118: 'benchmark', 119: 'benchmark', 120: 'benchmark', 122: 'income', 123: 'income',
                        127: 'carryforward', 128: 'carryforward'}
# Measured on the Example: at the cap, these money rows stop the base plan in the funding search,
# and row 30 is refused because the accessible Roth basis then exceeds the Roth balance.
FUNDING_STOPS = (12, 25, 26, 27, 33, 46, 52)
# Measured on the Example: of the rows that run at the cap, these move a balance, shortfall or cut;
# row 49 moves only the audited workings (the income ceiling's headroom in Projection column U); the
# rest leave the run unchanged, as the Example does not use them. Likely reasons, not each checked:
# detailed healthcare and long-term care are off, the withdrawal order is 1, and the plan is not in California.
MOVE_THE_RESULT = (31, 32, 34, 35, 36, 37, 38, 42, 43, 44, 47, 51, 127)
MOVE_ONLY_THE_WORKINGS = (49,)
NOT_USED_BY_THE_EXAMPLE = (59, 62, *range(106, 116), 118, 119, 120, 122, 123, 128)
# The widest bracket the released search's 49 halvings close to its 0.005-dollar convergence test.
BISECTION_REACH = 0.005 * 2 ** 49
SEEN: dict[str, Any] = {}


def tearDownModule() -> None:
    """Print what was found, so that a figure in a description comes from a run."""
    if SEEN:
        print(f'\nmoney cap: {SEEN.get("fields", "?")}; {SEEN.get("sites", 0)} sites refuse and admit the cap; '
              f'at the cap the Example runs with {SEEN.get("ran", "?")} of {len(cap.MONEY_ROWS)} money rows, '
              f'stops in the funding search with rows {SEEN.get("stops", "?")} and refuses row 30 as an input error')
        if 'moved' in SEEN:
            print('money cap, of the rows that run at the cap: ' + SEEN['moved'] + f'; {SEEN["numbers"]} numbers in '
                  f'those runs, {SEEN["non_finite"]} not finite')
        if 'readers' in SEEN:
            print('money cap, reader sites on the audit cases: ' + SEEN['readers'])
        if 'widths' in SEEN:
            print('money cap, cause of each funding stop: the search starts from a bracket of '
                  f'{SEEN["widths"][0]:.4g} to {SEEN["widths"][1]:.4g} dollars, wider than the '
                  f'{BISECTION_REACH:.4g} its 49 halvings close to 0.005 dollars')


def numbers(value: object, where: str = 'result') -> list[tuple[str, float | Decimal]]:
    """Return every float and Decimal inside a run's result, with where it sits, walking dataclasses, mappings and sequences."""
    if isinstance(value, (float, Decimal)):
        return [(where, value)]
    if isinstance(value, Mapping):
        return [found for key, item in value.items() for found in numbers(item, f'{where}[{key!r}]')]
    if isinstance(value, (list, tuple)):
        return [found for index, item in enumerate(value) for found in numbers(item, f'{where}[{index}]')]
    if is_dataclass(value) and not isinstance(value, type):
        return [found for field in fields(value) for found in numbers(getattr(value, field.name), f'{where}.{field.name}')]
    return []


def non_finite(value: object) -> list[str]:
    """Name every number inside a run's result that is NaN or an infinity."""
    return [where for where, number in numbers(value)
            if not (number.is_finite() if isinstance(number, Decimal) else math.isfinite(number))]


def example() -> PlanInputs:
    """Return the Example's entered inputs."""
    return saved_ledger.plan_inputs(baseline.read(baseline.EXAMPLE))


def entry(row: int, column: str = 'D') -> tuple[str, str]:
    """Return the tracked workbook's sheet and cell of a selected-scenario entry."""
    return input_order.literal_location(f'{column}{row}', ordered=True)


def refused(case: TestCase, field: str, call: Any) -> None:
    """Require ``call`` to stop with ``InputAboveCap`` naming ``field``."""
    with case.assertRaises(cap.InputAboveCap) as stopped:
        call()
    case.assertEqual(stopped.exception.field, field)
    case.assertTrue(str(stopped.exception).startswith(f'InputAboveCap: {field} is '), str(stopped.exception))
    case.assertIn('1,000,000,000,000 dollars', str(stopped.exception))


class RuleTests(TestCase):
    """One bound, inclusive at the cap, and one status."""

    def test_the_cap_is_admitted_and_the_next_double_is_refused(self) -> None:
        """Plus and minus 1e12 pass in each number type; one unit in the last place beyond is refused."""
        for value in (CAP, -CAP, 0, 0.0, -0.0, 10**12, Decimal(10**12), Fraction(10**12), Decimal('-1E+12')):
            with self.subTest(value=value):
                cap.check_money('x', value)
        for value in (*REFUSED, 10**12 + 1, Decimal('1000000000000.01'), Fraction(10**12 + 1, 1), Decimal('-1E+13')):
            with self.subTest(value=value):
                refused(self, 'x', lambda: cap.check_money('x', value))
        self.assertEqual(NEXT - CAP, math.ulp(CAP))

    def test_nan_and_infinity_are_refused_by_the_same_test(self) -> None:
        """NaN of each kind and both infinities fail ``abs(x) <= cap`` and are refused as above the cap."""
        for value in (math.nan, -math.nan, math.inf, -math.inf, Decimal('NaN'), Decimal('sNaN'), Decimal('Infinity')):
            with self.subTest(value=value):
                refused(self, 'x', lambda: cap.check_money('x', value))

    def test_what_is_not_a_number_is_left_to_the_other_checks(self) -> None:
        """A blank, text and a truth value are not money numbers."""
        for value in (None, '', 'Single', True, False):
            cap.check_money('x', value)

    def test_the_status_names_the_field_the_value_and_the_cap(self) -> None:
        """The text a person sees."""
        self.assertEqual(str(cap.InputAboveCap('Inputs!D25', ABOVE)),
                         'InputAboveCap: Inputs!D25 is 1,000,000,000,001.0. A money input must be a number from '
                         '-1,000,000,000,000 to 1,000,000,000,000 dollars.')
        self.assertTrue(issubclass(cap.InputAboveCap, ValueError))
        self.assertFalse(issubclass(cap.InputAboveCap, ScenarioError))


class InventoryTests(TestCase):
    """Every field of the two input shapes is classified, and each money field is checked by its constructor."""

    def test_every_annotated_field_is_classified(self) -> None:
        """The fields come from the type annotations; one that is not classified fails here."""
        found = []
        for shape in (PlanInputs, Scenario):
            with self.subTest(shape=shape.__name__):
                self.assertEqual(set(shape.__annotations__), set(cap.FIELDS[shape.__name__]))
                found += [f'{shape.__name__}.{name}' for name, sort in cap.FIELDS[shape.__name__].items()
                          if isinstance(sort, cap.Money)]
        self.assertEqual(found, ['PlanInputs.values', 'PlanInputs.one_offs', 'Scenario.inputs',
                                 'Scenario.brokerage_ownership', 'Scenario.missouri_at_par', 'Scenario.one_offs'])
        SEEN['fields'] = (f'{len(found)} money fields of {sum(map(len, cap.FIELDS.values()))} '
                          f'({", ".join(found)}), {len(cap.MONEY_ROWS)} money rows')

    def test_the_money_rows_are_the_dollar_rows_and_the_named_amounts(self) -> None:
        """Every scenario row shown in dollars is a money row; every other money row is a named amount."""
        book = load_workbook(baseline.WORKBOOK, read_only=True)
        try:
            cells = {row: (cells[0].value, cells[3].number_format)
                     for row, cells in enumerate(book['Inputs'].iter_rows(min_row=1, max_row=128, max_col=4), 1)}
        finally:
            book.close()
        dollars = {row for row in SCENARIO_INPUT_ROWS if cells[row][1].startswith('\\$')}
        self.assertEqual(len(dollars), 23)
        self.assertEqual(set(cap.MONEY_ROWS) - dollars, set(NOT_SHOWN_IN_DOLLARS))
        self.assertLessEqual(dollars, set(cap.MONEY_ROWS))
        for row, word in NOT_SHOWN_IN_DOLLARS.items():
            self.assertIn(word, cells[row][0].lower(), row)
        self.assertEqual(len(cap.MONEY_ROWS), len(set(cap.MONEY_ROWS)))

    def test_plan_inputs_refuses_each_money_row_and_each_expense(self) -> None:
        """The constructor, for a caller that builds the inputs directly: every money row, an expense, NaN."""
        inputs = example()
        for row in (*cap.MONEY_ROWS, cap.SURVIVOR_BENEFIT_ROW):
            for value in (ABOVE, math.nan):
                planted = MappingProxyType({**inputs.values, row: value})
                refused(self, f'PlanInputs.values[{row}]', lambda: replace(inputs, values=planted))
        replace(inputs, values=MappingProxyType({**inputs.values, 8: ABOVE}))  # an age is no money row
        total = cap.EXPENSE_TOTAL_CAP
        for value in (math.nextafter(total, math.inf), -total - 1, math.nan):
            with self.assertRaises(cap.InputAboveCap) as stopped:
                replace(inputs, one_offs=MappingProxyType({2030: value}))
            self.assertEqual(stopped.exception.field, 'PlanInputs.one_offs[2030]')
            self.assertIn("A year's one-time expenses must be a number from -8,000,000,000,000 to "
                          '8,000,000,000,000 dollars.', str(stopped.exception))
        replace(inputs, values=MappingProxyType({**inputs.values, 25: CAP}), one_offs=MappingProxyType({2030: total}))
        SEEN['sites'] = SEEN.get('sites', 0) + 1

    def test_scenario_refuses_each_money_field(self) -> None:
        """The constructor, for a caller that builds a scenario directly: rows, expenses, owned amounts."""
        scenario = _scenario_of(example())
        for row in (*cap.MONEY_ROWS, cap.SURVIVOR_BENEFIT_ROW):
            refused(self, f'Scenario.inputs[{row}]',
                    lambda: replace(scenario, inputs=MappingProxyType({**scenario.inputs, row: ABOVE})))
        with self.assertRaises(cap.InputAboveCap) as stopped:
            replace(scenario, one_offs=MappingProxyType({2030: math.nan}))
        self.assertEqual(stopped.exception.field, 'Scenario.one_offs[2030]')
        replace(scenario, one_offs=MappingProxyType({2030: cap.EXPENSE_TOTAL_CAP}))
        large, cent = Decimal(10**12 + 1), Decimal('0.01')
        refused(self, 'Scenario.brokerage_ownership.accounts[1].basis', lambda: replace(
            scenario, brokerage_ownership=BrokerageOwnership(
                (BrokerageAmounts(cent, cent), BrokerageAmounts(cent, large)), 1, 2)))
        owners = (MissouriIncomeByOwner(age=63, federal_ordinary_before_social_security=ABOVE,
                                        federal_qualified_dividends=0, federal_net_capital_gain=0,
                                        gross_social_security=0),)
        refused(self, 'Scenario.missouri_at_par.owners[0].federal_ordinary_before_social_security', lambda: replace(
            scenario, missouri_at_par=MissouriAtParFacts(year=2027, owners=owners, full_year_residents=True,
                                                         standard_deduction=True)))
        whole = Decimal(10**12)
        replace(scenario, inputs=MappingProxyType({**scenario.inputs, 25: -CAP}),
                brokerage_ownership=BrokerageOwnership((BrokerageAmounts(whole, whole),), 1, 1))
        SEEN['sites'] = SEEN.get('sites', 0) + 1


class ReaderTests(TestCase):
    """Each reading site refuses before anything else is read, names the cell, and admits the cap."""

    directory: ClassVar[TemporaryDirectory[str]]
    files: ClassVar[dict[str, Path]]

    @classmethod
    def setUpClass(cls) -> None:
        """Write copies of the tracked workbook with the selected taxable balance one dollar above, beyond and at the cap."""
        cls.directory = TemporaryDirectory(prefix='money-cap-')
        cls.files = {}
        for name, value in (('above', ABOVE), ('beyond', -ABOVE), ('at', CAP)):
            cls.files[name] = Path(cls.directory.name) / f'{name}.xlsm'
            write_values(baseline.WORKBOOK, cls.files[name], {'Inputs': {'D25': value}})

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the copies."""
        cls.directory.cleanup()

    def test_read_plan_inputs(self) -> None:
        """The plan inputs reader: an entry, an expense amount, NaN and minus beyond, each named; the cap loads."""
        for row, column, value in ((25, 'D', ABOVE), (25, 'D', math.nan), (36, 'D', -ABOVE), (75, 'C', ABOVE),
                                   (122, 'D', NEXT)):
            sheet, place = entry(row, column)
            refused(self, f'Inputs!{column}{row}',
                    lambda: load_plan_inputs(baseline.WORKBOOK, overrides={sheet: {place: value}}))
        sheet, place = entry(25)
        self.assertEqual(load_plan_inputs(baseline.WORKBOOK, overrides={sheet: {place: CAP}}).values[25], CAP)
        SEEN['sites'] = SEEN.get('sites', 0) + 1

    def test_the_selected_scenario_column_is_read(self) -> None:
        """With scenario 2 or 3 chosen in ``B4``, the reader checks column E or F and names it."""
        choice_sheet, choice = input_order.literal_location('B4', ordered=True)
        for selected, column in ((2, 'E'), (3, 'F')):
            sheet, place = entry(25, column)
            overrides: dict[str, dict[str, Any]] = {choice_sheet: {choice: selected}}
            overrides.setdefault(sheet, {})[place] = 2 * CAP
            with self.subTest(selected=selected):
                refused(self, f'Inputs!{column}25', lambda: load_plan_inputs(baseline.WORKBOOK, overrides=overrides))

    def test_two_expenses_of_one_year_each_below_the_cap_load(self) -> None:
        """The cap is on each expense cell; two of one year add up above it and still load."""
        overrides: dict[str, dict[str, Any]] = {}
        for row in (75, 76):
            for column, value in (('B', 2030), ('C', 0.6 * CAP)):
                sheet, place = entry(row, column)
                overrides.setdefault(sheet, {})[place] = value
        self.assertEqual(load_plan_inputs(baseline.WORKBOOK, overrides=overrides).one_offs[2030], 1.2 * CAP)

    def test_an_inputs_sheet_that_ends_early_is_a_scenario_error(self) -> None:
        """A sheet with no row 128, or no row 4, reads as blank there; the readers stop as they did before the cap."""
        with TemporaryDirectory(prefix='money-cap-short-') as directory:
            for selected in (None, 1, 2, 3):
                book = Workbook()
                sheet = book.active
                sheet.title = 'Inputs'
                sheet['A2'] = 'Scenario'
                if selected is not None:
                    sheet['B4'] = selected
                for name in ('Risk_Data', 'Risk_Settings'):
                    book.create_sheet(name)
                path = Path(directory) / f'short-{selected}.xlsx'
                book.save(path)
                for load in (load_scenario, load_plan_inputs):
                    with self.subTest(selected=selected, reader=load.__name__), self.assertRaises(ScenarioError):
                        load(path)

    def test_load_scenario(self) -> None:
        """The file reader: one dollar above and beyond are refused; at the cap the reader goes on to its other checks."""
        self._file_reader(load_scenario)

    def test_load_state_runtime_scenario(self) -> None:
        """The native runtime file reader, as the release build reads its workbook."""
        self._file_reader(load_state_runtime_scenario)

    def test_read_state_runtime_scenario(self) -> None:
        """The reader of an open formula view and cached view, with NaN laid over the entry."""
        self._open_reader(lambda raw, cached, digest: read_state_runtime_scenario(raw, cached, digest))

    def test_read_filing_candidate_scenario(self) -> None:
        """The filing candidate's reader, with NaN laid over the entry."""
        self._open_reader(lambda raw, cached, digest: read_filing_candidate_scenario(raw, cached, digest,
                                                                                     max_stress_age=105))

    def _file_reader(self, reader: Any) -> None:
        """Refuse above and beyond by name; at the cap, end in anything but the cap's status."""
        for name in ('above', 'beyond'):
            refused(self, 'Inputs!D25', lambda: reader(self.files[name]))
        self._admits(lambda: reader(self.files['at']))
        SEEN['sites'] = SEEN.get('sites', 0) + 1

    def _open_reader(self, reader: Any) -> None:
        """Refuse above, beyond and NaN by name; admit the cap."""
        sheet, place = entry(25)
        for name, laid in (('above', None), ('beyond', None), ('at', math.nan)):
            data = self.files[name].read_bytes()
            raw = load_workbook(io.BytesIO(data), read_only=True, keep_links=False)
            cached = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
            try:
                formulas = raw if laid is None else _Book(raw, {sheet: {place: laid}})
                refused(self, 'Inputs!D25', lambda: reader(formulas, cached, sha256(data).hexdigest()))
                if name == 'at':
                    self._admits(lambda: reader(raw, cached, sha256(data).hexdigest()))
            finally:
                raw.close()
                cached.close()
        SEEN['sites'] = SEEN.get('sites', 0) + 1

    def _admits(self, call: Any) -> None:
        """Pass the cap: the copy's saved cells were calculated for another balance, so the reader stops on them."""
        try:
            call()
        except cap.InputAboveCap as error:
            self.fail(f'the cap itself was refused: {error}')
        except ScenarioError:
            pass


class ReaderPopulationTests(TestCase):
    """The two workbook reader sites, counted on a population: the 23 audit cases written into the Example.

    The S2 record's populations load from recorded files, so they reach only the two constructors.
    Here each audit case's entries are written into a copy of the tracked Example and read by
    ``load_plan_inputs`` (``read_plan_inputs``) and ``load_scenario`` (``scenario._read``). The copies
    are not recalculated, so ``load_scenario`` may stop later on a saved value; the cap check runs first.
    """

    def test_the_audit_cases_pass_both_reader_sites(self) -> None:
        """Each reader site checks every case's money entries and refuses none."""
        cases = audit.load()['cases']
        counts: dict[str, Counter[str]] = {}

        def counting(site: str) -> Any:
            """Wrap a site's own check so that only its checks and refusals are counted."""
            module = importlib.import_module(f'risk_engine.{site}')
            check = module.refuse_entries_above_cap
            counts[site] = Counter()

            def counted(inputs: Any) -> None:
                """Count what the site's check checked and refused."""
                before = cap.SEEN.copy()
                try:
                    check(inputs)
                finally:
                    counts[site].update({key: cap.SEEN[key] - before[key] for key in ('checked', 'refused')})
                    counts[site]['calls'] += 1

            return patch.object(module, 'refuse_entries_above_cap', side_effect=counted)

        with TemporaryDirectory(prefix='money-cap-audit-') as directory, \
                counting('plan_inputs'), counting('scenario'):
            for case in cases:
                with self.subTest(case=case['id']):
                    copy = Path(directory) / f"{case['id'].replace('/', '-')}.xlsx"
                    write_values(baseline.WORKBOOK, copy,
                                 input_order.route_entries({'Inputs': dict(case['inputs'])}, ordered=True))
                    load_plan_inputs(copy)
                    try:
                        load_scenario(copy)
                    except ScenarioError:
                        pass  # A saved value of the copy that was not recalculated; the cap was checked first.
        self.assertEqual(len(cases), 23)
        for site, counted in counts.items():
            with self.subTest(site=site):
                self.assertEqual(counted['calls'], len(cases))
                self.assertEqual(counted['refused'], 0)
                self.assertGreaterEqual(counted['checked'], len(cases) * len(cap.MONEY_ROWS))
        SEEN['readers'] = '; '.join(f'{site} {counted["calls"]} cases ({counted["checked"]} money values checked, '
                                    f'{counted["refused"]} refused)' for site, counted in counts.items())


class SurfaceTests(TestCase):
    """Where a person sees the status."""

    def test_the_python_run_stops_with_the_status(self) -> None:
        """``run_risk`` exits 1 and prints the status after "Risk analysis stopped."."""
        with TemporaryDirectory(prefix='money-cap-run-') as directory:
            source = Path(directory) / 'plan.xlsm'
            write_values(baseline.WORKBOOK, source, {'Inputs': {'D25': ABOVE}})
            shown = io.StringIO()
            with contextlib.redirect_stderr(shown), self.assertRaises(SystemExit) as stopped:
                run_risk.main([str(source), '--output', str(Path(directory) / 'report.json'), '--cached'])
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('Risk analysis stopped. InputAboveCap: Inputs!D25 is 1,000,000,000,001.0. A money input '
                      'must be a number from -1,000,000,000,000 to 1,000,000,000,000 dollars.', shown.getvalue())


class AtTheCapTests(TestCase):
    """At the cap the Example runs, or stops with a named error; each stop is named, with its cause."""

    widths: ClassVar[list[float]] = []

    def halved_too_few_times(self, grid: dict[float, float], selected: Any) -> None:
        """Require a stop's bracket to start wider than 49 halvings can close, and to end exactly 49 halvings narrower."""
        upper = min(draw for draw, margin in grid.items() if margin >= 0)
        lower = max(draw for draw in grid if draw < upper)
        width = upper - lower
        self.assertTrue(selected.bisected)
        self.assertGreater(width, BISECTION_REACH)
        self.assertGreater(selected.draw - selected.lower, 0.005)
        # Each midpoint is rounded to the draw's unit in the last place, so the ends may sit one off.
        self.assertLessEqual(abs((selected.draw - selected.lower) - width / 2 ** 49), 2 * math.ulp(selected.draw))
        self.widths.append(width)
        SEEN['widths'] = (min(self.widths), max(self.widths))

    @staticmethod
    def example_run() -> Any:
        """Run the Example's base plan as it is, with its audited workings."""
        inputs = load_plan_inputs(baseline.WORKBOOK)
        model = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
        return model.run(model.baseline_returns, audit=True)

    def test_a_planted_infinity_or_nan_is_found(self) -> None:
        """The finiteness walk names a planted infinity in a balance and a NaN in an audited working, and nothing else."""
        base = self.example_run()
        self.assertEqual(non_finite(base), [])
        years = list(base.years)
        years[3] = replace(years[3], nominal_balance=math.inf,
                           audit={**years[3].audit, 'Projection': {**years[3].audit['Projection'], 'U': math.nan}})
        self.assertEqual(non_finite(replace(base, years=tuple(years))),
                         ['result.years[3].nominal_balance', "result.years[3].audit['Projection']['U']"])
        years[3] = replace(years[3], nominal_balance=0.0, brokerage_cash_by_owner=(Decimal('Infinity'),))
        self.assertEqual(len(non_finite(replace(base, years=tuple(years)))), 2)

    def test_each_money_row_at_the_cap(self) -> None:
        """Every money row at 1e12 in turn: the base plan runs to its end, or stops in the funding search, by name.

        A run that ends holds no NaN or infinity anywhere, its audited workings included, and is
        compared with the Example's own run: each row is counted as moving the result, moving only
        the workings, or not used by the Example, so no row is claimed as priced at the cap unless it was.
        """
        base = self.example_run()
        base_figures = replace(base, years=tuple(replace(year, audit=None) for year in base.years))
        ran, stops, sorted_rows, checked = [], [], {'result': [], 'workings': [], 'unused': []}, 0
        for row in cap.MONEY_ROWS:
            sheet, place = entry(row)
            with self.subTest(row=row):
                try:
                    inputs = load_plan_inputs(baseline.WORKBOOK, overrides={sheet: {place: CAP}})
                except ScenarioError as error:
                    self.assertEqual((row, str(error)),
                                     (30, 'Inputs!B27:B30: accessible Roth IRA basis exceeds its opening balance.'))
                    continue
                model = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
                grids: list[dict[float, float]] = []
                chosen: list[Any] = []
                grid, settle = _FundingSearch._grid, _FundingSearch._settle

                def kept_grid(search: _FundingSearch, convert: bool) -> dict[float, float]:
                    """Keep each grid the released search starts from."""
                    grids.append(grid(search, convert))
                    return grids[-1]

                def kept_settle(search: _FundingSearch, selected: Any, convert: bool, *, certified: bool) -> Any:
                    """Keep each selection the search settles."""
                    chosen.append(selected)
                    return settle(search, selected, convert, certified=certified)

                try:
                    with patch.object(_FundingSearch, '_grid', autospec=True, side_effect=kept_grid), \
                            patch.object(_FundingSearch, '_settle', autospec=True, side_effect=kept_settle):
                        result = model.run(model.baseline_returns, audit=True)
                except ValueError as error:
                    self.assertRegex(str(error), r'^Funding search did not converge for \d{4}\.$')
                    self.halved_too_few_times(grids[-1], chosen[-1])
                    stops.append(row)
                    continue
                self.assertEqual(len(result.years), len(model.baseline_returns))
                self.assertEqual(non_finite(result), [])
                checked += len(numbers(result))
                figures = replace(result, years=tuple(replace(year, audit=None) for year in result.years))
                sorted_rows['result' if figures != base_figures else 'workings' if result != base else 'unused'].append(row)
                ran.append(row)
        self.assertEqual(tuple(stops), FUNDING_STOPS)
        self.assertGreater(min(self.widths), BISECTION_REACH)
        self.assertEqual(len(ran), len(cap.MONEY_ROWS) - len(FUNDING_STOPS) - 1)
        self.assertEqual({sort: tuple(rows) for sort, rows in sorted_rows.items()},
                         {'result': MOVE_THE_RESULT, 'workings': MOVE_ONLY_THE_WORKINGS,
                          'unused': NOT_USED_BY_THE_EXAMPLE})
        SEEN['ran'], SEEN['stops'] = len(ran), ', '.join(map(str, stops))
        SEEN['moved'] = (f'{len(MOVE_THE_RESULT)} move the result (rows {", ".join(map(str, MOVE_THE_RESULT))}), '
                         f'{len(MOVE_ONLY_THE_WORKINGS)} moves only the audited workings (row 49), and '
                         f'{len(NOT_USED_BY_THE_EXAMPLE)} leave the run unchanged, as the Example does not '
                         f'use them (rows {", ".join(map(str, NOT_USED_BY_THE_EXAMPLE))})')
        SEEN['numbers'], SEEN['non_finite'] = checked, 0
