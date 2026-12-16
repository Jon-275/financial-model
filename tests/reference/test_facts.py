"""Hand-priced facts: each expected figure is typed here from paper arithmetic, never computed by the code under test."""
from __future__ import annotations

import unittest
from dataclasses import replace
from fractions import Fraction as F

import facts


class WorkingCoupleTest(unittest.TestCase):
    """Salary 95,000 growing 3.5% a year, inflation 2.5%, pay split evenly."""

    def setUp(self) -> None:
        self.household = facts.HOUSEHOLDS['working couple']

    def test_first_year(self) -> None:
        year = facts.year(self.household, 1)
        self.assertEqual((year.year, year.age, year.spouse_age, year.working), (2027, 36, 34, True))
        self.assertEqual(year.price_index, F('1.025'))
        self.assertEqual(year.wages, F('98325'))                # 95,000 x 1.035
        self.assertEqual(year.primary_wages, F('49162.5'))
        self.assertEqual(year.spouse_wages, F('49162.5'))
        self.assertEqual(year.deferral, F('5125'))              # 5,000 x 1.025
        self.assertEqual(year.employer_match, F('2050'))
        self.assertEqual(year.roth_target, F('4100'))
        self.assertEqual(year.core_spending, F('59450'))        # 58,000 x 1.025
        self.assertEqual(year.cash_income, F('93200'))          # 98,325 - 5,125
        self.assertEqual((year.social_security, year.healthcare), (0, 0))

    def test_second_year(self) -> None:
        year = facts.year(self.household, 2)
        self.assertEqual(year.price_index, F('1.050625'))
        self.assertEqual(year.wages, F('101766.375'))           # 95,000 x 1.071225
        self.assertEqual(year.deferral, F('5253.125'))
        self.assertEqual(year.employer_match, F('2101.25'))
        self.assertEqual(year.core_spending, F('60936.25'))
        self.assertEqual(year.cash_income, F('96513.25'))

    def test_third_year(self) -> None:
        year = facts.year(self.household, 3)
        self.assertEqual(year.price_index, F('1.076890625'))
        self.assertEqual(year.wages, F('105328.198125'))        # 95,000 x 1.108717875
        self.assertEqual(year.primary_wages, F('52664.0990625'))
        self.assertEqual(year.deferral, F('5384.453125'))
        self.assertEqual(year.employer_match, F('2153.78125'))
        self.assertEqual(year.roth_target, F('4307.5625'))
        self.assertEqual(year.core_spending, F('62459.65625'))
        self.assertEqual(year.cash_income, F('99943.745'))

    def test_a_deferral_above_pay_is_held_to_pay(self) -> None:
        low = replace(self.household, salary=F(4_000))
        self.assertEqual(facts.year(low, 1).deferral, F('4140'))   # pay 4,000 x 1.035, under 5,125


class RetiredCoupleTest(unittest.TestCase):
    """Benefits of 30,000 claimed at 62, spending 70,000, healthcare 9,000 each before 65 and 6,000 from 65."""

    def setUp(self) -> None:
        self.household = facts.HOUSEHOLDS['retired couple']

    def test_first_year(self) -> None:
        year = facts.year(self.household, 1)
        self.assertEqual((year.year, year.age, year.spouse_age, year.working), (2027, 63, 63, False))
        self.assertEqual(year.social_security, F('30750'))      # 30,000 x 1.025
        self.assertEqual(year.core_spending, F('71750'))        # 70,000 x 1.025
        self.assertEqual(year.healthcare, F('9225'))            # (9,000 + 9,000) / 2 x 1.025
        self.assertEqual(year.cash_income, F('30750'))
        self.assertEqual((year.wages, year.deferral, year.employer_match, year.roth_target), (0, 0, 0, 0))

    def test_second_year(self) -> None:
        year = facts.year(self.household, 2)
        self.assertEqual(year.social_security, F('31518.75'))
        self.assertEqual(year.core_spending, F('73543.75'))
        self.assertEqual(year.healthcare, F('9455.625'))

    def test_third_year_both_reach_65(self) -> None:
        year = facts.year(self.household, 3)
        self.assertEqual((year.age, year.spouse_age), (65, 65))
        self.assertEqual(year.social_security, F('32306.71875'))
        self.assertEqual(year.core_spending, F('75382.34375'))
        self.assertEqual(year.healthcare, F('6461.34375'))      # (6,000 + 6,000) / 2 x 1.076890625

    def test_one_person_at_65_takes_the_average_of_the_two_budgets(self) -> None:
        mixed = replace(self.household, spouse_age=60)
        self.assertEqual(facts.year(mixed, 3).healthcare, F('8076.6796875'))   # (6,000 + 9,000) / 2 x 1.076890625

    def test_benefits_wait_for_the_claim_age(self) -> None:
        later = replace(self.household, claim_age=65)
        self.assertEqual(facts.year(later, 2).social_security, 0)
        self.assertEqual(facts.year(later, 3).social_security, F('32306.71875'))

    def test_falling_prices_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            facts.year(replace(self.household, inflation=F('-0.01')), 1)


if __name__ == '__main__':
    unittest.main()
