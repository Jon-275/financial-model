"""Pin the home-cost, residency and death-year boundaries used in the filing plan."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from dependent_filing_reference import HomeFacts, eligibility


class DependentFilingReferenceTests(TestCase):
    def setUp(self) -> None:
        """Use a fictional home with one confirmed dependent child."""
        self.home = HomeFacts(
            year=2026, residency='full-year US and CA', relationship='birth child', dependent_confirmed=True,
            days_main_home=365, home_cost=Decimal('24000'), taxpayer_cost=Decimal('12000.01'),
            marital_history='never married',
        )

    def test_more_than_half_of_home_cost_and_residency(self) -> None:
        """Verify both strict halfway tests, including leap-year residency."""
        for days, paid, expected in (
            (182, '12000.01', set()), (183, '12000.01', {'HOH'}),
            (365, '12000.00', set()), (365, '11999.99', set()),
        ):
            with self.subTest(days=days, paid=paid):
                facts = replace(self.home, days_main_home=days, taxpayer_cost=Decimal(paid))
                self.assertEqual(eligibility(facts), expected)
        leap = replace(self.home, year=2028)
        self.assertEqual(eligibility(replace(leap, days_main_home=183)), set())
        self.assertEqual(eligibility(replace(leap, days_main_home=184)), {'HOH'})
        below_half = replace(self.home, home_cost=Decimal('24000.00000000000000000000000000000003'),
                             taxpayer_cost=Decimal('12000.00000000000000000000000000000001'))
        self.assertEqual(eligibility(below_half), set())

    def test_death_year_two_qualifying_years_and_expiry(self) -> None:
        """Verify the transition and the annual QSS home-cost and residency facts."""
        survivor = replace(
            self.home, marital_history='widowed and unmarried', spouse_death_year=2026,
            could_file_joint_in_death_year=True, relationship='stepchild',
        )
        for year, days, expected in (
            (2026, 365, {'MFJ'}), (2027, 365, {'QSS'}),
            (2028, 366, {'QSS'}), (2029, 365, {'HOH'}),
        ):
            with self.subTest(year=year):
                self.assertEqual(eligibility(replace(survivor, year=year, days_main_home=days)), expected)
        self.assertEqual(eligibility(replace(survivor, year=2028, days_main_home=365)), {'HOH'})
        self.assertEqual(eligibility(replace(survivor, year=2027, could_file_joint_in_death_year=False)), {'HOH'})
        self.assertEqual(eligibility(replace(survivor, year=2027, taxpayer_cost=Decimal('12000'))), set())

    def test_out_of_scope_or_inconsistent_facts_are_reported(self) -> None:
        """Fail closed when the reference does not cover the household."""
        for values, reason in (
            ({'residency': 'part-year CA'}, 'full-year'),
            ({'relationship': 'foster child'}, 'birth child'),
            ({'dependent_confirmed': False}, 'eligible dependent'),
            ({'days_main_home': 366}, 'number of days'),
            ({'taxpayer_cost': Decimal('NaN')}, 'finite decimal'),
            ({'taxpayer_cost': Decimal('24001')}, 'within it'),
            ({'spouse_death_year': 2024}, 'conflict'),
            ({'marital_history': 'widowed and unmarried'}, 'death year'),
            ({'marital_history': 'married living apart'}, 'never-married'),
        ):
            with self.subTest(values=values):
                with self.assertRaisesRegex(ValueError, reason):
                    eligibility(replace(self.home, **values))
