"""Hold ``annual.reconcile`` to the owner ruling of 2026-12-16: reconcile to the first sale (option A).

Until the formula sheets are deleted, the workbook's brokerage formulas still tax the income of
the whole opening value, and the engine taxes the income of what a sale leaves invested (H2).
States and invariants:

1. The first yielding sale is read from the workbook's own rows: the first year whose saved
   taxable withdrawal (``Projection!V``) is above the tolerance while its saved brokerage
   interest (``AC``) or dividends (``AF``) are not zero. ``None`` when no year sells with a yield.
2. Every value of every year before it is compared under the tolerance; one difference is
   refused, as before. A plan with no yielding sale reconciles every year.
3. From that year on, every value is counted, not refused: the years, the values and the
   values beyond the tolerance are reported as known H2 differences, never skipped silently.
4. The engine's own first yielding sale (its taxable withdrawal above the tolerance in a year
   whose brokerage yields are not zero) must be the workbook's year: a disagreement is refused.

Synthetic rows keep each case small and fictional.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest import TestCase

from pathlib import Path

from risk_engine.annual import SHORTFALL, first_yielding_sale, reconcile, reconciled_line
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import load_scenario

SHIPPED = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'


def year(position: int, sale: float, interest: float, dividends: float = 0.0, other: float = 100.0) -> dict[str, dict[str, float]]:
    """Return one year's audited cells: a sale, its brokerage income and one other amount on each sheet."""
    return {'Projection': {'V': sale, 'AC': interest, 'AF': dividends, 'BH': other + position},
            'Cash_Flow': {'B': other}, 'Healthcare': {'C': other}, 'Roth_Access': {'D': other}}


def plan(saved: list[dict[str, dict[str, float]]], engine: list[dict[str, dict[str, float]]],
         *, interest_yield: float = 0.02) -> tuple[Any, Any]:
    """Return a model whose saved rows are ``saved`` and a run whose audited years are ``engine``."""
    years = tuple(SimpleNamespace(row=6 + position, year=2030 + position, projection=cells['Projection'],
                                  cash=cells['Cash_Flow'], health=cells['Healthcare'], roth=cells['Roth_Access'])
                  for position, cells in enumerate(saved))
    model = SimpleNamespace(scenario=SimpleNamespace(years=years),
                            inputs={63: 0.0, 64: 0.0, 65: interest_yield, 66: interest_yield},
                            periods=tuple(SimpleNamespace(working=False) for _ in saved))
    return model, SimpleNamespace(years=tuple(SimpleNamespace(audit=cells) for cells in engine))


def values(count: int) -> int:
    """Count the compared values of ``count`` synthetic years: seven a year."""
    return 7 * count


class FirstSaleTests(TestCase):
    """The prefix before the first yielding sale is proven; the years from it are counted."""

    def test_a_plan_with_no_yielding_sale_reconciles_every_year(self) -> None:
        """No sale at all, and a sale from an account with no yield: every year compared, none reported."""
        for saved in ([year(position, 0.0, 500.0) for position in range(5)],
                      [year(position, 1000.0, 0.0) for position in range(5)]):
            with self.subTest(saved=saved[0]['Projection']):
                model, base = plan(saved, saved, interest_yield=0.02 if saved[0]['Projection']['V'] == 0 else 0.0)
                found = reconcile(model, base)
                self.assertEqual((found['years'], found['years_reconciled'], found['values_compared']), (5, 5, values(5)))
                self.assertEqual((found['first_yielding_sale_year'], found['known_h2_years'], found['known_h2_values'],
                                  found['known_h2_values_differing']), (None, 0, 0, 0))

    def test_a_plan_with_a_yielding_sale_reconciles_exactly_the_prefix_and_counts_the_rest(self) -> None:
        """Years before 2032 must agree; 2032 on differ in interest and are counted, not refused."""
        saved = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 520.0), year(3, 4000.0, 530.0)]
        engine = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 400.0), year(3, 4100.0, 300.0)]
        model, base = plan(saved, engine)
        found = reconcile(model, base)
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
            reconcile(model, base)

    def test_an_engine_first_sale_that_disagrees_with_the_workbook_is_refused(self) -> None:
        """The engine selling with a yield a year early, or not at all, against the workbook's sale column."""
        saved = [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 4000.0, 520.0)]
        for engine in ([year(0, 0.0, 500.0), year(1, SHORTFALL / 2, 510.0), year(2, 0.0, 400.0)],
                       [year(0, 0.0, 500.0), year(1, 0.0, 510.0), year(2, 0.0, 520.0)]):
            with self.subTest(engine=[cells['Projection']['V'] for cells in engine]):
                model, base = plan(saved, engine)
                with self.assertRaisesRegex(ValueError, 'first sells from a yielding brokerage account'):
                    reconcile(model, base)
        early = [year(0, 0.0, 500.0), year(1, 20.0, 510.0), year(2, 4000.0, 520.0)]
        model, base = plan(saved, early)
        with self.assertRaisesRegex(ValueError, 'engine first sells .* in 2031, the workbook in 2032'):
            reconcile(model, base)


class ShippedExampleTests(TestCase):
    """The shipped Texas example: the years before its first yielding sale reconcile, the rest are counted."""

    def test_the_shipped_example_reconciles_to_its_first_sale_in_2051(self) -> None:
        """24 of 60 years reconcile; the 36 from 2051 are reported, with how many values differ."""
        model = NativeAnnualModel(load_scenario(SHIPPED))
        found = reconcile(model, model.run(model.baseline_returns, audit=True))
        print(f'\nreconcile, shipped example: {reconciled_line(found)}')
        self.assertEqual((found['years'], found['first_yielding_sale_year'], found['years_reconciled'],
                          found['values_compared'], found['known_h2_years'], found['known_h2_values']),
                         (60, 2051, 24, 2304, 36, 3456))
        self.assertLess(found['max_difference'], SHORTFALL)
        self.assertEqual(found['known_h2_values_differing'], 551)
