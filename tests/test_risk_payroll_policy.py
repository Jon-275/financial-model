import unittest
from dataclasses import replace

from contribution_policy import HSACoverage, HSAContributionRequest, HSAMonth, WorkplaceContributionRequest
from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, published_payroll, quote_payroll_return


SELF_ONLY = HSAMonth(coverage=HSACoverage.SELF_ONLY)
FAMILY = HSAMonth(coverage=HSACoverage.FAMILY)
MEDICARE = replace(SELF_ONLY, medicare=True)


class PayrollPolicyTests(unittest.TestCase):
    def test_fixed_employer_quote_reserves_the_deposit_without_reducing_wages(self) -> None:
        for fixed in (0, 204_000):
            request = WorkplaceContributionRequest(
                age_at_year_end=63, compensation_cents=9_888_000, available_pay_cents=9_888_000,
                traditional_requested_cents=612_000, fixed_employer_traditional_cents=fixed,
            )
            with self.subTest(fixed=fixed):
                earner = PayrollEarnerRequest(gross_cash_wages_cents=9_888_000, workplace=request)
                payroll = quote_payroll_return(2027, "Single", earner)
                self.assertEqual(payroll.primary.federal_medicare_wages_cents, 9_888_000)
                self.assertEqual(payroll.primary.federal_income_wages_cents, 9_276_000)
                self.assertEqual(payroll.primary.wage_cash_before_taxes_cents, 9_276_000)
                self.assertEqual(payroll.primary.workplace.fixed_employer_traditional_cents, fixed)
                for year, california in ((2026, False), (2027, True)):
                    with self.assertRaisesRegex(ValueError, "verified annual posting"):
                        quote_payroll_return(year, "Single", earner, california=california)
                roth = replace(request, roth_requested_cents=10_000, roth_permitted=True)
                with self.assertRaisesRegex(ValueError, "verified annual posting"):
                    quote_payroll_return(2027, "Single", replace(earner, workplace=roth))

    def test_published_caps_and_california_sdi_have_distinct_bases(self):
        earner = PayrollEarnerRequest(gross_cash_wages_cents=30_000_000)
        cases = (
            (2026, 18_450_000, 1_143_900, 390_000),
            (2027, 19_230_000, 1_192_260, 420_000),
        )
        for year, cap, social, sdi in cases:
            with self.subTest(year=year):
                quote = quote_payroll_return(year, "Single", earner, california=True)
                self.assertEqual(published_payroll(year).social_security_wage_cap_cents, cap)
                self.assertEqual(quote.primary.federal_social_security_wages_cents, cap)
                self.assertEqual(quote.social_security_cents, social)
                self.assertEqual(quote.medicare_cents, 435_000)
                self.assertEqual(quote.additional_medicare_cents, 90_000)
                self.assertEqual(quote.primary.california_sdi_wages_cents, 30_000_000)
                self.assertEqual(quote.california_sdi_cents, sdi)
        with self.assertRaisesRegex(ValueError, "No published employee payroll policy"):
            quote_payroll_return(2028, "Single", earner)

    def test_regular_and_roth_deferrals_and_hsa_treatments_reconcile_to_cash(self):
        hsa = HSAContributionRequest(
            age_at_year_end=49, months=(SELF_ONLY,) * 12, employer_requested_cents=90_000,
            payroll_requested_cents=400_000, direct_requested_cents=100, eligible_payroll_cents=400_000,
        )
        workplace = WorkplaceContributionRequest(
            age_at_year_end=49, compensation_cents=19_430_000, available_pay_cents=19_430_000,
            traditional_requested_cents=2_000_000, roth_requested_cents=800_000, roth_permitted=True,
            match_rate_bps=5_000, match_pay_share_bps=400,
        )
        request = PayrollEarnerRequest(
            gross_cash_wages_cents=19_430_000, workplace=workplace, hsa=hsa,
            california_match_sdi=CaliforniaMatchSDI.EXCLUDED,
        )
        quote = quote_payroll_return(2027, "Single", request, california=True)
        owner = quote.primary
        self.assertEqual((owner.workplace.employee_traditional_cents, owner.workplace.employee_roth_cents),
                         (2_000_000, 550_000))
        self.assertEqual(owner.workplace.unaccepted_roth_cents, 250_000)
        self.assertEqual(owner.workplace.employer_match_cents, 388_600)
        self.assertEqual((owner.hsa.payroll_cents, owner.hsa.employer_cents, owner.hsa.direct_cents),
                         (360_000, 90_000, 0))
        self.assertEqual(owner.hsa.unaccepted_payroll_cents, 40_000)
        self.assertEqual(owner.hsa.unaccepted_direct_cents, 100)
        self.assertEqual(owner.federal_income_wages_cents, 17_070_000)
        self.assertEqual(owner.federal_social_security_wages_cents, 19_070_000)
        self.assertEqual(owner.federal_medicare_wages_cents, 19_070_000)
        self.assertEqual(quote.social_security_cents, 1_182_340)
        self.assertEqual(quote.medicare_cents, 276_515)
        self.assertEqual(owner.california_pit_wages_cents, 17_520_000)
        self.assertEqual(owner.california_sdi_wages_cents, 19_520_000)
        self.assertEqual(owner.california_sdi_cents, 273_280)
        self.assertEqual(owner.wage_cash_before_taxes_cents, 16_520_000)
        self.assertEqual(quote.net_cash_before_income_taxes_cents, 14_787_865)

    def test_ineligible_payroll_hsa_leaves_wage_bases_intact(self):
        gross = 19_240_000
        hsa = HSAContributionRequest(age_at_year_end=66, months=(MEDICARE,) * 12, payroll_requested_cents=450_000,
                                     eligible_payroll_cents=gross, employer_requested_cents=50_000)
        request = PayrollEarnerRequest(gross_cash_wages_cents=gross, hsa=hsa)
        quote = quote_payroll_return(2027, "Single", request, california=True)
        owner = quote.primary
        self.assertEqual(owner.federal_income_wages_cents, gross)
        self.assertEqual(owner.federal_medicare_wages_cents, gross)
        self.assertEqual(owner.federal_social_security_wages_cents, 19_230_000)
        self.assertEqual(owner.california_pit_wages_cents, gross)
        self.assertEqual(owner.california_sdi_wages_cents, gross)
        self.assertEqual(owner.hsa.unaccepted_employer_cents, 50_000)
        self.assertEqual(owner.hsa.unaccepted_payroll_cents, 450_000)
        self.assertEqual(owner.wage_cash_before_taxes_cents, gross)

    def test_joint_medicare_and_family_hsa_use_each_owners_separate_facts(self):
        first_hsa = HSAContributionRequest(
            age_at_year_end=54, months=(FAMILY,) * 12, employer_requested_cents=100_000,
            payroll_requested_cents=550_000, eligible_payroll_cents=17_000_000, direct_requested_cents=25_000,
        )
        second_hsa = HSAContributionRequest(
            age_at_year_end=65, months=(SELF_ONLY,) * 6 + (MEDICARE,) * 6, payroll_requested_cents=50_000,
            eligible_payroll_cents=10_000_000, direct_requested_cents=225_000,
        )
        first = PayrollEarnerRequest(gross_cash_wages_cents=17_000_000, hsa=first_hsa)
        second = PayrollEarnerRequest(gross_cash_wages_cents=10_000_000, hsa=second_hsa)
        quote = quote_payroll_return(2027, "MFJ", first, spouse=second, california=True)
        self.assertEqual((quote.primary.hsa.account_contribution_cents, quote.spouse.hsa.account_contribution_cents),
                         (675_000, 275_000))
        self.assertEqual((quote.primary.federal_medicare_wages_cents, quote.spouse.federal_medicare_wages_cents),
                         (16_450_000, 9_950_000))
        self.assertEqual(quote.social_security_cents, 1_636_800)
        self.assertEqual(quote.medicare_cents, 382_800)
        self.assertEqual(quote.additional_medicare_cents, 12_600)
        self.assertEqual(quote.california_sdi_cents, 379_400)
        self.assertEqual(quote.federal_direct_hsa_deduction_cents, 250_000)
        self.assertEqual(quote.net_cash_before_income_taxes_cents, 23_738_400)

    def test_additional_medicare_uses_return_threshold_and_social_security_caps_each_earner(self):
        earner = PayrollEarnerRequest(gross_cash_wages_cents=20_000_000)
        single = quote_payroll_return(2027, "Single", earner)
        joint = quote_payroll_return(2027, "MFJ", earner, spouse=earner)
        self.assertEqual(single.additional_medicare_cents, 0)
        self.assertEqual(joint.additional_medicare_cents, 135_000)
        self.assertEqual(joint.social_security_cents, 2_384_520)
        self.assertIsNone(joint.primary.california_pit_wages_cents)
        self.assertIsNone(joint.primary.california_sdi_wages_cents)
        self.assertEqual(joint.federal_payroll_tax_cents, 3_099_520)

    def test_accepted_hsa_can_move_wages_across_the_additional_medicare_threshold(self):
        hsa = HSAContributionRequest(
            age_at_year_end=49, months=(SELF_ONLY,) * 12, payroll_requested_cents=450_000,
            eligible_payroll_cents=20_450_000,
        )
        request = PayrollEarnerRequest(gross_cash_wages_cents=20_450_000, hsa=hsa)
        result = quote_payroll_return(2027, "Single", request, california=True)
        disqualified = replace(hsa, months=(replace(SELF_ONLY, disqualifying_other_coverage=True),) * 12)
        higher = quote_payroll_return(2027, "Single", replace(request, hsa=disqualified), california=True)
        self.assertEqual(result.additional_medicare_cents, 0)
        self.assertEqual(higher.additional_medicare_cents, 4_050)
        self.assertEqual(result.social_security_cents, higher.social_security_cents)
        self.assertEqual(result.california_sdi_cents, higher.california_sdi_cents)

    def test_accepted_cafeteria_hsa_and_retirement_draw_from_one_paycheck_cash_base(self):
        hsa = HSAContributionRequest(age_at_year_end=45, months=(SELF_ONLY,) * 12,
                                     payroll_requested_cents=60_000, eligible_payroll_cents=100_000)
        workplace = WorkplaceContributionRequest(age_at_year_end=45, compensation_cents=100_000,
                                                 available_pay_cents=100_000, traditional_requested_cents=100_000)
        request = PayrollEarnerRequest(gross_cash_wages_cents=100_000, hsa=hsa, workplace=workplace)
        quote = quote_payroll_return(2027, "Single", request)
        self.assertEqual(quote.primary.hsa.payroll_cents, 60_000)
        self.assertEqual(quote.primary.workplace.employee_pay_reduction_cents, 40_000)
        self.assertEqual(quote.primary.workplace.unaccepted_traditional_cents, 60_000)
        self.assertEqual(quote.primary.wage_cash_before_taxes_cents, 0)
        self.assertEqual(quote.primary.federal_income_wages_cents, 0)
        self.assertEqual(quote.primary.federal_medicare_wages_cents, 40_000)

    def test_california_employer_match_needs_confirmed_sdi_treatment(self):
        workplace = WorkplaceContributionRequest(
            age_at_year_end=49, compensation_cents=10_000_000, available_pay_cents=10_000_000,
            traditional_requested_cents=500_000, match_rate_bps=5_000, match_pay_share_bps=600,
        )
        request = PayrollEarnerRequest(gross_cash_wages_cents=10_000_000, workplace=workplace)
        with self.assertRaisesRegex(ValueError, "match's California SDI"):
            quote_payroll_return(2027, "Single", request, california=True)
        excluded = replace(request, california_match_sdi=CaliforniaMatchSDI.EXCLUDED)
        subject = replace(request, california_match_sdi=CaliforniaMatchSDI.SUBJECT)
        yes = quote_payroll_return(2027, "Single", subject, california=True)
        no = quote_payroll_return(2027, "Single", excluded, california=True)
        self.assertEqual(yes.primary.california_sdi_wages_cents - no.primary.california_sdi_wages_cents, 250_000)
        self.assertEqual(yes.california_sdi_cents - no.california_sdi_cents, 3_500)
        self.assertEqual(yes.primary.california_pit_wages_cents, no.primary.california_pit_wages_cents)
        self.assertEqual(yes.federal_payroll_tax_cents, no.federal_payroll_tax_cents)
        self.assertEqual(yes.primary.wage_cash_before_taxes_cents, no.primary.wage_cash_before_taxes_cents)

    def test_invalid_households_and_unclassified_deposits_fail_closed(self):
        bare = PayrollEarnerRequest(gross_cash_wages_cents=0)
        with self.assertRaisesRegex(ValueError, "requires both earners"):
            quote_payroll_return(2027, "MFJ", bare)
        with self.assertRaisesRegex(ValueError, "requires both earners"):
            quote_payroll_return(2027, "Single", bare, spouse=bare)
        with self.assertRaisesRegex(ValueError, "Single or Married Filing Jointly"):
            quote_payroll_return(2027, "MFS", bare)
        hsa = HSAContributionRequest(age_at_year_end=49, months=(FAMILY,) * 12, direct_requested_cents=200_000)
        with self.assertRaisesRegex(ValueError, "both owners"):
            quote_payroll_return(2027, "MFJ", replace(bare, hsa=hsa), spouse=bare)
        workplace = WorkplaceContributionRequest(age_at_year_end=50, compensation_cents=100_000, available_pay_cents=0,
                                                 committed_additions_cents=100)
        with self.assertRaisesRegex(ValueError, "Classify other workplace additions"):
            replace(bare, workplace=workplace)
        with self.assertRaisesRegex(ValueError, "same owner and year-end age"):
            replace(bare, workplace=replace(workplace, committed_additions_cents=0), hsa=hsa)
        with self.assertRaisesRegex(ValueError, "same owner and year-end age"):
            replace(bare, age_at_year_end=48, hsa=hsa)


if __name__ == "__main__":
    unittest.main()
