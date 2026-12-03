"""Reconcile a fully taxable traditional IRA through the Oregon Medicare handoff."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.oregon_actual_paths import CombinedOregonPath, MarketYear, settle_oregon_path
from risk_engine.oregon_depleted_medicare import OregonMedicareCash, continue_after_ira_depletion
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_positive_ira_medicare import (
    OregonPositiveIraMedicareContinuation, continue_with_positive_ira,
)
from risk_engine.tax import TaxInputs
from test_risk_oregon_combined_actual_paths import OregonActualPathTests as _ActualPathFixtures


class OregonPositiveIraMedicareTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the reviewed source tables and fictional Single cash plan."""
        cls.reference = _ActualPathFixtures()
        cls.reference.setUpClass()
        ordinary, _ = cls.reference.plan('Single')
        cls.plan = replace(
            ordinary, opening_brokerage=Decimal(0), opening_ira=Decimal('30000'),
            dated_cash=tuple(replace(step, required_spending=Decimal('24000')) for step in ordinary.dated_cash),
        )
        cls.costs = OregonMedicareCash(12, Decimal('21000'), Decimal('2100'), Decimal('100'))

    def project(
        self, plan: CombinedOregonPath, market: tuple[MarketYear, ...], costs: OregonMedicareCash | None = None,
    ) -> OregonPositiveIraMedicareContinuation:
        """Use the same verified tables for the whole three-year path."""
        return continue_with_positive_ira(
            plan, market, self.costs if costs is None else costs,
            tables=self.reference.tables, calendar=self.reference.calendar,
        )

    def market(self, plan: CombinedOregonPath, code: int = 1) -> tuple[MarketYear, ...]:
        """Raise third-year CPI and replay an IRA loss after the cash activity."""
        return (*self.reference.vectors(plan, code), MarketYear(2029, .02, (0., -.20, 0., 0.)))

    def test_funded_credit_prices_actual_draw_and_retains_fractional_cash(self) -> None:
        """Use exact carried brokerage and apply the IRA loss after the draw."""
        for code in (1, 2201):
            with self.subTest(code=code):
                market = self.market(self.plan, code)
                actual = self.project(self.plan, market, replace(self.costs, living=Decimal('27000')))
                prefix = settle_oregon_path(
                    self.plan, market[:2], tables=self.reference.tables, calendar=self.reference.calendar,
                )
                prior = prefix[-1]
                self.assertEqual(actual.history, prefix)
                self.assertEqual(actual.lookback_magi, Fraction(str(prefix[0].funding.tax.federal.agi)))
                self.assertEqual(actual.price, (1 + Fraction(str(market[0].inflation))) ** 2 * Fraction('1.02'))
                self.assertEqual(actual.medical, 2200 * actual.price)
                if code == 1:
                    self.assertNotEqual(prior.closing_brokerage, Fraction(str(float(prior.closing_brokerage))))
                self.assertTrue(actual.annual.funding.funded)
                self.assertEqual(actual.brokerage_draw, prior.closing_brokerage)
                self.assertGreater(actual.traditional_draw, 0)
                self.assertEqual(actual.annual.funding.tax.federal.agi, float(actual.traditional_draw))
                self.assertEqual(actual.annual.funding.tax.premium_credit, 0)
                self.assertEqual(actual.annual.funding.realized_gain, 0)
                self.assertGreater(actual.annual.retirement_credit.credit, 0)
                self.assertEqual(actual.annual.unpaid_tax, 0)
                self.assertEqual(actual.annual.unpaid_spending, 0)
                self.assertEqual(actual.annual.closing_ira, (prior.closing_ira - actual.traditional_draw) * Fraction('.8'))
                paid_tax = Fraction(str(actual.annual.funding.tax.tax_due))
                self.assertEqual(actual.annual.tax_paid, paid_tax)
                if code == 2201:
                    self.assertGreater(paid_tax, 0)
                self.assertEqual(actual.annual.closing_brokerage, actual.annual.closing_basis)
                self.assertEqual(
                    actual.annual.closing_brokerage,
                    prior.closing_brokerage + actual.traditional_draw - 29200 * actual.price - paid_tax,
                )
                self.assertLess(actual.annual.closing_brokerage, Fraction('.01'))
                self.assert_lowest_cent(market[0].inflation, actual)

    def assert_lowest_cent(self, first_cpi: float, actual: OregonPositiveIraMedicareContinuation) -> None:
        """Price the final and preceding cent directly against the statutory credit."""
        federal = self.reference.tables.for_year(2029, first_cpi, float(actual.price), 'Single', 65, 0)
        policy = self.reference.calendar.for_year(2029, federal_tax=federal)
        pricer = OregonCandidatePricer(
            year=2029, filing_status='Single', federal_tax=federal, income=TaxInputs(0), primary_age=65,
            aca_actual=0, aca_benchmark=0, aca_fpl=0, income_forecast=policy.income_forecast,
        )
        for change in (Fraction(0), Fraction('.01')):
            draw = actual.traditional_draw - change
            raw = pricer.price(traditional_draw=float(draw), conversion=0, realized_gain=0)
            eligible = min(draw, max(0, 7500 - max(0, draw - 15000)))
            credit = min(Fraction(str(raw.oregon.income_tax)), eligible * Fraction('.09'))
            candidate_margin = actual.brokerage_draw + draw - actual.current_spending - (
                Fraction(str(raw.tax_due)) - credit
            )
            if change:
                self.assertLess(candidate_margin, 0)
            else:
                self.assertGreaterEqual(candidate_margin, 0)
                self.assertAlmostEqual(actual.annual.retirement_credit.credit, float(credit), places=9)

    def test_brokerage_only_funding_keeps_positive_ira_and_zero_credit(self) -> None:
        """Confirm an open IRA does not force a draw when at-cost cash can fund the year."""
        result = self.project(self.plan, self.market(self.plan), replace(self.costs, living=Decimal(0)))
        self.assertTrue(result.annual.funding.funded)
        self.assertEqual(result.traditional_draw, 0)
        self.assertEqual(result.annual.retirement_credit.credit, 0)
        self.assertEqual(result.annual.closing_ira, 24000)
        self.assertEqual(result.annual.spending_paid, result.medical)
        self.assertEqual(result.annual.closing_brokerage, result.history[-1].closing_brokerage - result.medical)

    def test_subcent_ira_endpoint_remains_distinct_from_prior_depletion(self) -> None:
        """Spend the real remaining $0.0001 before reporting the residual shortfall."""
        plan = replace(
            self.plan, opening_brokerage=Decimal('100.0125'), opening_ira=Decimal('2991.2826'),
            dated_cash=tuple(replace(step, required_spending=Decimal(value))
                             for step, value in zip(self.plan.dated_cash, (24000, 40000), strict=True)),
        )
        market = self.market(plan)
        actual = self.project(plan, market)
        self.assertEqual(actual.history[-1].closing_ira, Fraction('.0001'))
        self.assertFalse(actual.annual.funding.funded)
        self.assertEqual(actual.traditional_draw, Fraction('.0001'))
        self.assertEqual(actual.annual.closing_ira, 0)
        self.assertEqual(actual.annual.closing_brokerage, 0)
        self.assertEqual(actual.annual.unpaid_spending,
                         23200 * actual.price - actual.history[-1].closing_brokerage - Fraction('.0001'))
        with self.assertRaisesRegex(ValueError, 'positive'):
            self.project(replace(plan, opening_ira=Decimal('2991.2825')), market)
        with self.assertRaisesRegex(ValueError, 'exactly zero'):
            continue_after_ira_depletion(
                plan, market, self.costs, tables=self.reference.tables, calendar=self.reference.calendar,
            )

    def test_invalid_health_and_lookback_stop_before_ira_pricing(self) -> None:
        """Decline part-year coverage, an unsupported market vector and a genuine 2027 surcharge."""
        market = self.market(self.plan)
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            self.project(self.plan, market, replace(self.costs, coverage_months=11))
        with self.assertRaisesRegex(ValueError, 'at-cost'):
            self.project(self.plan, (*market[:2], replace(market[-1], returns=(.01, 0., 0., 0.))))
        with self.assertRaisesRegex(ValueError, 'basis points'):
            self.project(self.plan, (*market[:2], replace(market[-1], returns=(0., -.183221, 0., 0.))))
        first, second = self.plan.dated_cash
        higher = replace(self.plan, dated_cash=(replace(first, ordinary=Decimal('179001')), second))
        with self.assertRaisesRegex(ValueError, 'actual 2027 return'):
            self.project(higher, market)
