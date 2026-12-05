"""Verify the confirmed payroll amounts become annual wages, taxes and deposits."""

from dataclasses import replace
from unittest import TestCase

from contribution_policy import HSACoverage, HSAContributionRequest, HSAMonth, WorkplaceContributionRequest
from legacy_risk_fixture import legacy_risk_fixture
from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, PayrollReturnQuote, quote_payroll_return
from risk_engine.annual import AnnualModel
from risk_engine.scenario import load_scenario
from state_policy import CALIFORNIA_POLICY


class AnnualPayrollCashTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Keep one fictional working year with published contribution and payroll limits."""
        loaded = load_scenario(legacy_risk_fixture(use_override=False))
        cls.scenario = replace(loaded, years=loaded.years[:1], state_policy=CALIFORNIA_POLICY,
                               inputs={**loaded.inputs, 136: 'CA'})
        cls.year = cls.scenario.years[0].year

    def make_quote(self, wages: int = 9_832_500, *, california: bool = True) -> PayrollReturnQuote:
        """Quote a year with a capped Roth election and three sources of HSA funding."""
        hsa = HSAContributionRequest(
            age_at_year_end=36, months=(HSAMonth(coverage=HSACoverage.SELF_ONLY),) * 12,
            employer_requested_cents=90_000, payroll_requested_cents=300_000,
            direct_requested_cents=100_000, eligible_payroll_cents=wages,
        )
        workplace = WorkplaceContributionRequest(
            age_at_year_end=36, compensation_cents=wages, available_pay_cents=wages,
            traditional_requested_cents=2_000_000, roth_requested_cents=800_000, roth_permitted=True,
            match_rate_bps=5_000, match_pay_share_bps=400,
        )
        request = PayrollEarnerRequest(
            gross_cash_wages_cents=wages, workplace=workplace, hsa=hsa, california_match_sdi=CaliforniaMatchSDI.EXCLUDED,
        )
        return quote_payroll_return(self.year, 'Single', request, california=california)

    def test_year_uses_confirmed_cash_taxes_and_account_deposits(self) -> None:
        """Count the accepted contributions in the proper account and wage base."""
        model = AnnualModel(self.scenario, confirmed_payroll={self.year: self.make_quote()})
        one_year = model.run(((0, 0, 0, 0),), audit=True).years[0].audit
        p, cash, accounts = (one_year[sheet] for sheet in ('Projection', 'Cash_Flow', 'Roth_Access'))
        opening = self.scenario.opening_projection
        self.assertEqual(p['J'], 20000)
        self.assertEqual(p['K'], 4500)
        self.assertAlmostEqual(p['AR'], (98325 - 3000) * .0765, places=2)
        self.assertAlmostEqual(p['AU'], (98325 + 900) * .014, places=2)
        self.assertAlmostEqual(cash['AB'], 69225)
        self.assertAlmostEqual(p['AK'] - p['AC'] - p['AF'], 74725)
        self.assertAlmostEqual(p['BE'], opening['BE'] + 20000 + 1966.50)
        self.assertAlmostEqual(p['BG'], opening['BG'] + 4500)
        self.assertAlmostEqual(accounts['AK'], self.scenario.opening_roth['AK'] + 5500)

    def test_wrong_scope_and_missing_year_are_visible(self) -> None:
        """Prevent mismatched receipts and the old annual defaults from filling missing data."""
        for schedule in ({}, {self.year: self.make_quote(9_832_501)}, {self.year: self.make_quote(california=False)}):
            with self.subTest(schedule=schedule), self.assertRaises(ValueError):
                AnnualModel(self.scenario, confirmed_payroll=schedule)

    def test_first_workplace_roth_deposit_starts_the_owners_clock(self) -> None:
        """Unlock new Roth savings on the confirmed eligible year and maintain unknown history."""
        for opening, expected in ((0, self.year), (100, None)):
            with self.subTest(opening=opening):
                scenario = replace(self.scenario, inputs={**self.scenario.inputs, 93: 0, 95: 60},
                                   opening_roth={**self.scenario.opening_roth, 'AK': opening})
                model = AnnualModel(scenario, confirmed_payroll={self.year: self.make_quote()})
                state = model._opening_state()
                period = model.periods[0]
                model._advance(state, period, (0, 0, 0, 0), 0, False)
                self.assertEqual(state.first_workplace_roth_year[0], expected)
                aged = replace(period, age=60, working=False)
                self.assertEqual(model._roth_access(state, aged, self.year + 4)[1][2], 0)
                self.assertEqual(model._roth_access(state, aged, self.year + 5)[1][2], 5500 if not opening else 0)
