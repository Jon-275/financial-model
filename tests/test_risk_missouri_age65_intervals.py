"""Verify the 2028 certificate against exact arithmetic and independent settlement."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_age65_intervals import MissouriAge65DrawCertificate, prepare_missouri_age65_draw_certificate
from missouri_ordered_age65 import settle_missouri_ordered_age65
from missouri_ordered_intervals import certify_ordered_intervals
import test_risk_missouri_ordered_age65 as fixtures
import test_risk_missouri_senior_owner as senior


def _cliff_margin(cents: int, bills: Decimal) -> Decimal:
    """Price a neighborhood of $50,000 from the published thresholds and named forecast."""
    draw = Decimal(cents).scaleb(-2)
    federal = (draw - Decimal('41737.60')) * Decimal('.10')
    deduction_rate = Decimal('.25') if cents <= 5_000_000 else Decimal('.15')
    missouri_taxable = draw - Decimal('35737.60') - federal * deduction_rate
    state = Decimal(271) + (missouri_taxable - Decimal(9737)) * Decimal('.047')
    return draw + Decimal('.005') - federal - state - bills


class MissouriAge65IntervalTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the approved first-age-65 owner facts and indexed 2028 table."""
        cls.fixtures = fixtures.MissouriOrderedAge65Tests
        cls.fixtures.setUpClass()

    def prepared_joint(self, root: Path, cap: Decimal) -> tuple[Path, MissouriAge65DrawCertificate]:
        """Prepare a working 2027 couple with fractional cash and one owned account in 2028."""
        case = self.fixtures
        source = root / 'joint-source.xlsm'
        case.seeds().write(source, {**fixtures.JOINT, 'E26': 70_000})
        receipt = prepare_missouri_age65_draw_certificate(
            source, case.forecast, case.joint_2027, case.joint_2028, access_2028=cap,
        )
        return source, receipt

    def test_reselects_spouse_draws_on_both_sides_of_the_deduction_cliff(self) -> None:
        """Change only non-healthcare spending and carry the real closing balance into 2029."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, certificate = self.prepared_joint(root, Decimal(60_000))
            digest = sha256(source.read_bytes()).hexdigest()
            self.assertEqual(digest, certificate.review.first.source_sha256)
            self.assertEqual(certificate.healthcare_cents, 200_000)
            self.assertEqual(certificate.capacity_cents, 6_000_000)
            self.assertEqual(certificate.spans[0][0], 0)
            self.assertEqual(certificate.spans[-1][1], 6_000_000)
            self.assertTrue(all(left[1] + 1 == right[0] for left, right in zip(certificate.spans, certificate.spans[1:])))
            self.assertIn((5_000_000, 5_000_000), certificate.spans)
            self.assertIn((5_000_001, 5_000_001), certificate.spans)
            self.assertLess(len(certificate.spans), 100)

            first_cost = Decimal('46699.77')
            earlier = certificate.settle(first_cost)
            later = certificate.settle(first_cost + Decimal('.01'))
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
            self.assertEqual(certificate.settle(Decimal(33_000)).next_opening, certificate.review.second.next_opening)
            self.assertIs(earlier.opening, certificate.review.first.settlement.next_opening)
            self.assertIs(later.opening, earlier.opening)
            self.assertAlmostEqual(earlier.opening.cash, Decimal('.005'), delta=Decimal('1e-8'))
            for cash_year, spending, expected in ((earlier, first_cost, 4_999_999), (later, first_cost + Decimal('.01'), 5_000_455)):
                bills = spending + Decimal(2_000)
                exhaustive = next(cents for cents in range(4_999_900, 5_001_000) if _cliff_margin(cents, bills) >= 0)
                self.assertEqual(exhaustive, expected)
                self.assertEqual(cash_year.bills_due_cents, int(bills.scaleb(2)))
                self.assertEqual(cash_year.funding.owner_draw_cents, (0, exhaustive))
                self.assertAlmostEqual(cash_year.funding.cash_margin, _cliff_margin(exhaustive, bills), delta=Decimal('1e-8'))
                self.assertEqual(cash_year.next_opening.owners[0].balance, 0)
                self.assertEqual(cash_year.next_opening.owners[1].balance, Decimal(70_000) - Decimal(exhaustive).scaleb(-2))
                self.assertEqual(cash_year.next_opening.bills_payable, 0)
                self.assertLess(cash_year.funding.candidates_checked, 100)
                changed = root / f'independent-{expected}.xlsm'
                case = self.fixtures
                case.seeds().write(changed, {**fixtures.JOINT, 'E26': 70_000, 'E37': float(spending)})
                independent = settle_missouri_ordered_age65(
                    changed, case.forecast, case.joint_2027, case.joint_2028, access_2028=Decimal(60_000),
                ).second
                self.assertEqual(cash_year.next_opening, independent.next_opening)
                self.assertEqual(cash_year.funding.owner_draw_cents, independent.funding.owner_draw_cents)
        self.assertGreater(_cliff_margin(5_000_000, Decimal('48699.77')), 0)
        self.assertLess(_cliff_margin(5_000_001, Decimal('48699.77')), 0)

    def test_least_unpaid_can_use_less_than_the_full_authorized_balance(self) -> None:
        """A clipped range straddles the tax cliff but has no fully funded draw."""
        with TemporaryDirectory() as directory:
            _, certificate = self.prepared_joint(Path(directory), Decimal('50000.01'))
            annual = certificate.settle(Decimal('46699.78'))
        self.assertEqual(certificate.capacity_cents, 5_000_001)
        self.assertFalse(annual.funding.funded)
        self.assertEqual(annual.funding.owner_draw_cents, (0, 5_000_000))
        self.assertAlmostEqual(annual.next_opening.bills_payable, Decimal('.00048'), delta=Decimal('1e-8'))
        self.assertGreater(_cliff_margin(5_000_000, Decimal('48699.78')), _cliff_margin(5_000_001, Decimal('48699.78')))

    def test_certifies_both_newly_eligible_joint_owners(self) -> None:
        """Keep both confirmations when a retiring couple still draws from only one account."""
        case = self.fixtures
        confirmed = replace(case.joint_2028, owners=(
            replace(case.joint_2028.owners[0], confirmed_senior_deduction=True), case.joint_2028.owners[1],
        ))
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'both-seniors.xlsm'
            case.seeds().write(source, {**fixtures.JOINT, 'E8': 63, 'E10': 65, 'E26': 70_000})
            receipt = prepare_missouri_age65_draw_certificate(
                source, case.forecast, replace(case.joint_2027, year_end_ages=(64, 64)), confirmed,
                access_2028=Decimal(60_000),
            )
        result = receipt.settle(Decimal(33_000))
        self.assertEqual(result.funding.quote.enhanced_senior_deduction, 12_000)
        self.assertEqual(result.funding.owner_draw_cents, (0, 3_500_000))
        self.assertEqual(result.next_opening, receipt.review.second.next_opening)

    def test_keeps_single_working_and_rejects_unconfirmed_or_wider_cases(self) -> None:
        """Exercise the zero-cap path and fail closed on eligibility, year, access and cash limits."""
        case = self.fixtures
        with TemporaryDirectory() as directory:
            root = Path(directory)
            single = root / 'single-source.xlsm'
            case.seeds().write(single, fixtures.SINGLE)
            certificate = prepare_missouri_age65_draw_certificate(
                single, case.forecast, case.single_2027, case.single_2028, access_2028=Decimal(0),
            )
            self.assertEqual(certificate.spans, ((0, 0),))
            self.assertEqual(certificate.settle(Decimal(26_000)).next_opening, certificate.review.second.next_opening)
            for amount in (Decimal('4.001'), Decimal('NaN'), Decimal('-1'), True):
                with self.subTest(amount=amount), self.assertRaisesRegex(ValueError, 'whole-cent spending'):
                    certificate.settle(amount)
            with self.assertRaisesRegex(ValueError, 'obligations'):
                certificate.settle(Decimal(75_000))
            with self.assertRaisesRegex(ValueError, 'exactly the owners turning 65'):
                invalid = replace(case.single_2028, owners=(
                    replace(case.single_2028.owners[0], confirmed_senior_deduction=False),
                ))
                prepare_missouri_age65_draw_certificate(
                    single, case.forecast, case.single_2027, invalid, access_2028=Decimal(0),
                )
            with self.assertRaisesRegex(ValueError, 'separate 2028 policy'):
                prepare_missouri_age65_draw_certificate(
                    single, case.forecast.state_chart, case.single_2027, case.single_2028, access_2028=Decimal(0),
                )
            retired = root / 'retired-single.xlsm'
            case.seeds().write(retired, {**fixtures.SINGLE, 'D10': 65})
            with self.assertRaisesRegex(ValueError, r'at least \$25,000'):
                prepare_missouri_age65_draw_certificate(
                    retired, case.forecast, case.single_2027, case.single_2028, access_2028=Decimal(0),
                )
            wide = root / 'wide-joint.xlsm'
            case.seeds().write(wide, {**fixtures.JOINT, 'E26': 80_000})
            with self.assertRaisesRegex(ValueError, 'full authorized draw and carried cash'):
                prepare_missouri_age65_draw_certificate(
                    wide, case.forecast, case.joint_2027, case.joint_2028, access_2028=Decimal(75_000),
                )
        self.assertEqual(certificate.settle(Decimal(26_000)).funding.owner_draw_cents, (0,))
        senior.MissouriSeniorOwnerTests.setUpClass()
        with self.assertRaisesRegex(ValueError, 'explicitly confirm each eligible senior'):
            certify_ordered_intervals(case.forecast, senior.MissouriSeniorOwnerTests.tables, certificate.review.second, 0)
