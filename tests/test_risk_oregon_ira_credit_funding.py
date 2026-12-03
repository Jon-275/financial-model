"""Reconcile credit-aware funding to individual IRA draws and statutory credit arithmetic."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from math import ceil, floor
from unittest import TestCase

from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_ira_credit_funding import (
    OregonIraExactCash, OregonIraFundingFacts, solve_oregon_ira_credit_funding,
)
from risk_engine.oregon_signed_funding import solve_oregon_signed_funding
from risk_engine.tax import TaxInputs
import test_risk_oregon_signed_funding as signed_tests


def money(value: int | float) -> Decimal:
    """Keep each synthetic fixture's explicitly entered decimal values."""
    return Decimal(str(value))


class OregonIraCreditFundingTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Reuse the fictional federal tables without inheriting the prior tests."""
        signed_tests.OregonSignedFundingTests.setUpClass()

    def setUp(self) -> None:
        """Build nominal facts for a Single owner with ordinary income."""
        self.fixture = signed_tests.OregonSignedFundingTests()
        self.fixture.setUp()
        self.cash = self.fixture.cash
        self.facts = OregonIraFundingFacts(traditional_owner=1, primary_year_end_age=62, nonpension_household_income=0)

    def candidate(self, pricer: OregonCandidatePricer, cash: FundingInputs, facts: OregonIraFundingFacts,
                  request: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
        """Apply independent draw formulas and the DOR credit worksheet to one request."""
        minimum, capacity, brokerage = map(money, (cash.mandatory, cash.traditional_available, cash.taxable_available))
        available = max(Decimal(0), request - minimum)
        preferred = min(capacity - minimum, money(cash.headroom)) if cash.order == 2 else Decimal(0)
        taxable = min(brokerage, max(Decimal(0), available - preferred))
        traditional = min(capacity, minimum + available - taxable)
        tax = pricer.price(traditional_draw=float(traditional), conversion=0, realized_gain=0)
        household = money(facts.nonpension_household_income) + traditional
        owner_age = facts.primary_year_end_age if facts.traditional_owner == 1 else facts.spouse_year_end_age
        base, maximum = (30_000, 15_000) if pricer.filing_status == 'MFJ' else (15_000, 7_500)
        credit = Decimal(0)
        if owner_age >= 62 and pricer.year < 2032:
            net_pension = min(traditional, max(Decimal(0), maximum - max(Decimal(0), household - base)))
            credit = min(money(tax.oregon.income_tax), Decimal('.09') * net_pension)
        state_tax = money(tax.oregon.income_tax) - credit
        margin = (money(cash.cash_income) + taxable + traditional - money(cash.required_spending)
                  - money(cash.opening_tax_payable) - money(tax.federal.total_tax) - state_tax)
        return taxable, traditional, state_tax, credit, margin

    def sweep(self, pricer: OregonCandidatePricer, cash: FundingInputs, facts: OregonIraFundingFacts) -> Decimal:
        """Find the first funded request or earliest best margin by exhaustive direct pricing."""
        mandatory = money(cash.mandatory)
        cap = money(cash.traditional_available) + money(cash.taxable_available)
        preferred = min(money(cash.headroom), money(cash.traditional_available) - mandatory) if cash.order == 2 else 0
        brokerage_edge = mandatory + preferred + money(cash.taxable_available)
        endpoints = {Decimal(0), mandatory, cap, mandatory + preferred, brokerage_edge}
        endpoints.update(Decimal(rank)/100 for rank in range(floor(mandatory*100)+1, ceil(cap*100)))
        best_request = Decimal(0)
        best = self.candidate(pricer, cash, facts, best_request)
        for request in sorted(endpoints):
            quote = self.candidate(pricer, cash, facts, request)
            if quote[-1] > best[-1]:
                best_request, best = request, quote
            if quote[-1] >= 0:
                best_request, best = request, quote
                break
        result = solve_oregon_ira_credit_funding(pricer, cash, facts)
        actual = result.funding
        self.assertEqual(actual.requested_draw, float(best_request))
        self.assertEqual((actual.taxable_draw, actual.traditional_draw, actual.roth_draw),
                         (float(best[0]), float(best[1]), 0))
        self.assertAlmostEqual(actual.tax.oregon.income_tax, float(best[2]), places=8)
        self.assertAlmostEqual(result.retirement_credit.credit, float(best[3]), places=8)
        self.assertAlmostEqual(actual.margin, float(best[4]), places=8)
        self.assertEqual(actual.funded, best[4] >= 0)
        self.assertAlmostEqual(actual.tax.tax_due, actual.tax.federal.total_tax + float(best[2]), places=8)
        return best_request

    def test_first_funded_cent_on_both_sides_of_phaseout_limits(self) -> None:
        """Use short sweeps straddling phaseout start and end for both profiles."""
        for filing, floor_income, edge in (
            ('Single', 6_000, 9_000), ('Single', 5_000, 17_500),
            ('MFJ', 8_000, 22_000), ('MFJ', 12_000, 33_000),
        ):
            cash = replace(self.cash, cash_income=12_000, opening_tax_payable=125.125,
                           traditional_available=edge+.10, opening_traditional=edge+.10, mandatory=edge-.05)
            pricer = self.fixture.pricer(TaxInputs(floor_income), cash, filing=filing)
            facts = replace(self.facts, nonpension_household_income=floor_income,
                            spouse_year_end_age=61 if filing == 'MFJ' else None)
            for step in ('-.01', '.01'):
                target = money(edge) + Decimal(step)
                with self.subTest(filing=filing, request=target):
                    available = self.candidate(pricer, cash, facts, target)[-1]
                    annual = replace(cash, required_spending=float(available-Decimal('.001')))
                    self.assertEqual(self.sweep(pricer, annual, facts), target)

    def test_rounded_oregon_chart_jump_can_make_smaller_draw_best(self) -> None:
        """At $2,000 a rounded state bracket raises tax by more than one additional cent."""
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026, cpi_u_average=Decimal(330))
        cash = replace(self.cash, cash_income=10_000, traditional_available=2_000.03,
                       opening_traditional=2_000.03, mandatory=1_999.97)
        pricer = self.fixture.pricer(TaxInputs(12_805), cash, forecast=forecast)
        facts = replace(self.facts, nonpension_household_income=12_805)
        edge = Decimal(2_000)
        before = self.candidate(pricer, cash, facts, edge)
        after = self.candidate(pricer, cash, facts, edge+Decimal('.01'))
        self.assertAlmostEqual(float(before[2]), 250.25)
        self.assertAlmostEqual(float(after[2]), 250.999975)
        earliest = replace(cash, required_spending=float(before[-1]-Decimal('.001')))
        short = replace(cash, required_spending=float(before[-1]+Decimal('.001')))
        self.assertEqual(self.sweep(pricer, earliest, facts), edge)
        self.assertEqual(self.sweep(pricer, short, facts), edge)
        self.assertFalse(solve_oregon_ira_credit_funding(pricer, short, facts).funding.funded)

    def test_rounded_oregon_chart_drop_can_fund_first_at_next_cent(self) -> None:
        """Price the first cent after a rounded state liability falls at a chart edge."""
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026, cpi_u_average=Decimal(325))
        cash = replace(self.cash, cash_income=10_000, traditional_available=2_000.03,
                       opening_traditional=2_000.03, mandatory=1_999.97)
        pricer = self.fixture.pricer(TaxInputs(12_560), cash, forecast=forecast)
        facts = replace(self.facts, nonpension_household_income=12_560)
        edge = Decimal(2_000)
        before = self.candidate(pricer, cash, facts, edge)
        after = self.candidate(pricer, cash, facts, edge+Decimal('.01'))
        self.assertGreater(before[2] - after[2], Decimal('.50'))
        annual = replace(cash, required_spending=float((before[-1]+after[-1])/2))
        self.assertEqual(self.sweep(pricer, annual, facts), edge+Decimal('.01'))

    def test_mandatory_fractional_ira_and_at_cost_brokerage_use_actual_funds(self) -> None:
        """Preserve dollar precision and never count the brokerage request as pension."""
        cash = replace(self.cash, required_spending=4_000, taxable_available=.017, opening_brokerage_basis=.017,
                       traditional_available=2_000.009, opening_traditional=2_000.009, mandatory=2_000.003)
        pricer = self.fixture.pricer(TaxInputs(16_000), cash)
        facts = replace(self.facts, nonpension_household_income=16_000)
        self.assertEqual(self.sweep(pricer, cash, facts), Decimal('2000.026'))
        result = solve_oregon_ira_credit_funding(pricer, cash, facts)
        self.assertAlmostEqual(result.retirement_credit.credit, 180.00081, places=8)
        self.assertEqual(result.funding.basis_removed, .017)
        self.assertFalse(result.funding.funded)

    def test_exact_non_marketplace_obligation_changes_first_funded_cent(self) -> None:
        """Do not lose a carried amount below one binary64 quote increment."""
        cash = FundingInputs(
            cash_income=0, required_spending=1, hsa_paid=0, opening_tax_payable=0,
            taxable_available=1, traditional_available=1, roth_available=0, mandatory=0, headroom=0,
            opening_traditional=1, basis_ratio=1, requested_conversion=0, order=1, conversion_allowed=False,
        )
        pricer = self.fixture.pricer(TaxInputs(0), cash)
        self.assertEqual(solve_oregon_ira_credit_funding(pricer, cash, self.facts).funding.requested_draw, 1)
        exact = OregonIraExactCash(Fraction(1), Fraction('1.000000000000000001'), Fraction(0))
        quoted = solve_oregon_ira_credit_funding(
            pricer, cash, self.facts, exact_traditional_capacity=Fraction(1), exact_cash=exact,
        )
        self.assertTrue(quoted.funding.funded)
        self.assertEqual(quoted.exact_brokerage_draw, 1)
        self.assertEqual(quoted.exact_traditional_draw, Fraction('.01'))
        with self.assertRaisesRegex(ValueError, 'matching taxable-first'):
            solve_oregon_ira_credit_funding(
                pricer, cash, self.facts, exact_traditional_capacity=Fraction(1),
                exact_cash=replace(exact, required_spending=Fraction('1.01')),
            )

    def test_year_end_owner_age_and_expiration_preserve_prior_tax_when_ineligible(self) -> None:
        """Keep the credit attached to the actual owner's age and apply the statutory sunset."""
        cash = replace(self.cash, required_spending=5_000, traditional_available=2_000.03,
                       opening_traditional=2_000.03, mandatory=1_999.97)
        pricer = self.fixture.pricer(TaxInputs(20_000), cash, filing='MFJ')
        facts = replace(self.facts, traditional_owner=2, spouse_year_end_age=61, nonpension_household_income=20_000)
        self.assertEqual(solve_oregon_ira_credit_funding(pricer, cash, facts).funding,
                         solve_oregon_signed_funding(pricer, cash))
        spouse_eligible = replace(pricer, spouse_age=62)
        self.assertGreater(solve_oregon_ira_credit_funding(
            spouse_eligible, cash, replace(facts, spouse_year_end_age=62),
        ).retirement_credit.credit, 0)
        self.assertEqual(solve_oregon_ira_credit_funding(
            spouse_eligible, cash, facts,
        ).retirement_credit.credit, 0)
        forecast = OregonIndexedIncomeForecast(year=2032, observed_through_year=2026, cpi_u_average=Decimal(340))
        dated = self.fixture.pricer(TaxInputs(20_000), cash, forecast=forecast)
        facts = replace(self.facts, nonpension_household_income=20_000)
        self.assertEqual(solve_oregon_ira_credit_funding(dated, cash, facts).funding,
                         solve_oregon_signed_funding(dated, cash))

    def test_credit_does_not_pay_prior_tax_or_reduce_federal_liability(self) -> None:
        """The Oregon liability cap holds before paying an older tax balance."""
        cash = replace(self.cash, required_spending=3_000, opening_tax_payable=1_000,
                       traditional_available=2_000, opening_traditional=2_000, mandatory=2_000)
        pricer = self.fixture.pricer(TaxInputs(7_000, payroll_tax=300), cash)
        facts = replace(self.facts, nonpension_household_income=7_000)
        result = solve_oregon_ira_credit_funding(pricer, cash, facts)
        self.assertEqual(result.retirement_credit.credit,
                         pricer.price(traditional_draw=2_000, conversion=0, realized_gain=0).oregon.income_tax)
        self.assertEqual((result.funding.tax.tax_due, result.funding.margin, result.funding.requested_draw),
                         (300, -2_300, 0))

    def test_rate_bound_reserves_the_potential_credit_loss(self) -> None:
        """A federal schedule previously inside the signed bound can breach the IRA bound."""
        pricer = self.fixture.pricer(TaxInputs(0), self.cash)
        year = pricer.federal_tax
        brackets = replace(year._ordinary, rates=(*year._ordinary.rates[:-1], .625))
        pricer = replace(pricer, federal_tax=replace(year, _ordinary=brackets))
        self.assertTrue(solve_oregon_signed_funding(pricer, self.cash).funded)
        with self.assertRaisesRegex(ValueError, 'retirement-credit marginal rates'):
            solve_oregon_ira_credit_funding(pricer, self.cash, self.facts)

    def test_rejects_unpriced_coverage_and_unclassified_income(self) -> None:
        """Keep ACA, Social Security, non-par brokerage and unsupported owner facts outside the path."""
        base = self.fixture.pricer(TaxInputs(0), self.cash)
        covered = replace(self.cash, aca_actual=1_000, aca_benchmark=1_000, aca_fpl=15_000)
        for pricer, cash, facts, message in (
            (self.fixture.pricer(TaxInputs(0), covered), covered, self.facts, 'ACA'),
            (replace(base, income=TaxInputs(0, social_security=1)), self.cash, self.facts, 'Social Security'),
            (base, replace(self.cash, taxable_available=10, opening_brokerage_basis=9), self.facts, 'at cost'),
            (base, replace(self.cash, roth_available=10), self.facts, 'Roth'),
            (base, self.cash, replace(self.facts, nonpension_household_income=1), 'nonpension household income'),
            (base, self.cash, replace(self.facts, primary_year_end_age=60), 'year-end age'),
            (base, self.cash, replace(self.facts, traditional_owner=2), 'traditional account owner'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                solve_oregon_ira_credit_funding(pricer, cash, facts)
