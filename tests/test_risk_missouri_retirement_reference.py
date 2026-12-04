"""Build dated fictional Missouri inputs for checked-in retirement tests."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_later_ira import MissouriLaterCashInputs
from missouri_market_path import MissouriMarketCase, MissouriMarketYear
from missouri_market_trials import MissouriMarketTrials, prepare_missouri_market_trials
from missouri_retirement_batch import expected_missouri_retirement_batch
from risk_engine.missouri_tax_forecast import (
    Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriLaterJointPolicy, MissouriLaterSinglePolicy,
)
from test_risk_missouri_2032_joint import expectations
from test_risk_missouri_post_depletion import annual
from test_risk_missouri_reusable_trial import prepare_case
from test_risk_missouri_workbook_capture import fictional_named_request


_STRESSES = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))


def prepare_retirement_test_case(
    donor_dir: Path, *, single: bool = False,
    controls: MissouriFixedTrialControls = MissouriFixedTrialControls(2028, Decimal(1), True),
    files: tuple[Path, Path] | None = None,
) -> tuple[Path, MissouriMarketTrials, tuple[MissouriLaterCashInputs, ...]]:
    """Build the same independent filing policy for either desktop oracle."""
    profile = 'single' if single else 'zero'
    source, donor = files or tuple(donor_dir / f'{profile}-{kind}.xlsx' for kind in ('source', 'aged'))
    case = prepare_case(source, single=single)
    fixed = prepare_missouri_fixed_batch(
        source, donor, case, (1, 2), controls,
        approved_aged_sha256=sha256(donor.read_bytes()).hexdigest(),
    )
    request = prepare_missouri_market_trials(
        source, fixed, _STRESSES, confirm_gross_healthcare=True, retirement=True,
    )
    return source, request, retirement_years(case, single=single)


def retirement_years(case: MissouriMarketCase, *, single: bool) -> tuple[MissouriLaterCashInputs, ...]:
    """Use the reviewed dated fictional policies in both strict and earlier layouts."""
    chart = case._periods[-1].policy.state_chart
    last_year = 2068 if single else 2069

    def policy(year: int) -> Missouri2032JointPolicy | Missouri2033JointPolicy | MissouriLaterJointPolicy | MissouriLaterSinglePolicy:
        """Use the actual reviewed subject, nominal year and projected bracket index."""
        if single:
            return MissouriLaterSinglePolicy(state_chart=chart, year=year, birth_year=1963, federal_source_year=2027,
                                            federal_index=Decimal('1.14'))
        if year == 2032:
            return expectations(case)[1]
        if year == 2033:
            return Missouri2033JointPolicy(state_chart=chart, federal_source_year=2027, federal_index=Decimal('1.14'))
        return MissouriLaterJointPolicy(state_chart=chart, year=year, federal_source_year=2027,
                                        federal_index=Decimal('1.14'))

    return tuple(MissouriLaterCashInputs(
        rates=MissouriMarketYear(year, Decimal(0), Decimal(0)),
        policy=policy(year),
        medical=tuple(replace(owner, year=year) for owner in annual(2033).medical[:1 if single else 2]),
        living_budget=Decimal(10000 if year == 2032 else 1000), requested_access=Decimal(60000),
        no_new_income_or_accounts=True,
    ) for year in range(2032, last_year + 1))


class MissouriRetirementReferenceTests(TestCase):
    def test_fresh_joint_reference_prices_late_carry_and_matched_streams(self) -> None:
        """Price one sampled pair and the longevity stress from checked-in Joint inputs."""
        controls = MissouriFixedTrialControls(2028, Decimal(1), True)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, donor, _ = fictional_named_request(root, controls=controls, retirement_budget=33_000)
            _, request, years = prepare_retirement_test_case(root, files=(source, donor), controls=controls)
            outcomes = tuple(expected_missouri_retirement_batch(source, request, years, pairs=1, end_age=75))
            self.assertEqual(len(outcomes), 35)
            fixed, flexible = outcomes[:2]
            self.assertEqual((fixed.trial_id, flexible.trial_id), (1, 1001))
            self.assertEqual(fixed.words, flexible.words)
            self.assertEqual(
                tuple(row.rates for row in fixed.later), tuple(row.rates for row in flexible.later),
            )
            self.assertEqual(fixed.early.result.years[-1].closing, fixed.later[0].opening)
            longevity = next(outcome for outcome in outcomes if outcome.trial_id == 2204)
            self.assertEqual(longevity.later[-1].closing.owners[0].age, 105)
