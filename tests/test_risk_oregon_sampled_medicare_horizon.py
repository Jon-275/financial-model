"""Reconcile Oregon Medicare cash, income lookbacks and required withdrawals through age 105."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from math import ceil, prod
from unittest import TestCase

from risk_engine.oregon_actual_paths import MarketYear, OregonHealthPricing
from risk_engine.oregon_depleted_medicare import OregonMedicareCash, _require_zero_surcharge
from risk_engine.oregon_positive_ira_medicare import continue_with_positive_ira
from risk_engine.oregon_sampled_medicare_horizon import (
    OregonJointMedicareCash, OregonMedicareCashYear, OregonOwnerMedicalCash, _mandatory_amount,
    continue_sampled_medicare_horizon, prepare_flexible_medicare_plan,
)
from risk_engine.paths import Guardrail
from risk_engine.tax import TaxTables
import test_risk_oregon_sampled_medicare as fixture


class OregonSampledMedicareHorizonTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Recover a full set of dated observations from the shared market generator."""
        sample = fixture.OregonSampledMedicareTests
        sample.setUpClass()
        cls.plan = replace(sample.plan, opening_brokerage=Decimal('100'), opening_ira=Decimal('90000'))
        cls.options = sample.options
        market = sample.fixture.generator.market_path(tuple(range(63, 76)), 63, 2026, 17,
                                                      inflation=.01, vary_inflation=True)
        cls.market = tuple(MarketYear(year, cpi, returns) for year, cpi, returns in
                           zip(range(2027, 2040), market.inflation, market.returns, strict=True))
        cls.costs = tuple(OregonMedicareCashYear(year, OregonMedicareCash(
            12, Decimal('6000'), Decimal('2100'), Decimal('100'),
        ), True) for year in range(2029, 2040))

    def test_flexible_spending_uses_each_dated_planned_opening(self) -> None:
        """Carry the same fixed comparison from Marketplace into Medicare."""
        costs = self.costs[:4]
        baseline = tuple(replace(row, returns=(0., 0., 0., 0.)) for row in self.market[:6])
        guardrail = Guardrail(.9, .2, .25)
        flex = prepare_flexible_medicare_plan(
            self.plan, baseline, costs, guardrail=guardrail,
            marketplace_living=(Decimal(6000), Decimal(6000)), **self.options,
        )
        planned = continue_sampled_medicare_horizon(self.plan, baseline, costs, **self.options)
        unchanged = continue_sampled_medicare_horizon(self.plan, baseline, costs, flexible=flex, **self.options)
        self.assertEqual(unchanged, planned)
        adverse = (replace(baseline[0], returns=(0., -.30, 0., 0.)), *baseline[1:])
        result = continue_sampled_medicare_horizon(self.plan, adverse, costs, flexible=flex, **self.options)
        self.assertEqual(result.marketplace[0].living_cut, 0)
        self.assertGreater(result.marketplace[1].living_cut, 0)
        self.assertGreater(result.medicare[0].living_cut, 0)
        for actual, reference in zip(result.medicare, planned.medicare, strict=True):
            opening = actual.opening.brokerage + actual.opening.ira
            plan_reserve = reference.opening.brokerage + reference.opening.ira
            expected = 300 * actual.price if opening < Fraction('.9') * plan_reserve else 0
            self.assertEqual(actual.living_cut, expected)
            self.assertEqual(actual.medical, reference.medical)
            self.assertEqual(actual.spending + actual.living_cut, reference.spending)
        altered = replace(costs[0], costs=replace(costs[0].costs, living=Decimal(7000)))
        with self.assertRaisesRegex(ValueError, 'same household, budgets'):
            continue_sampled_medicare_horizon(
                self.plan, adverse, (altered, *costs[1:]), flexible=flex, **self.options,
            )

    def test_four_medicare_rows_use_actual_rolling_tax_and_cash(self) -> None:
        """Carry the exact sampled amounts and use each actual two-year income observation."""
        result = continue_sampled_medicare_horizon(self.plan, self.market[:6], self.costs[:4], **self.options)
        first = continue_with_positive_ira(self.plan, self.market[:3], self.costs[0].costs,
                                          sampled=True, **self.options)
        self.assertEqual(result.marketplace, first.history)
        first_quote = result.medicare[0].settlement.quote
        self.assertEqual(first_quote.exact_traditional_draw, first.traditional_draw)
        self.assertAlmostEqual(float(first_quote.exact_tax_due), first.annual.funding.tax.tax_due, places=8)
        initial_magi = tuple(Fraction(facts.ordinary) * prior.sampled_cpi.price_index + prior.quote.exact_traditional_draw
                             for facts, prior in zip(self.plan.dated_cash, result.marketplace, strict=True))
        expected = (*initial_magi, *(row.settlement.quote.exact_traditional_draw for row in result.medicare[:2]))
        self.assertEqual(tuple(row.lookback_magi for row in result.medicare), expected)
        previous = result.medicare[0].opening
        for index, row in enumerate(result.medicare, 3):
            self.assertEqual(row.price, prod(1 + Fraction(step.inflation) for step in self.market[:index]))
            self.assertEqual(row.federal_factor, prod(1 + Fraction(step.inflation) for step in self.market[1:index]))
            self.assertEqual(row.opening, previous)
            self.assertEqual(row.settlement.funding.tax.premium_credit, 0)
            drawn = row.settlement.quote.exact_traditional_draw
            self.assertEqual(row.closing.ira, (previous.ira - drawn) * (1 + Fraction(row.observation.returns[1])))
            tax = row.settlement.quote.exact_tax_due
            self.assertIsNotNone(tax)
            self.assertEqual(row.closing.brokerage - row.closing.unpaid_tax - row.closing.unpaid_spending,
                             previous.brokerage + drawn - previous.unpaid_tax - previous.unpaid_spending
                             - row.spending - tax)
            previous = row.closing

    def test_standard_stresses_use_dated_market_and_healthcare_controls(self) -> None:
        """Reprice all 33 standard stresses through the approved cash horizon."""
        sample = fixture.OregonSampledMedicareTests.fixture
        codes = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
        ages = tuple(range(63, 106))
        default_end = 98
        default_length = default_end - 62
        base_health = OregonHealthPricing(
            baseline_inflation=Decimal('.01'), medical_inflation=Decimal('.02'),
            minimum_healthcare=Decimal(0), marketplace_other_healthcare=(Decimal(100), Decimal(200)),
        )
        for filing in ('Single', 'MFJ'):
            plan = replace(self.plan, opening_brokerage=Decimal(70_000), opening_ira=Decimal(100_000))
            costs = self.costs[0].costs
            if filing == 'MFJ':
                plan = replace(plan, filing=filing, spouse_opening_age=62, ira_owner=2, dated_cash=tuple(
                    replace(row, ordinary=Decimal(31_000), required_spending=Decimal(42_500),
                            coverage=replace(row.coverage, spouse_full_year=True)) for row in plan.dated_cash
                ))
                costs = OregonJointMedicareCash(
                    Decimal(6000), OregonOwnerMedicalCash(12, Decimal(2100), Decimal(100)),
                    OregonOwnerMedicalCash(12, Decimal(2250), Decimal(150)),
                )
            dates = tuple(range(2027, 2070))
            dated = tuple(OregonMedicareCashYear(year, costs, True) for year in dates[2:])
            fixed = tuple(MarketYear(year, .01, (0., 0., 0., 0.)) for year in dates)
            flex = prepare_flexible_medicare_plan(
                plan, fixed[:default_length], dated[:default_length - 2], guardrail=Guardrail(.8, .2, .25),
                marketplace_living=(Decimal(6000), Decimal(6000)), confirm_owned_ira=True, health=base_health,
                **self.options,
            )
            for code in codes:
                with self.subTest(filing=filing, code=code):
                    age = 100 if code == 2203 else 105 if code in (2204, 2205) else default_end
                    length = age - 62
                    inflation = {2201: .04, 2202: .05, 2205: .05}.get(code, .01)
                    floor = Decimal({2206: 18_000, 2207: 25_000}.get(code, 0))
                    lookup = ((code - 1) % 100) + 2001
                    rates = (sample.generator.sequence_path(ages, 63, 2, sample.fixture.shocks[lookup])
                             if code < 2201 else ((0., -.02 if code == 2205 else 0., 0., 0.),) * len(ages))
                    market = tuple(MarketYear(year, inflation, rate) for year, rate in zip(dates, rates, strict=True))
                    health = replace(base_health, minimum_healthcare=floor)
                    comparison = flex if 2101 <= code <= 2113 else None
                    actual = continue_sampled_medicare_horizon(
                        plan, market[:length], dated[:length - 2], confirm_owned_ira=True, flexible=comparison,
                        health=health, **self.options,
                    )
                    self.assertEqual(actual.medicare[-1].age, age)
                    for elapsed, row in enumerate(actual.medicare, 3):
                        gross = Decimal(2200 if filing == 'Single' else 4600)
                        health_index = (Fraction(1 + base_health.medical_inflation)
                                        * (1 + Fraction(inflation)) / Fraction(1 + base_health.baseline_inflation))
                        self.assertEqual(row.medical, Fraction(max(gross, floor)) * health_index**elapsed)
                        self.assertEqual(row.spending + row.living_cut, row.medical + 6000 * row.price)
                    if floor:
                        brokerage = Fraction(plan.opening_brokerage)
                        unpaid_tax = unpaid_bills = Fraction(0)
                        for row, facts in zip(actual.marketplace, plan.dated_cash, strict=True):
                            cash_price = row.sampled_cpi.price_index
                            gross_marketplace = Fraction(floor) * health.index(row.year - 2026, cash_price)
                            nonmedical = Fraction(facts.required_spending - facts.actual_covered_premium -
                                                  health.marketplace_other_healthcare[row.year - 2027])
                            tax = row.quote.exact_tax_due
                            self.assertIsNotNone(tax)
                            nominal_cash = brokerage + Fraction(facts.ordinary) * cash_price
                            expense = (nominal_cash + row.quote.exact_traditional_draw + row.sampled_cpi.premium_credit
                                       - tax - unpaid_tax - unpaid_bills - row.closing_brokerage
                                       + row.unpaid_tax + row.unpaid_spending)
                            self.assertEqual(expense, nonmedical * cash_price + gross_marketplace)
                            brokerage, unpaid_tax, unpaid_bills = row.closing_brokerage, row.unpaid_tax, row.unpaid_spending

    def test_exact_depleted_cash_reaches_age_74_but_never_admits_required_draws(self) -> None:
        """A depleted plan keeps unpaid costs through the last approved pre-distribution year."""
        plan = replace(self.plan, opening_ira=Decimal(0))
        result = continue_sampled_medicare_horizon(plan, self.market[:12], self.costs[:10], **self.options)
        self.assertEqual((result.medicare[-1].observation.year, result.medicare[-1].age), (2038, 74))
        self.assertTrue(all(row.closing.ira == 0 and row.settlement.quote.exact_traditional_draw == 0
                            for row in result.medicare))
        self.assertGreater(result.medicare[-1].closing.unpaid_spending, result.medicare[0].closing.unpaid_spending)
        with self.assertRaisesRegex(ValueError, 'ages 65 through 74'):
            continue_sampled_medicare_horizon(plan, self.market, self.costs, **self.options)

    def test_later_cash_requires_dated_medicare_and_no_other_income(self) -> None:
        """A stale year, partial coverage or unverified new income blocks the whole path."""
        first, second = self.costs[:2]
        for edited, message in (
            (replace(second, year=2029), 'dated market'),
            (replace(second, no_new_income_or_accounts=False), 'no new income'),
            (replace(second, costs=replace(second.costs, coverage_months=9)), 'twelve months of 2030'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                continue_sampled_medicare_horizon(self.plan, self.market[:4], (first, edited), **self.options)

    def test_joint_uses_both_enrollees_and_the_spouses_ira(self) -> None:
        """Apply the full Joint lookback and keep the one confirmed spouse IRA owner."""
        joint = replace(
            self.plan, filing='MFJ', spouse_opening_age=62, ira_owner=2,
            dated_cash=tuple(replace(row, ordinary=Decimal('31000'), required_spending=Decimal('42500'),
                                     coverage=replace(row.coverage, spouse_full_year=True))
                             for row in self.plan.dated_cash),
        )
        primary = OregonOwnerMedicalCash(12, Decimal('2100'), Decimal('100'))
        spouse = OregonOwnerMedicalCash(12, Decimal('2250'), Decimal('150'))
        costs = OregonJointMedicareCash(Decimal('6000'), primary, spouse)
        years = tuple(OregonMedicareCashYear(year, costs, True) for year in (2029, 2030))
        result = continue_sampled_medicare_horizon(joint, self.market[:4], years, **self.options)
        for row in result.medicare:
            self.assertEqual(row.medical, 4600 * row.price)
            self.assertEqual(row.spending, 10600 * row.price)
            self.assertGreater(row.settlement.quote.exact_traditional_draw, 0)
        half = replace(years[1], costs=replace(costs, spouse=replace(spouse, coverage_months=6)))
        with self.assertRaisesRegex(ValueError, 'twelve months of 2030'):
            continue_sampled_medicare_horizon(joint, self.market[:4], (years[0], half), **self.options)
        with self.assertRaisesRegex(ValueError, 'reviewed Oregon household'):
            continue_sampled_medicare_horizon(replace(joint, spouse_opening_age=61), self.market[:4], years, **self.options)

    def test_joint_surcharge_limit_is_inclusive_at_the_reviewed_base(self) -> None:
        """Use the reviewed Joint band at equality and withhold amounts strictly above it."""
        tables = self.options['tables']
        _require_zero_surcharge(tables, Fraction(218000), Fraction(1), Fraction(0), filing='MFJ', year=2030)
        with self.assertRaisesRegex(ValueError, 'actual 2028 return'):
            _require_zero_surcharge(tables, Fraction('218000.00001'), Fraction(1), Fraction(0), filing='MFJ', year=2030)

    def test_owned_ira_uses_prior_nominal_close_before_optional_funding(self) -> None:
        """Verify the first two required withdrawals and the last allowed age."""
        plan = replace(self.plan, opening_brokerage=Decimal('70000'), opening_ira=Decimal('100000'))
        market = (*self.market[:2], *(MarketYear(year, 0., (0., -.125 if year == 2039 else 0., 0., 0.))
                                     for year in range(2029, 2070)))
        costs = tuple(
            OregonMedicareCashYear(year, OregonMedicareCash(12, Decimal(0), Decimal(2100), Decimal(100)), True)
            for year in range(2029, 2070)
        )
        result = continue_sampled_medicare_horizon(plan, market, costs, confirm_owned_ira=True, **self.options)
        before, first, second = result.medicare[9:12]
        self.assertEqual((before.age, before.mandatory, first.age, second.age), (74, 0, 75, 76))
        self.assertEqual(first.opening, before.closing)
        self.assertEqual(second.opening, first.closing)
        for row, divisor in ((first, Fraction('24.6')), (second, Fraction('23.7'))):
            request = Fraction(ceil(row.opening.ira * 100 / divisor), 100)
            self.assertGreater(request, 0)
            self.assertEqual(row.mandatory, request)
            self.assertEqual(row.settlement.quote.exact_traditional_draw, request)
            self.assertEqual(row.settlement.quote.exact_brokerage_draw, 0)
            self.assertEqual(row.closing.ira, (row.opening.ira - request) * (1 + Fraction(row.observation.returns[1])))
            self.assertEqual(Fraction(str(row.settlement.funding.tax.federal.agi)), request)
            self.assertGreater(row.closing.brokerage, row.opening.brokerage)
        self.assertEqual(result.medicare[-1].age, 105)
        tables = self.options['tables']
        altered = TaxTables.from_cells({**tables._cells, 'B101': 24.5}, state_policy=tables.state_policy)
        with self.assertRaisesRegex(ValueError, 'Uniform Lifetime'):
            continue_sampled_medicare_horizon(plan, market, costs, confirm_owned_ira=True,
                                              **(self.options | {'tables': altered}))

    def test_joint_medicare_receipt_uses_the_spouses_actual_distribution(self) -> None:
        """Apply the owner's mandatory cash and use it in the actual two-year lookback."""
        plan = replace(
            self.plan, opening_brokerage=Decimal('180000'), opening_ira=Decimal('145000'),
            filing='MFJ', spouse_opening_age=62, ira_owner=2,
            dated_cash=tuple(replace(row, ordinary=Decimal('31000'), required_spending=Decimal('42500'),
                                     coverage=replace(row.coverage, spouse_full_year=True))
                             for row in self.plan.dated_cash),
        )
        market = (*self.market[:2], *(MarketYear(year, 0., (0., 0., 0., 0.)) for year in range(2029, 2042)))
        primary = OregonOwnerMedicalCash(12, Decimal('2100'), Decimal('100'))
        spouse = OregonOwnerMedicalCash(12, Decimal('2250'), Decimal('150'))
        years = tuple(OregonMedicareCashYear(year, OregonJointMedicareCash(Decimal(0), primary, spouse), True)
                      for year in range(2029, 2042))
        result = continue_sampled_medicare_horizon(plan, market, years, confirm_owned_ira=True, **self.options)
        observed, lookback = result.medicare[10], result.medicare[12]
        self.assertEqual((observed.observation.year, lookback.observation.year), (2039, 2041))
        self.assertGreater(observed.mandatory, 0)
        self.assertEqual(lookback.lookback_magi, observed.settlement.quote.exact_traditional_draw)
        self.assertEqual(observed.medical, 4600 * observed.price)
        tiny = Fraction('0.001')
        self.assertEqual(_mandatory_amount(75, tiny), tiny)
