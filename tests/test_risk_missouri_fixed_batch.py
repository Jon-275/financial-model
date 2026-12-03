"""Verify named fixed trial lineage before any Missouri result is returned."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from missouri_fixed_batch import (
    MissouriFixedTrialControls, _sample_rates, expected_missouri_fixed_trial, prepare_missouri_fixed_batch,
    read_missouri_fixed_trial_witness, verify_missouri_fixed_batch,
)
from missouri_age65_binding import read_shared_age65_layout
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_market_path import MissouriMarketCase, prepare_missouri_market_case
from missouri_trial1_proof import CONTEXT, RECEIPT, author_missouri_trial1
from test_risk_missouri_2032_joint import prepare_case as prepare_joint
import test_risk_missouri_aged_horizon as dated_examples
from xlsx_values import write_values
from package_model import pack, paths, read, x


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_SAVES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_SAVES')
_CALIBRATION = environ.get('PLANNER_MISSOURI_FIXED_CALIBRATION')


def _change_saved_cell(
    source: Path, output: Path, sheet: str, address: str, element: str, value: str | int, *,
    cell_type: str | None = None,
) -> None:
    """Change one OOXML formula or cache and keep the other workbook evidence intact."""
    with ZipFile(source) as archive, ZipFile(output, 'x', ZIP_DEFLATED, compresslevel=5) as changed:
        part = paths(archive)[sheet]
        target = read(archive, part)
        cell = next(cell for cell in target.iter(x('c')) if cell.get('r') == address)
        cell.find(x(element)).text = str(value)
        if cell_type is not None:
            cell.set('t', cell_type)
        for name in archive.namelist():
            changed.writestr(name, pack(target) if name == part else archive.read(name))


def prepare_case(source: Path, *, single: bool = False) -> MissouriMarketCase:
    """Use the unchanged historical fiscal facts for either named donor."""
    if not single:
        return prepare_joint(source)
    examples = dated_examples.MissouriAgedHorizonTests
    examples.setUpClass()
    baseline, aged = examples.ex, examples.cases
    facts = replace(aged.joint_2029, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
    years = tuple(replace(year, year_end_ages=(67 + offset,), healthcare_by_owner=(Decimal(1600 + offset * 200),),
                          access=Decimal(0)) for offset, year in enumerate(examples.joint_years))
    prior = prepare_missouri_age65_draw_certificate(
        source, aged.policy.prior, baseline.single_2027, baseline.single_2028,
        access_2028=Decimal(0), expected_layout=read_shared_age65_layout(source),
    )
    return prepare_missouri_market_case(source, prior, aged.policy, facts, years, access_2029=Decimal(0))


class MissouriFixedControlTests(TestCase):
    def test_typed_controls_reject_invalid_seeds_and_variation(self) -> None:
        """Never coerce a text or Boolean control into a numeric runtime setting."""
        for seed in (True, -1, 2**32, 1.5, '1'):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, '32-bit seed'):
                MissouriFixedTrialControls(seed, Decimal(0), False)
        for volatility in (0, Decimal('NaN'), Decimal('-0.01'), Decimal('1.01'), Decimal('0.1000000000000000001')):
            with self.subTest(volatility=volatility), self.assertRaisesRegex(ValueError, 'return variation'):
                MissouriFixedTrialControls(1, volatility, False)
        with self.assertRaisesRegex(ValueError, 'inflation switch'):
            MissouriFixedTrialControls(1, Decimal(0), 1)


@skipUnless(_SOURCES, 'Supply the approved fictional source and aged donor')
class MissouriFixedBatchTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Bind the exact raw staged workbook once for the test cohort."""
        files = Path(str(_SOURCES))
        cls.source = files / 'zero-source.xlsx'
        cls.aged = files / 'zero-aged.xlsx'
        cls.approved_aged = sha256(cls.aged.read_bytes()).hexdigest()
        cls.case = prepare_case(cls.source)
        cls.controls = MissouriFixedTrialControls(2026, Decimal(0), False)
        cls.request = prepare_missouri_fixed_batch(cls.source, cls.aged, cls.case, (1, 17, 99), cls.controls,
                                                   approved_aged_sha256=cls.approved_aged)
        cls.witnesses = tuple(expected_missouri_fixed_trial(cls.request, trial_id) for trial_id in cls.request.trial_ids)

    def test_complete_batch_preserves_requested_order_and_reprices_all_years(self) -> None:
        """Return one immutable receipt only after every named path completes."""
        receipt = verify_missouri_fixed_batch(self.request, self.witnesses[::-1])
        self.assertEqual(receipt.snapshot_sha256, self.request.snapshot_sha256)
        self.assertEqual(tuple(row.trial_id for row in receipt.trials), self.request.trial_ids)
        for row in receipt.trials:
            self.assertEqual(len(row.result.years), 5)
            self.assertEqual(row.result.years[-1].closing.owners[1].balance, Decimal('40603.33'))
        self.assertNotEqual(self.witnesses[0].words, self.witnesses[1].words)
        self.assertEqual(self.witnesses[0].path, self.witnesses[1].path)

    def test_missing_duplicate_unknown_and_substituted_lineage_refuse_the_batch(self) -> None:
        """Identical rates do not allow substituting RNG words or trial identity."""
        first, second, third = self.witnesses
        changed_year = replace(third.path.years[-1], inflation=Decimal('.02'))
        changed_path = replace(third.path, years=(*third.path.years[:-1], changed_year))
        for witnesses, reason in (
            ((first, second), 'every requested'),
            ((first, second, second), 'every requested'),
            ((first, second, replace(third, trial_id=1000)), 'every requested'),
            ((replace(first, snapshot_sha256='f'*64), second, third), 'approved snapshot'),
            ((replace(first, words=second.words), second, third), 'random word'),
            ((replace(first, words=(True, *first.words[1:])), second, third), 'random word'),
            ((replace(first, words=first.words[:-1]), second, third), 'random word'),
            ((first, second, replace(third, path=changed_path)), 'annual return and inflation rates'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                verify_missouri_fixed_batch(self.request, witnesses)

    def test_policy_and_requested_ids_determine_identity(self) -> None:
        """Changing visible controls or named trial order creates a new request."""
        for ids in ((), (1, 1), (0,), (True,), (1001,), (2204,), tuple(range(1, 27))):
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, 'fixed trial IDs'):
                prepare_missouri_fixed_batch(self.source, self.aged, self.case, ids, self.controls,
                                            approved_aged_sha256=self.approved_aged)
        changed = prepare_missouri_fixed_batch(self.source, self.aged, self.case, (17, 1, 99), self.controls,
                                               approved_aged_sha256=self.approved_aged)
        new_seed = prepare_missouri_fixed_batch(
            self.source, self.aged, self.case, (1, 17, 99), replace(self.controls, seed=2027),
            approved_aged_sha256=self.approved_aged,
        )
        self.assertNotEqual(changed.snapshot_sha256, self.request.snapshot_sha256)
        self.assertNotEqual(new_seed.snapshot_sha256, self.request.snapshot_sha256)
        with self.assertRaisesRegex(ValueError, 'approved shared source'):
            prepare_missouri_fixed_batch(self.source.with_name('adverse-source.xlsx'), self.aged,
                                        self.case, (1,), self.controls, approved_aged_sha256=self.approved_aged)
        with self.assertRaisesRegex(ValueError, 'aged donor'):
            prepare_missouri_fixed_batch(self.source, self.aged.with_name('adverse-aged.xlsx'),
                                        self.case, (1,), self.controls, approved_aged_sha256=self.approved_aged)
        with TemporaryDirectory() as folder:
            edited_donor = Path(folder) / 'changed-aged.xlsx'
            write_values(self.aged, edited_donor, {'Missouri 2031': {'A1': 'Changed prepared sheet'}})
            with self.assertRaisesRegex(ValueError, 'aged donor SHA-256'):
                prepare_missouri_fixed_batch(self.source, edited_donor, self.case, (1,), self.controls,
                                            approved_aged_sha256=self.approved_aged)
        edited = replace(self.case._periods[-1], access=Decimal(4))
        unbound = replace(self.case, _periods=(*self.case._periods[:-1], edited))
        with self.assertRaisesRegex(ValueError, 'dated fiscal and owner facts'):
            prepare_missouri_fixed_batch(self.source, self.aged, unbound, (1,), self.controls,
                                        approved_aged_sha256=self.approved_aged)
        wrong_opening = replace(self.case, opening=replace(self.case.opening, cash=Decimal('.01')))
        with self.assertRaisesRegex(ValueError, 'opening balance and owner facts'):
            prepare_missouri_fixed_batch(self.source, self.aged, wrong_opening, (1,), self.controls,
                                        approved_aged_sha256=self.approved_aged)

    def test_authenticated_market_source_can_replay_all_enabled_pairs(self) -> None:
        """Check every selector and reconcile two physical workbook recordings from the range."""
        controls = MissouriFixedTrialControls(2028, Decimal(1), True)
        batch = prepare_missouri_fixed_batch(self.source, self.aged, self.case, (1, 1000), controls,
                                              approved_aged_sha256=self.approved_aged)
        market = batch._market
        years = (2027, 2028, 2029, 2030, 2031)
        first_words = set()
        for trial in range(1, 1001):
            words, rates = _sample_rates(market, controls, trial, years, market.ages, market.baseline)
            self.assertEqual(len(words), 30)
            self.assertEqual(tuple(row.year for row in rates), years)
            first_words.add(words[0])
            if trial == 69:
                # Cached Calc save variable-69.xlsx, SHA-256 baa0f70d52c4ae260479d7be611a2c7f2016edc67467f5de4c31a5bbea3390cf.
                self.assertEqual(words, (
                    685108010, 2096712966, 611395920, 3046110196, 2927563572, 1476560891,
                    1038423299, 863306991, 2064013025, 1815805293, 3048117573, 2476760613,
                    3068052891, 378554277, 4110594202, 2080010233, 1381165747, 950431498,
                    1454816567, 3574634406, 1595631682, 2477821452, 896583792, 3094147497,
                    3227631619, 2246764069, 1861770891, 1736083764, 2477555893, 25973236,
                ))
                observed = (('-.188596747663', '.009455122849'), ('.061451166782', '-.000256541670'),
                            ('.068033259661', '.019122017196'), ('.015729189748', '-.013036919730'),
                            ('-.084910288199', '-.006000820303'))
                self.assertEqual(tuple((row.traditional_return, row.inflation) for row in rates),
                                 tuple(tuple(map(Decimal, year)) for year in observed))
        # Cached Calc save fixed-1000.xlsx, SHA-256 f635ad2dab94de2bec9d6b48d4c909353f7751a9af19f6984beabcc27e10fa95.
        words, rates = _sample_rates(market, self.controls, 1000, years, market.ages, market.baseline)
        self.assertEqual(words, (
            2752515693, 342619434, 261333661, 1047676113, 928717578, 361575993,
            318740840, 3171778229, 1448480184, 3860276260, 722249165, 1103610358,
            3679550639, 3569617782, 260428159, 2733756075, 69966854, 2533261840,
            4143364388, 2314180655, 695845244, 533472778, 3535843906, 1365304724,
            2653150989, 2442136033, 2763705000, 630163663, 199940861, 2247023667,
        ))
        self.assertEqual(tuple((row.traditional_return, row.inflation) for row in rates), ((0, 0),) * 5)
        self.assertEqual(len(first_words), 1000)
        with self.assertRaisesRegex(ValueError, 'reviewed workbook pair count'):
            _sample_rates(market, controls, 1001, years, market.ages, market.baseline)

    def test_independent_generation_withholds_when_later_obligations_exceed_scope(self) -> None:
        """A complete valid rate lineage alone cannot admit an out-of-scope cash path."""
        source = self.source.with_name('width-source.xlsx')
        reviewed = prepare_case(source)
        aged = self.aged.with_name('width-aged.xlsx')
        batch = prepare_missouri_fixed_batch(source, aged, reviewed, (1,), self.controls,
                                             approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())
        witness = expected_missouri_fixed_trial(batch, 1)
        with self.assertRaisesRegex(ValueError, 'Fixed Missouri trial 1.*exceeds the reviewed'):
            verify_missouri_fixed_batch(batch, (witness,))

    @skipUnless(_SAVES, 'Supply exact recalculated reusable trial saves')
    def test_real_saved_selector_one_matches_every_word_and_market_year(self) -> None:
        """Read actual cached workbook dates, rates and 30 random integers."""
        for name, original, controls, final in (
            ('zero', 'zero', self.controls, '40603.33'),
            ('variable', 'zero', MissouriFixedTrialControls(2028, Decimal(1), True), '66818.95'),
            ('adverse', 'adverse', replace(self.controls, vary_inflation=True), '0'),
            ('single', 'single', self.controls, '4937.80'),
        ):
            with self.subTest(save=name):
                source, aged = (self.source.with_name(f'{original}-{kind}.xlsx') for kind in ('source', 'aged'))
                case = self.case if original == 'zero' else prepare_case(source, single=original == 'single')
                donor_pin = sha256(aged.read_bytes()).hexdigest()
                batch = prepare_missouri_fixed_batch(source, aged, case, (1,), controls, approved_aged_sha256=donor_pin)
                saved = Path(str(_SAVES)) / f'{name}.xlsx'
                witness = read_missouri_fixed_trial_witness(saved, batch)
                self.assertEqual(witness, expected_missouri_fixed_trial(batch, 1))
                result = verify_missouri_fixed_batch(batch, (witness,)).trials[0].result
                self.assertEqual(result.years[-1].closing.owners[case.traditional_owner - 1].balance, Decimal(final))
                mismatched = prepare_missouri_fixed_batch(
                    source, aged, case, (1,), replace(controls, seed=351), approved_aged_sha256=donor_pin,
                )
                with self.assertRaisesRegex(ValueError, 'approved fixed trial'):
                    read_missouri_fixed_trial_witness(saved, mismatched)

    @skipUnless(_SAVES, 'Supply exact recalculated reusable trial saves')
    def test_stale_saved_receipt_cannot_authorize_a_changed_matrix_or_word(self) -> None:
        """Mutate a raw saved copy while retaining its old readiness and rates."""
        source = Path(str(_SAVES)) / 'zero.xlsx'
        batch = prepare_missouri_fixed_batch(self.source, self.aged, self.case, (1,), self.controls,
                                             approved_aged_sha256=self.approved_aged)
        approved = read_missouri_fixed_trial_witness(source, batch)
        with TemporaryDirectory() as folder:
            matrix, word, position = (Path(folder) / f'{name}.xlsx' for name in ('matrix', 'word', 'position'))
            write_values(source, matrix, {'Asset_Allocation': {'C6': 0.05}})
            with self.assertRaisesRegex(ValueError, 'approved fixed trial'):
                read_missouri_fixed_trial_witness(matrix, batch)
            _change_saved_cell(source, word, 'Random_Numbers', 'H5', 'v', (approved.words[0] + 1) % 2**32)
            wrong = read_missouri_fixed_trial_witness(word, batch)
            self.assertEqual(wrong.path, approved.path)
            with self.assertRaisesRegex(ValueError, 'random word'):
                verify_missouri_fixed_batch(batch, (wrong,))
            _change_saved_cell(source, position, 'Random_Numbers', 'C5', 'v', 2)
            with self.assertRaisesRegex(ValueError, 'fiscal draw order'):
                read_missouri_fixed_trial_witness(position, batch)

            for address in ('I5', 'Z5'):
                with self.subTest(random_formula=address):
                    changed = Path(folder) / f'changed-{address}.xlsx'
                    _change_saved_cell(source, changed, 'Random_Numbers', address, 'f', '0.99')
                    with self.assertRaisesRegex(ValueError, 'random number formulas'):
                        read_missouri_fixed_trial_witness(changed, batch)

    @skipUnless(_SAVES, 'Supply exact recalculated reusable trial saves')
    def test_fixed_receipt_keeps_numeric_caches_and_boolean_readiness_distinct(self) -> None:
        """Keep Excel's numeric formula caches while refusing value-equivalent Boolean records."""
        saved = Path(str(_SAVES)) / 'single.xlsx'
        source, aged = (self.source.with_name(f'single-{kind}.xlsx') for kind in ('source', 'aged'))
        case = prepare_case(source, single=True)
        self.assertEqual(case.identity.scenario_number, 1)
        batch = prepare_missouri_fixed_batch(source, aged, case, (1,), self.controls,
                                             approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())
        approved = read_missouri_fixed_trial_witness(saved, batch)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for index, (sheet, address, value) in enumerate((
                ('Risk_Trials', 'C7', 0), ('Trial_Inputs', 'B70', 0), ('Inputs', 'B70', 0),
                (CONTEXT, 'B6', 1), (RECEIPT, 'B8', 1),
            )):
                with self.subTest(sheet=sheet, address=address):
                    numeric, boolean = (root / f'{index}-{kind}.xlsx' for kind in ('numeric', 'boolean'))
                    _change_saved_cell(saved, numeric, sheet, address, 'v', f'{value}.0', cell_type='n')
                    self.assertEqual(read_missouri_fixed_trial_witness(numeric, batch), approved)
                    _change_saved_cell(saved, boolean, sheet, address, 'v', value, cell_type='b')
                    with self.assertRaisesRegex(ValueError, 'requires an actual numeric value'):
                        read_missouri_fixed_trial_witness(boolean, batch)
            numeric_flag = root / 'numeric-readiness.xlsx'
            _change_saved_cell(saved, numeric_flag, RECEIPT, 'B9', 'v', 1, cell_type='n')
            with self.assertRaisesRegex(ValueError, 'approved fixed trial'):
                read_missouri_fixed_trial_witness(numeric_flag, batch)

    @skipUnless(_CALIBRATION, 'Supply the real recalculated fixed selector-one authoring calibration')
    def test_normal_author_verifies_rates_and_rng_before_writing_the_donor(self) -> None:
        """Use the documented calibration entry point with real source, donor and caches."""
        calibrated = Path(str(_CALIBRATION))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            sealed = root / 'approved.xlsx'
            result = author_missouri_trial1(self.case, self.source, self.aged, calibrated, sealed)
            self.assertEqual(result.years[-1].closing.owners[self.case.traditional_owner - 1].balance, Decimal('40603.33'))
            self.assertTrue(sealed.is_file())
            for sheet, address, element, value, message in (
                ('Market_Paths', 'AB7', 'v', '0.01', 'annual return and inflation rates differ'),
                ('Random_Numbers', 'I5', 'f', '0.99', 'random number formulas'),
            ):
                with self.subTest(sheet=sheet, address=address):
                    changed = root / f'changed-{address}.xlsx'
                    refused = root / 'refused.xlsx'
                    _change_saved_cell(calibrated, changed, sheet, address, element, value)
                    with self.assertRaisesRegex(ValueError, message):
                        author_missouri_trial1(self.case, self.source, self.aged, changed, refused)
                    self.assertFalse(refused.exists())
