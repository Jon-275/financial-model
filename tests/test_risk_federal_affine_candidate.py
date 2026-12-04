"""Reconcile exact candidate curves to the existing dated federal calculation."""

from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import unittest

from risk_engine.federal_affine_candidate import FederalCurveInputs, price_federal_curves
from risk_engine.missouri_editable_affine import AffineDollars
from risk_engine.piecewise_affine import PiecewiseDollars
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY
from xlsx_read import Workbook


class FederalAffineCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the real workbook's current federal rates and deduction amounts."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as workbook:
            cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.federal = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        cls.california = TaxTables.from_cells(cells, state_policy=CALIFORNIA_POLICY)

    def test_direct_quotes_match_single_and_joint_across_funding_crossings(self) -> None:
        """Price signed gains, tiered Social Security, stacked gains, payroll, NIIT and AMT."""
        start, stop = 0, 90_000_001
        gross = PiecewiseDollars.affine(start, stop, AffineDollars(0, Decimal('.01')))
        taxable_draw = gross.minimum(12_000)
        pre_tax_draw = gross - taxable_draw
        conversion = (pre_tax_draw.scaled(-1) + 7000).maximum(0)
        gain = pre_tax_draw.scaled(Decimal('.12')) + taxable_draw.scaled(Decimal('-.25'))
        inputs = FederalCurveInputs(
            ordinary_income=18_000, traditional_draw=pre_tax_draw, conversion=conversion, realized_gain=gain,
            qualified_dividends=7000, investment_interest=500, tax_exempt_interest=400,
            social_security=28_000, payroll_tax=1100, opening_federal_loss=2100,
        )
        direct_inputs = TaxInputs(18_000, qualified_dividends=7000, investment_interest=500,
                                  tax_exempt_interest=400, social_security=28_000, payroll_tax=1100,
                                  opening_federal_loss=2100)
        fields = ('agi', 'taxable_ss', 'federal_loss', 'aca_magi', 'ordinary_before_ss', 'provisional_income',
                  'ordinary_income', 'ordinary_taxable', 'federal_ordinary', 'federal_gains', 'niit', 'amt',
                  'federal_capital_income', 'amt_taxable', 'amt_preferential', 'amt_tentative', 'total_tax')
        for filing, spouse in (('Single', 0), ('MFJ', 62)):
            year = self.federal.for_year(2027, 0, 1, filing, 63, spouse)
            result = price_federal_curves(year, inputs, start=start, stop=stop)
            for name in ('agi', 'ordinary_taxable', 'federal_gains', 'amt', 'niit', 'total_tax'):
                self.assertLess(len(getattr(result, name).pieces), 100)
            self.assertGreater(result.niit.at(stop - 1), 0)
            cents = {0, 1, 1_200_000, 1_900_000, 22_500_000, 30_000_000, stop - 1}
            cents.update(cent for name in fields for piece in getattr(result, name).pieces
                         for cent in (piece.start - 1, piece.start, piece.start + 1) if start <= cent < stop)
            for cent in cents:
                direct = year.evaluate(direct_inputs, float(pre_tax_draw.at(cent)), float(conversion.at(cent)),
                                       float(gain.at(cent)))
                for name in fields:
                    with self.subTest(filing=filing, cent=cent, field=name):
                        self.assertAlmostEqual(float(getattr(result, name).at(cent)), getattr(direct, name), places=7)

    def test_high_capital_income_can_trigger_adjusted_minimum_tax(self) -> None:
        """Price positive AMT after stacking preferential income at a fixed high-income case."""
        cases = (('Single', 0, 200_000, 550_000, 15_625), ('MFJ', 62, 450_000, 900_000, 36_188))
        for filing, spouse, ordinary, gain, amt in cases:
            tables = self.federal.for_year(2027, 0, 1, filing, 63, spouse)
            gain_curve = PiecewiseDollars.affine(0, 3, AffineDollars(Decimal(gain) - Decimal('.01'), Decimal('.01')))
            quote = price_federal_curves(tables, FederalCurveInputs(ordinary_income=ordinary, realized_gain=gain_curve),
                                         start=0, stop=3)
            self.assertAlmostEqual(float(quote.amt.at(1)), amt)
            for cent in range(3):
                direct = tables.evaluate(TaxInputs(ordinary), 0, 0, float(gain_curve.at(cent)))
                self.assertAlmostEqual(float(quote.total_tax.at(cent)), direct.total_tax)

    def test_senior_deduction_phaseout_keeps_the_underlying_agi(self) -> None:
        """Use precisely the federal bonus through 2028 and leave its AMT addback in place."""
        source = FederalCurveInputs(ordinary_income=160_000)
        for year, count, deduction in ((2028, 1, 5400), (2028, 2, 10_800), (2029, 2, 0)):
            tables = self.federal.for_year(year, 0, 1, 'MFJ', 68, 65)
            active = price_federal_curves(tables, source, start=0, stop=2, enhanced_senior_count=count)
            self.assertEqual(active.agi.at(0), 160_000)
            self.assertEqual(active.enhanced_senior_deduction.at(0), deduction)
            self.assertEqual(active.regular_deduction.at(0), Fraction(Decimal(str(tables.federal_deduction))) + deduction)
            plain = price_federal_curves(tables, source, start=0, stop=2)
            self.assertEqual(active.amt_taxable.at(0), plain.amt_taxable.at(0))

    def test_signed_loss_can_leave_zero_income_tax(self) -> None:
        """Keep an unused opening loss and keep payroll separate from taxable income."""
        tables = self.federal.for_year(2027, 0, 1, 'Single', 50, 0)
        inputs = FederalCurveInputs(ordinary_income=4000, realized_gain=-2_000, opening_federal_loss=8000, payroll_tax=300)
        quote = price_federal_curves(tables, inputs, start=3, stop=4)
        self.assertEqual(quote.federal_capital_income.at(3), -3000)
        self.assertEqual(quote.federal_loss.at(3), 10_000)
        self.assertEqual(quote.agi.at(3), 1000)
        self.assertEqual(quote.total_tax.at(3), 300)

    def test_configured_rate_steps_preserve_exact_cash_and_genuine_shortfall(self) -> None:
        """Price the published .10 and .02 Joint increments without a spurious extra cent."""
        cells = {**self.federal._cells, 'D6': .10, 'D7': .02}
        tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        year = tables.for_year(2027, 0, 1, 'MFJ', 63, 62)
        inputs = FederalCurveInputs(ordinary_income=59_800)
        result = price_federal_curves(year, inputs, start=0, stop=1)
        exact_cash = PiecewiseDollars.constant(0, 1, 2680)
        short_cash = PiecewiseDollars.constant(0, 1, Decimal('2679.99999999999999'))
        self.assertEqual(result.federal_ordinary.at(0), 2680)
        self.assertEqual((exact_cash - result.total_tax).at(0), 0)
        self.assertEqual((short_cash - result.total_tax).at(0), Fraction(-1, 10**14))

        changed_tables = TaxTables.from_cells({**cells, 'D7': .0200000000000003}, state_policy=FLORIDA_POLICY)
        updated = price_federal_curves(changed_tables.for_year(2027, 0, 1, 'MFJ', 63, 62), inputs, start=0, stop=1)
        self.assertEqual((exact_cash - updated.total_tax).at(0), Fraction(-3, 10**13))

    def test_invalid_shape_or_state_schedule_fails_before_pricing(self) -> None:
        """Reject mismatched or incomplete candidate inputs without a partial curve."""
        federal = self.federal.for_year(2027, 0, 1, 'Single', 50, 0)
        state = self.california.for_year(2027, 0, 1, 'Single', 50, 0)
        with self.assertRaisesRegex(ValueError, 'federal-only'):
            price_federal_curves(state, FederalCurveInputs(ordinary_income=1000), start=0, stop=4)
        with self.assertRaisesRegex(ValueError, 'senior'):
            price_federal_curves(federal, FederalCurveInputs(ordinary_income=1000), start=0, stop=4, enhanced_senior_count=1)
        with self.assertRaisesRegex(ValueError, 'nonnegative'):
            price_federal_curves(federal, FederalCurveInputs(ordinary_income=1000, conversion=-1), start=0, stop=4)
        with self.assertRaisesRegex(ValueError, 'cent range'):
            amount = PiecewiseDollars.constant(1, 4, 1000)
            price_federal_curves(federal, FederalCurveInputs(ordinary_income=amount), start=0, stop=4)
