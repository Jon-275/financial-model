"""Verify a private Oregon Medicare handoff after exact IRA depletion."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.oregon_actual_paths import CombinedOregonPath, MarketYear, settle_oregon_path
from risk_engine.oregon_depleted_medicare import (
    OregonMedicareCash, OregonMedicareContinuation, _require_zero_surcharge, continue_after_ira_depletion,
)
from risk_engine.tax import TaxTables
from test_risk_oregon_combined_actual_paths import OregonActualPathTests


class OregonDepletedMedicareTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Prepare the existing age-62 Single plan with ordinary income."""
        cls.reference = OregonActualPathTests()
        cls.reference.setUpClass()
        ordinary, _ = cls.reference.plan('Single')
        cls.plan = replace(
            ordinary, opening_ira=Decimal('1500'),
            dated_cash=tuple(replace(year, required_spending=Decimal(cost))
                             for year, cost in zip(ordinary.dated_cash, (24000, 40000), strict=True)),
        )
        cls.costs = OregonMedicareCash(12, Decimal('21000'), Decimal('2100'), Decimal('100'))

    def project(
        self, plan: CombinedOregonPath, path: tuple[MarketYear, ...], costs: OregonMedicareCash | None = None,
    ) -> OregonMedicareContinuation:
        """Use the reviewed fictional tax and Medicare schedule for the same path."""
        return continue_after_ira_depletion(
            plan, path, costs or self.costs, tables=self.reference.tables, calendar=self.reference.calendar,
        )

    def test_two_paths_reconcile_both_unpaid_balances_and_medical_price(self) -> None:
        """Carry real funded cash consumption and do not reset the active price or unpaid balance."""
        for selector, annual_cpi in ((1, '.01'), (2201, '.04')):
            with self.subTest(selector=selector):
                first = self.reference.vectors(self.plan, selector)
                history = settle_oregon_path(
                    self.plan, first, tables=self.reference.tables, calendar=self.reference.calendar,
                )
                last = history[-1]
                self.assertEqual(last.closing_ira, 0)
                self.assertGreater(last.unpaid_spending, 0)
                projected = self.project(self.plan, (*first, MarketYear(2029, float(annual_cpi), (0., .05, 0., 0.))))
                index = (1 + Fraction(annual_cpi)) ** 3
                self.assertEqual(projected.opening_brokerage, last.closing_brokerage)
                self.assertEqual(projected.opening_basis, last.closing_brokerage)
                self.assertEqual(projected.opening_unpaid_tax, last.unpaid_tax)
                self.assertEqual(projected.opening_unpaid_spending, last.unpaid_spending)
                self.assertEqual(projected.lookback_magi, Fraction(str(history[0].funding.tax.federal.agi)))
                self.assertEqual(projected.medical, 2200 * index)
                self.assertEqual(projected.annual.unpaid_spending, last.unpaid_spending + 23200 * index)
                self.assertEqual(projected.annual.unpaid_tax, last.unpaid_tax)
                self.assertEqual(projected.annual.funding_tax.federal.agi, 0)
                self.assertEqual(projected.annual.funding_tax.oregon.income_tax, 0)
                self.assertEqual(projected.annual.funding_tax.premium_credit, 0)

    def test_active_ira_and_invalid_coverage_stop_before_any_third_year_quote(self) -> None:
        """Reject positive IRA, non-Medicare coverage and an unrelated path."""
        positive = replace(self.plan, opening_ira=Decimal('50000'))
        market = (*self.reference.vectors(self.plan, 1), MarketYear(2029, .01, (0., 0., 0., 0.)))
        with self.assertRaisesRegex(ValueError, 'exactly zero'):
            self.project(positive, market)
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            self.project(self.plan, market, replace(self.costs, coverage_months=11))
        with self.assertRaisesRegex(ValueError, '2029'):
            self.project(self.plan, (*market[:2], replace(market[-1], year=2030)))
        with self.assertRaisesRegex(ValueError, '2029'):
            self.project(self.plan, (*market[:2], replace(market[-1], year=2029.0)))
        with self.assertRaisesRegex(ValueError, 'at-cost'):
            self.project(self.plan, (*market[:2], replace(market[-1], returns=(.01, 0., 0., 0.))))
        with self.assertRaisesRegex(ValueError, 'at-cost'):
            self.project(self.plan, (*market[:2], replace(market[-1], returns=(False, 0., 0., 0.))))

    def test_exact_depletion_and_positive_subcent_balance_take_different_routes(self) -> None:
        """Distinguish one remaining $0.0001 unit from an exact zero on the same path."""
        allowed = replace(self.plan, opening_ira=Decimal('2991.2825'))
        blocked = replace(self.plan, opening_ira=Decimal('2991.2826'))
        market = (*self.reference.vectors(allowed, 1), MarketYear(2029, .01, (0., 0., 0., 0.)))
        result = self.project(allowed, market)
        self.assertEqual(result.history[-1].closing_ira, 0)
        comparison = settle_oregon_path(
            blocked, market[:2], tables=self.reference.tables, calendar=self.reference.calendar,
        )
        self.assertEqual(comparison[-1].closing_ira, Fraction('0.0001'))
        with self.assertRaisesRegex(ValueError, 'exactly zero'):
            self.project(blocked, market)

    def test_fractional_brokerage_and_basis_survive_an_ira_only_loss(self) -> None:
        """Carry the at-cost fractional balance through the full Medicare payment."""
        plan = replace(self.plan, opening_brokerage=Decimal('99999.0001'),
                       dated_cash=tuple(replace(year, required_spending=Decimal('24000')) for year in self.plan.dated_cash))
        first, second = self.reference.vectors(plan, 1)
        self.assertGreater(plan.opening_ira, 0)
        stressed = replace(second, returns=(0., -1., 0., 0.))
        result = self.project(plan, (first, stressed, MarketYear(2029, .01, (0., .05, 0., 0.))))
        self.assertEqual(result.history[-1].closing_ira, 0)
        self.assertEqual(result.opening_brokerage, Fraction('114396.9537000000004'))
        self.assertEqual(result.opening_basis, result.opening_brokerage)
        self.assertEqual(result.annual.brokerage_draw, Fraction('23902.99'))
        expected = result.opening_brokerage - Fraction(23200) * Fraction('1.01') ** 3
        self.assertEqual(result.annual.closing_brokerage, expected)
        self.assertEqual(result.annual.closing_basis, expected)
        self.assertEqual(result.annual.unpaid_spending, 0)

    def test_medicare_threshold_and_table_bind_to_the_path(self) -> None:
        """Use the inclusive projected first threshold and refuse a genuine 2027 surcharge."""
        tables = self.reference.tables
        raw = tables._cells
        price = Fraction('1.01') ** 3
        rounded = 1000 * ((Fraction(raw['B183']) * price + 500) // 1000)
        _require_zero_surcharge(tables, Fraction(rounded), price, Fraction('.01'))
        with self.assertRaisesRegex(ValueError, 'actual 2027 return'):
            _require_zero_surcharge(tables, Fraction(rounded) + Fraction('.01'), price, Fraction('.01'))
        for changes in ({'E89': 500}, {'B184': 100}):
            altered = TaxTables.from_cells(raw | changes, state_policy=tables.state_policy)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'surcharge table'):
                _require_zero_surcharge(altered, Fraction(20_000), price, Fraction('.01'))
        high = replace(self.plan, dated_cash=tuple(
            replace(year, ordinary=Decimal('180000'), required_spending=Decimal('220000'))
            for year in self.plan.dated_cash
        ))
        path = (*self.reference.vectors(high, 1), MarketYear(2029, .01, (0., 0., 0., 0.)))
        with self.assertRaisesRegex(ValueError, 'actual 2027 return'):
            self.project(high, path)

    def test_projected_cash_uses_its_own_rate_and_inclusive_actual_lookback(self) -> None:
        """Exercise the boundary through both prior years and a distinct third-year inflation."""
        path = (*self.reference.vectors(self.plan, 1), MarketYear(2029, .04, (0., 0., 0., 0.)))
        varied = self.project(self.plan, path)
        self.assertEqual(varied.price, Fraction('1.060904'))
        self.assertEqual(varied.medical, Fraction('2333.9888'))
        zero = tuple(MarketYear(year, 0, (0., 0., 0., 0.)) for year in (2027, 2028, 2029))
        first, second = self.plan.dated_cash
        at = replace(self.plan, dated_cash=(
            replace(first, ordinary=Decimal('109000'), required_spending=Decimal('60000')),
            replace(second, required_spending=Decimal('220000')),
        ))
        allowed = self.project(at, zero)
        self.assertEqual(allowed.lookback_magi, 109_000)
        over = replace(at, dated_cash=(replace(at.dated_cash[0], ordinary=Decimal('109000.01')), at.dated_cash[1]))
        with self.assertRaisesRegex(ValueError, 'actual 2027 return'):
            self.project(over, zero)
