"""Verify a private, contiguous ordered Missouri calendar using pinned five-year cases."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_ordered_horizon import prepare_missouri_ordered_horizon
from risk_engine.missouri_tax_forecast import MissouriForecastCalendar, MissouriIndexedYearPolicy
import test_risk_missouri_ordered_inputs as ordered


FIXTURES = Path(__file__).with_name('fixtures') / 'missouri_ordered_horizon.json'


class MissouriOrderedHorizonTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Bind the fictional calendar to the verified typed state table."""
        cls.data = json.loads(FIXTURES.read_text(encoding='utf-8'))
        cls.seeds = ordered.MissouriOrderedInputTests
        cls.seeds.setUpClass()
        cls.chart = replace(cls.seeds.policy, assumed_october_2025_cpi=Decimal(cls.data['october_2025_cpi_u']))
        cls.policies = tuple(MissouriIndexedYearPolicy(
            state_chart=cls.chart, year=int(year), federal_source_year=cls.data['federal_source_year'],
            federal_index=Decimal(index),
        ) for year, index in cls.data['cumulative_indices'].items())
        cls.calendar = MissouriForecastCalendar(state_chart=cls.chart, forecast_years=cls.policies)
        cls.limits = {int(year): Decimal(amount) for year, amount in cls.data['future_access_limits'].items()}

    def test_rejects_source_year_gap_and_rebasing(self) -> None:
        """Fail closed for unsupported federal and state sources or calendar sequences."""
        later = self.policies[-1]
        with self.assertRaisesRegex(ValueError, 'published 2027 source year'):
            replace(later, federal_source_year=2029)
        with self.assertRaisesRegex(ValueError, 'same nominal 2027'):
            changed = replace(later, state_chart=replace(self.chart, assumed_october_2025_cpi=Decimal('325.100')))
            replace(self.calendar, forecast_years=(*self.policies[:-1], changed))
        for policies in (self.policies[1:], (self.policies[0], self.policies[0], *self.policies[2:]),
                         (self.policies[0], self.policies[2], self.policies[3])):
            with self.subTest(policies=policies), self.assertRaisesRegex(ValueError, 'no gaps or duplicates'):
                replace(self.calendar, forecast_years=policies)
        with self.assertRaisesRegex(ValueError, 'stay flat or increase'):
            replace(self.calendar, forecast_years=(*self.policies[:-1], replace(later, federal_index=Decimal('1.06'))))

    def test_validates_every_year_and_refuses_unpriced_facts(self) -> None:
        """Require reviewed ages, cent-sized thresholds and dated access through the final year."""
        facts = replace(self.seeds.single, year_end_ages=(60,), accessible_traditional=Decimal(70_000))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.xlsm'
            self.seeds().write(source, {**ordered._SINGLE, **self.data['single']['edits']})
            for limits in ({year: cap for year, cap in self.limits.items() if year != 2030},
                           {**self.limits, 2032: Decimal(0)}):
                with self.assertRaisesRegex(ValueError, 'every forecast year'):
                    prepare_missouri_ordered_horizon(source, self.calendar, facts, access_limits=limits)
            with self.assertRaisesRegex(ValueError, 'ages 60 to 64'):
                prepare_missouri_ordered_horizon(
                    source, self.calendar, replace(facts, year_end_ages=(61,)), access_limits=self.limits,
                )
            uneven = replace(self.policies[-1], federal_index=Decimal('1.099'))
            with self.assertRaisesRegex(ValueError, '2031 federal index.*whole cents'):
                prepare_missouri_ordered_horizon(
                    source, replace(self.calendar, forecast_years=(*self.policies[:-1], uneven)),
                    facts, access_limits=self.limits,
                )
            unsupported = root / 'unsupported.xlsm'
            self.seeds().write(unsupported, {**ordered._SINGLE, **self.data['single']['edits'], 'D52': 1})
            with self.assertRaisesRegex(ValueError, 'Other income'):
                prepare_missouri_ordered_horizon(unsupported, self.calendar, facts, access_limits=self.limits)

    def test_single_horizon_uses_dated_bills_and_actual_access_on_each_opening(self) -> None:
        """Match hand-priced balances through 2031 after the account is depleted."""
        sample = self.data['single']
        facts = replace(self.seeds.single, year_end_ages=(60,), accessible_traditional=Decimal(70_000))
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'single.xlsm'
            self.seeds().write(source, {**ordered._SINGLE, **sample['edits']})
            digest = sha256(source.read_bytes()).hexdigest()
            horizon = prepare_missouri_ordered_horizon(source, self.calendar, facts, access_limits=self.limits)
            self.assertEqual(horizon.source_sha256, digest)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
        self.assertEqual(tuple(row.year for row in horizon.years), (2027, 2028, 2029, 2030, 2031))
        self.assertEqual(tuple(row.budget_cell for row in horizon.years), ('D32',) * 5)
        self.assertEqual([row.settlement.funding.owner_draw_cents[0] for row in horizon.years], sample['draws'])
        self.assertEqual([row.settlement.next_opening.owners[0].balance for row in horizon.years],
                         list(map(Decimal, sample['closing_balances'])))
        self.assertEqual([row.settlement.next_opening.bills_payable for row in horizon.years],
                         list(map(Decimal, sample['closing_bills'])))
        self.assertEqual(horizon.physical_entries['D32'], 16_000)
        last = horizon.years[-1]
        self.assertEqual(last.certified_intervals[-1][1], 7_000_000)
        self.assertEqual(last.settlement.funding.quote.draws[0].accessible_balance, 5_900)
        self.assertEqual(last.settlement.next_opening.year, 2032)

    def test_joint_horizon_carries_actual_cash_and_spouse_balance_into_retirement(self) -> None:
        """Verify yearly provenance and cash closure while keeping the spouse's account separate."""
        sample = self.data['joint']
        facts = replace(self.seeds.joint, year_end_ages=(60, 60))
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'joint.xlsm'
            self.seeds().write(source, {**ordered._JOINT, **sample['edits']})
            horizon = prepare_missouri_ordered_horizon(source, self.calendar, facts, access_limits=self.limits)
        self.assertEqual(horizon.traditional_owner, 2)
        self.assertEqual(tuple(row.budget_cell for row in horizon.years), ('E31', 'E31', 'E31', 'E32', 'E32'))
        self.assertEqual(tuple(row.federal_published for row in horizon.years), (True, False, False, False, False))
        for previous, current in zip(horizon.years, horizon.years[1:]):
            self.assertIs(current.settlement.opening, previous.settlement.next_opening)
        for position, row in enumerate(horizon.years):
            close = row.settlement.next_opening
            self.assertEqual(row.settlement.funding.owner_draw_cents, (0, sample['spouse_draws'][position]))
            self.assertEqual(tuple(owner.balance for owner in close.owners), (0, Decimal(sample['spouse_closing_balances'][position])))
            self.assertAlmostEqual(close.cash, Decimal(sample['closing_cash'][position]), delta=Decimal('1e-8'))
            self.assertAlmostEqual(close.bills_payable, Decimal(sample['closing_bills'][position]), delta=Decimal('1e-8'))
            self.assertEqual(close.tax_payable, 0)
            self.assertEqual((row.federal_source_year, row.state_chart_year, row.state_rate_source_year,
                              row.state_limits_basis_year), (2027, 2027, 2026, 2026))
            self.assertEqual(row.settlement.funding.quote.missouri.tax_year, row.year)

    def test_later_calendar_reprices_federal_tax_and_carries_earlier_bills(self) -> None:
        """Exercise both late-year federal indices and preexisting unpaid bills."""
        single = self.data['single']
        joint = self.data['joint']
        with TemporaryDirectory() as directory:
            root = Path(directory)
            single_source = root / 'no-2030-access.xlsm'
            self.seeds().write(single_source, {**ordered._SINGLE, **single['edits']})
            single_facts = replace(self.seeds.single, year_end_ages=(60,), accessible_traditional=Decimal(70_000))
            single_horizon = prepare_missouri_ordered_horizon(
                single_source, self.calendar, single_facts, access_limits={**self.limits, 2030: Decimal(0)},
            )
            joint_source = root / 'working-joint.xlsm'
            self.seeds().write(joint_source, {**ordered._JOINT, **joint['edits'], 'E10': 65})
            joint_horizon = prepare_missouri_ordered_horizon(
                joint_source, self.calendar, replace(self.seeds.joint, year_end_ages=(60, 60)), access_limits=self.limits,
            )
        before, after = (row.settlement for row in single_horizon.years[-2:])
        expected = single['unfunded_2030']
        self.assertEqual(before.next_opening.bills_payable, Decimal(expected['closing_bills']))
        self.assertIs(after.opening, before.next_opening)
        self.assertEqual(after.funding.owner_draw_cents, (expected['following_draw_cents'],))
        self.assertEqual(after.current_tax_paid, Decimal(expected['following_federal_tax']))
        self.assertEqual(after.next_opening.bills_payable, Decimal(expected['closing_2031_bills']))
        forecast_tax = [Decimal(str(row.settlement.funding.quote.federal.federal_ordinary))
                        for row in joint_horizon.years]
        expected_tax = list(map(Decimal, joint['federal_tax_when_working_all_years']))
        for actual, expected in zip(forecast_tax, expected_tax, strict=True):
            self.assertAlmostEqual(actual, expected, delta=Decimal('1e-8'))
