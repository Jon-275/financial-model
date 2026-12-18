"""Check that the annual model prices Kansas, Oregon and Missouri with the shared rows' Python twins."""

import unittest
from math import ulp

from risk_engine import kansas_shared_quote, missouri_shared_quote, oregon_shared_quote
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.shared_state_quote import SharedStateQuote
from risk_engine.state_payroll import OREGON, employee_payroll
from risk_engine.state_quote import SharedHousehold
from risk_engine.tax import TaxInputs, TaxResult, TaxTables
from state_policy import KANSAS_SHARED_POLICY, MISSOURI_POLICY, OREGON_SHARED_POLICY, TEXAS_POLICY
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook
import state_gap


INFLATION = .025
MARKETPLACE = (14_000.0, 12_000.0, 26_000.0)


def household(*, marketplace: tuple[float, float, float] = MARKETPLACE) -> SharedHousehold:
    """A retired Joint household whose traditional account belongs to the spouse."""
    return SharedHousehold(wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0,
                           other_income=6_000.0, account_owner=2, marketplace=marketplace)



def within_the_gap_bound(case: unittest.TestCase, result: TaxResult, twin_tax: float) -> None:
    """The engine's state tax, from the schedules since stage S3, is the twin's within the U2 bound."""
    largest = max(abs(result.agi), abs(result.taxable_ss), abs(result.federal_capital_income))
    case.assertLessEqual(abs(result.state_income_tax - twin_tax), state_gap.GAP_ULPS * ulp(largest))

class SharedStateQuoteTests(unittest.TestCase):
    """Each shared state's amounts are the twin's, from the candidate's own federal figures."""

    @classmethod
    def setUpClass(cls) -> None:
        """Read the current federal planning tables."""
        with Workbook(fresh_risk_workbook()) as book:
            cls.cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.cells['B219'] = 1

    def year(self, policy, year: int = 2028, status: str = 'MFJ'):
        """Price one tax year of ``policy`` for a 64-year-old and a 66-year-old spouse."""
        index = (1 + INFLATION) ** (year - 2026)
        return TaxTables.from_cells(self.cells, state_policy=policy).for_year(year, INFLATION, index, status, 64, 66)

    def income(self, **changes) -> TaxInputs:
        """Pension, interest, dividends and benefits for the household above."""
        return TaxInputs(**{'ordinary_income': 6_000.0, 'qualified_dividends': 3_000.0, 'investment_interest': 2_000.0,
                            'social_security': 40_000.0, 'household': household(), **changes})

    def test_each_state_builds_its_shared_quote(self) -> None:
        """The table policies of Kansas, Oregon and Missouri price state tax; Texas still does not."""
        for policy in (KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY, MISSOURI_POLICY):
            with self.subTest(state=policy.jurisdiction):
                state = self.year(policy).state
                self.assertIsInstance(state, SharedStateQuote)
                self.assertTrue(state.charges_state_tax)
        self.assertFalse(self.year(TEXAS_POLICY).state.charges_state_tax)

    def test_kansas_is_the_twins_quote(self) -> None:
        """Kansas AGI, taxable income and tax are the twin's for the same federal AGI and benefits."""
        result = self.year(KANSAS_SHARED_POLICY).evaluate(self.income(), 30_000.0, 0.0, 4_000.0)
        twin = kansas_shared_quote.price(kansas_shared_quote.KansasYearFacts(
            year=2028, joint=True, primary_age=64, spouse_age=66, federal_agi=result.agi,
            taxable_social_security=result.taxable_ss))
        self.assertGreater(twin.income_tax, 0)
        self.assertEqual((result.california_agi, result.california_taxable), (twin.kansas_agi, twin.taxable_income))
        within_the_gap_bound(self, result, twin.income_tax)

    def test_oregon_subtracts_federal_tax_net_of_the_premium_credit(self) -> None:
        """Oregon reads federal tax without the investment surtax, less the candidate's premium credit."""
        tax = self.year(OREGON_SHARED_POLICY)
        result = tax.evaluate(self.income(), 40_000.0, 0.0, 4_000.0)
        credit = tax.premium_credit(result.aca_magi, *MARKETPLACE)
        self.assertGreater(credit, 0)
        twin = oregon_shared_quote.price(oregon_shared_quote.OregonYearFacts(
            year=2028, joint=True, primary_age=64, spouse_age=66, tax_index=(1 + INFLATION) ** 2,
            federal_agi=result.agi, taxable_social_security=result.taxable_ss,
            federal_tax=result.federal_ordinary + result.federal_gains + result.amt, premium_credit=credit))
        self.assertEqual((result.california_agi, result.california_taxable), (twin.oregon_agi, twin.taxable_income))
        within_the_gap_bound(self, result, twin.income_tax)
        without = tax.evaluate(self.income(household=household(marketplace=(0.0, 0.0, 0.0))), 40_000.0, 0.0, 4_000.0)
        self.assertLess(without.state_income_tax, result.state_income_tax)

    def test_oregon_charges_transit_and_capped_paid_leave(self) -> None:
        """Oregon's payroll line is the transit tax on every wage and Paid Leave up to each earner's cap."""
        tax = self.year(OREGON_SHARED_POLICY, 2027)
        federal, state = tax.payroll_taxes(250_000.0, 40_000.0)
        self.assertEqual(state, employee_payroll(OREGON, 250_000.0, 40_000.0, tax._payroll_wage_cap))
        self.assertLess(state, 290_000.0 * (OREGON.all_wages + OREGON.capped_wages))
        self.assertGreater(federal, 0)
        for policy in (KANSAS_SHARED_POLICY, MISSOURI_POLICY):
            with self.subTest(state=policy.jurisdiction):
                self.assertEqual(self.year(policy, 2027).payroll_taxes(250_000.0, 40_000.0)[1], 0.0)

    def test_missouri_splits_the_household_between_owners(self) -> None:
        """Missouri reads the owner split, draws, conversions and the federal deduction of the year."""
        tax = self.year(MISSOURI_POLICY)
        result = tax.evaluate(self.income(), 30_000.0, 10_000.0, 4_000.0)
        twin = missouri_shared_quote.price(missouri_shared_quote.MissouriYearFacts(
            year=2028, joint=True, primary_age=64, spouse_age=66, tax_index=(1 + INFLATION) ** 2,
            inflation=INFLATION, federal_agi=result.agi, federal_capital_income=result.federal_capital_income,
            taxable_social_security=result.taxable_ss, wages=0.0, primary_wages=0.0, deferrals=0.0, hsa=0.0,
            account_owner=2, traditional_draw=30_000.0, conversion=10_000.0, other_income=6_000.0,
            interest=2_000.0, dividends=3_000.0,
            federal_income_tax=result.federal_ordinary + result.federal_gains + result.amt,
            premium_credit=tax.premium_credit(result.aca_magi, *MARKETPLACE),
            standard_deduction=tax.federal_deduction))
        self.assertGreater(twin.total_tax, 0)
        self.assertEqual((result.california_agi, result.california_taxable),
                         (sum(twin.owner_adjusted_gross_income), sum(twin.owner_taxable_income)))
        within_the_gap_bound(self, result, twin.total_tax)

    def test_missouri_has_no_2026_chart(self) -> None:
        """The workbook shows #N/A before 2027, so the model refuses to guess a Missouri chart."""
        with self.assertRaisesRegex(ValueError, 'starts in 2027'):
            self.year(MISSOURI_POLICY, 2026).evaluate(self.income(), 0.0, 0.0, 0.0)

    def test_shared_states_need_the_household(self) -> None:
        """Without the household amounts the shared rows cannot be priced."""
        for policy in (KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY, MISSOURI_POLICY):
            with self.subTest(state=policy.jurisdiction), self.assertRaisesRegex(ValueError, 'household amounts'):
                self.year(policy).evaluate(self.income(household=None), 0.0, 0.0, 0.0)

    def test_funding_records_the_state_taxable_income_and_tax(self) -> None:
        """A funded year posts the shared rows' taxable income and tax for the annual audit."""
        funding = FundingInputs(
            cash_income=46_000, required_spending=90_000, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=200_000, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=200_000, basis_ratio=0, requested_conversion=0,
            order=2, conversion_allowed=False,
        )
        for policy in (KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY, MISSOURI_POLICY):
            with self.subTest(state=policy.jurisdiction):
                result = solve_funding(self.year(policy), self.income(), funding)
                self.assertEqual(result.status, 'Funded')
                self.assertGreater(result.tax.state_income_tax, 0)
                self.assertEqual(result.state_income, (result.tax.california_taxable, result.tax.state_income_tax))


if __name__ == '__main__':
    unittest.main()
