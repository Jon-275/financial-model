"""Verify the later Missouri Single IRA lifecycle and dated pension brackets."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from itertools import islice
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import input_order
import test_risk_missouri_aged_horizon as aged_fixtures
import test_risk_missouri_market_path as source_cases
from missouri_age65_binding import read_shared_age65_layout
from missouri_age65_followup_workbook import build_missouri_shared_aged_horizon_donor
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_later_ira import (
    MissouriLaterCashInputs, continue_missouri_later_single,
    continue_missouri_later_single_stress,
)
from missouri_market_path import MissouriMarketCase, MissouriMarketPath, MissouriMarketYear, prepare_missouri_market_case
from missouri_market_trials import prepare_missouri_market_trials
from missouri_retirement_batch import expected_missouri_retirement_batch
from missouri_retirement_medical import MissouriRetirementMedical
from risk_engine.missouri_tax_forecast import MissouriLaterSinglePolicy
from test_risk_missouri_reusable_trial import prepare_case
from test_risk_ordered_state_catalog_preflight import build
from xlsx_values import write_values


_DONORS = environ.get('PLANNER_MISSOURI_AGED_HORIZON_DONORS')
_PAIR_DONORS = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')


def prepare_single_path(
    directory: Path, donor: Path,
) -> tuple[Path, MissouriMarketCase, MissouriMarketPath, tuple[MissouriLaterCashInputs, ...]]:
    """Create the fictional worker and source-bound retirement years."""
    fixture = source_cases.MissouriMarketPathTests()
    fixture.setUpClass()
    inputs, forecast = fixture.fixtures, fixture.dated.cases
    source = directory / 'single.xlsx'
    write_values(donor, source, {input_order.SHEET: {input_order.ENTRIES['D26']: 125_000}})
    layout = read_shared_age65_layout(source)
    certificate = prepare_missouri_age65_draw_certificate(
        source, forecast.policy.prior, inputs.single_2027, inputs.single_2028,
        access_2028=Decimal(0), expected_layout=layout,
    )
    first_aged = replace(forecast.joint_2029, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
    aged = tuple(replace(row, year_end_ages=(67+i,), healthcare_by_owner=(Decimal(1600+i*200),), access=Decimal(0))
                 for i, row in enumerate(fixture.dated.joint_years))
    case = prepare_missouri_market_case(source, certificate, forecast.policy, first_aged, aged,
                                        access_2029=Decimal(0))
    original = MissouriMarketPath(case.identity, tuple(
        MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032)
    ))
    years = tuple(MissouriLaterCashInputs(
        rates=MissouriMarketYear(year, Decimal(0), Decimal('.01')),
        policy=MissouriLaterSinglePolicy(state_chart=forecast.policy.state_chart, year=year, birth_year=1963,
                                        federal_source_year=2027, federal_index=Decimal('1.14')),
        medical=(MissouriRetirementMedical(owner_number=1, year=year, coverage_months=12, evidence_id='Fictional',
                                        premium=Decimal(1400), irmaa=Decimal(0), other_healthcare=Decimal(100)),),
        living_budget=Decimal(1000 if year == 2038 else 3500), requested_access=Decimal(60000),
        no_new_income_or_accounts=True,
    ) for year in range(2032, 2069))
    return source, case, original, years


def build_fictional_single_donors(root: Path, *, with_aged: bool = True) -> tuple[Path, Path]:
    """Compile the checked-in exact fictional Single inputs and original dated donor."""
    base = build(root / 'compiled', '--test-ordered-five-state-receipt-preflight')
    source, donor = root / 'single-source.xlsx', root / 'single-aged.xlsx'
    values = {**aged_fixtures.SINGLE_INPUTS, 'D14': 0}
    write_values(base, source, {
        input_order.SHEET: input_order.fixture_entries(values),
        'Asset_Allocation': {f'B{row}': 0 for row in range(6, 11)},
    })
    if with_aged:
        examples = aged_fixtures.MissouriAgedHorizonTests
        examples.setUpClass()
        first = examples.ex
        build_missouri_shared_aged_horizon_donor(
            source, donor, examples.cases.policy, first.single_2027, first.single_2028,
            examples.single_2029, examples.single_years, access_2028=Decimal(0), access_2029=Decimal(0),
        )
    return source, donor


class MissouriLaterSingleTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Generate checked-in fictional inputs when an explicit archived source is unavailable."""
        if _DONORS and _PAIR_DONORS:
            return
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.generated_source, cls.generated_donor = build_fictional_single_donors(
            Path(temporary.name), with_aged=not _PAIR_DONORS,
        )

    def test_all_named_stresses_use_the_actual_single_retirement_cash(self) -> None:
        """Carry both account states and preserve the named Medicare floors and ages."""
        if _PAIR_DONORS:
            donors = Path(_PAIR_DONORS)
            source, donor = (donors / f'single-{kind}.xlsx' for kind in ('source', 'aged'))
        else:
            source, donor = self.generated_source, self.generated_donor
        case = prepare_case(source, single=True)
        fixed = prepare_missouri_fixed_batch(
            source, donor, case, (17,), MissouriFixedTrialControls(2026, Decimal(0), False),
            approved_aged_sha256=sha256(donor.read_bytes()).hexdigest(),
        )
        request = prepare_missouri_market_trials(source, fixed, (2206, 2207), confirm_gross_healthcare=True)
        annual = tuple(MissouriLaterCashInputs(
            rates=MissouriMarketYear(year, Decimal(0), Decimal(0)),
            policy=MissouriLaterSinglePolicy(state_chart=case._periods[-1].policy.state_chart, year=year,
                                            birth_year=1963, federal_source_year=2027, federal_index=Decimal('1.14')),
            medical=(MissouriRetirementMedical(owner_number=1, year=year, coverage_months=12, evidence_id='Fictional',
                                            premium=Decimal(1400), irmaa=Decimal(0), other_healthcare=Decimal(100)),),
            living_budget=Decimal(500), requested_access=Decimal(60000), no_new_income_or_accounts=True,
        ) for year in range(2032, 2069))
        results = {}
        for code in (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208)):
            with self.subTest(code=code):
                path = continue_missouri_later_single_stress(source, request, annual, trial_id=code, plan_end_age=98)
                self.assertTrue(all(prior.closing == current.opening for prior, current in zip(path, path[1:])))
                final_age = {2203: 100, 2204: 105, 2205: 105}.get(code, 98)
                self.assertEqual(path[-1].closing.owners[0].age, final_age)
                results[code] = path
        self.assertGreater(results[2207][-1].closing.bills_payable, results[2206][-1].closing.bills_payable)
        self.assertEqual(results[2207][0].closing.bills_payable - results[2206][0].closing.bills_payable, 7000)
        self.assertEqual(tuple(row.rates for row in results[2001]), tuple(row.rates for row in results[2101]))

        with self.subTest(batch='shared paired and stress results'):
            batch = tuple(expected_missouri_retirement_batch(source, request, annual, pairs=2, end_age=98))
            self.assertEqual(tuple(row.trial_id for row in batch[:4]), (1, 1001, 2, 1002))
            self.assertEqual(len(batch), 37)
            self.assertEqual(batch[0].words, batch[1].words)
            self.assertNotEqual(batch[0].words, batch[2].words)
            self.assertTrue(all(len(row.words) == 6 * (5 + len(row.later)) for row in batch[:4]))
            self.assertEqual({row.trial_id: row.later for row in batch[4:]}, results)
            for row in batch:
                self.assertEqual(row.early.result.years[-1].closing, row.later[0].opening)
                self.assertEqual(row.final_ira, sum(owner.balance for owner in row.later[-1].closing.owners))

        with self.subTest(batch='nonzero sampled rates across retirement'):
            varied_controls = MissouriFixedTrialControls(2028, Decimal(1), True)
            varied_fixed = prepare_missouri_fixed_batch(
                source, donor, case, (2,), varied_controls, approved_aged_sha256=sha256(donor.read_bytes()).hexdigest(),
            )
            varied = prepare_missouri_market_trials(source, varied_fixed, (2206, 2207), confirm_gross_healthcare=True)
            priced = expected_missouri_retirement_batch(source, varied, annual, pairs=2, end_age=74)
            primary, flexible = islice(priced, 2, 4)
            self.assertEqual((primary.trial_id, flexible.trial_id), (2, 1002))
            self.assertEqual(primary.early.witness.path, flexible.early.witness.path)
            self.assertEqual(primary.words, flexible.words)
            actual = (*primary.early.witness.path.years, *(row.rates for row in primary.later))
            self.assertEqual(tuple(row.rates for row in primary.later), tuple(row.rates for row in flexible.later))
            # Independently recalculated Calc Market_Paths!AB/F and Random_Numbers!H.
            # The named Single worksheet used seed 2028, return variation 1, and sampled inflation.
            # Its only calibration edit extended the original market row limit through age 74.
            for date, traditional, inflation, words in (
                (2031, '-.179285334071', '-.014100796578',
                 (1656258456, 2028711852, 9515272, 2120308167, 1900707036, 3614179640)),
                (2032, '-.032211937859', '.014613852632',
                 (2316160727, 1267089785, 2127335652, 2224467168, 1055519421, 1008425408)),
                (2033, '-.009858556520', '.006161097176',
                 (3756020951, 2857354379, 820355523, 664397014, 875074840, 4261151464)),
                (2037, '.156280667847', '-.017880104930',
                 (543539318, 3949160110, 1418729824, 1029898954, 1925849628, 2750443339)),
            ):
                offset = date - 2027
                self.assertEqual(actual[offset], MissouriMarketYear(date, Decimal(traditional), Decimal(inflation)))
                self.assertEqual(primary.words[offset * 6:(offset + 1) * 6], words)

        with self.assertRaisesRegex(ValueError, 'every later Missouri fiscal year'):
            continue_missouri_later_single_stress(source, request, annual[:-1], trial_id=2204, plan_end_age=98)

    def test_full_source_bound_cash_through_age_105(self) -> None:
        """Carry precise cash, the first required withdrawal and the later shortfall."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            donor = Path(_DONORS) / 'single-source.xlsx' if _DONORS else self.generated_source
            source, case, original, years = prepare_single_path(root, donor)
            rows = continue_missouri_later_single(source, case, original, years, baseline_inflation=Fraction(0))
            changed = replace(years[0], policy=replace(years[0].policy, birth_year=1964))
            with self.assertRaisesRegex(ValueError, 'birth year'):
                continue_missouri_later_single(source, case, original, (changed,), baseline_inflation=Fraction(0))
        self.assertEqual(len(rows), 37)
        before, first, after = rows[5:8]
        self.assertEqual(first.lookback_magi, Decimal('5178.54'))
        self.assertEqual(before.distribution.minimum_draw_cents, 0)
        self.assertEqual(first.distribution.prior_balance, before.closing.owners[0].balance)
        self.assertEqual((first.distribution.age, first.distribution.divisor), (75, Decimal('24.6')))
        self.assertEqual(first.distribution.minimum_draw_cents, 367157)
        self.assertIsNotNone(first.taxable_settlement)
        assert first.taxable_settlement is not None
        self.assertEqual(first.taxable_settlement.settlement.funding.owner_draw_cents, (367157,))
        self.assertEqual(first.closing.owners[0].balance, Decimal('86648.87'))
        self.assertEqual(after.distribution.prior_balance, first.closing.owners[0].balance)
        self.assertEqual((rows[-1].closing.owners[0].age, rows[-1].closing.owners[0].balance), (105, 0))
        self.assertAlmostEqual(rows[-1].closing.bills_payable, Decimal('89086.41389'), places=8)
