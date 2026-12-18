"""H3-2: seeded, stratified funding years against exhaustive enumeration and the cent oracle.

Plan unit H3-2 (design CP2 part 3, sections 2, 4 and 5). Each case is a recorded,
constructed or state-variant year with its spending, yield and accounts moved so its first
paying request lands next to one target (``seeded_cases``). States of a case: built from its
recipe, solved by the walk (Funded, Unfunded or a review), then checked; a checked case is
clean, in a named class (``seeded_cases.KNOWN``), or a problem.

Invariants held on every case (``seeded_cases.check``):

C1  the walk equals the whole-dollar enumerator (``jump_inventory.legal_answer``) by hex;
C2  (I3) against the cent oracle's first paying point ``c``: nothing legal from ``c`` up to the
    walk's request pays, and an unfunded oracle means an unfunded walk;
C3  the $50 of whole dollars around the request agree with it (I1 below it, I2 around a best failed one);
C4  zero bisection steps and zero cent searches; C5 no review;
C6  every cent from $5 before ``c`` fails, ``c`` pays;
C7  a small case (at most $300 to draw) equals the reference's legal set over every cent, its
    jumps read from the quote;
C8  each piece's midpoint is predicted within the year's check tolerance (the schedule probe);
C9  (I1) the posted request is legal with its jumps judged from the quote.

A point paying only inside the -1e-9 allowance before the strict cent oracle's ``c`` is the
named difference of the two rules: counted and printed, not a problem.

Runs: ``RISK_SEEDED_CASES`` seeds (1,000 by default; the nightly run sets 10,000), after the
kept seeds of ``reference/walk_seeds.json``. Every (state quote, target, yielding) cell that has
a base year must get at least 2 cases (25 at 10,000); the cells with none are named, and the
outcomes (funded, unfunded, between dollars, review) are counted per cell. A failing case is
printed with its recipe, to be appended to the seed file. All data is fictional.
"""

from __future__ import annotations

import itertools
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from unittest import TestCase, expectedFailure, mock

import seeded_cases as seeded
from risk_engine import funding_direct

SEEDS = Path(__file__).resolve().parent / 'reference' / 'walk_seeds.json'
COUNT = int(os.environ.get('RISK_SEEDED_CASES', '1000'))
MINIMUM = 25 if COUNT >= 10_000 else 2
PLANT_SEEDS = 250
REPORT: list[str] = []


def tearDownModule() -> None:
    """Print what the seeded run found."""
    print('\nH3-2 seeded cases:\n  ' + '\n  '.join(REPORT))


def kept() -> list[dict[str, object]]:
    """Return the kept failing seeds of the seed file, oldest first."""
    return list(json.loads(SEEDS.read_text())['seeds'])


def kept_case(name: str) -> seeded.Case:
    """Rebuild one kept seed by its name."""
    entry = next(entry for entry in kept() if entry['name'] == name)
    return seeded.build(seeded.Recipe.from_json(entry['recipe']))


def classes(checked: seeded.Checked) -> set[str]:
    """Return the named classes a checked case fell in."""
    return {name for name, _ in checked.known}


class KeptSeedTests(TestCase):
    """The kept failing seeds run first; each shows no problem outside its named class."""

    def test_the_kept_seeds_first(self) -> None:
        """Each kept seed rebuilds from its recipe and has no unnamed problem; its class is printed."""
        entries = kept()
        self.assertGreaterEqual(len(entries), 3)
        for entry in entries:
            with self.subTest(seed=entry['name']):
                checked = seeded.check(seeded.build(seeded.Recipe.from_json(entry['recipe'])), probe=True)
                self.assertEqual(checked.problems, [])
                REPORT.append(f'kept seed {entry["name"]} ({entry["class"].split(' ')[0].rstrip(':')}): now in '
                              f'{sorted(name[:2] for name in classes(checked)) or "no class"}')

    def test_a_recipe_rebuilds_its_case_by_bits(self) -> None:
        """A recipe written as JSON and read back builds the same year, every changed fact equal by hex."""
        case = seeded.generate(7)
        assert case is not None
        again = seeded.build(seeded.Recipe.from_json(json.loads(json.dumps(case.recipe.as_json()))))
        self.assertEqual(again.recipe, case.recipe)
        self.assertEqual(repr(again.year.cash), repr(case.year.cash))
        self.assertEqual(repr(again.year.income), repr(case.year.income))


class KnownClassTests(TestCase):
    """Each named class, held by the seed that first showed it. Expected failures until the class is fixed.

    W1 and W2 are defects of the walk (``tools/risk_engine/funding_direct.py``, another writer's
    files): reported here, not fixed. E1 is a defect of the H3-1 test-side enumerator.
    """

    @expectedFailure
    def test_w1_a_fundable_year_is_not_sent_to_review(self) -> None:
        """W1: the root on a Roth layer end (tx-joint 2081, seed v1-463) rounds just below paying; the walk reviews."""
        checked = seeded.check(kept_case('v1-463'))
        self.assertNotIn(seeded.W1, classes(checked))

    @expectedFailure
    def test_w2_no_edge_cent_where_the_margin_does_not_jump(self) -> None:
        """W2: the walk posts $77,624.83 at an Oregon cap tier the margin does not take; the legal set gives $77,625."""
        checked = seeded.check(kept_case('v2-54'))
        self.assertNotIn(seeded.W2, classes(checked))

    @expectedFailure
    def test_e1_the_enumerator_sees_every_stepping_crossing(self) -> None:
        """E1: the enumerator misses a Missouri owner-share crossing the quote shows at $356,331.58/.59."""
        checked = seeded.check(kept_case('v1-821'))
        self.assertNotIn(seeded.E1, classes(checked))


class PlantedSeedTests(TestCase):
    """Each planted walk defect turns the seeded checks red within the first seeds."""

    def test_each_plant_is_caught(self) -> None:
        """No -1e-9 rule, rounded exhaustion points, one dollar late, dropped jumps, no Roth layers.

        Not planted here: floor for ceiling, which on a real year never leaves a whole-dollar
        request (the plain quotes it repeats are not under the step budget) and so does not end;
        the latest of equal margins, which no seeded case met in 400 seeds (no tie of best failed
        margins). ``test_risk_funding_direct`` plants both on synthetic margins. Its 'no Roth
        layers' patches ``funding_direct.walk``, which the engine's ``solve_funding`` does not
        call by that name; the engine form here patches ``funding.walk``.
        """
        from test_risk_funding_direct import planted
        plants = ('no -1e-9 rule', 'an exhaustion point rounded to the dollar', 'one dollar late',
                  'a dropped jump in the engine', 'no Roth layers in the engine')
        cases = [case for case in map(seeded.generate, range(PLANT_SEEDS)) if case is not None]
        caught = {}
        for name in plants:
            with self.subTest(plant=name), self.plant(name, planted):
                found = sum(1 for case in cases if seeded.check(case).problems)
                caught[name] = found
                self.assertGreater(found, 0, name)
        REPORT.append(f'planted defects, cases red of {len(cases)}: ' + ', '.join(
            f'{name} {count}' for name, count in caught.items()))

    @staticmethod
    def plant(name: str, planted: object) -> object:
        """Return the context that plants one defect; the dropped jump reports every engine jump as a kink."""
        from dataclasses import replace
        if name == 'no Roth layers in the engine':
            from risk_engine import funding
            original_walk = funding.walk
            return mock.patch.object(funding, 'walk', lambda facts, convert, access=(), **options:
                                     original_walk(facts, convert, (), **options))
        if name != 'a dropped jump in the engine':
            return planted(name)  # type: ignore[operator]
        original = funding_direct.local_quote

        def no_jumps(*arguments: object, **options: object) -> object:
            """Report every knot of the engine's local quote as a kink."""
            found = original(*arguments, **options)  # type: ignore[arg-type]
            return replace(found, changes=tuple(replace(change, jump=False) for change in found.changes))
        return mock.patch.object(funding_direct, 'local_quote', no_jumps)


class SeededCaseTests(TestCase):
    """The seeded run: every case checked, every cell covered or named, every class and allowance counted."""

    def test_the_seeded_cases(self) -> None:
        """``COUNT`` seeds: no problem outside a named class; each cell with a base year has ``MINIMUM`` cases."""
        started = time.perf_counter()
        cells: Counter[tuple[str, str, bool]] = Counter()
        outcomes: dict[tuple[str, str, bool], Counter[str]] = defaultdict(Counter)
        known: dict[str, list[int]] = defaultdict(list)
        problems, allowance, unbuilt = [], [], []
        swept, worst = 0, 0.0
        for seed in range(COUNT):
            case = seeded.generate(seed)
            if case is None:
                unbuilt.append(seed)
                continue
            checked = seeded.check(case, probe=True)
            state, target, yielding, outcome = checked.stratum
            cells[(state, target, yielding)] += 1
            outcomes[(state, target, yielding)][outcome] += 1
            for name in sorted(classes(checked)):
                known[name].append(seed)
            if checked.allowance:
                allowance.append(seed)
            if checked.problems:
                problems.append(f'seed {seed}: {checked.problems}; recipe {json.dumps(case.recipe.as_json())}')
            swept += checked.swept_cents
            worst = max(worst, checked.probe_gap)
        every = set(itertools.product(sorted(seeded.by_state()), seeded.TARGETS, (False, True)))
        empty = sorted(every - set(cells))
        thin = sorted(cell for cell, count in cells.items() if count < MINIMUM)
        total = Counter(outcome for counts in outcomes.values() for outcome in counts.elements())
        REPORT.append(f'{COUNT:,} seeds in {time.perf_counter() - started:.0f} s: {sum(cells.values()):,} cases, '
                      f'{len(unbuilt)} seeds with no base year for their cell; outcomes {dict(sorted(total.items()))}')
        REPORT.append(f'{len(cells)} of {len(every)} cells covered, {len(thin)} under {MINIMUM}; empty: '
                      + '; '.join(f'{state}/{target}/{"yield" if yielding else "no yield"}'
                                  for state, target, yielding in empty))
        REPORT.append(f'cents swept {swept:,}; largest midpoint gap {worst!r}; paid inside the allowance before '
                      f'the strict oracle: {len(allowance)} cases')
        for name in seeded.KNOWN:
            REPORT.append(f'{name[:2]}: {len(known[name])} cases, seeds {known[name]}')
        REPORT.append(f'problems outside a named class: {len(problems)}')
        REPORT.extend(problems)
        self.assertEqual(problems, [])
        self.assertEqual(thin, [], f'cells under {MINIMUM} cases')
        self.assertEqual(set(cells) | set(empty), every)
        self.assertGreater(total['between dollars'] + total['funded'] + total['unfunded'], 0)
