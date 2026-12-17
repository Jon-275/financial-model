"""Hold movement S3a: each recorded year's stage S2 request against the cent oracle's, and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean and a folder that is not empty.
2. The record is pinned here by hash.
3. Recomputed on the engine in this checkout, the movement equals the record, every request
   by hex; a planted one-unit change in the last place of one request is caught.
4. Only years the engine prices with the released grid search (``LegacyGrid``) move; every
   moved year is named in the record with both requests, the move and its flips.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from subprocess import CalledProcessError
from typing import Any
from unittest import TestCase

import precision_record
import s3a_record as record
import schedule_cases
from risk_engine.state_quote import LegacyGrid

RECORD_SHA256 = 'pending'
SEEN: dict[str, Any] = {}


def tearDownModule() -> None:
    """Print the movement's counts, so a figure in a description comes from a run."""
    if SEEN:
        print(f'\n{record.STAGE} movement: {SEEN["counts"]}; by state quote: {SEEN["by_state_quote"]}')


def differences(expected: Mapping[str, Any], found: Mapping[str, Any]) -> list[str]:
    """Name each part of two movement records that differs: a header field, or a moved year."""
    named = [f'{key}: {expected.get(key)!r} != {found.get(key)!r}' for key in sorted(set(expected) | set(found))
             if key != 'moves' and expected.get(key) != found.get(key)]
    keyed = [{(move['household'], move['year']): move for move in side.get('moves', ())} for side in (expected, found)]
    for key in sorted(set(keyed[0]) | set(keyed[1])):
        if keyed[0].get(key) != keyed[1].get(key):
            named.append(f'{key[0]} {key[1]}: {keyed[0].get(key)} != {keyed[1].get(key)}')
    return named


class RecorderTests(TestCase):
    """Only a clean checkout of the named ``tools`` tree may write the record, and only once."""

    def test_each_wrong_state_is_refused_and_the_right_one_is_not(self) -> None:
        """Another tree, a changed file, an untracked file and a present record each stop the recorder."""
        tree, other = record.ENGINE_TREE, '0' * 40
        self.assertIsNone(record.refusal(tree, tree, '', []))
        for state, said in (((other, tree, '', []), 'tools folder of this checkout'),
                            ((tree, other, '', []), 'tools folder of commit'),
                            ((tree, tree, ' M tools/risk_engine/funding.py', []), 'not clean'),
                            ((tree, tree, '?? scratch.txt', []), 'not clean'),
                            ((tree, tree, '', ['MOVES.json']), 'never written over')):
            with self.subTest(state=state):
                self.assertIn(said, record.refusal(*state) or '')

    def test_writing_in_this_checkout_is_refused_and_changes_nothing(self) -> None:
        """``write`` asks ``refusal`` first: the folder holds the record, so it stops before any file is opened."""
        before = precision_record.digest(record.RECORD)
        try:
            with self.assertRaises(SystemExit) as refused:
                record.write()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertRegex(str(refused.exception.code), 'never written over|not clean|tools folder')
        self.assertEqual(precision_record.digest(record.RECORD), before)


class MovementTests(TestCase):
    """The record is pinned, recomputes, and names only former grid-search years."""

    def test_the_record_is_pinned(self) -> None:
        """The file's hash."""
        self.assertEqual(precision_record.digest(record.RECORD), RECORD_SHA256)

    def test_the_engine_gives_the_record(self) -> None:
        """Recompute the movement; a planted one-unit change in the last place of one request is caught."""
        frozen = record.read()
        found = record.measured()
        self.assertEqual(differences(frozen, found), [])
        self.assertEqual(record.packed(found), record.RECORD.read_bytes())
        planted = copy.deepcopy(frozen)
        move = planted['moves'][0]
        move['oracle_request'] = (float.fromhex(move['oracle_request']).__add__(0.0)).hex()
        value = float.fromhex(move['oracle_request'])
        move['oracle_request'] = (value + value * 2 ** -52 if value else 5e-324).hex()
        self.assertEqual(len(differences(frozen, planted)), 1)
        SEEN.update(counts=frozen['counts'], by_state_quote=frozen['by_state_quote'])

    def test_only_former_grid_search_years_move(self) -> None:
        """Every moved year took the released grid search at stage S2, and every moved year is named once."""
        years = {(year.household, year.year): year for year in schedule_cases.all_years()}
        frozen = record.read()
        named = [(move['household'], move['year']) for move in frozen['moves']]
        self.assertEqual(len(named), len(set(named)))
        self.assertEqual(frozen['counts'].get('years moved', 0), len(named))
        for key in named:
            year = years[key]
            self.assertIsInstance(year.tax.funding_requirements(year.income, marketplace=year.facts.marketplace),
                                  LegacyGrid, key)
