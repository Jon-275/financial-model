"""Reconcile Oregon wage cash and liability with federal funding candidates."""

from dataclasses import replace
from pathlib import Path
import unittest

from risk_engine.oregon_funding import (
    OregonWageInputs, quote_oregon_candidate, quote_oregon_wage_cash,
)
from risk_engine.oregon_tax import OregonIncomeBasis
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY
from xlsx_read import Workbook


class OregonFundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the workbook's federal tax tables with fictional wage inputs."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as workbook:
            cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cells['B219'] = 1
        cls.federal = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY).for_year(2027, 0, 1, 'Single', 35, 0)
        cls.california = TaxTables.from_cells(cells, state_policy=CALIFORNIA_POLICY).for_year(2027, 0, 1, 'Single', 35, 0)
        cls.w2 = OregonWageInputs(
            gross_wages=98_325, elective_retirement_deferral=5_125, payroll_hsa_contribution=0,
            assessable_hours=2_000, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )

    def test_wage_cash_and_income_liability_reconcile_separately(self) -> None:
        """Connect the guarded 2027 Single wage example to actual federal pricing."""
        wages = quote_oregon_wage_cash(2027, 'Single', (self.w2,))
        self.assertAlmostEqual(wages.federal_income_wages, 93_200)
        self.assertAlmostEqual(wages.payroll.statewide_transit_tax, 93.20)
        self.assertAlmostEqual(wages.payroll.paid_leave_contribution, 589.95)
        self.assertAlmostEqual(wages.payroll.workers_benefit_assessment, 24)
        self.assertAlmostEqual(wages.spendable_wages, 92_492.85)
        fica, _ = self.federal.payroll_taxes(*wages.federal_payroll_wages)
        tax = self.federal.evaluate(TaxInputs(
            wages.federal_income_wages, investment_interest=401.25, payroll_tax=fica,
        ), 0, 0, 0)
        candidate = quote_oregon_candidate(2027, 'Single', tax, allowable_aca_credit=0, primary_age=35,
                                            federal_payroll_tax=fica)
        self.assertEqual(candidate.oregon.basis, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        self.assertTrue(candidate.oregon.is_forecast)
        self.assertAlmostEqual(candidate.oregon.income_tax, 6_588.359375)
        self.assertAlmostEqual(candidate.tax_due, tax.total_tax + 6_588.359375)
        self.assertAlmostEqual(
            wages.spendable_wages - candidate.tax_due,
            93_200 - tax.total_tax - 6_588.359375 - 707.15,
        )

    def test_allowable_premium_credit_changes_the_same_candidates_tax(self) -> None:
        """The effective cash benefit includes the change in Oregon income tax."""
        federal = self.federal.evaluate(TaxInputs(49_000), 1000, 0, 0)
        no_credit = quote_oregon_candidate(2027, 'Single', federal, allowable_aca_credit=0, primary_age=50)
        credit = quote_oregon_candidate(2027, 'Single', federal, allowable_aca_credit=2500, primary_age=50)
        self.assertAlmostEqual(no_credit.oregon.federal_tax_subtraction - credit.oregon.federal_tax_subtraction, 2500)
        self.assertAlmostEqual(credit.tax_due - no_credit.tax_due, 218.75)
        self.assertAlmostEqual(no_credit.tax_due - credit.tax_due + 2500, 2281.25)
        self.assertEqual(credit.federal.aca_magi, 50_000)

    def test_federal_subtraction_uses_eligible_tax_and_signed_income(self) -> None:
        """Use federal AGI and taxable Social Security, and keep NIIT and payroll out."""
        federal = self.federal.evaluate(TaxInputs(
            260_000, investment_interest=10_000, payroll_tax=12_000, social_security=20_000,
        ), 0, 0, -10_000)
        candidate = quote_oregon_candidate(2027, 'Single', federal, allowable_aca_credit=0, primary_age=66,
                                            federal_payroll_tax=12_000)
        self.assertEqual(federal.federal_capital_income, -3000)
        self.assertGreater(federal.niit, 0)
        self.assertAlmostEqual(candidate.oregon.oregon_adjusted_gross_income, federal.agi - federal.taxable_ss)
        self.assertAlmostEqual(candidate.oregon.eligible_federal_income_tax,
                               federal.federal_ordinary + federal.federal_gains + federal.amt)
        self.assertAlmostEqual(candidate.tax_due, federal.total_tax + candidate.oregon.income_tax)

    def test_each_joint_job_has_its_own_wage_bases(self) -> None:
        """Apply the statutory cap per worker and keep the two wage bases separate."""
        primary = replace(self.w2, gross_wages=230_000, elective_retirement_deferral=10_000,
                          payroll_hsa_contribution=3_000)
        spouse = replace(self.w2, gross_wages=100_000, elective_retirement_deferral=0, assessable_hours=1000)
        wages = quote_oregon_wage_cash(2027, 'MFJ', (primary, spouse))
        self.assertAlmostEqual(wages.payroll.paid_leave_contribution, (192_300 + 100_000) * .006)
        self.assertAlmostEqual(wages.payroll.statewide_transit_tax, 317)
        self.assertAlmostEqual(wages.payroll.workers_benefit_assessment, 36)
        self.assertEqual(wages.federal_income_wages, 317_000)

    def test_pretax_wage_bases_below_the_paid_leave_cap(self) -> None:
        """Exclude section 125 HSA pay from both bases and 401(k) only from income wages."""
        job = replace(self.w2, gross_wages=100_000, elective_retirement_deferral=5000,
                      payroll_hsa_contribution=3000)
        wages = quote_oregon_wage_cash(2027, 'Single', (job,))
        self.assertEqual(wages.federal_income_wages, 92_000)
        self.assertEqual(wages.federal_payroll_wages, (97_000, 0))
        self.assertAlmostEqual(wages.payroll.statewide_transit_tax, 92)
        self.assertAlmostEqual(wages.payroll.paid_leave_contribution, 582)

    def test_bad_scope_fails_before_wage_cash_or_tax_is_committed(self) -> None:
        """Reject mixed-state tax, undeclared annual facts and unsupported periods."""
        state_tax = self.california.evaluate(TaxInputs(100_000, sdi=250), 0, 0, 0)
        with self.assertRaisesRegex(ValueError, 'federal'):
            quote_oregon_candidate(2027, 'Single', state_tax, allowable_aca_credit=0, primary_age=35)
        for jobs in ((self.w2, self.w2), (replace(self.w2, assessable_hours=None),),
                     (replace(self.w2, payroll_hsa_contribution=100_000),),
                     (replace(self.w2, employee_paid_leave_share=.3),),
                     (replace(self.w2, employee_hours_assessment_share=.25),)):
            with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                quote_oregon_wage_cash(2027, 'Single', jobs)
        with self.assertRaisesRegex(ValueError, '2026 or 2027'):
            quote_oregon_wage_cash(2028, 'Single', ())
        self.assertEqual(quote_oregon_wage_cash(2027, 'Single', ()).spendable_wages, 0)


if __name__ == '__main__':
    unittest.main()
