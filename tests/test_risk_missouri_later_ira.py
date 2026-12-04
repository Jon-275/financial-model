"""Follow funded and depleted Missouri cash from 2033 through primary age 105."""

from dataclasses import replace
from decimal import Decimal as D, ROUND_HALF_UP
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_2033_joint import Missouri2033JointSettlement, settle_missouri_2033_joint
from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_later_ira import MissouriLaterCashInputs, continue_missouri_later_ira, continue_missouri_later_joint_stress
from missouri_market_path import MissouriMarketCase, MissouriMarketClose, MissouriMarketYear
from missouri_market_trials import prepare_missouri_market_trials
from missouri_retirement_batch import expected_missouri_retirement_batch
from risk_engine.missouri_tax_forecast import Missouri2033JointPolicy, MissouriLaterJointPolicy
import test_risk_missouri_2033_joint as fixtures
from test_risk_missouri_workbook_capture import fictional_named_request
from xlsx_values import write_values


def prepare_later_path(
    root: Path,
) -> tuple[Path, MissouriMarketCase, Missouri2033JointSettlement, tuple[MissouriLaterCashInputs, ...]]:
    """Prepare the approved longer fictional source with an actual retained IRA."""
    source = root / 'retained-long-horizon.xlsx'
    write_values(Path(str(fixtures._SOURCES)) / 'zero-source.xlsx', source,
                 {input_order.SHEET: {input_order.ENTRIES['E26']: 400_000}})
    case = fixtures.prepare_case(source)
    history, earlier, facts32 = fixtures.expectations(case, living=D('10000'))
    later = Missouri2033JointPolicy(
        state_chart=earlier.state_chart, federal_source_year=2027, federal_index=D('1.14'),
    )
    magi = D(str(history.years[-1].settlement.funding.quote.federal.agi))
    prefix = settle_missouri_2033_joint(source, case, earlier, facts32, later, fixtures.dated(magi, D('50000')))
    inputs = tuple(MissouriLaterCashInputs(
        rates=MissouriMarketYear(year, D(0), D('.01')),
        policy=MissouriLaterJointPolicy(state_chart=later.state_chart, year=year, federal_source_year=2027,
                                        federal_index=D('1.14')),
        medical=(tuple(replace(row, premium=D(500), other_healthcare=D(1000)) for row in fixtures.medical(year))
                 if year == 2038 else fixtures.medical(year)),
        living_budget=D(0 if year == 2038 else 2000), requested_access=D(60000),
        no_new_income_or_accounts=True,
    ) for year in range(2034, 2070))
    return source, case, prefix, inputs


@skipUnless(fixtures._SOURCES, 'Use the reviewed fictional Missouri source and donor')
class MissouriLaterIraTests(TestCase):
    def test_nominal_owner_close_drives_the_first_distribution_and_later_arrears(self) -> None:
        """Check the primary and spouse dates, qualified tax quote and later signed cash."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source, case, prefix, inputs = prepare_later_path(root)
            results = continue_missouri_later_ira(source, case, prefix, inputs)
            before, first, after = results[3:6]
            self.assertEqual(before.rates.year, 2037)
            self.assertEqual(before.distribution.minimum_draw_cents, 0)
            self.assertEqual((first.rates.year, first.distribution.age, first.distribution.owner_number), (2038, 75, 2))
            self.assertEqual(first.distribution.prior_balance, before.closing.owners[1].balance)
            self.assertEqual(first.distribution.divisor, D('24.6'))
            self.assertGreater(first.distribution.minimum_draw_cents, 0)
            exact = Fraction(first.distribution.prior_balance) * 100 / Fraction('24.6')
            self.assertGreater(exact, first.distribution.minimum_draw_cents - 1)
            self.assertLessEqual(exact, first.distribution.minimum_draw_cents)
            self.assertIsInstance(first.taxable_settlement, MissouriMarketClose)
            assert first.taxable_settlement is not None
            paid = first.taxable_settlement.settlement.funding
            self.assertEqual(paid.owner_draw_cents[0], 0)
            self.assertEqual(paid.owner_draw_cents[1], first.distribution.minimum_draw_cents)
            self.assertGreater(first.closing.cash, 0)
            self.assertEqual(D(str(paid.quote.owner_income[1].qualified_private_pension)),
                             D(paid.owner_draw_cents[1]).scaleb(-2))
            self.assertEqual(after.distribution.prior_balance, first.closing.owners[1].balance)
            self.assertEqual(after.distribution.divisor, D('23.7'))
            self.assertEqual(results[0].lookback_magi, D(str(prefix.prefix.annual.funding.quote.federal.agi)))
            self.assertEqual(results[-1].rates.year, 2069)
            final = results[-1]
            self.assertIsNone(final.taxable_settlement)
            self.assertEqual(tuple(owner.age for owner in final.closing.owners), (105, 106))
            self.assertGreater(final.closing.bills_payable, D(75_000))
            previous = prefix.closing.closing
            magi_by_year = {
                2032: D(str(prefix.prefix.annual.funding.quote.federal.agi)),
                2033: D(str(prefix.annual.funding.quote.federal.agi)),
            }
            for row, facts in zip(results, inputs, strict=True):
                with self.subTest(year=row.rates.year):
                    self.assertEqual(row.opening, previous)
                    self.assertEqual(row.lookback_magi, magi_by_year[row.rates.year - 2])
                    self.assertEqual(row.distribution.prior_balance, row.opening.owners[1].balance)
                    self.assertEqual(row.closing.owners[0].balance, 0)
                    medical = sum(person.cash_cost.dollars for person in facts.medical)
                    living = (facts.living_budget * row.price_index).quantize(D('.01'), rounding=ROUND_HALF_UP)
                    if row.taxable_settlement is None:
                        current_tax, draw, magi = D(0), D(0), D(0)
                    else:
                        annual = row.taxable_settlement.settlement
                        current_tax = annual.funding.quote.cash_tax_due
                        draw = D(annual.funding.owner_draw_cents[1]).scaleb(-2)
                        magi = D(str(annual.funding.quote.federal.agi))
                    opening_net = row.opening.cash - row.opening.tax_payable - row.opening.bills_payable
                    closing_net = row.closing.cash - row.closing.tax_payable - row.closing.bills_payable
                    self.assertEqual(closing_net, opening_net + draw - current_tax - living - medical)
                    magi_by_year[row.rates.year] = magi
                    previous = row.closing
            observed = replace(inputs[0], rates=replace(inputs[0].rates, traditional_return=D('.05')))
            changed, = continue_missouri_later_ira(source, case, prefix, (observed,))
            assert changed.taxable_settlement is not None
            after_draw = changed.taxable_settlement.settlement.next_opening.owners[1].balance
            self.assertEqual(changed.closing.owners[1].balance, (after_draw * D('1.05')).quantize(D('.01')))
            with self.assertRaisesRegex(ValueError, 'accessible'):
                continue_missouri_later_ira(source, case, prefix, (*inputs[:4], replace(inputs[4], requested_access=D(0))))
            with self.assertRaisesRegex(ValueError, 'consecutive'):
                continue_missouri_later_ira(source, case, prefix, inputs[1:])
            altered = replace(prefix, closing=replace(prefix.closing, closing=replace(
                prefix.closing.closing, cash=prefix.closing.closing.cash + D('.01'),
            )))
            with self.assertRaisesRegex(ValueError, 'exact verified 2033 cash close'):
                continue_missouri_later_ira(source, case, altered, inputs[:1])
            first_medical, second_medical = inputs[0].medical
            amended = replace(inputs[0], medical=(replace(first_medical, irmaa=D('.01')), second_medical))
            with self.assertRaisesRegex(ValueError, 'verified zero IRMAA'):
                continue_missouri_later_ira(source, case, prefix, (amended,))


class MissouriLaterJointBatchTests(TestCase):
    def test_joint_paired_and_named_cash_uses_the_same_dated_retirement_solver(self) -> None:
        """Authenticate two sampled pairs and keep all owner cash dates through the named horizon."""
        controls = MissouriFixedTrialControls(2026, D(0), False)
        if fixtures._SOURCES:
            retained = Path(fixtures._SOURCES)
            source, donor = (retained / f'zero-{kind}.xlsx' for kind in ('source', 'aged'))
        else:
            root = Path(self.enterContext(TemporaryDirectory()))
            source, donor, _ = fictional_named_request(root, controls=controls, retirement_budget=33_000)
        case = fixtures.prepare_case(source)
        fixed = prepare_missouri_fixed_batch(
            source, donor, case, (1, 2), controls,
            approved_aged_sha256=sha256(donor.read_bytes()).hexdigest(),
        )
        request = prepare_missouri_market_trials(source, fixed, (2206, 2207), confirm_gross_healthcare=True)
        _, policy32, _ = fixtures.expectations(case)
        chart = policy32.state_chart
        policy33 = Missouri2033JointPolicy(state_chart=chart, federal_source_year=2027, federal_index=D('1.14'))
        annual = tuple(MissouriLaterCashInputs(
            rates=MissouriMarketYear(year, D(0), D(0)), policy=policy32 if year == 2032 else policy33 if year == 2033
            else MissouriLaterJointPolicy(state_chart=chart, year=year, federal_source_year=2027, federal_index=D('1.14')),
            medical=tuple(replace(record, year=year) for record in fixtures.medical(max(year, 2033))),
            living_budget=D(1000), requested_access=D(60000), no_new_income_or_accounts=True,
        ) for year in range(2032, 2070))
        batch = tuple(expected_missouri_retirement_batch(source, request, annual, pairs=2, end_age=75))
        self.assertEqual(len(batch), 37)
        self.assertEqual(tuple(row.trial_id for row in batch[:4]), (1, 1001, 2, 1002))
        self.assertEqual(batch[0].words, batch[1].words)
        self.assertNotEqual(batch[0].words, batch[2].words)
        for row in batch:
            self.assertEqual(row.early.result.years[-1].closing, row.later[0].opening)
            self.assertTrue(all(old.closing == new.opening for old, new in zip(row.later, row.later[1:])))
        for code, age in ((2001, 75), (2101, 75), (2203, 100), (2204, 105), (2205, 105), (2207, 75)):
            stored = next(row.later for row in batch if row.trial_id == code)
            self.assertEqual(stored, continue_missouri_later_joint_stress(
                source, request, annual, trial_id=code, plan_end_age=75,
            ))
            self.assertEqual(stored[-1].closing.owners[0].age, age)
