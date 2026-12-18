"""Check the state quote contract: purity, quote order, state isolation and California thresholds."""

from __future__ import annotations

from dataclasses import replace
from unittest import TestCase

import state_plain
from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.state_quote import (
    CONTRACT, CaliforniaQuote, KansasFacts, KansasQuote, NoStateIncomeTax, StateQuoteRequest,
)
from risk_engine.tax import KansasTaxInputs, TaxInputs, TaxTables
from risk_engine.workbook_cent_requests import LegacyGrid, search_boundaries
from state_policy import (
    CALIFORNIA_POLICY_V1,
    CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_PLANNING_POLICY, TEXAS_POLICY,
)
from state_quote_baseline import tax_cells


def request(**changes: object) -> StateQuoteRequest:
    """A fictional candidate's final federal facts."""
    base = StateQuoteRequest(
        ordinary_before_ss=180_000.0, hsa_contribution=4_000.0, qualified_dividends=6_000.0,
        realized_gain=25_000.0, loss_limit=3_000.0, federal_agi=205_000.0,
        federal_taxable_social_security=0.0, federal_income_tax=31_000.0, sdi=1_300.0,
        opening_state_loss=10_000.0, traditional_draw=20_000.0, conversion=0.0,
    )
    return replace(base, **changes)


class StateQuoteContractTests(TestCase):
    """Every state quote follows the same contract."""

    @classmethod
    def setUpClass(cls) -> None:
        """Build 2027 quotes from the tracked workbook's tables."""
        cells = tax_cells()
        cls.years = {
            policy.jurisdiction: TaxTables.from_cells(cells, state_policy=policy).for_year(
                2027, .03, 1.03, 'MFJ', 66, 64)
            for policy in (CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY, KANSAS_PLANNING_POLICY)
        }
        cls.kansas_facts = KansasFacts(0.0, 0.0, 0.0, 0.0)

    def quotes(self) -> dict[str, object]:
        """The state quote of each priced state."""
        return {state: year.state for state, year in self.years.items()}

    def test_each_state_gets_its_own_quote_type_and_policy(self) -> None:
        """CA, KS and the no-tax states are separate implementations bound to their policy."""
        quotes = self.quotes()
        self.assertIsInstance(quotes['CA'], CaliforniaQuote)
        self.assertIsInstance(quotes['KS'], KansasQuote)
        self.assertEqual(quotes['FL'], NoStateIncomeTax(FLORIDA_POLICY))
        self.assertEqual(quotes['TX'], NoStateIncomeTax(TEXAS_POLICY))
        for state, quote in quotes.items():
            self.assertEqual(quote.policy.jurisdiction, state)
        self.assertEqual(CONTRACT, 'state-quote-v1')

    def test_quoting_is_pure_and_repeatable(self) -> None:
        """Two quotes of the same request are equal and the request is unchanged."""
        for state, quote in self.quotes().items():
            facts = request(kansas=self.kansas_facts if state == 'KS' else None)
            before = repr(facts)
            first = state_plain.price(quote, facts, detail=True)
            self.assertEqual(first, state_plain.price(quote, facts, detail=True), state)
            self.assertEqual(repr(facts), before, state)

    def test_compact_quotes_leave_the_carry_for_settlement(self) -> None:
        """Only a detailed quote computes the closing carry; the tax is the same either way."""
        quote = self.quotes()['CA']
        compact, detailed = state_plain.price(quote, request(), detail=False), state_plain.price(quote, request(), detail=True)
        self.assertEqual(compact.closing_state_loss, 0.0)
        self.assertEqual(replace(detailed, closing_state_loss=0.0), compact)

    def test_federal_tax_does_not_feed_these_states(self) -> None:
        """CA, KS, FL and TX quotes ignore federal income tax and the conversion amount."""
        for state, quote in self.quotes().items():
            facts = request(kansas=self.kansas_facts if state == 'KS' else None)
            moved = replace(facts, federal_income_tax=0.0, conversion=5_000.0)
            self.assertEqual(state_plain.price(quote, facts, detail=True), state_plain.price(quote, moved, detail=True), state)

    def test_florida_and_texas_charge_nothing(self) -> None:
        """No income tax, payroll, carry or deduction, and no search steps."""
        for state in ('FL', 'TX'):
            quote = self.quotes()[state]
            self.assertEqual(state_plain.price(quote, request(), detail=True).income_tax, 0.0)
            self.assertEqual(quote.payroll(200_000.0, 100_000.0), 0.0)
            self.assertFalse(quote.charges_state_tax)
            self.assertIsInstance(search_boundaries(quote), LegacyGrid)

    def test_every_quote_reports_its_return_steps(self) -> None:
        """Taxable income and tax follow from the steps the workbook shows; FL and TX steps are 0."""
        for state, quote in self.quotes().items():
            result = state_plain.price(quote, request(kansas=self.kansas_facts if state == 'KS' else None), detail=False)
            with self.subTest(state=state):
                self.assertEqual(result.income_tax, max(0.0, result.tax_before_credit - result.exemption_credit))
                if state == 'CA':
                    self.assertEqual(result.state_deduction, quote.deduction)
                    self.assertEqual(result.taxable, max(0.0, result.state_agi - (
                        result.state_deduction + result.federal_tax_subtraction)))
                    self.assertGreater(result.tax_before_credit, result.income_tax)
                if state in ('FL', 'TX'):
                    self.assertEqual((result.state_deduction, result.federal_tax_subtraction,
                                      result.tax_before_credit), (0.0, 0.0, 0.0))

    def test_kansas_facts_belong_only_to_kansas(self) -> None:
        """Kansas facts are refused elsewhere, and Kansas refuses a request without them."""
        for state in ('CA', 'FL', 'TX'):
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, 'require the Kansas policy'):
                state_plain.price(self.quotes()[state], request(kansas=self.kansas_facts), detail=False)
        with self.assertRaisesRegex(ValueError, 'requires explicit Kansas income facts'):
            state_plain.price(self.quotes()['KS'], request(), detail=False)
        with self.assertRaisesRegex(ValueError, 'requires explicit Kansas income facts'):
            self.years['KS'].evaluate(TaxInputs(50_000.0), 0, 0, 0)

    def test_a_california_credit_is_refused_for_every_other_state(self) -> None:
        """Kansas, Florida and Texas reject a dated California credit instead of ignoring it."""
        cells = tax_cells()
        for policy in (KANSAS_PLANNING_POLICY, FLORIDA_POLICY, TEXAS_POLICY):
            exemption = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)
            with self.subTest(state=policy.jurisdiction), self.assertRaisesRegex(
                    ValueError, 'California exemption policy must match'):
                TaxTables.from_cells(cells, state_policy=policy).for_year(
                    2027, .03, 1.03, 'MFJ', 66, 64, california_exemption=exemption)

    def test_kansas_starts_from_federal_agi_less_taxable_social_security(self) -> None:
        """Raising taxable Social Security by a dollar lowers Kansas tax by the marginal rate or less."""
        quote = self.quotes()['KS']
        low = state_plain.price(quote, request(kansas=self.kansas_facts, federal_agi=90_000.0), detail=False)
        exempt = state_plain.price(quote, request(kansas=self.kansas_facts, federal_agi=90_000.0,
                                     federal_taxable_social_security=20_000.0), detail=False)
        self.assertLess(exempt.income_tax, low.income_tax)
        self.assertIsNotNone(exempt.kansas)
        assert exempt.kansas is not None and low.kansas is not None
        self.assertEqual(low.kansas.kansas_agi - exempt.kansas.kansas_agi, 20_000.0)


class CaliforniaThresholdTests(TestCase):
    """California boundaries priced on both sides."""

    @classmethod
    def setUpClass(cls) -> None:
        """A 2027 joint California quote from the tracked tables."""
        cls.year = TaxTables.from_cells(tax_cells(), state_policy=CALIFORNIA_POLICY).for_year(
            2027, .03, 1.03, 'MFJ', 66, 64)
        quote = cls.year.state
        assert isinstance(quote, CaliforniaQuote)
        cls.quote = quote

    def tax_at_taxable(self, taxable: float) -> float:
        """California tax for a candidate whose California taxable income is exactly ``taxable``."""
        income = taxable + self.quote.deduction
        facts = request(ordinary_before_ss=income, hsa_contribution=0.0, qualified_dividends=0.0,
                        realized_gain=0.0, opening_state_loss=0.0, federal_agi=10_000_000.0)
        return state_plain.price(self.quote, facts, detail=False).income_tax

    def test_mental_health_surcharge_starts_above_one_million(self) -> None:
        """The surcharge adds exactly its rate on each dollar above $1,000,000 of taxable income."""
        self.assertEqual(self.quote.surtax_threshold, 1_000_000)
        chart = self.quote.brackets.tax
        below = self.tax_at_taxable(999_900.0)
        at = self.tax_at_taxable(1_000_000.0)
        above = self.tax_at_taxable(1_000_100.0)
        self.assertEqual(self.quote.surtax_rate, .01)
        self.assertAlmostEqual(at - below, chart(1_000_000.0) - chart(999_900.0), places=6)
        self.assertAlmostEqual(above - at, chart(1_000_100.0) - chart(1_000_000.0) + 1.0, places=6)

    def test_exemption_credit_falls_in_whole_steps_on_federal_agi(self) -> None:
        """ca-individual-v2: each $2,500 over the threshold, or part of one, takes $6 from every exemption."""
        threshold, step, n = self.quote.credit_threshold, self.quote.credit_step, self.quote.credit_count
        self.assertEqual(threshold, round(threshold))
        self.assertEqual(self.quote.credit, round(self.quote.credit))

        def credit(agi: float) -> float:
            return state_plain.price(self.quote, request(federal_agi=agi), detail=False).exemption_credit

        full = n * self.quote.credit
        self.assertEqual(credit(threshold), full)
        self.assertEqual(credit(threshold + 0.49), full)
        self.assertEqual(credit(threshold + 0.5), full - 6 * n)
        self.assertEqual(credit(threshold + step), full - 6 * n)
        self.assertEqual(credit(threshold + step + 1), full - 12 * n)
        last = threshold + step * (self.quote.credit // 6)
        self.assertEqual(credit(last), n * (self.quote.credit % 6))
        self.assertEqual(credit(last + 1), 0)
        previous = full
        for agi in range(int(threshold) - 10, int(last) + 2 * int(step), 97):
            value = credit(float(agi))
            self.assertLessEqual(value, previous)
            self.assertEqual((full - value) % (6 * n) if value else 0, 0)
            previous = value
        self.assertIsInstance(search_boundaries(self.quote), LegacyGrid)

    def test_a_ca_individual_v1_workbook_keeps_its_continuous_phaseout(self) -> None:
        """A saved v1 workbook is checked against the phaseout it was built with, from the unrounded amounts."""
        year = TaxTables.from_cells(tax_cells(), state_policy=CALIFORNIA_POLICY_V1).for_year(
            2027, .03, 1.03, 'MFJ', 66, 64)
        quote = year.state
        assert isinstance(quote, CaliforniaQuote)
        cells = tax_cells()
        # The v1 worksheet: joint personal credit plus one senior credit per senior, phased out per dollar.
        credit = (cells['B243'] + cells['B244']) * 1.03  # one spouse is 65 or older
        threshold = round(cells['B192'] * 1.034) * 1.03
        for agi in (threshold - 100, threshold, threshold + 0.5, threshold + 1_234.56, threshold + 60_000):
            with self.subTest(agi=agi):
                reduction = cells['B195'] * max(0.0, agi - threshold) / cells['B194']
                expected = max(0.0, credit - 3 * reduction)
                self.assertAlmostEqual(state_plain.price(quote, request(federal_agi=agi), detail=False).exemption_credit,
                                       expected, places=9)

    def test_sdi_is_uncapped_payroll_and_not_income_tax(self) -> None:
        """SDI is the rate on all wages, is the same for every candidate, and stays out of income tax."""
        rate = self.quote.sdi_rate
        assert rate is not None
        self.assertEqual(self.quote.payroll(200_000.0, 100_000.0), 300_000.0 * rate)
        _, sdi = self.year.payroll_taxes(250_000.0, 50_000.0)
        self.assertEqual(sdi, 300_000.0 * rate)
        income = TaxInputs(300_000.0, sdi=sdi)
        small, large = self.year.evaluate(income, 0, 0, 0), self.year.evaluate(income, 40_000, 0, 0)
        for result in (small, large):
            federal = result.federal_ordinary + result.federal_gains + result.niit + result.amt
            self.assertAlmostEqual(result.total_tax - result.state_income_tax - federal, sdi, places=6)
        self.assertGreater(large.state_income_tax, small.state_income_tax)

    def test_kansas_inputs_cannot_reach_california(self) -> None:
        """A Kansas candidate under the California policy is refused before pricing."""
        kansas = KansasTaxInputs(
            50_000.0, full_year_kansas_resident=True, standard_deduction=True, matches_federal_capital_basis=True,
            unsupported_items=(), federal_taxable_kansas_exempt_retirement=0.0,
            federal_taxable_us_obligation_interest=0.0, federal_exempt_non_kansas_municipal_interest=0.0,
            federal_excluded_kpers_contributions=0.0,
        )
        with self.assertRaisesRegex(ValueError, 'require the Kansas policy'):
            self.year.evaluate(kansas, 0, 0, 0)
