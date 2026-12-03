"""Reconcile the scoped dated 2030 and 2031 continuation."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_aged_horizon import MissouriAgedYearInputs, settle_missouri_aged_horizon
from risk_engine.missouri_tax_forecast import MissouriAgedYearPolicy
import test_risk_missouri_2029_age65 as earlier_cases
from test_risk_missouri_ordered_age65 import JOINT, SINGLE


JOINT_INPUTS = {
    **JOINT, 'E26': 185_000, 'E53': 67, 'A75': '2030 repair', 'B75': 2030, 'C75': 432.10,
    'A76': '2031 repair', 'B76': 2031, 'C76': 789.01,
}
SINGLE_INPUTS = {**SINGLE, 'D10': 69, 'D53': 68}


class MissouriAgedHorizonTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the same 2029 starting policy with two literal cumulative forecast vintages."""
        cls.cases = earlier_cases.MissouriAge65FollowupTests
        cls.cases.setUpClass()
        cls.ex = cls.cases.examples
        cls.joint_years = tuple(MissouriAgedYearInputs(
            policy=MissouriAgedYearPolicy(state_chart=cls.cases.policy.state_chart, year=year,
                                         federal_index=Decimal(index), federal_source_year=2027),
            year_end_ages=ages, healthcare_by_owner=costs, access=Decimal(60_000), facts_confirmed=True,
        ) for year, index, ages, costs in (
            (2030, '1.074', (66, 67), (Decimal('1300.01'), Decimal('1799.99'))),
            (2031, '1.100', (67, 68), (Decimal('1500.02'), Decimal('1749.98'))),
        ))
        cls.single_2029 = replace(cls.cases.joint_2029, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
        cls.single_years = tuple(replace(row, year_end_ages=(67 + i,), healthcare_by_owner=(Decimal(1600 + i * 200),),
                                         access=Decimal(0)) for i, row in enumerate(cls.joint_years))

    def test_joint_carries_each_actual_owner_reserve_and_expense_into_later_years(self) -> None:
        """Spend through the owned account and carry the remaining unpaid cash obligation exactly."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'joint.xlsm'
            self.ex.seeds().write(source, JOINT_INPUTS)
            prior = prepare_missouri_age65_draw_certificate(
                source, self.ex.forecast, self.ex.joint_2027, self.ex.joint_2028, access_2028=Decimal(60_000),
            )
            for budget in (Decimal('46699.77'), Decimal('46699.78')):
                with self.subTest(budget=budget):
                    result = settle_missouri_aged_horizon(
                        source, prior, self.cases.policy, self.cases.joint_2029, self.joint_years,
                        access_2029=Decimal(55_000), retirement_spending=budget,
                    )
                    before = result.review_2029.annual_2029
                    for item, inputs, expenses in zip(result.later_years, self.joint_years,
                                                      (Decimal('432.10'), Decimal('789.01')), strict=True):
                        cash = item.annual
                        self.assertIs(cash.opening, before.next_opening)
                        self.assertEqual(cash.opening.year, inputs.policy.year)
                        self.assertEqual(cash.funding.quote.enhanced_senior_deduction, 0)
                        self.assertEqual(cash.bills_due_cents, int((budget + expenses + sum(inputs.healthcare_by_owner)).scaleb(2)))
                        cap = min(inputs.access, before.next_opening.owners[1].balance)
                        self.assertEqual(Decimal(str(cash.funding.quote.draws[1].accessible_balance)), cap)
                        self.assertEqual(cash.funding.owner_draw_cents[0], 0)
                        self.assertEqual(cash.next_opening.owners[1].balance,
                                         before.next_opening.owners[1].balance - Decimal(cash.funding.owner_draw_cents[1]).scaleb(-2))
                        self.assertAlmostEqual(cash.funding.quote.missouri.tax.standard_deduction,
                                               float(Decimal(36_600) * inputs.policy.federal_index), delta=1e-8)
                        before = cash
                    self.assertEqual(before.next_opening.year, 2032)
                    self.assertEqual(before.next_opening.owners[1].balance, 0)
                    self.assertGreater(before.next_opening.bills_payable, 0)

    def test_single_carries_unpaid_bills_and_rejects_wrong_year_or_profile(self) -> None:
        """Verify distinct deductions, fractional arrears and unsupported facts."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'single.xlsm'
            self.ex.seeds().write(source, SINGLE_INPUTS)
            latest, years = self.single_2029, self.single_years
            prior = prepare_missouri_age65_draw_certificate(
                source, self.ex.forecast, self.ex.single_2027, self.ex.single_2028, access_2028=Decimal(0),
            )
            result = settle_missouri_aged_horizon(source, prior, self.cases.policy, latest, years, access_2029=Decimal(0))
            for invalid, error in (
                (years[::-1], '2030 and 2031'),
                ((replace(years[0], year_end_ages=(66,)), years[1]), 'actual 2030'),
                ((replace(years[0], access=Decimal(1)), years[1]), 'working Single'),
                ((years[0], replace(years[1], policy=replace(years[1].policy, federal_index=Decimal('1.049')))), 'nondecreasing'),
            ):
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    settle_missouri_aged_horizon(source, prior, self.cases.policy, latest, invalid, access_2029=Decimal(0))
        first, final = (item.annual for item in result.later_years)
        self.assertAlmostEqual(first.funding.quote.missouri.tax.standard_deduction, 20083.8, delta=1e-8)
        self.assertEqual(final.funding.quote.missouri.tax.standard_deduction, 20570)
        self.assertAlmostEqual(first.funding.quote.federal.federal_ordinary, 991.62, delta=1e-8)
        self.assertAlmostEqual(final.funding.quote.federal.federal_ordinary, 943.00, delta=1e-8)
        self.assertIs(final.opening, first.next_opening)
        self.assertGreater(final.opening.bills_payable, 0)
        self.assertGreater(final.next_opening.bills_payable, final.opening.bills_payable)

    def test_unreviewed_dates_ages_and_costs_cannot_use_the_aged_calendar(self) -> None:
        """Keep the earlier horizon type distinct and refuse wider dated assumptions."""
        item = self.joint_years[0]
        with self.assertRaisesRegex(ValueError, '2030 or 2031'):
            replace(item.policy, year=2032)
        with self.assertRaisesRegex(ValueError, 'published 2027'):
            replace(item.policy, federal_source_year=2028)
        for updates in ({'year_end_ages': (68, 69)}, {'healthcare_by_owner': (Decimal(1),)},
                        {'facts_confirmed': False}, {'access': Decimal('.001')}):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, 'Confirm reviewed'):
                replace(item, **updates)
