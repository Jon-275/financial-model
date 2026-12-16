"""Measure what the brokerage income fix (H2-1) moves, against the engine without it.

The engine without the fix is the commit ``brokerage_movement.BASE_COMMIT``, read from git and
run in its own process. Both engines run the recorded households; ``brokerage_movement``
compares every stored field of every year by hex. What must hold:

- must not move: every field of every year before a household's first year with a
  brokerage sale and a yield is bit-identical, and a household with no such year is
  identical in every year (the fix adds three funding fields, which are named);
- no household's first shortfall comes earlier, and every year whose tax rose names its
  cause: a taxed amount of that year that rose (traditional draw, conversion, brokerage
  income, realized gain, taxable Social Security) or a premium credit that fell. A year
  that only opens from another state is not explained by that.

The counts, the direction of tax and shortfall age per household, every year whose tax rose
with its cause, and for each household whose plan tax rose the sum of its lower and higher
years and the last year of its brokerage and traditional accounts in both engines (a larger
account against one kept longer) are printed. Synthetic entries show that each check can fail.
All data is fictional.
"""

from __future__ import annotations

import copy
import json
from collections import Counter
from functools import cache
from typing import Any
from unittest import TestCase

import brokerage_movement as movement
import python_baseline
import python_baseline_model

ADDED = ['funding.brokerage_basis_sold', 'funding.dividends', 'funding.interest']
LINES: list[str] = []


def tearDownModule() -> None:
    """Print the measured movement, so every figure quoted elsewhere is printed by this test."""
    print('\n' + '\n'.join(f'brokerage movement: {line}' for line in LINES))


@cache
def report() -> movement.Report:
    """Compare the engine without the fix (from git) with the engine here, for every recorded household."""
    before = movement.commit_results()
    after = {}
    for household in python_baseline.households():
        ledger, funding = python_baseline.computed(python_baseline_model.model(python_baseline.read(household.name)))
        # Through JSON, as the other side is, so both hold the same stored types.
        after[household.name] = json.loads(json.dumps({'ledger': ledger, 'funding': funding}))
    return movement.compare(before, after)


class MovementTests(TestCase):
    """The fix against the engine without it."""

    def test_nothing_moves_before_the_first_sale_with_a_yield(self) -> None:
        """No field of any year before the first sale year differs; a household that never sells with a yield is identical."""
        found = report()
        totals = found.totals()
        self.assertEqual(totals['households'], 52)
        self.assertEqual(totals['moved_before_first_sale'], 0)
        self.assertEqual(totals['fields_added'], ADDED)
        self.assertEqual(totals['fields_removed'], [])
        for item in found.households:
            if item.first_sale_year is None:
                self.assertEqual((item.first_moved_year, item.years_unchanged), (None, item.years), item.household)
            elif item.first_moved_year is not None:
                self.assertGreaterEqual(item.first_moved_year, item.first_sale_year, item.household)
        LINES.extend([
            f'{totals["households"]} households, {totals["years"]} years; '
            f'{totals["households_with_a_sale_and_a_yield"]} sell with a yield, {totals["households_moved"]} moved',
            f'{totals["years_unchanged"]} years unchanged by hex, {totals["years_moved"]} moved, '
            f'{totals["moved_before_first_sale"]} fields moved before a first sale year',
            f'fields added to every year: {", ".join(totals["fields_added"])}',
            f'{len(totals["fields_moved"])} fields moved, by name and count of years: {totals["fields_moved"]}',
            'first sale year (first moved year) by household: ' + ', '.join(
                f'{item.household} {item.first_sale_year} ({item.first_moved_year})'
                for item in found.households if item.first_sale_year is not None),
        ])

    def test_tax_and_shortfall_age_move_as_counted_with_every_contrary_year_named(self) -> None:
        """No shortfall comes earlier, and every year whose tax rose names a taxed amount that rose or a credit that fell."""
        found = report()
        totals = found.totals()
        self.assertNotIn('earlier', totals['shortfall_age'])
        self.assertNotIn('new', totals['shortfall_age'])
        self.assertEqual([year for item in found.households for year in item.contrary if year.kind != 'tax'], [])
        unexplained = [(item.household, year.year) for item in found.households for year in item.contrary
                       if year.cause.startswith('not identified')]
        self.assertEqual(unexplained, [])
        LINES.extend([
            f'plan tax by household: {totals["tax"]}; first shortfall age by household: {totals["shortfall_age"]}',
            'households whose plan tax rose: ' + ', '.join(
                f'{item.household} ({item.tax_before:.2f} to {item.tax_after:.2f})'
                for item in found.households if item.tax_direction == 'higher'),
            *(f'{item.household}: tax {lower:+.2f} in lower years, {higher:+.2f} in higher years; last brokerage '
              f'year {item.last_brokerage_year[0]} to {item.last_brokerage_year[1]}, last traditional year '
              f'{item.last_traditional_year[0]} to {item.last_traditional_year[1]}'
              for item, (lower, higher) in ((item, tax_split(item)) for item in found.households
                                            if item.tax_direction == 'higher')),
            'shortfall ages moved: ' + ', '.join(
                f'{item.household} {item.shortfall_age_before} to {item.shortfall_age_after}'
                for item in found.households if item.shortfall_direction not in ('same', 'none')),
            f'{totals["contrary_tax_years"]} years whose tax rose, by cause: {totals["contrary_tax_years_by_cause"]}',
            *(f'{item.household}: tax rose in ' + ', '.join(
                f'{year.year} ({year.after - year.before:+.2f}, {year.cause})' for year in item.contrary)
              for item in found.households if item.contrary),
        ])


def tax_split(item: movement.Movement) -> tuple[float, float]:
    """Return the sum of a household's tax changes in the years it fell and in the years it rose."""
    changes = item.tax_changes
    return sum(change for change in changes if change < 0), sum(change for change in changes if change > 0)


def entry(years: int, sale_from: int | None) -> dict[str, Any]:
    """Return a stored household of ``years`` years that sells with a yield from position ``sale_from``."""
    rows, funding = [], []
    for position in range(years):
        selling = sale_from is not None and position >= sale_from
        audit = {'Projection': {'V': (1000.0 if selling else 0.0).hex(), 'AC': (50.0).hex(), 'AF': (20.0).hex(),
                                'AV': (300.0).hex()},
                 'Cash_Flow': {'H': (5000.0).hex(), 'AC': (0.0).hex()}}
        rows.append({'year': 2030 + position, 'age': 60 + position, 'audit': audit})
        funding.append({'year': 2030 + position, 'taxable_draw': (1000.0 if selling else 0.0).hex()})
    return {'ledger': {'years': rows, 'first_failure_age': None}, 'funding': funding}


class SyntheticTests(TestCase):
    """Each check of ``brokerage_movement`` fails when it should."""

    def test_the_field_names_are_the_registry_names(self) -> None:
        """The comparison reads the ledger by the names the audited rows use."""
        self.assertEqual((movement.SALE, movement.TAX), ('ledger.Projection.V', 'ledger.Projection.AV'))

    def test_a_move_before_the_first_sale_is_named(self) -> None:
        """A planted change one year before the first sale is reported with its field."""
        before = entry(4, 2)
        after = copy.deepcopy(before)
        after['ledger']['years'][1]['audit']['Projection']['AC'] = (50.0000001).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual((found.first_sale_year, found.first_moved_year), (2032, 2031))
        self.assertEqual(found.moved_before_first_sale, ((2031, 'ledger.Projection.AC'),))

    def test_a_household_that_never_sells_with_a_yield_has_no_first_sale_year(self) -> None:
        """Any change in such a household is a move before the first sale."""
        before = entry(3, None)
        after = copy.deepcopy(before)
        after['funding'][2]['taxable_draw'] = (1.0).hex()
        found = movement.movement('planted', before, after)
        self.assertIsNone(found.first_sale_year)
        self.assertEqual(found.moved_before_first_sale, ((2032, 'funding.taxable_draw'),))

    def test_a_tax_rise_and_an_earlier_shortfall_are_contrary(self) -> None:
        """Tax up in a year with the same opening state is not identified; a shortfall that appears is earlier."""
        before = entry(3, 0)
        after = copy.deepcopy(before)
        after['ledger']['years'][2]['audit']['Projection']['AV'] = (301.0).hex()
        after['ledger']['first_failure_age'] = 61
        found = movement.movement('planted', before, after)
        self.assertEqual([(year.year, year.kind) for year in found.contrary], [(2032, 'tax'), (2031, 'shortfall age')])
        self.assertTrue(found.contrary[0].cause.startswith('not identified'))
        self.assertEqual((found.tax_direction, found.shortfall_direction), ('higher', 'new'))

    def test_another_opening_state_alone_does_not_explain_a_tax_rise(self) -> None:
        """A rise in a year that opens larger but taxes no larger amount is not identified; a larger draw is named."""
        before = entry(3, 0)
        after = copy.deepcopy(before)
        after['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (6000.0).hex()
        after['ledger']['years'][2]['audit']['Projection']['AV'] = (301.0).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual([year.cause for year in found.contrary],
                         ['not identified: another opening state, no taxed amount larger and no premium credit lower'])
        after['ledger']['years'][2]['audit']['Projection']['W'] = (10.0).hex()
        after['ledger']['years'][2]['audit']['Projection']['AC'] = (51.0).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual([year.cause for year in found.contrary],
                         ['larger traditional draw and more brokerage interest and dividends (another opening state)'])

    def test_the_last_year_of_an_account_tells_larger_from_longer(self) -> None:
        """An account that opens with a balance one year more is kept longer; the same last year is not."""
        before = entry(3, 0)
        before['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (0.0).hex()
        after = copy.deepcopy(before)
        self.assertEqual(movement.movement('planted', before, after).last_brokerage_year, (2031, 2031))
        after['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (1.0).hex()
        self.assertEqual(movement.movement('planted', before, after).last_brokerage_year, (2031, 2032))

    def test_added_and_removed_fields_are_named_and_not_counted_as_moves(self) -> None:
        """A field only one engine holds is listed by name; the year is unchanged if nothing else differs."""
        before = entry(2, None)
        after = copy.deepcopy(before)
        for row in after['funding']:
            row['interest'] = (0.0).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual((found.fields_added, found.years_unchanged), (('funding.interest',), 2))
        self.assertEqual(Counter(movement.compare({'a': before}, {'a': after}).totals()['fields_added']),
                         Counter(['funding.interest']))
