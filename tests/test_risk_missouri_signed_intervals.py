"""Verify the private signed-gain certificate and its common funding handoff."""

from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction as F
from itertools import pairwise
from unittest import TestCase
from unittest.mock import patch

from risk_engine import missouri_signed_intervals as intervals
from risk_engine.missouri_editable_affine import AffineDollars
from risk_engine.missouri_signed_quote import MissouriSignedGainPolicy
import test_risk_missouri_signed_quote as fixtures


class MissouriSignedIntervalsTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the dated shared federal rates and verified synthetic positions."""
        cls.fixture = fixtures.MissouriSignedQuoteTests()
        cls.fixture.setUpClass()

    def single(self, income: str, value: str = '10000', basis: str = '7500') -> MissouriSignedGainPolicy:
        """Build the approved private Single quote domain."""
        return MissouriSignedGainPolicy(self.fixture.case((income,), ((value, basis),)), self.fixture.single_year)

    def test_certifies_whole_grid_and_exact_federal_crossovers(self) -> None:
        """Keep every federal boundary even when only the neighboring slope changes."""
        for policy, checkpoints in (
            (self.single('66400'), (500000,)),
            (self.single('67650'), (557143,)),
            (self.single('45000', basis='14000'), (750000,)),
        ):
            with self.subTest(income=policy.case.owners[0].ordinary_income):
                certificate = intervals.certify_signed_gain_tax(policy)
                spans = certificate.segments
                self.assertEqual((spans[0].start, spans[-1].stop), (0, 1000001))
                self.assertTrue(all(a.stop == b.start for a, b in pairwise(spans)))
                self.assertTrue(set(checkpoints) <= {span.start for span in spans})
                for span in spans:
                    for cent in (span.start, (span.start + span.stop - 1) // 2, span.stop - 1):
                        actual = policy.quote(D(f'{cent}e-2'))
                        self.assertEqual((span.federal_tax.at(cent), span.state_tax.at(cent)),
                                         (F(actual.federal_tax), F(actual.state_tax)))

    def test_selects_each_frozen_single_witness_and_its_exact_predecessor(self) -> None:
        """Ask the common selector to price the entire permitted withdrawal domain."""
        examples = (
            ('45000', '46000', '10000', '7500', '5263.13', '5263.12', True, '.005'),
            ('66400', '66400', '10000', '7500', '7943.23', '7943.22', True, '.00199143125'),
            ('67650', '67650', '10000', '7500', '8352.34', '8352.33', True, '.0078998875'),
            ('50500', '46650', '10000', '14000', '1250', '1249.99', True, '8.925'),
            ('45000', '50500', '10000', '14000', '9266.36', '9266.35', True, '.005'),
            ('45000', '51300', '10000.005', '14000.007', '10000.005', '0', False, '-66.35'),
        )
        for income, bills, value, basis, requested, prior, funded, margin in examples:
            with self.subTest(income=income, bills=bills):
                result = intervals.select_signed_gain_draw(self.single(income, value, basis), D(income), D(bills))
                self.assertEqual((result.requested, result.previous, result.funded, result.margin),
                                 (D(requested), D(prior), funded, D(margin)))

    def test_exhaustive_small_grid_keeps_the_missouri_rounded_chart_jump(self) -> None:
        """Compare every cent against an independent rational formula at a tax discontinuity."""
        policy = self.single('22365.82', '1', '1.4')
        income, bills = F('22365.82'), F('21685.275')
        certificate = intervals.certify_signed_gain_tax(policy)
        self.assertIn(5, {span.start for span in certificate.segments})
        margins = {}
        for cent in range(101):
            draw = F(cent, 100)
            ordinary_taxable = income - F('.4') * draw - 16600
            federal = ordinary_taxable / 10
            state_taxable = ordinary_taxable * F('.965')
            state = (F(104) + (state_taxable - 5564) * F('.035') if state_taxable > 5564
                     else F(63) + (state_taxable - 4173) * F('.03'))
            segment = next(span for span in certificate.segments if span.start <= cent < span.stop)
            self.assertEqual((segment.federal_tax.at(cent), segment.state_tax.at(cent)), (federal, state))
            margins[cent] = income + draw - bills - federal - state
        self.assertEqual(next(cent for cent, margin in margins.items() if margin >= 0), 4)
        self.assertLess(margins[5], 0)
        result = intervals.select_signed_gain_draw(policy, D('22365.82'), D('21685.275'))
        self.assertEqual((result.requested, result.previous, result.funded), (D('.04'), D('.03'), True))
        self.assertEqual(F(result.margin), margins[4])
        short = self.single('22365.82', '.07', '.098')
        best = max(range(8), key=lambda cent: (margins[cent], -cent))
        result = intervals.select_signed_gain_draw(short, D('22365.82'), D('21685.95'))
        self.assertFalse(result.funded)
        self.assertEqual(F(result.requested), F(best, 100))
        self.assertEqual(F(result.margin), margins[best] - (F('21685.95') - bills))

    def test_fractional_joint_endpoint_is_an_actual_candidate_in_both_owner_orders(self) -> None:
        """Check exact opening ownership independently of the neighboring cent grid."""
        balances = (('6004.005', '4503.00375'), ('6000.005', '4800.004'))
        for first, boundary in ((1, D('6004.005')), (2, D('6000.005'))):
            with self.subTest(first=first):
                case = self.fixture.case(('45000', '15000'), balances, first=first)
                policy = MissouriSignedGainPolicy(case, self.fixture.joint_year)
                certificate = intervals.certify_signed_gain_tax(policy)
                self.assertEqual(certificate.fractional_endpoints, (boundary,))
                self.assertEqual(certificate.fractional_quotes, ((boundary, policy.quote(boundary)),))
                self.assertIn(int(boundary * 100) + 1, {span.start for span in certificate.segments})
                result = intervals.select_signed_gain_draw(policy, D(60000), D(60000) + boundary - D('3587.9746'))
                self.assertEqual((result.requested, result.previous, result.funded, result.margin),
                                 (boundary, boundary - D('.005'), True, D(0)))
                self.assertEqual(result.quote.sales[first - 1].basis_removed, case.ownership.accounts[first - 1].basis)
                regular = intervals.select_signed_gain_draw(policy, D(60000), D(63000))
                self.assertEqual((regular.requested, regular.previous, regular.margin),
                                 (D('6587.98'), D('6587.97'), D('.0054')))

    def test_prices_both_fractional_boundaries_when_they_share_one_cent(self) -> None:
        """Keep sequential owner and pooled exhaustion as distinct legal amounts."""
        positions = (('.005', '.00375'), ('.003', '.0024'))
        policy = MissouriSignedGainPolicy(self.fixture.case(('45000', '15000'), positions), self.fixture.joint_year)
        certificate = intervals.certify_signed_gain_tax(policy)
        self.assertEqual(certificate.fractional_endpoints, (D('.005'), D('.008')))
        self.assertEqual(tuple(sum(sale.proceeds for sale in quote.sales) for _, quote in certificate.fractional_quotes),
                         (D('.005'), D('.008')))
        result = intervals.select_signed_gain_draw(policy, D(60000), D('56412.0334'))
        self.assertEqual((result.requested, result.previous, result.funded, result.margin),
                         (D('.008'), D('.005'), True, D(0)))

    def test_refuses_gap_or_a_changed_tax_coefficient(self) -> None:
        """A bad proof cannot be used as a pruning hint."""
        policy = self.single('67650')
        certificate = intervals.certify_signed_gain_tax(policy)
        first, *rest = certificate.segments
        for invalid, reason in (
            (replace(first, stop=first.stop - 1), 'cover every whole cent'),
            (replace(first, federal_tax=first.federal_tax + AffineDollars(D('.01'), 0)), 'differs from the point quote'),
        ):
            with self.subTest(reason=reason):
                with patch.object(intervals, '_tax_segments', return_value=(invalid, *rest)):
                    with self.assertRaisesRegex(ValueError, reason):
                        intervals.select_signed_gain_draw(policy, D(67650), D(67650))

    def test_rejects_an_interval_outside_the_verified_tax_domain(self) -> None:
        """An inconsistent sale segment must fail before pricing an invalid federal bracket."""
        joint = self.fixture.case(('45000', '15000'), (('100', '75'), ('100', '75')))
        for policy, gains, reason in (
            (self.single('16600.01'), (AffineDollars(0, D('-.02')),), 'positive taxable ordinary income'),
            (MissouriSignedGainPolicy(joint, self.fixture.joint_year),
             (AffineDollars(0, D('-.01')), AffineDollars(0, 0)), 'excludes losses for Joint'),
        ):
            with self.subTest(reason=reason), patch.object(intervals, '_sales_gain_ranges', return_value=[(0, 2, gains)]):
                with self.assertRaisesRegex(ValueError, reason):
                    list(intervals._federal_intervals(policy, 2))
