"""Hold the engine's pooled brokerage year to the independent reference.

Two comparisons, both described in ``brokerage_reference_check``:

- every plan year of the 52 recorded households: the engine's amounts against the exact
  reference priced at the engine's own binary inputs, each amount within its bound
  (``BOUNDS``, two to six units in the last place of the year's largest operand), and each
  year opening at the value, basis and carried loss the year before closed with;
- the reference's 26 frozen examples (32 years): the engine's own brokerage functions
  against the figures typed there by hand, to the cent, and against the exact reference at
  the same binary inputs within the same bounds.

A planted error of one tenth of a cent in an engine amount, and one of two units more than
an amount's bound, are each shown to be caught, so the comparison is known to be able to fail.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from math import inf, nextafter, ulp
from unittest import TestCase

import brokerage_reference_check as check
import python_baseline

EXAMPLES = json.loads((check.REFERENCE.parent / 'brokerage_examples.json').read_text(encoding='utf-8'))['examples']
CENT = Fraction(1, 100)
COUNTED: Counter[str] = Counter()
WORST: dict[str, tuple[Fraction, str]] = {}


def tearDownModule() -> None:
    """Say how much was compared and the largest distance found, so an empty run cannot pass unnoticed."""
    print('\nbrokerage reference: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))
    for name, (distance, where) in sorted(WORST.items()):
        print(f'brokerage reference: largest distance in {name}: {float(distance):.3f} units in the last place '
              f'(bound {check.BOUNDS[name]}), {where}')


def noted(where: str, year: check.EngineYear) -> list[str]:
    """Keep the largest distance of each amount and return the amounts outside their bounds."""
    for name, distance in check.distances(year).items():
        if distance >= WORST.get(name, (Fraction(-1), ''))[0]:
            WORST[name] = (distance, where)
    return check.outside(year)


class RecordedYearTests(TestCase):
    """Every recorded plan year against the exact reference."""

    def test_every_year_of_every_household_is_within_the_bound(self) -> None:
        """2,169 years: nine amounts each, none further than its bound from the exact figure, and no input refused."""
        for household in python_baseline.households():
            for year in check.engine_years(household.name):
                where = f'{household.name} {year.year}'
                self.assertEqual(noted(where, year), [], where)
                COUNTED['recorded years compared'] += 1
                COUNTED['recorded years with a sale'] += year.inputs['sale'] > 0
                COUNTED['recorded years with a sale and a yield'] += (
                    year.inputs['sale'] > 0 and year.inputs['interest_yield'] + year.inputs['dividend_yield'] > 0)
                COUNTED['recorded years whose loss was limited by taxable income'] += year.loss_unused > 0
                COUNTED['recorded amounts compared'] += len(check.COMPARED)
            COUNTED['households'] += 1
        self.assertEqual((COUNTED['households'], COUNTED['recorded years compared']), (52, 2169))
        self.assertGreater(COUNTED['recorded years with a sale and a yield'], 500)

    def test_the_sale_never_exceeds_the_value_and_an_empty_account_has_no_basis(self) -> None:
        """The reference refuses both; the engine never asks either of it."""
        for household in python_baseline.households():
            for year in check.engine_years(household.name):
                self.assertLessEqual(year.inputs['sale'], year.inputs['value'], (household.name, year.year))
                if year.inputs['value'] == 0:
                    self.assertEqual(year.inputs['basis'], 0, (household.name, year.year))
                if year.amounts['closing_value'] == 0:
                    self.assertEqual(year.amounts['closing_basis'], 0, (household.name, year.year))

    def test_each_year_opens_where_the_year_before_closed(self) -> None:
        """2,117 pairs of years: the opening value, basis and carried loss are the closing ones, by hex."""
        for household in python_baseline.households():
            years = check.engine_years(household.name)
            self.assertEqual(check.chain_breaks(years), [], household.name)
            COUNTED['recorded year pairs opening at the last close'] += len(years) - 1
        self.assertEqual(COUNTED['recorded year pairs opening at the last close'], 2117)
        years = check.engine_years('texas-example')
        for opening, closing in check.CHAIN:
            planted = (years[0], replace(years[1], inputs={**years[1].inputs,
                                                           opening: nextafter(years[1].inputs[opening], inf)}))
            self.assertEqual(len(check.chain_breaks(planted)), 1, opening)
            self.assertIn(f'{opening}: ', check.chain_breaks(planted)[0])

    def test_a_planted_error_above_the_bound_is_caught(self) -> None:
        """An engine amount moved by two units more than its bound is named as outside it."""
        year = next(year for year in check.engine_years('texas-example')
                    if year.inputs['sale'] > 0 and year.amounts['interest'] > 0)
        one = check.unit(year)
        for name in check.COMPARED:
            self.assertEqual(check.outside(year), [])
            beyond = replace(year, amounts={**year.amounts, name: year.amounts[name] + (check.BOUNDS[name] + 2) * one})
            self.assertEqual([found.split(':')[0] for found in check.outside(beyond)], [name])
        self.assertEqual(one, ulp(max(year.inputs['value'], year.amounts['closing_value'], year.amounts['closing_basis'],
                                      year.inputs['basis'], year.inputs['sale'], year.inputs['deposit'])))


class ExampleTests(TestCase):
    """The 26 frozen examples through the engine's own brokerage functions."""

    def priced(self) -> list[tuple[str, dict[str, str], check.EngineYear]]:
        """Price every example year with the engine; return its id, its typed figures and the engine's year."""
        year_tax = check.plan('texas-example')[1][-1].tax
        return [(f'{example["id"]} year {number}', year['expected'],
                 check.example_year({name: float(Fraction(text)) for name, text in year['inputs'].items()}, year_tax))
                for example in EXAMPLES for number, year in enumerate(example['years'], 1)]

    def test_every_example_is_reproduced_to_the_cent(self) -> None:
        """32 years of 26 examples: each of nine amounts is the typed figure when both are shown in cents."""
        priced = self.priced()
        self.assertEqual((len(EXAMPLES), len(priced)), (26, 32))
        for where, expected, year in priced:
            for name in check.COMPARED:
                self.assertLess(abs(Fraction(year.amounts[name]) - Fraction(expected[name])), CENT / 2, (where, name))
                COUNTED['example amounts equal to the cent'] += 1
            self.assertEqual(year.loss_unused, 0, where)
            self.assertEqual(noted(where, year), [], where)
            COUNTED['example years compared'] += 1

    def test_a_planted_error_of_a_tenth_of_a_cent_is_not_hidden_by_the_cent(self) -> None:
        """The cent comparison is not the only one: a tenth of a cent is far outside the bound in units."""
        where, _, year = self.priced()[1]
        moved = replace(year, amounts={**year.amounts, 'interest': year.amounts['interest'] + 0.001})
        self.assertGreater(check.distances(moved)['interest'], 1000 * check.BOUND, where)

    def test_the_design_rows_come_out_of_the_engine(self) -> None:
        """Design table rows 2, 3 and 8: 11,550 and 6,510 kept; nothing at a full sale; 7,700 of interest, not 9,625."""
        figures = {where: year.amounts for where, _, year in self.priced()}
        partial = figures['at_cost_sale_400000 year 1']
        self.assertEqual((round(partial['interest'], 6), round(partial['dividends'], 6), round(partial['closing_basis'], 6)),
                         (11550.0, 6510.0, 618060.0))
        full = figures['at_cost_full_sale year 1']
        self.assertEqual((full['interest'], full['dividends'], full['closing_value'], full['closing_basis']), (0, 0, 0, 0))
        self.assertEqual(round(figures['order_2_sale_100000_of_500000 year 1']['interest'], 6), 7700.0)
