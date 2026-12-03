"""Verify common paired and stress IDs within the approved Missouri cash years."""

from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_age65_followup_workbook import build_missouri_shared_aged_horizon_donor
from missouri_fixed_batch import (
    MissouriFixedBatch, MissouriFixedTrialControls, _sample_rates, expected_missouri_fixed_trial,
    prepare_missouri_fixed_batch,
    verify_missouri_fixed_batch,
)
from missouri_market_trials import (
    _living_cut, _medical_reserves, expected_missouri_market_trial, expected_missouri_retirement_stress,
    prepare_missouri_market_trials,
    verify_missouri_market_trial, verify_missouri_market_trials,
)
from risk_engine.paths import Guardrail
import test_risk_missouri_aged_horizon as dated_examples
from test_risk_missouri_fixed_batch import prepare_case
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')


class MissouriGuardrailBoundaryTests(TestCase):
    def test_equality_is_not_a_cut_and_one_cent_below_is(self) -> None:
        """Use the strict opening reserve threshold and retirement-year condition."""
        control = Guardrail(.8, .15, .3)
        planned, core = Decimal('100000.00'), Decimal('33000.00')
        self.assertEqual(_living_cut(control, True, Decimal('80000.00'), planned, core), 0)
        self.assertEqual(_living_cut(control, False, Decimal('79999.99'), planned, core), 0)
        self.assertEqual(_living_cut(control, True, Decimal('79999.99'), planned, core), Decimal('1485.00'))


@skipUnless(_SOURCES, 'Supply the approved fictional source and aged donor')
class MissouriMarketTrialTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use one approved source with deterministic and variable requests."""
        files = Path(str(_SOURCES))
        cls.source, cls.aged = (files / f'zero-{kind}.xlsx' for kind in ('source', 'aged'))
        cls.case = prepare_case(cls.source)
        cls.pin = sha256(cls.aged.read_bytes()).hexdigest()
        cls.fixed = prepare_missouri_fixed_batch(
            cls.source, cls.aged, cls.case, (1,), MissouriFixedTrialControls(2026, Decimal(0), False),
            approved_aged_sha256=cls.pin,
        )
        cls.variable = prepare_missouri_fixed_batch(
            cls.source, cls.aged, cls.case, (1,), MissouriFixedTrialControls(1, Decimal(1), True),
            approved_aged_sha256=cls.pin,
        )

    def _custom_snapshot(
        self, folder: Path, values: dict[str, dict[str, int | float | str]], controls: MissouriFixedTrialControls,
    ) -> tuple[Path, MissouriFixedBatch]:
        """Rebuild the original dated approval after staging a deliberate input change."""
        cohorts = dated_examples.MissouriAgedHorizonTests
        cohorts.setUpClass()
        examples, dated = cohorts.ex, cohorts.cases
        source, aged = (folder / f'changed-{kind}.xlsx' for kind in ('source', 'aged'))
        write_values(self.source, source, values)
        case = prepare_case(source)
        build_missouri_shared_aged_horizon_donor(
            source, aged, dated.policy, examples.joint_2027, examples.joint_2028, dated.joint_2029,
            cohorts.joint_years, access_2028=Decimal(60_000), access_2029=Decimal(55_000),
        )
        return source, prepare_missouri_fixed_batch(source, aged, case, (1,), controls,
                                                    approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())

    def test_random_pair_has_identical_words_rates_and_stable_fixed_result(self) -> None:
        """Match the native pair IDs without changing the existing fixed result contract."""
        request = prepare_missouri_market_trials(self.source, self.fixed)
        fixed, flexible = (expected_missouri_market_trial(request, code) for code in request.trial_ids)
        self.assertEqual(request.trial_ids, (1, 1001))
        self.assertEqual(len(fixed.words), 30)
        self.assertEqual(fixed.words, flexible.words)
        self.assertEqual(fixed.path, flexible.path)
        receipt = verify_missouri_market_trials(request, (flexible, fixed))
        standalone = verify_missouri_fixed_batch(self.fixed, (expected_missouri_fixed_trial(self.fixed, 1),))
        self.assertEqual(tuple(row.trial_id for row in receipt.trials), (1, 1001))
        self.assertEqual(receipt.snapshot_sha256, request.snapshot_sha256)
        self.assertEqual(receipt.trials[0].result, standalone.trials[0].result)
        self.assertEqual(receipt.trials[1].result, receipt.trials[0].result)
        self.assertEqual(receipt.trials[1].spending_cuts, (Decimal(0),) * 5)

    def test_growing_random_pair_keeps_both_results_equal(self) -> None:
        """Reproduce the earlier genuinely sampled positive path and leave spending intact."""
        fixed = prepare_missouri_fixed_batch(
            self.source, self.aged, self.case, (1,), MissouriFixedTrialControls(2028, Decimal(1), True),
            approved_aged_sha256=self.pin,
        )
        request = prepare_missouri_market_trials(self.source, fixed)
        witnesses = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        self.assertTrue(all(row.traditional_return > 0 for row in witnesses[0].path.years))
        receipt = verify_missouri_market_trials(request, witnesses)
        control, flexible = receipt.trials
        self.assertEqual(flexible.result, control.result)
        self.assertEqual(control.result.years[-1].closing.owners[1].balance, Decimal('66818.95'))
        self.assertFalse(any(flexible.spending_cuts))

    def test_adverse_random_pair_cuts_only_living_costs_after_the_opening_threshold(self) -> None:
        """A seeded adverse path changes the flexible draw without changing medical or dated expense cash."""
        request = prepare_missouri_market_trials(self.source, self.variable)
        witnesses = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        self.assertEqual(witnesses[0].words, witnesses[1].words)
        self.assertEqual(witnesses[0].path, witnesses[1].path)
        fixed, flexible = verify_missouri_market_trials(request, witnesses).trials
        self.assertNotEqual(flexible.result, fixed.result)
        self.assertEqual(flexible.spending_cuts[:2], (Decimal(0), Decimal(0)))
        self.assertGreater(sum(flexible.spending_cuts), 0)
        for index, (year, cut, period) in enumerate(zip(
            flexible.result.years, flexible.spending_cuts, self.case._periods, strict=True,
        )):
            with self.subTest(year=year.rates.year):
                base_living = (period.spending * year.price_index).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                dated = (period.one_time * year.price_index).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                total = (base_living - cut + dated + sum(period.healthcare)).scaleb(2)
                self.assertEqual(Decimal(year.settlement.bills_due_cents), total)
                self.assertEqual(year.settlement.opening.year, 2027 + index)
                if index:
                    self.assertEqual(year.settlement.opening, flexible.result.years[index - 1].closing)
        self.assertNotEqual(flexible.result.years[-1].closing, fixed.result.years[-1].closing)

    def test_first_retirement_cut_reprices_each_side_of_the_missouri_deduction_cliff(self) -> None:
        """Separate the 15% and 25% deductions when spending changes the owner's actual draw."""
        with TemporaryDirectory() as folder:
            source, fixed = self._custom_snapshot(
                Path(folder), {input_order.SHEET: {input_order.ENTRIES['E26']: 400_000,
                                                  input_order.ENTRIES['E37']: 46_599.78},
                               'Risk_Settings': {'B6': .99}},
                replace(self.variable.controls, vary_inflation=False),
            )
            request = prepare_missouri_market_trials(source, fixed)
            capture = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
            control, flexible = verify_missouri_market_trials(request, capture).trials
        self.assertEqual(control.result.years[0], flexible.result.years[0])
        self.assertEqual(flexible.spending_cuts[1], Decimal('2096.99'))
        for path, cents, share in ((control, 5_000_457, .15), (flexible, 4_754_503, .25)):
            cash = path.result.years[1].settlement
            self.assertEqual(cash.funding.owner_draw_cents, (0, cents))
            quote = cash.funding.quote
            self.assertAlmostEqual(quote.missouri.tax.federal_tax_deduction, share * quote.eligible_federal_income_tax,
                                   delta=1e-8)

    def test_common_stress_catalog_and_usable_years(self) -> None:
        """Use exactly named early-loss and inflation cases on the admitted fiscal calendar."""
        stress_ids = (*range(2001, 2014), *range(2101, 2114), 2201, 2202)
        request = prepare_missouri_market_trials(self.source, self.fixed, stress_ids)
        checked = {code: expected_missouri_market_trial(request, code) for code in request.trial_ids}
        self.assertEqual(checked[2001].path, checked[2101].path)
        self.assertFalse(checked[2001].words)
        self.assertEqual(checked[2001].path.years[0].traditional_return, 0)
        self.assertLess(checked[2001].path.years[1].traditional_return, 0)
        self.assertGreater(checked[2013].path.years[1].traditional_return, 0)
        for code, inflation in ((2201, Decimal('.04')), (2202, Decimal('.05'))):
            self.assertFalse(checked[code].words)
            self.assertTrue(all(year.inflation == inflation for year in checked[code].path.years))
        receipt = verify_missouri_market_trials(request, tuple(checked.values()))
        self.assertEqual(tuple(item.trial_id for item in receipt.trials), request.trial_ids)
        by_code = {item.trial_id: item for item in receipt.trials}
        early, early_flex = by_code[2001], by_code[2101]
        self.assertEqual(early_flex.spending_cuts[1], 0)
        self.assertEqual(early.result.years[1], early_flex.result.years[1])
        self.assertGreater(sum(early_flex.spending_cuts[2:]), 0)
        for code, reason in ((2203, '2031'), (2204, '2031'), (2205, '2031'),
                             (2206, 'medical reserve'), (2207, 'medical reserve'), (2014, 'named stress')):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, reason):
                prepare_missouri_market_trials(self.source, self.fixed, (code,))
        with self.assertRaisesRegex(ValueError, 'unique'):
            prepare_missouri_market_trials(self.source, self.fixed, (2201, 2201))

    def test_later_named_market_tape_preserves_the_approved_prefix(self) -> None:
        """Extend every named market stress with the reviewed retirement allocation."""
        early = (*range(2001, 2014), *range(2101, 2114), 2201, 2202, 2206, 2207)
        request = prepare_missouri_market_trials(self.source, self.fixed, early, confirm_gross_healthcare=True)
        paths = {code: expected_missouri_retirement_stress(request, code, 98)
                 for code in (*early, 2203, 2204, 2205)}
        for code in early:
            with self.subTest(code=code):
                old = expected_missouri_market_trial(request, code).path.years
                self.assertEqual(paths[code][:len(old)], old)
        for code in range(2001, 2014):
            self.assertEqual(paths[code], paths[code + 100])
        self.assertEqual(tuple(len(paths[code]) for code in (2203, 2204, 2205)), (38, 43, 43))
        self.assertEqual(paths[2205][-1].inflation, Decimal('.05'))
        self.assertLess(paths[2205][-1].traditional_return, paths[2204][-1].traditional_return)
        with self.assertRaisesRegex(ValueError, '33 standard'):
            expected_missouri_retirement_stress(request, 2208, 98)

    def test_five_year_verification_refuses_longevity_even_with_retirement_requested(self) -> None:
        """Forbid a complete receipt for a truncated longevity stress."""
        for code in (2203, 2204, 2205):
            request = prepare_missouri_market_trials(self.source, self.fixed, (code,), retirement=True)
            fixed, flexible = (expected_missouri_market_trial(request, trial) for trial in (1, 1001))
            retirement = expected_missouri_retirement_stress(request, code, 98)
            prefix = replace(fixed, trial_id=code, random_trial_id=None, words=(),
                             path=replace(fixed.path, years=retirement[:len(fixed.path.years)]))
            with self.subTest(code=code, operation='witness'), self.assertRaisesRegex(ValueError, 'full retirement horizon'):
                expected_missouri_market_trial(request, code)
            with self.subTest(code=code, operation='single'), self.assertRaisesRegex(ValueError, 'full retirement horizon'):
                verify_missouri_market_trial(request, prefix)
            with self.subTest(code=code, operation='batch'), self.assertRaisesRegex(ValueError, 'full retirement horizon'):
                verify_missouri_market_trials(request, (fixed, flexible, prefix))

    def test_full_sampled_pool_extends_the_authenticated_tapes_through_age_105(self) -> None:
        """Exercise all 1,000 available rate streams and all 33 standard stress definitions."""
        controls = MissouriFixedTrialControls(2028, Decimal(1), True)
        fixed = prepare_missouri_fixed_batch(
            self.source, self.aged, self.case, (1, 1000), controls, approved_aged_sha256=self.pin,
        )
        stresses = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
        request = prepare_missouri_market_trials(
            self.source, fixed, stresses, confirm_gross_healthcare=True, retirement=True,
        )
        self.assertEqual(request.trial_ids, (1, 1000, 1001, 2000, *stresses))
        market = fixed._market
        ages = tuple(range(market.ages[0], 106))
        years = tuple(range(2027, 2027 + len(ages)))
        baseline = market.baseline + (market.retirement_baseline,) * (len(ages) - len(market.ages))
        for trial in range(1, 1001):
            words, rates = _sample_rates(market, controls, trial, years, ages, baseline)
            self.assertEqual(len(words), 6 * len(years))
            self.assertEqual(rates[-1].year, years[-1])
            if trial in fixed.trial_ids:
                original = expected_missouri_market_trial(request, trial)
                flexible = expected_missouri_market_trial(request, trial + 1000)
                self.assertEqual(original.words, words[:30])
                self.assertEqual(original.path.years, rates[:5])
                self.assertEqual(flexible.words, original.words)
                self.assertEqual(flexible.path, original.path)
        for code in stresses:
            with self.subTest(stress=code):
                self.assertEqual(expected_missouri_retirement_stress(request, code, 105)[-1].year, years[-1])

    def test_medical_reserves_add_only_the_gap_to_confirmed_retired_healthcare(self) -> None:
        """Reconcile both standard nominal floors against the same baseline market and owner facts."""
        request = prepare_missouri_market_trials(
            self.source, self.fixed, (2206, 2207), confirm_gross_healthcare=True,
        )
        captures = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        base, _, moderate, severe = verify_missouri_market_trials(request, captures).trials
        self.assertEqual(moderate.witness.path, base.witness.path)
        self.assertEqual(severe.witness.path, base.witness.path)
        self.assertEqual(moderate.witness.words, ())
        self.assertEqual(severe.witness.words, ())
        variable = prepare_missouri_market_trials(
            self.source, self.variable, (2206, 2207), confirm_gross_healthcare=True,
        )
        self.assertNotEqual(expected_missouri_market_trial(variable, 1).path, base.witness.path)
        for stress in (moderate, severe):
            self.assertEqual(expected_missouri_market_trial(variable, stress.trial_id).path, stress.witness.path)
        for stress, reserve in ((moderate, Decimal(18_000)), (severe, Decimal(25_000))):
            self.assertEqual(stress.spending_cuts, (Decimal(0),) * 5)
            self.assertEqual(stress.result.years[0], base.result.years[0])
            for index, (current, baseline, medical) in enumerate(zip(
                stress.result.years[1:], base.result.years[1:], (2000, 2600, 3100, 3250), strict=True,
            ), 1):
                with self.subTest(code=stress.trial_id, year=current.rates.year):
                    annual = current.settlement
                    due = Decimal(baseline.settlement.bills_due_cents).scaleb(-2) + reserve - medical
                    self.assertEqual(annual.bills_due_cents, int(due.scaleb(2)))
                    self.assertEqual(annual.opening, stress.result.years[index - 1].closing)
                    draw = Decimal(annual.funding.owner_draw_cents[1]).scaleb(-2)
                    self.assertEqual(annual.funding.owner_draw_cents[0], 0)
                    self.assertEqual(current.closing.owners[1].balance, annual.opening.owners[1].balance - draw)
                    cash = annual.opening.cash + Decimal(annual.ordinary_income_cents).scaleb(-2) + draw
                    tax = annual.opening.tax_payable + annual.funding.quote.cash_tax_due
                    bills = annual.opening.bills_payable + due
                    self.assertEqual(current.closing.tax_payable, max(Decimal(0), tax - cash))
                    self.assertEqual(current.closing.bills_payable, max(Decimal(0), bills - max(Decimal(0), cash - tax)))
                    self.assertEqual(current.closing.cash, max(Decimal(0), cash - tax - bills))
        self.assertEqual(moderate.result.first_shortfall_year, 2031)
        self.assertEqual(severe.result.first_shortfall_year, 2028)
        self.assertEqual(moderate.result.years[1].settlement.funding.owner_draw_cents, (0, 5_281_610))
        self.assertEqual(severe.result.years[1].settlement.funding.owner_draw_cents, (0, 6_000_000))

    def test_medical_reserves_at_or_above_each_floor_add_nothing(self) -> None:
        """Use only same-year healthcare, with no rebate when its amount meets or exceeds either floor."""
        request = prepare_missouri_market_trials(
            self.source, self.fixed, (2206, 2207), confirm_gross_healthcare=True,
        )
        costs = ((0, 0), (750, 17_250), (750, 17_251), (1250, 23_750), (1250, 23_751))
        periods = tuple(
            replace(period, healthcare=tuple(Decimal(value) for value in row))
            for period, row in zip(self.case._periods, costs, strict=True)
        )
        changed = replace(request, _fixed=replace(self.fixed, _case=replace(self.case, _periods=periods)))
        self.assertEqual(_medical_reserves(changed, 2206), (Decimal(0),) * 5)
        self.assertEqual(_medical_reserves(changed, 2207),
                         tuple(Decimal(value) for value in (0, 7000, 6999, 0, 0)))

    def test_medical_reserve_requires_explicit_confirmation_and_literal_zero_growth(self) -> None:
        """Do not assume gross healthcare coverage or round an unsupported indexed floor."""
        with self.assertRaisesRegex(ValueError, 'gross'):
            prepare_missouri_market_trials(self.source, self.fixed, (2206,), confirm_gross_healthcare=1)
        for value in (.045, '0'):
            with self.subTest(value=value), TemporaryDirectory() as folder:
                source, fixed = self._custom_snapshot(
                    Path(folder), {input_order.SHEET: {input_order.ENTRIES['B132']: value}}, self.fixed.controls,
                )
                with self.assertRaisesRegex(ValueError, 'zero medical growth'):
                    prepare_missouri_market_trials(source, fixed, (2207,), confirm_gross_healthcare=True)
        request = prepare_missouri_market_trials(self.source, self.fixed, (2206,), confirm_gross_healthcare=True)
        captures = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        with self.assertRaisesRegex(ValueError, 'controls differ from the approved snapshot'):
            verify_missouri_market_trials(replace(request, _gross_healthcare_confirmed=False), captures)

    def test_medical_reserve_late_width_failure_withholds_whole_receipt(self) -> None:
        """A severe reserve can exceed the guard after actual unpaid bills carry."""
        with TemporaryDirectory() as folder:
            source, fixed = self._custom_snapshot(
                Path(folder), {input_order.SHEET: {input_order.ENTRIES['E26']: 160_000,
                                                  input_order.ENTRIES['B132']: 0}}, self.fixed.controls,
            )
            request = prepare_missouri_market_trials(
                source, fixed, (2206, 2207), confirm_gross_healthcare=True,
            )
            captures = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
            with self.assertRaisesRegex(ValueError, r'Missouri trial 2207:.*2031.*exceeds'):
                verify_missouri_market_trials(request, captures)

    def test_rejects_changed_marginal_rate_seed_identity_and_missing_members(self) -> None:
        """A different last decimal place, owner policy lineage or named code withholds the entire receipt."""
        request = prepare_missouri_market_trials(self.source, self.fixed, (2201,))
        fixed, flexible, stress = (expected_missouri_market_trial(request, code) for code in request.trial_ids)
        changed_rate = replace(flexible.path.years[-1], traditional_return=Decimal('.000000000001'))
        wrong_path = replace(flexible.path, years=(*flexible.path.years[:-1], changed_rate))
        wrong_digest = replace(flexible.path, identity=replace(flexible.path.identity, assumptions_sha256='a'*64))
        other = prepare_missouri_market_trials(self.source, self.variable, (2201,))
        wrong_words = expected_missouri_market_trial(other, 1001).words
        for captured, reason in (
            ((fixed, flexible), 'every requested'),
            ((fixed, flexible, flexible), 'every requested'),
            ((fixed, replace(flexible, words=wrong_words), stress), 'random word'),
            ((fixed, replace(flexible, path=wrong_path), stress), 'market rates'),
            ((fixed, replace(flexible, path=wrong_digest), stress), 'source or dates'),
            ((fixed, replace(flexible, snapshot_sha256='f' * 64), stress), 'approved snapshot'),
            ((fixed, flexible, replace(stress, words=fixed.words)), 'random word'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                verify_missouri_market_trials(request, captured)
        changed_policy = replace(request, _guardrail=Guardrail(.9, .15, .3))
        with self.assertRaisesRegex(ValueError, 'controls differ from the approved snapshot'):
            verify_missouri_market_trials(changed_policy, (fixed, flexible, stress))

    def test_continuously_working_single_never_enters_stock_shock_or_flexible_cut(self) -> None:
        """Leave the common retirement-only controls dormant if retirement is beyond 2031."""
        source, aged = (self.source.with_name(f'single-{kind}.xlsx') for kind in ('source', 'aged'))
        case = prepare_case(source, single=True)
        fixed = prepare_missouri_fixed_batch(source, aged, case, (1,), self.fixed.controls,
                                             approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())
        request = prepare_missouri_market_trials(
            source, fixed, (2001, 2101, 2206, 2207), confirm_gross_healthcare=True,
        )
        captures = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        self.assertTrue(all(witness.path == captures[0].path for witness in captures))
        receipt = verify_missouri_market_trials(request, captures)
        self.assertTrue(all(not any(row.spending_cuts) for row in receipt.trials))
        self.assertTrue(all(row.result == receipt.trials[0].result for row in receipt.trials))

    def test_late_out_of_scope_baseline_prevents_the_pair_receipt(self) -> None:
        """Refuse the complete five-year result if the approved baseline cannot settle later cash."""
        source, aged = (self.source.with_name(f'width-{kind}.xlsx') for kind in ('source', 'aged'))
        case = prepare_case(source)
        fixed = prepare_missouri_fixed_batch(source, aged, case, (1,), self.fixed.controls,
                                             approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())
        request = prepare_missouri_market_trials(source, fixed)
        captures = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        with self.assertRaisesRegex(ValueError, 'baseline.*2030.*exceeds'):
            verify_missouri_market_trials(request, captures)

    def test_invalid_stress_controls_fail_even_for_an_approved_fixed_case(self) -> None:
        """A bad early-loss period cannot be supplied by otherwise valid saved fixed inputs."""
        with TemporaryDirectory() as folder:
            source, fixed = self._custom_snapshot(Path(folder), {'Risk_Settings': {'B5': 126}}, self.fixed.controls)
            with self.assertRaisesRegex(ValueError, 'Risk_Settings!B5'):
                prepare_missouri_market_trials(source, fixed, (2001,))
