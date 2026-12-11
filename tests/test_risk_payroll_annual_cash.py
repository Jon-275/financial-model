"""Verify the confirmed payroll amounts become annual wages, taxes and deposits."""

from dataclasses import replace
from unittest import TestCase

from contribution_policy import (
    HSACoverage, HSAContributionRequest, HSAMonth, WorkplaceContributionRequest, quote_workplace,
)
from filing_profile import PROFILE_ROW
from fresh_risk_fixture import fresh_risk_workbook
from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, PayrollReturnQuote, quote_payroll_return
from risk_engine.annual import AnnualModel
from risk_engine.scenario import load_scenario
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY


class AnnualPayrollCashTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Keep one fictional working year with published contribution and payroll limits."""
        loaded = load_scenario(fresh_risk_workbook())
        # The built example is a Joint household; these cases quote one Single earner.
        first = loaded.years[0]
        first = replace(first, projection=first.projection | {'D': 0, 'F': 'Single', 'BT': 98325, 'BU': 0})
        cls.scenario = replace(loaded, years=(first,), state_policy=CALIFORNIA_POLICY,
                               inputs={**loaded.inputs, 9: 0, 136: 'CA', PROFILE_ROW: 'Single'})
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

    def test_annual_payroll_withholds_fixed_employer_quote_without_its_posting_rule(self) -> None:
        """Reject a supplied fixed-deposit quote before it can be omitted from the account."""
        wages = 9_832_500
        workplace = WorkplaceContributionRequest(
            age_at_year_end=36, compensation_cents=wages, available_pay_cents=wages,
            traditional_requested_cents=612_000,
        )
        request = PayrollEarnerRequest(gross_cash_wages_cents=wages, workplace=workplace)
        payroll = quote_payroll_return(self.year, 'Single', request, california=True)
        fixed = quote_workplace(self.year, replace(workplace, fixed_employer_traditional_cents=204_000))
        receipt = replace(payroll, primary=replace(payroll.primary, workplace=fixed))
        with self.assertRaisesRegex(ValueError, 'verified annual posting'):
            AnnualModel(self.scenario, confirmed_payroll={self.year: receipt})

    def test_shared_annual_ledger_posts_both_employer_types_after_growth(self) -> None:
        """Keep an accepted spouse match when the primary has a confirmed fixed amount."""
        first = self.scenario.years[0]
        gross = 15_450_000
        wages = (9_270_000, 6_180_000)
        first = replace(first, projection=first.projection | {
            'D': 34, 'F': 'MFJ', 'I': gross / 100, 'BT': wages[0] / 100, 'BU': wages[1] / 100,
        })
        scenario = replace(self.scenario, state_policy=FLORIDA_POLICY, years=(first,),
                           inputs=self.scenario.inputs | {PROFILE_ROW: 'Joint', 9: 33, 54: 999, 136: 'FL'})
        primary = PayrollEarnerRequest(gross_cash_wages_cents=wages[0], workplace=WorkplaceContributionRequest(
            age_at_year_end=36, compensation_cents=wages[0], available_pay_cents=wages[0],
            traditional_requested_cents=612_000, fixed_employer_traditional_cents=204_000,
        ))
        spouse = PayrollEarnerRequest(gross_cash_wages_cents=wages[1], workplace=WorkplaceContributionRequest(
            age_at_year_end=34, compensation_cents=wages[1], available_pay_cents=wages[1],
            traditional_requested_cents=306_000, match_rate_bps=5_000, match_pay_share_bps=400,
        ))
        for fixed in (None, 0, 204_000):
            with self.subTest(fixed=fixed):
                assert primary.workplace is not None
                request = replace(primary, workplace=replace(primary.workplace, fixed_employer_traditional_cents=fixed))
                receipt = quote_payroll_return(self.year, 'MFJ', request, spouse=spouse)
                model = AnnualModel(scenario, confirmed_payroll={self.year: receipt})
                result = model.run(((0, .05, 0, 0),), audit=True).years[0].audit
                assert result is not None
                projection = result['Projection']
                self.assertEqual(model.confirmed_payroll[self.year].fixed_employer_cents_by_owner,
                                 () if fixed is None else (fixed, 0))
                self.assertEqual(model.confirmed_payroll[self.year].employer_match, 1236)
                self.assertEqual(projection['J'], 9180)
                employer = 1236 + (fixed or 0) / 100
                self.assertEqual(projection['L'], employer)
                opening = scenario.opening_projection['BE']
                closing = ((opening + 9180 + employer) * 1.05 if fixed is None
                           else opening * 1.05 + 9180 + employer)
                self.assertAlmostEqual(projection['BE'], closing)
                self.assertEqual(result['Cash_Flow']['AB'], 145_320)

    def test_annual_payroll_refuses_a_catch_up_quote_for_a_different_age(self) -> None:
        """A matching year and gross pay do not make an older owner's quote current."""
        wages = 9_832_500

        def confirmed(age: int) -> PayrollReturnQuote:
            """Set a deferral that needs catch-up room for the older owner."""
            workplace = WorkplaceContributionRequest(
                age_at_year_end=age, compensation_cents=wages, available_pay_cents=wages,
                traditional_requested_cents=3_200_000, catch_up_permitted=True,
                prior_sponsor_fica_wages_cents=wages,
            )
            request = PayrollEarnerRequest(gross_cash_wages_cents=wages, workplace=workplace)
            return quote_payroll_return(self.year, 'Single', request, california=True)

        actual = AnnualModel(self.scenario, confirmed_payroll={self.year: confirmed(36)})
        self.assertEqual(actual.confirmed_payroll[self.year].traditional_deferral, 25_500)
        stale = confirmed(61)
        assert stale.primary.workplace is not None
        self.assertEqual(stale.primary.workplace.employee_traditional_cents, 3_200_000)
        with self.assertRaisesRegex(ValueError, 'year-end ages'):
            AnnualModel(self.scenario, confirmed_payroll={self.year: stale})

    def test_annual_payroll_reads_only_the_active_survivors_age(self) -> None:
        """A surviving Single return still binds one active owner in the Joint plan."""
        first = self.scenario.years[0]
        first = replace(first, projection={**first.projection, 'D': 62})
        scenario = replace(self.scenario, years=(first,),
                           inputs={**self.scenario.inputs, PROFILE_ROW: 'Joint', 9: 61, 54: 35})
        model = AnnualModel(scenario, confirmed_payroll={self.year: self.make_quote()})
        self.assertTrue(model.periods[0].survivor)
        self.assertEqual(model.confirmed_payroll[self.year].traditional_deferral, 20_000)

    def test_annual_payroll_checks_each_joint_owner_including_a_nonworking_spouse(self) -> None:
        """Both Joint owner ages matter even when their wage records differ."""
        first = self.scenario.years[0]
        first = replace(first, projection={**first.projection, 'D': 34, 'F': 'MFJ'})
        scenario = replace(self.scenario, years=(first,),
                           inputs={**self.scenario.inputs, PROFILE_ROW: 'Joint', 9: 33, 54: 999})
        primary = PayrollEarnerRequest(gross_cash_wages_cents=9_832_500, age_at_year_end=36)
        spouse = PayrollEarnerRequest(gross_cash_wages_cents=0, age_at_year_end=34)
        matched = quote_payroll_return(self.year, 'MFJ', primary, spouse=spouse, california=True)
        model = AnnualModel(scenario, confirmed_payroll={self.year: matched})
        self.assertEqual(model.confirmed_payroll[self.year].federal_income, 98_325)
        for age in (35, None):
            with self.subTest(age=age), self.assertRaisesRegex(ValueError, 'year-end ages'):
                stale = quote_payroll_return(self.year, 'MFJ', primary,
                                             spouse=replace(spouse, age_at_year_end=age), california=True)
                AnnualModel(scenario, confirmed_payroll={self.year: stale})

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
