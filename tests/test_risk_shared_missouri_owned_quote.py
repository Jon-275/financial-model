"""Verify a dated Missouri bill in the common owned-account cash search."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from filing_profile import PROFILE_ROW
from payroll_policy import PayrollEarnerRequest, quote_payroll_return
from published_tax import FEDERAL_ORDINARY_RATES_2027
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.missouri_editable_tax import MISSOURI_OWNER_PREVIEW, MissouriAtParFacts
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.native_annual import NativeAnnualModel
from v170_price_path import price_path
from risk_engine.owned_brokerage import BrokerageAmounts, BrokerageOwnership
from risk_engine.scenario import Scenario
from risk_engine.tax import TaxInputs
from state_policy import TEXAS_POLICY
from test_risk_owned_brokerage_annual import scenario


D = Decimal
OWNER_VALUE = D('6004.005')
BROKERAGE = BrokerageOwnership((BrokerageAmounts(OWNER_VALUE, OWNER_VALUE),
                                BrokerageAmounts(D('6000.005'), D('6000.005'))), 1, 2)
INCOME = tuple(MissouriIncomeByOwner(
    age=age, federal_ordinary_before_social_security=ordinary, federal_qualified_dividends=0,
    federal_net_capital_gain=0, gross_social_security=0,
) for age, ordinary in ((63, 45_000), (61, 15_000)))
FACTS = MissouriAtParFacts(year=2027, owners=INCOME, full_year_residents=True, standard_deduction=True)
ZERO = ((0., 0., 0., 0.),)


class SharedMissouriOwnedQuoteTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use dated published federal cells and only the agreed Missouri forecast year."""
        source = scenario()
        # One retired year: 60,000 of other income and 63,000 of living costs.
        cls.source = replace(
            source,
            state_policy=MISSOURI_OWNER_PREVIEW, brokerage_ownership=BROKERAGE, missouri_at_par=FACTS,
            inputs=source.inputs | {25: 12004.01, 37: 63_000, 51: 12004.01, 52: 60_000, 86: 1, 53: 63},
        )

    def test_federal_bracket_source_does_not_admit_missouri_payroll(self) -> None:
        """Reject a payroll quote for the state whose annual plan is active."""
        # Retiring at 64 makes the one plan year, at 63, a working year.
        source = replace(self.source, inputs=self.source.inputs | {10: 64, 12: 0})
        quote = quote_payroll_return(
            FACTS.year, 'MFJ', PayrollEarnerRequest(gross_cash_wages_cents=0, age_at_year_end=63),
            spouse=PayrollEarnerRequest(gross_cash_wages_cents=0, age_at_year_end=61),
        )
        with self.assertRaisesRegex(ValueError, 'reviewed state'):
            NativeAnnualModel(source, confirmed_payroll={FACTS.year: quote})

    def test_state_bill_moves_the_funded_cent_across_an_owner_exhaustion(self) -> None:
        """Reconcile a nonzero state quote, exact owner draws and annual settlement.

        Since P-5 the legal requests are whole dollars of the total draw and the owners' exact
        account ends, so the request is the first of those at or above the need.
        """
        # 2027 federal Joint standard deduction and first two rates from the pinned schedule.
        federal = D(25600) * D('.10') + (D(60000) - D(33200) - D(25600)) * D('.12')
        state_taxable = D(60000) - D(33200) - federal * D('.15')
        primary_taxable = state_taxable * D('.75')
        spouse_taxable = state_taxable * D('.25')
        # Approved 2027 Missouri estimate's chart floors and rounded bases.
        state = (D(271) + (primary_taxable - D(9737)) * D('.047')
                 + D(104) + (spouse_taxable - D(5564)) * D('.035'))
        need = D(63000) - D(60000) + federal + state
        draws = sorted({D(dollars) for dollars in range(12_005)} | {OWNER_VALUE, D('12004.01')})
        expected = next(draw for draw in draws if draw >= need)
        lower = max(draw for draw in draws if draw < expected)
        self.assertEqual((federal, state, expected, lower), (D(2704), D('883.9746'), D('6588'), D('6587')))

        model = NativeAnnualModel(self.source)
        schedule = model.periods[0].year_tax
        request = FundingInputs(
            60_000, 63_000, 0, 0, 12004.01, 0, 0, 0, 0, 0, 1, 0, 1, False,
            opening_brokerage_basis=12004.01, brokerage_ownership=BROKERAGE, missouri_at_par=FACTS,
        )
        selected_draw = solve_funding(schedule, TaxInputs(60_000), request)
        self.assertEqual((selected_draw.lower_draw, selected_draw.requested_draw), (lower, expected))
        base = model.run(ZERO, audit=True)
        self.assertEqual(price_path(model, (0.,)).run(ZERO, audit=True), base)
        year = base.years[0]
        self.assertGreaterEqual(expected - need, 0)
        self.assertLess(lower - need, 0)
        self.assertEqual(tuple(sale.proceeds for sale in year.brokerage.sales), (OWNER_VALUE, expected - OWNER_VALUE))
        self.assertEqual(tuple(sale.basis_removed for sale in year.brokerage.sales), (OWNER_VALUE, expected - OWNER_VALUE))
        self.assertEqual(year.audit['Projection']['AE'], 0)
        self.assertAlmostEqual(year.audit['Projection']['AS'], float(state_taxable), delta=1e-7)
        self.assertAlmostEqual(year.audit['Projection']['AT'], float(state), delta=1e-7)
        self.assertAlmostEqual(year.audit['Projection']['AV'], float(federal + state), delta=1e-7)
        self.assertEqual(year.nominal_shortfall, 0)
        selected = price_path(model, (0.,)).run(((-.1, 0., 0., 0.),), audit=True).years[0]
        self.assertEqual(selected.brokerage.sales, year.brokerage.sales)
        self.assertLess(selected.brokerage.closing[1].value, year.brokerage.closing[1].value)
        texas = replace(self.source, state_policy=TEXAS_POLICY, brokerage_ownership=None, missouri_at_par=None)
        federal_draw = NativeAnnualModel(texas).run(ZERO, audit=True).years[0].audit['Projection']['V']
        self.assertAlmostEqual(federal_draw, 5704, delta=1e-7)
        self.assertLess(D(str(federal_draw)), OWNER_VALUE)

    def test_single_quote_uses_only_the_confirmed_owner_and_filing_schedule(self) -> None:
        """Reconcile the Single deduction and the resulting funded request (the next whole dollar since P-5)."""
        single = self.single(45_000, 46_000)
        federal = D(12800) * D('.10') + (D(45000) - D(16600) - D(12800)) * D('.12')
        taxable = D(45000) - D(16600) - federal * D('.25')
        state = D(271) + (taxable - D(9737)) * D('.047')
        year = NativeAnnualModel(single).run(ZERO, audit=True).years[0]
        self.assertEqual(tuple(sale.proceeds for sale in year.brokerage.sales), (D('5264'),))
        self.assertAlmostEqual(year.audit['Projection']['AT'], float(state), delta=1e-7)
        self.assertAlmostEqual(year.audit['Projection']['AV'], float(federal + state), delta=1e-7)

    def single(self, ordinary: float, spending: float) -> Scenario:
        """Keep a single dated owner and at-cost opening brokerage in the shared plan."""
        facts = replace(FACTS, owners=(replace(INCOME[0], federal_ordinary_before_social_security=ordinary),))
        return replace(
            self.source, missouri_at_par=facts, brokerage_ownership=BrokerageOwnership((BROKERAGE.accounts[0],), 1, 1),
            inputs=self.source.inputs | {9: 0, 25: 6004.005, 37: spending, 51: 6004.005, 52: ordinary,
                                         PROFILE_ROW: 'Single'},
        )

    def test_a_whole_cent_tax_bill_cannot_move_the_first_funded_cent(self) -> None:
        """Preserve the 2,612 federal and 905.97 Missouri liability at the cash boundary.

        The bill is 3,517.97; since P-5 the request is the whole dollar 3,518 and 0.03 is left over.
        """
        year = NativeAnnualModel(self.single(40_500, 40_500)).run(ZERO, audit=True).years[0]
        self.assertEqual(year.brokerage.sales[0].proceeds, D('3518'))
        self.assertAlmostEqual(year.audit['Projection']['CF'], .03, delta=1e-9)
        self.assertEqual(year.audit['Projection']['AV'], 3517.97)

    def test_exact_taxable_income_selects_the_correct_forecast_bracket(self) -> None:
        """Carry each amount above an inclusive chart ceiling into the next band (the draw is a whole dollar since P-5)."""
        for ordinary, limit, taxable, tax, draw in (
            (19482.901554404147, 2782, '2782.000000000001855', '28.000000000000046375', '317'),
            (23807.253886010363, 6955, '6955.000000000000295', '153.0000000000000118', '874'),
            (26586.666666666668, 9737, '9737.0000000000013', '271.0000000000000611', '1270'),
        ):
            with self.subTest(ordinary=ordinary):
                source = self.single(ordinary, ordinary)
                # These incomes need all 17 digits: the engine computes its facts at full precision.
                model = NativeAnnualModel(source)
                actual = source.missouri_at_par.quote(model.periods[0].year_tax, TaxInputs(ordinary))
                self.assertGreater(actual.state_taxable, limit)
                self.assertEqual((actual.state_taxable, actual.state_due), (D(taxable), D(tax)))
                year = model.run(ZERO, audit=True).years[0]
                self.assertEqual(year.brokerage.sales[0].proceeds, D(draw))

    def test_exact_forecast_requires_the_confirmed_federal_policy_components(self) -> None:
        """Refuse extra tax facts and a changed ordinary chart before using the state estimate."""
        source = self.single(45_000, 46_000)
        schedule = NativeAnnualModel(source).periods[0].year_tax
        with self.assertRaisesRegex(ValueError, 'only ordinary federal income'):
            source.missouri_at_par.quote(schedule, TaxInputs(45_000, payroll_tax=1))
        with self.assertRaisesRegex(ValueError, 'verified published ordinary federal'):
            source.missouri_at_par.quote(replace(schedule, federal_deduction=16601), TaxInputs(45_000))

    def test_decimal_tax_rejects_below_floor_and_keeps_valid_boundaries(self) -> None:
        """Keep the bracket guard separate from exact pricing within the chart."""
        schedule = NativeAnnualModel(self.single(45_000, 46_000)).periods[0].year_tax._ordinary
        rates = tuple(map(D, FEDERAL_ORDINARY_RATES_2027))
        with self.assertRaisesRegex(ValueError, 'below the first bracket floor'):
            schedule.decimal_tax(D('-.01'), rates)
        self.assertEqual(schedule.decimal_tax(D(0), rates), D(0))
        self.assertEqual(schedule.decimal_tax(D(12800), rates), D(1280))
        self.assertEqual(schedule.decimal_tax(D('12800.01'), rates), D('1280.0012'))

    def test_rejects_incomplete_state_facts_or_variable_brokerage_income(self) -> None:
        """Keep the year, owner income, gains and scope explicit at the actual entry point."""
        with self.assertRaisesRegex(ValueError, 'confirmed Missouri'):
            NativeAnnualModel(replace(self.source, missouri_at_par=None))
        with self.assertRaisesRegex(ValueError, 'Missouri.*year'):
            NativeAnnualModel(replace(self.source, inputs=self.source.inputs | {53: 64}))
        wrong_owner = replace(INCOME[0], federal_ordinary_before_social_security=44_999.99)
        facts = replace(FACTS, owners=(wrong_owner, INCOME[1]))
        with self.assertRaisesRegex(ValueError, 'owner.*ordinary income'):
            NativeAnnualModel(replace(self.source, missouri_at_par=facts)).run(ZERO)
        taxable = replace(BROKERAGE, accounts=(BrokerageAmounts(OWNER_VALUE, OWNER_VALUE - 1), BROKERAGE.accounts[1]))
        losing_scope = replace(self.source, brokerage_ownership=taxable,
                               inputs=self.source.inputs | {51: 12003.01})
        with self.assertRaisesRegex(ValueError, 'brokerage.*at cost'):
            NativeAnnualModel(losing_scope).run(ZERO)
