import unittest
from dataclasses import replace

from contribution_policy import (
    HSACoverage,
    HSAContributionRequest,
    HSAMonth,
    WorkplaceContributionRequest,
    published_limits,
    quote_hsa,
    quote_married_hsas,
    quote_workplace,
)


SELF_ONLY = HSAMonth(coverage=HSACoverage.SELF_ONLY)
FAMILY = HSAMonth(coverage=HSACoverage.FAMILY)
MEDICARE = replace(SELF_ONLY, medicare=True)
WORKPLACE = WorkplaceContributionRequest(
    age_at_year_end=49,
    compensation_cents=10_000_000,
    available_pay_cents=10_000_000,
)


def hsa_request(age: int, months: tuple[HSAMonth, ...], **changes) -> HSAContributionRequest:
    return HSAContributionRequest(age_at_year_end=age, months=months, **changes)


class PublishedContributionTests(unittest.TestCase):
    def test_known_years_and_future_requires_a_named_policy(self):
        amounts = (
            (2026, (2_450_000, 7_200_000, 36_000_000, 800_000, 1_125_000, 15_000_000, 440_000, 875_000)),
            (2027, (2_550_000, 7_500_000, 37_500_000, 850_000, 1_175_000, 15_500_000, 450_000, 900_000)),
        )
        for year, expected in amounts:
            with self.subTest(year=year):
                limits = published_limits(year)
                self.assertEqual(limits.year, year)
                self.assertEqual(
                    (limits.elective_deferral_cents, limits.annual_additions_cents, limits.match_compensation_cents,
                     limits.standard_catch_up_cents, limits.age_60_to_63_catch_up_cents,
                     limits.prior_pay_roth_threshold_cents, limits.hsa_self_only_cents, limits.hsa_family_cents),
                    expected,
                )
        for year in (2025, 2028, True, 2027.0):
            with self.subTest(year=year), self.assertRaisesRegex(ValueError, "No published contribution policy"):
                published_limits(year)


class WorkplaceContributionTests(unittest.TestCase):
    def test_confirmed_fixed_employer_deposits_remain_separate_from_employee_pay(self) -> None:
        fixture = (
            ("Single base", 63, 9_888_000, 612_000, 204_000),
            ("Joint base primary", 63, 9_270_000, 612_000, 204_000),
            ("Joint base spouse", 61, 6_180_000, 306_000, 122_400),
            ("Single selected stress", 63, 9_888_000, 624_000, 208_000),
            ("Joint selected stress primary", 63, 9_270_000, 624_000, 208_000),
            ("Joint selected stress spouse", 61, 6_180_000, 312_000, 124_800),
        )
        for case, age, compensation, employee, employer in fixture:
            with self.subTest(case=case):
                request = replace(
                    WORKPLACE, age_at_year_end=age, compensation_cents=compensation, available_pay_cents=compensation,
                    traditional_requested_cents=employee, fixed_employer_traditional_cents=employer,
                )
                quote = quote_workplace(2027, request)
                self.assertEqual(quote.employee_traditional_cents, employee)
                self.assertEqual(quote.employee_pay_reduction_cents, employee)
                self.assertEqual(quote.fixed_employer_traditional_cents, employer)
                self.assertEqual(quote.employer_match_cents, 0)
                self.assertEqual(quote.annual_additions_cents, employee + employer)
                changed = quote_workplace(2027, replace(request, traditional_requested_cents=employee + 102_000))
                self.assertEqual(changed.fixed_employer_traditional_cents, employer)
                self.assertEqual(changed.employee_pay_reduction_cents, employee + 102_000)

    def test_fixed_employer_deposit_reserves_capacity_under_both_additions_limits(self) -> None:
        for compensation, employer, employee, limit in (
            (9_888_000, 7_140_000, 360_000, 7_500_000),
            (800_000, 700_000, 100_000, 800_000),
        ):
            with self.subTest(compensation=compensation):
                request = replace(
                    WORKPLACE, compensation_cents=compensation, available_pay_cents=compensation,
                    traditional_requested_cents=612_000, fixed_employer_traditional_cents=employer,
                )
                quote = quote_workplace(2027, request)
                self.assertEqual(quote.annual_additions_cents, limit)
                self.assertEqual(quote.employee_traditional_cents, employee)
                self.assertEqual(quote.unaccepted_traditional_cents, 612_000 - employee)
                self.assertEqual(quote.fixed_employer_traditional_cents, employer)
                only_employer = quote_workplace(2027, replace(request, traditional_requested_cents=0))
                self.assertEqual(only_employer.annual_additions_cents, employer)
                self.assertEqual(only_employer.employee_pay_reduction_cents, 0)
                with self.assertRaisesRegex(ValueError, "Confirmed fixed employer deposit exceeds"):
                    quote_workplace(2027, replace(request, fixed_employer_traditional_cents=limit + 1))
                with self.assertRaisesRegex(ValueError, "Confirmed fixed employer deposit exceeds"):
                    quote_workplace(2027, replace(request, committed_additions_cents=limit - employer + 1))

    def test_fixed_employer_deposit_distinguishes_confirmed_zero_and_refuses_a_match(self) -> None:
        self.assertIsNone(quote_workplace(2027, WORKPLACE).fixed_employer_traditional_cents)
        request = replace(WORKPLACE, fixed_employer_traditional_cents=0)
        self.assertEqual(quote_workplace(2027, request).fixed_employer_traditional_cents, 0)
        for value in (-1, True, 1.25):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "fixed employer deposit"):
                replace(request, fixed_employer_traditional_cents=value)
        for field, value in (
            ("match_rate_bps", 1), ("match_pay_share_bps", 1),
            ("match_eligible_compensation_cents", 0), ("match_catch_up", True),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "with rate-based matching"):
                replace(request, **{field: value})

    def test_matching_rate_above_full_match_respects_pay_share(self) -> None:
        """The match multiplier may exceed 100% of the matched deferral."""
        request = replace(WORKPLACE, traditional_requested_cents=900_000,
                          match_rate_bps=20_000, match_pay_share_bps=300)
        self.assertEqual(quote_workplace(2026, request).employer_match_cents, 600_000)
        with self.assertRaisesRegex(ValueError, 'share of pay'):
            replace(request, match_pay_share_bps=10_001)

    def test_year_end_catch_up_boundary_ages_and_rejected_excess(self):
        for age, catch_up in ((49, 0), (50, 850_000), (59, 850_000), (60, 1_175_000),
                              (61, 1_175_000), (62, 1_175_000), (63, 1_175_000), (64, 850_000)):
            with self.subTest(age=age):
                request = replace(WORKPLACE, age_at_year_end=age, traditional_requested_cents=4_000_000,
                                  catch_up_permitted=True, prior_sponsor_fica_wages_cents=10_000_000)
                quote = quote_workplace(2027, request)
                self.assertEqual(quote.regular_traditional_cents, 2_550_000)
                self.assertEqual(quote.catch_up_traditional_cents, catch_up)
                self.assertEqual(quote.annual_additions_cents, 2_550_000)
                self.assertEqual(quote.employee_pay_reduction_cents + quote.unaccepted_traditional_cents, 4_000_000)

    def test_prior_sponsor_wage_threshold_applies_only_to_catch_up(self):
        request = replace(WORKPLACE, age_at_year_end=60, catch_up_permitted=True, roth_permitted=True,
                          traditional_requested_cents=3_000_000, roth_requested_cents=1_175_000)
        for year, threshold, regular, catch_up in (
            (2026, 15_000_000, 2_450_000, 1_125_000),
            (2027, 15_500_000, 2_550_000, 1_175_000),
        ):
            with self.subTest(year=year):
                boundary = quote_workplace(year, replace(request, prior_sponsor_fica_wages_cents=threshold))
                high = quote_workplace(year, replace(request, prior_sponsor_fica_wages_cents=threshold + 1))
                self.assertEqual(boundary.catch_up_traditional_cents, 3_000_000 - regular)
                self.assertEqual(high.regular_traditional_cents, regular)
                self.assertEqual(high.catch_up_traditional_cents, 0)
                self.assertEqual(high.catch_up_roth_cents, catch_up)
                self.assertEqual(high.unaccepted_traditional_cents, 3_000_000 - regular)
                self.assertEqual(high.employee_roth_cents + high.unaccepted_roth_cents, 1_175_000)

    def test_missing_prior_sponsor_pay_fails_if_it_changes_the_quote(self):
        request = replace(WORKPLACE, age_at_year_end=60, catch_up_permitted=True, roth_permitted=True,
                          traditional_requested_cents=2_550_001)
        with self.assertRaisesRegex(ValueError, "prior-year FICA wages"):
            quote_workplace(2027, request)
        roth_only = replace(request, traditional_requested_cents=0, roth_requested_cents=2_550_001)
        self.assertEqual(quote_workplace(2027, roth_only).catch_up_roth_cents, 1)
        self.assertEqual(quote_workplace(2027, replace(request, catch_up_permitted=False)).unaccepted_traditional_cents, 1)

    def test_required_roth_has_no_effect_without_a_roth_election(self):
        request = replace(WORKPLACE, age_at_year_end=60, catch_up_permitted=True,
                          traditional_requested_cents=4_000_000, prior_sponsor_fica_wages_cents=15_500_001)
        quote = quote_workplace(2027, request)
        self.assertEqual(quote.employee_pay_reduction_cents, 2_550_000)
        self.assertEqual(quote.unaccepted_traditional_cents, 1_450_000)
        self.assertEqual(quote.employee_roth_cents, 0)

    def test_compensation_limit_prices_the_match_for_each_year(self):
        request = replace(WORKPLACE, compensation_cents=50_000_000, traditional_requested_cents=2_400_000,
                          match_rate_bps=5_000, match_pay_share_bps=600)
        self.assertEqual(quote_workplace(2026, request).employer_match_cents, 1_080_000)
        self.assertEqual(quote_workplace(2027, request).employer_match_cents, 1_125_000)
        restricted = replace(request, match_eligible_compensation_cents=2_000_000)
        self.assertEqual(quote_workplace(2027, restricted).employer_match_cents, 60_000)

    def test_annual_additions_caps_clip_employer_match_without_clipping_catch_up(self):
        request = replace(WORKPLACE, age_at_year_end=60, catch_up_permitted=True,
                          prior_sponsor_fica_wages_cents=0, traditional_requested_cents=4_000_000,
                          committed_additions_cents=4_700_000, match_rate_bps=10_000, match_pay_share_bps=600)
        quote = quote_workplace(2027, request)
        self.assertEqual(quote.annual_additions_cents, 7_500_000)
        self.assertEqual(quote.employer_match_cents, 250_000)
        self.assertEqual(quote.unaccepted_employer_match_cents, 350_000)
        self.assertEqual(quote.catch_up_traditional_cents, 1_175_000)
        self.assertEqual(quote.employee_pay_reduction_cents, 3_725_000)

    def test_low_compensation_and_post_deduction_available_pay_are_distinct(self):
        request = replace(WORKPLACE, age_at_year_end=65, compensation_cents=430_000, available_pay_cents=300_000,
                          catch_up_permitted=True, prior_sponsor_fica_wages_cents=0,
                          traditional_requested_cents=500_000, committed_additions_cents=130_001)
        quote = quote_workplace(2027, request)
        self.assertEqual(quote.annual_additions_cents, 430_000)
        self.assertEqual(quote.regular_traditional_cents, 299_999)
        self.assertEqual(quote.catch_up_traditional_cents, 1)
        self.assertEqual(quote.employee_pay_reduction_cents, 300_000)
        impossible = replace(request, committed_additions_cents=430_001)
        with self.assertRaisesRegex(ValueError, "annual additions ceiling"):
            quote_workplace(2027, impossible)

    def test_plan_regular_limit_and_optional_match_on_catch_up(self):
        request = replace(WORKPLACE, age_at_year_end=50, traditional_requested_cents=140_000,
                          catch_up_permitted=True, prior_sponsor_fica_wages_cents=0,
                          plan_regular_limit_cents=100_000, match_rate_bps=5_000, match_pay_share_bps=600)
        self.assertEqual(quote_workplace(2027, request).catch_up_traditional_cents, 40_000)
        self.assertEqual(quote_workplace(2027, request).employer_match_cents, 50_000)
        self.assertEqual(quote_workplace(2027, replace(request, match_catch_up=True)).employer_match_cents, 70_000)

    def test_invalid_pay_and_unavailable_roth_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Available pay"):
            replace(WORKPLACE, available_pay_cents=10_000_001)
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            replace(WORKPLACE, traditional_requested_cents=1.5)
        with self.assertRaisesRegex(ValueError, "designated Roth deferrals"):
            replace(WORKPLACE, roth_requested_cents=1)
        with self.assertRaisesRegex(ValueError, "true or false"):
            replace(WORKPLACE, catch_up_permitted="unknown")


class HSAContributionTests(unittest.TestCase):
    def test_mixed_months_round_the_owners_total_once(self) -> None:
        """Combine personal and shared monthly limits before converting to cents."""
        owners = hsa_request(54, (FAMILY,) * 11 + (SELF_ONLY,), direct_requested_cents=900_000)
        first, spouse = quote_married_hsas(2026, owners, owners, primary_family_share_bps=10_000)
        self.assertEqual((first.direct_cents, spouse.direct_cents), (838_750, 36_666))
        eligible = hsa_request(55, (FAMILY,) + (MEDICARE,) * 11, direct_requested_cents=900_000)
        self.assertEqual(quote_hsa(2026, eligible).direct_cents, 81_250)

    def test_change_in_tier_and_year_end_age_55(self):
        months = (SELF_ONLY,) * 6 + (FAMILY,) * 6
        self.assertEqual(quote_hsa(2026, hsa_request(54, months)).base_limit_cents, 657_500)
        older = quote_hsa(2027, hsa_request(55, months))
        self.assertEqual(older.base_limit_cents, 675_000)
        self.assertEqual(older.eligible_months, 12)
        self.assertEqual(older.catch_up_limit_cents, 100_000)

    def test_medicare_other_coverage_and_dependency_remove_months(self):
        months = (SELF_ONLY,) * 7 + (
            MEDICARE, replace(SELF_ONLY, disqualifying_other_coverage=True),
            replace(FAMILY, claimable_dependent=True), MEDICARE, MEDICARE,
        )
        quote = quote_hsa(2027, hsa_request(66, months, direct_requested_cents=1_000_000))
        self.assertEqual(quote.eligible_months, 7)
        self.assertEqual(quote.base_limit_cents, 262_500)
        self.assertEqual(quote.catch_up_limit_cents, 58_333)
        self.assertEqual(quote.direct_cents, 320_833)
        self.assertEqual(quote.unaccepted_direct_cents, 679_167)

    def test_december_coverage_does_not_silently_assume_last_month_rule(self):
        months = (HSAMonth(),) * 11 + (FAMILY,)
        quote = quote_hsa(2027, hsa_request(55, months))
        self.assertEqual(quote.eligible_months, 1)
        self.assertEqual(quote.base_limit_cents, 75_000)
        self.assertEqual(quote.catch_up_limit_cents, 8_333)

    def test_funding_reconciles_and_cafeteria_payroll_counts_in_form_8889_employer_total(self):
        request = hsa_request(55, (SELF_ONLY,) * 12, employer_requested_cents=150_000,
                              payroll_requested_cents=400_000, eligible_payroll_cents=300_000,
                              direct_requested_cents=200_000)
        quote = quote_hsa(2027, request)
        self.assertEqual((quote.employer_cents, quote.payroll_cents, quote.direct_cents), (150_000, 300_000, 100_000))
        self.assertEqual(quote.form_8889_employer_cents, 450_000)
        self.assertEqual(quote.account_contribution_cents, 550_000)
        self.assertEqual((quote.unaccepted_employer_cents, quote.unaccepted_payroll_cents,
                          quote.unaccepted_direct_cents), (0, 100_000, 100_000))

    def test_medicare_for_full_year_rejects_all_prospective_funding(self):
        request = hsa_request(70, (MEDICARE,) * 12, employer_requested_cents=100_001,
                              payroll_requested_cents=50_000, direct_requested_cents=1, eligible_payroll_cents=50_000)
        quote = quote_hsa(2027, request)
        self.assertEqual(quote.account_contribution_cents, 0)
        self.assertEqual((quote.unaccepted_employer_cents, quote.unaccepted_payroll_cents,
                          quote.unaccepted_direct_cents), (100_001, 50_000, 1))

    def test_couple_shares_family_limit_but_cannot_share_either_catch_up(self):
        primary = hsa_request(56, (FAMILY,) * 12, direct_requested_cents=1_500_000)
        spouse = hsa_request(55, (SELF_ONLY,) * 12)
        first, second = quote_married_hsas(2027, primary, spouse, primary_family_share_bps=7_500)
        self.assertEqual((first.base_limit_cents, second.base_limit_cents), (675_000, 225_000))
        self.assertEqual((first.catch_up_limit_cents, second.catch_up_limit_cents), (100_000, 100_000))
        self.assertEqual(first.direct_cents, 775_000)
        self.assertEqual(second.account_contribution_cents, 0)

    def test_mixed_married_months_keep_individual_caps_when_family_pool_does_not_apply(self):
        primary = hsa_request(54, (FAMILY,) * 8 + (SELF_ONLY,) * 4)
        spouse = hsa_request(65, (SELF_ONLY,) * 4 + (MEDICARE,) * 4 + (SELF_ONLY,) * 4)
        first, second = quote_married_hsas(2027, primary, spouse)
        self.assertEqual((first.base_limit_cents, second.base_limit_cents), (600_000, 300_000))
        self.assertEqual((first.eligible_months, second.eligible_months), (12, 8))
        self.assertEqual((first.catch_up_limit_cents, second.catch_up_limit_cents), (0, 66_666))

    def test_incomplete_or_unknown_eligibility_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "12 confirmed"):
            hsa_request(55, (SELF_ONLY,) * 11)
        with self.assertRaisesRegex(ValueError, "confirmed coverage"):
            HSAMonth(coverage="unknown")
        with self.assertRaisesRegex(ValueError, "true or false"):
            HSAMonth(medicare=None)
        primary = hsa_request(55, (FAMILY,) * 12)
        with self.assertRaisesRegex(ValueError, "family allocation"):
            quote_married_hsas(2027, primary, primary, primary_family_share_bps=10_001)


if __name__ == "__main__":
    unittest.main()
