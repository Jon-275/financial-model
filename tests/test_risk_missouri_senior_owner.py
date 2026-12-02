"""Verify dated federal senior deductions and the Missouri owner cash treatment."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner
from risk_engine.missouri_cash_oracle import settle_missouri_2027_cash
from risk_engine.missouri_funding import (
    MissouriOwnerDraw, _quote_missouri_forecast_owner_draws, quote_missouri_2027_owner_draws,
)
from risk_engine.missouri_joint_cash import settle_missouri_2027_joint_cash
from risk_engine.missouri_single_cash import settle_missouri_2027_single_cash
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
from risk_engine.missouri_two_years import MissouriDatedOrdinaryInputs, MissouriDatedOwnerFacts, settle_missouri_two_years
import test_risk_missouri_2027_funding as funding_cases


class MissouriSeniorOwnerTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the published 2027 federal tables and a named state forecast."""
        cls.fixtures = funding_cases.Missouri2027FundingTests
        cls.fixtures.setUpClass()
        cls.tables, cls.chart = cls.fixtures.tables, cls.fixtures.brackets

    def owner(self, wages: float, age: int = 65, *, number: int = 1, access: float = .10) -> MissouriOwnerDraw:
        """Build a classified owner record with known ages and accessible funds."""
        record = self.fixtures.owner(wages, owner_number=number, accessible=access)
        return replace(record, income=replace(record.income, age=age))

    def test_single_claim_reduces_regular_federal_tax_and_keeps_missouri_aged_deduction(self) -> None:
        """Check the separate federal and state deductions and the AMT add-back."""
        owner = self.owner(75_000)
        income = replace(self.fixtures.income(75_000), confirmed_senior_owners=(1,))
        result = quote_missouri_2027_owner_draws(self.chart, 'Single', self.tables, income, (owner,))
        self.assertEqual(result.enhanced_senior_deduction, Decimal(6000))
        self.assertEqual(result.federal.agi, 75_000)
        self.assertEqual(result.federal.ordinary_taxable, 50_300)
        self.assertAlmostEqual(result.federal.federal_ordinary, 5_780)
        self.assertEqual(result.missouri.tax.standard_deduction, 18_700)
        self.assertAlmostEqual(result.missouri.tax.federal_tax_deduction, 867)
        self.assertAlmostEqual(result.missouri.tax.total_tax, 2_418.712)

        raised = quote_missouri_2027_owner_draws(
            self.chart, 'Single', self.tables, replace(income, ordinary_income=100_000), (self.owner(100_000),),
        )
        self.assertEqual(raised.enhanced_senior_deduction, Decimal(4500))
        self.assertEqual(raised.federal.amt_taxable, 7_000)
        self.assertAlmostEqual(raised.federal.amt_tentative, 1_820)
        self.assertEqual(raised.federal.amt, 0)

        forecast = Missouri2028PolicyForecast(state_chart=self.chart, federal_index=Decimal('1.024'))
        later = _quote_missouri_forecast_owner_draws(forecast, 'Single', self.tables, income, (owner,))
        self.assertEqual(later.enhanced_senior_deduction, Decimal(6000))
        self.assertAlmostEqual(later.missouri.tax.standard_deduction, 19_148.80)
        self.assertAlmostEqual(later.federal.federal_ordinary, 5_720)
        self.assertAlmostEqual(later.missouri.tax.total_tax, 2_398.0414)

    def test_joint_counts_only_the_correct_number_of_eligible_owners(self) -> None:
        """Use the household phaseout per eligible person and preserve their state shares."""
        income = replace(self.fixtures.income(160_000), confirmed_senior_owners=(1, 2))
        owners = (self.owner(100_000), self.owner(60_000, 66, number=2))
        both = quote_missouri_2027_owner_draws(self.chart, 'MFJ', self.tables, income, owners)
        self.assertEqual(both.enhanced_senior_deduction, Decimal(10_800))
        self.assertEqual(both.federal.ordinary_taxable, 112_600)
        self.assertAlmostEqual(both.federal.federal_ordinary, 13_855)
        self.assertEqual(both.missouri.tax.standard_deduction, 36_600)
        self.assertEqual(both.missouri.tax.owner_taxable_income, (77_742, 45_658))
        one = quote_missouri_2027_owner_draws(
            self.chart, 'MFJ', self.tables, replace(income, confirmed_senior_owners=(2,)),
            (self.owner(100_000, 64), owners[1]),
        )
        self.assertEqual(one.enhanced_senior_deduction, Decimal(5_400))
        self.assertEqual(one.missouri.tax.standard_deduction, 34_900)

    def test_interval_selection_matches_exhaustive_cents_at_senior_phaseout_edges(self) -> None:
        """Check both sides of the start and end of phaseout and both owner orders."""
        cases = (
            ('Single', (self.owner(74_999.98),), (6_000, Decimal('5999.9994'))),
            ('Single', (self.owner(174_999.98),), (Decimal('.0012'), Decimal(0))),
            ('MFJ', (self.owner(94_499.98), self.owner(55_500, 66, number=2)), (12_000, Decimal('11999.9988'))),
        )
        for filing, owners, (before, after) in cases:
            wages = round(sum(owner.income.federal_ordinary_before_social_security for owner in owners), 2)
            income = replace(self.fixtures.income(wages), confirmed_senior_owners=tuple(owner.owner_number for owner in owners))
            quotes = tuple(quote_missouri_2027_owner_draws(
                self.chart, filing, self.tables, income, (replace(owners[0], withdrawal=cents / 100), *owners[1:]),
            ) for cents in (0, 3))
            self.assertEqual(quotes[0].enhanced_senior_deduction, before)
            self.assertEqual(quotes[1].enhanced_senior_deduction, after)
            cash_cents = int(Decimal(str(wages)).scaleb(2))
            net_cents = int(Decimal(cash_cents) - quotes[0].cash_tax_due.scaleb(2))
            for order in range(1, len(owners) + 1):
                for extra in (0, 5, 25):
                    with self.subTest(filing=filing, wages=wages, order=order, extra=extra):
                        cash = {'cash_before_draw_cents': cash_cents, 'bills_due_cents': net_cents + extra}
                        expected = settle_missouri_2027_cash(
                            self.chart, filing, self.tables, income, owners, first_owner=order, **cash,
                        )
                        if len(owners) == 1:
                            actual = settle_missouri_2027_single_cash(self.chart, self.tables, income, owners[0], **cash)
                        else:
                            actual = settle_missouri_2027_joint_cash(
                                self.chart, self.tables, income, (owners[0], owners[1]), first_owner=order, **cash,
                            )
                        self.assertEqual(actual.owner_draw_cents, expected.owner_draw_cents)
                        self.assertEqual(actual.cash_margin, expected.cash_margin)

    def test_two_year_cash_and_owner_state_reconcile_when_turning_65(self) -> None:
        """Carry actual 2027 arrears and select the first funded 2028 cent at age 65."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 63, Decimal(1000)),),
        )
        policy = Missouri2028PolicyForecast(state_chart=self.chart, federal_index=Decimal(1))
        income = self.fixtures.income(30_000)
        before = MissouriDatedOrdinaryInputs(
            year=2027, income=income, first_owner=1, bills_due_cents=2_850_000,
            owners=(MissouriDatedOwnerFacts(owner_number=1, income=self.owner(30_000, 64).income,
                                            accessible_balance=Decimal(0)),),
        )
        after = MissouriDatedOrdinaryInputs(
            year=2028, income=replace(income, confirmed_senior_owners=(1,)), first_owner=1, bills_due_cents=2_900_000,
            owners=(MissouriDatedOwnerFacts(owner_number=1, income=self.owner(30_000, 65).income,
                                            accessible_balance=Decimal(1000)),),
        )
        first, second = settle_missouri_two_years(policy, self.tables, opening, before, after)
        self.assertEqual(first.funding.quote.enhanced_senior_deduction, 0)
        self.assertAlmostEqual(float(first.next_opening.bills_payable), 279.275)
        self.assertIs(second.opening, first.next_opening)
        self.assertEqual(second.funding.quote.enhanced_senior_deduction, 6_000)
        self.assertEqual(second.funding.owner_draw_cents, (17_270,))
        self.assertAlmostEqual(float(second.prior_bills_paid), 279.275)
        self.assertEqual(second.current_bills_paid, 29_000)
        self.assertEqual(second.next_opening.owners, (MissouriOpeningOwner(1, 65, Decimal('827.30')),))
        self.assertEqual(second.next_opening.bills_payable, 0)
        self.assertGreater(second.next_opening.cash, 0)
        self.assertLess(second.next_opening.cash, Decimal('.01'))

    def test_single_search_funds_a_large_draw_at_the_first_cent(self) -> None:
        """Check a 13-million-cent search against hand-priced adjacent results."""
        owner = replace(self.owner(70_000), opening_balance=160_000, accessible_balance=130_000)
        income = replace(self.fixtures.income(70_000), confirmed_senior_owners=(1,))
        settlement = settle_missouri_2027_single_cash(
            self.chart, self.tables, income, owner, cash_before_draw_cents=7_000_000, bills_due_cents=13_447_654,
        )
        # $170,000 AGI yields $28,599 federal and $6,924.461 Missouri tax.
        # That draw is $0.001 short. The next cent adds $0.006986 of cash.
        self.assertEqual(settlement.owner_draw_cents, (10_000_001,))
        self.assertEqual(settlement.quote.enhanced_senior_deduction, Decimal('299.9994'))
        self.assertAlmostEqual(settlement.cash_margin, Decimal('.005986'), delta=Decimal('0.000000001'))
        self.assertLess(settlement.candidates_checked, 400)

    def test_refuses_unconfirmed_owners_and_out_of_scope_older_income_cases(self) -> None:
        """Require eligible owners and refuse a pension, Social Security, or unproved interval."""
        confirmed = replace(self.fixtures.income(30_000), confirmed_senior_owners=(1,))
        for owner, income, message in (
            (self.owner(30_000), self.fixtures.income(30_000), 'confirm'),
            (self.owner(30_000, 64), confirmed, 'confirm'),
            (self.owner(30_000, 67), confirmed, 'age'),
            (self.owner(24_999), replace(confirmed, ordinary_income=24_999), r'\$25,000'),
            (self.owner(30_000), replace(confirmed, social_security=1), 'ordinary income'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                quote_missouri_2027_owner_draws(self.chart, 'Single', self.tables, income, (owner,))
        owner = self.owner(30_000)
        with self.assertRaisesRegex(ValueError, 'pension'):
            pension = replace(owner, income=replace(owner.income, qualified_private_pension=50))
            quote_missouri_2027_owner_draws(self.chart, 'Single', self.tables, confirmed, (pension,))
        for wrong in ((True,), (1, 1), (2, 1), (3,)):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, 'confirmed senior owner'):
                replace(confirmed, confirmed_senior_owners=wrong)
