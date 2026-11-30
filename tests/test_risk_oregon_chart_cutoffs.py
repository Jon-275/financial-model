"""Compare Oregon chart inversions to actual independent and Calc tax quotes."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as Author
from openpyxl.utils.cell import get_column_letter

from oregon_candidate_worksheet import schedule_cells
from oregon_chart_cutoffs import OregonChartCutoff, chart_cutoff_formulas, oregon_chart_cutoff
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import OregonIncomeBasis, _FEDERAL_SUBTRACTION_CAPS
from risk_engine.tax import TaxInputs, TaxTables, YearTax
from state_policy import FLORIDA_POLICY
from test_risk_oregon_year_context import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


_NOMINAL = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026


class OregonChartCutoffTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the released fictional federal schedules and incremental rates."""
        root = Path(__file__).resolve().parents[1]
        with Workbook(root / 'workbook/retirement-model.xlsm') as book:
            cls.cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def price(self, federal: YearTax, ages: tuple[int, int], agi: float,
              forecast: OregonIndexedIncomeForecast | None) -> float:
        """Use the existing candidate's Oregon taxable income as the comparison oracle."""
        year, filing = federal.tax_year, federal.filing_status
        assert year is not None and filing is not None
        pricer = OregonCandidatePricer(
            year=year, filing_status=filing, federal_tax=federal, income=TaxInputs(agi),
            primary_age=ages[0], spouse_age=ages[1] if filing == 'MFJ' else None,
            income_forecast=forecast, aca_actual=0, aca_benchmark=0, aca_fpl=0,
        )
        return pricer.price(traditional_draw=0, conversion=0, realized_gain=0).oregon.taxable_income

    def check_neighbors(self, cutoff: OregonChartCutoff, federal: YearTax, ages: tuple[int, int], edge: float,
                        forecast: OregonIndexedIncomeForecast | None) -> int:
        """Witness the strict chart predicate on both sides of the earliest crossing cent."""
        ranks = range(cutoff.lower_agi_cent, cutoff.upper_agi_cent + 1)
        prices = [self.price(federal, ages, rank / 100, forecast) for rank in ranks]
        self.assertLessEqual(prices[0], edge)
        self.assertGreater(prices[-1], edge)
        first = next(index for index, amount in enumerate(prices) if amount > edge)
        self.assertTrue(all(amount > edge for amount in prices[first:]))
        return ranks[first]

    def forecast(self, year: int, average: str) -> OregonIndexedIncomeForecast:
        """Create a deliberate Oregon CPI assumption unrelated to path inflation."""
        return OregonIndexedIncomeForecast(year=year, observed_through_year=2026, cpi_u_average=Decimal(average))

    def test_nominal_root_and_indexed_cap_jump_use_different_boundary_inclusion(self) -> None:
        """A smooth exact-dollar root crosses later, while a cap can cross at its threshold."""
        no_tax = self.tables.for_year(2027, .02, 1.02, 'Single', 62, 0)
        cutoff = oregon_chart_cutoff(federal=no_tax, joint=False, state_deduction=2_910,
                                    chart_edge=11_400, cap_values=_FEDERAL_SUBTRACTION_CAPS)
        self.assertEqual(cutoff.agi, 14_310)
        self.assertEqual(self.check_neighbors(cutoff, no_tax, (62, 0), 11_400, None), 1_431_001)

        forecast = self.forecast(2048, '350')
        senior = self.tables.for_year(2048, .02, 1.25, 'Single', 82, 0)
        cutoff = oregon_chart_cutoff(federal=senior, joint=False, state_deduction=4_390,
                                    chart_edge=125_000, cap_values=forecast.federal_subtraction_caps)
        self.assertEqual(cutoff.agi, 135_000)
        self.assertEqual(self.check_neighbors(cutoff, senior, (82, 0), 125_000, forecast), 13_500_000)

    def test_phaseout_and_fully_phased_out_amt_can_drive_state_cutoff(self) -> None:
        """Check both affine AMT branches before and after the exemption vanishes."""
        base = self.tables.for_year(2027, 0, 1, 'Single', 62, 0)
        federal = replace(base, _amt_exemption=2_000, _amt_phaseout=8_000, _amt_threshold=5_000)
        # During phaseout, 50% of the amount above $8,000 reduces the $2,000
        # exemption. The upper AMT rate then leaves net income of .58*AGI + $1,780.
        for edge, expected, first in ((4_550, 5_680 / .58, 979_311), (11_400, 14_210 / .72, 1_973_612)):
            with self.subTest(edge=edge):
                cutoff = oregon_chart_cutoff(federal=federal, joint=False, state_deduction=2_910,
                                            chart_edge=edge, cap_values=_FEDERAL_SUBTRACTION_CAPS)
                self.assertAlmostEqual(cutoff.agi, expected)
                self.assertEqual(self.check_neighbors(cutoff, federal, (62, 0), edge, None), first)

    def test_unsupported_tax_curve_and_missing_caps_fail_closed(self) -> None:
        """Guard the inversion against mismatched filing or a nonincreasing net curve."""
        federal = self.tables.for_year(2027, 0, 1, 'Single', 62, 0)
        base = dict(federal=federal, joint=False, state_deduction=2_910, chart_edge=4_550,
                    cap_values=_FEDERAL_SUBTRACTION_CAPS)
        for updates in (
            {'joint': True}, {'federal': replace(federal, tax_year=None)},
            {'state_deduction': -1}, {'chart_edge': False}, {'cap_values': (0,)},
            {'cap_values': (8_750, 9_000, 5_250, 3_500, 1_750, 0)},
            {'federal': replace(federal, _amt_upper_rate=.9)},
        ):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                oregon_chart_cutoff(**(base | updates))

    @skipUnless(SOFFICE, 'LibreOffice is required for worksheet parity')
    def test_calc_matches_independent_quotes_across_fiscal_indices_and_ages(self) -> None:
        """Exercise the same workbook expression with varied dates, rates, ages and caps."""
        assert SOFFICE is not None
        cases = (
            (2027, 'Single', (62, 0), .02, 1.02, None, 1),
            (2028, 'MFJ', (67, 66), .03, 1.0909, '330', 1),
            (2048, 'Single', (82, 0), .02, .85, '550', 1),
            (2048, 'Single', (82, 0), .02, 1.25, '350', 2),
            (2060, 'MFJ', (95, 90), -.10, .65, '550', 2),
        )
        for stress_amt in (False, True):
            with self.subTest(stress_amt=stress_amt), TemporaryDirectory(prefix='oregon-chart-cutoff-') as folder:
                root = Path(folder)
                author = Author()
                cuts = author.active
                cuts.title = 'Cutoffs'
                table = author.create_sheet('Tax_Tables')
                tax_cells = self.cells | ({'B236': 2_000, 'B238': 8_000, 'B239': 5_000} if stress_amt else {})
                for cell, value in tax_cells.items():
                    table[cell] = value
                tables = TaxTables.from_cells(tax_cells, state_policy=FLORIDA_POLICY)
                checked = []
                input_names = ('year', 'filing', 'target', 'federal_deduction', 'federal_index', 'federal_inflation')
                for line, (year, filing, ages, inflation, index, cpi, band) in enumerate(cases, 1):
                    federal = tables.for_year(year, inflation, index, filing, *ages)
                    forecast = self.forecast(year, cpi) if cpi is not None else None
                    schedule = (schedule_cells(basis=_NOMINAL) if forecast is None
                                else schedule_cells(forecast=forecast, tax_year=year))
                    joint = filing == 'MFJ'
                    deduction_row = 9 if joint else 8
                    deduction = schedule[f'B{deduction_row}'] + sum(age >= 65 for age in ages) * schedule[f'C{deduction_row}']
                    edge = schedule[f'A{(27 if joint else 21) + band}']
                    caps = tuple(schedule[f'D{number}'] for number in range(13, 19))
                    refs = {key: f'{get_column_letter(col)}{line}' for col, key in enumerate(input_names, 1)}
                    for col, value in enumerate((year, filing, deduction + edge, federal.federal_deduction, index, inflation,
                                                 *caps), 1):
                        cuts.cell(line, col, value)
                    schedules = {f'D{row}': f'{get_column_letter(col)}{line}'
                                 for col, row in enumerate(range(13, 19), 7)}
                    results = ('federal_factor', 'ordinary_cutoff', 'amt_cutoff', 'cap_cutoff', 'agi_cutoff',
                               'lower_agi_cent', 'upper_agi_cent')
                    refs.update({key: f'{get_column_letter(col)}{line}' for col, key in enumerate(results, 13)})
                    for key, formula in chart_cutoff_formulas(refs.__getitem__, schedules.__getitem__).items():
                        self.assertLess(len(formula), 3500)
                        cuts[refs[key]] = '=' + formula
                    cutoff = oregon_chart_cutoff(federal=federal, joint=joint, state_deduction=deduction,
                                                chart_edge=edge, cap_values=caps)
                    checked.append((refs, cutoff, federal, ages, edge, forecast))

                source = root / 'cutoffs.xlsx'
                author.save(source)
                saved = recalculate(source, root / 'recalculated', root / 'profile', SOFFICE, 90)
                with Workbook(saved) as book:
                    for refs, expected, federal, ages, edge, forecast in checked:
                        sheet = book['Cutoffs']
                        actual = OregonChartCutoff(*(sheet[refs[key]].value for key in
                                                    ('agi_cutoff', 'lower_agi_cent', 'upper_agi_cent')))
                        self.assertAlmostEqual(actual.agi, expected.agi, places=7)
                        self.assertEqual(self.check_neighbors(actual, federal, ages, edge, forecast),
                                         self.check_neighbors(expected, federal, ages, edge, forecast))
