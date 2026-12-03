"""Keep exact observed CPI and Marketplace inputs in the independent Oregon path."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.native_paths import NativeReturnModel
from risk_engine.oregon_actual_paths import (
    CombinedOregonPath, FlexibleOregonPath, MarketYear, SettledMarketYear, settle_oregon_path,
)
from risk_engine.oregon_marketplace import _PUBLISHED_GUIDELINE
from risk_engine.paths import Guardrail, RiskInputs
import test_risk_oregon_combined_actual_paths as fixtures


class OregonVariableCpiTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use existing dated policy inputs and native market random-stream configuration."""
        cls.fixture = fixtures.OregonActualPathTests()
        cls.fixture.setUpClass()
        mixes = ((0., 1.), (1., 0.), (0., 1.), (0., 1.))
        cls.generator = NativeReturnModel(RiskInputs(
            (0., 0.), (.18, 0.), ((1., 0.), (0., 1.)), mixes, mixes, equity_assets=(0,),
        ))

    def observe(self, plan: CombinedOregonPath, trial: int = 17) -> tuple[MarketYear, ...]:
        """Produce two real paired annual observations from the common generator."""
        ages = (plan.primary_opening_age + 1, plan.primary_opening_age + 2)
        path = self.generator.market_path(ages, ages[0], 2026, trial, inflation=.01, vary_inflation=True)
        return tuple(MarketYear(year, cpi, returns) for year, cpi, returns in zip(
            (2027, 2028), path.inflation, path.returns, strict=True,
        ))

    def settle(self, plan: CombinedOregonPath, market: tuple[MarketYear, ...], *, sampled_cpi: bool = True,
               ) -> tuple[SettledMarketYear, ...]:
        """Use the exact CPI route without changing the fixed-policy defaults."""
        return settle_oregon_path(plan, market, tables=self.fixture.tables, calendar=self.fixture.calendar,
                                  sampled_cpi=sampled_cpi, sampled_ira=True)

    def closed_cash(self, first: str, second: str, *, spending: str = '39000') -> CombinedOregonPath:
        """Build a case with no investment capacity, so ordinary cash sets the ACA ratio."""
        base, _ = self.fixture.plan('Single')
        return replace(
            base, opening_brokerage=Decimal(0), opening_ira=Decimal(0),
            dated_cash=(replace(base.dated_cash[0], ordinary=Decimal(first), required_spending=Decimal(spending)),
                        replace(base.dated_cash[1], ordinary=Decimal(second), required_spending=Decimal('75000'))),
        )

    def test_native_rates_keep_cumulative_cash_and_prior_year_fpl_separate(self) -> None:
        """Check two filings against exact observed rates, cash conservation and cutoff formula."""
        for filing in ('Single', 'MFJ'):
            with self.subTest(filing=filing):
                plan, _ = self.fixture.plan(filing)
                market = self.observe(plan)
                first_rate, second_rate = (Fraction(step.inflation) for step in market)
                self.assertNotEqual(first_rate, second_rate)
                self.assertNotEqual(first_rate, Fraction(str(market[0].inflation)))
                rows = self.settle(plan, market)
                with self.assertRaisesRegex(ValueError, 'basis points|fixed CPI'):
                    self.settle(plan, market, sampled_cpi=False)
                price, brokerage, ira = Fraction(1), Fraction(plan.opening_brokerage), Fraction(plan.opening_ira)
                unpaid_tax = unpaid_spending = Fraction(0)
                for elapsed, (row, observed, dated) in enumerate(zip(rows, market, plan.dated_cash, strict=True), 1):
                    rate = Fraction(observed.inflation)
                    price *= 1 + rate
                    indexed = row.sampled_cpi
                    assert indexed is not None
                    self.assertEqual(indexed.rate, rate)
                    self.assertEqual(indexed.price_index, price)
                    self.assertEqual(indexed.federal_index, 1 if elapsed == 1 else 1 + second_rate)
                    fpl = _PUBLISHED_GUIDELINE[filing] * (1 + first_rate if elapsed == 2 else 1)
                    self.assertEqual(indexed.marketplace_guideline, fpl)
                    draw = row.quote.exact_traditional_draw
                    income = Fraction(dated.ordinary) * price
                    self.assertEqual(row.funding.tax.federal.agi, float(income + draw))
                    credit = indexed.premium_credit
                    self.assertEqual(row.funding.tax.premium_credit, float(credit))
                    tax = row.quote.exact_tax_due if row.quote.exact_tax_due is not None else Fraction(str(row.funding.tax.tax_due))
                    self.assertEqual(row.closing_ira, (ira - draw) * (1 + Fraction(observed.returns[1])))
                    self.assertEqual(
                        row.closing_brokerage - row.unpaid_tax - row.unpaid_spending,
                        brokerage + income + draw + credit - unpaid_tax - unpaid_spending
                        - Fraction(dated.required_spending) * price - tax,
                    )
                    brokerage, ira = row.closing_brokerage, row.closing_ira
                    unpaid_tax, unpaid_spending = row.unpaid_tax, row.unpaid_spending

    def test_variable_mode_checks_invalid_rates(self) -> None:
        """Reject malformed observations before using either year of the path."""
        plan, _ = self.fixture.plan('Single')
        first, second = self.observe(plan)
        for bad in (True, float('nan'), -1., 1.01):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'sampled inflation'):
                self.settle(plan, (replace(first, inflation=bad), second))

    def test_sampled_flexible_policy_cuts_living_after_exact_balance_comparison(self) -> None:
        """Check the optional policy shares the same CPI and leaves premiums eligible."""
        plan, _ = self.fixture.plan('MFJ')
        market = self.observe(plan, 3)
        fixed_market = self.fixture.vectors(plan, 1)
        baseline = self.settle(plan, fixed_market, sampled_cpi=False)[0]
        fixed = self.settle(plan, market)
        planned_openings = (Fraction(plan.opening_brokerage + plan.opening_ira),
                            baseline.closing_brokerage + baseline.closing_ira)
        flex = FlexibleOregonPath(Guardrail(.9, .2, .25), (Decimal('30500'), Decimal('30500')), planned_openings)
        actual = settle_oregon_path(
            plan, market, tables=self.fixture.tables, calendar=self.fixture.calendar,
            sampled_cpi=True, sampled_ira=True, flex=flex,
        )
        self.assertEqual(actual[0], fixed[0])
        second, fixed_second = actual[1].sampled_cpi, fixed[1].sampled_cpi
        assert second is not None and fixed_second is not None
        self.assertEqual(actual[1].living_cut, 30500 * second.price_index * Fraction('.05'))
        self.assertEqual(second.marketplace_guideline, fixed_second.marketplace_guideline)
        self.assertLessEqual(actual[1].quote.exact_traditional_draw, fixed[1].quote.exact_traditional_draw)

    def test_exact_2028_aca_boundary_keeps_an_unrounded_negative_price(self) -> None:
        """Use prior observed CPI exactly, even when the 2028 cash index differs."""
        plan, _ = self.fixture.plan('Single')
        first = MarketYear(2027, -.013826319330093, (0., 0., 0., 0.))
        second = MarketYear(2028, .026731541, (0., 0., 0., 0.))
        rows = self.settle(plan, (first, second))
        second_cpi = rows[1].sampled_cpi
        assert second_cpi is not None
        self.assertEqual(second_cpi.marketplace_guideline, Fraction(15960) * (1 + Fraction(first.inflation)))
        self.assertGreater(second_cpi.price_index, 1)

    def test_aca_cliffs_are_exact_even_when_both_agi_quotes_are_equal(self) -> None:
        """Exercise inclusive 100%/400% with observations below binary64 dollar spacing."""
        first = MarketYear(2027, -.013826319330093, (0., 0., 0., 0.))
        second = MarketYear(2028, 0., (0., 0., 0., 0.))
        for income, delta in (('15960', -(2. ** -60)), ('63840', 2. ** -60)):
            with self.subTest(income=income):
                plan = self.closed_cash('21000', income)
                at = self.settle(plan, (first, second))[-1]
                past = self.settle(plan, (first, replace(second, inflation=delta)))[-1]
                self.assertEqual(at.funding.tax.federal.agi, past.funding.tax.federal.agi)
                self.assertGreater(at.funding.tax.premium_credit, 0)
                self.assertEqual(past.funding.tax.premium_credit, 0)
                self.assertGreater(past.unpaid_spending, at.unpaid_spending)

    def test_uncertified_state_boundaries_refuse_the_whole_path(self) -> None:
        """Withhold a path when the binary quote can choose the wrong state bracket."""
        first = MarketYear(2027, 2. ** -60, (0., 0., 0., 0.))
        second = MarketYear(2028, .01, (0., 0., 0., 0.))
        for plan, message in (
            (self.closed_cash('100000', '21000'), 'state AGI cliff'),
            (self.closed_cash('7460', '21000'), 'rounded state chart cliff'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.settle(plan, (first, second))
        covered = self.settle(self.closed_cash('21000', '21000', spending='31107.115'), (first, second))
        short = self.settle(self.closed_cash('21000', '21000', spending='31107.135'), (first, second))
        self.assertTrue(covered[0].funding.funded)
        self.assertFalse(short[0].funding.funded)

    def test_exact_cash_margin_distinguishes_the_adjacent_inflation_values(self) -> None:
        """Use the correct funding sign even when the displayed tax amounts are identical."""
        second = MarketYear(2028, .01, (0., 0., 0., 0.))
        plan = self.closed_cash('21000', '21000', spending='31107.125')
        quotes = []
        for observed in (-(2. ** -60), 0., 2. ** -60):
            first = MarketYear(2027, observed, (0., 0., 0., 0.))
            result = self.settle(plan, (first, second))[0]
            expected = -Fraction('2496.125') * Fraction(observed)
            self.assertIsNotNone(result.quote.exact_tax_due)
            self.assertEqual(result.funding.funded, expected >= 0)
            self.assertEqual(result.unpaid_spending, max(Fraction(0), -expected))
            quotes.append(result.funding.tax)
        self.assertEqual(quotes, [quotes[0]] * 3)
