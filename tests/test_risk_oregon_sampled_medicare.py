"""Check three sampled cash years and the exact Medicare lookback handoff."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from math import prod
from unittest import TestCase

from risk_engine.oregon_actual_paths import MarketYear
from risk_engine.oregon_depleted_medicare import OregonMedicareCash, continue_after_ira_depletion
from risk_engine.oregon_positive_ira_medicare import continue_with_positive_ira
import test_risk_oregon_variable_cpi as fixtures


class OregonSampledMedicareTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read fictional income and actual market observations from the common generator."""
        cls.fixture = fixtures.OregonVariableCpiTests()
        cls.fixture.setUpClass()
        cls.plan, _ = cls.fixture.fixture.plan('Single')
        sampled = cls.fixture.generator.market_path((63, 64, 65), 63, 2026, 17, inflation=.01, vary_inflation=True)
        cls.market = tuple(MarketYear(year, cpi, returns) for year, cpi, returns in
                           zip((2027, 2028, 2029), sampled.inflation, sampled.returns, strict=True))
        cls.options = {'tables': cls.fixture.fixture.tables, 'calendar': cls.fixture.fixture.calendar}

    def test_positive_ira_uses_each_observation_and_actual_lookback(self) -> None:
        """Bind the first return's income and pay the third year's bills before its return."""
        plan = replace(self.plan, opening_brokerage=Decimal('100'), opening_ira=Decimal('50000'))
        costs = OregonMedicareCash(12, Decimal('18000'), Decimal('2100'), Decimal('100'))
        actual = continue_with_positive_ira(plan, self.market, costs, sampled=True, **self.options)
        rates = tuple(Fraction(row.inflation) for row in self.market)
        self.assertEqual(actual.history, self.fixture.settle(plan, self.market[:2]))
        self.assertEqual(actual.price, prod(1 + rate for rate in rates))
        self.assertEqual(actual.lookback_magi,
                         Fraction(plan.dated_cash[0].ordinary) * (1 + rates[0]) + actual.history[0].quote.exact_traditional_draw)
        self.assertEqual(actual.medical, 2200 * actual.price)
        self.assertEqual(actual.current_spending, 20200 * actual.price)
        last = actual.history[-1]
        self.assertEqual(actual.annual.closing_ira,
                         (last.closing_ira - actual.traditional_draw) * (1 + Fraction(self.market[2].returns[1])))
        self.assertEqual(actual.annual.funding.tax.premium_credit, 0)
        self.assertGreater(actual.traditional_draw, 0)
        self.assertTrue(actual.annual.funding.funded)
        self.assertLess(actual.annual.closing_brokerage, Fraction('.01'))
        self.assertEqual(actual.annual.closing_brokerage - actual.annual.unpaid_tax - actual.annual.unpaid_spending,
                         last.closing_brokerage + actual.traditional_draw - last.unpaid_tax - last.unpaid_spending
                         - actual.current_spending - Fraction(str(actual.annual.funding.tax.tax_due)))
        with self.assertRaisesRegex(ValueError, 'basis points|fixed CPI'):
            continue_with_positive_ira(plan, self.market, costs, **self.options)

    def test_sampled_depleted_route_keeps_true_zero_and_current_prices(self) -> None:
        """Verify cash-only settlement after exact depletion using the same earlier quotes."""
        plan = replace(self.plan, opening_brokerage=Decimal('4000'), opening_ira=Decimal(0))
        costs = OregonMedicareCash(12, Decimal('21000'), Decimal('2100'), Decimal('100'))
        actual = continue_after_ira_depletion(plan, self.market, costs, sampled=True, **self.options)
        last = actual.history[-1]
        self.assertEqual(last.closing_ira, 0)
        self.assertEqual(actual.opening_brokerage, last.closing_brokerage)
        self.assertEqual(actual.price, prod(1 + Fraction(row.inflation) for row in self.market))
        self.assertEqual(actual.annual.unpaid_spending,
                         last.unpaid_spending + 23200 * actual.price - actual.annual.brokerage_draw)
        self.assertEqual(actual.annual.closing_brokerage, actual.annual.closing_basis)
        with self.assertRaisesRegex(ValueError, 'positive'):
            continue_with_positive_ira(plan, self.market, costs, sampled=True, **self.options)

    def test_invalid_observation_and_incompatible_mode_fail_closed(self) -> None:
        """Reject mismatched rates and preserve the full-year Medicare guard."""
        costs = OregonMedicareCash(12, Decimal('21000'), Decimal('2100'), Decimal('100'))
        with self.assertRaisesRegex(ValueError, 'sampled'):
            continue_with_positive_ira(self.plan, self.market, costs, sampled=1, **self.options)
        invalid = (*self.market[:2], replace(self.market[2], inflation=-1.0))
        with self.assertRaisesRegex(ValueError, 'sampled inflation'):
            continue_with_positive_ira(self.plan, invalid, costs, sampled=True, **self.options)
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            continue_with_positive_ira(self.plan, self.market, replace(costs, coverage_months=8),
                                       sampled=True, **self.options)

    def test_large_sampled_gain_preserves_the_exact_post_withdrawal_balance(self) -> None:
        """Keep a finite gain above 100% and reject a loss below total depletion."""
        plan = replace(self.plan, opening_brokerage=Decimal('70000'), opening_ira=Decimal('100000'))
        costs = OregonMedicareCash(12, Decimal('6000'), Decimal('2100'), Decimal('100'))
        gain = replace(self.market[2], returns=(0., 1.125, 0., 0.))
        result = continue_with_positive_ira(plan, (*self.market[:2], gain), costs, sampled=True, **self.options)
        self.assertEqual(result.annual.closing_ira,
                         (result.history[-1].closing_ira - result.traditional_draw) * Fraction('2.125'))
        loss = replace(self.market[2], returns=(0., -1.125, 0., 0.))
        with self.assertRaisesRegex(ValueError, 'at least -100%'):
            continue_with_positive_ira(plan, (*self.market[:2], loss), costs, sampled=True, **self.options)

    def test_sampled_value_too_close_to_a_cent_withholds_the_cash_decision(self) -> None:
        """Refuse a 2029 margin that a binary64 quote cannot separate from zero."""
        plan = replace(self.plan, opening_brokerage=Decimal('10000'))
        costs = OregonMedicareCash(12, Decimal(0), Decimal('2100'), Decimal('100'))
        prefix = self.fixture.settle(plan, self.market[:2])
        price = prefix[-1].sampled_cpi.price_index
        almost_equal = float(Fraction('2200.01') / (2200 * price) - 1)
        market = (*self.market[:2], replace(self.market[2], inflation=almost_equal))
        with self.assertRaisesRegex(ValueError, '2029.*funding margin'):
            continue_with_positive_ira(plan, market, costs, sampled=True, **self.options)
