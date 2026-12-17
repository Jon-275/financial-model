"""Hold the rules of ``brokerage_movement`` on planted data.

``precision_moves`` names the cause of each plan tax rise of stage S2 through
``brokerage_movement``: which year is a contrary year, what caused it, whether an account
lasted longer or grew larger, and which fields were added. Each rule is shown here to fail
when it should, on small fictional households:

- a change before the first sale with a yield is named with its field, and a household with
  no such year has no first sale year;
- a tax rise of half a cent or more and an earlier shortfall are contrary; a rise of less is
  float dust, counted apart with no cause, and a plan total that moved by less is the same;
- another opening state alone does not explain a tax rise; a larger taxed amount does;
- the last year of an account tells a larger account from a longer one, and a balance under
  half a cent does not keep an account open;
- a field only one engine holds is named, not counted as a move.
"""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any
from unittest import TestCase

import brokerage_movement as movement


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


class RuleTests(TestCase):
    """Each rule of ``brokerage_movement`` fails when it should."""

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

    def test_a_tax_rise_below_half_a_cent_is_dust_with_no_cause(self) -> None:
        """A rise of less than half a cent is counted apart, and a plan total that moved by less is the same."""
        before = entry(3, 0)
        after = copy.deepcopy(before)
        after['ledger']['years'][1]['audit']['Projection']['AV'] = (300.0 + 1e-9).hex()
        after['ledger']['years'][2]['audit']['Projection']['AV'] = (300.0 + 0.004).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual((found.contrary, found.tax_rises_below_half_a_cent), ((), (2031, 2032)))
        self.assertEqual((found.tax_direction, found.tax_dust), ('same', True))
        totals = movement.compare({'a': before}, {'a': after}).totals()
        self.assertEqual((totals['tax'], totals['tax_same_by_less_than_half_a_cent'], totals['contrary_tax_years'],
                          totals['tax_rises_below_half_a_cent']), ({'same': 1}, ['a'], 0, 2))
        after['ledger']['years'][2]['audit']['Projection']['AV'] = (300.01).hex()
        found = movement.movement('planted', before, after)
        self.assertEqual(([year.year for year in found.contrary], found.tax_rises_below_half_a_cent), ([2032], (2031,)))
        self.assertEqual((found.tax_direction, found.tax_dust), ('higher', False))
        self.assertEqual(movement.movement('planted', before, before).tax_dust, False)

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
        """An account that opens with a balance one year more is kept longer; float dust does not keep it open."""
        before = entry(3, 0)
        before['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (0.0).hex()
        after = copy.deepcopy(before)
        self.assertEqual(movement.movement('planted', before, after).last_brokerage_year, (2031, 2031))
        after['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (1.0).hex()
        self.assertEqual(movement.movement('planted', before, after).last_brokerage_year, (2031, 2032))
        after['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (3.7e-10).hex()
        self.assertEqual(movement.movement('planted', before, after).last_brokerage_year, (2031, 2031))
        after['ledger']['years'][2]['audit']['Cash_Flow']['H'] = (0.005).hex()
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
        found = movement.movement('planted', after, before)
        self.assertEqual((found.fields_removed, found.years_unchanged), (('funding.interest',), 2))
