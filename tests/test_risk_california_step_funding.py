"""Reconcile dated California funding with exhaustive fictional cash tickets."""

from dataclasses import replace
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from risk_engine.california_exemption import CaliforniaExemptionPolicy
from funding_s3 import _FundingSearch, select_funding_cent, solve_funding
from risk_engine import workbook_cent_requests
from risk_engine.funding import FundingInputs
from risk_engine.funding_domain import CashQuote
from risk_engine.state_quote import NoStateIncomeTax
from risk_engine.tax import TaxInputs, TaxResult, TaxTables, YearTax
from state_policy import FLORIDA_POLICY
from test_risk_tax_funding import joint_2027
from fresh_risk_fixture import fresh_risk_workbook


class CaliforniaStepFundingTests(unittest.TestCase):
    """Cover whole-cent selection across tax, account and conversion changes."""

    def setUp(self) -> None:
        """Use fictional federal amounts and the dated California credit."""
        joint = joint_2027()
        self.year = replace(
            joint, tax_year=2026,
            state=replace(joint.state, exemption=CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)),
        )
        self.income = TaxInputs(521551)
        self.cash = FundingInputs(
            cash_income=521551, required_spending=374172.59, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=11, roth_available=0, mandatory=0,
            headroom=100, opening_traditional=100, basis_ratio=0, requested_conversion=25,
            order=1, conversion_allowed=False,
        )

    def compare_exhaustive(self, income: TaxInputs, cash: FundingInputs, *, exact: bool = False) -> None:
        """Price each cent, select by cash margin and compare the full result."""
        search = _FundingSearch(self.year, income, cash)
        draws = [cent / 100 for cent in range(round(search.capacity * 100) + 1)
                 if cent / 100 <= search.capacity]
        if draws[-1] < search.capacity:
            draws.append(search.capacity)
        convert = search.conversion

        def tickets(mode: bool) -> list[tuple[float, float]]:
            """Use each candidate tax quote without the production search."""
            return [(draw, search._quote(draw, mode)[0]) for draw in draws]

        results = tickets(convert)
        if convert and not exact and all(margin < 0 for _, margin in results):
            convert = False
            results = tickets(convert)
        first_funded = next(((draw, margin) for draw, margin in results if margin >= 0), None)
        expected = first_funded or max(results, key=lambda ticket: (ticket[1], -ticket[0]))
        actual = solve_funding(self.year, income, cash, exact=exact)
        self.assertEqual(actual.status, 'Funded' if first_funded else 'Unfunded')
        self.assertEqual((actual.requested_draw, actual.margin), expected)
        self.assertEqual((actual.taxable_draw, actual.traditional_draw, actual.roth_draw, actual.conversion),
                         search._draws(expected[0], convert))

    def test_earliest_funded_cent_is_before_the_credit_drop(self) -> None:
        """The full-account result is negative after an earlier feasible interval."""
        for order in (1, 2):
            with self.subTest(order=order):
                cash = replace(self.cash, order=order)
                self.compare_exhaustive(self.income, cash)
                self.assertEqual(solve_funding(self.year, self.income, cash).requested_draw, 10.01)
                search = _FundingSearch(self.year, self.income, cash)
                self.assertLess(search._quote(10, False)[0], 0)
                self.assertGreater(search._quote(10.49, False)[0], 0)
                self.assertLess(search._quote(10.50, False)[0], 0)
                self.assertLess(search._quote(11, False)[0], 0)

    def test_shortfall_preserves_the_best_margin_before_a_drop(self) -> None:
        """If no cent funds the year, keep the near-side cash maximum."""
        cash = replace(self.cash, required_spending=374173)
        self.compare_exhaustive(self.income, cash)
        self.assertEqual(solve_funding(self.year, self.income, cash).requested_draw, 10.49)

    def test_eligible_conversion_and_explicit_no_fallback_policy(self) -> None:
        """Try the requested conversion first and retry only when allowed."""
        for order in (1, 2):
            with self.subTest(order=order):
                cash = replace(self.cash, order=order, conversion_allowed=True)
                for keep in (False, True):
                    self.compare_exhaustive(self.income, cash, exact=keep)
                retried = solve_funding(self.year, self.income, cash)
                prescribed = solve_funding(self.year, self.income, cash, exact=True)
                self.assertEqual((retried.status, retried.conversion), ('Funded', 0))
                self.assertEqual((prescribed.status, prescribed.conversion), ('Unfunded', 25))
                # The same cutoff is reachable within the prescribed conversion.
                lower_income = TaxInputs(521526)
                lower_cash = replace(cash, cash_income=521526, required_spending=374147.59)
                self.compare_exhaustive(lower_income, lower_cash, exact=True)
                retained = solve_funding(self.year, lower_income, lower_cash, exact=True)
                self.assertEqual((retained.status, retained.requested_draw, retained.conversion),
                                 ('Funded', 10.01, 25))

    def test_gain_and_loss_sales_transition_through_both_account_orders(self) -> None:
        """A higher-cost portfolio can cross the cliff in the reverse direction."""
        for order in (1, 2):
            for basis in (0, .75, 1.75):
                with self.subTest(order=order, basis=basis):
                    cash = replace(self.cash, taxable_available=10, roth_available=2, mandatory=2,
                                   headroom=5, order=order, basis_ratio=basis)
                    self.compare_exhaustive(TaxInputs(521560, opening_ca_loss=2), cash)

    def test_marketplace_and_california_cutoffs_share_one_candidate(self) -> None:
        """The 400% eligibility change is searched alongside the state credit."""
        cash = replace(self.cash, aca_fpl=130390.375, aca_actual=65000, aca_benchmark=100000,
                       required_spending=420869.15)
        for case, expected in ((cash, 10.2), (replace(cash, aca_fpl=521561.5, required_spending=410000), 10.5)):
            with self.subTest(poverty=case.aca_fpl):
                self.compare_exhaustive(self.income, case)
                self.assertEqual(solve_funding(self.year, self.income, case).requested_draw, expected)
        search = _FundingSearch(self.year, self.income, cash)
        self.assertGreater(search._score(10.50, False).premium_credit, 0)
        self.assertEqual(search._score(10.51, False).premium_credit, 0)

    def test_fractional_full_balance_can_fund_without_overdrawing(self) -> None:
        """Keep the existing exact capacity when no available cent funds the year."""
        cash = replace(self.cash, traditional_available=.006,
                       required_spending=374166.721)
        result = solve_funding(self.year, self.income, cash)
        self.assertEqual((result.status, result.requested_draw, result.traditional_draw),
                         ('Funded', .006, .006))

    def test_funding_requirements_can_admit_a_quote_without_california_rules(self) -> None:
        """Choose the first funded cent for a neutral quote with an exact domain."""
        neutral = replace(self.year, state=NoStateIncomeTax(FLORIDA_POLICY))
        cash = replace(self.cash, cash_income=0, required_spending=3.141)
        self.assertLess(solve_funding(neutral, TaxInputs(0), cash).requested_draw, 3.15)
        with patch.object(workbook_cent_requests, 'funding_requirements', return_value=()):
            result = solve_funding(neutral, TaxInputs(0), cash)
        self.assertEqual((result.requested_draw, result.lower_draw, result.status), (3.15, 3.14, 'Funded'))

    def test_certified_selection_rejects_a_different_final_tax_quote(self) -> None:
        """A mismatch between the certified and posted quote withholds the result."""
        evaluate = type(self.year).evaluate

        def altered_tax(
            year: YearTax, income: TaxInputs, traditional: float, conversion: float, realized: float,
            **kept: float,
        ) -> TaxResult:
            """Change only the detailed quote after the compact probes; ``kept`` is the brokerage income kept."""
            return replace(evaluate(year, income, traditional, conversion, realized, **kept),
                           total_tax=1_000_000)

        with patch.object(type(self.year), 'evaluate', altered_tax):
            with self.assertRaisesRegex(ValueError, 'settlement does not match'):
                solve_funding(self.year, self.income, self.cash)

    def test_unfunded_regular_search_ranks_only_the_zero_conversion_pass(self) -> None:
        """Keep the original fallback and fixed comparison when both leave a shortfall."""
        cash = replace(self.cash, conversion_allowed=True, required_spending=375000)
        for mode in (False, True):
            with self.subTest(fixed=mode):
                self.compare_exhaustive(self.income, cash, exact=mode)
                result = solve_funding(self.year, self.income, cash, exact=mode)
                self.assertEqual((result.status, result.conversion), ('Unfunded', 25 if mode else 0))

    def test_inverse_recovers_marketplace_magi_across_social_security_bands(self) -> None:
        """Both sides of each taxable benefit band recover the same gross-income axis."""
        for provisional in (29000, 32000, 35000, 36000, 38000, 44000, 47500, 50000, 55000):
            with self.subTest(provisional=provisional):
                income = TaxInputs(provisional - 2500, tax_exempt_interest=500, social_security=4000)
                priced = self.year.evaluate(income, 0, 0, 0)
                recovered = self.year.marketplace_magi_at_agi(priced.agi, income)
                self.assertAlmostEqual(recovered, priced.aca_magi, places=9)

    def test_refuses_a_conflicting_year_or_nonmonotone_marketplace_rates(self) -> None:
        """An invalid snapshot cannot produce a funded or unfunded quote."""
        with self.assertRaisesRegex(ValueError, 'match'):
            replace(self.year, tax_year=2027)
        with self.assertRaisesRegex(ValueError, 'match'):
            replace(self.year, filing_status='Single')
        bands = (*self.year._aca_bands[:-1], (3, 4, .24, .10))
        invalid = replace(self.year, _aca_bands=bands)
        with self.assertRaisesRegex(ValueError, 'ordered Marketplace bands'):
            solve_funding(invalid, self.income,
                          replace(self.cash, aca_actual=10000, aca_benchmark=10000, aca_fpl=20000))

    def test_year_tables_require_explicit_opt_in_and_pin_the_california_schedule(self) -> None:
        """The released assumptions still use their existing estimate by default."""
        path = fresh_risk_workbook()
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'] for cell in row if cell.value is not None}
        finally:
            book.close()
        table = TaxTables.from_cells(cells)
        baseline = table.for_year(2026, .04, 1.05, 'MFJ', 60, 60)
        policy = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)
        active = table.for_year(2026, .04, 1.05, 'MFJ', 60, 60, california_exemption=policy)
        self.assertIsNone(baseline.california_exemption)
        self.assertEqual(baseline.state.deduction, 12390)
        self.assertEqual(active.state.deduction, 11800)
        self.assertEqual(active.evaluate(TaxInputs(521562), 0, 0, 0).california_exemption_credit, 304)


class CentSearchBoundsTests(unittest.TestCase):
    """Exercise nonmonotone margins and practical search cost."""

    def test_cash_advantage_can_peak_inside_a_smooth_interval(self) -> None:
        """Both endpoints can fail even with a nondecreasing tax quote."""
        result = select_funding_cent(
            lambda draw: CashQuote(draw - 300, draw ** 2 / 2000, 0, draw, draw), 2000, (), (),
        )
        self.assertEqual(result, (367.55, 367.54, True))

    def test_large_available_balance_does_not_scan_every_cent(self) -> None:
        """A million-dollar account does not require pricing a hundred million draws."""
        calls = 0

        def quote(draw: float) -> CashQuote:
            """Use a constant tax slope with a funded draw well into the account."""
            nonlocal calls
            calls += 1
            return CashQuote(draw - 300000, draw * .4, 0, draw, draw)

        self.assertEqual(select_funding_cent(quote, 1000000, (), ()), (500000, 499999.99, True))
        self.assertLess(calls, 200)
