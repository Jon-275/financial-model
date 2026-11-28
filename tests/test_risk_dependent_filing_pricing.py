"""Independent income-tax and eligibility cases for the bounded 2026 wage quote."""

from dataclasses import replace
from decimal import Decimal as D
import unittest

from risk_engine.dependent_filing import (
    DependentHome, DependentWageReturn, UnsupportedDependentReturn, price_dependent_wages_2026,
)


HOH = DependentWageReturn(
    home=DependentHome(
        tax_year=2026, full_year_us_ca_resident=True, relationship='birth child',
        dependent_confirmed=True, days_main_home=183, home_cost=D('24000'),
        taxpayer_home_cost=D('12000.01'), marital_history='never married',
        california_registered_partner=False,
    ),
    elected_status='HOH', wages=D('150000'), taxpayer_age=46, child_age=8,
    unadjusted_standard_deduction=True, child_tax_credit_facts_confirmed=True,
    full_year_qualifying_coverage=True, marketplace_credit_or_advance=False,
    other_tax_items=(),
)
QSS = replace(HOH, elected_status='QSS', home=replace(
    HOH.home, marital_history='widowed and unmarried', spouse_death_year=2024,
    could_file_joint_in_death_year=True, days_main_home=365,
))


class DependentWagePricingTests(unittest.TestCase):
    def assert_unsupported(self, facts: DependentWageReturn, reason: str) -> None:
        """Reject a fact pattern with a stable, specific reason."""
        with self.assertRaises(UnsupportedDependentReturn) as caught:
            price_dependent_wages_2026(facts)
        self.assertEqual(caught.exception.reason, reason)

    def test_150000_reference_before_and_after_credits(self) -> None:
        """Keep the established tax fixture and independently extend it through credits."""
        # IRS Rev. Proc. 2025-32 §§ 4.01, .05, .10 and .14 and FTB Schedule Y/Z.
        cases = (
            (HOH, '125850', '20991', '15574', '7072.942', '158', '18791', '6423.942'),
            (QSS, '117800', '15340', '2548', '5646.24', '316', '13140', '4839.24'),
        )
        for facts, fed_base, fed, tentative_amt, ca, personal, net_fed, net_ca in cases:
            with self.subTest(status=facts.elected_status):
                quote = price_dependent_wages_2026(facts)
                self.assertEqual((quote.tax_year, quote.filing_status), (2026, facts.elected_status))
                self.assertEqual(quote.federal_taxable, D(fed_base))
                self.assertEqual(quote.federal_regular, D(fed))
                self.assertEqual(quote.federal_tentative_amt, D(tentative_amt))
                self.assertEqual(quote.federal_amt, D(0))
                self.assertEqual(quote.federal_child_credit, D('2200'))
                self.assertEqual(quote.california_taxable, D('138200'))
                self.assertEqual(quote.california_regular, D(ca))
                self.assertEqual(quote.california_personal_exemption, D(personal))
                self.assertEqual(quote.california_dependent_exemption, D('491'))
                self.assertEqual((quote.federal_income_tax, quote.california_income_tax), (D(net_fed), D(net_ca)))

    def test_exact_home_cost_and_day_boundaries(self) -> None:
        """Require strictly over half the home costs and the right shared-home period."""
        for facts in (HOH, QSS):
            with self.subTest(status=facts.elected_status):
                self.assert_unsupported(replace(facts, home=replace(facts.home, taxpayer_home_cost=D('12000'))),
                                        'home_cost_share')
                self.assertEqual(price_dependent_wages_2026(facts).filing_status, facts.elected_status)
        self.assert_unsupported(replace(HOH, home=replace(HOH.home, days_main_home=182)), 'home_days')
        self.assert_unsupported(replace(QSS, home=replace(QSS.home, days_main_home=364)), 'qss_home_days')
        survivor_hoh = replace(QSS, elected_status='HOH', home=replace(QSS.home, days_main_home=364))
        self.assertEqual(price_dependent_wages_2026(survivor_hoh).filing_status, 'HOH')
        self.assert_unsupported(replace(QSS, elected_status='HOH'), 'eligible_for_qss')

    def test_death_year_joint_eligibility_and_window(self) -> None:
        """Keep the death-year return and both years after it separate from expiry."""
        for death_year in (2024, 2025):
            with self.subTest(death_year=death_year):
                facts = replace(QSS, home=replace(QSS.home, spouse_death_year=death_year))
                self.assertEqual(price_dependent_wages_2026(facts).filing_status, 'QSS')
        stepchild = replace(QSS, home=replace(QSS.home, relationship='stepchild'))
        self.assertEqual(price_dependent_wages_2026(stepchild).filing_status, 'QSS')
        for changes, reason in (
            ({'spouse_death_year': 2023}, 'qss_window'),
            ({'spouse_death_year': 2026}, 'death_year_return'),
            ({'spouse_death_year': 2027}, 'death_year_facts'),
            ({'could_file_joint_in_death_year': False}, 'qss_joint_eligibility'),
            ({'could_file_joint_in_death_year': None}, 'death_year_facts'),
            ({'marital_history': 'remarried'}, 'marital_history'),
        ):
            with self.subTest(changes=changes):
                self.assert_unsupported(replace(QSS, home=replace(QSS.home, **changes)), reason)
        expired_survivor = replace(QSS, elected_status='HOH', home=replace(QSS.home, spouse_death_year=2023))
        self.assertEqual(price_dependent_wages_2026(expired_survivor).filing_status, 'HOH')
        self.assert_unsupported(replace(HOH, elected_status='QSS'), 'qss_window')

    def test_unproven_or_inconsistent_home_facts(self) -> None:
        """Fail closed on residency, dependency, and conflicting household facts."""
        cases = (
            ({'tax_year': 2027}, 'tax_year'),
            ({'full_year_us_ca_resident': False}, 'residency'),
            ({'relationship': 'foster child'}, 'relationship'),
            ({'relationship': 'stepchild'}, 'relationship'),
            ({'dependent_confirmed': False}, 'dependent'),
            ({'days_main_home': 366}, 'home_days'),
            ({'home_cost': D('Infinity')}, 'home_cost'),
            ({'taxpayer_home_cost': D('24000.01')}, 'home_cost'),
            ({'california_registered_partner': True}, 'california_registered_partner'),
            ({'spouse_death_year': 2024}, 'death_year_facts'),
        )
        for changes, reason in cases:
            with self.subTest(changes=changes):
                self.assert_unsupported(replace(HOH, home=replace(HOH.home, **changes)), reason)

    def test_credit_coverage_and_other_tax_items_have_explicit_gates(self) -> None:
        """Reject facts that could change deductions, dependents, or coverage amounts."""
        cases = (
            ({'elected_status': 'Single'}, 'filing_election'),
            ({'taxpayer_age': 65}, 'taxpayer_age'),
            ({'child_age': 0}, 'child_age'),
            ({'child_age': 17}, 'child_age'),
            ({'unadjusted_standard_deduction': False}, 'deduction'),
            ({'child_tax_credit_facts_confirmed': False}, 'child_tax_credit'),
            ({'full_year_qualifying_coverage': False}, 'coverage'),
            ({'marketplace_credit_or_advance': True}, 'marketplace'),
            ({'other_tax_items': ('Social Security income',)}, 'other_tax_items'),
            ({'other_tax_items': ('federal qualified overtime deduction',)}, 'other_tax_items'),
            ({'other_tax_items': ('California incentive stock option adjustment',)}, 'other_tax_items'),
            ({'other_tax_items': ('federal child and dependent care credit',)}, 'other_tax_items'),
        )
        for changes, reason in cases:
            with self.subTest(changes=changes):
                self.assert_unsupported(replace(HOH, **changes), reason)

    def test_wage_bands_have_unambiguous_endpoints(self) -> None:
        """Verify both accepted endpoints and reject unsupported amounts one cent away."""
        cases = (
            (HOH, '133000', '14711', '4842.942'),
            (HOH, '162194', '21717.56', '7557.984'),
            (QSS, '133000', '9400', '3479.24'),
            (QSS, '162194', '15822.68', '5814.76'),
        )
        for facts, wages, expected_federal, expected_california in cases:
            with self.subTest(status=facts.elected_status, wages=wages):
                quote = price_dependent_wages_2026(replace(facts, wages=D(wages)))
                self.assertEqual((quote.federal_income_tax, quote.california_income_tax),
                                 (D(expected_federal), D(expected_california)))
        for wages in ('132999.99', '162194.01', 'NaN'):
            with self.subTest(wages=wages):
                self.assert_unsupported(replace(HOH, wages=D(wages)), 'income_range')

    def test_minimum_tax_is_below_regular_tax_even_after_credits(self) -> None:
        """Check both bounds using the full wage basis and conservative CA thresholds."""
        for facts, ca_2025_amt_exemption in ((HOH, 92749), (QSS, 123667)):
            for wages in (D('133000'), D('162194')):
                with self.subTest(status=facts.elected_status, wages=wages):
                    quote = price_dependent_wages_2026(replace(facts, wages=wages))
                    ca_tentative_upper_bound = (wages - ca_2025_amt_exemption) * D('.07')
                    self.assertLess(ca_tentative_upper_bound, quote.california_income_tax)
                    self.assertLess(quote.federal_tentative_amt, quote.federal_income_tax)
