"""Reconcile both Oregon funding credits against short exhaustive annual sweeps."""

from dataclasses import replace
from decimal import Decimal
from math import ceil, floor
from unittest import TestCase

from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer, quote_oregon_candidate
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs
import test_risk_oregon_signed_funding as signed_tests


def money(value: int | float | str) -> Decimal:
    """Use the entered decimal amount without binary64 conversion noise."""
    return Decimal(str(value))


def expected_premium(agi: Decimal, guideline: Decimal, actual: Decimal, benchmark: Decimal) -> Decimal:
    """Independently interpolate the 2027 IRS contribution rates."""
    ratio = agi / guideline
    if ratio < 1 or ratio > 4:
        return Decimal(0)
    for start, end, low, high in (
        ('1', '1.33', '.0215', '.0215'), ('1.33', '1.50', '.0323', '.0430'),
        ('1.50', '2', '.0430', '.0678'), ('2', '2.50', '.0678', '.0866'),
        ('2.50', '3', '.0866', '.1022'), ('3', '4.01', '.1022', '.1022'),
    ):
        if ratio < money(end):
            rate = money(low) + (ratio-money(start))*(money(high)-money(low))/(money(end)-money(start))
            return min(actual, max(Decimal(0), benchmark-agi*rate))
    raise AssertionError('Missing covered band')


class OregonCombinedCreditFundingTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the federal-only tables from the fictional workbook."""
        signed_tests.OregonSignedFundingTests.setUpClass()

    def setUp(self) -> None:
        """Start with the existing independent cash fixture."""
        self.fixture = signed_tests.OregonSignedFundingTests()
        self.fixture.setUp()

    def scenario(self, filing: str, year: int, ordinary: int | float, edge: Decimal) -> tuple[
        OregonCandidatePricer, FundingInputs, OregonIraFundingFacts, OregonMarketplaceCoverage, Decimal
    ]:
        """Create a tight draw range around one discontinuity or phaseout."""
        joint = filing == 'MFJ'
        initial_fpl = 21_640 if joint else 15_960
        fpl = money(initial_fpl) * (money('1.025') if year == 2028 else 1)
        workbook_fpl = initial_fpl * 1.025 if year == 2028 else initial_fpl
        cash = replace(self.fixture.cash, cash_income=5_000, taxable_available=.037,
                       opening_brokerage_basis=.037, opening_tax_payable=123.125,
                       traditional_available=float(edge+money('.07')),
                       opening_traditional=float(edge+money('.07')), mandatory=float(edge-money('.06')),
                       aca_actual=12_000, aca_benchmark=12_000, aca_fpl=workbook_fpl)
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026,
                                               cpi_u_average=Decimal(330)) if year == 2028 else None
        pricer = self.fixture.pricer(TaxInputs(ordinary), cash, filing=filing, forecast=forecast)
        if joint:
            pricer = replace(pricer, primary_age=61, spouse_age=62)
        facts = OregonIraFundingFacts(traditional_owner=2 if joint else 1, primary_year_end_age=61 if joint else 62,
                                     spouse_year_end_age=62 if joint else None, nonpension_household_income=ordinary)
        coverage = OregonMarketplaceCoverage(year=year, primary_full_year=True, spouse_full_year=False)
        return pricer, cash, facts, coverage, fpl

    def candidate(self, pricer: OregonCandidatePricer, cash: FundingInputs, fpl: Decimal,
                  request: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]:
        """Price one candidate from separate federal, premium, Oregon and cash calculations."""
        minimum = money(cash.mandatory)
        taxable = min(money(cash.taxable_available), max(Decimal(0), request-minimum))
        traditional = min(money(cash.traditional_available), max(minimum, request-taxable))
        agi = money(pricer.income.ordinary_income) + traditional
        premium = expected_premium(agi, fpl, money(cash.aca_actual), money(cash.aca_benchmark))
        federal = replace(pricer.federal_tax.evaluate(pricer.income, float(traditional), 0, 0),
                          agi=float(agi), aca_magi=float(agi))
        before = quote_oregon_candidate(pricer.year, pricer.filing_status, federal, allowable_aca_credit=float(premium),
                                       primary_age=pricer.primary_age, spouse_age=pricer.spouse_age,
                                       income_forecast=pricer.income_forecast)
        start, limit = (30_000, 15_000) if pricer.filing_status == 'MFJ' else (15_000, 7_500)
        retirement = min(money(before.oregon.income_tax),
                         money('.09') * min(traditional, max(Decimal(0), limit-max(Decimal(0), agi-start))))
        state_tax = money(before.oregon.income_tax)-retirement
        margin = (money(cash.cash_income) + taxable + traditional + premium - money(federal.total_tax) - state_tax
                  - money(cash.opening_tax_payable) - money(cash.required_spending))
        return taxable, traditional, premium, retirement, state_tax, margin

    def assert_sweep(self, pricer: OregonCandidatePricer, cash: FundingInputs, facts: OregonIraFundingFacts,
                     coverage: OregonMarketplaceCoverage, fpl: Decimal, expected: Decimal,
                     first_year_inflation: float = .025) -> None:
        """Observe the selected request, liabilities, credits and exact-account cash result."""
        mandatory = money(cash.mandatory)
        brokerage = money(cash.taxable_available)
        end = brokerage + money(cash.traditional_available)
        requests = {Decimal(0), mandatory, mandatory+brokerage, end}
        requests.update(Decimal(rank)/100 for rank in range(floor(mandatory*100)+1, ceil(end*100)))
        best_request = Decimal(0)
        best = self.candidate(pricer, cash, fpl, best_request)
        for request in sorted(requests):
            quote = self.candidate(pricer, cash, fpl, request)
            if quote[-1] > best[-1]:
                best_request, best = request, quote
            if quote[-1] >= 0:
                break
        self.assertEqual(best_request, expected)
        result = solve_oregon_ira_credit_funding(pricer, cash, facts, marketplace_coverage=coverage,
                                                 first_year_inflation=first_year_inflation if coverage.year == 2028 else None)
        funded = result.funding
        self.assertEqual(funded.requested_draw, float(best_request))
        self.assertEqual(funded.funded, best[-1] >= 0)
        self.assertEqual((funded.taxable_draw, funded.traditional_draw, funded.basis_removed),
                         (float(best[0]), float(best[1]), float(best[0])))
        self.assertEqual(funded.tax.federal.aca_magi, float(money(facts.nonpension_household_income) + best[1]))
        for actual, requirement in zip((funded.tax.premium_credit, result.retirement_credit.credit,
                                        funded.tax.oregon.income_tax, funded.margin), best[2:], strict=True):
            self.assertAlmostEqual(actual, float(requirement), places=8)
        self.assertAlmostEqual(funded.tax.tax_due, funded.tax.federal.total_tax + float(best[4]), places=8)

    def test_both_retirement_credit_phaseout_limits(self) -> None:
        """Find first funded cents on each side of both nominal income limits."""
        for filing, ordinary, edge in (('Single', 6000, 9000), ('Single', 5000, 17_500),
                                       ('MFJ', 8000, 22_000), ('MFJ', 12_000, 33_000)):
            pricer, cash, facts, coverage, fpl = self.scenario(filing, 2027, ordinary, money(edge))
            for step in ('-.02', '.06'):
                target = money(edge) + money(step)
                with self.subTest(filing=filing, edge=edge, request=target):
                    available = self.candidate(pricer, cash, fpl, target)[-1]
                    self.assert_sweep(pricer, replace(cash, required_spending=float(available-money('.001'))),
                                      facts, coverage, fpl, target)

    def test_upper_aca_cutoff_is_inclusive_under_decimal_forecast(self) -> None:
        """Find the last credited draw both when funded and when optimally short."""
        for filing, year, ordinary, cutoff in (('Single', 2027, 10_000, 63_840), ('MFJ', 2027, 12_000, 86_560),
                                               ('Single', 2028, 10_000, 65_436), ('MFJ', 2028, 12_000, 88_724)):
            # With $0.037 of brokerage, this cent request is $0.003 below
            # the edge. Use cent-aligned brokerage for the inclusive case.
            edge = money(cutoff-ordinary)
            pricer, cash, facts, coverage, fpl = self.scenario(filing, year, ordinary, edge)
            cash = replace(cash, taxable_available=.04, opening_brokerage_basis=.04)
            exact = edge+money('.04')
            at = self.candidate(pricer, cash, fpl, exact)
            after = self.candidate(pricer, cash, fpl, exact+money('.01'))
            self.assertGreater(at[2], 2500)
            self.assertEqual(after[2], 0)
            self.assertEqual((at[3], after[3]), (0, 0))
            self.assertNotEqual(at[4], after[4])
            for offset in ('-.001', '.001'):
                with self.subTest(filing=filing, year=year, offset=offset):
                    self.assert_sweep(pricer, replace(cash, required_spending=float(at[-1]+money(offset))),
                                      facts, coverage, fpl, exact)

    def test_aca_contribution_jump_with_active_retirement_credit(self) -> None:
        """Probe the 133% discontinuity when both credits can be valued."""
        for filing, ordinary, guideline in (('Single', 10_000, 15_960), ('MFJ', 12_000, 21_640)):
            edge = money(guideline)*money('1.33')-ordinary
            pricer, cash, facts, coverage, fpl = self.scenario(filing, 2027, ordinary, edge)
            cash = replace(cash, taxable_available=.04, opening_brokerage_basis=.04)
            before = edge+money('.03')
            at = self.candidate(pricer, cash, fpl, before + money('.01'))
            previous = self.candidate(pricer, cash, fpl, before)
            self.assertGreater(previous[2] - at[2], 200)
            self.assertGreater(min(previous[3], at[3]), 0)
            self.assert_sweep(pricer, replace(cash, required_spending=float(previous[-1]+money('.001'))),
                              facts, coverage, fpl, before)

    def test_fractional_account_endpoint_can_hit_a_fractional_cutoff(self) -> None:
        """Preserve the exact liquidation endpoint as well as the whole-cent lattice."""
        fpl = money('21906.172')
        ordinary = 21_846.13
        edge = 4*fpl - money(ordinary)
        self.assertGreater(ordinary + float(edge), float(4*fpl))
        pricer, cash, facts, coverage, _ = self.scenario('MFJ', 2028, ordinary, edge)
        cash = replace(cash, aca_fpl=float(fpl), opening_traditional=float(edge), traditional_available=float(edge))
        pricer = replace(pricer, aca_fpl=float(fpl))
        exact = edge + money(cash.taxable_available)
        at = self.candidate(pricer, cash, fpl, exact)
        self.assertGreater(at[2], 3000)
        self.assert_sweep(pricer, replace(cash, required_spending=float(at[-1]-money('.001'))),
                          facts, coverage, fpl, exact, first_year_inflation=.0123)

    def test_rejects_unverified_dated_coverage_and_amounts(self) -> None:
        """Unsupported policy dates, enrollment and bounds cannot produce a draw."""
        pricer, cash, facts, coverage, _ = self.scenario('Single', 2028, 10_000, money(20_000))
        federal = pricer.federal_tax
        rates = (*federal._ordinary.rates[:-1], .625)
        too_steep = replace(federal, _ordinary=replace(federal._ordinary, rates=rates))
        for invalid, bad_cash, enrollment, inflation, error in (
            (pricer, cash, coverage, None, 'prior-year inflation'),
            (pricer, cash, replace(coverage, year=2027), None, 'year'),
            (pricer, cash, replace(coverage, spouse_full_year=True), .025, 'household members'),
            (pricer, replace(cash, aca_actual=1), coverage, .025, 'matching ACA'),
            (replace(pricer, aca_fpl=15_960), replace(cash, aca_fpl=15_960), coverage, .025, 'poverty guideline'),
            (pricer, replace(cash, basis_ratio=.9), coverage, .025, 'at cost'),
            (replace(pricer, federal_tax=too_steep), cash, coverage, .025, 'retirement-credit marginal rates'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                solve_oregon_ira_credit_funding(invalid, bad_cash, facts, marketplace_coverage=enrollment,
                                               first_year_inflation=inflation)

    def test_aca_inputs_require_confirmed_enrollment(self) -> None:
        """A matching or partial ACA quote cannot use the unchecked non-Marketplace search."""
        pricer, cash, facts, _, _ = self.scenario('Single', 2027, 10_000, money(20_000))
        zeros = {'aca_actual': 0, 'aca_benchmark': 0, 'aca_fpl': 0}
        self.assertEqual(solve_oregon_ira_credit_funding(
            replace(pricer, **zeros), replace(cash, **zeros), facts,
        ).funding.tax.premium_credit, 0)
        with self.assertRaisesRegex(ValueError, 'ACA coverage without confirmed enrollment'):
            solve_oregon_ira_credit_funding(pricer, cash, facts)
        with self.assertRaisesRegex(ValueError, 'ACA coverage without confirmed enrollment'):
            solve_oregon_ira_credit_funding(pricer, replace(cash, **zeros), facts)
        for field in zeros:
            nonzero = zeros | {field: 1}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'confirmed enrollment'):
                solve_oregon_ira_credit_funding(replace(pricer, **zeros), replace(cash, **nonzero), facts)
