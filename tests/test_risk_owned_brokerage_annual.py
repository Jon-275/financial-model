"""Tie each selected brokerage sale and cost basis to its shared annual owner."""

from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
from sys import float_info
from unittest import TestCase

from example_inputs import BASE_SCENARIO
from filing_profile import PROFILE_ROW
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.native_annual import NativeAnnualModel
from v170_price_path import price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.owned_brokerage import BrokerageAmounts, BrokerageOwnership, BrokerageSale
from risk_engine.paths import RiskInputs
from risk_engine.scenario import Allocation, Scenario, YearSnapshot
from risk_engine.tax import TaxInputs
from state_policy import TEXAS_POLICY
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


D = Decimal
OPENING = (BrokerageAmounts(D('10.005'), D('12.006')), BrokerageAmounts(D('9.995'), D('3.998')))
OWNERS = BrokerageOwnership(OPENING, first_owner=1, deposit_owner=2)
ZERO = ((0., 0., 0., 0.),) * 2


def scenario() -> Scenario:
    """Build two fictional years through the normal shared annual input type.

    The model computes each year from ``inputs`` and the one-time expenses. The saved rows
    say the same thing and are there only for a caller that compares with them.
    """
    with Workbook(fresh_risk_workbook()) as book:
        tax = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows() for cell in row
               if type(cell.value) in (int, float)}
    inputs = BASE_SCENARIO | {
        8: 62, 9: 60, 10: 62, 14: 0, **dict.fromkeys(range(17, 23), 0),
        25: 20, 26: 0, 27: 0, 30: 0, 31: 0, 32: 0, 33: 0, 34: 0, 35: 0,
        37: 12.34, 42: 0, 43: 0, 44: 0, 46: 0, 47: 0, 48: 1, 51: 16.004, 52: 0, 53: 64, 54: 999,
        63: 0, 64: 0, 65: 0, 66: 0, 68: 0, 101: 0, 130: 2026, 132: 0, PROFILE_ROW: 'Joint',
    }
    weights = ((1., 0., 0., 0., 0.),) * 4
    correlation = tuple(tuple(float(i == j) for j in range(5)) for i in range(5))
    allocation = Allocation(('US', 'World', 'Bonds', 'Cash', 'Property'), (0.,) * 5, (0.,) * 5,
                            (0.,) * 5, (0.,) * 5, correlation, weights, weights)
    health = dict.fromkeys('FGHIJKLMNOPWX', 0) | {'D': '', 'E': '', 'Z': 'MFJ'}
    years = tuple(YearSnapshot(5 + step, 2026 + step, {
        'A': step, 'B': 2026 + step, 'C': 62 + step, 'D': 60 + step, 'E': 'Retired', 'F': 'MFJ',
        'G': 1, 'H': 1, 'I': 0, 'J': 0, 'K': 0, 'L': 0, 'N': 0, 'O': 0, 'AG': 0,
        'AW': 12.34, 'AX': 0, 'BT': 0, 'BU': 0,
    }, {}, health, {}) for step in (1, 2))
    return Scenario(
        selected=2, inputs=inputs, tax=tax | {'B219': 1}, allocation=allocation, sequence={}, stress_returns=(),
        return_basis=1, opening_projection={'B': 2026, 'BC': 20, 'BD': 16.004, 'BE': 0, 'BG': 0,
                                           'BW': 0, 'BY': 0, 'AK': 0, 'AG': 0}, opening_cash={}, opening_health={},
        opening_roth=dict.fromkeys(('N', 'O', 'AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL'), 0),
        years=years, digest='fictional-inputs', workbook_sha256='fixture', state_policy=TEXAS_POLICY,
        state_filing=True, brokerage_ownership=OWNERS,
    )


class OwnedBrokerageAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Share the same protected fictional plan across the common caller checks."""
        cls.scenario = scenario()

    def test_owned_market_path_consumes_a_sized_iterable_once(self) -> None:
        """Keep every projected year when the return path can be read only once."""
        class SinglePassPath:
            """Provide the required length without replaying the return rows."""

            def __init__(self) -> None:
                """Use the same returns as the repeatable reference path."""
                self._rows = iter(ZERO)

            def __len__(self) -> int:
                """Report the number of supplied projection years."""
                return len(ZERO)

            def __iter__(self) -> Iterator[tuple[float, ...]]:
                """Return the same iterator on every call."""
                return self._rows

        model = NativeAnnualModel(self.scenario)
        self.assertEqual(model.run(SinglePassPath(), audit=True), model.run(ZERO, audit=True))

    def test_funds_the_earliest_fractional_exhaustion_before_the_next_cent(self) -> None:
        """Independently enumerate legal request amounts and check the legal request before it.

        Since P-5 the legal requests are whole dollars of the total draw and each exhaustion
        point exactly: here the first owner's 10.005 and the pool's 20.
        """
        model = NativeAnnualModel(self.scenario)
        request = FundingInputs(
            0, 10.005, 0, 0, 20, 0, 0, 0, 0, 0, .8002, 0, 1, False,
            opening_brokerage_basis=16.004, brokerage_ownership=OWNERS,
        )
        income = TaxInputs(0)
        year = model.periods[0].year_tax
        choices = sorted({D(dollars) for dollars in range(21)} | {D('10.005')})
        self.assertEqual(year.evaluate(income, 0, 0, -2.001).total_tax, 0)
        expected = next(amount for amount in choices if amount - D('10.005') >= 0)
        priced = solve_funding(year, income, request)
        self.assertEqual(D(str(priced.requested_draw)), expected)
        self.assertEqual(D(str(priced.lower_draw)), D('10'))
        self.assertEqual(tuple(sale.proceeds for sale in priced.brokerage_sales), (D('10.005'), D(0)))
        self.assertEqual(tuple(sale.basis_removed for sale in priced.brokerage_sales), (D('12.006'), D(0)))
        self.assertAlmostEqual(priced.realized_gain, -2.001, delta=1e-9)
        adjacent = solve_funding(year, income, replace(request, required_spending=10.006))
        self.assertEqual((adjacent.lower_draw, adjacent.requested_draw), (D('10.005'), D('11')))

    def test_common_base_and_market_keep_the_owner_basis_and_federal_loss(self) -> None:
        """Post the same selected sale once and carry its actual remaining balances.

        Costs of 12.34 a year with no tax: the first legal request is the whole dollar 13 (P-5),
        10.005 from the first owner and 2.995 from the second at a basis ratio of 0.4, and the
        0.66 left over is deposited with the second owner, value and basis.
        """
        model = NativeAnnualModel(self.scenario)
        base = model.run(ZERO, audit=True)
        self.assertEqual(price_path(model, (0., 0.)).run(ZERO, audit=True), base)
        adverse = price_path(model, (0., 0.)).run(((-.5, 0., 0., 0.), ZERO[1]), audit=True)
        first, second = base.years
        self.assertEqual(tuple(s.proceeds for s in first.brokerage.sales), (D('10.005'), D('2.995')))
        self.assertEqual(tuple(s.basis_removed for s in first.brokerage.sales), (D('12.006'), D('1.198')))
        self.assertEqual(first.brokerage.closing, (BrokerageAmounts(D(0), D(0)), BrokerageAmounts(D('7.66'), D('3.46'))))
        self.assertEqual(second.brokerage.opening, first.brokerage.closing)
        # Realized: a loss of 2.001 on the first owner's sale, a gain of 2.995 - 1.198 on the second's.
        self.assertAlmostEqual(first.audit['Projection']['AE'], -.204, delta=1e-9)
        self.assertAlmostEqual(first.audit['Projection']['BW'], .204, delta=1e-9)
        self.assertAlmostEqual(second.audit['Projection']['AK'], 3.996, delta=1e-9)
        self.assertEqual(second.audit['Projection']['BW'], 0)
        self.assertAlmostEqual(second.nominal_shortfall, 4.68, delta=1e-9)
        # Half of the 7 the second owner keeps is lost, and the 0.66 deposit follows the return.
        self.assertEqual(adverse.years[0].brokerage.closing[1].value, D('4.16'))
        self.assertEqual(adverse.years[1].brokerage.opening, adverse.years[0].brokerage.closing)
        self.assertAlmostEqual(adverse.years[1].nominal_shortfall, 8.18, delta=1e-9)
        self.assertEqual(model.run(ZERO, audit=True), base)

    def test_confirmed_deposit_owner_receives_residual_after_account_growth(self) -> None:
        """Post the surplus once, after returns on the retained account.

        Since P-5 the request is the whole dollar 11: 10.005 and 0.995 sold, 0.994 left over.
        """
        # Living costs of 10.006 a year; only the first year is read.
        model = NativeAnnualModel(replace(self.scenario, inputs=self.scenario.inputs | {37: 10.006}))
        outcome = model.run(((.5, 0., 0., 0.), ZERO[1]), audit=True).years[0]
        self.assertEqual(outcome.brokerage.closing[0], BrokerageAmounts(D(0), D(0)))
        # (9.995 - 0.995) grown by half, then the 0.994 deposit; basis 3.998 - 0.398 + 0.994.
        self.assertAlmostEqual(float(outcome.brokerage.closing[1].value), 14.494, delta=1e-7)
        self.assertAlmostEqual(float(outcome.brokerage.closing[1].basis), 4.594, delta=1e-7)
        self.assertAlmostEqual(outcome.audit['Projection']['CF'], .994, delta=1e-7)

    def test_cent_candidate_and_fractional_exhaustion_keep_separate_cash_identities(self) -> None:
        """A market return can put an exact balance on either side of a float-equal cent.

        Since P-5 no legal request lies between the whole dollar 10 and the account's exact end,
        so the year sells the whole account on either side: it pays at the -1e-9 rule, its
        excess is deposited back with the owner and a shortfall below it is kept as it is.
        """
        owned = BrokerageOwnership((BrokerageAmounts(D(10), D(10)), BrokerageAmounts(D(0), D(0))),
                                   first_owner=1, deposit_owner=1)
        # Nothing to pay in the first year and one expense of 10.30 in the second.
        model = NativeAnnualModel(replace(
            self.scenario, brokerage_ownership=owned, one_offs={2028: 10.3},
            inputs=self.scenario.inputs | {25: 10, 37: 0, 51: 10},
        ))
        for rate in (1.03 - 1, .029999999999999995):
            with self.subTest(rate=rate):
                expected_balance = D(10) * (1 + D(str(rate)))
                available = expected_balance
                expected_shortfall = max(D(0), D('10.30') - expected_balance)
                surplus = max(D(0), expected_balance - D('10.30'))
                path = price_path(model, (0., 0.)).run(((rate, 0., 0., 0.), ZERO[1]), audit=True)
                previous, current = path.years
                self.assertEqual(float(expected_balance), 10.30)
                self.assertEqual(previous.brokerage.closing[0].value, expected_balance)
                self.assertEqual(current.brokerage.sales[0].proceeds, available)
                self.assertEqual(current.brokerage.closing[0].value, expected_balance - available + surplus)
                self.assertEqual(D(str(current.nominal_shortfall)), expected_shortfall)

    def horizon(self, age: int, rate: float, expense: float, spouse_value: int = 0) -> NativeAnnualModel:
        """Use the existing annual route with one unchanged household through age 105.

        The only cost is one expense in the last year. ``rate`` is the brokerage return each
        caller puts in the return path it runs; the plan's own base returns are zero.
        """
        end = 105
        amounts = tuple(BrokerageAmounts(D(value), D(value)) for value in (10, spouse_value))
        opening = 10 + spouse_value
        return NativeAnnualModel(replace(
            self.scenario, brokerage_ownership=BrokerageOwnership(amounts, 1, 2), one_offs={2026 + end - age: expense},
            inputs=self.scenario.inputs | {8: age, 9: age, 10: age, 25: opening, 37: 0, 51: opening, 53: end},
        ))

    def test_exact_ordinary_returns_continue_to_the_approved_last_age(self) -> None:
        """Compound all 87 years and check exact owner values independently of Decimal precision."""
        rate = .029999999999999995
        model = self.horizon(18, rate, 0, spouse_value=1)
        tape = ((rate, 0., 0., 0.),) * 87
        with localcontext() as caller:
            caller.prec = 5
            base = model.run(tape)
            selected = price_path(model, (0.,) * 87).run(tape)
        factor = 1 + Fraction(str(rate))
        for step in (1, 41, 57, 87):
            self.assertEqual(base.years[step - 1], selected.years[step - 1])
            closing = selected.years[step - 1].brokerage.closing
            self.assertEqual(tuple(Fraction(account.value) for account in closing),
                             tuple(value * factor**step for value in (10, 1)))
            self.assertEqual(tuple(account.basis for account in closing), (D(10), D(1)))

    def test_generated_market_returns_have_the_same_exact_owner_roll_forward(self) -> None:
        """Replay an actual seeded 87-year asset tape against an independent rational ledger."""
        model = self.horizon(18, .03, 0, spouse_value=1)
        allocation = model.scenario.allocation
        generator = NativeReturnModel(RiskInputs(
            (.03, 0., 0., 0., 0.), (.12, 0., 0., 0., 0.), allocation.correlation,
            allocation.working, allocation.retirement,
        ))
        tape = generator.market_path(model.ages, model.retirement_age, 1234, 8,
                                     baseline_returns=((.03, 0., 0., 0.),) * len(model.ages))
        brokerage_rates = tuple(returns[0] for returns in tape.returns)
        self.assertLess(min(brokerage_rates), 0)
        self.assertGreater(max(brokerage_rates), 0)
        selected = price_path(model, tape.inflation).run(tape.returns)
        expected = Fraction(1)
        for year, rate in zip(selected.years, brokerage_rates, strict=True):
            expected *= 1 + Fraction(str(rate))
            balances = tuple(Fraction(account.value) for account in year.brokerage.closing)
            self.assertEqual(balances, (10 * expected, expected))

    def test_signed_small_returns_preserve_the_final_cent_and_fractional_liquidation(self) -> None:
        """A valid subnormal can leave a cent above or below an owner or pooled endpoint.

        Since P-5 the first owner's exact end is a legal request that pays at the -1e-9 rule even
        when it is short of the bill by far less than a cent, so the spouse's account is never
        sold for the remainder: the remainder is kept as the year's shortfall, exactly.
        """
        for magnitude in (1e-25, 5e-324):
            for rate, spouse_value in ((magnitude, 0), (-magnitude, 0), (-magnitude, 1)):
                with self.subTest(rate=rate, spouse_value=spouse_value):
                    model = self.horizon(62, rate, 10, spouse_value)
                    tape = ((rate, 0., 0., 0.),) * 42 + (ZERO[0],)
                    settled = price_path(model, (0.,) * 43).run(tape).years[-1]
                    balance = 10 * (1 + Fraction(str(rate)))**42
                    primary_sale = min(balance, 10)
                    remaining_bill = 10 - primary_sale
                    self.assertEqual(float(balance), 10)
                    self.assertTrue(Fraction(settled.brokerage.opening[0].value) == balance, 'Primary opening differs')
                    self.assertTrue(Fraction(settled.brokerage.sales[0].proceeds) == primary_sale, 'Primary sale differs')
                    self.assertTrue(Fraction(settled.brokerage.closing[0].value) == balance - primary_sale,
                                    'Primary closing differs')
                    self.assertTrue(Fraction(settled.brokerage.sales[1].proceeds) == 0, 'Spouse sale differs')
                    self.assertEqual(settled.nominal_shortfall, float(remaining_bill))
                    if rate < 0:
                        self.assertTrue(0 < remaining_bill < Fraction('1e-9'))

    def test_owned_cash_bound_checks_exact_capacity_before_certifying_zero_income_tax(self) -> None:
        """A reporting float equal to the deduction cannot conceal greater actual proceeds."""
        schedule = NativeAnnualModel(self.scenario).periods[0].year_tax
        deduction = schedule.federal_deduction
        actual = D(f'{int(deduction)}.00000000000000000000000001')
        self.assertEqual(float(actual), deduction)
        ownership = BrokerageOwnership((BrokerageAmounts(actual, D(0)), BrokerageAmounts(D(0), D(0))), 1, 1)
        cash = FundingInputs(0, 100, 0, 0, deduction, 0, 0, 0, 0, 0, 0, 0, 1, False,
                             opening_brokerage_basis=0, brokerage_ownership=ownership)
        with self.assertRaisesRegex(ValueError, 'tax-free funding range'):
            solve_funding(schedule, TaxInputs(0), cash)

    def test_unreportable_final_balance_withholds_the_owned_path(self) -> None:
        """A finite return can produce a closing amount outside the workbook range."""
        model = self.horizon(104, 0., 0)
        with self.assertRaisesRegex(ValueError, 'Nonfinite account or cash calculation for 2027'):
            model.run(((float_info.max, 0., 0., 0.),))

    def test_posting_refuses_a_sale_that_disagrees_with_the_selected_ownership(self) -> None:
        """A later deposit cannot hide excess proceeds, incorrect basis or a negative deposit."""
        zero = BrokerageSale(D(0), D(0))
        for altered in (BrokerageSale(D(12), D(0)), BrokerageSale(D(1), D(0))):
            with self.subTest(altered=altered), self.assertRaisesRegex(ValueError, 'selected brokerage sale'):
                OWNERS.post((altered, zero), 0, D(20))
        with self.assertRaisesRegex(ValueError, 'nonnegative brokerage deposit'):
            OWNERS.post(OWNERS.propose(D(1)), 0, D('-.01'))

    def test_pooled_requests_normalize_decimal_cash_to_released_float_semantics(self) -> None:
        """Keep the declared monetary input type valid for callers without owned accounts."""
        model = NativeAnnualModel(self.scenario)
        year = model.periods[0].year_tax
        request = FundingInputs(1., 10.005, 0., .2, 20, 0, 0, 0, 0, 0, .8002, 0, 1, False)
        comparable = replace(request, cash_income=D(1), required_spending=D('10.005'),
                             hsa_paid=D(0), opening_tax_payable=D('.2'))
        self.assertEqual(solve_funding(year, TaxInputs(0), comparable), solve_funding(year, TaxInputs(0), request))

    def test_exact_pool_and_exhaustion_survive_a_differently_scaled_owner_balance(self) -> None:
        """Neither ambient Decimal precision nor an owner deposit can conceal an overdraw.

        The year needs 7e-27 more than the whole dollar 11 and the pool holds 6e-27 more: since
        P-5 the whole dollar 11 pays at the -1e-9 rule and is the first legal request, so the year
        is Funded with its exact margin of -7e-27, never rounded away.
        """
        second = D('1.000000000000000000000000006')
        exact = D('11.000000000000000000000000006')
        owned = BrokerageOwnership((BrokerageAmounts(D(10), D(10)), BrokerageAmounts(second, second)),
                                   first_owner=1, deposit_owner=2)
        with localcontext() as caller:
            caller.prec = 6
            self.assertEqual(owned.pool, BrokerageAmounts(exact, exact))
            sale = owned.propose(exact)
            self.assertEqual(sale, (BrokerageSale(D(10), D(10)), BrokerageSale(second, second)))
            self.assertEqual(owned.post(sale, 0, D(20)).closing,
                             (BrokerageAmounts(D(0), D(0)), BrokerageAmounts(D(20), D(20))))
            year = NativeAnnualModel(self.scenario).periods[0].year_tax
            request = FundingInputs(
                0, D('11.000000000000000000000000007'), 0, 0, 11, 0, 0, 0, 0, 0, 1, 0, 1, False,
                opening_brokerage_basis=11, brokerage_ownership=owned,
            )
            priced = solve_funding(year, TaxInputs(0), request)
            self.assertEqual((priced.requested_draw, priced.margin, priced.status),
                             (D(11), D('-7E-27'), 'Funded'))
        forged = (sale[0], BrokerageSale(D('1.00000000000000000000000001'), second))
        with self.assertRaisesRegex(ValueError, 'owner.*opening'):
            owned.post(forged, 0, D(20))
        with self.assertRaisesRegex(ValueError, 'opening'):
            owned.propose(D('11.00000000000000000000000001'))

    def test_reverses_order_and_refuses_an_unconfirmed_pool_or_yield(self) -> None:
        """Change the proposed owner without inventing a different pooling rule (13 drawn since P-5)."""
        spouse_first = replace(OWNERS, first_owner=2)
        first = NativeAnnualModel(replace(self.scenario, brokerage_ownership=spouse_first)).run(ZERO).years[0]
        self.assertEqual(tuple(s.proceeds for s in first.brokerage.sales), (D('3.005'), D('9.995')))
        bad = replace(self.scenario, inputs=self.scenario.inputs | {25: 21})
        with self.assertRaisesRegex(ValueError, 'reconcile.*opening'):
            NativeAnnualModel(bad).run(ZERO)
        mix = self.scenario.allocation
        yields = replace(self.scenario, allocation=replace(mix, qualified_yields=(.025, 0., 0., 0., 0.)))
        with self.assertRaisesRegex(ValueError, 'yield'):
            NativeAnnualModel(yields).run(ZERO)
