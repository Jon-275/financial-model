"""Reconcile Missouri's cent-grid account draws to the common funding order."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest import TestCase

from risk_engine.funding import FundingInputs, _FundingSearch
from risk_engine.missouri_live_withdrawals import withdrawal_curves
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class MissouriWithdrawalCurveTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the actual workbook's federal tax rates for the common reference."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            values = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                      for cell in row if type(cell.value) in (int, float)}
        cls.tax = TaxTables.from_cells(values, state_policy=FLORIDA_POLICY).for_year(2027, 0, 1, 'Single', 65, 0)

    def test_two_account_orders_match_each_common_proposal(self) -> None:
        """Exercise mandatory, capped conversion, brokerage, traditional and Roth transitions."""
        cash = FundingInputs(10, 14, 2, 1, 6, 7, 1.5, 1, 2, 8, 1.25, 6, 1, True)
        income = TaxInputs(0)
        for order in (1, 2):
            ordered = replace(cash, order=order)
            common = _FundingSearch(self.tax, income, ordered)
            for convert in (True, False):
                curves = withdrawal_curves(ordered, allow_conversion=convert)
                for cent in range(curves.brokerage.stop):
                    amounts = tuple(float(curve.at(cent)) for curve in (
                        curves.brokerage, curves.traditional, curves.roth, curves.conversion,
                    ))
                    for observed, expected in zip(amounts, common._draws(cent / 100, convert), strict=True):
                        self.assertAlmostEqual(observed, expected, delta=1e-12)
                    self.assertAlmostEqual(float(curves.cash_before_current_tax.at(cent)), sum(amounts[:3]) - 3,
                                           delta=1e-12)
                    self.assertAlmostEqual(float(curves.realized_gain.at(cent)), amounts[0] * -.25, delta=1e-12)

    def test_fractional_capacity_is_available_in_full(self) -> None:
        """Retain sub-cent balances without drawing more than any account owns."""
        cash = FundingInputs(0, 1, 0, 0, .003, .005, .008, 0, 0, .005, 0, 0, 1, False,
                             opening_brokerage_basis=.006)
        curves = withdrawal_curves(cash, allow_conversion=False)
        self.assertEqual(curves.brokerage.stop, 3)
        self.assertEqual(curves.brokerage.at(2), Fraction('.003'))
        self.assertEqual(curves.traditional.at(2), Fraction('.005'))
        self.assertEqual(curves.roth.at(2), Fraction('.008'))
        self.assertEqual(curves.realized_gain.at(2), Fraction('-.003'))
        self.assertEqual(curves.cash_before_current_tax.at(2), Fraction('-.984'))


    def test_cents_use_the_spreadsheet_precision_of_the_opening_cash_balance(self) -> None:
        """An exact-cent shortfall does not become a one-cent overdraw."""
        cash = FundingInputs(33958.655999999995, 39264.695999999996, 0, 0, 26000, 0, 0, 0, 0,
                             0, 1, 0, 1, False)
        curves = withdrawal_curves(cash, allow_conversion=False)
        self.assertEqual(curves.cash_before_current_tax.at(530_603), Fraction('-.01'))
        self.assertEqual(curves.cash_before_current_tax.at(530_604), 0)
        near_zero = replace(cash, cash_income=0, required_spending=1e-18)
        self.assertEqual(withdrawal_curves(near_zero, allow_conversion=False).cash_before_current_tax.at(0),
                         -Fraction('1e-18'))

    def test_inconsistent_access_does_not_skip_a_required_distribution(self) -> None:
        """Reject a required draw that exceeds the verified accessible amount."""
        cash = FundingInputs(0, 100, 0, 0, 0, 0, 0, 50, 0, 100, 0, 0, 1, False)
        with self.assertRaisesRegex(ValueError, 'mandatory draw'):
            withdrawal_curves(cash, allow_conversion=False)
