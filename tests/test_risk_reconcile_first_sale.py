"""Hold ``annual.reconcile`` to the owner ruling of 2026-12-16: reconcile to the first sale (option A).

Until the formula sheets are deleted, the workbook's brokerage formulas still tax the income of
the whole opening value, and the engine taxes the income of what a sale leaves invested (H2).
States and invariants:

0. Since the lead ruling of 2026-12-17 the run the workbook is held to is the engine under the
   workbook's own cent requests (``test_risk_reconcile_walk_undone``); "the engine" below is
   that run. The synthetic cases give one run as both the held and the shown run.
1. The first yielding sale is read from the workbook's own rows: the first year whose saved
   taxable withdrawal (``Projection!V``) is above the tolerance while its saved brokerage
   interest (``AC``) or dividends (``AF``) are not zero. ``None`` when no year sells with a yield.
2. Every value of every year before it is compared under the tolerance; one difference is
   refused, as before. A plan with no yielding sale reconciles every year.
3. From that year on, every value is counted, not refused: the years, the values and the
   values beyond the tolerance are reported as known H2 differences, never skipped silently.
4. The engine's own first yielding sale is found by the same test on its own audited rows
   (``first_yielding_sale``: ``V`` above the tolerance, ``AC`` or ``AF`` not zero), the one
   definition the workbook side and the movement counter use. H2 changes nothing in a year
   with no sale, so the two years may differ only where the two taxable withdrawals agree
   within the tolerance at the earlier one (a draw straddling the tolerance, or a sale that
   empties the account and leaves the engine no income that year); the years are then
   compared up to the earlier one and both years are reported. Any other disagreement, such
   as an engine that sells years before the workbook, is refused, naming both years.
5. With the rule before H2 put back (``h2_undone``) the shipped example reconciles every
   year, 0 values beyond the tolerance, and so does every audit case (``audit_cases``): the
   later years differ from the workbook by H2 alone, which is what "known H2 differences" says.
6. ``reconciled_line`` states what was proved and names the known H2 differences; a plan whose
   first plan year sells with a yield compares no year, and the line says so. The risk report
   carries the same statement, and ``render_risk.mjs`` prints it.

Synthetic rows keep each case small and fictional.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import audit_cases
import h2_undone
import precision_moves
import python_baseline
from risk_engine.annual import SHORTFALL, first_yielding_sale, held_to_workbook, reconcile, reconciled_line
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.report import run_analysis
from risk_engine.scenario import load_scenario

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / 'workbook' / 'retirement-model.xlsm'
SHIPPED_LINE = ('No-shock reconciliation passed for 24 of 60 years and 2,304 values; from the first brokerage sale with a '
                'yield in 2051, 36 years and 3,456 values are reported as known H2 differences, not held to the workbook '
                "(551 differ by more than 0.01, the largest by 3718.90); the workbook is held to the engine run under the "
                "workbook's own requests to the cent, not to the results shown: 335 of 5,760 values of the results shown "
                'differ from that run by more than 0.01, in 36 years from 2051, the largest by 1.38 at Projection!BD44.')
# What every line of a synthetic plan ends with: its one run is both the held and the shown run.
NO_WALK_MOVE = ("; the workbook is held to the engine run under the workbook's own requests to the cent, not to the results "
                'shown, which differ from that run in none of {values} values by more than 0.01.')


def year(position: int, sale: float, interest: float, dividends: float = 0.0, other: float = 100.0) -> dict[str, dict[str, float]]:
    """Return one year's audited cells: a sale, its brokerage income and one other amount on each sheet."""
    return {'Projection': {'V': sale, 'AC': interest, 'AF': dividends, 'BH': other + position},
            'Cash_Flow': {'B': other, 'V': 0.0}, 'Healthcare': {'C': other}, 'Roth_Access': {'D': other}}


def plan(saved: list[dict[str, dict[str, float]]], engine: list[dict[str, dict[str, float]]],
         *, interest_yield: float = 0.02, inputs: Mapping[int, float] | None = None,
         working: int = 0) -> tuple[Any, Any]:
    """Return a model whose saved rows are ``saved`` and a run whose audited years are ``engine``.

    ``inputs`` sets the entered yields (rows 63 to 66: dividends and interest, working then
    retired); the first ``working`` years are working years.
    """
    years = tuple(SimpleNamespace(row=6 + position, year=2030 + position, projection=cells['Projection'],
                                  cash=cells['Cash_Flow'], health=cells['Healthcare'], roth=cells['Roth_Access'])
                  for position, cells in enumerate(saved))
    entered = {63: 0.0, 64: 0.0, 65: interest_yield, 66: interest_yield} if inputs is None else dict(inputs)
    model = SimpleNamespace(scenario=SimpleNamespace(years=years), inputs=entered,
                            periods=tuple(SimpleNamespace(working=position < working) for position in range(len(saved))))
    return model, SimpleNamespace(years=tuple(SimpleNamespace(audit=cells, short=False, age=60 + position)
                                              for position, cells in enumerate(engine)))


def held(model: Any, base: Any) -> dict[str, Any]:
    """Hold a synthetic plan's saved rows to its one engine run, which stands for the held and the shown run alike.

    These tests are about the first-yielding-sale rule, which reads the workbook's rows and
    the run they are held to; ``test_risk_reconcile_walk_undone`` holds the two runs apart.
    """
    return held_to_workbook(model.scenario.years, base.years, base.years)


def values(count: int) -> int:
    """Count the compared values of ``count`` synthetic years: eight a year."""
    return 8 * count


class FirstSaleTests(TestCase):
    """The prefix before the first yielding sale is proven; the years from it are counted."""

    def test_a_plan_with_no_yielding_sale_reconciles_every_year(self) -> None:
        """No sale at all, and a sale from an account with no yield: every year compared, none reported."""
        for saved in ([year(position, 0.0, 500.0) for position in range(5)],
                      [year(position, 1000.0, 0.0) for position in range(5)]):
            with self.subTest(saved=saved[0]['Projection']):
                model, base = plan(saved, saved, interest_yield=0.02 if saved[0]['Projection']['V'] == 0 else 0.0)
                found = held(model, base)
                self.assertEqual((found['years'], found['years_reconciled'], found['values_compared']), (5, 5, values(5)))
                self.assertEqual((found['first_yielding_sale_year'], found['known_h2_years'], found['known_h2_values'],
                                  found['known_h2_values_differing']), (None, 0, 0, 0))

    def test_a_plan_with_a_yielding_sale_reconciles_exactly_the_prefix_and_counts_the_rest(self) -> None:
        """Years before 2032 must agree; 2032 on differ in interest and are counted, not refused."""
        saved = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 520.0), year(3, 4000.0, 530.0)]
        engine = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 400.0), year(3, 4100.0, 300.0)]
        model, base = plan(saved, engine)
        found = held(model, base)
        self.assertEqual((found['first_yielding_sale_year'], found['years_reconciled'], found['values_compared']),
                         (2032, 2, values(2)))
        self.assertEqual((found['known_h2_years'], found['known_h2_values'], found['known_h2_values_differing']),
                         (2, values(2), 3))
        self.assertEqual(found['known_h2_max_difference'], 230.0)
        self.assertEqual(found['max_difference'], 0.0)
        self.assertEqual(first_yielding_sale([cells['Projection'] for cells in saved]), 2)

    def test_a_planted_difference_in_a_prefix_year_is_refused(self) -> None:
        """One value of a year before the first sale, off by more than the tolerance, refuses the run."""
        saved = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 520.0)]
        engine = [year(0, 0.0, 500.0), year(1, 0.0, 510.0, other=100.0 + 2 * SHORTFALL), year(2, 4000.0, 400.0)]
        model, base = plan(saved, engine)
        with self.assertRaisesRegex(ValueError, 'No-shock reconciliation failed for 4 values'):
            held(model, base)

    def test_a_first_sale_the_two_sides_disagree_on_is_reconciled_to_the_earlier_year_and_reported(self) -> None:
        """A draw of 0.005 against 0.012, either way round: the draws agree within a cent, so up to the earlier year."""
        cases = (
            # The workbook sells 0.012 with a yield in 2031; the engine's 0.005 is no sale, and it first sells in 2032.
            ([year(0, 0.0, 500.0), year(1, 0.012, 510.0), year(2, 4000.0, 520.0)],
             [year(0, 0.0, 500.0), year(1, 0.005, 510.0), year(2, 4000.0, 400.0)], (2031, 2032)),
            # The other way round: the engine's 0.012 is its first sale, a year before the workbook's.
            ([year(0, 0.0, 500.0), year(1, 0.005, 510.0), year(2, 4000.0, 520.0)],
             [year(0, 0.0, 500.0), year(1, 0.012, 510.0), year(2, 4000.0, 400.0)], (2032, 2031)),
        )
        for saved, engine, (workbook_year, engine_year) in cases:
            with self.subTest(sales=([cells['Projection']['V'] for cells in saved],
                                     [cells['Projection']['V'] for cells in engine])):
                model, base = plan(saved, engine)
                found = held(model, base)
                self.assertEqual((found['first_yielding_sale_year'], found['years_reconciled'], found['known_h2_years']),
                                 (2031, 1, 2))
                self.assertEqual(found['first_yielding_sale_years'], {'workbook': workbook_year, 'engine': engine_year})
                self.assertIn(f"the workbook first sells with a yield in {workbook_year} and the engine under the "
                              f"workbook's own requests in {engine_year}, so the years are compared up to the earlier",
                              reconciled_line(found))

    def test_a_first_sale_disagreement_that_h2_cannot_explain_is_refused(self) -> None:
        """An engine selling 28 years before the workbook, one that never sells, and 0.005 against 0.02: refused."""
        cases = (
            # The council's probe: from 2032 the engine sells 25,000 a year and every other value is off by 999,899.
            ([year(position, 0.0, 500.0 + position) for position in range(30)] + [year(30, 4000.0, 530.0)],
             [year(0, 0.0, 500.0), year(1, 0.0, 501.0)]
             + [year(position, 25000.0, 10.0, other=999999.0) for position in range(2, 31)],
             'in 2060 and the engine in 2032, and their taxable withdrawals differ by 25,000.000 in 2032'),
            # The engine never sells with a yield where the workbook sells 4,000.
            ([year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 520.0)],
             [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 0.0, 520.0)],
             'in 2032 and the engine in no year, and their taxable withdrawals differ by 4,000.000 in 2032'),
            # Draws 0.015 apart straddle the tolerance but do not agree within it.
            ([year(0, 0.0, 500.0), year(1, 0.02, 510.0), year(2, 4000.0, 520.0)],
             [year(0, 0.0, 500.0), year(1, 0.005, 510.0), year(2, 4000.0, 400.0)],
             'in 2031 and the engine in 2032, and their taxable withdrawals differ by 0.015 in 2031'),
        )
        for saved, engine, message in cases:
            with self.subTest(message):
                model, base = plan(saved, engine)
                with self.assertRaisesRegex(ValueError, message):
                    held(model, base)

    def test_the_two_sides_and_the_movement_counter_read_one_definition(self) -> None:
        """The engine's rows go through ``first_yielding_sale`` as the workbook's do; the counter calls it with no tolerance."""
        rows = [{'V': 0.0, 'AC': 5.0, 'AF': 0.0}, {'V': SHORTFALL, 'AC': 5.0, 'AF': 0.0},
                {'V': 0.5, 'AC': 0.0, 'AF': 0.0}, {'V': 0.5, 'AC': 0.0, 'AF': 1.0}]
        self.assertEqual((first_yielding_sale(rows), first_yielding_sale(rows, 0.0)), (3, 1))
        self.assertEqual(precision_moves.first_sale([{'Projection': {key: float(value).hex() for key, value in row.items()}}
                                                     for row in rows]), 1)
        with patch.object(precision_moves, 'first_yielding_sale', return_value=None) as called:
            precision_moves.first_sale([{'Projection': rows[0]}])
        self.assertEqual(called.call_args.args[1:], (0.0,))


    def test_a_sale_from_an_account_paying_dividends_alone_is_a_yielding_sale(self) -> None:
        """A workbook year with no interest but dividends, selling, is the first sale."""
        saved = [year(0, 0.0, 0.0, 300.0), year(1, 4000.0, 0.0, 300.0), year(2, 4000.0, 0.0, 280.0)]
        engine = [year(0, 0.0, 0.0, 300.0), year(1, 4000.0, 0.0, 250.0), year(2, 4000.0, 0.0, 200.0)]
        model, base = plan(saved, engine, inputs={63: 0.01, 64: 0.01, 65: 0.0, 66: 0.0})
        found = held(model, base)
        self.assertEqual((found['first_yielding_sale_year'], found['years_reconciled'], found['known_h2_years']),
                         (2031, 1, 2))

    def test_a_working_year_sale_with_no_yield_is_not_a_yielding_sale(self) -> None:
        """Sales in years whose rows show no interest or dividends do not count; the first sale that shows one does."""
        saved = [year(0, 4000.0, 0.0), year(1, 4000.0, 0.0), year(2, 4000.0, 520.0), year(3, 4000.0, 530.0)]
        engine = [year(0, 4000.0, 0.0), year(1, 4000.0, 0.0), year(2, 4000.0, 400.0), year(3, 4000.0, 410.0)]
        model, base = plan(saved, engine, working=2)
        found = held(model, base)
        self.assertEqual((found['first_yielding_sale_year'], found['years_reconciled']), (2032, 2))
        self.assertEqual(found['first_yielding_sale_years'], {'workbook': 2032, 'engine': 2032})
        self.assertNotIn('so the years are compared up to the earlier', reconciled_line(found))

    def test_a_sale_that_empties_the_account_is_compared_up_to_the_workbooks_year(self) -> None:
        """The engine's full liquidation leaves it no interest or dividends; the workbook's year is the earlier."""
        saved = [year(0, 0.0, 500.0, 200.0), year(1, 9000.0, 510.0, 210.0), year(2, 0.0, 0.0)]
        engine = [year(0, 0.0, 500.0, 200.0), year(1, 9000.0, 0.0, 0.0), year(2, 0.0, 0.0)]
        model, base = plan(saved, engine)
        found = held(model, base)
        self.assertEqual((found['first_yielding_sale_year'], found['years_reconciled'], found['known_h2_values_differing']),
                         (2031, 1, 2))
        self.assertEqual(found['first_yielding_sale_years'], {'workbook': 2031, 'engine': None})

    def test_the_line_names_what_was_proved_and_what_was_not(self) -> None:
        """With no yielding sale the line says every year passed; with one in the first year, that none was compared."""
        saved = [year(position, 0.0, 500.0) for position in range(3)]
        model, base = plan(saved, saved)
        self.assertEqual(reconciled_line(held(model, base)),
                         'No-shock reconciliation passed for 3 of 3 years and 24 values'
                         + NO_WALK_MOVE.format(values=24))
        saved = [year(position, 4000.0, 500.0) for position in range(3)]
        engine = [year(position, 4000.0, 400.0) for position in range(3)]
        model, base = plan(saved, engine)
        found = held(model, base)
        self.assertEqual((found['years_reconciled'], found['values_compared']), (0, 0))
        self.assertEqual(reconciled_line(found),
                         'No-shock reconciliation compared no year with the workbook: the first plan year sells from '
                         'the brokerage account with a yield; from the first brokerage sale with a yield in 2030, 3 years '
                         'and 24 values are reported as known H2 differences, not held to the workbook (3 differ by more '
                         'than 0.01, the largest by 100.00)' + NO_WALK_MOVE.format(values=24))


class RecordedPlanTests(TestCase):
    """How many recorded plans and audit cases reconcile no year, because their first plan year sells with a yield."""

    def test_the_plans_and_cases_that_reconcile_no_year_are_counted_and_named(self) -> None:
        """Read from the v1.7.0 records, which equal their workbooks to a cent, and from the audit pins."""
        households = python_baseline.households()
        first: dict[str, int | None] = {}
        for household in households:
            rows = [{column: float.fromhex(cells[column]) for column in ('V', 'AC', 'AF')}
                    for cells in (row['audit']['Projection'] for row in python_baseline.read(household.name)['ledger']['years'])]
            first[household.name] = first_yielding_sale(rows)
        plans = sorted(name for name, position in first.items() if position == 0)
        cases = sorted(name for name, (_, compared, _) in audit_cases.H2_PREFIX.items() if compared == 0)
        print(f'\nreconcile: {len(plans)} of {len(households)} base plans and {len(cases)} of '
              f'{len(audit_cases.H2_PREFIX)} audit cases reconcile no year (their first plan year sells with a yield): '
              f'{", ".join(plans)}; {", ".join(cases)}. '
              f'{sum(position is None for position in first.values())} base plans reconcile every year.')
        self.assertEqual((len(plans), len(households), len(cases), len(audit_cases.H2_PREFIX)), (18, 52, 5, 23))
        self.assertEqual(cases, ['age/all', 'age/excess', 'edge/liquidate', 'edge/pay', 'other/large'])
        self.assertIn('x-ca-single-high-conv', plans)


class ShippedExampleTests(TestCase):
    """The shipped Texas example: the years before its first yielding sale reconcile, the rest are counted."""

    def test_the_shipped_example_reconciles_to_its_first_sale_in_2051(self) -> None:
        """24 of 60 years reconcile; the 36 from 2051 are reported, with how many values differ."""
        model = NativeAnnualModel(load_scenario(SHIPPED))
        found = reconcile(model, model.run(model.baseline_returns, audit=True))
        print(f'\nreconcile, shipped example: {reconciled_line(found)}')
        self.assertEqual(reconciled_line(found), SHIPPED_LINE)
        self.assertEqual((found['years'], found['first_yielding_sale_year'], found['years_reconciled'],
                          found['values_compared'], found['known_h2_years'], found['known_h2_values']),
                         (60, 2051, 24, 2304, 36, 3456))
        self.assertLess(found['max_difference'], SHORTFALL)
        # The workbook against the engine under the workbook's own cent requests: the stage S3 figure. The
        # results shown (whole-dollar requests, P-5) differ from the workbook in 614 values, kept in the receipt.
        self.assertEqual((found['known_h2_values_differing'], found['shown_values_differing_from_workbook'],
                          found['known_walk_values_differing']), (551, 614, 335))

    def test_with_h2_undone_every_year_of_the_shipped_example_reconciles(self) -> None:
        """The label's backing: with the rule before H2 put back, all 60 years agree.

        ``h2_undone`` is the whole engine of stage S1c, so it also puts back the state arithmetic
        before S3 and the funding search before S4: the run is then the cent run itself, and no
        walk value moves.
        """
        model = NativeAnnualModel(load_scenario(SHIPPED))
        with h2_undone.undone():
            found = reconcile(model, model.run(model.baseline_returns, audit=True))
        largest = max(found['max_difference'], found['known_h2_max_difference'])
        print(f'\nreconcile, shipped example with H2 undone: {found["values_compared"] + found["known_h2_values"]:,} values '
              f'in {found["years"]} years, {found["known_h2_values_differing"]} beyond {SHORTFALL}, the largest {largest:.3g}')
        self.assertEqual((found['years'], found['values_compared'] + found['known_h2_values']), (60, 5760))
        self.assertEqual((found['known_h2_values_differing'], found['known_walk_values_differing']), (0, 0))
        self.assertLess(largest, SHORTFALL)

    def test_the_risk_report_states_the_reconciliation_as_the_run_does(self) -> None:
        """The report's reconciliation carries the run's line, and the renderer prints that line and no other claim."""
        scenario = load_scenario(SHIPPED)
        report = run_analysis(scenario, trials=1, seed=1, volatility=1, source_sha256=scenario.workbook_sha256,
                              workbook_calculation='Test')
        self.assertEqual(report['reconciliation']['statement'], SHIPPED_LINE)
        render = (ROOT / 'tools' / 'render_risk.mjs').read_text()
        self.assertEqual(re.findall(r'paragraph\(overview, "A22:E22", ([^,]+)', render), ['check.statement'])
        self.assertNotIn('matched the workbook', render)

    def test_the_report_row_grows_with_the_statement(self) -> None:
        """The statement's row height is computed from its length: 18 px a line of 95 characters, never under 64 px."""
        render = (ROOT / 'tools' / 'render_risk.mjs').read_text()
        self.assertIn('paragraph(overview, "A22:E22", check.statement, statementHeight(check.statement));', render)
        found = re.search(r'function statementHeight\(text\) \{\n  return Math\.max\((\d+), (\d+) \+ (\d+) \* '
                          r'Math\.ceil\(text\.length / (\d+)\)\);\n\}', render)
        assert found is not None
        least, padding, line, width = map(int, found.groups())

        def height(text: str) -> int:
            """The renderer's rule, read from its source."""
            return max(least, padding + line * -(-len(text) // width))
        self.assertEqual((least, padding, line, width), (64, 14, 18, 95))
        # The shipped example's statement is 520 characters: six lines. The shortest statement keeps the old row.
        self.assertEqual((len(SHIPPED_LINE), height(SHIPPED_LINE), height('x' * 190), height('x' * 760)), (520, 122, 64, 158))
