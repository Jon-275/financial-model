"""Hold facts priced at a path's own prices to the v1.7.0 price route, to the cent.

The record ``golden/price_routes_v170.json`` was measured while both routes existed:
``price_routes.py`` says what it holds. Invariants:

1. On each of the 43 recorded households and six price paths, the two routes gave the same
   first shortfall age and every audited yearly amount within half a cent.
2. On each of the Example plan's 33 stress codes, they gave the same first shortfall age,
   the same number of years with a spending cut, and a real ending balance within half a cent.
3. Facts still give their recorded values: by hex on the machine that recorded them, to the
   cent on any other.

Not compared, and named: the v1.7.0 route could not run codes 2203, 2204 and 2205 without a
second recalculated workbook, so their v1.7.0 side is the seed's release run (first shortfall
age and ending balance; no cut count). The v1.7.0 route is deleted, so its side of the record
is no longer measured; invariant 3 keeps the facts side from moving away from it.
"""

from __future__ import annotations

import json
from collections import Counter
from functools import cache
from typing import Any
from unittest import TestCase

import price_routes
import python_baseline as baseline

SEEN: Counter[str] = Counter()
LARGEST = [0.0]


def tearDownModule() -> None:
    """Say what was compared."""
    print(f'\nprice routes: {SEEN["paths"]} household paths and {SEEN["amounts"]} audited amounts within half a cent '
          f'of the v1.7.0 route (largest difference {LARGEST[0]:.3g}); {SEEN["equal"]} endings equal by hex; '
          f'{SEEN["stresses"]} of 33 stress codes within half a cent, {SEEN["stress_equal"]} equal by hex, '
          f'{SEEN["release_run"]} of the 33 against the release run; recomputed by hex: {SEEN["hex"]}, '
          f'to the cent only: {SEEN["cent"]}')


@cache
def record() -> dict[str, Any]:
    """Read the record once."""
    loaded: dict[str, Any] = json.loads(price_routes.RECORD.read_text())
    return loaded


def cents_apart(first: str, second: str) -> float:
    """Return the difference between two amounts written as hex."""
    return abs(float.fromhex(first) - float.fromhex(second))


class RecordTests(TestCase):
    """What the record says about the two routes."""

    def test_every_household_path_agrees_to_the_cent(self) -> None:
        """258 paths: the same first shortfall age, and no audited amount half a cent apart."""
        households = record()['households']
        self.assertEqual(list(households), [household.name for household in baseline.households()])
        for name, paths in households.items():
            self.assertEqual(list(paths), ['entered', '4%', '5%', 'reserve 18,000', 'reserve 25,000', 'drawn'])
            for label, entry in paths.items():
                with self.subTest(household=name, path=label):
                    self.assertEqual(entry['v170']['first_shortfall_age'], entry['facts']['first_shortfall_age'])
                    self.assertGreater(entry['amounts'], 0)
                    self.assertLessEqual(entry['largest_difference'], price_routes.CENT)
                    self.assertLessEqual(cents_apart(entry['v170']['end'], entry['facts']['end']), price_routes.CENT)
                    SEEN['paths'] += 1
                    SEEN['amounts'] += entry['amounts']
                    SEEN['equal'] += entry['v170']['end'] == entry['facts']['end']
                    LARGEST[0] = max(LARGEST[0], entry['largest_difference'])
        self.assertEqual(SEEN['paths'], 258)

    def test_every_stress_code_agrees_to_the_cent(self) -> None:
        """33 codes: the same first shortfall age and cut years, and endings within half a cent."""
        old, new = record()['example_stresses']['v170'], record()['example_stresses']['facts']
        codes = [*range(2001, 2014), *range(2101, 2114), *range(2201, 2208)]
        self.assertEqual((list(old), list(new)), ([str(code) for code in codes],) * 2)
        for code, entry in new.items():
            with self.subTest(code=code):
                before = old[code]
                self.assertEqual(before['first_shortfall_age'], entry['first_shortfall_age'])
                self.assertLessEqual(cents_apart(before['end'], entry['end']), price_routes.CENT)
                if before['source'] == 'release run':
                    self.assertIn(int(code), price_routes.RELEASE_RUN)
                    SEEN['release_run'] += 1
                else:
                    self.assertEqual(before['cut_years'], entry['cut_years'])
                SEEN['stresses'] += 1
                SEEN['stress_equal'] += before['end'] == entry['end']
        self.assertEqual(SEEN['release_run'], 3)


class RouteTests(TestCase):
    """Facts still give what the record holds."""

    def same(self, measured: dict[str, Any], recorded: dict[str, Any]) -> None:
        """Require the recorded ages and counts, and the recorded amounts by hex here or to the cent elsewhere."""
        exact = baseline.machine() == record()['machine']
        self.assertEqual(measured.keys(), recorded.keys())
        for key, expected in recorded.items():
            if isinstance(expected, dict):
                self.same(measured[key], expected)
            elif key == 'end' and not exact:
                self.assertLessEqual(cents_apart(measured[key], expected), price_routes.CENT)
                SEEN['cent'] += 1
            else:
                self.assertEqual(measured[key], expected, key)
                SEEN['hex'] += key == 'end'

    def test_facts_give_the_recorded_values(self) -> None:
        """Each household path and stress code has its recorded first shortfall age, cut years and ending."""
        measured = price_routes.measured()
        self.same(measured['households'], {name: {label: entry['facts'] for label, entry in paths.items()}
                                           for name, paths in record()['households'].items()})
        self.same(measured['example_stresses'], record()['example_stresses']['facts'])
        self.assertEqual(SEEN['hex'] + SEEN['cent'], 258 + 33)
