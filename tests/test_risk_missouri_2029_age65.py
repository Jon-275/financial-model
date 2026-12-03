"""Reconcile a dated 2029 forecast from the selected 2028 senior cash close."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_age65_followup import Missouri2029Age65Facts, settle_missouri_age65_followup
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast
import test_risk_missouri_ordered_age65 as fixtures


class MissouriAge65FollowupTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Fix the reviewed 2028 index and separate cumulative 2029 index."""
        cls.examples = fixtures.MissouriOrderedAge65Tests
        cls.examples.setUpClass()
        cls.policy = Missouri2029PolicyForecast(prior=cls.examples.forecast, federal_index=Decimal('1.050'))
        cls.joint_2029 = Missouri2029Age65Facts(
            year=2029, year_end_ages=(65, 66), healthcare_by_owner=(Decimal('1100.02'), Decimal('1499.98')),
            age_and_healthcare_confirmed=True,
        )

    def test_reselect_2028_before_clipping_2029_access_and_paying_bills(self) -> None:
        """An extra cent of retirement spending changes both dated draw selections."""
        sample = self.examples
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'joint.xlsm'
            sample.seeds().write(source, {
                **fixtures.JOINT, 'E26': 70_000, 'A75': 'Kitchen repair', 'B75': 2029, 'C75': 125.55,
            })
            prior = prepare_missouri_age65_draw_certificate(
                source, sample.forecast, sample.joint_2027, sample.joint_2028, access_2028=Decimal(60_000),
            )
            for budget, previous_draw, expected_cap, expected_unpaid in (
                ('46699.77', 4_999_999, 2_000_001, '29425.30902175'),
                ('46699.78', 5_000_455, 1_999_545, '29429.87945025'),
            ):
                with self.subTest(budget=budget):
                    result = settle_missouri_age65_followup(
                        source, prior, self.policy, self.joint_2029, access_2029=Decimal(50_000),
                        retirement_spending=Decimal(budget),
                    )
                    annual = result.annual_2029
                    self.assertEqual(result.previous_2028.funding.owner_draw_cents, (0, previous_draw))
                    self.assertIs(annual.opening, result.previous_2028.next_opening)
                    self.assertEqual(annual.funding.owner_draw_cents, (0, expected_cap))
                    self.assertEqual(result.certified_capacity_cents, 5_000_000)
                    self.assertEqual(result.intervals[-1][1], result.certified_capacity_cents)
                    self.assertEqual(annual.bills_due_cents, int((Decimal(budget) + Decimal('2725.55')).scaleb(2)))
                    self.assertEqual(annual.funding.quote.enhanced_senior_deduction, 0)
                    self.assertEqual(annual.funding.quote.missouri.tax.standard_deduction, 38_430)
                    self.assertEqual(annual.next_opening.owners[1].balance, 0)
                    self.assertAlmostEqual(annual.next_opening.bills_payable, Decimal(expected_unpaid), delta=Decimal('1e-8'))
                    self.assertEqual(annual.next_opening.year, 2030)

    def test_working_single_retains_indexed_aged_amount_and_pays_prior_bills(self) -> None:
        """Separate the recurring ordinary aged deduction from the expired $6,000."""
        sample = self.examples
        facts = replace(self.joint_2029, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'single.xlsm'
            sample.seeds().write(source, {**fixtures.SINGLE, 'D10': 67, 'D53': 66})
            prior = prepare_missouri_age65_draw_certificate(
                source, sample.forecast, sample.single_2027, sample.single_2028, access_2028=Decimal(0),
            )
            result = settle_missouri_age65_followup(source, prior, self.policy, facts, access_2029=Decimal(0))
            with self.assertRaisesRegex(ValueError, 'retiring Joint'):
                settle_missouri_age65_followup(
                    source, prior, self.policy, facts, access_2029=Decimal(0), retirement_spending=Decimal(26_000),
                )
            with self.assertRaisesRegex(ValueError, 'actual 2029'):
                settle_missouri_age65_followup(
                    source, prior, self.policy, replace(facts, year_end_ages=(65,)), access_2029=Decimal(0),
                )
        annual = result.annual_2029
        self.assertEqual(result.previous_2028.funding.quote.enhanced_senior_deduction, 6000)
        self.assertAlmostEqual(annual.prior_bills_paid, Decimal('372.06224'), delta=Decimal('1e-8'))
        self.assertEqual(annual.funding.quote.enhanced_senior_deduction, 0)
        self.assertEqual(annual.funding.quote.missouri.tax.standard_deduction, 19_635)
        self.assertAlmostEqual(annual.funding.quote.federal.federal_ordinary, 1036.50, delta=1e-8)
        self.assertEqual(annual.funding.owner_draw_cents, (0,))

    def test_funded_retired_draw_matches_hand_priced_cents_after_the_sunset(self) -> None:
        """Reprice the Joint cliff at the new aged amount and verify the first funded cent."""
        sample = self.examples
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'funded.xlsm'
            sample.seeds().write(source, {**fixtures.JOINT, 'E26': 105_000})
            prior = prepare_missouri_age65_draw_certificate(
                source, sample.forecast, sample.joint_2027, sample.joint_2028, access_2028=Decimal(60_000),
            )
            result = settle_missouri_age65_followup(
                source, prior, self.policy, self.joint_2029, access_2029=Decimal(54_000),
                retirement_spending=Decimal(46_100),
            )
            with self.assertRaisesRegex(ValueError, 'exact ordered source'):
                changed = Path(directory) / 'unrelated.xlsm'
                sample.seeds().write(changed, {**fixtures.JOINT, 'E26': 105_001})
                settle_missouri_age65_followup(changed, prior, self.policy, self.joint_2029, access_2029=Decimal(54_000))
        annual = result.annual_2029
        cash = annual.opening.cash

        def margin(cents: int) -> Decimal:
            """Use the independent ordinary federal and top Missouri rate for this witness."""
            draw = Decimal(cents).scaleb(-2)
            federal = (draw - Decimal(38_430)) * Decimal('.10')
            eligible = federal * (Decimal('.25') if cents <= 5_000_000 else Decimal('.15'))
            taxable = draw - Decimal(38_430) - eligible
            state = Decimal(271) + (taxable - Decimal(9737)) * Decimal('.047')
            return cash + draw - federal - state - Decimal(48_700)

        expected = next(cents for cents in range(4_869_999, 5_100_000) if margin(cents) >= 0)
        self.assertGreater(expected, 5_000_001)
        self.assertEqual(annual.funding.owner_draw_cents, (0, expected))
        self.assertGreaterEqual(margin(expected), 0)
        self.assertLess(margin(expected - 1), 0)
        self.assertAlmostEqual(annual.next_opening.cash, margin(expected), delta=Decimal('1e-8'))
