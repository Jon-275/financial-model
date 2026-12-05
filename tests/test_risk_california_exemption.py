"""Form 540 line 32 boundaries and a withdrawal-search counterexample."""

from decimal import Decimal
from os import environ
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

from california_exemption_worksheet import exemption_credit_formula
from risk_engine.california_exemption import CaliforniaExemptionPolicy

SOFFICE = environ.get('SOFFICE_BIN') or shutil.which('soffice')


class CaliforniaExemptionTests(unittest.TestCase):
    """Price the FTB worksheet separately from the annual planner."""

    def test_whole_dollar_agi_and_partial_steps(self) -> None:
        """Each $2,500 interval starts after rounding AGI to a whole dollar."""
        policy = CaliforniaExemptionPolicy(2025, 'Single', personal=1)
        for agi, want in (
            ('-2.50', 153), ('252202.50', 153), ('252203.00', 153),
            ('252203.49', 153), ('252203.50', 147), ('252203.51', 147),
            ('254703.49', 147), ('254703.50', 141),
        ):
            with self.subTest(agi=agi):
                self.assertEqual(policy.credit(Decimal(agi)), (want, 0))

    def test_all_filing_thresholds_and_joint_and_separate_reductions(self) -> None:
        """The dated thresholds and counts affect both width and size of a step."""
        for status, agi_limit, personal, interval, full in (
            ('Single', 260778, 1, 2500, 158),
            ('MFS', 260778, 1, 1250, 158),
            ('HOH', 391173, 1, 2500, 158),
            ('MFJ', 521561, 2, 2500, 316),
            ('QSS', 521561, 2, 2500, 316),
        ):
            with self.subTest(status=status):
                policy = CaliforniaExemptionPolicy(2026, status, personal=personal)
                self.assertEqual(policy.threshold, agi_limit)
                self.assertEqual(policy.credit(agi_limit), (full, 0))
                self.assertEqual(policy.credit(agi_limit + interval), (full - 6 * personal, 0))
                self.assertEqual(policy.credit(agi_limit + interval + 1), (full - 12 * personal, 0))

    def test_age_blindness_and_dependent_groups_have_separate_floors(self) -> None:
        """Spent adult credit cannot be counted against any dependent credit."""
        policy = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2, senior=1, blind=1, dependents=2)
        self.assertEqual(policy.credit(521561), (632, 982))
        self.assertEqual(policy.credit(521562), (608, 970))
        self.assertEqual(policy.credit(521561 + 27 * 2500), (0, 658))
        self.assertEqual(policy.credit(521561 + 82 * 2500), (0, 0))

    def test_phaseout_events_stop_when_both_credits_are_exhausted(self) -> None:
        """Only the half-dollar points where any group changes enter a search."""
        policy = CaliforniaExemptionPolicy(2025, 'Single', personal=1, dependents=1)
        cutoffs = policy.agi_cutoffs()
        self.assertEqual(len(cutoffs), 80)
        self.assertEqual(cutoffs[:2], (Decimal('252203.50'), Decimal('254703.50')))
        self.assertEqual(cutoffs[-1], Decimal('449703.50'))
        for event in cutoffs:
            self.assertGreater(sum(policy.credit(event - Decimal('0.01'))), sum(policy.credit(event)))
            self.assertEqual(policy.credit(event), policy.credit(event + Decimal('0.01')))
        self.assertEqual(CaliforniaExemptionPolicy(2025, 'Single', personal=0).agi_cutoffs(), ())

    def test_rejects_unknown_year_status_and_unconfirmed_counts(self) -> None:
        """A future forecast and invalid eligibility facts cannot use a dated table."""
        for year, status, count in ((2027, 'MFJ', 2), (2026, 'Joint', 2), (2026, 'Single', 2),
                                    (2026, 'Single', -1), (2026, 'MFJ', True)):
            with self.subTest(year=year, status=status, count=count), self.assertRaises(ValueError):
                CaliforniaExemptionPolicy(year, status, personal=count)
        with self.assertRaises(ValueError):
            CaliforniaExemptionPolicy(2025, 'Single', personal=1).credit(Decimal('NaN'))

    def test_a_credit_step_can_hide_a_funded_withdrawal_between_endpoints(self) -> None:
        """Reachable funds on the near side of a step survive a failed capacity quote."""
        policy = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)
        agi_before_draw = Decimal('521551.00')
        spending_less_other_cash = Decimal('9.00')

        def margin(draw: Decimal) -> Decimal:
            """Isolate the real credit change with a 10% other-tax slope."""
            credit_before = sum(policy.credit(agi_before_draw))
            credit_after = sum(policy.credit(agi_before_draw + draw))
            return draw * Decimal('.9') - spending_less_other_cash + credit_after - credit_before

        self.assertLess(margin(Decimal('0.00')), 0)
        self.assertLess(margin(Decimal('9.99')), 0)
        self.assertEqual(margin(Decimal('10.00')), 0)
        self.assertGreater(margin(Decimal('10.49')), 0)
        self.assertLess(margin(Decimal('10.50')), 0)
        self.assertLess(margin(Decimal('11.00')), 0)


class CaliforniaExemptionWorksheetTests(unittest.TestCase):
    """Evaluate the worksheet expression against hand-priced Form 540 examples."""

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_formula_quotes_match_statutory_examples_after_recalculation(self) -> None:
        """Run the same worksheet formula at fractional steps and exhausted credits."""
        assert SOFFICE is not None
        cases = (
            (252203.49, 252203, 2500, 1, 153, 0, 0, 153),
            (252203.50, 252203, 2500, 1, 153, 0, 0, 147),
            (262028.49, 260778, 1250, 1, 158, 0, 0, 152),
            (262028.50, 260778, 1250, 1, 158, 0, 0, 146),
            (521561.50, 521561, 2500, 4, 632, 2, 982, 1578),
            (588562, 521561, 2500, 4, 632, 2, 982, 658),
            (724062, 521561, 2500, 4, 632, 2, 982, 0),
        )
        with TemporaryDirectory() as scratch:
            directory = Path(scratch)
            source = directory / 'exemptions.xlsx'
            target = directory / 'output'
            target.mkdir()
            book = Workbook()
            sheet = book.active
            for row, case in enumerate(cases, 1):
                for column, value in enumerate(case[:-1], 1):
                    sheet.cell(row, column, value)
                sheet[f'H{row}'] = '=' + exemption_credit_formula(
                    *(f'{column}{row}' for column in 'ABCDEFG'),
                )
            book.save(source)
            subprocess.run([
                SOFFICE, f'-env:UserInstallation={(directory / "profile").as_uri()}',
                '--headless', '--convert-to', 'xlsx', '--outdir', str(target), str(source),
            ], capture_output=True, check=True, timeout=60)
            with (target / source.name).open('rb') as output:
                cached = load_workbook(output, data_only=True)
                self.assertEqual(
                    [cached.active[f'H{row}'].value for row in range(1, len(cases) + 1)],
                    [case[-1] for case in cases],
                )
