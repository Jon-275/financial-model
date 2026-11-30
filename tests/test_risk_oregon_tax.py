"""Check Oregon income and employee payroll against published planning examples."""

from dataclasses import replace
import unittest

from risk_engine.oregon_tax import (
    OregonEmployment,
    OregonFederalTaxInputs,
    OregonIncomeBasis,
    OregonIncomeInputs,
    estimate_oregon_employee_payroll,
    estimate_oregon_income_tax,
)


class OregonIncomeTaxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.facts = OregonIncomeInputs(
            federal_agi=50_000,
            federally_taxable_social_security=0,
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=5_000, allowable_aca_premium_credit=0),
            primary_age=60,
        )

    def test_2026_standard_deduction_and_published_chart(self) -> None:
        """Match the 2026 Oregon estimate chart and personal exemption amounts."""
        single = estimate_oregon_income_tax(2026, 'Single', self.facts)
        self.assertIs(single.basis, OregonIncomeBasis.OR_ESTIMATE_2026)
        self.assertEqual(single.standard_deduction, 2_900)
        self.assertEqual(single.federal_tax_subtraction, 5_000)
        self.assertEqual(single.taxable_income, 42_100)
        self.assertAlmostEqual(single.tax_before_exemption_credit, 3_364.25)
        self.assertEqual(single.exemption_credit, 260)
        self.assertAlmostEqual(single.income_tax, 3_104.25)

        # OR-ESTIMATE's $68,000 taxable income example gives $5,312 on Chart J.
        joint_facts = replace(
            self.facts, federal_agi=82_550, spouse_age=60,
            federal_tax=replace(self.facts.federal_tax, federal_form_1040_line_22=9_000),
        )
        joint = estimate_oregon_income_tax(2026, 'MFJ', joint_facts)
        self.assertEqual(joint.standard_deduction, 5_800)
        self.assertEqual(joint.federal_tax_subtraction, 8_750)
        self.assertEqual(joint.taxable_income, 68_000)
        self.assertAlmostEqual(joint.tax_before_exemption_credit, 5_312)
        self.assertEqual(joint.exemption_credit, 520)
        self.assertAlmostEqual(joint.income_tax, 4_792)

    def test_legislative_revenue_schedule_uses_its_own_deductions_and_credits(self) -> None:
        """Reconcile the Single and Joint quotes with the February 2026 schedule."""
        basis = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
        single = estimate_oregon_income_tax(2026, 'Single', self.facts, basis=basis)
        self.assertIs(single.basis, basis)
        self.assertFalse(single.is_forecast)
        self.assertEqual(single.standard_deduction, 2_910)
        self.assertEqual(single.taxable_income, 42_090)
        self.assertAlmostEqual(single.tax_before_exemption_credit, 679 + (42_090 - 11_400) * .0875)
        self.assertEqual(single.exemption_credit, 263)
        self.assertAlmostEqual(single.income_tax, 3_101.375)

        joint_facts = replace(
            self.facts, federal_agi=82_570, spouse_age=60,
            federal_tax=replace(self.facts.federal_tax, federal_form_1040_line_22=9_000),
        )
        joint = estimate_oregon_income_tax(2026, 'MFJ', joint_facts, basis=basis)
        self.assertEqual(joint.standard_deduction, 5_820)
        self.assertEqual(joint.federal_tax_subtraction, 8_750)
        self.assertEqual(joint.taxable_income, 68_000)
        self.assertAlmostEqual(joint.tax_before_exemption_credit, 1_357 + (68_000 - 22_800) * .0875)
        self.assertEqual(joint.exemption_credit, 526)
        self.assertAlmostEqual(joint.income_tax, 4_786)

    def test_legislative_revenue_single_chart_changes_the_two_upper_bases(self) -> None:
        """Use the newer published dollar bases on the correct side of each threshold."""
        no_federal_tax = replace(self.facts.federal_tax, federal_form_1040_line_22=0)
        for taxable, expected in ((11_400, 678.375), (11_401, 679.0875),
                                  (125_000, 10_619), (125_001, 10_619.099)):
            with self.subTest(taxable=taxable):
                facts = replace(self.facts, federal_agi=2_910 + taxable, federal_tax=no_federal_tax)
                tax = estimate_oregon_income_tax(2026, 'Single', facts, basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
                self.assertAlmostEqual(tax.tax_before_exemption_credit, expected)

    def test_first_funded_workbook_year_uses_a_named_forecast_basis(self) -> None:
        """Reprice the fictional 2027 Single row using each 2026 source."""
        # The checked-in plan's first year has no federally taxable Social Security or PTC.
        # Regular federal tax is $11,436.40 plus $30.9375 of tax on investment gains.
        facts = replace(
            self.facts, federal_agi=93_601.25, primary_age=37,
            federal_tax=replace(self.facts.federal_tax, federal_form_1040_line_22=11_436.40 + 30.9375),
        )
        forecast = estimate_oregon_income_tax(2027, 'Single', facts, basis=OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        original = estimate_oregon_income_tax(2027, 'Single', facts, basis=OregonIncomeBasis.OR_ESTIMATE_2026)
        self.assertEqual((forecast.year, forecast.assumption_year), (2027, 2026))
        self.assertIs(forecast.basis, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
        self.assertTrue(forecast.is_forecast)
        self.assertEqual(forecast.federal_tax_subtraction, 8_750)
        self.assertEqual(forecast.taxable_income, 81_941.25)
        self.assertAlmostEqual(forecast.income_tax, 6_588.359375)
        self.assertAlmostEqual(original.income_tax, 6_591.234375)

    def test_missing_forecast_basis_and_unknown_basis_fail(self) -> None:
        """Require the projection caller to choose an identified income schedule."""
        with self.assertRaisesRegex(ValueError, 'explicit income basis'):
            estimate_oregon_income_tax(2027, 'Single', self.facts)
        with self.assertRaisesRegex(ValueError, 'income basis'):
            estimate_oregon_income_tax(2026, 'Single', self.facts, basis='unexpected')

    def test_rate_chart_boundaries_use_each_published_base_amount(self) -> None:
        """Apply the correct bracket at and above every chart threshold."""
        no_federal_tax = replace(self.facts.federal_tax, federal_form_1040_line_22=0)
        for filing, spouse, standard, boundary, at, above in (
            ('Single', None, 2_900, 4_550, 216.125, 216.0675),
            ('Single', None, 2_900, 11_400, 678.375, 678.0875),
            ('Single', None, 2_900, 125_000, 10_618, 10_618.099),
            ('MFJ', 60, 5_800, 9_100, 432.25, 432.0675),
            ('MFJ', 60, 5_800, 22_800, 1_356.75, 1_357.0875),
            ('MFJ', 60, 5_800, 250_000, 21_237, 21_237.099),
        ):
            with self.subTest(filing=filing, bracket=boundary):
                facts = replace(self.facts, federal_agi=standard + boundary, spouse_age=spouse,
                                federal_tax=no_federal_tax)
                for offset, expected in ((0, at), (1, above)):
                    quote = estimate_oregon_income_tax(2026, filing, replace(facts, federal_agi=facts.federal_agi + offset))
                    self.assertAlmostEqual(quote.tax_before_exemption_credit, expected)

    def test_age_and_blindness_qualify_separately_for_each_person(self) -> None:
        """Count each available standard deduction adjustment."""
        single = replace(self.facts, primary_age=65, primary_blind=True)
        self.assertEqual(estimate_oregon_income_tax(2026, 'Single', single).standard_deduction, 5_300)
        joint = replace(single, spouse_age=65, spouse_blind=True)
        self.assertEqual(estimate_oregon_income_tax(2026, 'MFJ', joint).standard_deduction, 9_800)

    def test_social_security_and_aca_credit_enter_different_subtractions(self) -> None:
        """Use the full Form 8962 credit and remove only Social Security included in federal AGI."""
        senior = replace(
            self.facts, primary_age=65, federally_taxable_social_security=10_000,
            federal_tax=OregonFederalTaxInputs(
                federal_form_1040_line_22=6_500, allowable_aca_premium_credit=2_000,
                excess_advance_premium_credit_repayment=500,
            ),
        )
        tax = estimate_oregon_income_tax(2026, 'Single', senior)
        self.assertEqual(tax.oregon_adjusted_gross_income, 40_000)
        self.assertEqual(tax.standard_deduction, 4_100)
        self.assertEqual(tax.eligible_federal_income_tax, 4_000)
        self.assertEqual(tax.federal_tax_subtraction, 4_000)
        self.assertEqual(tax.taxable_income, 31_900)
        self.assertAlmostEqual(tax.income_tax, 2_211.75)

    def test_federal_worksheet_floors_and_other_income_taxes(self) -> None:
        """Apply the OR-17 floors before and after the permitted adjustments."""
        federal = OregonFederalTaxInputs(
            federal_form_1040_line_22=400, allowable_aca_premium_credit=500,
            excess_advance_premium_credit_repayment=700, other_eligible_federal_income_tax=1_500,
            refundable_education_and_adoption_credits=200,
        )
        facts = replace(self.facts, federal_tax=federal)
        self.assertEqual(estimate_oregon_income_tax(2026, 'Single', facts).federal_tax_subtraction, 800)
        reduced = replace(facts, federal_tax=replace(federal, allowable_aca_premium_credit=2_000))
        self.assertEqual(estimate_oregon_income_tax(2026, 'Single', reduced).federal_tax_subtraction, 0)

    def test_federal_subtraction_filing_thresholds(self) -> None:
        """Start each new cap at the published federal AGI boundary."""
        federal = replace(self.facts.federal_tax, federal_form_1040_line_22=20_000)
        for filing, spouse, start, step in (('Single', None, 125_000, 5_000), ('MFJ', 60, 250_000, 10_000)):
            for offset, (before, at) in enumerate(((8_750, 7_000), (7_000, 5_250), (5_250, 3_500),
                                                  (3_500, 1_750), (1_750, 0))):
                with self.subTest(filing=filing, bracket=offset):
                    agi = start + step * offset
                    facts = replace(self.facts, federal_agi=agi, spouse_age=spouse, federal_tax=federal)
                    prior = replace(facts, federal_agi=agi - 1)
                    self.assertEqual(estimate_oregon_income_tax(2026, filing, prior).federal_tax_subtraction, before)
                    self.assertEqual(estimate_oregon_income_tax(2026, filing, facts).federal_tax_subtraction, at)

    def test_exemption_uses_federal_agi_and_age_adds_each_eligible_spouse(self) -> None:
        """Keep the personal exemption at the inclusive limit using federal AGI."""
        for filing, spouse, limit, credit in (('Single', None, 100_000, 260), ('MFJ', 65, 200_000, 520)):
            with self.subTest(filing=filing):
                facts = replace(self.facts, federal_agi=limit, federally_taxable_social_security=25_000,
                                primary_age=65, spouse_age=spouse)
                at_limit = estimate_oregon_income_tax(2026, filing, facts)
                above_limit = estimate_oregon_income_tax(2026, filing, replace(facts, federal_agi=limit + 1))
                self.assertEqual(at_limit.exemption_credit, credit)
                self.assertEqual(above_limit.exemption_credit, 0)
                self.assertEqual(at_limit.standard_deduction, 4_100 if spouse is None else 7_800)

    def test_explicit_oregon_adjustments_and_credit_floor(self) -> None:
        """Keep retirement-specific adjustments visible and floor nonrefundable credit use."""
        facts = replace(
            self.facts, federal_agi=20_000, federally_taxable_social_security=10_000,
            oregon_income_additions=1_000, other_oregon_income_subtractions=3_000,
        )
        tax = estimate_oregon_income_tax(2026, 'Single', facts)
        self.assertEqual(tax.oregon_adjusted_gross_income, 8_000)
        self.assertEqual(tax.taxable_income, 100)
        self.assertAlmostEqual(tax.tax_before_exemption_credit, 4.75)
        self.assertAlmostEqual(tax.exemption_credit, 4.75)
        self.assertEqual(tax.income_tax, 0)
        negative = estimate_oregon_income_tax(2026, 'Single', replace(facts, federal_agi=-2_000))
        self.assertEqual(negative.taxable_income, 0)
        self.assertEqual(negative.income_tax, 0)

    def test_2027_income_quote_labels_2026_assumptions_as_a_forecast(self) -> None:
        """Carry the published planning inputs forward with explicit provenance."""
        known = estimate_oregon_income_tax(2026, 'Single', self.facts)
        forecast = estimate_oregon_income_tax(2027, 'Single', self.facts, basis=OregonIncomeBasis.OR_ESTIMATE_2026)
        self.assertFalse(known.is_forecast)
        self.assertTrue(forecast.is_forecast)
        self.assertEqual((forecast.year, forecast.assumption_year), (2027, 2026))
        self.assertEqual(forecast.income_tax, known.income_tax)

    def test_missing_and_unsupported_income_facts_fail_closed(self) -> None:
        """Reject unsupported status and year and missing case facts."""
        with self.assertRaisesRegex(ValueError, 'filing status'):
            estimate_oregon_income_tax(2026, 'MFS', self.facts)
        with self.assertRaisesRegex(ValueError, '2026 or 2027'):
            estimate_oregon_income_tax(2028, 'Single', self.facts)
        with self.assertRaisesRegex(ValueError, 'spouse age'):
            estimate_oregon_income_tax(2026, 'MFJ', self.facts)
        with self.assertRaisesRegex(ValueError, 'spouse age'):
            estimate_oregon_income_tax(2026, 'Single', replace(self.facts, spouse_age=61))
        with self.assertRaisesRegex(ValueError, 'allowable ACA premium tax credit'):
            invalid = replace(self.facts, federal_tax=replace(self.facts.federal_tax, allowable_aca_premium_credit=None))
            estimate_oregon_income_tax(2026, 'Single', invalid)
        with self.assertRaisesRegex(ValueError, 'federal AGI'):
            estimate_oregon_income_tax(2026, 'Single', replace(self.facts, federal_agi=float('nan')))


class OregonPayrollTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job = OregonEmployment(
            employee_id=1, employer_id=1, transit_taxable_wages=200_000, paid_leave_subject_wages=200_000,
            workers_benefit_assessable_hours=2_000, employee_paid_leave_share=0.6, employee_workers_benefit_share=0.5,
        )

    def test_published_payroll_rates_change_by_calendar_year(self) -> None:
        """Match the uncapped transit, capped leave and hourly assessments."""
        for year, leave, workers_benefit, total in ((2026, 1_107, 18, 1_325), (2027, 1_153.80, 24, 1_377.80)):
            with self.subTest(year=year):
                tax = estimate_oregon_employee_payroll(year, (self.job,))
                self.assertEqual(tax.year, year)
                self.assertEqual(tax.statewide_transit_tax, 200)
                self.assertAlmostEqual(tax.paid_leave_contribution, leave)
                self.assertAlmostEqual(tax.workers_benefit_assessment, workers_benefit)
                self.assertAlmostEqual(tax.total, total)

    def test_payroll_bases_and_contribution_caps_are_separate(self) -> None:
        """Cap leave per employee and employer and honor actual employee shares."""
        second_employer = replace(
            self.job, employer_id=2, transit_taxable_wages=10_000, paid_leave_subject_wages=50_000,
            workers_benefit_assessable_hours=40.5, employee_paid_leave_share=0.3,
            employee_workers_benefit_share=0.25,
        )
        second_employee = replace(self.job, employee_id=2, transit_taxable_wages=0)
        tax = estimate_oregon_employee_payroll(2027, (self.job, second_employer, second_employee))
        self.assertEqual(tax.statewide_transit_tax, 210)
        self.assertAlmostEqual(tax.paid_leave_contribution, 2_457.60)
        self.assertAlmostEqual(tax.workers_benefit_assessment, 48.243)

    def test_empty_and_employer_paid_assessments(self) -> None:
        """Allow retirees with no jobs and employers that pay both employee shares."""
        self.assertEqual(estimate_oregon_employee_payroll(2026, ()).total, 0)
        employer_paid = replace(self.job, employee_paid_leave_share=0, employee_workers_benefit_share=0)
        tax = estimate_oregon_employee_payroll(2026, (employer_paid,))
        self.assertEqual(tax.total, 200)
        self.assertEqual(tax.paid_leave_contribution, 0)
        self.assertEqual(tax.workers_benefit_assessment, 0)

    def test_incomplete_payroll_inputs_and_duplicate_employment_fail(self) -> None:
        """Require explicit worked hours and reject inputs that defeat the cap."""
        with self.assertRaisesRegex(ValueError, 'duplicate employee and employer'):
            estimate_oregon_employee_payroll(2027, (self.job, self.job))
        for facts, message in (
            (replace(self.job, workers_benefit_assessable_hours=None), 'assessable hours'),
            (replace(self.job, transit_taxable_wages=-1), 'transit wages'),
            (replace(self.job, employee_paid_leave_share=0.7), 'Paid Leave employee share'),
            (replace(self.job, employee_workers_benefit_share=0.6), 'Workers.* employee share'),
        ):
            with self.subTest(facts=facts), self.assertRaisesRegex(ValueError, message):
                estimate_oregon_employee_payroll(2027, (facts,))


if __name__ == '__main__':
    unittest.main()
