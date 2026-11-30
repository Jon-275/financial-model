"""Exercise dated Oregon quote references in the workbook and in Calc."""

from decimal import Decimal
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import unittest

from openpyxl.utils.cell import get_column_letter

from author_model import author
from healthcare import _tables
from model_plan import _arguments
from oregon_year_context import DATED_SCHEDULE, QUOTES, TRIAL_QUOTES, OregonYearContext, configure
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax
from workbook_recalc import recalculate
from xlsx_read import Workbook


SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
FORECAST = OregonIndexedIncomeForecast(
    year=2028, observed_through_year=2026, cpi_u_average=Decimal('330'),
)


class Author:
    """Capture the same worksheet additions accepted by the model packager."""

    def __init__(self) -> None:
        """Build a disposable, empty workbook plan."""
        self.MODULES: list[str] = []
        self.cells: dict[str, dict[str, str | int | float]] = {}

    def put(self, sheet: str, address: str, value: str | int | float, _style: str | None = None) -> None:
        """Store the authored cell."""
        self.cells.setdefault(sheet, {})[address] = value

    def row(self, sheet: str, row: int, values: tuple[str | int | float, ...], style: str) -> None:
        """Store a table heading row accepted by the healthcare author."""
        for column, value in enumerate(values, 1):
            self.put(sheet, f'{get_column_letter(column)}{row}', value, style)


class OregonYearContextTests(unittest.TestCase):
    """Verify each quote binds a specific year, household and tax schedule."""

    def test_quote_references_follow_the_named_ledger(self) -> None:
        """Keep each row's source links and active household in its own ledger."""
        base = OregonYearContext(6)
        trial = OregonYearContext(7, trial=True)
        self.assertEqual(base.projection('B'), 'Projection!$B$6')
        self.assertEqual(trial.projection('B'), 'Trial_Projection!$B$7')
        self.assertEqual(trial.healthcare('O'), 'Trial_Healthcare!$O$7')
        self.assertIn('Trial_Inputs!$B$136', trial.active)
        self.assertIn('Trial_Inputs!$B$70', trial.active)
        self.assertNotIn('Oregon_Funding!', trial.active)
        for row in (5, 131, True):
            with self.subTest(row=row), self.assertRaises(ValueError):
                OregonYearContext(row)

    def test_dated_context_is_opt_in(self) -> None:
        """Keep each legacy compiler mode on its original output plan."""
        args = ['source.xlsx', 'plan.json']
        self.assertFalse(_arguments(args).test_oregon_dated_context)
        self.assertFalse(_arguments(['--test-oregon-annual-preview', *args]).test_oregon_dated_context)
        self.assertTrue(_arguments(['--test-oregon-dated-context', *args]).test_oregon_dated_context)

    def test_opt_in_schedule_rejects_duplicate_years(self) -> None:
        """A forecast is unique and cannot supersede the reviewed 2027 schedule."""
        for forecasts in ((FORECAST, FORECAST), (
            OregonIndexedIncomeForecast(year=2027, observed_through_year=2026, cpi_u_average=Decimal('330')),
        )):
            with self.subTest(forecasts=forecasts), self.assertRaises(ValueError):
                configure(Author(), forecasts, end=7)

    def test_dated_schedule_rejects_forecasts_before_2027(self) -> None:
        """Reject years before the reviewed schedule at the diagnostic boundary."""
        before = OregonIndexedIncomeForecast(year=2026, observed_through_year=2025, cpi_u_average=Decimal('325'))
        with self.assertRaisesRegex(ValueError, 'unique year after 2027'):
            configure(Author(), (before,), end=7)

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for dated workbook parity')
    def test_calc_uses_distinct_dated_records_and_withholds_missing_or_inactive_quotes(self) -> None:
        """Read future rows from the named date and settle no ledger in diagnostic mode."""
        model = Author()
        _tables(model)
        configure(model, (FORECAST,), end=8)
        for sheet in (QUOTES, TRIAL_QUOTES):
            self.assertEqual(sum(str(value).startswith('=') for value in model.cells[sheet].values()), 48)
        model.cells.update({
            'Inputs': {'B70': 4, 'B136': 'OR'},
            'Trial_Inputs': {'B70': 3, 'B136': 'OR'},
            'Projection': {},
            'Trial_Projection': {},
            'Healthcare': {},
            'Trial_Healthcare': {},
        })
        # Base and trial deliberately use different fiscal years at row 6.
        cases = (
            (False, 6, 2027, 'Single', 63_840, 5_412.80, 15_960, 7_475.552),
            (False, 7, 2028, 'Single', 66_000, 6_000, 15_960, 0),
            (True, 6, 2028, 'MFJ', 87_000, 7_000, 21_640, 0),
            (True, 7, 2029, 'MFJ', 90_000, 8_000, 21_640, 0),
            (True, 8, 2028, 'MFJ', 90_000, 8_000, 21_640, 0),
        )
        for trial, row, year, filing, agi, federal, fpl, _ in cases:
            prefix = 'Trial_' if trial else ''
            for col, value in {'B': year, 'C': 60, 'D': 61, 'F': filing, 'N': 0, 'AG': 0, 'AI': 0,
                               'AK': agi, 'AN': federal, 'AO': 0, 'AP': 0, 'AQ': 0, 'AR': 0}.items():
                model.cells[prefix + 'Projection'][f'{col}{row}'] = value
            for col, value in {'M': 10_000, 'N': 14_000, 'O': fpl, 'T': 'OK'}.items():
                model.cells[prefix + 'Healthcare'][f'{col}{row}'] = value
        model.cells['Projection'].update({'B8': 2028, 'AN8': -1, 'AO8': 0, 'AQ8': 8000})

        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder / 'source.xlsx'
            target = folder / 'saved'
            target.mkdir()
            author({'order': list(model.cells), 'cells': model.cells}, source)
            saved = recalculate(source, target, folder / 'profile', str(SOFFICE), 45)
            with Workbook(saved) as book:
                self.assertEqual(book[DATED_SCHEDULE]['A2'].value, 2027)
                for trial, row, year, filing, agi, federal, _fpl, credit in cases[:3]:
                    sheet = book[TRIAL_QUOTES if trial else QUOTES]
                    basis = (OregonIncomeBasis.LEGISLATIVE_REVENUE_2026 if year == 2027
                             else OregonIncomeBasis.STATUTORY_INDEX_FORECAST)
                    price = estimate_oregon_income_tax(
                        year, filing,
                        OregonIncomeInputs(
                            federal_agi=agi, federally_taxable_social_security=0,
                            federal_tax=OregonFederalTaxInputs(
                                federal_form_1040_line_22=federal, allowable_aca_premium_credit=credit),
                            primary_age=60, spouse_age=61 if filing == 'MFJ' else None,
                        ),
                        basis=basis if year == 2027 else None, forecast=FORECAST if year == 2028 else None,
                    )
                    with self.subTest(trial=trial, row=row, year=year):
                        self.assertEqual(sheet[f'A{row}'].value, year)
                        self.assertEqual(sheet[f'C{row}'].value, 'OK')
                        self.assertEqual(sheet[f'D{row}'].value, basis.value)
                        self.assertAlmostEqual(sheet[f'G{row}'].value, credit, places=7)
                        self.assertAlmostEqual(sheet[f'O{row}'].value, price.income_tax, places=7)
                trial = book[TRIAL_QUOTES]
                self.assertEqual(trial['C7'].value, 'No unique Oregon tax schedule for this year')
                for address in ('O7', 'A8', 'C8', 'O8'):
                    self.assertIn(trial[address].value, (None, ''))
                self.assertEqual(book[QUOTES]['C8'].value, 'Check Oregon federal tax inputs')
                self.assertIn(book[QUOTES]['O8'].value, (None, ''))

            # A user-edited diagnostic copy must also reject duplicate dates
            # and keep a populated ledger blank when its selector is elsewhere.
            model.cells[DATED_SCHEDULE]['A3'] = 2027
            model.cells['Trial_Inputs']['B136'] = 'FL'
            changed = folder / 'wrong-schedule.xlsx'
            author({'order': list(model.cells), 'cells': model.cells}, changed)
            replay = recalculate(changed, target, folder / 'second-profile', str(SOFFICE), 45)
            with Workbook(replay) as book:
                self.assertEqual(book[QUOTES]['C6'].value, 'No unique Oregon tax schedule for this year')
                self.assertIn(book[QUOTES]['O6'].value, (None, ''))
                self.assertIn(book[TRIAL_QUOTES]['C6'].value, (None, ''))

            model.cells[DATED_SCHEDULE]['A3'] = 2028
            model.cells['Trial_Inputs']['B136'] = 'OR'
            model.cells['Healthcare'].update({'N6': 0, 'T6': 'Missing ACA quote'})
            wrong_health = folder / 'missing-marketplace-benchmark.xlsx'
            author({'order': list(model.cells), 'cells': model.cells}, wrong_health)
            replay = recalculate(wrong_health, target, folder / 'third-profile', str(SOFFICE), 45)
            with Workbook(replay) as book:
                self.assertEqual(book[QUOTES]['C6'].value, 'Check Oregon healthcare inputs')
                for address in ('G6', 'O6', 'P6'):
                    self.assertIn(book[QUOTES][address].value, (None, ''))
                self.assertEqual(book[TRIAL_QUOTES]['C6'].value, 'OK')
