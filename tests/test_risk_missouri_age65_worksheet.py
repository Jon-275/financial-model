"""Recalculate the prepared Missouri age-65 transition and exercise the guards."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from zipfile import ZipFile

from missouri_age65_worksheet import build_missouri_age65_worksheet
from missouri_ordered_age65 import MissouriOrderedAge65Transition
from missouri_two_year_worksheet import CALC_2028, CASE_2028, RECEIPT
from missouri_worksheet import CASE
import test_risk_missouri_ordered_age65 as fixtures
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = shutil.which('soffice')


class MissouriAge65WorksheetTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Reuse the prepared Single and spouse-owner Joint source cases."""
        cls.cases = fixtures.MissouriOrderedAge65Tests
        cls.cases.setUpClass()

    def assert_settlement(self, path: Path, transition: MissouriOrderedAge65Transition) -> None:
        """Check formula tax, exact owner amounts and fractional carry against Python."""
        with Workbook(path) as workbook:
            scan_errors(workbook)
            self.assertEqual(tuple(workbook[RECEIPT][cell].value for cell in ('B3', 'B4', 'B5')), (True, True, True))
            for tab, result in ((CASE, transition.first.settlement), (CASE_2028, transition.second)):
                sheet = workbook[tab]
                self.assertEqual(sheet['B22'].value, 'Ready')
                self.assertEqual(sheet['B4'].value, result.opening.year)
                self.assertEqual(sheet['B31'].value, result.next_opening.year)
                for col, opening, closing, cents in zip(
                    'BC'[:len(result.opening.owners)], result.opening.owners, result.next_opening.owners,
                    result.funding.owner_draw_cents, strict=True,
                ):
                    self.assertEqual(sheet[f'{col}10'].value, opening.age)
                    self.assertEqual(sheet[f'{col}32'].value, closing.age)
                    self.assertEqual(Decimal(str(sheet[f'{col}12'].value)), opening.balance)
                    self.assertEqual(Decimal(str(sheet[f'{col}33'].value)), closing.balance)
                    self.assertEqual(Decimal(str(sheet[f'{col}14'].value)), Decimal(cents).scaleb(-2))
                for cell, amount in (
                    ('B17', result.opening.cash), ('B18', result.opening.tax_payable), ('B19', result.opening.bills_payable),
                    ('B24', result.funding.quote.eligible_federal_income_tax), ('B25', result.funding.quote.missouri.tax.total_tax),
                    ('B27', result.prior_tax_paid), ('B28', result.current_tax_paid), ('B29', result.prior_bills_paid),
                    ('B30', result.current_bills_paid), ('B34', result.next_opening.cash),
                    ('B35', result.next_opening.tax_payable), ('B36', result.next_opening.bills_payable),
                ):
                    self.assertAlmostEqual(sheet[cell].value, float(amount), delta=1e-8, msg=f'{tab} {cell}')
            after = workbook[CASE_2028]
            quote = transition.second.funding.quote
            self.assertEqual(Decimal(str(after['B20'].value)), Decimal(transition.second.bills_due_cents).scaleb(-2))
            self.assertAlmostEqual(after['B42'].value, quote.missouri.tax.standard_deduction, delta=1e-8)
            self.assertEqual(after['B43'].value, quote.enhanced_senior_deduction)
            self.assertEqual(after['B44'].value, 0)
            for col, owner in zip('BC'[:len(transition.facts_2028.owners)], transition.facts_2028.owners, strict=True):
                self.assertEqual(Decimal(str(after[f'{col}39'].value)), owner.cash_cost)
                self.assertEqual(after[f'{col}40'].value, int(owner.confirmed_senior_deduction))

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for the prepared age-65 worksheet')
    def test_independent_age_deductions_healthcare_and_prepared_cash_closure(self) -> None:
        """Price both profiles, test the phaseout boundary and withhold edited case facts."""
        cases = self.cases
        twin = replace(cases.joint_2028, owners=(
            replace(cases.joint_2028.owners[0], confirmed_senior_deduction=True), cases.joint_2028.owners[1],
        ))
        inputs = (
            ('single', fixtures.SINGLE, cases.single_2027, cases.single_2028, 0),
            ('indexed-single', fixtures.SINGLE, cases.single_2027, cases.single_2028, 0),
            ('joint', fixtures.JOINT, cases.joint_2027, cases.joint_2028, 60_000),
            ('two-seniors', {**fixtures.JOINT, 'E8': 63, 'E10': 65},
             replace(cases.joint_2027, year_end_ages=(64, 64)), twin, 60_000),
            ('phaseout-start', {**fixtures.SINGLE, 'D12': 75_000, 'D36': 64_000}, cases.single_2027, cases.single_2028, 0),
            ('payroll-precision', {**fixtures.SINGLE, 'D12': 30_000.01}, cases.single_2027, cases.single_2028, 0),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            approved = {}
            for name, entries, facts, health, cap in inputs:
                source = root / f'{name}-source.xlsm'
                cases.seeds().write(source, entries)
                digest = sha256(source.read_bytes()).hexdigest()
                workbook = root / f'{name}.xlsx'
                forecast = (replace(cases.forecast, federal_index=Decimal('1.026'))
                            if name == 'indexed-single' else cases.forecast)
                approved[name] = build_missouri_age65_worksheet(
                    source, workbook, forecast, facts, health, access_2028=Decimal(cap),
                )
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
                with ZipFile(workbook) as package:
                    self.assertNotIn('xl/vbaProject.bin', package.namelist())
            source = root / 'single.xlsx'
            edits = {
                'eligibility': {CASE_2028: {'B40': 0}},
                'healthcare': {CASE_2028: {'B39': 0}},
                'index': {CASE_2028: {'B15': 1.050}},
                'nominal-basis': {CALC_2028: {'B73': 700_000}},
            }
            for name, values in edits.items():
                write_values(source, root / f'{name}.xlsx', values)
            formulas = {
                'eligibility-formula': ('B40', '=1'),
                'omit-healthcare': ('B20', '=B41'),
                'prior-bills': ('B19', '=0'),
            }
            for name, (cell, expression) in formulas.items():
                cases.seeds().mutate(source, root / f'{name}.xlsx', CASE_2028, cell, expression)
            displays = {'standard-deduction-display': ('B42', 1), 'senior-deduction-display': ('B43', 6000),
                        'amt-display': ('B44', '=1+1')}
            for name, (cell, value) in displays.items():
                cases.seeds().mutate(source, root / f'{name}.xlsx', CASE_2028, cell, value)
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*approved, *edits, *formulas, *displays))],
                check=True, capture_output=True, text=True, timeout=100,
            )
            for name, receipt in approved.items():
                with self.subTest(case=name):
                    self.assert_settlement(calculated / f'{name}.xlsx', receipt)
            for name in (*edits, *formulas):
                with self.subTest(refused=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertFalse(workbook[RECEIPT]['B5'].value)
                    for tab in (CASE, CASE_2028):
                        self.assertNotEqual(workbook[tab]['B22'].value, 'Ready')
                        self.assertTrue(all(workbook[tab][cell].value is None for cell in ('B24', 'B33', 'B36')))
                    self.assertIsNone(workbook[CASE_2028]['B43'].value)
            for name in displays:
                with self.subTest(display=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    self.assertTrue(workbook[RECEIPT]['B3'].value)
                    self.assertTrue(workbook[RECEIPT]['B4'].value)
                    self.assertFalse(workbook[RECEIPT]['B5'].value)
                    for tab in (CASE, CASE_2028):
                        self.assertEqual(workbook[tab]['B22'].value, 'Prepared settlement differs')
                        self.assertTrue(all(workbook[tab][cell].value is None for cell in ('B24', 'B33', 'B36')))
            with Workbook(calculated / 'indexed-single.xlsx') as workbook:
                self.assertEqual(workbook[CALC_2028]['B71'].value, 174_420)
                self.assertEqual(workbook[CALC_2028]['C71'].value, 215_460)
            with Workbook(calculated / 'phaseout-start.xlsx') as workbook:
                self.assertEqual(workbook[CALC_2028]['B8'].value, 7_500_000)
                self.assertEqual(workbook[CASE_2028]['B43'].value, 6_000)
            with Workbook(calculated / 'two-seniors.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2028]['B43'].value, 12_000)
            with Workbook(calculated / 'payroll-precision.xlsx') as workbook:
                self.assertEqual(workbook[CASE_2028]['B16'].value, 2_295.000765)

    def test_rejects_fractional_cent_aged_policy_amount(self) -> None:
        """Exercise the integer-cent boundary if an aged policy amount changes in the source table."""
        cases = self.cases
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'single.xlsm'
            workbook = source.with_suffix('.xlsx')
            cases.seeds().write(source, fixtures.SINGLE)
            forecast = replace(cases.forecast, federal_index=Decimal('1.026'))
            with patch.dict('missouri_age65_worksheet.FEDERAL_STANDARD_DEDUCTIONS_2027', {'MFJ': (33_200, 1_701)}):
                with self.assertRaisesRegex(ValueError, 'aged deductions in whole cents'):
                    build_missouri_age65_worksheet(
                        source, workbook, forecast, cases.single_2027, cases.single_2028, access_2028=Decimal(0),
                    )
            self.assertFalse(workbook.exists())

    def test_rejects_unsupported_retired_single_before_writing_an_artifact(self) -> None:
        """Keep the unproved Single retirement path outside the prepared worksheet."""
        cases = self.cases
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'retired.xlsm'
            target = source.with_suffix('.xlsx')
            cases.seeds().write(source, {**fixtures.SINGLE, 'D10': 65})
            with self.assertRaisesRegex(ValueError, r'at least \$25,000'):
                build_missouri_age65_worksheet(
                    source, target, cases.forecast, cases.single_2027, cases.single_2028, access_2028=Decimal(0),
                )
            self.assertFalse(target.exists())
