"""Prove flexible settlements and exact sampled IRA handoffs in the reference."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.oregon_actual_paths import FlexibleOregonPath, MarketYear, SettledMarketYear, settle_oregon_path
from risk_engine.paths import Guardrail, ReturnModel, RiskInputs
from oregon_actual_cash_reference import expected_years
import test_risk_oregon_combined_actual_paths as existing


class OregonFlexSampledTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the existing tax policy and actual dated cash fixture."""
        cls.reference = existing.OregonActualPathTests()
        cls.reference.setUpClass()
        cls.plan,_ = cls.reference.plan('MFJ')

    def settle(
        self, market: tuple[MarketYear,...], *, sampled_ira: bool = False, flex: FlexibleOregonPath | None = None,
    ) -> tuple[SettledMarketYear, ...]:
        """Price the path without touching a worksheet or saved capture."""
        return settle_oregon_path(self.plan,market,tables=self.reference.tables,
                                  calendar=self.reference.calendar,sampled_ira=sampled_ira,flex=flex)

    def test_actual_cut_uses_prior_path_balance_and_pre_cut_living_cost(self) -> None:
        """Reconcile priced flexible cash and verify the exact trigger boundary."""
        plan, sample = self.reference.plan('MFJ')
        first_cash, later_cash = plan.dated_cash
        extra_spending = Decimal('5000')
        # The base fixture could fund the reduced bills without an IRA withdrawal.
        later_cash = replace(later_cash, required_spending=later_cash.required_spending + extra_spending)
        self.plan = replace(plan, dated_cash=(first_cash, later_cash))
        first,second = self.reference.vectors(self.plan,2001)
        fixed, = self.settle((first,second))[:1]
        base, = self.settle(self.reference.vectors(self.plan,1))[:1]
        base_opening=base.closing_brokerage+base.closing_ira
        actual_opening=fixed.closing_brokerage+fixed.closing_ira
        original_opening=Fraction(self.plan.opening_brokerage+self.plan.opening_ira)
        guardrail=Guardrail(trigger=.9,cut=.2,flexible_share=.25)
        costs=(Decimal('30500'),Decimal('30500'))
        flex=FlexibleOregonPath(guardrail,costs,(original_opening,base_opening))
        flexible=self.settle((first,second),flex=flex)
        self.assertEqual(flexible[0].living_cut,0)
        expected_cut = Decimal('30500') * Decimal('1.01') ** 2 * Decimal('.2') * Decimal('.25')
        self.assertLess(actual_opening, Fraction('.9') * base_opening)
        self.assertEqual(flexible[1].living_cut, Fraction(expected_cut))
        guardrail_cut = guardrail.reduction(True, float(actual_opening), float(base_opening), 30500 * 1.01 ** 2)
        self.assertAlmostEqual(float(expected_cut), guardrail_cut, places=10)

        opening, second_year = sample.yearly
        income, spending, premium, benchmark, spouse = second_year
        indexed_spending = Decimal(str(spending)) + extra_spending * Decimal('1.01') ** 2
        reduced_spending = indexed_spending - expected_cut
        once = (income, float(reduced_spending), premium, benchmark, spouse)
        twice = (income, float(reduced_spending - expected_cut), premium, benchmark, spouse)
        returns = tuple(Decimal(str(period.returns[1])) for period in (first, second))
        _, expected = expected_years(self.reference.tables, replace(sample, yearly=(opening, once)), ira_returns=returns)
        _, double_cut = expected_years(self.reference.tables, replace(sample, yearly=(opening, twice)), ira_returns=returns)
        self.assertNotAlmostEqual(expected[34], double_cut[34], places=6)

        settled = flexible[1]
        funding = settled.funding
        self.assertEqual(funding.funded, expected[5] == 'Funded')
        actual_values = {
            13: funding.tax.premium_credit, 14: settled.retirement_credit.credit,
            15: funding.tax.tax_due, 22: settled.unpaid_tax, 23: settled.unpaid_spending,
            30: funding.taxable_draw, 32: settled.closing_brokerage, 34: funding.traditional_draw,
            35: settled.closing_ira, 36: funding.tax.oregon.income_tax,
        }
        for column, value in actual_values.items():
            with self.subTest(fiscal_field=column):
                self.assertAlmostEqual(float(value), expected[column], places=6)
        self.assertGreater(settled.closing_ira, self.settle((first, second))[1].closing_ira)
        equality=replace(flex,guardrail=replace(guardrail,trigger=1),
                         planned_openings=(original_opening,actual_opening))
        self.assertEqual(self.settle((first,second),flex=equality)[1].living_cut,0)
        with self.assertRaisesRegex(ValueError,'cannot include healthcare'):
            self.settle((first,second),flex=replace(flex,living_cost=(Decimal('50000'),costs[1])))
        with self.assertRaisesRegex(ValueError,'fixed-plan openings'):
            self.settle((first,second),flex=replace(flex,planned_openings=(Fraction(0),base_opening)))

    def test_sampled_return_uses_its_exact_fractional_ira_capacity(self) -> None:
        """Resolve an actual seeded sample with no basis-point rounding."""
        mixes=((0.,1.),(1.,0.),(0.,1.),(0.,1.))
        generator=ReturnModel(RiskInputs((0.,0.),(.18,0.),((1.,0.),(0.,1.)),mixes,mixes,equity_assets=(0,)))
        vectors=generator.random_path((61,62),61,2026,17)
        market=tuple(MarketYear(year,.01,rates) for year,rates in zip((2027,2028),vectors,strict=True))
        self.assertGreater(abs(vectors[0][1]-round(vectors[0][1],4)),1e-8)
        with self.assertRaisesRegex(ValueError,'basis points'):
            self.settle(market)
        first,last=self.settle(market,sampled_ira=True)
        expected=(Fraction(self.plan.opening_ira)-Fraction(str(first.funding.traditional_draw)))*(1+Fraction(vectors[0][1]))
        self.assertEqual(first.closing_ira,expected)
        self.assertGreater(last.closing_ira,0)
        case=replace(self.plan,opening_ira=Decimal('3000.0126'))
        first,last=settle_oregon_path(case,market,tables=self.reference.tables,calendar=self.reference.calendar,
                                     sampled_ira=True)
        self.assertEqual(last.funding.traditional_draw,float(first.closing_ira))
        self.assertEqual(last.closing_ira,0)


    def test_each_sample_matches_the_dated_fiscal_quote_and_cash_reference(self) -> None:
        """Compare seeded observed paths in both filings without changing their return precision."""
        mixes=((0.,1.),(1.,0.),(0.,1.),(0.,1.))
        generator=ReturnModel(RiskInputs((0.,0.),(.18,0.),((1.,0.),(0.,1.)),mixes,mixes,equity_assets=(0,)))
        for filing in ('Single','MFJ'):
            plan,sample=self.reference.plan(filing)
            ages=(plan.primary_opening_age+1,plan.primary_opening_age+2)
            for trial in range(17,25):
                with self.subTest(filing=filing,trial=trial):
                    vectors=generator.random_path(ages,ages[0],2026,trial)
                    actual=tuple(MarketYear(year,.01,rates) for year,rates in zip((2027,2028),vectors,strict=True))
                    observed=settle_oregon_path(plan,actual,tables=self.reference.tables,
                                                calendar=self.reference.calendar,sampled_ira=True)
                    year_returns=tuple(Decimal.from_float(rates[1]) for rates in vectors)
                    wanted=expected_years(self.reference.tables, sample, ira_returns=year_returns)
                    for settled,expected in zip(observed,wanted,strict=True):
                        for value,column in (
                            (settled.funding.traditional_draw,34),(settled.retirement_credit.credit,14),
                            (settled.funding.tax.premium_credit,13),(settled.funding.tax.tax_due,15),
                            (settled.closing_ira,35),(settled.unpaid_spending,23),
                        ):
                            self.assertAlmostEqual(float(value),expected[column],places=6)
