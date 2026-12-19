"""Prove the v1.7.0 price route on every recorded household: a zero-difference comparison by hex.

``golden/price_routes_v170.json`` was recorded with the v1.7.0 engine on the cells each
household's v1.7.0 workbook saved: ``price_routes.py`` says what it holds and how it is
recorded. The record does not change. The engine no longer has ``price_path``: since stage
S1c of the precision change it prices each path from facts computed at the path's own
prices. The comparison by hex runs with the v1.7.0 arithmetic and route put back
(``v170_precision.reapplied``, which uses the test-side copy ``v170_price_path``). Without
it the last digits differ, and what is held here is whole: each path's first shortfall age
and its count of audited amounts. The last digits are counted, path by path, in the
``price_paths`` section of each stage of ``golden/precision_moves``: S1a and S1b in their market
files, S1c in its stage file (``test_risk_precision_moves``), and the engine's
own figures for these paths are frozen in ``golden/python_s1c``. Invariants:

1. The record is the reviewed one: its hash is pinned, and it names the v1.7.0 engine tree.
2. It holds the 52 recorded households on six price paths each: 312 paths.
3. On each path the engine with the v1.7.0 arithmetic put back gives the recorded first
   shortfall age, real ending balance and every audited yearly amount, by hex, on the same
   path by hex.
4. On each path the engine as it is gives the recorded first shortfall age and count of
   audited amounts.

Host arithmetic: the price indexes use the host's power function and the drawn path its
exponential, so invariant 3 is by hex on the recording machine only. On any other machine
the first shortfall age must still match and the ending balance must be within half a cent;
the amounts and paths not compared by hex there are counted and named.

Deleted, and why: the record used to hold the Example plan's 33 stress codes on two routes.
``test_risk_market`` now pins all 33 by hex at their v1.7.0 values and runs the v1.7.0
route on saved cells beside them, which makes that part redundant.
"""

from __future__ import annotations

import json
from collections import Counter
from functools import cache
from hashlib import sha256
from typing import Any
from unittest import TestCase

import price_routes
import python_baseline as baseline
import v170_precision
import precision_moves

# Pinned so that any change to the record shows in review.
RECORD_SHA256 = '2a48f44f28cba9d9a708cd76375271171ee661410c5563e6aa34247bf0e02757'
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say what was compared, and count what was not compared by hex on this machine."""
    print(f'\nprice routes: {SEEN["paths"]} household paths; by hex: {SEEN["hex_paths"]} paths, {SEEN["hex_amounts"]} '
          f'audited amounts and {SEEN["hex_endings"]} endings equal to the v1.7.0 route, {SEEN["differences"]} differ; '
          f'to the cent only (another machine than the recorder): {SEEN["cent_endings"]} endings, with '
          f'{SEEN["amounts_not_compared"]} audited amounts and {SEEN["paths_not_compared"]} path digests not compared')


@cache
def record() -> dict[str, Any]:
    """Read the record once."""
    loaded: dict[str, Any] = json.loads(price_routes.RECORD.read_text())
    return loaded


def measured(name: str) -> dict[str, price_routes.Entry]:
    """Run a household's six price paths through ``market.path_model``, the route every market path takes."""
    return {label: price_routes.entry(path, returns, inflation)
            for label, path, returns, inflation in precision_moves.household_paths(name)}


class RecordTests(TestCase):
    """What the record is."""

    def test_the_record_is_pinned_and_names_the_v170_engine(self) -> None:
        """Its hash is the reviewed one and it was written by the engine tree of the frozen record."""
        self.assertEqual(sha256(price_routes.RECORD.read_bytes()).hexdigest(), RECORD_SHA256)
        manifest = json.loads((baseline.GOLDEN / baseline.MANIFEST_FILE).read_text())
        self.assertEqual((record()['schema'], record()['baseline'], record()['tools_tree'], record()['engine_commit']),
                         (price_routes.SCHEMA, 'v1.7.0', baseline.ENGINE_TREE, manifest['engine_commit']))
        self.assertEqual(price_routes.RECORD.read_text(), price_routes.text(record()))

    def test_the_record_holds_every_household_on_six_paths(self) -> None:
        """52 households and 312 paths, each with an outcome and a count of audited amounts."""
        households = record()['households']
        self.assertEqual(list(households), [household.name for household in baseline.households()])
        for name, paths in households.items():
            self.assertEqual(tuple(paths), price_routes.LABELS, name)
            for entry in paths.values():
                self.assertGreater(entry['amounts'], 0)
        self.assertEqual(sum(len(paths) for paths in households.values()), 312)
        # A reserve, another rate and a drawn path each change the result somewhere: the paths are not copies.
        example = households[baseline.EXAMPLE]
        self.assertEqual(len({entry['amounts_sha256'] for entry in example.values()}), 6)

    def test_only_the_v170_engine_may_write_the_record(self) -> None:
        """The command shares the frozen record's rule: any other tools tree is refused."""
        self.assertIn('v1.7.0 engine', baseline.refusal('0' * 40, '') or '')


class NoMovementTests(TestCase):
    """The engine reproduces the v1.7.0 route on every recorded household path."""

    def test_no_path_changes_its_first_shortfall_age_but_where_a_stage_names_it(self) -> None:
        """312 paths on the engine as it is: the recorded first shortfall age, or the one a later stage names, and the count of audited amounts.

        The precision stages move no first shortfall age. Stage S2 (H2) moves six and stage S4a
        (the cent oracle) two, each set in its file and named in its section; S3, S4b and S4c
        move none. Every other path keeps its recorded age.
        """
        paths, named = 0, 0
        stages = precision_moves.STAGES[precision_moves.STAGES.index('S2'):]
        values: dict[str, dict[str, object]] = {}
        for stage in stages:
            for name, set_values in precision_moves.stage_values(stage).get('price_paths', {}).items():
                values.setdefault(name, {}).update(set_values)
        for name, expected in record()['households'].items():
            with self.subTest(household=name):
                found = measured(name)
                for label, entry in expected.items():
                    paths += 1
                    age = values.get(name, {}).get(f'{label}.first_shortfall_age', entry['first_shortfall_age'])
                    named += age != entry['first_shortfall_age']
                    # The path's own returns start from the plan's account returns, a fact, so its digest moves too.
                    self.assertEqual((found[label]['first_shortfall_age'], found[label]['amounts']),
                                     (age, entry['amounts']), label)
        self.assertEqual((paths, named), (312, 8))

    @v170_precision.reapplied()
    def test_every_household_path_is_the_v170_routes_by_hex(self) -> None:
        """312 paths: the recorded first shortfall age, ending balance, audited amounts and path, with no difference."""
        exact = baseline.machine() == record()['machine']
        for name, expected in record()['households'].items():
            with self.subTest(household=name):
                found = measured(name)
                for label, entry in expected.items():
                    SEEN['paths'] += 1
                    self.assertEqual(found[label]['first_shortfall_age'], entry['first_shortfall_age'], label)
                    self.assertEqual(found[label]['amounts'], entry['amounts'], label)
                    if exact:
                        same = found[label] == entry
                        SEEN['differences'] += not same
                        SEEN['hex_paths'] += same
                        SEEN['hex_amounts'] += entry['amounts'] if same else 0
                        SEEN['hex_endings'] += found[label]['end'] == entry['end']
                        self.assertEqual(found[label], entry, label)
                    else:
                        self.assertLessEqual(abs(float.fromhex(found[label]['end']) - float.fromhex(entry['end'])),
                                             price_routes.CENT, label)
                        SEEN['cent_endings'] += 1
                        SEEN['amounts_not_compared'] += entry['amounts']
                        SEEN['paths_not_compared'] += 1
        self.assertEqual(SEEN['paths'], 312)
        self.assertEqual(SEEN['hex_paths'] + SEEN['cent_endings'], 312)
