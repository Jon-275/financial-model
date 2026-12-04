"""Prove the compiler emits dynamic, protected cash worksheets for the two sources."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from author_model import author
from missouri_fixed_batch import MissouriFixedTrialControls
from missouri_later_cash_workbook import _names
from missouri_later_ira import MissouriLaterCashInputs
from missouri_live_retirement import RETIREMENT_RECEIPT, missouri_retirement_sheets, stage_missouri_live_retirement
from missouri_market_trials import MissouriMarketTrials
from missouri_mount_parts import _mount_parts
from missouri_retirement_batch import expected_missouri_retirement_batch
from missouri_trial1_proof import _raw_path_formulas
from package_model import paths, read
from risk_engine.missouri_exact_cash import CashAmount, _DOLLAR_UNIT
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_missouri_later_single import build_fictional_single_donors
from test_risk_missouri_retirement_reference import prepare_retirement_test_case
from test_risk_missouri_workbook_capture import fictional_named_request
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


_DONORS = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_NAMED = environ.get('PLANNER_MISSOURI_PAIRED_NAMED_RAW')
_SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')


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

    def test_worksheet_append_preserves_nonstandard_part_and_skips_a_reserved_number(self) -> None:
        """Append a worksheet without renaming or overwriting existing archive parts."""
        source, _ = self.files.get(False, (self.donors / 'zero-source.xlsx', None))
        with TemporaryDirectory() as directory:
            fixture = Path(directory) / 'custom-worksheet.xlsx'
            custom = 'xl/worksheets/moFixedTrial1.xml'
            reserved = 'xl/worksheets/sheet9999.xml'
            with ZipFile(source) as original, ZipFile(fixture, 'x') as revised:
                standard = paths(original)['Inputs']
                for name in original.namelist():
                    content = original.read(name)
                    if name in ('xl/_rels/workbook.xml.rels', '[Content_Types].xml'):
                        content = content.replace(Path(standard).name.encode(), Path(custom).name.encode())
                    revised.writestr(custom if name == standard else name, content)
                revised.writestr(reserved, original.read(standard))
            with ZipFile(fixture) as workbook:
                self.assertEqual(paths(workbook)['Inputs'], custom)
                parts = _mount_parts(workbook, {'Additional worksheet': read(workbook, custom)})
                self.assertIn('xl/worksheets/sheet10000.xml', parts)
                self.assertNotIn(custom, parts)
                self.assertNotIn(reserved, parts)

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
                    self.assertIn('>=J6', workbook[next_draw]['Z4'].formula)
                    self.assertIn('FORMULATEXT(U9)', workbook[next_draw]['AA9'].formula)
                    if single:
                        self.assertIsNone(workbook[next_inputs][f'{alternate}31'].value)
                    receipt = workbook[RETIREMENT_RECEIPT]
                    self.assertIn('Risk_Trials!$B$3', receipt['B3'].formula)
                    self.assertIn('Market_Paths!D3=B5', receipt['B6'].formula)
                    self.assertIn(_names(longevity.later[-1].rates.year)[3], receipt[f'D{8 + len(years)}'].formula)

    @skipUnless(_SOFFICE and _NAMED and _DONORS, 'Supply the authorized named packages for physical Calc replay')
    def test_saved_pair_keeps_the_required_withdrawal_and_refuses_a_lower_draw(self) -> None:
        """Compare both real worksheet selections with the exact independent settlement."""
        controls = MissouriFixedTrialControls(2026, Decimal(0), False)
        source, request, years = prepare_retirement_test_case(self.donors, controls=controls)
        years = tuple(replace(row, living_budget=Decimal(0), medical=tuple(
            replace(owner, premium=Decimal(0), other_healthcare=Decimal(0)) for owner in row.medical
        )) for row in years)
        expected = {row.trial_id: row for row in expected_missouri_retirement_batch(
            source, request, years, pairs=1, end_age=75,
        )}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            staged = root / 'retirement.xlsx'
            _compile(source, request, years, staged, self.named[False])
            for code in (1, 1001):
                fixture = root / f'code-{code}.xlsx'
                write_values(staged, fixture, {'Risk_Trials': {'B3': code},
                                               'Risk_Settings': {'B30': 2026, 'B31': 0, 'B32': 0}})
                saved = recalculate(fixture, root / 'saved', root / 'calc', _SOFFICE, 180)
                with Workbook(saved) as workbook:
                    scan_errors(workbook)
                    self.assertEqual(workbook[RETIREMENT_RECEIPT]['B3'].value, code)
                    for row in expected[code].later:
                        _, _, search, cash = _names(row.rates.year)
                        owner = row.distribution.owner_number - 1
                        priced = row.taxable_settlement
                        draw = priced.settlement.funding.owner_draw_cents[owner] if priced is not None else 0
                        payment = workbook[cash]
                        self.assertEqual(workbook[search]['J6'].value, row.distribution.minimum_draw_cents)
                        self.assertEqual(payment['B15'].value, draw)
                        self.assertEqual(payment['B45'].value, int(row.closing.owners[owner].balance.scaleb(2)))
                        for address, amount in ((40, row.closing.cash), (43, row.closing.tax_payable),
                                                (44, row.closing.bills_payable)):
                            exact = CashAmount.from_dollars(amount.quantize(_DOLLAR_UNIT))
                            self.assertEqual((payment[f'B{address}'].value, payment[f'C{address}'].value),
                                             (exact.cents, exact.remainder))
            draw = _names(2038)[2]
            with Workbook(root / 'saved' / 'code-1.xlsx') as verified:
                minimum = verified[draw]['J6'].value
                later_interval = next(f'U{row}' for row in range(9, 50) if verified[draw][f'AB{row}'].value > minimum)
            self.assertEqual(minimum, 165_055)
            for lower, edit in (('U9', '0'), (later_interval, '$J$6')):
                altered = root / f'edited-{lower}.xlsx'
                tamper_formula(root / 'code-1.xlsx', altered, draw, lower, edit)
                refused = recalculate(altered, root / 'saved', root / 'calc', _SOFFICE, 180)
                with Workbook(refused) as workbook:
                    self.assertEqual(workbook[draw]['J6'].value, minimum)
                    self.assertIs(workbook[draw][f'AA{lower[1:]}'].value, False)
                    self.assertIs(workbook[draw]['Z3'].value, False)
                    self.assertIs(workbook[RETIREMENT_RECEIPT]['B6'].value, False)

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
