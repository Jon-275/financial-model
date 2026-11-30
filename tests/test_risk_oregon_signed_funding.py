"""Witness signed draw selection with explicit account flows and direct tax quotes."""

from collections.abc import Callable, Iterable
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from sys import float_info
import unittest

from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_signed_funding import solve_oregon_signed_funding
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class OregonSignedFundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read federal rules from the tracked fictional workbook."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def setUp(self) -> None:
        """Start with cash facts and all account flows disabled."""
        self.cash = FundingInputs(
            cash_income=0, required_spending=0, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )

    def pricer(
        self, income: TaxInputs, cash: FundingInputs, *, filing: str = 'Single',
        forecast: OregonIndexedIncomeForecast | None = None,
    ) -> OregonCandidatePricer:
        """Bind annual federal and Oregon schedules and coverage for this test."""
        year = forecast.year if forecast else 2027
        spouse = 61 if filing == 'MFJ' else None
        year_tax = self.tables.for_year(year, 0, 1.02 ** (year - 2027), filing, 62, spouse or 0)
        return OregonCandidatePricer(
            year=year, filing_status=filing, federal_tax=year_tax, income=income,
            primary_age=62, spouse_age=spouse, income_forecast=forecast,
            aca_actual=cash.aca_actual, aca_benchmark=cash.aca_benchmark, aca_fpl=cash.aca_fpl,
        )

    def assert_sweep(
        self, pricer: OregonCandidatePricer, cash: FundingInputs, requests: Iterable[Fraction],
        flows: Callable[[Fraction], tuple[Fraction, Fraction, Fraction, Fraction]], *, aca: bool = False,
    ) -> None:
        """Compare selection with every supplied draw priced through the independent rules."""
        fixed = sum(Fraction(str(value)) for value in
                    (cash.cash_income, cash.hsa_paid, -cash.required_spending, -cash.opening_tax_payable))
        best: tuple[Fraction, Fraction] | None = None
        for request in requests:
            brokerage, traditional, roth, gain = flows(request)
            tax = pricer.price(traditional_draw=float(traditional), conversion=0, realized_gain=float(gain))
            margin = fixed + brokerage + traditional + roth + Fraction(str(tax.premium_credit)) - Fraction(str(tax.tax_due))
            if best is None or margin > best[1]:
                best = request, margin
            if margin >= 0:
                break
        assert best is not None
        actual = solve_oregon_signed_funding(pricer, cash, aca_eligible=aca)
        self.assertEqual(actual.requested_draw, float(best[0]))
        self.assertEqual(actual.funded, best[1] >= 0)
        self.assertAlmostEqual(actual.margin, float(best[1]), places=8)

    def test_falling_through_aca_floor_preserves_best_shortfall_before_the_jump(self) -> None:
        """A $1,000 sale with twice its basis loses the credit below the $140 draw's MAGI."""
        cash = replace(self.cash, required_spending=12_000, taxable_available=1_000, basis_ratio=2,
                       aca_actual=10_000, aca_benchmark=11_000, aca_fpl=17_433)
        pricer = self.pricer(TaxInputs(17_573), cash)
        edge = pricer.price(traditional_draw=0, conversion=0, realized_gain=-140)
        below = pricer.price(traditional_draw=0, conversion=0, realized_gain=-140.01)
        self.assertEqual(edge.federal.aca_magi, 17_433)
        self.assertGreater(edge.premium_credit, 9_000)
        self.assertEqual(below.premium_credit, 0)
        self.assert_sweep(pricer, cash, (Fraction(i, 100) for i in range(100_001)),
                          lambda draw: (draw, Fraction(0), Fraction(0), -draw), aca=True)
        result = solve_oregon_signed_funding(pricer, cash, aca_eligible=True)
        self.assertFalse(result.funded)
        self.assertEqual(result.taxable_draw, 140)
        self.assertEqual(result.basis_removed, 280)

    def test_gain_and_traditional_phases_cross_aca_ceiling_in_opposite_directions(self) -> None:
        """Capture both crossings through an inclusive ACA boundary in one ordered draw."""
        cash = replace(self.cash, required_spending=2_000, taxable_available=1.10, basis_ratio=2,
                       traditional_available=1.50, opening_traditional=1.50, headroom=.55, order=2,
                       aca_actual=12_000, aca_benchmark=22_000, aca_fpl=21_640)
        pricer = self.pricer(TaxInputs(86_560.25), cash, filing='MFJ')
        before = pricer.price(traditional_draw=.55, conversion=0, realized_gain=-.79)
        at = pricer.price(traditional_draw=.55, conversion=0, realized_gain=-.80)
        self.assertEqual(before.premium_credit, 0)
        self.assertGreater(at.premium_credit, 0)
        self.assertEqual(at.federal.aca_magi, 86_560)

        def flows(draw: Fraction) -> tuple[Fraction, Fraction, Fraction, Fraction]:
            """Describe the traditional, brokerage, then traditional ranges for this fixture."""
            brokerage = max(Fraction(0), min(Fraction('1.10'), draw - Fraction('.55')))
            return brokerage, draw - brokerage, Fraction(0), -brokerage

        for spending in (2_000, 20_000):
            with self.subTest(spending=spending):
                self.assert_sweep(pricer, replace(cash, required_spending=spending),
                                  (Fraction(i, 100) for i in range(261)), flows, aca=True)

    def test_indexed_chart_jump_in_both_directions(self) -> None:
        """A rounded 2028 chart base creates discontinuous tax on either side of its edge."""
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026, cpi_u_average=Decimal(330))
        upper, _, _, _ = forecast.single_chart[0]
        agi = forecast.single_deduction + upper
        for direction in (-1, 1):
            cash = replace(self.cash, taxable_available=.15, basis_ratio=1 - direction)
            pricer = self.pricer(TaxInputs(agi - direction * .10), cash, forecast=forecast)

            def flows(draw: Fraction) -> tuple[Fraction, Fraction, Fraction, Fraction]:
                """Sell brokerage alone at the fixture's gain or loss ratio."""
                return draw, Fraction(0), Fraction(0), draw * direction

            for spending in (0, 2_000):
                with self.subTest(direction=direction, spending=spending):
                    self.assert_sweep(pricer, replace(cash, required_spending=spending),
                                      (Fraction(i, 100) for i in range(16)), flows)

    def test_fractional_liquidation_preserves_all_draws_and_carry(self) -> None:
        """Keep the exact exhaustion endpoints and the selected federal loss ledger."""
        cash = replace(self.cash, cash_income=43.32, required_spending=2_000, hsa_paid=55.01,
                       opening_tax_payable=125.71, taxable_available=1000.007, basis_ratio=2,
                       traditional_available=.002, opening_traditional=.002, mandatory=.002, roth_available=.004)
        pricer = self.pricer(TaxInputs(80_000, opening_federal_loss=5_000), cash)
        result = solve_oregon_signed_funding(pricer, cash, opening_brokerage_basis=2_000.019)
        self.assertEqual(result.requested_draw, 1_000.013)
        self.assertEqual((result.taxable_draw, result.traditional_draw, result.roth_draw), (1_000.007, .002, .004))
        self.assertEqual((result.realized_gain, result.basis_removed), (-1_000.012, 2_000.019))
        self.assertAlmostEqual(result.tax.federal.federal_loss, 3_000.012, places=9)
        expected = 43.32 + 55.01 + 1_000.013 - 125.71 - 2_000 - result.tax.tax_due
        self.assertAlmostEqual(result.margin, expected, places=9)
        self.assertFalse(result.funded)

    def test_gain_consumes_loss_before_creating_income(self) -> None:
        """Offset the opening capital loss and tax only the remaining gain."""
        cash = replace(self.cash, taxable_available=10.25, basis_ratio=.2, required_spending=100)
        pricer = self.pricer(TaxInputs(90_000, opening_federal_loss=8), cash)
        result = solve_oregon_signed_funding(pricer, cash)
        self.assertEqual(result.realized_gain, 8.2)
        self.assertEqual(result.basis_removed, 2.05)
        self.assertAlmostEqual(result.tax.federal.federal_capital_income, .2, places=10)
        self.assertEqual(result.tax.federal.federal_loss, 0)

    def test_mandatory_plateau_returns_the_earliest_request(self) -> None:
        """Keep the earliest request even when several candidates settle the same cash."""
        cash = replace(self.cash, required_spending=11, traditional_available=10.001,
                       opening_traditional=10.001, mandatory=10.001)
        result = solve_oregon_signed_funding(self.pricer(TaxInputs(0), cash), cash)
        self.assertEqual((result.requested_draw, result.traditional_draw), (0, 10.001))
        self.assertAlmostEqual(result.margin, -.999)
        self.assertFalse(result.funded)

    def test_near_par_basis_search_uses_actual_gain_for_a_large_sale(self) -> None:
        """Complete a near-par brokerage phase away from the chart edges."""
        cash = replace(self.cash, taxable_available=10_000, basis_ratio=1.000_001, required_spending=110_000)
        pricer = self.pricer(TaxInputs(40_000), cash)
        result = solve_oregon_signed_funding(pricer, cash)
        self.assertEqual(result.taxable_draw, 10_000)
        self.assertEqual(result.realized_gain, -.01)
        self.assertFalse(result.funded)

    def test_near_par_chart_crossing_prices_its_small_uncertain_region(self) -> None:
        """A full-size sale can cross a chart edge in a narrow range near its end."""
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026, cpi_u_average=Decimal(330))
        agi = forecast.single_deduction + forecast.single_chart[0][0] + .05
        cash = replace(self.cash, taxable_available=500.15, basis_ratio=1.0001, required_spending=2_000)
        pricer = self.pricer(TaxInputs(agi), cash, forecast=forecast)
        self.assert_sweep(pricer, cash, (Fraction(i, 100) for i in range(50_016)),
                          lambda draw: (draw, Fraction(0), Fraction(0), -draw / 10_000))

    def test_opening_cash_does_not_search_unneeded_near_par_chart(self) -> None:
        """Keep funded opening cash when an unused phase would exhaust the chart guard."""
        forecast = OregonIndexedIncomeForecast(year=2028, observed_through_year=2026, cpi_u_average=Decimal(330))
        agi = forecast.single_deduction + forecast.single_chart[0][0]
        cash = replace(self.cash, taxable_available=1_000, basis_ratio=1.000_000_000_000_001, cash_income=1_000)
        pricer = self.pricer(TaxInputs(agi), cash, forecast=forecast)
        result = solve_oregon_signed_funding(pricer, cash)
        self.assertTrue(result.funded)
        self.assertEqual(result.requested_draw, 0)
        with self.assertRaisesRegex(ValueError, 'chart crossing'):
            solve_oregon_signed_funding(pricer, replace(cash, required_spending=3_000))

    def test_fractional_account_boundary_can_fund_before_the_first_cent(self) -> None:
        """Include the exact brokerage-to-Roth transition in draw selection."""
        cash = replace(self.cash, taxable_available=.007, roth_available=.004, required_spending=.006)
        result = solve_oregon_signed_funding(self.pricer(TaxInputs(0), cash), cash)
        self.assertEqual((result.requested_draw, result.taxable_draw, result.roth_draw), (.007, .007, 0))
        self.assertAlmostEqual(result.margin, .001)
        self.assertTrue(result.funded)

    def test_large_nominal_spending_and_prior_tax_do_not_change_the_best_draw(self) -> None:
        """Preserve the best shortfall after a large fixed expense or tax carry."""
        cash = replace(self.cash, taxable_available=1.15, basis_ratio=2,
                       aca_actual=10_000, aca_benchmark=11_000, aca_fpl=17_433)
        pricer = self.pricer(TaxInputs(17_434), cash)
        edge = pricer.price(traditional_draw=0, conversion=0, realized_gain=-1)
        for spending, opening_tax in ((20_000_000.37, 53.50), (53.50, 20_000_000.37), (20_000_000.37, 20_000_000.21)):
            with self.subTest(spending=spending, opening_tax=opening_tax):
                annual = replace(cash, required_spending=spending, opening_tax_payable=opening_tax)
                self.assert_sweep(pricer, annual, (Fraction(i, 100) for i in range(116)),
                                  lambda draw: (draw, Fraction(0), Fraction(0), -draw), aca=True)
                result = solve_oregon_signed_funding(pricer, annual, aca_eligible=True)
                expected = Fraction(1) + Fraction(str(edge.premium_credit)) - Fraction(str(edge.tax_due))
                expected -= Fraction(str(spending)) + Fraction(str(opening_tax))
                self.assertEqual((result.requested_draw, result.margin), (1, float(expected)))
                self.assertFalse(result.funded)

    def test_nominal_obligations_must_be_finite_nonnegative_and_reportable(self) -> None:
        """Admit a large finite obligation and reject invalid or overflowing totals."""
        pricer = self.pricer(TaxInputs(0), self.cash)
        result = solve_oregon_signed_funding(pricer, replace(self.cash, required_spending=float_info.max))
        self.assertEqual(result.margin, -float_info.max)
        for spending, opening_tax, message in (
            (float('inf'), 0, 'required spending must be a finite number'),
            (0, float('nan'), 'opening unpaid tax must be a finite number'),
            (-1, 0, 'required spending must be nonnegative'),
            (0, -1, 'opening unpaid tax must be nonnegative'),
            (float_info.max, float_info.max, 'combined nominal obligations'),
        ):
            with self.subTest(spending=spending, tax=opening_tax), self.assertRaisesRegex(ValueError, message):
                solve_oregon_signed_funding(pricer, replace(self.cash, required_spending=spending,
                                                           opening_tax_payable=opening_tax))

    def test_reject_unsupported_preview_facts(self) -> None:
        """Fail before pricing incompatible annual inputs or rules."""
        pricer = self.pricer(TaxInputs(30_000), self.cash)
        for priced, cash, label in (
            (replace(pricer, income=TaxInputs(30_000, social_security=1)), self.cash, 'Social Security'),
            (replace(pricer, income=TaxInputs(30_000, qualified_dividends=1)), self.cash, 'investment'),
            (replace(pricer, oregon_income_additions=1), self.cash, 'adjustments'),
            (pricer, replace(self.cash, requested_conversion=1), 'conversion'),
            (pricer, replace(self.cash, aca_actual=1), 'ACA'),
            (pricer, replace(self.cash, taxable_available=1, basis_ratio=-1), 'basis'),
            (replace(pricer, federal_tax=replace(pricer.federal_tax, _niit_rate=1)), self.cash, 'marginal'),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                solve_oregon_signed_funding(priced, cash)


if __name__ == '__main__':
    unittest.main()
