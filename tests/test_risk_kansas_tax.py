"""Check Kansas annual rate schedules and resident income adjustments."""

from dataclasses import replace
import unittest

from risk_engine.kansas_tax import KansasAgiInputs, quote_kansas_resident


WAGES_ONLY = KansasAgiInputs(
    federal_agi=50000,
    federal_taxable_social_security=0,
    federal_taxable_kansas_exempt_retirement=0,
    federal_taxable_us_obligation_interest=0,
    federal_exempt_non_kansas_municipal_interest=0,
    federal_excluded_kpers_contributions=0,
)


class KansasTaxTests(unittest.TestCase):
    def test_same_sourced_annual_rates_in_both_years(self) -> None:
        for tax_year in (2026, 2027):
            with self.subTest(tax_year=tax_year, filing_status='Single'):
                result = quote_kansas_resident(tax_year, 'Single', 45, None, WAGES_ONLY)
                self.assertEqual(result.tax_year, tax_year)
                self.assertEqual(result.kansas_agi, 50000)
                self.assertEqual(result.standard_deduction, 3605)
                self.assertEqual(result.personal_exemption, 9160)
                self.assertEqual(result.taxable_income, 37235)
                self.assertAlmostEqual(result.income_tax, 1990.313)
            with self.subTest(tax_year=tax_year, filing_status='MFJ'):
                joint_wages = replace(WAGES_ONLY, federal_agi=100000)
                result = quote_kansas_resident(tax_year, 'MFJ', 45, 46, joint_wages)
                self.assertEqual(result.standard_deduction, 8240)
                self.assertEqual(result.personal_exemption, 18320)
                self.assertEqual(result.taxable_income, 73440)
                self.assertAlmostEqual(result.income_tax, 3923.152)

    def test_additional_deduction_applies_at_65_to_each_eligible_filer(self) -> None:
        single = quote_kansas_resident(2026, 'Single', 65, None, WAGES_ONLY)
        self.assertEqual(single.standard_deduction, 4455)
        self.assertAlmostEqual(single.income_tax, 1942.883)
        for primary_age, spouse_age, deduction in ((64, 65, 8940), (65, 64, 8940), (65, 65, 9640)):
            with self.subTest(primary_age=primary_age, spouse_age=spouse_age):
                result = quote_kansas_resident(2026, 'MFJ', primary_age, spouse_age, WAGES_ONLY)
                self.assertEqual(result.standard_deduction, deduction)

    def test_taxable_social_security_is_subtracted_at_high_income(self) -> None:
        retirement = replace(WAGES_ONLY, federal_agi=100000, federal_taxable_social_security=17000)
        result = quote_kansas_resident(2026, 'Single', 67, None, retirement)
        self.assertEqual(result.kansas_agi, 83000)
        self.assertEqual(result.taxable_income, 69385)
        self.assertAlmostEqual(result.income_tax, 3784.283)

    def test_only_classified_retirement_and_interest_change_federal_agi(self) -> None:
        income = replace(
            WAGES_ONLY,
            federal_agi=62000,
            federal_taxable_kansas_exempt_retirement=10000,
            federal_taxable_us_obligation_interest=1500,
            federal_exempt_non_kansas_municipal_interest=2000,
            federal_excluded_kpers_contributions=500,
        )
        result = quote_kansas_resident(2027, 'Single', 60, None, income)
        self.assertEqual(result.kansas_agi, 53000)
        self.assertEqual(result.taxable_income, 40235)
        self.assertAlmostEqual(result.income_tax, 2157.713)

    def test_federal_capital_gain_and_loss_remain_in_the_normal_tax_base(self) -> None:
        # Federal AGI includes the already-computed $10,000 gain or $3,000 loss.
        with_gain = replace(WAGES_ONLY, federal_agi=60000)
        with_loss = replace(WAGES_ONLY, federal_agi=47000)
        gain = quote_kansas_resident(2027, 'Single', 50, None, with_gain)
        loss = quote_kansas_resident(2027, 'Single', 50, None, with_loss)
        self.assertAlmostEqual(gain.income_tax, 2548.313)
        self.assertAlmostEqual(loss.income_tax, 1822.913)

    def test_rate_boundary_and_zero_taxable_income(self) -> None:
        for filing_status, spouse_age, agi_at_boundary, tax_at_boundary in (
            ('Single', None, 35765, 1196),
            ('MFJ', 45, 72560, 2392),
        ):
            for change, tax_change in ((-1, -0.052), (0, 0), (1, 0.0558)):
                with self.subTest(filing_status=filing_status, change=change):
                    income = replace(WAGES_ONLY, federal_agi=agi_at_boundary + change)
                    result = quote_kansas_resident(2026, filing_status, 45, spouse_age, income)
                    self.assertAlmostEqual(result.income_tax, tax_at_boundary + tax_change)
        for federal_agi, taxable_income, tax in ((-1000, 0, 0), (12765, 0, 0), (12766, 1, 0.052)):
            with self.subTest(federal_agi=federal_agi):
                income = replace(WAGES_ONLY, federal_agi=federal_agi)
                result = quote_kansas_resident(2026, 'Single', 45, None, income)
                self.assertEqual(result.taxable_income, taxable_income)
                self.assertAlmostEqual(result.income_tax, tax)

    def test_rejects_unsupported_years_statuses_and_absent_owner_facts(self) -> None:
        for year, status, age, spouse_age, message in (
            (2025, 'Single', 45, None, 'tax year'),
            (2028, 'Single', 45, None, 'tax year'),
            (2026, 'MFS', 45, None, 'filing status'),
            (2026, 'HOH', 45, None, 'filing status'),
            (2026, 'QSS', 45, None, 'filing status'),
            (2026, 'SINGLE', 45, None, 'filing status'),
            (2026, 'MFJ', 45, None, 'spouse age'),
            (2026, 'Single', 45, 45, 'spouse age'),
            (2026, 'Single', -1, None, 'primary age'),
        ):
            with self.subTest(year=year, status=status, age=age, spouse_age=spouse_age):
                with self.assertRaisesRegex(ValueError, message):
                    quote_kansas_resident(year, status, age, spouse_age, WAGES_ONLY)

    def test_rejects_invalid_income_facts(self) -> None:
        for income, message in (
            (replace(WAGES_ONLY, federal_agi=float('nan')), 'federal AGI'),
            (replace(WAGES_ONLY, federal_agi=True), 'federal AGI'),
            (replace(WAGES_ONLY, federal_agi='50000'), 'federal AGI'),
            (replace(WAGES_ONLY, federal_taxable_social_security=False), 'Social Security'),
            (replace(WAGES_ONLY, federal_taxable_social_security='500'), 'Social Security'),
            (replace(WAGES_ONLY, federal_taxable_social_security=-1), 'Social Security'),
            (replace(WAGES_ONLY, federal_taxable_kansas_exempt_retirement=float('inf')), 'retirement'),
            (replace(WAGES_ONLY, federal_taxable_us_obligation_interest=-1), 'U.S. obligation interest'),
            (replace(WAGES_ONLY, federal_exempt_non_kansas_municipal_interest=-1), 'municipal interest'),
            (replace(WAGES_ONLY, federal_excluded_kpers_contributions=-1), 'KPERS contributions'),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    quote_kansas_resident(2026, 'Single', 45, None, income)
