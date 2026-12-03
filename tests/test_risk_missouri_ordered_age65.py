"""Check the first ordered Missouri senior year with independent healthcare cash."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_ordered_age65 import Missouri2028Age65Facts, Missouri2028OwnerHealthcare, settle_missouri_ordered_age65
from risk_engine.missouri_annual import MissouriOpeningOwner
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
import test_risk_missouri_ordered_inputs as ordered


SINGLE = {
    **ordered._SINGLE, 'D8': 63, 'D10': 66, 'D12': 30_000, 'D36': 26_000, 'D53': 65,
}
JOINT = {
    **ordered._JOINT, 'E8': 62, 'E9': 63, 'E10': 64, 'E26': 50_000, 'E36': 36_167.68, 'E37': 33_000,
}


class MissouriOrderedAge65Tests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Price the same nominal Missouri chart and the explicit 2028 federal forecast."""
        cls.seeds = ordered.MissouriOrderedInputTests
        cls.seeds.setUpClass()
        cls.forecast = Missouri2028PolicyForecast(state_chart=cls.seeds.policy, federal_index=Decimal('1.024'))
        cls.single_2027 = replace(cls.seeds.single, year_end_ages=(64,), accessible_traditional=Decimal(0))
        cls.joint_2027 = replace(cls.seeds.joint, year_end_ages=(63, 64))
        cls.single_2028 = Missouri2028Age65Facts(
            year=2028, owners=(Missouri2028OwnerHealthcare(
                owner_number=1, cash_cost=Decimal(1200), confirmed_senior_deduction=True,
            ),), year_end_tax_ages_confirmed=True, healthcare_outside_other_bills=True,
        )
        cls.joint_2028 = replace(cls.single_2028, owners=(
            Missouri2028OwnerHealthcare(owner_number=1, cash_cost=Decimal(750), confirmed_senior_deduction=False),
            Missouri2028OwnerHealthcare(owner_number=2, cash_cost=Decimal(1250), confirmed_senior_deduction=True),
        ))

    def assert_cash(self, amount: Decimal | float, expected: str) -> None:
        """Compare hand-calculated obligations with the unrounded tax quotes."""
        self.assertAlmostEqual(Decimal(str(amount)), Decimal(expected), delta=Decimal('1e-8'))

    def test_working_single_reprices_the_senior_deduction_and_separate_bills(self) -> None:
        """Verify the first senior year, including prior arrears and an explicit zero-cost alternative."""
        with TemporaryDirectory() as root:
            source = Path(root) / 'working-single.xlsm'
            self.seeds().write(source, SINGLE)
            digest = sha256(source.read_bytes()).hexdigest()
            result = settle_missouri_ordered_age65(
                source, self.forecast, self.single_2027, self.single_2028, access_2028=Decimal(0),
            )
            zero = replace(self.single_2028, owners=(replace(self.single_2028.owners[0], cash_cost=Decimal(0)),))
            without_healthcare = settle_missouri_ordered_age65(
                source, self.forecast, self.single_2027, zero, access_2028=Decimal(0),
            )
            self.assertEqual(result.first.source_sha256, digest)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
        first, second = result.first.settlement, result.second
        self.assertIs(second.opening, first.next_opening)
        self.assertEqual(first.funding.quote.enhanced_senior_deduction, 0)
        self.assert_cash(second.opening.bills_payable, '74.275')
        self.assert_cash(second.prior_bills_paid, '74.275')
        self.assertEqual(second.bills_due_cents, 2_720_000)
        quote = second.funding.quote
        self.assertEqual(quote.enhanced_senior_deduction, 6_000)
        self.assert_cash(quote.missouri.tax.standard_deduction, '19148.8')
        self.assert_cash(quote.federal.federal_ordinary, '485.12')
        self.assert_cash(quote.missouri.tax.total_tax, '317.66724')
        self.assert_cash(quote.federal_payroll_tax, '2295')
        self.assertEqual(second.funding.owner_draw_cents, (0,))
        self.assertEqual(second.next_opening.owners, (MissouriOpeningOwner(1, 65, Decimal(5000)),))
        self.assert_cash(second.next_opening.bills_payable, '372.06224')
        self.assert_cash(without_healthcare.second.next_opening.cash, '827.93776')
        self.assertEqual(without_healthcare.second.next_opening.bills_payable, 0)

    def test_joint_spouse_turns_65_and_pays_both_owners_healthcare(self) -> None:
        """Use separate healthcare costs and select the exact first-funded spouse draw."""
        with TemporaryDirectory() as root:
            source = Path(root) / 'retiring-joint.xlsm'
            self.seeds().write(source, JOINT)
            result = settle_missouri_ordered_age65(
                source, self.forecast, self.joint_2027, self.joint_2028, access_2028=Decimal(60_000),
            )
            dual_source = Path(root) / 'two-new-seniors.xlsm'
            self.seeds().write(dual_source, {**JOINT, 'E8': 63, 'E10': 65})
            dual = replace(self.joint_2028, owners=(
                replace(self.joint_2028.owners[0], confirmed_senior_deduction=True), self.joint_2028.owners[1],
            ))
            both_seniors = settle_missouri_ordered_age65(
                dual_source, self.forecast, replace(self.joint_2027, year_end_ages=(64, 64)), dual,
                access_2028=Decimal(60_000),
            ).second
        second = result.second
        self.assertIs(second.opening, result.first.settlement.next_opening)
        self.assert_cash(second.opening.cash, '.005')
        self.assertEqual(second.bills_due_cents, 3_500_000)
        self.assertEqual(second.funding.quote.enhanced_senior_deduction, 6_000)
        self.assert_cash(second.funding.quote.missouri.tax.standard_deduction, '35737.6')
        self.assertEqual(second.funding.quote.cash_tax_due, 0)
        self.assertEqual(second.funding.quote.draws[1].accessible_balance, 50_000)
        self.assertEqual(second.funding.owner_draw_cents, (0, 3_500_000))
        self.assertGreater(Decimal(35_000), second.opening.cash + Decimal('34999.99'))
        self.assertEqual(second.next_opening.year, 2029)
        self.assertEqual(second.next_opening.owners, (
            MissouriOpeningOwner(1, 64, Decimal(0)), MissouriOpeningOwner(2, 65, Decimal(15_000)),
        ))
        self.assert_cash(second.next_opening.cash, '.005')
        self.assertEqual(second.next_opening.tax_payable, 0)
        self.assertEqual(second.next_opening.bills_payable, 0)
        self.assertEqual(both_seniors.funding.quote.enhanced_senior_deduction, 12_000)
        self.assert_cash(both_seniors.funding.quote.missouri.tax.standard_deduction, '37478.4')
        self.assertEqual(both_seniors.funding.owner_draw_cents, (0, 3_500_000))

    def test_requires_dated_owner_tax_and_healthcare_confirmations(self) -> None:
        """Refuse unknown or duplicate costs and any assumption based on age alone."""
        for changes, message in (
            ({'year': 2029}, '2028 transition'),
            ({'year_end_tax_ages_confirmed': False}, 'January 1'),
            ({'healthcare_outside_other_bills': False}, 'outside plan spending'),
            ({'owners': (self.joint_2028.owners[1],)}, 'filer order'),
            ({'owners': (self.single_2028.owners[0], self.single_2028.owners[0])}, 'filer order'),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                replace(self.single_2028, **changes)
        for cost in (None, True, Decimal('NaN'), Decimal('10.001'), Decimal('-1')):
            with self.subTest(cost=cost), self.assertRaisesRegex(ValueError, 'healthcare cash cost'):
                replace(self.single_2028.owners[0], cash_cost=cost)
        with TemporaryDirectory() as root:
            source = Path(root) / 'joint.xlsm'
            self.seeds().write(source, JOINT)
            with self.assertRaisesRegex(ValueError, 'exactly the owners turning 65'):
                wrong = tuple(replace(owner, confirmed_senior_deduction=owner.owner_number == 1)
                              for owner in self.joint_2028.owners)
                settle_missouri_ordered_age65(
                    source, self.forecast, self.joint_2027, replace(self.joint_2028, owners=wrong), access_2028=Decimal(0),
                )

    def test_refuses_retired_single_rmds_detailed_healthcare_and_overflow(self) -> None:
        """Reject cash years and model features outside the existing exact calculation."""
        with TemporaryDirectory() as root:
            folder = Path(root)
            cases = (
                ('retired', {'D10': 65}, self.single_2028, r'at least \$25,000'),
                ('claims', {'D43': 1_200}, self.single_2028, 'Set Medicare healthcare to zero'),
                ('detailed', {'D101': 1}, self.single_2028, 'Set Detailed healthcare to zero'),
                ('rmd', {'D67': 65}, self.single_2028, '2028 required distributions'),
                ('wide', {}, replace(self.single_2028, owners=(
                    replace(self.single_2028.owners[0], cash_cost=Decimal(75_000)),
                )), r'2028 exceeds the \$75,000'),
            )
            for name, changes, healthcare, pattern in cases:
                source = folder / f'{name}.xlsm'
                self.seeds().write(source, {**SINGLE, **changes})
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, pattern):
                    settle_missouri_ordered_age65(
                        source, self.forecast, self.single_2027, healthcare, access_2028=Decimal(0),
                    )
