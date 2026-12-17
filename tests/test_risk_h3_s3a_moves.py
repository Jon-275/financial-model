"""Hold movement S3a: each recorded year's stage S2 request against the cent oracle's, and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean and a folder that is not empty.
2. The record is pinned here by hash.
3. Recomputed on the engine in this checkout, the movement equals the record, every request
   by hex; a planted one-unit change in the last place of one request is caught.
4. Re-made on the merged H2 engine and again on the stage S3 engine (one state form, merged
   with integration/1.8.0), the record equals the first record in every moved year, count and
   digest; only the named commit and tree differ.
5. Every moved year is named once in the record with both requests, the move and its flips.
   No recorded year is on the engine's certified cent search (the count, 0, is printed), so
   a rule that only grid-search years move would hold vacuously here; that years already on
   the certified search do not move is shown on the constructed certified years
   (``test_risk_h3_cent_oracle``, K2).
6. The per-year comparison records a conversion that moves while the request and status stay
   (a planted conversion-only move is recorded and counted); dropping the conversion from the
   comparison is caught.

The record is the forerunner of movement S4a; its lifecycle (re-made in PR C against S3,
replaced by S4a in PR D) is in ``s3a_record``.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Mapping
from hashlib import sha256
from subprocess import CalledProcessError
from typing import Any
from unittest import TestCase

import precision_record
import s3a_record as record
import schedule_cases

# The commit that wrote the first S3a record, its named engine and tree, and its pinned hash.
FIRST_RECORD = '4be718b0'
FIRST_ENGINE_COMMIT = '2d4086fc'
FIRST_ENGINE_TREE = 'f520ee6f09a46ad170511ba5768bdcd53a377111'
FIRST_RECORD_SHA256 = '0de31d6517f4d70e023a4f2206cd4f10edb84ef5a97deb56ee73d95f1bb17722'
# Pinned at 84c54af4... when re-made on the merged H2 engine (44f5857d); re-made on S3 (0440851d), the header alone moved.
RECORD_SHA256 = 'd8e6abb63ff38bb4f0b16541e947dfe7b455ed2bb6dd6bee78eac18e13ce8a69'
SEEN: dict[str, Any] = {}


def tearDownModule() -> None:
    """Print the movement's counts, so a figure in a description comes from a run."""
    if SEEN:
        print(f'\n{record.STAGE} movement: {SEEN.get("counts")}; by state quote: {SEEN.get("by_state_quote")}; '
              f'{SEEN.get("searches")}')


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
        value = float.fromhex(move['oracle_request'])
        move['oracle_request'] = (value + value * 2 ** -52 if value else 5e-324).hex()
        self.assertEqual(len(differences(frozen, planted)), 1)
        SEEN.update(counts=frozen['counts'], by_state_quote=frozen['by_state_quote'])

    def test_the_remade_record_is_the_first_one_on_the_merged_engine(self) -> None:
        """The first record (written at ``FIRST_RECORD`` on engine 2d4086fc) plus the engine's movement since equals this one.

        Neither the final H2 changes (they rename and refuse, they do not reprice a base plan) nor
        stage S3 (its moves are a few units in the last place in Oregon plans, none in a recorded
        year's request, status or conversion) moved a recorded year, so the movement is empty:
        put the first record's named commit and tree back, and the bytes hash to the first
        record's pin. The check reads no git history, so it runs in a shallow clone too.
        """
        first = dict(record.read(), engine_commit=FIRST_ENGINE_COMMIT, engine_tools_tree=FIRST_ENGINE_TREE)
        self.assertEqual(sha256(record.packed(first)).hexdigest(), FIRST_RECORD_SHA256)
        self.assertEqual(differences(first, record.read()),
                         [f"engine_commit: {FIRST_ENGINE_COMMIT!r} != {record.ENGINE_COMMIT!r}",
                          f"engine_tools_tree: {FIRST_ENGINE_TREE!r} != {record.ENGINE_TREE!r}"])

    def test_every_moved_year_is_named_once_and_no_recorded_year_is_certified(self) -> None:
        """Every moved year is named once; the count of recorded years on the certified cent search is 0.

        The engine's search is read by the class name of the year's funding requirements, so
        this module does not import ``LegacyGrid`` (deleted at the switch).
        """
        frozen = record.read()
        named = [(move['household'], move['year']) for move in frozen['moves']]
        self.assertEqual(len(named), len(set(named)))
        self.assertEqual(frozen['counts'].get('years moved', 0), len(named))
        searches = Counter(type(year.tax.funding_requirements(year.income, marketplace=year.facts.marketplace)).__name__
                           for year in schedule_cases.all_years())
        certified = sum(count for name, count in searches.items() if name != 'LegacyGrid')
        self.assertEqual((certified, sum(searches.values())), (0, 2169))
        SEEN['searches'] = f'recorded years on the certified cent search: {certified} of {sum(searches.values())}'


class YearMoveTests(TestCase):
    """The per-year comparison: a request, a status or a conversion that moves is recorded."""

    S2 = record.Side(1234.56, 'Funded', 500.0)

    def test_a_conversion_only_move_is_recorded(self) -> None:
        """Same request and status, a conversion one cent lower: recorded, with the conversion move and no other flip."""
        self.assertIsNone(record.year_move('fictional', 2030, 'no tax', self.S2, self.S2))
        moved = record.year_move('fictional', 2030, 'no tax', self.S2, record.Side(1234.56, 'Funded', 499.99))
        self.assertIsNotNone(moved)
        assert moved is not None
        self.assertEqual({name: moved[name] for name in ('move', 'cent_flip', 'dollar_flip', 'status_flip',
                                                         'conversion_flip', 'conversion_moved')},
                         {'move': (0.0).hex(), 'cent_flip': False, 'dollar_flip': False, 'status_flip': False,
                          'conversion_flip': False, 'conversion_moved': True})
        self.assertEqual(float.fromhex(moved['conversion_move']), 499.99 - 500.0)

    def test_a_request_or_status_move_is_recorded(self) -> None:
        """A one-unit change in the last place of the request, and a status flip, are each recorded."""
        later = record.Side(self.S2.request + self.S2.request * 2 ** -52, 'Funded', 500.0)
        self.assertTrue(record.year_move('fictional', 2030, 'no tax', self.S2, later))
        self.assertTrue(record.year_move('fictional', 2030, 'no tax', self.S2, record.Side(1234.56, 'Unfunded', 500.0)))
