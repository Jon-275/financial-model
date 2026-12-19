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

Runs: ``RISK_SEEDED_CASES`` seeds (1,000 by default; the nightly run sets 10,000) from seed
``RISK_SEEDED_FIRST`` (0 by default; another start is a distinct batch), after the
kept seeds of ``reference/walk_seeds.json``. Seeds take their strata from the pinned table
(``seeded_cases.STRATA``, nightly design N8), whose 38 empty strata are pinned by name and
recomputed from the pool. Every stratum must get at least 2 built cases (25 at 10,000); a seed
without a case is counted by reason, and a try that needs review is a problem. The outcomes
(funded, unfunded, between dollars, review) are counted per stratum. Each named class may only
shrink: its seeds must lie in ``PINNED``. A failing case is printed with its recipe, to be
appended to the seed file. All data is fictional.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from pathlib import Path
from unittest import TestCase, mock

import jump_inventory
import or1_undone
import seeded_cases as seeded
from risk_engine import funding_direct

SEEDS = Path(__file__).resolve().parent / 'reference' / 'walk_seeds.json'
COUNT = int(os.environ.get('RISK_SEEDED_CASES', '1000'))
# The first seed of the seeded run: 0 by default; another start gives a distinct batch of the same generator.
FIRST = int(os.environ.get('RISK_SEEDED_FIRST', '0'))
MINIMUM = 25 if COUNT >= 10_000 else 2
PLANT_SEEDS = 250
# Seeds past PLANT_SEEDS that the planted-defect test runs as well (see test_each_plant_is_caught).
PLANT_EXTRA = (320,)
REPORT: list[str] = []
# The seeds of each named class in the first 10,000 seeds of generator v4. A class may only shrink: a
# seed outside its set (or past 10,000) is red, so a walk regression cannot hide in a named class.
# Fixed by fix/cp2-walk-w1-w2, so emptied: W1 (1 seed: 3927), W2 (28 seeds: 64, 320, 501, 1671, 2031, 2210,
# 2661, 2840, 3110, 3470, 3561, 3921, 4731, 5180, 5450, 5451, 5540, 5810, 5914, 7341, 8420, 8515, 8705,
# 8961, 9320, 9681, 9860, 9950), E1 (3 seeds: 6711, 7790, 7791) and E2 (1 seed: 8425; fixed with W2,
# since the enumerator now lists cents only where the margin jumps). W3 (1 seed: 6916) is fixed by I13 (a knot
# within a rounding error of a whole cent is on that cent).
PINNED = {
    'W1': frozenset(),
    'W2': frozenset(),
    'W3': frozenset(),
    'E1': frozenset(),
    'E2': frozenset(),
}
# Classes fixed since their kept seed was written: the kept seed must now show no class at all.
FIXED = frozenset({'W1', 'W2', 'W3', 'E1', 'E2', 'E3'})


# The side-before reads (E3) when the module starts, so its own are printed.
SIDE_START: Counter[str] = Counter()


def setUpModule() -> None:
    """Note the side-before reads made before this module runs."""
    SIDE_START.update(jump_inventory.SIDE_BEFORE)


def tearDownModule() -> None:
    """Print what the seeded run found, and every measure the enumerator read on the piece before a knot."""
    REPORT.append('module: ' + jump_inventory.side_before_line(SIDE_START))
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


def red(seed: int, checked: seeded.Checked) -> list[str]:
    """Return what makes a seeded case red: its problems, and each named class it falls in that is not pinned to it."""
    return checked.problems + [f'{name[:2]} on seed {seed}, which is not pinned to it' for name in sorted(classes(checked))
                               if seed not in PINNED[name[:2]]]


def checked_case(seed: int, case: seeded.Case) -> tuple[seeded.Checked | None, list[str]]:
    """Check one seeded case; a check that raises is a problem named with the seed and its recipe, and the run goes on."""
    try:
        return seeded.check(case, probe=True), []
    except Exception as raised:  # noqa: BLE001 - any exception of one case is reported, not allowed to end the run
        return None, [f'seed {seed}: the check raised {type(raised).__name__}: {raised}; '
                      f'recipe {json.dumps(case.recipe.as_json())}']


def coverage(cells: Counter[tuple[str, str, bool]], minimum: int) -> list[str]:
    """Return every stratum of the table with fewer than ``minimum`` built cases, and any case outside the table."""
    thin = [f'{cell} has {cells[cell]} cases' for cell in seeded.STRATA if cells[cell] < minimum]
    return thin + [f'{cell} is not in the stratum table' for cell in sorted(set(cells) - set(seeded.STRATA))]


def unbuilt_problems(attempt: seeded.Attempt) -> list[str]:
    """Return why an unbuilt seed is a problem: a try that needs review, or a stratum with no base year."""
    found = [f'seed {attempt.spec.seed}: a try needs review: {review}' for review in attempt.reviews]
    if attempt.reason == 'no candidate base year':
        found.append(f'seed {attempt.spec.seed}: the stratum {attempt.spec} has no base year')
    return found


class KeptSeedTests(TestCase):
    """The kept failing seeds run first; each shows no problem outside its named class."""

    def test_the_kept_seeds_first(self) -> None:
        """Each kept seed rebuilds from its recipe and has no unnamed problem; its class is printed.

        A seed built on an Oregon household (v2-54) rebuilds on the Oregon amounts it was found on, v1.7.0's
        (``or1_undone``): on the Department of Revenue basis of unit OR-1 its declared jump moved and the
        seed no longer reaches the cap tier that showed W2 (now fixed), so it is held where it was found.
        """
        entries = kept()
        self.assertGreaterEqual(len(entries), 3)
        for entry in entries:
            oregon = 'or-' in str(entry['recipe']['base'])
            with self.subTest(seed=entry['name']), (or1_undone.undone() if oregon else nullcontext()):
                checked = seeded.check(seeded.build(seeded.Recipe.from_json(entry['recipe'])), probe=True)
                self.assertEqual(checked.problems, [])
                kind = str(entry['class']).split(' ')[0].rstrip(':')
                if kind == 'allowance':
                    self.assertTrue(checked.allowance, 'the seed no longer pays inside the allowance only')
                elif kind in FIXED:
                    self.assertEqual(classes(checked), set(), f'{kind} is fixed; its kept seed must be clean')
                else:
                    self.assertIn(kind, {name[:2] for name in classes(checked)}, 'the seed no longer shows its class')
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

    W1, W2 and W3 are defects of the walk (``tools/risk_engine/funding_direct.py`` and its local
    quote). E1 and E2 are defects of the H3-1 test-side enumerator. W2 is a class only in its own
    shape (``seeded_cases.check``). W1, W2, W3, E1 and E2 are fixed (fix/cp2-walk-w1-w2).
    """

    def test_w1_a_fundable_year_is_not_sent_to_review(self) -> None:
        """W1: the root on a Roth layer end (tx-joint 2081, seed v1-463) rounds just below paying; was review.

        The walk now funds $9,135,230 (I12), as the enumerator does; v3-61 (mo-joint 2086, the root
        on the whole dollar $8,008,722) funds $8,008,723.
        """
        for name, funded in (('v1-463', 9_135_230.0), ('v3-61', 8_008_723.0)):
            with self.subTest(seed=name):
                checked = seeded.check(kept_case(name))
                self.assertEqual((classes(checked), checked.problems, checked.outcome, checked.draw),
                                 (set(), [], 'funded', funded))

    def test_w2_no_edge_cent_where_the_margin_does_not_jump(self) -> None:
        """W2: the walk posted $77,624.83 at an Oregon cap tier the margin does not take; now $77,625 (I11).

        On v1.7.0's Oregon amounts, where the seed was found: OR-1 moved the cap tier, so on the engine's own
        amounts the seed no longer reaches the tier the fix is held at.
        """
        with or1_undone.undone():
            checked = seeded.check(kept_case('v2-54'))
        self.assertEqual((classes(checked), checked.problems, checked.draw), (set(), [], 77_625.0))

    def test_w3_the_edge_cents_of_a_jump_on_a_whole_cent(self) -> None:
        """W3: a Marketplace band step on $27,442.00, reported at $27,442.000000000007; was $27,683, now $27,441.99 (I13).

        The walk read the knot as lying between $27,442.00 and $27,442.01, listed those two and
        passed the paying edge cent $27,441.99. A knot within a rounding error of a whole cent is
        now on that cent, and pricing the cent shows the right side owns it.
        """
        checked = seeded.check(kept_case('v4-6916'))
        self.assertEqual((classes(checked), checked.problems, checked.outcome, checked.draw),
                         (set(), [], 'funded', 27_441.99))

    def test_e1_the_enumerator_sees_every_stepping_crossing(self) -> None:
        """E1: the enumerator missed the second crossing of Missouri's spouse chart floor at $356,331.58/.59.

        The spouse's taxable income falls back at each owner-share step, so it crosses the floor
        $9,737 more than once in one fence; the enumerator now fences again at every crossing.
        """
        checked = seeded.check(kept_case('v1-821'))
        self.assertEqual((classes(checked), checked.problems, checked.draw), (set(), [], 356_331.59))

    def test_e2_the_enumerator_posts_no_edge_where_the_margin_does_not_jump(self) -> None:
        """E2: the enumerator posted $234.61 at a Missouri owner-share edge the margin does not take; now $234.62."""
        checked = seeded.check(kept_case('v4-8425'))
        self.assertEqual((classes(checked), checked.problems, checked.draw), (set(), [], 234.62))

    def test_e3_the_enumerator_reads_a_measure_it_halves_to_just_before_a_knot(self) -> None:
        """E3: the enumerator stopped in review at $2,599,999.999998999, under T0 before the brokerage exhaustion point.

        Found in the second 10,000-seed batch (seeds 10,000 to 19,999; also seeds 14,271 and 16,705). The
        Missouri owner share's denominator rises from zero at the full sale, so the piece after
        that draw cannot be described; the measure at the draw is read on the piece before, and
        the enumerator agrees with the walk's $3,200,001.
        """
        before = Counter(jump_inventory.SIDE_BEFORE)
        checked = seeded.check(kept_case('v4-10405'))
        self.assertEqual((classes(checked), checked.problems, checked.outcome, checked.draw),
                         (set(), [], 'funded', 3_200_001.0))
        self.assertGreater(jump_inventory.SIDE_BEFORE['MissouriOwnerShare'], before['MissouriOwnerShare'])

    def test_w2_does_not_absorb_another_defect(self) -> None:
        """Planted on v2-54: the walk lists the flat edge cents and posts Unfunded at $77,624.82. Not W2: all problems.

        Since W2 is fixed the walk lists no cents there, so the plant lists them itself (W2 as it
        was) and adds a second defect: a wrong Unfunded verdict on the failing cent.
        """
        case = kept_case('v2-54')

        def unfunded_edge(*arguments: object, **options: object) -> object:
            """Solve, list the two flat edge cents, then post the failing one as the best failed request."""
            from dataclasses import replace
            result, passes = seeded.solve_funding_counted(*arguments, **options)  # type: ignore[arg-type]
            points = tuple(sorted({*passes[-1].points, 77_624.82, 77_624.83}))
            return (replace(result, requested_draw=77_624.82, status='Unfunded'),
                    passes[:-1] + (replace(passes[-1], draw=77_624.82, funded=False, points=points),))
        checked = seeded.check(case, solve=unfunded_edge)
        self.assertNotIn(seeded.W2, classes(checked))
        shape = [text for text in checked.problems if text.startswith("not W2's shape")]
        self.assertEqual([text.split(': ', 1)[1][:2] for text in shape], ['C9', 'C1', 'C7'])


class StratumTests(TestCase):
    """The stratum table and the seed derivation (nightly design N8, its test 10)."""

    def test_the_seed_set_is_reproducible_and_fills_each_stratum(self) -> None:
        """Two derivations give the same seeds with the engine stubbed to raise; each stratum gets ``MINIMUM``."""
        def engine(*arguments: object, **options: object) -> object:
            """Stand in for the engine and the pool: the derivation must not call them."""
            raise AssertionError('the derivation called the engine')
        with mock.patch.object(seeded, 'quote_cash', engine), mock.patch.object(seeded, 'local_quote', engine), \
                mock.patch.object(seeded, 'pool', engine), mock.patch.object(seeded, 'solve_funding_counted', engine):
            first = [seeded.derive(seed) for seed in range(COUNT)]
            second = [seeded.derive(seed) for seed in range(COUNT)]
        self.assertEqual(first, second)
        per = Counter((spec.state, spec.target, spec.yielding) for spec in first)
        self.assertEqual(sum(per.values()), COUNT)
        self.assertEqual(coverage(per, MINIMUM), [])
        REPORT.append(f'derivation: master seed {seeded.MASTER_SEED}, generator v{seeded.GENERATOR_VERSION}, '
                      f'{len(seeded.STRATA)} strata, {COUNT:,} seeds, {min(per.values())} to {max(per.values())} '
                      f'per stratum, {sum(spec.small for spec in first)} small; {len(seeded.EMPTY)} empty strata: '
                      + '; '.join(f'{state}/{target}/{"yield" if yielding else "no yield"}'
                                  for state, target, yielding in sorted(seeded.EMPTY)))

    def test_the_stratum_table_is_the_pool(self) -> None:
        """The pinned states and empty strata are the pool's; no base year needs review or has a falling piece.

        No falling piece in 1,726 base years means no seeded case reaches a paying window between
        dollars on a falling margin: the 'assume rising' defect is held by the synthetic margins
        of ``test_risk_funding_direct`` only. A base year with one turns this red, to add a target.
        """
        self.assertEqual(seeded.STATES, tuple(sorted(seeded.by_state())))
        self.assertEqual(seeded.empty_strata(), seeded.EMPTY)
        flagged = {name: [f'{base.household} {base.year}' for base in seeded.pool() if name in seeded.kinds(base)]
                   for name in ('review', 'falling')}
        self.assertEqual(flagged, {'review': [], 'falling': []})

    def test_an_emptied_stratum_is_red(self) -> None:
        """Planted: Missouri/knot/no yield builds no case. The coverage check names it."""
        cells = Counter({cell: MINIMUM for cell in seeded.STRATA})
        self.assertEqual(coverage(cells, MINIMUM), [])
        del cells[('Missouri', 'knot', False)]
        self.assertEqual(coverage(cells, MINIMUM), [f"{('Missouri', 'knot', False)} has 0 cases"])

    def test_a_check_that_raises_is_a_named_problem(self) -> None:
        """Planted: the check raises on one case. The seed and its recipe are named, and nothing else stops."""
        case = seeded.generate(7)
        assert case is not None
        with mock.patch.object(seeded, 'check', side_effect=seeded.NeedsReview('planted')):
            found, raised = checked_case(7, case)
        self.assertIsNone(found)
        self.assertEqual([text[:61] for text in raised], ['seed 7: the check raised NeedsReview: planted; recipe {"seed"'])

    def test_a_try_that_needs_review_is_a_problem(self) -> None:
        """Planted: every aim needs review. The seed is unbuilt for that reason, and each try is named."""
        def review(*arguments: object, **options: object) -> list[float]:
            """Stand in for an aim whose pieces need review."""
            raise seeded.NeedsReview('planted')
        with mock.patch.object(seeded, '_targets', review):
            found = seeded.attempt(0)
        self.assertIsNone(found.case)
        self.assertEqual(found.reason, 'needs review')
        self.assertEqual(len(unbuilt_problems(found)), found.tries['needs review'])
        self.assertGreater(found.tries['needs review'], 0)


class PlantedSeedTests(TestCase):
    """Each planted walk defect turns the seeded checks red within the first seeds."""

    def test_each_plant_is_caught(self) -> None:
        """No -1e-9 rule, rounded exhaustion points, one dollar late, dropped jumps, flat jumps given cents, and more.

        A case is red when it has a problem or falls in a named class not pinned to its seed
        (``red``). Not planted here: floor for ceiling, which on a real year never leaves a
        whole-dollar request (the plain quotes it repeats are not under the step budget) and so
        does not end; the latest of equal margins, which no seeded case met in 400 seeds (no tie
        of best failed margins); a margin assumed to rise, since no base year has a falling piece
        (``StratumTests``). ``test_risk_funding_direct`` plants all three on synthetic margins.
        Its 'no Roth layers' patches ``funding_direct.walk``, which the engine's
        ``solve_funding`` does not call by that name; the engine form here patches ``funding.walk``.
        'Every knot a jump in the engine' is no longer a defect since W2 was fixed (a declared jump
        lists cents only where the margin jumps), so its place is taken by 'a flat jump given
        cents', which reverts that fix. A rising root read as a closed window (W1) met 1 case in
        10,000 seeds and none in these, so ``test_risk_funding_direct`` plants it on a synthetic margin.
        The kept seeds of the fixed classes run too, as seed -1 (pinned to no class), after each is
        shown clean unplanted: since W2 no seeded case in these seeds posts a cent beside a real jump,
        and v1-821 ($356,331.59), v4-8425 ($234.62) and v4-6916 ($27,441.99, since W3 was fixed) do,
        so a dropped jump is seen on them: 2 of the cases, both kept seeds.
        'A flat jump given cents' met one seed of these on OR-1's Oregon chart (64, an Oregon year) and none
        after unit OR-2, whose chart floors move the Oregon base years the generator draws from; so
        ``PLANT_EXTRA`` adds seed 320 (mo-joint 2061), which it turns red on both, and no Oregon rule moves.
        """
        from test_risk_funding_direct import planted
        plants = ('no -1e-9 rule', 'an exhaustion point rounded to the dollar', 'one dollar late',
                  'a dropped jump in the engine', 'a flat jump given cents', 'one quadratic root',
                  'no Roth layers in the engine')
        seeds = (*range(PLANT_SEEDS), *PLANT_EXTRA)
        cases = [(seed, case) for seed, case in ((seed, seeded.generate(seed)) for seed in seeds) if case is not None]
        fixed = [(-1, kept_case(str(entry['name']))) for entry in kept()
                 if str(entry['class']).split(' ')[0].rstrip(':') in FIXED]
        self.assertEqual([red(-1, seeded.check(case)) for _, case in fixed], [[]] * len(fixed))
        cases += fixed
        caught = {}
        for name in plants:
            with self.subTest(plant=name), self.plant(name, planted):
                found = sum(1 for seed, case in cases if red(seed, seeded.check(case)))
                caught[name] = found
                self.assertGreater(found, 0, name)
        REPORT.append(f'planted defects, cases red of {len(cases)}: ' + ', '.join(
            f'{name} {count}' for name, count in caught.items()))

    @staticmethod
    def plant(name: str, planted: object) -> object:
        """Return the context that plants one defect; the engine forms rewrite the engine's local quote."""
        from dataclasses import replace
        if name == 'no Roth layers in the engine':
            from risk_engine import funding
            original_walk = funding.walk
            return mock.patch.object(funding, 'walk', lambda facts, convert, access=(), **options:
                                     original_walk(facts, convert, (), **options))
        if name != 'a dropped jump in the engine':
            return planted(name)  # type: ignore[operator]
        original = funding_direct.local_quote
        jump = False

        def rewritten(*arguments: object, **options: object) -> object:
            """Report every knot of the engine's local quote as a kink."""
            found = original(*arguments, **options)  # type: ignore[arg-type]
            return replace(found, changes=tuple(replace(change, jump=jump) for change in found.changes))
        return mock.patch.object(funding_direct, 'local_quote', rewritten)


class SeededCaseTests(TestCase):
    """The seeded run: every case checked, every stratum covered, every unbuilt seed, class and allowance counted."""

    def test_the_seeded_cases(self) -> None:
        """``COUNT`` seeds: nothing red; each stratum has ``MINIMUM`` cases; each unbuilt seed has a named reason."""
        started = time.perf_counter()
        cells: Counter[tuple[str, str, bool]] = Counter()
        outcomes: dict[tuple[str, str, bool], Counter[str]] = defaultdict(Counter)
        known: dict[str, list[int]] = defaultdict(list)
        problems, allowance = [], []
        unbuilt: dict[str, list[int]] = defaultdict(list)
        tries: Counter[str] = Counter()
        swept, worst, raised_checks = 0, 0.0, 0
        side_start = Counter(jump_inventory.SIDE_BEFORE)
        for seed in range(FIRST, FIRST + COUNT):
            attempt = seeded.attempt(seed)
            tries.update(attempt.tries)
            problems += unbuilt_problems(attempt)
            if attempt.case is None:
                unbuilt[attempt.reason].append(seed)
                continue
            checked, raised = checked_case(seed, attempt.case)
            if checked is None:
                problems += raised
                raised_checks += 1
                continue
            state, target, yielding, outcome = checked.stratum
            cells[(state, target, yielding)] += 1
            outcomes[(state, target, yielding)][outcome] += 1
            for name in sorted(classes(checked)):
                known[name[:2]].append(seed)
            if checked.allowance:
                allowance.append(seed)
            if red(seed, checked):
                problems.append(f'seed {seed}: {red(seed, checked)}; recipe {json.dumps(attempt.case.recipe.as_json())}')
            swept += checked.swept_cents
            worst = max(worst, checked.probe_gap)
        total = Counter(outcome for counts in outcomes.values() for outcome in counts.elements())
        REPORT.append(f'{COUNT:,} seeds from {FIRST:,} in {time.perf_counter() - started:.0f} s: {sum(cells.values()):,} cases; '
                      f'outcomes {dict(sorted(total.items()))}')
        REPORT.append(f'unbuilt seeds {sum(map(len, unbuilt.values()))}: ' + '; '.join(
            f'{reason} {len(unbuilt[reason])}' for reason in seeded.UNBUILT) + f'; tries {dict(sorted(tries.items()))}')
        REPORT.append(f'{len(cells)} of {len(seeded.STRATA)} strata covered, {min(cells.values(), default=0)} to '
                      f'{max(cells.values(), default=0)} cases each')
        for outcome in ('between dollars', 'review'):
            reached = sorted(cell for cell in seeded.STRATA if outcomes[cell][outcome])
            REPORT.append(f'{outcome}: {total[outcome]} cases, in {reached or "no stratum"}; zero in the other '
                          f'{len(seeded.STRATA) - len(reached)} strata')
        for outcome in ('funded', 'unfunded'):
            none = sorted(cell for cell in seeded.STRATA if not outcomes[cell][outcome])
            REPORT.append(f'{outcome}: zero cases in {len(none)} strata{": " if none else ""}'
                          + '; '.join(f'{state}/{target}/{"yield" if yielding else "no yield"}'
                                      for state, target, yielding in none))
        REPORT.append(f'cents swept {swept:,}; largest midpoint gap {worst!r}; paid inside the allowance before '
                      f'the strict oracle: {len(allowance)} cases')
        for name in seeded.KNOWN:
            REPORT.append(f'{name[:2]}: {len(known[name[:2]])} cases (pinned {len(PINNED[name[:2]])} in 10,000), '
                          f'seeds {known[name[:2]]}')
        # E3 is no class of ``seeded.KNOWN``: a check that raises is a problem (red), counted here by itself.
        REPORT.append(f'E3: {raised_checks} checks raised (each red, named below); '
                      + jump_inventory.side_before_line(side_start))
        REPORT.append(f'red: {len(problems)}')
        REPORT.extend(problems)
        self.assertEqual(problems, [])
        self.assertEqual(coverage(cells, MINIMUM), [])
        self.assertEqual(sum(cells.values()) + sum(map(len, unbuilt.values())), COUNT)
        self.assertEqual(set(unbuilt) - set(seeded.UNBUILT), set())
