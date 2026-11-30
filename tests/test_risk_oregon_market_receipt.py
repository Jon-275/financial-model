"""Exercise the Oregon receipt in a spreadsheet recalculation."""

from contextlib import closing
from decimal import Decimal
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter

from author_model import author
from model_plan import _arguments
from oregon_market_receipt import COVERAGE, MATCHES, SHEET, STATUS, TRIAL_YEARS, configure
from oregon_year_context import DATED_SCHEDULE, _dated_schedule
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from test_risk_oregon_year_context import Author
from workbook_recalc import recalculate


SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')


class OregonMarketReceiptTests(unittest.TestCase):
    def test_writer_is_opt_in_and_versioned(self) -> None:
        """Keep the past preview and catalog flags independent from the receipt."""
        args = ['source.xlsx', 'plan.json']
        self.assertFalse(_arguments(args).test_oregon_market_receipt)
        self.assertFalse(_arguments(['--test-oregon-annual-preview', *args]).test_oregon_market_receipt)
        self.assertTrue(_arguments(['--test-oregon-market-receipt', *args]).test_oregon_market_receipt)

    def workbook(self, target: Path) -> tuple[str, str, str]:
        """Provide a short fictional base plan and a complete age-105 stress calendar."""
        model = Author()
        model.native_names = {}
        model.cells = {
            'Inputs': {'B4': 1, 'B8': 101, 'B53': 103, 'B130': 2026, 'B136': 'OR', 'B137': 'Joint'},
            'Projection': {'B6': 2027, 'B7': 2028},
            'Trial_Inputs': {'B70': 5, 'B130': 2026},
            'Trial_Projection': {f'B{row}': year for row, year in enumerate(range(2027, 2031), 6)},
            'Risk_Trials': {'B3': 2204},
            'Market_Paths': {'D3': 5, **{f'A{row}': year for row, year in enumerate(range(2027, 2031), 7)}},
        }
        forecasts = tuple(OregonIndexedIncomeForecast(year=year, observed_through_year=2026,
                         cpi_u_average=Decimal(330 + year - 2028)) for year in range(2028, 2031))
        fields, schedule_end = _dated_schedule(model, forecasts)
        payroll_year = get_column_letter(len(fields) + 1)
        fields['payroll_year'] = payroll_year
        for row, year in enumerate(range(2027, 2031), 2):
            model.put(DATED_SCHEDULE, f'{payroll_year}{row}', year)
        configure(model, schedule_end=schedule_end, annual_end=11, schedule_columns=fields,
                  same_year_fields=frozenset(('payroll_year',)))
        self.assertEqual(set(model.native_names[SHEET]), {
            'OregonReceiptCoverage', 'OregonReceiptMatches', 'OregonLiveReceipt', 'OregonSavedReceipt',
            'OregonTrialPolicyYears',
        })
        for formula in (value for value in model.cells[SHEET].values() if isinstance(value, str) and value.startswith('=')):
            self.assertLess(len(formula), 8_192)
        author({'order': list(model.cells), 'cells': model.cells}, target)
        return (payroll_year, model.native_names[SHEET]['OregonLiveReceipt'],
                model.native_names[SHEET]['OregonSavedReceipt'])

    @unittest.skipUnless(SOFFICE, 'Calc is required to verify Oregon workbook freshness')
    def test_receipt_matches_then_rejects_stale_types_and_year_aliases(self) -> None:
        """Recalculate after changes without invoking a workbook macro."""
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            out = folder / 'recalculated'
            out.mkdir()
            source = folder / 'current.xlsx'
            payroll_year, live_range, saved_range = self.workbook(source)

            def inspect(path: Path, number: int) -> tuple[Path, tuple[object, ...]]:
                """Recalculate one workbook and read the receipt gates."""
                changed = recalculate(path, out, folder / f'profile-{number}', str(SOFFICE), 30)
                with closing(load_workbook(changed, data_only=True, read_only=True)) as cached:
                    view = cached[SHEET]
                    return changed, tuple(view[cell].value for cell in (COVERAGE, STATUS, MATCHES, TRIAL_YEARS))

            current, controls = inspect(source, 0)
            self.assertEqual(controls, (True, 'missing', False, True))
            good = folder / 'matching.xlsx'
            with closing(load_workbook(current, data_only=True)) as cached, closing(load_workbook(source)) as raw:
                live = cached[SHEET][live_range.replace('$', '')]
                saved = raw[SHEET][saved_range.replace('$', '')]
                for in_row, out_row in zip(live, saved, strict=True):
                    for incoming, outgoing in zip(in_row, out_row, strict=True):
                        outgoing.value = incoming.value
                raw.save(good)
            _, controls = inspect(good, 1)
            self.assertEqual(controls, (True, 'matching', True, True))

            for number, (sheet, cell, value, expected) in enumerate((
                (DATED_SCHEDULE, 'E5', '332.01', (True, 'stale', False, True)),
                (DATED_SCHEDULE, 'A5', None, (False, 'invalid', False, False)),
                (DATED_SCHEDULE, 'A5', '2030', (False, 'invalid', False, False)),
                (DATED_SCHEDULE, 'A5', '=2030', (False, 'invalid', False, False)),
                (DATED_SCHEDULE, f'{payroll_year}5', 2029, (False, 'invalid', False, False)),
                (DATED_SCHEDULE, 'A5', 2029, (False, 'invalid', False, False)),
                (DATED_SCHEDULE, 'A3', 2029, (False, 'invalid', False, False)),
                ('Projection', 'B7', 2029, (False, 'invalid', False, False)),
                ('Trial_Projection', 'B7', 2029, (True, 'matching', True, False)),
                ('Market_Paths', 'A8', 2029, (True, 'matching', True, False)),
                ('Trial_Inputs', 'B70', 4, (True, 'matching', True, False)),
                ('Risk_Trials', 'B3', 2050, (True, 'matching', True, False)),
                (SHEET, saved_range.replace('$', '').split(':')[0], '=E6', (True, 'stale', False, True)),
                ('Inputs', 'B53', 106, (False, 'invalid', False, False)),
            ), 2):
                with self.subTest(sheet=sheet, cell=cell, value=value):
                    modified = folder / f'modified-{number}.xlsx'
                    with closing(load_workbook(good)) as raw:
                        raw[sheet][cell] = value
                        raw.save(modified)
                    _, actual = inspect(modified, number)
                    self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
