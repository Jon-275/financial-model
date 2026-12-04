"""Check a recalculated Missouri fixed/flexible selector range."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_market_trials import _baseline_reserves, prepare_missouri_market_trials
from missouri_paired_live import (
    CAPTURE_FIRST, VERSION, _budgets, _capture_formulas, _threshold_cents,
    read_missouri_paired_live, stage_missouri_paired_live,
)
from missouri_reusable_trial import NAMED, NAMED_LEDGER, author_missouri_reusable_trial1
from missouri_trial1_proof import RECEIPT
from missouri_workbook_capture import BODY_COLUMNS
from test_risk_missouri_fixed_batch import _change_saved_cell
from test_risk_missouri_reusable_trial import prepare_case
from test_risk_missouri_workbook_capture import fictional_named_request
from xlsx_read import Workbook
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_RAW = environ.get('PLANNER_MISSOURI_PAIRED_NAMED_RAW')
_SAVES = environ.get('PLANNER_MISSOURI_PAIRED_LIVE_SAVES')
_TIE = environ.get('PLANNER_MISSOURI_PAIRED_TIE_DONORS')


class MissouriPairedThresholdTests(TestCase):
    def test_opening_cutoff_is_strict_in_whole_cents(self) -> None:
        """The exact boundary and the first cent on either side have different meaning."""
        cutoff = _threshold_cents(Decimal('100000.00'), 0.8)
        self.assertEqual(cutoff, 8_000_000)
        self.assertLess(7_999_999, cutoff)
        self.assertFalse(8_000_000 < cutoff)
        rounded = _threshold_cents(Decimal('100000.01'), 0.8)
        self.assertEqual(rounded, 8_000_001)
        self.assertLess(8_000_000, rounded)
        self.assertFalse(8_000_001 < rounded)


    def test_fresh_named_budget_preserves_price_proof_and_binds_the_paired_cut(self) -> None:
        """Check the budget handoff using a donor compiled from the approved fictional source."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, aged, request = fictional_named_request(
                root, controls=MissouriFixedTrialControls(2028, Decimal(1), True),
            )
            with Workbook(source) as original_source:
                transition = original_source['Random_Numbers']['I5'].formula
            changed = root / 'changed-generator.xlsx'
            _change_saved_cell(source, changed, 'Random_Numbers', 'I5', 'f', transition + '+0')
            with self.assertRaisesRegex(ValueError, 'random number formulas'):
                read_missouri_paired_live(changed, request, trial_id=17)
            named = root / 'guarded.xlsx'
            author_missouri_reusable_trial1(request._fixed._case, source, aged, named, named=True)
            opening = _baseline_reserves(request)
            with Workbook(named) as original:
                for index, reserve in enumerate(opening):
                    year = 2027 + index
                    point = 12 + index
                    with self.subTest(year=year):
                        entries = original[f'MO Trial {year} Inputs']
                        budget = '=' + entries['B20'].formula
                        source_guard = '=' + original[RECEIPT][f'J{point}'].formula
                        changes, paired_guard = _budgets(request, reserve, index, budget, source_guard, ())
                        self.assertIn(f'ISNUMBER(D{point})', paired_guard)
                        self.assertIn(f'FORMULATEXT(D{point})', paired_guard)
                        self.assertEqual(changes['B20'].replace('-B21/100', ''), budget)
                        self.assertIn(f"B21={changes['B21'][1:]}", paired_guard)
                        capture = dict(zip(BODY_COLUMNS, _capture_formulas(request, index), strict=True))
                        self.assertEqual(capture['Living cost cut cents'],
                                         f'=IF(\'{RECEIPT}\'!B9,\'MO Trial {year} Inputs\'!B21,"")')
                        with self.assertRaisesRegex(ValueError, 'different annual expenses formula'):
                            _budgets(request, reserve, index, budget + '+0', source_guard, ())


@skipUnless(_SOURCES and _RAW, 'Supply the approved raw shared source, aged donor, and raw named workbook')
class MissouriPairedLiveTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Bind seed and exact source case to the nonconsecutive named pairs."""
        donors = Path(str(_SOURCES))
        cls.source, cls.aged = (donors / f'zero-{kind}.xlsx' for kind in ('source', 'aged'))
        case = prepare_case(cls.source)
        fixed = prepare_missouri_fixed_batch(
            cls.source, cls.aged, case, (17, 69, 1000), MissouriFixedTrialControls(2028, Decimal(1), True),
            approved_aged_sha256=sha256(cls.aged.read_bytes()).hexdigest(),
        )
        cls.request = prepare_missouri_market_trials(cls.source, fixed)
        cls.raw = Path(str(_RAW))

    def test_overlay_is_separate_and_keeps_fixed_source_and_common_formula_shape(self) -> None:
        """Leave the existing named producer untouched and gate the live body as one unit."""
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'pair.xlsx'
            source_pin = sha256(self.raw.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'named source'):
                stage_missouri_paired_live(self.raw, self.request, output, named_sha256='0' * 64)
            unqualified = replace(self.request, _fixed=replace(
                self.request._fixed, controls=replace(self.request._fixed.controls, volatility=Decimal('.00000029')),
            ))
            with self.assertRaisesRegex(ValueError, 'return variation 0 or 1'):
                stage_missouri_paired_live(self.raw, unqualified, output, named_sha256=source_pin)
            later = prepare_missouri_market_trials(self.source, self.request._fixed, (2204,), retirement=True)
            with self.assertRaisesRegex(ValueError, 'five-year calendar'):
                stage_missouri_paired_live(self.raw, later, output, named_sha256=source_pin, with_stresses=True)
            self.assertFalse(output.exists())
            stage_missouri_paired_live(self.raw, self.request, output, named_sha256=source_pin)
            with Workbook(self.raw) as old, Workbook(output) as new:
                self.assertEqual(old[RECEIPT]['B4'].value, NAMED)
                self.assertEqual(new[RECEIPT]['B4'].value, VERSION)
                self.assertEqual(sha256(self.raw.read_bytes()).hexdigest(), source_pin)
                for name in ('Market_Paths', 'Random_Numbers', 'Trial_Inputs', 'Risk_Trials'):
                    self.assertEqual(old._archive.read(old.parts[name]), new._archive.read(new.parts[name]))
                self.assertEqual(new[NAMED_LEDGER][f'{CAPTURE_FIRST}8'].value, 'Trial ID')
                self.assertIn('B9', new[NAMED_LEDGER][f'{CAPTURE_FIRST}13'].formula)
                self.assertIn('<14800000', new['MO Trial 2028 Inputs']['B21'].formula)

    @skipUnless(_SAVES, 'Supply the recalculated named paired and fail-closed fixtures')
    def test_read_three_actual_selectors_and_withhold_unreviewed_cases(self) -> None:
        """Reconcile actual calculated fixed/flexible members including ID 2000."""
        saves = Path(str(_SAVES))
        rows = {}
        for code in (17, 1017, 69, 1069, 1000, 2000):
            with self.subTest(code=code):
                rows[code] = read_missouri_paired_live(saves / f'pair-{code}.xlsx', self.request, trial_id=code)
                self.assertEqual(rows[code].trial_id, code)
        for code in (17, 69, 1000):
            self.assertEqual(rows[code].witness.words, rows[code + 1000].witness.words)
            self.assertEqual(rows[code].witness.path, rows[code + 1000].witness.path)
            self.assertEqual(sum(rows[code].spending_cuts), 0)
        self.assertGreater(sum(sum(rows[code].spending_cuts) for code in (1017, 1069, 2000)), 0)
        for name, code in (
            ('inactive', 1017), ('stress', 2206), ('changed-annual', 1017), ('formula', 1017), ('tiny-variance', 1069),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'approved|complete|requested|literal'):
                read_missouri_paired_live(saves / f'{name}.xlsx', self.request, trial_id=code)
            with Workbook(saves / f'{name}.xlsx') as book:
                self.assertFalse(book[RECEIPT]['B9'].value)
                self.assertIsNone(book[NAMED_LEDGER][f'{CAPTURE_FIRST}9'].value)

    @skipUnless(_SAVES, 'Supply the authentic recalculated paired fixture')
    def test_valid_selected_pair_does_not_price_an_unobserved_long_horizon(self) -> None:
        """Verify only the selected saved trial when the request also names a later stress."""
        saved = Path(str(_SAVES)) / 'pair-1069.xlsx'
        selected = read_missouri_paired_live(saved, self.request, trial_id=1069)
        broader = prepare_missouri_market_trials(self.source, self.request._fixed, (2204,), retirement=True)
        replay = read_missouri_paired_live(saved, broader, trial_id=1069)
        self.assertEqual(replay.witness.path, selected.witness.path)
        self.assertEqual(replay.result, selected.result)

    @skipUnless(_SAVES, 'Supply the authentic recalculated paired fixture')
    def test_changed_source_or_type_cannot_reuse_prior_ready_caches(self) -> None:
        """Do not authorize an edited dated input, generator formula or logical inactivity flag."""
        saved = Path(str(_SAVES)) / 'pair-1069.xlsx'
        with Workbook(saved) as book:
            rng_formula = book['Random_Numbers']['I5'].formula
            self.assertIs(book[RECEIPT]['B9'].value, True)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            annual, medical, rng, flag = (root / f'{name}.xlsx' for name in ('annual', 'medical', 'rng', 'flag'))
            write_values(saved, annual, {'MO Trial 2031 Inputs': {'B11': 1}})
            write_values(saved, medical, {'MO Trial 2031 Inputs': {'B39': 1501}})
            _change_saved_cell(saved, rng, 'Random_Numbers', 'I5', 'f', rng_formula + '+0')
            _change_saved_cell(saved, flag, 'Risk_Trials', 'C7', 'v', 0, cell_type='b')
            for copy, reason in (
                (annual, '2031 annual input at B11'), (medical, '2031 annual input at B39'),
                (rng, 'random'), (flag, 'actual numeric'),
            ):
                with self.subTest(copy=copy.name), self.assertRaisesRegex(ValueError, reason):
                    read_missouri_paired_live(copy, self.request, trial_id=1069)

    @skipUnless(_SAVES and _TIE, 'Supply the exact adjacent threshold donors and recalculated saves')
    def test_recalculated_equality_versus_one_cent_below(self) -> None:
        """Reconcile the same actual IRA against two thresholds separated by one cent."""
        donors, saves = Path(str(_TIE)), Path(str(_SAVES))
        for name, threshold, cut in (
            ('threshold-equal', 15_010_960, Decimal(0)),
            ('threshold-one-cent-below', 15_010_961, Decimal(1485)),
        ):
            with self.subTest(name=name):
                source, aged = (donors / name / f'changed-{kind}.xlsx' for kind in ('source', 'aged'))
                case = prepare_case(source)
                fixed = prepare_missouri_fixed_batch(
                    source, aged, case, (69,), MissouriFixedTrialControls(2028, Decimal(1), False),
                    approved_aged_sha256=sha256(aged.read_bytes()).hexdigest(),
                )
                request = prepare_missouri_market_trials(source, fixed)
                captured = read_missouri_paired_live(saves / f'{name}.xlsx', request, trial_id=1069)
                self.assertEqual(_threshold_cents(Decimal('185000.00'), request._guardrail.trigger), threshold)
                self.assertEqual(captured.result.years[1].settlement.opening.owners[1].balance, Decimal('150109.60'))
                self.assertEqual(captured.spending_cuts[1], cut)

    @skipUnless(_SAVES, 'Supply the separately recalculated working Single pairs')
    def test_working_single_uses_same_draws_and_has_no_spending_cut(self) -> None:
        """Keep the second-owner amounts blank and leave the guardrail dormant before retirement."""
        source, aged = (self.source.with_name(f'single-{kind}.xlsx') for kind in ('source', 'aged'))
        fixed = prepare_missouri_fixed_batch(
            source, aged, prepare_case(source, single=True), (2,), self.request._fixed.controls,
            approved_aged_sha256=sha256(aged.read_bytes()).hexdigest(),
        )
        request = prepare_missouri_market_trials(source, fixed)
        saves = Path(str(_SAVES))
        fixed_path, flexible_path = (
            read_missouri_paired_live(saves / f'single-{code}.xlsx', request, trial_id=code) for code in (2, 1002)
        )
        self.assertEqual(flexible_path.result, fixed_path.result)
        self.assertEqual(flexible_path.witness.words, fixed_path.witness.words)
        self.assertEqual(sum(flexible_path.spending_cuts), 0)
