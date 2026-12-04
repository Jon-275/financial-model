"""Prove the compiler emits dynamic, protected cash worksheets for the two sources."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from author_model import author
from missouri_fixed_batch import MissouriFixedTrialControls
from missouri_later_cash_workbook import _names
from missouri_later_ira import MissouriLaterCashInputs
from missouri_live_retirement import RETIREMENT_RECEIPT, missouri_retirement_sheets, stage_missouri_live_retirement
from missouri_market_trials import MissouriMarketTrials
from missouri_retirement_batch import expected_missouri_retirement_batch
from missouri_trial1_proof import _raw_path_formulas
from package_model import paths
from test_risk_missouri_later_single import build_fictional_single_donors
from test_risk_missouri_retirement_reference import prepare_retirement_test_case
from test_risk_missouri_workbook_capture import fictional_named_request
from xlsx_read import Workbook


_DONORS = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_NAMED = environ.get('PLANNER_MISSOURI_PAIRED_NAMED_RAW')


def _compile(source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...],
             output: Path, named: Path | None) -> None:
    """Compile from checkout and verify the real mounted path with approved archived inputs."""
    if named is None:
        sheets = missouri_retirement_sheets(source, request, years, end_age=75)
        author({'order': list(sheets), 'cells': sheets}, output)
    else:
        stage_missouri_live_retirement(
            source, named, request, years, output, named_sha256=sha256(named.read_bytes()).hexdigest(), end_age=75,
        )


class MissouriLiveRetirementAuthoringTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the two dated source cases from a fresh checkout when mounts are absent."""
        if _DONORS and _NAMED:
            cls.donors = Path(_DONORS)
            cls.named = {False: Path(_NAMED), True: Path(_NAMED).with_name('single-base.xlsx')}
            cls.files = {}
            return
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.donors = Path(temporary.name)
        joint_source, joint_aged, _ = fictional_named_request(
            cls.donors, controls=MissouriFixedTrialControls(2028, Decimal(1), True), retirement_budget=33_000,
        )
        single_root = cls.donors / 'single'
        single_root.mkdir()
        cls.files = {False: (joint_source, joint_aged), True: build_fictional_single_donors(single_root)}
        cls.named = {}

    def test_both_profiles_author_live_late_cash_and_use_actual_owner_links(self) -> None:
        """Compile both profiles through age 105 and preserve the five-year source formulas."""
        for single in (True, False):
            with self.subTest(single=single), TemporaryDirectory() as directory:
                source, request, years = prepare_retirement_test_case(
                    self.donors, single=single, files=self.files.get(single),
                )
                named = self.named.get(single)
                final = Path(directory) / 'prepared.xlsx'
                _compile(source, request, years, final, named)
                outcomes = expected_missouri_retirement_batch(source, request, years, pairs=2, end_age=75)
                longevity = next(outcome for outcome in outcomes if outcome.trial_id == 2204)
                self.assertEqual(longevity.later[-1].closing.owners[0].age, 105)
                with Workbook(final) as workbook, ZipFile(final) as authored:
                    if named is not None:
                        with ZipFile(named) as original:
                            former, latest = paths(original), paths(authored)
                            self.assertEqual(_raw_path_formulas(named.read_bytes(), periods=5 + len(years)),
                                             _raw_path_formulas(final.read_bytes(), periods=5 + len(years)))
                            for unchanged in ('Random_Numbers', 'Risk_Trials'):
                                self.assertEqual(original.read(former[unchanged]), authored.read(latest[unchanged]))
                        self.assertIn(RETIREMENT_RECEIPT, workbook['Market_Paths']['D3'].formula)
                    self.assertNotIn('xl/vbaProject.bin', authored.namelist())
                    early_inputs, _, _, early_cash = _names(2032)
                    next_inputs, next_tax, next_draw, _ = _names(2033)
                    owned, alternate = ('B', 'C') if single else ('C', 'B')
                    self.assertIn('Market_Paths!AB12', workbook[early_inputs]['B29'].formula)
                    self.assertIn(f"'{early_cash}'!B45", workbook[next_inputs][f'{owned}31'].formula)
                    self.assertIn(f"'{early_cash}'!B43", workbook[_names(2033)[3]]['B16'].formula)
                    self.assertIn('_xlfn.ISFORMULA', workbook[next_inputs]['E4'].formula)
                    self.assertIn('AND(M4:M', workbook[next_tax]['B2'].formula)
                    self.assertIn('Z4', workbook[next_draw]['Z3'].formula)
                    if single:
                        self.assertIsNone(workbook[next_inputs][f'{alternate}31'].value)
                    receipt = workbook[RETIREMENT_RECEIPT]
                    self.assertIn('Risk_Trials!$B$3', receipt['B3'].formula)
                    self.assertIn('Market_Paths!D3=B5', receipt['B6'].formula)
                    self.assertIn(_names(longevity.later[-1].rates.year)[3], receipt[f'D{8 + len(years)}'].formula)

    def test_native_donors_require_whole_cent_brackets_and_deductions(self) -> None:
        """Accept an exact four-decimal index and refuse fractional cents before output."""
        for single in (True, False):
            with self.subTest(single=single), TemporaryDirectory() as directory:
                source, request, years = prepare_retirement_test_case(
                    self.donors, single=single, files=self.files.get(single),
                )
                named = self.named.get(single)
                root = Path(directory)
                refused, admitted = root / 'refused.xlsx', root / 'admitted.xlsx'

                start = len(years) - 1 if single else 1
                rejected_year = years[start].policy.year
                fractional = tuple(
                    replace(row, policy=replace(row.policy, federal_index=Decimal('1.1400001')))
                    if index >= start else row for index, row in enumerate(years)
                )
                with self.assertRaisesRegex(ValueError, rf'{rejected_year} federal index.*whole cents'):
                    _compile(source, request, fractional, refused, named)
                self.assertEqual(list(root.iterdir()), [])

                exact = (years[0], *(replace(row, policy=replace(row.policy, federal_index=Decimal('1.1404')))
                                     for row in years[1:]))
                _compile(source, request, exact, admitted, named)
                with Workbook(admitted) as workbook:
                    for year in (2033, years[-1].policy.year):
                        inputs, tax, _, _ = _names(year)
                        self.assertEqual(Decimal(str(workbook[inputs]['B30'].value)), Decimal('1.1404'))
                        self.assertIn(f"'{inputs}'!B30", workbook[tax]['A48'].formula)
