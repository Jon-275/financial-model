"""Check Missouri's planning tax on current Single and Joint candidate facts."""

from dataclasses import replace
from decimal import Decimal
import unittest

from risk_engine.missouri_bracket_forecast import MISSOURI_PLAN_CHART
from risk_engine.missouri_editable_tax import quote_missouri_plan_tax
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner, price_missouri_owner_income
from risk_engine.missouri_tax import estimate_missouri_tax
from risk_engine.missouri_tax_forecast import estimate_missouri_2027_tax
from risk_engine.tax import TaxInputs, TaxTables, YearTax
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


def owner(age: int, ordinary: float, *, dividends: float = 0, capital: float = 0, social: float = 0,
          private_pension: float = 0) -> MissouriIncomeByOwner:
    """Classify fictional income for the same funding candidate as the federal calculation."""
    return MissouriIncomeByOwner(
        age=age, federal_ordinary_before_social_security=ordinary, federal_qualified_dividends=dividends,
        federal_net_capital_gain=capital, gross_social_security=social, qualified_private_pension=private_pension,
    )


class MissouriPlanTaxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the federal tables used by the retirement workbook."""
        path = fresh_risk_workbook()
        with Workbook(path) as workbook:
            cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def year(self, date: int, filing: str, primary: int, spouse: int = 0, *, index: float = 1) -> YearTax:
        """Build a dated federal schedule with the same deduction as the projection."""
        return self.tables.for_year(date, 0, index, filing, primary, spouse)

    def test_single_signed_gain_and_paid_tax(self) -> None:
        """Exclude a positive capital gain without losing the federal gain or payroll."""
        income = TaxInputs(54_000, qualified_dividends=800, investment_interest=200, payroll_tax=4000)
        facts = (owner(42, 54_200, dividends=800, capital=6000),)
        year = self.year(2026, 'Single', 42)
        quote = quote_missouri_plan_tax(year, income, facts, realized_gain=6000)
        federal, (allocated,) = price_missouri_owner_income(2026, 'Single', self.tables, income, facts, realized_gain=6000)
        expected = estimate_missouri_tax(2026, 'Single', allocated,
                                         federal.federal_ordinary + federal.federal_gains + federal.amt)
        self.assertEqual(quote.federal, federal)
        self.assertEqual(quote.state, expected)
        self.assertEqual(quote.state.capital_gain_subtraction, 6000)
        self.assertAlmostEqual(quote.total_tax, federal.total_tax + expected.total_tax)
        loss = quote_missouri_plan_tax(year, replace(income, opening_federal_loss=9000),
                                      (replace(facts[0], federal_net_capital_gain=-3000),), realized_gain=6000)
        self.assertEqual(loss.state.capital_gain_subtraction, 0)
        self.assertAlmostEqual(loss.state.owner_adjusted_gross_income[0], 52_000)

    def test_joint_uses_each_owners_actual_candidate(self) -> None:
        """Changing which spouse owns a distribution changes Missouri's combined tax."""
        income = TaxInputs(54_000, social_security=12_000, payroll_tax=4100)
        year = self.year(2027, 'MFJ', 62, 61)
        facts = (owner(62, 44_000, social=9000, private_pension=4000), owner(61, 14_000, social=3000))
        swapped = (owner(62, 40_000, social=9000), owner(61, 18_000, social=3000, private_pension=4000))
        original = quote_missouri_plan_tax(year, income, facts, traditional_draw=4000)
        updated = quote_missouri_plan_tax(year, income, swapped, traditional_draw=4000)
        self.assertEqual(original.federal, updated.federal)
        self.assertNotEqual(original.state.owner_taxable_income, updated.state.owner_taxable_income)
        self.assertNotAlmostEqual(original.state.total_tax, updated.state.total_tax)
        self.assertAlmostEqual(original.state.social_security_subtraction, original.federal.taxable_ss * .75)
        first, second = original.owners
        expected = estimate_missouri_2027_tax(MISSOURI_PLAN_CHART, 'MFJ', first,
                                               original.eligible_federal_tax, second)
        self.assertEqual(original.state, expected.tax)

    def test_forecast_applies_current_deduction_to_the_same_state_chart(self) -> None:
        """Hold the published basis across future policy years while indexing the standard deduction."""
        input_income, facts = TaxInputs(76_000), (owner(52, 76_000),)
        dated = quote_missouri_plan_tax(self.year(2027, 'Single', 52), input_income, facts)
        year = self.year(2069, 'Single', 52, index=2.1)
        future = quote_missouri_plan_tax(year, input_income, facts)
        self.assertEqual(future.state.standard_deduction, year.federal_deduction)
        self.assertGreater(future.state.standard_deduction, dated.state.standard_deduction)
        self.assertNotEqual(future.state.total_tax, dated.state.total_tax)
        expected = MISSOURI_PLAN_CHART.tax_for_owner
        self.assertAlmostEqual(future.state.total_tax, float(expected(Decimal(str(future.state.owner_taxable_income[0])))))

    def test_enhanced_senior_deduction_is_temporary_and_per_eligible_owner(self) -> None:
        """Use the federal deduction through 2028, separate from Missouri's standard deduction."""
        income = TaxInputs(160_000)
        facts = (owner(68, 90_000), owner(65, 70_000))
        year = self.year(2028, 'MFJ', 68, 65)
        one = quote_missouri_plan_tax(year, income, facts, enhanced_senior_owners=(1,))
        both = quote_missouri_plan_tax(year, income, facts, enhanced_senior_owners=(1, 2))
        after_end = quote_missouri_plan_tax(self.year(2029, 'MFJ', 69, 66), income,
                                            (replace(facts[0], age=69), replace(facts[1], age=66)),
                                            enhanced_senior_owners=(1, 2))
        self.assertEqual(one.enhanced_senior_deduction, 5400)
        self.assertEqual(both.enhanced_senior_deduction, 10_800)
        self.assertEqual(after_end.enhanced_senior_deduction, 0)
        self.assertEqual(both.federal.ordinary_taxable, income.ordinary_income - year.federal_deduction - 10_800)
        self.assertEqual(both.state.standard_deduction, year.federal_deduction)

    def test_missouri_federal_deduction_uses_net_premium_tax_credit(self) -> None:
        """Do not deduct federal tax that the projected Marketplace credit pays."""
        year = self.year(2027, 'Single', 42)
        income, facts = TaxInputs(45_000), (owner(42, 45_000),)
        without_credit = quote_missouri_plan_tax(year, income, facts)
        partial_credit = quote_missouri_plan_tax(year, income, facts, marketplace=(1200, 11_000, 16_000))
        full_credit = quote_missouri_plan_tax(year, income, facts, marketplace=(8000, 11_000, 16_000))
        self.assertEqual(partial_credit.premium_tax_credit, 1200)
        self.assertEqual(partial_credit.federal, without_credit.federal)
        self.assertAlmostEqual(partial_credit.eligible_federal_tax, without_credit.eligible_federal_tax - 1200)
        self.assertAlmostEqual(partial_credit.state.federal_tax_deduction, partial_credit.eligible_federal_tax * .25)
        self.assertEqual(full_credit.eligible_federal_tax, 0)
        self.assertEqual(full_credit.state.federal_tax_deduction, 0)

    def test_pricing_changes_at_the_federal_deduction_boundary(self) -> None:
        """Price the first cent above a deduction cliff as a separate candidate."""
        year = self.year(2027, 'Single', 55)
        at = quote_missouri_plan_tax(year, TaxInputs(50_000), (owner(55, 50_000),))
        above = quote_missouri_plan_tax(year, TaxInputs(50_000.01), (owner(55, 50_000.01),))
        self.assertAlmostEqual(at.state.federal_tax_deduction, at.eligible_federal_tax * .25)
        self.assertAlmostEqual(above.state.federal_tax_deduction, above.eligible_federal_tax * .15)
        self.assertGreater(above.total_tax - at.total_tax, .01)

    def test_rejects_incomplete_or_stale_facts(self) -> None:
        """Reject a quote when the current federal calculation and owner facts disagree."""
        year, income = self.year(2027, 'Single', 55), TaxInputs(40_000)
        facts = (owner(55, 40_000),)
        with self.assertRaisesRegex(ValueError, 'ordinary income'):
            quote_missouri_plan_tax(year, income, facts, traditional_draw=1000)
        with self.assertRaisesRegex(ValueError, 'senior'):
            quote_missouri_plan_tax(year, income, facts, enhanced_senior_owners=(1,))
        with self.assertRaisesRegex(ValueError, 'ages'):
            quote_missouri_plan_tax(year, income, (owner(65, 40_000),))
        with self.assertRaisesRegex(ValueError, 'premium'):
            quote_missouri_plan_tax(year, income, facts, marketplace=(1200, 0, 16_000))
        with self.assertRaisesRegex(ValueError, '2026'):
            quote_missouri_plan_tax(self.year(2025, 'Single', 55), income, facts)
