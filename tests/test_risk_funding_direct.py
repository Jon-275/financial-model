"""Hold the funding walk (P-5) to its states and invariants, by hand, on small domains and on every recorded year.

States of one pass: ``zero``, ``on_piece``, ``candidate_priced``, ``moved_down`` (at most once),
``exhausted``; a pass ends ``Funded(r)``, ``Unfunded(best_failed)`` or ``WalkNeedsReview``.
A year: the conversion pass, then the pass without one only when that pays nothing, a
conversion was asked and the year is not a comparison; no retry after a review.

Invariants checked here (design CP2 part 3, section 2):

- the legal set: ``M`` exact, whole dollars of the total draw, both cents at a jump, every
  exhaustion point exact (``LegalSetTests``);
- I1 and I2 by hand (the $75,000 tiered check with its intermediate balances, the quadratic
  $50/$150/$100 check, a one-dollar tangency), I11 (a declared jump the margin does not take
  lists no cents), I12 (a root that rounds just below paying on a rising piece is a near
  tie) and I13 (a knot within a rounding error of a whole cent is on that cent, W3), and on
  small constructed domains against the test-side legal set, every request priced
  (``SmallDomainTests``);
- I4: a missed knot, a piece that does not advance, a next legal request that does not
  advance (``NoProgress``) and the step budget each end in review;
  nothing under ``tools`` searches cents or bisects (``ReviewTests``, ``IsolationTests``);
- the walk equals the whole-dollar enumerator (``jump_inventory.legal_answer``) on every
  recorded year at its own opening state, and the end-state households hold I1, I2 and I7
  with their quote counts pinned (``RecordedYearTests``);
- large draws: past 2**53 cents a year is refused with ``DrawAboveCentLimit``;
- the owner's rulings of 2026-12-17: a year needing review writes the years before it and
  withholds the later ones; an Unfunded year short by under a cent sets the shortfall age;
- planted defects, each red: no -1e-9 rule, floor for ceiling, one quadratic root, a
  dropped jump, an exhaustion point rounded to the dollar, no Roth layers, a dropped kink,
  a margin assumed to rise, Roth layer ends built wrong in ``allocation``, the latest of
  equal margins, no move-down check, one dollar late, a fallback on review, a rising root read
  as a closed window (W1), a declared jump given cents where the margin does not jump (W2) and
  a knot read on a cent only when its double is the cent exactly (W3).
  Not planted:
  a skipped stair, because no staircase is built (each California step is its own jump).

All data is fictional.
"""

from __future__ import annotations

import ast
import hashlib
import json
import statistics
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from math import floor, inf, nextafter
from pathlib import Path
from typing import Any
from unittest import SkipTest, TestCase, TestResult, mock

import jump_inventory
import python_baseline
import python_baseline_model
import schedule_cases
import walk_synthetic as synthetic
from reference import legal_requests
from risk_engine import annual, funding, funding_direct, schedule
from risk_engine.annual import YearNeedsReview, YearResult
from risk_engine.funding import solve_funding_counted
from risk_engine.funding_direct import (
    DrawAboveCentLimit, Legal, WalkNeedsReview, cent_of, edge_pair, legal_below, next_legal_request, pays,
    reprice_threshold,
)
from walk_synthetic import Margin, reference, walked, with_capacity

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
SEEDS = Path(__file__).resolve().parent / 'reference' / 'walk_seeds.json'
SEEN: Counter[str] = Counter()
# The end-state households, one per state quote the recorded plans reach, read from the seed file.
END_STATE = tuple(json.loads(SEEDS.read_text())['controls'])
# Every entry the seed file has held; the file may only grow. A kept seed is pinned whole: the SHA-256 of its
# entry (name, class, finding and recipe by hex) as ``seed_digest`` writes it, so a changed recipe is refused.
KEPT = {'controls': ('tx-single', 'ca-joint', 'or-joint', 'mo-joint', 'ks-joint'),
        'seeds': (('v1-463', 'd8dbf62f34ae2643437f7f1f9a4fa4e0236d9612bfb60e24ec3946ac3f1e59b5'),
                  ('v1-821', '2ca5f688db0a920a886160e36644d3cac8560340aac6fb04f86396ca2e9f8e8f'),
                  ('v2-54', '2ed188bb6b6cd3e64977af50342a594ecd947582bd361254a4cbeb07947d63cf'),
                  ('v3-61', 'f0c936a9d5b2ba4ff6ce13cabd824fbdf6ab59f9afe23b4949fc0435b41bb2bf'),
                  ('v3-6104', 'a23ce8bc44a4526a91e971527f89645d309303533d3418459a347745c754b35e'),
                  ('v4-6916', '9cc85463358abb1808db2165dbac6add1ccc5ebdb62301455945aa7363400e7d'),
                  ('v4-8425', '344048eaab6ae7479282555d233ee793a67d5f072f2ec69b2f893378115be493'),
                  ('v4-10405', 'a957a5afe4caf86e01a5ce46aaad88f02e4965a411880d717055bb628659c663'))}
# Quotes (local and plain) per year that draws, by household: median and largest. Pinned; they may only fall.
QUOTES = {'tx-single': (5, 5), 'ca-joint': (5, 6), 'or-joint': (4, 4), 'mo-joint': (5, 5), 'ks-joint': (5.5, 6)}


def tearDownModule() -> None:
    """Print what was checked, so that a figure in a description comes from a run."""
    print(f'\ntest_risk_funding_direct: {SEEN["synthetic"]} synthetic margins equal the legal set, '
          f'{SEEN["recorded"]} recorded and {SEEN["constructed"]} constructed years equal the whole-dollar enumerator, '
          f'{SEEN["end_state"]} end-state years '
          f'hold I1, I2 and I7; planted defects red {SEEN["planted"]}')
    if SEEN['quotes']:
        print('quotes per drawing year by state: ' + '; '.join(
            f'{state} {years} years, median {median}, max {largest}'
            for state, (years, median, largest) in sorted(QUOTE_TABLE.items())))


QUOTE_TABLE: dict[str, tuple[int, float, int]] = {}


def tiered() -> Margin:
    """The plan's worked check: a $60,000 cash need, tax 10% on the first $25,000, 20% on the next, 30% above."""
    return Margin(knots=(25_000.0, 50_000.0),
                  pieces=((-60_000.0, 0.9, 0.0), (-57_500.0, 0.8, 0.0), (-52_500.0, 0.7, 0.0)),
                  owners=('right', 'right'), jumps=(False, False), cash=with_capacity(200_000.0))


def quadratic(shift: float = 0.0) -> Margin:
    """The plan's quadratic check on $0 to $200: -0.01x² + 2x - 75, less ``shift``; flat outside."""
    return Margin(knots=(200.0,), pieces=((-75.0 - shift, 2.0, -0.01), (-75.0 - shift - 200.0 * 0 - 1_000.0, 0.0, 0.0)),
                  owners=('left',), jumps=(True,), cash=with_capacity(300.0))


def flat() -> Margin:
    """A margin of -$10 at every draw to $300: Unfunded, and every legal request ties; the smallest, $0, is best."""
    return Margin(knots=(), pieces=((-10.0, 0.0, 0.0),), owners=(), jumps=(), cash=with_capacity(300.0))


def kinked() -> Margin:
    """-$100 + x to a kink at $50, then three dollars a dollar: the root is $66.67, so $67 is the first paying dollar."""
    return Margin(knots=(50.0,), pieces=((-100.0, 1.0, 0.0), (-200.0, 3.0, 0.0)), owners=('right',), jumps=(False,),
                  cash=with_capacity(300.0))


def dipping() -> Margin:
    """0.001(x - 100)² - 20 on $0 to $300: falls to -$20 at $100, then rises to pay from $241.42; $242 is first."""
    return Margin(knots=(), pieces=((-10.0, -0.2, 0.001),), owners=(), jumps=(), cash=with_capacity(300.0))


def rounded_root() -> Margin:
    """W1 (seed v1-463): the root on a Roth layer end at $9,135,229.286852082, where the margin rounds to -1.86e-9.

    The layer end fails by under a unit in the last place of the draw; $9,135,230 pays by $0.71.
    The piece rises, so the window is open: the walk prices the next legal request.
    """
    end, capacity = 9_135_229.286852082, 9_135_500.0
    return Margin(knots=(), pieces=((-end - 1.1641532182693481e-09, 1.0, 0.0),), owners=(), jumps=(),
                  cash=with_capacity(capacity, roth=1_000.0, mandatory=9_134_000.0),
                  access=(end - (capacity - 1_000.0), capacity - end))


def flat_jump() -> Margin:
    """W2 (seed v2-54): a rule declared a jump at $1,000.004 whose step leaves the margin continuous.

    The margin is the draw less $1,000.005 on both sides: $1,000.01 pays by half a cent but is
    no request, since the margin does not jump there; $1,001 is the first legal request that pays.
    """
    return Margin(knots=(1_000.004,), pieces=((-1_000.005, 1.0, 0.0), (-1_000.005, 1.0, 0.0)), owners=('right',),
                  jumps=(True,), cash=with_capacity(3_000.0))


def cliff() -> Margin:
    """A margin that pays from $1,000.40 until a credit is lost at $1,000.505, then not until $2,000."""
    return Margin(knots=(1_000.505,), pieces=((-1_000.4, 1.0, 0.0), (-2_000.0, 1.0, 0.0)), owners=('right',),
                  jumps=(True,), cash=with_capacity(3_000.0))


def rounded_knot() -> Margin:
    """W3 (seed v4-6916): a credit lost at exactly $1,000.00, owned by the right, reported two last places late.

    The margin pays from $999.40 until the loss, so $999.99 pays by $0.59 and $1,000.00 fails.
    The local quote puts the knot at $1,000.0000000000002, a rounding error past the cent, as
    the Marketplace band step of v4-6916 ($27,442.00, reported $27,442.000000000007).
    """
    return Margin(knots=(1_000.0,), pieces=((-999.4, 1.0, 0.0), (-2_000.0, 1.0, 0.0)), owners=('right',),
                  jumps=(True,), cash=with_capacity(3_000.0), reported=(nextafter(nextafter(1_000.0, inf), inf),))


def cent_knot() -> Margin:
    """A credit lost just after $1,000.29, owned by the left: the knot is the double nearest $1,000.29, a cent no double holds.

    The margin pays from $1,000.20, so $1,000.28 pays but is no request; $1,000.29 is the last
    cent before the jump and the first legal request that pays.
    """
    return Margin(knots=(1_000.29,), pieces=((-1_000.2, 1.0, 0.0), (-2_000.0, 1.0, 0.0)), owners=('left',),
                  jumps=(True,), cash=with_capacity(3_000.0))


class AppendOnlySeedFileTests(TestCase):
    """The seed file exists, is append-only, and names the controls the end-state test runs (first by name, so first)."""

    def test_the_seed_file_keeps_every_entry(self) -> None:
        """Each kept control and seed is still listed, in its order, and each seed unchanged; removal is refused."""
        found = json.loads(SEEDS.read_text())
        self.assertEqual(found['schema'], 1)
        self.assertEqual(tuple(found['controls'][:len(KEPT['controls'])]), KEPT['controls'])
        self.assertEqual(tuple(map(seed_digest, found['seeds'][:len(KEPT['seeds'])])), KEPT['seeds'])
        planted = {**found, 'controls': found['controls'][1:]}
        self.assertNotEqual(tuple(planted['controls'][:len(KEPT['controls'])]), KEPT['controls'])

    def test_a_changed_recipe_is_refused(self) -> None:
        """Planted: v3-6104's spending raised by $1,000 and small set to false; its digest no longer matches."""
        entry = next(entry for entry in json.loads(SEEDS.read_text())['seeds'] if entry['name'] == 'v3-6104')
        recipe = entry['recipe']
        changed = {**entry, 'recipe': {**recipe, 'small': False,
                                       'spending': (float.fromhex(recipe['spending']) + 1_000.0).hex()}}
        self.assertIn(seed_digest(entry), KEPT['seeds'])
        self.assertNotIn(seed_digest(changed), KEPT['seeds'])


def seed_digest(entry: dict[str, object]) -> tuple[str, str]:
    """Return a kept seed's name and the SHA-256 of its whole entry, keys sorted, no spaces."""
    text = json.dumps(entry, sort_keys=True, separators=(',', ':'))
    return str(entry['name']), hashlib.sha256(text.encode()).hexdigest()


class LegalSetTests(TestCase):
    """The legal requests of the owner's round-3 rulings, built only by ``next_legal_request`` and ``legal_below``."""

    def test_the_forced_distribution_then_whole_dollars_of_the_total_draw(self) -> None:
        """M = $4,321.37: $4,321.37, then $4,322, $4,323; never M plus whole dollars."""
        legal = Legal(4_321.37, 10_000.0)
        self.assertEqual(next_legal_request(0.0, legal), 4_321.37)
        self.assertEqual(next_legal_request(4_321.37, legal), 4_321.37)
        self.assertEqual(next_legal_request(4_321.38, legal), 4_322.0)
        self.assertEqual(next_legal_request(4_322.0, legal), 4_322.0)
        self.assertEqual(next_legal_request(4_322.000001, legal), 4_323.0)
        self.assertEqual(legal_below(4_322.0, legal), 4_321.37)
        self.assertEqual(legal_below(4_323.0, legal), 4_322.0)
        self.assertIsNone(legal_below(4_321.37, legal))

    def test_exhaustion_points_and_edges_are_exact_and_capacity_is_legal(self) -> None:
        """A listed point keeps its cents; capacity with cents is legal; nothing above capacity."""
        legal = Legal(0.0, 9_876.54)
        legal.add(1_234.56)
        legal.add(20_000.0)
        self.assertEqual(legal.points, [1_234.56])
        self.assertEqual(next_legal_request(1_234.01, legal), 1_234.56)
        self.assertEqual(next_legal_request(1_234.57, legal), 1_235.0)
        self.assertEqual(legal_below(1_235.0, legal), 1_234.56)
        self.assertEqual(next_legal_request(9_876.01, legal), 9_876.54)
        self.assertIsNone(next_legal_request(9_876.55, legal))

    def test_both_cents_at_a_jump_and_the_owner_on_a_cent(self) -> None:
        """Between cents: the cent below and the cent above. On a cent: the owning side's pair."""
        self.assertEqual(edge_pair(1_000.004, True, None), (1_000.0, 1_000.01))
        self.assertEqual(edge_pair(1_000.5, True, 100_050), (1_000.5, 1_000.51))
        self.assertEqual(edge_pair(1_000.5, False, 100_050), (1_000.49, 1_000.5))
        self.assertEqual(edge_pair(0.1 + 0.2, True, 30), (0.3, 0.31))

    def test_a_knot_within_a_rounding_error_of_a_cent_is_on_the_cent(self) -> None:
        """I13: within ``near`` of a whole cent the knot is on it, and the owner decides; farther off, the cents around it."""
        late = nextafter(nextafter(27_442.0, inf), inf)
        self.assertEqual(cent_of(late, 1e-6, 0.0, 30_000.0), 2_744_200)
        self.assertEqual(edge_pair(late, False, cent_of(late, 1e-6, 0.0, 30_000.0)), (27_441.99, 27_442.0))
        self.assertEqual(edge_pair(late, True, cent_of(late, 1e-6, 0.0, 30_000.0)), (27_442.0, 27_442.01))
        self.assertEqual(edge_pair(late, False, cent_of(late, 0.0, 0.0, 30_000.0)), (27_442.0, 27_442.01))
        self.assertEqual(edge_pair(1_000.29, True, cent_of(1_000.29, 1e-6, 0.0, 3_000.0)), (1_000.29, 1_000.3))
        self.assertEqual(edge_pair(1_000.29, False, cent_of(1_000.29, 1e-6, 0.0, 3_000.0)), (1_000.28, 1_000.29))
        self.assertEqual(edge_pair(1_000.29, True, cent_of(1_000.29, 0.0, 0.0, 3_000.0)), (1_000.28, 1_000.29))
        self.assertIsNone(cent_of(1_000.004, 1e-6, 0.0, 3_000.0))
        self.assertEqual(edge_pair(1_000.004, False, cent_of(1_000.004, 1e-6, 0.0, 3_000.0)), (1_000.0, 1_000.01))
        self.assertEqual(edge_pair(1_000.0000011, False, cent_of(1_000.0000011, 1e-6, 0.0, 3_000.0)),
                         (1_000.0, 1_000.01))

    def test_a_cent_outside_the_draw_range_is_not_the_knot_s_cent(self) -> None:
        """I13 bounded: a cent above capacity or below the forced distribution is no cent the knot can sit on."""
        below_cap = nextafter(1_000.0, 0.0)
        self.assertEqual(cent_of(below_cap, 1e-6, 0.0, 1_000.0), 100_000)
        self.assertIsNone(cent_of(below_cap, 1e-6, 0.0, below_cap))
        self.assertEqual(edge_pair(below_cap, False, cent_of(below_cap, 1e-6, 0.0, below_cap)), (999.99, 1_000.0))
        self.assertIsNone(cent_of(500.0001, 1.2e-4, 500.00005, 3_000.0))
        self.assertEqual(cent_of(500.0001, 1.2e-4, 500.0, 3_000.0), 50_000)

    def test_the_paying_rule_is_minus_one_billionth_inclusive(self) -> None:
        """-1e-9 pays; the next double below it does not."""
        self.assertTrue(pays(-1e-9))
        self.assertFalse(pays(-1.0000000000000002e-09))

    def test_the_reprice_threshold_scales_past_about_8_6e9(self) -> None:
        """1e-6 below a capacity of 2**30 dollars, 8 units in the last place of capacity from it."""
        self.assertEqual(reprice_threshold(1e9), 1e-6)
        self.assertEqual(reprice_threshold(2.0 ** 30 - 1), 1e-6)
        self.assertEqual(reprice_threshold(2.0 ** 30), 8 * 2.0 ** -22)
        self.assertEqual(reprice_threshold(1e12), 8 * 2.0 ** -13)

    def test_the_walk_and_the_enumerator_judge_a_real_jump_by_one_threshold(self) -> None:
        """I11's threshold is the walk's ``reprice_threshold``; the test side restates it and must agree at every scale.

        Scales from $1 to $3.3e13 (above the $1e12 input cap) and both sides of 2**30, and every
        recorded year's own scale.
        """
        scales = [2.0 ** k for k in range(0, 46)] + [2.0 ** 30 - 1, 1.07e9, 1e10, 1e12, 3.3e13]
        for scale in scales:
            self.assertEqual(legal_requests.jump_threshold(scale), reprice_threshold(scale), scale)
        years = 0
        for name in schedule_cases.names():
            for facts in schedule_cases.year_facts(name):
                self.assertEqual(jump_inventory.jump_threshold(facts),
                                 reprice_threshold(funding_direct.year_scale(facts)), name)
                years += 1
                if years == 1:
                    for spending in (1.07e9, 1e10, 1e12, 3.3e13):
                        large = replace(facts, cash=replace(facts.cash, required_spending=spending))
                        self.assertEqual(jump_inventory.jump_threshold(large), reprice_threshold(spending), spending)
        self.assertGreater(years, 0)

    def test_a_small_jump_at_a_large_scale_gives_cents_on_both_sides(self) -> None:
        """At a scale of $1e10 a $0.00003 credit loss at $1,000.503 is a real jump (about 31 last places): $1,000.50 funds.

        The threshold is 7.6e-6 there. The walk lists $1,000.50 and $1,000.51 and funds the paying
        $1,000.50; the reference, judging by the same threshold, agrees. With 64 last places on
        the test side (6.1e-5) the reference would fund $1,001.
        """
        margin = Margin(knots=(1_000.503,), pieces=((-1.000498, 0.001, 0.0), (-1.000498 - 3e-5, 0.001, 0.0)),
                        owners=('right',), jumps=(True,),
                        cash=replace(with_capacity(3_000.0), required_spending=1e10, cash_income=-1.0))
        self.assertEqual(funding_direct.year_scale(synthetic.facts(margin)), 1e10)
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual((float(found.draw), found.funded, found.counters.edges), (1_000.5, True, 1))
        self.assertEqual(reference(margin), (1_000.5, True))
        SEEN['synthetic'] += 1
        # A $0.000005 loss is under 8 last places (7.6e-6) though over a millionth: no jump on either side, $1,001.
        small = replace(margin, pieces=((-1.000498, 0.001, 0.0), (-1.000498 - 5e-6, 0.001, 0.0)))
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(small), False)
        self.assertEqual((float(found.draw), found.funded, found.counters.flat_jumps), (1_001.0, True, 1))
        self.assertEqual(reference(small), (1_001.0, True))
        SEEN['synthetic'] += 1

    def test_the_threshold_follows_the_years_largest_amount(self) -> None:
        """A year of $100,000 capacity and $3.3e13 of spending: its margins are no more exact than the spending."""
        margin = Margin(knots=(), pieces=((-1.0, 1.0, 0.0),), owners=(), jumps=(),
                        cash=replace(with_capacity(100_000.0), required_spending=3.3e13, cash_income=-5.0))
        self.assertEqual(funding_direct.year_scale(synthetic.facts(margin)), 3.3e13)
        self.assertEqual(reprice_threshold(funding_direct.year_scale(synthetic.facts(margin))), 8 * 2.0 ** -8)
        self.assertEqual(funding_direct.year_scale(synthetic.facts(tiered())), 200_000.0)

    def test_a_draw_past_two_to_the_53_cents_is_refused_by_name(self) -> None:
        """The largest double at or below 2**53 cents is admitted; the next one up is refused."""
        limit = 90_071_992_547_409.92
        funding_direct.refuse_large(90_071_992_547_409.9)
        with self.assertRaises(DrawAboveCentLimit) as refused:
            funding_direct.refuse_large(limit + 0.02)
        self.assertEqual(refused.exception.status, 'DrawAboveCentLimit')
        self.assertIn('90,071,992,547,409.91', str(refused.exception))


class HandPricedTests(TestCase):
    """Expected values worked by hand, not taken from the walk."""

    def test_the_tiered_75000_check(self) -> None:
        """$75,000 pays exactly; $74,999 does not; the pieces net $22,500, $20,000 and $17,500."""
        margin = tiered()
        self.assertEqual(margin.value(25_000.0) + 60_000.0, 22_500.0)
        self.assertEqual(margin.value(50_000.0) - margin.value(25_000.0), 20_000.0)
        self.assertEqual(margin.value(75_000.0) - margin.value(50_000.0), 17_500.0)
        self.assertEqual(walked(margin), (75_000.0, True))
        self.assertLess(margin.value(74_999.0), 0)
        SEEN['synthetic'] += 1

    def test_the_quadratic_check_and_its_best_failed_request(self) -> None:
        """First paying $50 (both roots taken), last $150, best failed $100 after subtracting $26."""
        self.assertEqual(walked(quadratic()), (50.0, True))
        self.assertEqual(quadratic().value(150.0), 0.0)
        self.assertEqual(walked(quadratic(26.0)), (100.0, False))
        SEEN['synthetic'] += 2

    def test_a_one_dollar_tangency(self) -> None:
        """-0.01(x - 100)² + 0: only $100 pays."""
        margin = Margin(knots=(), pieces=((-100.0, 2.0, -0.01),), owners=(), jumps=(), cash=with_capacity(300.0))
        self.assertEqual(walked(margin), (100.0, True))
        self.assertEqual(reference(margin), (100.0, True))
        SEEN['synthetic'] += 1

    def test_a_window_between_two_dollars_is_unfunded_and_counted(self) -> None:
        """A margin that pays only from $100.20 to $100.80 holds no legal request: Unfunded, counted."""
        margin = Margin(knots=(), pieces=((-(100.5 ** 2) + 0.09 + 0.0, 2 * 100.5, -1.0),), owners=(), jumps=(),
                        cash=with_capacity(300.0))
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertFalse(found.funded)
        self.assertEqual(found.counters.between_dollars, 1)
        self.assertEqual(reference(margin), (float(found.draw), False))
        SEEN['synthetic'] += 1

    def test_the_paying_side_of_a_cliff_is_legal(self) -> None:
        """A credit lost at $1,000.505: the cent $1,000.50 pays, $1,001 does not; the walk takes the cent."""
        margin = cliff()
        self.assertEqual(walked(margin), (1_000.5, True))
        self.assertEqual(reference(margin), (1_000.5, True))
        SEEN['synthetic'] += 1

    def test_a_jump_reported_a_rounding_error_past_a_cent_lists_the_cent_before_it(self) -> None:
        """W3 (I13): the knot on $1,000.00 is reported two last places late; the walk prices the cent and funds $999.99."""
        margin = rounded_knot()
        self.assertEqual((pays(margin.value(999.99)), pays(margin.value(1_000.0))), (True, False))
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual((float(found.draw), found.funded), (999.99, True))
        self.assertEqual((found.counters.edges, found.counters.edges_on_a_cent), (1, 1))
        self.assertIn(1_000.0, found.points)
        self.assertNotIn(1_000.01, found.points)
        self.assertEqual(reference(margin), (999.99, True))
        # A paying exhaustion point at $999.995, between the cent before the jump and the cent on it: the
        # jump is judged before that point is taken, so $999.99 comes first.
        exhausted = replace(margin, cash=with_capacity(3_000.0, taxable=999.995))
        self.assertEqual((walked(exhausted), reference(exhausted)), ((999.99, True), (999.99, True)))
        # Reported two last places early: the knot's own double is on the left, the cent on the right. The cent is
        # priced, not the knot, so the right side owns it and $999.99 funds again.
        early = replace(margin, reported=(nextafter(nextafter(1_000.0, 0.0), 0.0),))
        self.assertEqual((walked(early), reference(early)), ((999.99, True), (999.99, True)))
        SEEN['synthetic'] += 3

    def test_a_jump_on_a_cent_no_double_holds_is_on_that_cent(self) -> None:
        """I13: a left-owned knot at the double nearest $1,000.29: the cents are $1,000.29 and $1,000.30; $1,000.29 funds."""
        margin = cent_knot()
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual((float(found.draw), found.funded), (1_000.29, True))
        self.assertEqual((found.counters.edges, found.counters.edges_on_a_cent), (1, 1))
        self.assertEqual(reference(margin), (1_000.29, True))
        SEEN['synthetic'] += 1

    def test_a_knot_near_a_cent_outside_the_range_prices_no_draw_outside_it(self) -> None:
        """I13 bounded: a cent within ``near`` of a knot but above capacity or below M is never priced.

        A jump at a capacity one last place below $1,000.00 is within ``near`` of that cent; the
        cent is above capacity, which has no account split (``allocation.local_draws`` refuses it),
        so it cannot decide the knot's owner. The knot is read between cents and capacity funds:
        a jump at capacity owned by the right makes capacity itself a paying request the piece
        does not predict (also when capacity is on the cent, $1,000.00), where the walk had gone to
        review (MissedKnot, "the listed request pays and the walk passed it").
        Likewise a knot $0.0001 past a cent that lies below a forced distribution of $500.00005
        (spending of $1e11 makes ``near`` about $0.00012): $500.01 funds, and $500.00 is not priced.
        """
        capped = Margin(knots=(nextafter(1_000.0, 0.0),), pieces=((-5.0, 0.0, 0.0), (10.0, 0.0, 0.0)),
                        owners=('right',), jumps=(True,), cash=with_capacity(nextafter(1_000.0, 0.0)))
        # Spending of $1e11 sets the year's scale, so ``near`` is about $0.00012.
        floored = Margin(knots=(500.0001,), pieces=((-5.0, 0.0, 0.0), (10.0, 0.0, 0.0)), owners=('right',),
                         jumps=(True,), cash=replace(with_capacity(3_000.0, mandatory=500.00005), required_spending=1e11))
        self.assertGreater(reprice_threshold(1e11), 1e-4)
        # Capacity on the cent itself, the jump at capacity owned by the right: capacity is the first paying request.
        on_cent = Margin(knots=(1_000.0,), pieces=((-5.0, 0.0, 0.0), (10.0, 0.0, 0.0)), owners=('right',),
                         jumps=(True,), cash=with_capacity(1_000.0))
        for margin, expected in ((capped, (nextafter(1_000.0, 0.0), True)), (floored, (500.01, True)),
                                 (on_cent, (1_000.0, True))):
            allocation = margin.allocation
            outside: list[float] = []
            original = synthetic.cash

            def bounded(year: Any, draw: float, convert: bool) -> Any:
                """Price a draw inside the range; a draw outside it is refused, as the engine's split refuses one."""
                if not allocation.mandatory <= draw <= allocation.capacity:
                    outside.append(draw)
                    raise ValueError('A draw outside the range has no account split.')
                return original(year, draw, convert)
            with self.subTest(capacity=allocation.capacity), mock.patch.object(synthetic, 'cash', bounded):
                self.assertEqual((walked(margin), reference(margin)), (expected, expected))
                self.assertEqual(outside, [])
        # The same step at capacity with no declared jump is a rule the schedules left out: review, never funded.
        undeclared = replace(on_cent, jumps=(False,))
        with self.assertRaises(WalkNeedsReview) as review, synthetic.patched():
            funding_direct.walk(synthetic.facts(undeclared), False)
        self.assertEqual(review.exception.rule, 'MissedKnot')
        SEEN['synthetic'] += 3

    def test_an_exhaustion_point_with_cents_is_taken_exactly(self) -> None:
        """The brokerage account ends at $1,234.56 and pays there; the walk takes $1,234.56, not $1,235."""
        margin = Margin(knots=(1_234.56,), pieces=((-1_234.56, 1.0, 0.0), (-1_000.0, 1.0, 0.0)), owners=('right',),
                        jumps=(True,), cash=with_capacity(3_000.0, taxable=1_234.56))
        self.assertEqual(walked(margin), (1_234.56, True))
        self.assertEqual(reference(margin), (1_234.56, True))
        SEEN['synthetic'] += 1

    def test_a_kink_before_the_root_and_a_margin_that_falls_first(self) -> None:
        """$67 after a kink at $50; $242 on a margin that falls to $100 and then rises."""
        self.assertEqual((walked(kinked()), reference(kinked())), ((67.0, True), (67.0, True)))
        self.assertEqual((walked(dipping()), reference(dipping())), ((242.0, True), (242.0, True)))
        SEEN['synthetic'] += 2

    def test_equal_margins_go_to_the_smallest_request(self) -> None:
        """Flat at -$10: Unfunded at $0, the earliest of the equal best failed margins."""
        self.assertEqual(walked(flat()), (0.0, False))
        self.assertEqual(reference(flat()), (0.0, False))
        SEEN['synthetic'] += 1

    def test_a_root_that_rounds_below_paying_on_a_rising_piece_is_a_near_tie(self) -> None:
        """W1 (I12): the layer end fails by -1.86e-9 on a rising piece; the walk funds $9,135,230, not review."""
        margin = rounded_root()
        self.assertFalse(pays(margin.value(9_135_229.286852082)))
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False, margin.access)
        self.assertEqual((float(found.draw), found.funded, float(found.lower)), (9_135_230.0, True, 9_135_229.286852082))
        self.assertEqual((found.counters.near_ties, found.counters.between_dollars), (1, 0))
        self.assertEqual(reference(margin), (9_135_230.0, True))
        SEEN['synthetic'] += 1

    def test_a_declared_jump_where_the_margin_does_not_jump_lists_no_cents(self) -> None:
        """W2 (I11): no cents at a rule step the margin does not take; $1,001, not the paying cent $1,000.01."""
        margin = flat_jump()
        with synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual((float(found.draw), found.funded), (1_001.0, True))
        self.assertEqual((found.counters.edges, found.counters.flat_jumps, found.points), (0, 1, (0.0, 3_000.0)))
        self.assertEqual(reference(margin), (1_001.0, True))
        SEEN['synthetic'] += 1

    def test_a_roth_layer_end_is_a_legal_request(self) -> None:
        """Roth layers of $500.25 and the rest: $1,500.25 pays first, before the next whole dollar."""
        margin = Margin(knots=(), pieces=((-1_500.2, 1.0, 0.0),), owners=(), jumps=(),
                        cash=with_capacity(3_000.0, roth=2_000.0), access=(500.25, 1_499.75))
        self.assertEqual(walked(margin), (1_500.25, True))
        self.assertEqual(reference(margin), (1_500.25, True))
        SEEN['synthetic'] += 1


def constructed() -> list[Margin]:
    """Return small constructed domains around a jump, a kink, a Roth layer end, an exhaustion point and a quadratic piece.

    Each domain is at most $2,000 wide, so the reference prices every legal request.
    """
    found: list[Margin] = []
    for shift in (-0.6, -0.31, -0.005, 0.0, 0.004, 0.37, 0.995):
        for owner in ('left', 'right'):
            for drop in (-50.0, 0.0, 30.0, 400.0):
                found.append(Margin(knots=(700.25 + shift, 1_400.0), pieces=(
                    (-900.0 + shift, 1.0, 0.0), (-900.0 + shift - drop, 1.0, 0.0), (-1_500.0, 0.6, 0.0)),
                    owners=(owner, 'right'), jumps=(drop != 0.0, False), cash=with_capacity(1_999.99)))
        for vertex in (600.0, 600.4, 600.5, 1_250.9):
            for top in (-0.3, -0.004, 0.0, 0.002, 0.25, 9.0):
                found.append(Margin(knots=(), pieces=((-0.001 * vertex * vertex + top, 0.002 * vertex, -0.001),),
                                    owners=(), jumps=(), cash=with_capacity(1_800.0)))
        for start in (1_234.0, 1_234.5, 1_234.99):
            found.append(Margin(knots=(), pieces=((-start + shift, 1.0, 0.0),), owners=(), jumps=(),
                                cash=with_capacity(1_900.0, roth=1_000.0, mandatory=310.17),
                                access=(333.33 + shift, 666.67 - shift)))
            found.append(Margin(knots=(start + 0.004,), pieces=((-start + 1.0, 1.0, 0.0), (-start - 5.0, 1.0, 0.0)),
                                owners=('left',), jumps=(True,), cash=with_capacity(1_900.0, taxable=start + 0.004)))
    return found


class SmallDomainTests(TestCase):
    """Constructed windows of at most $2,000: the walk equals the legal set with every request priced."""

    def test_every_constructed_domain(self) -> None:
        """Jumps either side of a cent, owned left or right, up and down; kinks; quadratic tops; Roth layers."""
        for number, margin in enumerate(constructed()):
            with self.subTest(number=number):
                self.assertEqual(walked(margin), reference(margin))
                SEEN['synthetic'] += 1


def planted(name: str) -> ExitStack:
    """Plant one defect in the walk."""
    stack = ExitStack()
    if name == 'no -1e-9 rule':
        stack.enter_context(mock.patch.object(funding_direct, 'PAYING', 0.0))
        stack.enter_context(mock.patch.object(funding_direct, 'pays', lambda margin: margin >= 0))
    elif name == 'floor for ceiling':
        stack.enter_context(mock.patch.object(funding_direct, 'ceil', floor))
    elif name == 'one quadratic root':
        def larger(v: float, s: float, q: float, after: float) -> float | None:
            """Take the later root only."""
            roots = [root for root in (schedule.first_root_after(v, s, q, after),) if root is not None]
            if q and roots:
                other = -s / q - roots[0]
                return max(roots[0], other)
            return roots[0] if roots else None
        stack.enter_context(mock.patch.object(funding_direct, 'first_root_after', larger))
    elif name == 'a dropped jump':
        original = synthetic.local

        def no_jumps(*arguments: object, **options: object) -> object:
            """Report every knot as a kink."""
            found = original(*arguments, **options)
            return replace(found, changes=tuple(replace(change, jump=False) for change in found.changes))
        stack.enter_context(mock.patch.object(synthetic, 'local', no_jumps))
    elif name == 'an exhaustion point rounded to the dollar':
        original_exhaustion = funding_direct.exhaustion

        def rounded(*arguments: object) -> object:
            """Round each point to the dollar."""
            return tuple(replace(point, draw=float(round(point.draw))) for point in original_exhaustion(*arguments))
        stack.enter_context(mock.patch.object(funding_direct, 'exhaustion', rounded))
    elif name == 'no Roth layers':
        original_walk = funding_direct.walk
        stack.enter_context(mock.patch.object(funding_direct, 'walk', lambda facts, convert, access=(), **options:
                                              original_walk(facts, convert, (), **options)))
    elif name == 'a dropped kink':
        original_local = synthetic.local

        def skipped(*arguments: object, **options: object) -> object:
            """Report the distance past a kink as if the kink were not there."""
            found = original_local(*arguments, **options)
            if found.changes and not any(change.jump for change in found.changes):
                return replace(found, distance=found.distance * 2)
            return found
        stack.enter_context(mock.patch.object(synthetic, 'local', skipped))
    elif name == 'a margin assumed to rise':
        original_root = schedule.first_root_after
        stack.enter_context(mock.patch.object(funding_direct, 'first_root_after', lambda v, s, q, after:
                                              original_root(v, abs(s), q, after)))
    elif name == 'Roth layer ends built wrong in allocation':
        from risk_engine import allocation
        original_layers = allocation._layer_knots
        stack.enter_context(mock.patch.object(allocation, '_layer_knots', lambda a, access: tuple(
            (float(round(start)), float(round(stop))) for start, stop in original_layers(a, access))))
    elif name == 'the latest of equal margins':
        original_best = funding_direct._Pass.best_failed

        def latest(self: funding_direct._Pass) -> tuple[float, float]:
            """Take the latest priced request with the best margin."""
            draw, margin = original_best(self)
            return max((point for point, found in self.priced.items() if found == margin), default=draw), margin
        stack.enter_context(mock.patch.object(funding_direct._Pass, 'best_failed', latest))
    elif name == 'no move-down check':
        def accepted(self: funding_direct._Pass, r: float) -> funding_direct.Selection:
            """Accept a paying request without pricing the one below."""
            below = legal_below(r, self.legal)
            return self.selected(r, self.mandatory if below is None else below, True)
        stack.enter_context(mock.patch.object(funding_direct._Pass, 'found', accepted))
    elif name == 'one dollar late':
        original_found = funding_direct._Pass.found

        def late(self: funding_direct._Pass, r: float) -> funding_direct.Selection:
            """Take the dollar after the paying request."""
            found = original_found(self, r)
            if float(found.draw) + 1 <= self.capacity:
                return replace(found, draw=float(found.draw) + 1, lower=found.draw)
            return found
        stack.enter_context(mock.patch.object(funding_direct._Pass, 'found', late))
    elif name == 'a rising root read as a closed window':
        stack.enter_context(mock.patch.object(funding_direct._Pass, 'rising', staticmethod(lambda r, pos, piece: False)))
    elif name == 'a flat jump given cents':
        stack.enter_context(mock.patch.object(funding_direct._Pass, 'jumps', lambda self, end, pos, piece, after: True))
    elif name == 'a knot read on a cent only when exact':
        original_cent = funding_direct.cent_of
        stack.enter_context(mock.patch.object(funding_direct, 'cent_of',
                                              lambda at, near, low, high: original_cent(at, 0.0, low, high)))
    elif name == 'a fallback on review':
        original_walk = funding.walk

        def fallback(facts: Any, convert: bool, access: tuple[float, ...] = (), **options: Any) -> object:
            """Answer a year the walk sends to review with capacity, as a released search would."""
            try:
                return original_walk(facts, convert, access, **options)
            except schedule.NeedsReview:
                allocation = facts.allocation
                return funding_direct.Selection(allocation.capacity, allocation.mandatory, False, convert,
                                                funding_direct.Counters(cent_searches=1))
        stack.enter_context(mock.patch.object(funding, 'walk', fallback))
    return stack


PLANTED = ('no -1e-9 rule', 'floor for ceiling', 'one quadratic root', 'a dropped jump',
           'an exhaustion point rounded to the dollar', 'no Roth layers', 'a dropped kink', 'a margin assumed to rise',
           'Roth layer ends built wrong in allocation', 'the latest of equal margins', 'no move-down check',
           'one dollar late', 'a fallback on review', 'a rising root read as a closed window', 'a flat jump given cents',
           'a knot read on a cent only when exact')
# The named tests a planted defect must turn red, beside the domains every plant runs on.
REDDENS = {
    'no move-down check': ('ReviewTests', 'test_a_move_down_is_bounded_to_one_step_and_a_millionth'),
    'one dollar late': ('RecordedYearTests', 'test_the_end_state_households'),
    'a fallback on review': ('ReviewTests', 'test_an_unknown_rule_from_the_schedules_names_the_year_piece_and_pass'),
}


class PlantedDefectTests(TestCase):
    """Each planted defect makes the walk differ from the legal set somewhere, or stop in review."""

    def test_each_planted_defect_is_red(self) -> None:
        """Run every constructed and hand-priced domain with the defect in place; at least one answer must differ."""
        margins = [*constructed(), tiered(), quadratic(), quadratic(26.0), cliff(), flat(), kinked(), dipping(),
                   rounded_root(), flat_jump(), rounded_knot(), cent_knot(),
                   Margin(knots=(), pieces=((-100.0 - 5e-10, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(300.0)),
                   Margin(knots=(), pieces=((-1_500.2, 1.0, 0.0),), owners=(), jumps=(),
                          cash=with_capacity(3_000.0, roth=2_000.0), access=(500.25, 1_499.75))]
        for name in PLANTED:
            with self.subTest(defect=name):
                differing = 0
                for margin in margins:
                    expected = reference(margin)
                    with planted(name), synthetic.patched():
                        try:
                            found = funding_direct.walk(synthetic.facts(margin), False, margin.access)
                            differing += (float(found.draw), found.funded) != expected
                        except WalkNeedsReview:
                            differing += 1
                if name in REDDENS:
                    owner, test = REDDENS[name]
                    result, before = TestResult(), Counter(SEEN)
                    schedule_cases.years.cache_clear()
                    with planted(name):
                        globals()[owner](test).run(result)
                    schedule_cases.years.cache_clear()  # no year the planted engine answered is kept
                    SEEN.clear()
                    SEEN.update(before)  # a planted run's partial counts are not figures
                    self.assertFalse(result.wasSuccessful(), f'{name}: {owner}.{test} stays green')
                else:
                    self.assertGreater(differing, 0, name)
                SEEN['planted'] += 1


class ReviewTests(TestCase):
    """I4: what the walk cannot prove ends the pass in review; never a fallback."""

    def test_a_missed_knot_needs_review(self) -> None:
        """A plain margin a dollar off the piece's prediction inside the piece stops the pass."""
        margin = Margin(knots=(), pieces=((-500.0, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(1_000.0))
        with mock.patch.object(synthetic, 'cash', lambda year, draw, convert: synthetic._Cash(
                year.margin.value(float(draw)) - (1.0 if draw > 0 else 0.0))), synthetic.patched():
            with self.assertRaises(WalkNeedsReview) as review:
                funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual(review.exception.rule, 'MissedKnot')

    def test_a_next_request_that_does_not_advance_needs_review(self) -> None:
        """I4: when the legal request after a failing near tie is that request again, the pass ends in NoProgress review.

        ``ceil`` is planted as ``floor`` on the W1 margin, so the next legal request after
        $9,135,229 is $9,135,229 itself. The lookup is counted and stopped after 1,000 calls,
        so a walk without the guard fails here instead of looping.
        """
        margin = rounded_root()
        calls = Counter[str]()
        original = funding_direct.next_legal_request

        def counted(*arguments: Any, **options: Any) -> Any:
            """Look up the next legal request, at most 1,000 times."""
            calls['next'] += 1
            if calls['next'] > 1_000:
                raise AssertionError('the walk looped: 1,000 lookups of the next legal request')
            return original(*arguments, **options)
        with mock.patch.object(funding_direct, 'ceil', floor), \
                mock.patch.object(funding_direct, 'next_legal_request', counted), synthetic.patched():
            with self.assertRaises(WalkNeedsReview) as review:
                funding_direct.walk(synthetic.facts(margin), False, margin.access)
        self.assertEqual(review.exception.rule, 'NoProgress')
        self.assertIn('the legal request after 9135229.0 is 9135229.0', str(review.exception))

    def test_the_step_budget_ends_in_review(self) -> None:
        """More than 600 local quotes in one pass stop it."""
        knots = tuple(float(k) for k in range(1, 700))
        margin = Margin(knots=knots, pieces=tuple((-1e6, 1.0, 0.0) for _ in range(len(knots) + 1)),
                        owners=('right',) * len(knots), jumps=(False,) * len(knots), cash=with_capacity(800.0))
        with synthetic.patched(), self.assertRaises(WalkNeedsReview) as review:
            funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual(review.exception.rule, 'StepBudget')

    def test_a_year_needing_review_writes_the_years_before_it(self) -> None:
        """The owner's decision: the run stops at the year, holding the earlier years' rows; no retry."""
        name = 'tx-single'
        model = schedule_cases.python_baseline_model.model(schedule_cases.python_baseline.read(name))
        original, calls = funding.walk, Counter()

        def failing(facts: object, convert: bool, access: tuple[float, ...] = (), **options: object) -> object:
            """Send the fifth year to review."""
            calls['walks'] += 1
            if calls['walks'] == 5:
                raise WalkNeedsReview('Planted', 1, convert, 'a planted review')
            return original(facts, convert, access, **options)
        with mock.patch.object(funding, 'walk', failing), self.assertRaises(YearNeedsReview) as review:
            model.run(model.baseline_returns)
        self.assertEqual(len(review.exception.written), 4)
        self.assertEqual(review.exception.year, review.exception.written[-1].year + 1)
        self.assertEqual(calls['walks'], 5)

    def test_the_python_run_publishes_nothing_and_says_so(self) -> None:
        """A review year stops ``run_risk`` before any output; the message names the year and claims no written year.

        The years before the review year are held on the exception only; showing them is the
        workbook's base-plan runner (unit K-6). A market report built from a partial base would
        be shown as current, so the Python run writes nothing (AGENTS.md: only successful,
        fresh results appear as current).
        """
        import contextlib
        import io
        from tempfile import TemporaryDirectory

        import run_risk
        original, calls = funding.walk, Counter()

        def failing(facts: object, convert: bool, access: tuple[float, ...] = (), **options: object) -> object:
            """Send the fifth walked year to review."""
            calls['walks'] += 1
            if calls['walks'] == 5:
                raise WalkNeedsReview('Planted', 1, convert, 'a planted review')
            return original(facts, convert, access, **options)
        with TemporaryDirectory(prefix='review-run-') as directory:
            output = Path(directory) / 'report.json'
            shown = io.StringIO()
            with mock.patch.object(funding, 'walk', failing), contextlib.redirect_stderr(shown), \
                    self.assertRaises(SystemExit) as stopped:
                run_risk.main([str(python_baseline.WORKBOOK), '--output', str(output), '--cached', '--trials', '1'])
            self.assertFalse(output.exists())
        message = shown.getvalue()
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('Risk analysis stopped. ', message)
        self.assertRegex(message, r'Risk analysis stopped\. \d{4} needs review: NeedsReview Planted')
        self.assertNotIn('written', message)
        self.assertNotIn('withheld', message)
        self.assertIn('No year of this run is shown or saved.', message)

    def test_a_paying_candidate_off_its_prediction_needs_review(self) -> None:
        """A plain margin $1.50 above the piece's prediction: the paying candidate is checked too, never moved down silently.

        The piece predicts -500 + x, so $500 is the first paying dollar; the plain quote pays
        from $498.50. Without the check the walk accepts $499 after moving down once.
        """
        margin = Margin(knots=(), pieces=((-500.0, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(1_000.0))
        with mock.patch.object(synthetic, 'cash', lambda year, draw, convert: synthetic._Cash(
                year.margin.value(float(draw)) + (1.5 if draw > 0 else 0.0))), synthetic.patched():
            with self.assertRaises(WalkNeedsReview) as review:
                funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual(review.exception.rule, 'MissedKnot')
        self.assertIn('predicted', str(review.exception))

    def test_a_move_down_is_bounded_to_one_step_and_a_millionth(self) -> None:
        """The request below may pay by at most the reprice threshold, once; anything else is review.

        The piece predicts -100.0000004 + x, so $101 is the first legal request predicted to
        pay. The plain quote sits 8e-7 above the prediction (inside the threshold), so $100
        pays by about 4e-7: the walk moves down once to $100 and accepts it ($99 fails).
        With $100 paying by half a dollar, or $99 paying too, the year needs review.
        """
        margin = Margin(knots=(), pieces=((-100.0000004, 1.0, 0.0),), owners=(), jumps=(), cash=with_capacity(300.0))

        def cash(at_100: float | None, at_99: float | None) -> object:
            """The plain quote: the prediction plus 8e-7, with $100 and $99 set when given."""
            def quoted(year: object, draw: float, convert: bool) -> object:
                """Return one plain margin."""
                x = float(draw)
                value = margin.value(x) + (8e-7 if x > 0 else 0.0)
                value = at_100 if x == 100.0 and at_100 is not None else value
                value = at_99 if x == 99.0 and at_99 is not None else value
                return synthetic._Cash(value)
            return quoted
        with mock.patch.object(synthetic, 'cash', cash(None, None)), synthetic.patched():
            found = funding_direct.walk(synthetic.facts(margin), False)
        self.assertEqual((float(found.draw), float(found.lower), found.funded, found.counters.moves_down),
                         (100.0, 99.0, True, 1))
        for at_100, at_99 in ((0.5, None), (None, 0.0)):
            with self.subTest(at_100=at_100, at_99=at_99):
                with self.assertRaises(WalkNeedsReview) as review, \
                        mock.patch.object(synthetic, 'cash', cash(at_100, at_99)), synthetic.patched():
                    funding_direct.walk(synthetic.facts(margin), False)
                self.assertEqual(review.exception.rule, 'MissedKnot')

    def test_an_unknown_rule_from_the_schedules_names_the_year_piece_and_pass(self) -> None:
        """An undeclared measure and a cubic term, raised by the real schedules, end the year in review.

        The run stops at the first year that walks (found by a clean run of the same plan),
        names the rule ``UnknownShape``, its piece and pass, and writes the years before it.
        """
        from risk_engine import quote_local
        name = 'tx-single'
        model = schedule_cases.python_baseline_model.model(schedule_cases.python_baseline.read(name))
        original_local = funding_direct.local_quote
        walked_years: list[int] = []
        original_solve = annual.solve_funding
        current: list[int] = [0]

        def solving(*arguments: object, **options: object) -> object:
            """Note the year being funded."""
            current[0] += 1
            return original_solve(*arguments, **options)

        def noting(*arguments: object, **options: object) -> object:
            """Note that this year walks."""
            if not walked_years or walked_years[-1] != current[0]:
                walked_years.append(current[0])
            return original_local(*arguments, **options)
        with mock.patch.object(annual, 'solve_funding', solving), mock.patch.object(funding_direct, 'local_quote', noting):
            clean = model.run(model.baseline_returns)
        first = walked_years[0]
        self.assertGreater(first, 1)
        real_mul, real_add = schedule.mul, schedule.add
        injections = {
            'an undeclared measure': mock.patch.object(quote_local, 'MEASURES', tuple(
                measure for measure in quote_local.MEASURES if measure != 'federal_agi')),
            # Every sum that moves with the draw is multiplied by 1 + x²: the real product raises.
            'a cubic term': mock.patch.object(quote_local, 'add', lambda a, b: real_mul(
                real_add(a, b), (1.0, 0.0, 1.0)) if a[1] or b[1] else real_add(a, b)),
        }
        for label, injection in injections.items():
            with self.subTest(injection=label):
                with injection, self.assertRaises(YearNeedsReview) as review:
                    model.run(model.baseline_returns)
                found = review.exception
                self.assertEqual(found.rule, 'UnknownShape')
                self.assertEqual(found.year, clean.years[first - 1].year)
                self.assertEqual(len(found.written), first - 1)
                self.assertEqual(found.written, clean.years[:first - 1])
                self.assertGreaterEqual(found.piece, 0)
                self.assertIn(found.convert, (True, False))
                self.assertIn('pass', str(found))

    def test_an_unfunded_year_short_by_under_a_cent_sets_the_shortfall_age(self) -> None:
        """Unfunded with 0.004 unpaid is short; Funded with 0.004 is not; a cent or more is short either way."""
        rows = (YearResult(2027, 60, 1, 1, 0.004, 0.004, 0), YearResult(2028, 61, 1, 1, 0.004, 0.004, 0, unfunded=True))
        self.assertEqual([row.short for row in rows], [False, True])
        self.assertEqual(annual.PathResult(rows, 1.0).first_failure_age, 61)
        self.assertTrue(YearResult(2029, 62, 1, 1, 0.01, 0.01, 0).short)


class IsolationTests(TestCase):
    """The production path reaches no cent search, no released grid and no test-side copy.

    The search lives in one transitional tools module, ``workbook_cent_requests``, which only
    ``annual.reconcile`` imports (``test_risk_reconcile_walk_undone.OnlyCallerTests``); unit K-5 deletes it.
    """

    def test_tools_never_reach_the_released_search(self) -> None:
        """No tools module but the transitional one names the search or funding_s3; funding calls no grid."""
        for path in sorted(TOOLS.rglob('*.py')):
            text = path.read_text()
            for name in ('select_funding_cent', '_legacy_selection', 'funding_s3', 'bisected'):
                if path.name == 'workbook_cent_requests.py' and name != 'funding_s3':
                    self.assertIn(name, text)
                    continue
                self.assertNotIn(name, text, f'{path.name} names {name}')
        tree = ast.parse((TOOLS / 'risk_engine' / 'funding.py').read_text())
        called = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Attribute)}
        self.assertNotIn('funding_requirements', called)

    def test_a_population_builds_no_grid(self) -> None:
        """Running a household calls no funding_requirements (so builds no LegacyGrid) and no cent search."""
        from risk_engine import workbook_cent_requests
        calls = Counter()

        def counting(name: str) -> object:
            """Return a stand-in for one function of the transitional module that counts its calls."""
            original = vars(workbook_cent_requests)[name]

            def counted(*arguments: object, **options: object) -> object:
                """Count a call."""
                calls[name] += 1
                return original(*arguments, **options)
            return counted
        with mock.patch.object(workbook_cent_requests, 'funding_requirements', counting('funding_requirements')), \
                mock.patch.object(workbook_cent_requests, 'solve_funding', counting('solve_funding')):
            schedule_cases.years.cache_clear()
            found = schedule_cases.years('ca-joint')
            self.assertEqual((calls['funding_requirements'], calls['solve_funding']), (0, 0))
            # The counters do count: the same plan under the workbook's rule asks both, once a year.
            model = python_baseline_model.model(python_baseline.read('ca-joint'))
            workbook_cent_requests.run(model, model.baseline_returns)
        self.assertEqual((calls['funding_requirements'], calls['solve_funding']), (len(model.periods),) * 2)
        self.assertGreater(len(found), 0)


class RecordedYearTests(TestCase):
    """The walk on every recorded year at its own opening state, and the end-state households."""

    def test_the_walk_equals_the_whole_dollar_enumerator_on_every_recorded_year(self) -> None:
        """Request, request below, status and pass equal ``jump_inventory.legal_answer`` on all 2,169 years."""
        for year in schedule_cases.all_years():
            with self.subTest(household=year.household, year=year.year):
                result = year.result
                answer = jump_inventory.legal_answer(year.tax, year.income, year.cash, exact=year.exact,
                                                     access=jump_inventory.year_access(year))
                self.assertEqual((float(result.requested_draw).hex(), result.status),
                                 (answer.draw.hex(), 'Funded' if answer.funded else 'Unfunded'))
                SEEN['recorded'] += 1

    def test_the_walk_equals_the_enumerator_on_the_constructed_years(self) -> None:
        """The certified, yielding-sale, dividend-only and state-quote years the released search's tests use.

        Those tests hold the stage S3 search (``funding_s3``); this holds the walk to the
        whole-dollar enumerator on the same years.
        """
        from test_risk_cent_selector_sweep import constructed as yielding, dividend_only
        from test_risk_h3_jump_inventory import variants
        from test_risk_quote_pure import certified_cases
        years = [*((f'certified case {number}', *case) for number, case in enumerate(certified_cases())),
                 *yielding(), *dividend_only(),
                 *((f'{year.household} {year.year}', year.tax, year.income, year.cash)
                   for year in (*variants(), *schedule_cases.constructed()))]
        for where, year_tax, income, cash in years:
            with self.subTest(where=where):
                result = funding.solve_funding(year_tax, income, cash)
                answer = jump_inventory.legal_answer(year_tax, income, cash, access=cash.roth_access)
                self.assertEqual((float(result.requested_draw).hex(), result.status),
                                 (answer.draw.hex(), 'Funded' if answer.funded else 'Unfunded'))
                SEEN['constructed'] += 1
        self.assertGreater(SEEN['constructed'], 20)

    def test_the_end_state_households(self) -> None:
        """TX, CA, OR, MO, KS: every year is Funded with the request below failing, or Unfunded with nothing paying."""
        for name in END_STATE:
            quotes = []
            for year in schedule_cases.years(name):
                with self.subTest(household=name, year=year.year):
                    result, passes = solve_funding_counted(year.tax, year.income, year.cash, exact=year.exact)
                    again, _ = solve_funding_counted(year.tax, year.income, year.cash, exact=year.exact)
                    self.assertEqual(repr(result), repr(again))  # I7: the same facts, the same posting
                    self.assertEqual(result.status, 'Funded' if pays(result.margin) else 'Unfunded')
                    self.assertIn(result.status, ('Funded', 'Unfunded'))
                    chosen = passes[-1]
                    self.assertEqual(sum(p.counters.bisection_steps + p.counters.cent_searches for p in passes), 0)
                    if result.status == 'Funded' and float(result.requested_draw) > 0:
                        facts = year.facts
                        below = funding.quote_cash(facts, chosen.lower, chosen.convert).margin
                        self.assertFalse(pays(below))
                    if float(result.requested_draw) > 0 or result.status == 'Unfunded':
                        quotes.append(sum(p.counters.local_quotes + p.counters.plain_quotes for p in passes))
                    SEEN['end_state'] += 1
            QUOTE_TABLE[name] = (len(quotes), statistics.median(quotes), max(quotes))
            SEEN['quotes'] += 1
            median, largest = QUOTES[name]
            self.assertLessEqual(statistics.median(quotes), median, name)
            self.assertLessEqual(max(quotes), largest, name)


# Quotes (local and plain) per year that draws or is Unfunded, over every recorded year, by state quote: years,
# median and largest. Pinned; the medians and maxima may only fall. California's 52 is above v1.7's 51 (no staircase).
QUOTES_BY_STATE = {'California forecast': (80, 6, 52), 'Kansas shared': (39, 7, 17), 'Missouri': (98, 5, 41),
                   'Oregon': (180, 4, 31), 'no tax': (766, 4, 26)}
# The walk's counters added up over every recorded year (base plans), and over the 312 price paths of the 52 households.
# A jump at capacity lists its cents (PR 476): audit-control-smaller 2027 meets the Oregon exemption cutoff at its
# $750 capacity, adding one edge on a cent and one plain quote to the base plans, and three edges on a cent and one
# plain quote over its price paths. No request or status moves.
BASE_BEFORE = {'local_quotes': 3_523, 'plain_quotes': 3_697, 'pieces': 3_523, 'near_ties': 0, 'moves_down': 0,
               'between_dollars': 0, 'edges': 898, 'edges_on_a_cent': 12, 'constant_tax': 0,
               'paid_inside_the_allowance': 0, 'staircase_runs': 0, 'bisection_steps': 0, 'cent_searches': 0}
PATH_BEFORE = {'local_quotes': 25_429, 'plain_quotes': 23_389, 'pieces': 25_429, 'near_ties': 0, 'moves_down': 0,
               'between_dollars': 0, 'edges': 5_790, 'edges_on_a_cent': 58, 'constant_tax': 0,
               'paid_inside_the_allowance': 1, 'staircase_runs': 0, 'bisection_steps': 0, 'cent_searches': 0}
STRESS_BEFORE = {'local_quotes': 995, 'plain_quotes': 3_121, 'pieces': 995, 'near_ties': 0, 'moves_down': 0,
                 'between_dollars': 0, 'edges': 0, 'edges_on_a_cent': 0, 'constant_tax': 0,
                 'paid_inside_the_allowance': 0, 'staircase_runs': 0, 'bisection_steps': 0, 'cent_searches': 0}
# Counted move (fix/cp2-walk-w1-w2, I11 real jumps only). Every declared jump the walk met was listed as an edge
# before, so the new declared_jumps equal the old edges. Each is now a jump of the margin (edges), a flat jump
# (no cents), or never judged: the end of the piece where the walk funds below the cents it could list. The on-cent
# ownership check reads the plain margin the local quote at the end already priced, so each old edge on a cent saves
# one plain quote. No request, status, local quote or quote maximum moves (CounterTests, RecordedYearTests).
BASE_MOVE = {'plain_quotes': -12, 'edges': -276, 'edges_on_a_cent': -3, 'declared_jumps': 898, 'flat_jumps': 219}
PATH_MOVE = {'plain_quotes': -58, 'edges': -1_859, 'edges_on_a_cent': -7, 'declared_jumps': 5_790, 'flat_jumps': 1_541}
STRESS_MOVE = {'declared_jumps': 0, 'flat_jumps': 0}
# Declared jumps never judged (declared_jumps - edges - flat_jumps): 57 in the base plans, 318 over the price paths
# before OR-2; 58 and 331 after it (its counted move below).
NEVER_JUDGED = {'base': 58, 'paths': 331, 'stress': 0}


def moved(before: dict[str, int], move: dict[str, int]) -> dict[str, int]:
    """Return a pinned counter set after a counted move: each field's old value plus its move, in field order."""
    names = tuple(funding_direct.Counters.__dataclass_fields__)
    if set(before) - set(names) or set(move) - set(names) or set(names) - set(before) - set(move):
        raise ValueError(f'the counters are {names}, the pins name {sorted(set(before) | set(move))}')
    return {name: before.get(name, 0) + move.get(name, 0) for name in names}


# OR-2 (whole-dollar Oregon chart bases) makes the chart's floors jumps, a counted move on top: the Oregon years
# meet 28 more declared jumps in the base plans (12 edges, 15 flat, 1 never judged) and 208 over the price paths
# (101 edges, 94 flat, 13 never judged, one plain quote fewer). No local quote, piece, status or allowance moves.
BASE_OR2_MOVE = {'declared_jumps': 28, 'edges': 12, 'flat_jumps': 15}
BASE_COUNTERS = moved(moved(BASE_BEFORE, BASE_MOVE), BASE_OR2_MOVE)
# OR-1 (the Oregon Department of Revenue basis) moved the Oregon price paths' requests, a counted move on top:
# one local quote, one piece and two plain quotes more; no edge, jump or allowance count moves.
PATH_OR1_MOVE = {'local_quotes': 1, 'plain_quotes': 2, 'pieces': 1}
PATH_OR2_MOVE = {'declared_jumps': 208, 'edges': 101, 'flat_jumps': 94, 'plain_quotes': -1}
PATH_COUNTERS = moved(moved(moved(PATH_BEFORE, PATH_MOVE), PATH_OR1_MOVE), PATH_OR2_MOVE)
STRESS_COUNTERS = moved(STRESS_BEFORE, STRESS_MOVE)


def never_judged(counters: dict[str, int]) -> int:
    """Return the declared jumps a population met that the walk never judged."""
    return counters['declared_jumps'] - counters['edges'] - counters['flat_jumps']
# Each price-path year posted Funded with a margin in [-1e-9, 0), by household, path and year.
PATHS_INSIDE_THE_ALLOWANCE = ('x-or-single-loss-late-open 5%.2033',)


class CounterTests(TestCase):
    """The walk's counters reach each year's result and add up per population; none is hidden (plan 4.5)."""

    def test_adding_counters_adds_every_field(self) -> None:
        """Each field of one pass's counters is added, none left out."""
        names = tuple(funding_direct.Counters.__dataclass_fields__)
        one = funding_direct.Counters(**{name: number for number, name in enumerate(names, 1)})
        total = funding_direct.Counters()
        total.add(one)
        total.add(one)
        self.assertEqual(vars(total), {name: 2 * number for number, name in enumerate(names, 1)})

    def test_the_counters_of_every_recorded_year_by_state(self) -> None:
        """Every recorded year's result carries its passes' counters; their totals and the quotes by state are pinned."""
        total = funding_direct.Counters()
        by_state: dict[str, list[int]] = {}
        for year in schedule_cases.all_years():
            self.assertTrue(year.result.walk, f'{year.household} {year.year}')
            for counters in year.result.walk:
                total.add(counters)
            if float(year.result.requested_draw) > 0 or year.result.status == 'Unfunded':
                by_state.setdefault(jump_inventory.state_quote(year.tax), []).append(
                    sum(counters.local_quotes + counters.plain_quotes for counters in year.result.walk))
        found = {state: (len(quotes), statistics.median(quotes), max(quotes)) for state, quotes in by_state.items()}
        print(f'\nwalk counters over every recorded year: {vars(total)}')
        print('quotes per drawing or Unfunded year by state, every recorded year: ' + '; '.join(
            f'{state} {years} years, median {median}, max {largest}' for state, (years, median, largest)
            in sorted(found.items())))
        print(f'declared jumps never judged over every recorded year: {never_judged(vars(total))}')
        self.assertEqual(vars(total), BASE_COUNTERS)
        # The walk declares every jump it met before as an edge (I11), and the OR-2 chart floors on top.
        self.assertEqual((total.declared_jumps, never_judged(vars(total))),
                         (BASE_BEFORE['edges'] + BASE_OR2_MOVE['declared_jumps'], NEVER_JUDGED['base']))
        self.assertEqual(set(found), set(QUOTES_BY_STATE))
        for state, (years, median, largest) in found.items():
            pinned = QUOTES_BY_STATE[state]
            self.assertEqual(years, pinned[0], state)
            self.assertLessEqual((median, largest), pinned[1:], state)


class MarketPathTests(TestCase):
    """The walk's counters over the 312 price paths, and each funded path year inside the -1e-9 allowance, by name.

    A market figure holds no posted margin, so the movement file says the allowance was not
    measured there (``precision_moves.ALLOWANCE_NOT_MEASURED``); this measures it on the
    engine, on the 312 price paths and the Example's 33 stress codes. The paths pass through
    the host's power function, so the counts are held on the recording machine only. The
    2,000 release endings are not measured here or in the movement file (named there as not
    measured).
    """

    def test_the_price_paths_inside_the_allowance(self) -> None:
        """One price-path year pays inside the allowance: $74,088.00 at a margin of about -1.46e-11."""
        import precision_moves
        import python_baseline as baseline
        recorded = baseline.read(baseline.EXAMPLE)['market']['machine']
        if baseline.machine() != recorded:
            raise SkipTest(f'the price paths are measured on {recorded}, not {baseline.machine()}')
        total, inside, margins = funding_direct.Counters(), [], []
        original = annual.solve_funding

        def kept(*arguments: object, **options: object) -> object:
            """Keep each posted margin."""
            found = original(*arguments, **options)
            margins.append(float(found.margin))
            return found
        for name in precision_moves.market_names('price_paths'):
            with mock.patch.object(annual, 'solve_funding', kept):
                for label, path, _, _ in precision_moves.household_paths(name):
                    total.add(path.walk)
                    posted, margins[:] = margins[-len(path.years):], []
                    for row, margin in zip(path.years, posted, strict=True):
                        if any(counters.paid_inside_the_allowance for counters in row.walk):
                            self.assertTrue(-1e-9 <= margin < 0, (name, label, row.year, margin))
                            inside.append(f'{name} {label}.{row.year}')
        print(f'\nwalk counters over the 312 price paths: {vars(total)}; inside the allowance: {inside}')
        print(f'declared jumps never judged over the 312 price paths: {never_judged(vars(total))}')
        self.assertEqual(vars(total), PATH_COUNTERS)
        self.assertEqual((total.declared_jumps, never_judged(vars(total))),
                         (PATH_BEFORE['edges'] + PATH_OR2_MOVE['declared_jumps'], NEVER_JUDGED['paths']))
        self.assertEqual(tuple(inside), PATHS_INSIDE_THE_ALLOWANCE)
        self.assertEqual(tuple(precision_moves.FIRST_MOVE_CAUSES), ('x-or-single-loss-late-open 5%.2033 draws',))
        stress = funding_direct.Counters()
        for _, path in precision_moves.stress_paths():
            stress.add(path.walk)
        print(f'walk counters over the 33 stress codes: {vars(stress)}')
        self.assertEqual(vars(stress), STRESS_COUNTERS)
        self.assertEqual(never_judged(vars(stress)), NEVER_JUDGED['stress'])


def oregon_year(name: str, capacity: float) -> schedule_cases.Year:
    """Return the first year of an Oregon audit case with its traditional access set to ``capacity``."""
    year = schedule_cases.years(name)[0]
    cash = replace(year.cash, traditional_available=capacity, opening_traditional=max(year.cash.opening_traditional,
                                                                                     capacity))
    return replace(year, cash=cash, result=funding.solve_funding(year.tax, year.income, cash))


class GateControlTests(TestCase):
    """Gate CP2's named controls, each with typed expectations (plan D.7 and section 4.3).

    The $5 California, Oregon and Missouri sweeps (``probes.py`` of the v1.7.0 audit evidence
    kit) and the D.7 combined case of ``shared-oregon-benefit-funding-design.md`` (Marketplace
    and Oregon crossing at $25.00/$25.01) are in ``test_risk_h3_gate_controls`` (H3-2).
    """

    def test_the_oregon_760_and_750_controls(self) -> None:
        """Both audit cases, at $760 and $750 of capacity: $733 funds (+$0.3525), $732 fails; $750 pays and $751 does not.

        Owner decision 2 of 2026-12-17 moved $722 (+$0.485; $721 at -$0.2075) to $733 with the Oregon
        indexing unit OR-1: the Department of Revenue basis (``tests/reference/cash.py`` basis 'dor').
        """
        for name in ('audit-other-oregon', 'audit-control-smaller'):
            for capacity in (760.0, 750.0):
                with self.subTest(name=name, capacity=capacity):
                    year = oregon_year(name, capacity)
                    result = year.result
                    self.assertEqual((float(result.requested_draw), float(result.lower_draw), result.status),
                                     (733.0, 732.0, 'Funded'))
                    self.assertAlmostEqual(float(result.margin), 0.3525, places=9)
                    facts = year.facts
                    self.assertAlmostEqual(float(funding.quote_cash(facts, 732.0, facts.conversion).margin), -0.34,
                                           places=9)
                    self.assertTrue(pays(funding.quote_cash(facts, 750.0, facts.conversion).margin))
                    if capacity > 750:
                        self.assertFalse(pays(funding.quote_cash(facts, 751.0, facts.conversion).margin))

    def test_a_jump_at_capacity_lists_its_paying_cent(self) -> None:
        """An Oregon cap tier at capacity: $50,749.99 pays, $50,749 and $50,750 fail; the walk takes the cent.

        audit-other-oregon 2027 with only a $50,750 traditional account, whose end is the
        right-owned Oregon cap tier at $50,750 of draw (the margin drops about $153 there).
        Required spending is set so the cent below the tier pays by $0.003. Both cents beside
        a jump are legal (rule 3), so the answer is Funded at $50,749.99; with the spending
        $0.004 higher nothing pays and the best failed request is that cent, not capacity.
        """
        source = schedule_cases.years('audit-other-oregon')[0]
        capacity = 50_750.0
        cash = replace(source.cash, taxable_available=0.0, roth_available=0.0, traditional_available=capacity,
                       opening_traditional=max(source.cash.opening_traditional, capacity), roth_access=(),
                       requested_conversion=0.0, conversion_allowed=False, headroom=0.0)
        cent = float(funding.quote_cash(funding.quote_facts(source.tax, source.income, cash), 50_749.99, False).margin)
        for extra, expected in ((0.003, (50_749.99, 50_749.0, 'Funded')), (-0.001, (50_749.99, 0.0, 'Unfunded'))):
            with self.subTest(extra=extra):
                short = replace(cash, required_spending=float(cash.required_spending) + cent - extra)
                facts = funding.quote_facts(source.tax, source.income, short)
                self.assertEqual(facts.allocation.capacity, capacity)
                self.assertFalse(pays(funding.quote_cash(facts, 50_749.0, False).margin))
                self.assertLess(float(funding.quote_cash(facts, capacity, False).margin), -150)
                result = funding.solve_funding(source.tax, source.income, short)
                self.assertEqual((float(result.requested_draw), float(result.lower_draw), result.status), expected)
                answer = jump_inventory.legal_answer(source.tax, source.income, short, access=())
                self.assertEqual((answer.draw, answer.funded), (expected[0], expected[2] == 'Funded'))

    def test_the_full_one_million_dollar_sale(self) -> None:
        """audit-other-large 2027 sells its whole $1,000,000 at cost: $1,000,000 funds at margin 0, $999,999 fails.

        A sale built from a Texas year, at cost, with and without $30,000 of yield: the
        account's end pays when the year is short by up to a dollar less its yield effect,
        and the walk takes $999,999 once that dollar pays; zero bisection either way.
        """
        year = next(year for year in schedule_cases.years('audit-other-large') if year.year == 2027)
        self.assertEqual((float(year.result.requested_draw), float(year.result.lower_draw), year.result.status,
                          float(year.result.margin)), (1_000_000.0, 999_999.0, 'Funded', 0.0))
        source = schedule_cases.years('texas-example')[0]
        cash = replace(source.cash, taxable_available=1e6, basis_ratio=1.0, opening_brokerage_basis=1e6,
                       traditional_available=0.0, opening_traditional=0.0, roth_available=0.0, mandatory=0.0,
                       roth_access=(), requested_conversion=0.0, conversion_allowed=False, headroom=0.0)
        expected = {(0.0, -0.5): (1e6, 'Unfunded'), (0.0, 0.0): (1e6, 'Funded'), (0.0, 1.0): (999_999.0, 'Funded'),
                    (20_000.0, 1.0): (1e6, 'Funded'), (20_000.0, 1.5): (999_999.0, 'Funded')}
        for (interest, gap), (draw, status) in expected.items():
            with self.subTest(interest=interest, gap=gap):
                income = replace(source.income, investment_interest=interest, qualified_dividends=interest / 2)
                end = float(funding.quote_cash(funding.quote_facts(source.tax, income, cash), 1e6, False).margin)
                short = replace(cash, required_spending=float(cash.required_spending) + end - gap)
                result, passes = solve_funding_counted(source.tax, income, short)
                self.assertEqual((float(result.requested_draw), result.status), (draw, status))
                self.assertEqual(sum(selected.counters.bisection_steps for selected in passes), 0)


class InjectionTests(TestCase):
    """Undeclared rules injected into the plain quote of recorded years: each class ends in review, or is a named limit.

    Detected: a step down, a step up and a kink either way before the root of a Funded year,
    and a step that makes a dollar of an Unfunded year pay. Named limits (``funding_direct``
    module text): a bump over a few dollars before the root, which the walk never reprices,
    and a rule after the last repriced point of an Unfunded pass, which leaves its verdict right.
    """

    @staticmethod
    def chosen() -> tuple[list[schedule_cases.Year], list[schedule_cases.Year]]:
        """Return five Funded drawing years and three Unfunded years of the recorded households, in recorded order."""
        funded, unfunded = [], []
        for year in schedule_cases.all_years():
            facts = year.facts
            if facts.ownership is not None:
                continue
            draw, allocation = float(year.result.requested_draw), facts.allocation
            if year.result.status == 'Funded' and 200 < draw - allocation.mandatory and draw < 60_000 and len(funded) < 5:
                funded.append(year)
            if year.result.status == 'Unfunded' and 200 < allocation.capacity - allocation.mandatory \
                    and allocation.capacity < 300_000 and len(unfunded) < 3:
                unfunded.append(year)
        return funded, unfunded

    def outcome(self, year: schedule_cases.Year, rule: object) -> tuple[str, float, bool]:
        """Walk the year with ``rule(draw)`` added to every plain margin; return review or the answer."""
        facts, original = year.facts, funding_direct.quote_cash

        def quoted(facts_: object, draw: float, convert: bool) -> object:
            """Return the plain quote with the rule added."""
            return synthetic._Cash(float(original(facts_, draw, convert).margin) + rule(float(draw)))
        with mock.patch.object(funding_direct, 'quote_cash', quoted):
            try:
                found = funding_direct.walk(facts, facts.conversion, year.cash.roth_access)
            except WalkNeedsReview as review:
                return review.rule, 0.0, False
        return 'answer', float(found.draw), found.funded

    def test_each_class_of_undeclared_rule(self) -> None:
        """Funded: step down, step up, kink up, kink down before the root are review. Unfunded: a paying step is review."""
        funded, unfunded = self.chosen()
        self.assertEqual((len(funded), len(unfunded)), (5, 3))
        for year in funded:
            facts = year.facts
            mandatory, draw = facts.allocation.mandatory, float(year.result.requested_draw)
            at = mandatory + (draw - mandatory) / 2 + 0.37
            lift = -float(funding_direct.quote_cash(facts, at + 1, facts.conversion).margin) + 1
            rules = {'step down': lambda x, at=at: -50.0 if x >= at else 0.0,
                     'step up': lambda x, at=at, lift=lift: lift if x >= at else 0.0,
                     'kink up': lambda x, at=at: 0.05 * (x - at) if x >= at else 0.0,
                     'kink down': lambda x, at=at: -0.05 * (x - at) if x >= at else 0.0}
            for kind, rule in rules.items():
                with self.subTest(household=year.household, year=year.year, rule=kind):
                    self.assertEqual(self.outcome(year, rule)[0], 'MissedKnot')
            with self.subTest(household=year.household, year=year.year, rule='bump (a named limit)'):
                bump = lambda x, at=at, lift=lift: lift if at <= x <= at + 3 else 0.0  # noqa: E731
                found = self.outcome(year, bump)
                self.assertEqual(found[0], 'answer')  # not seen: the walk never reprices inside the bump
        for year in unfunded:
            facts = year.facts
            at = facts.allocation.mandatory + (facts.allocation.capacity - facts.allocation.mandatory) / 2 + 0.37
            lift = -float(funding_direct.quote_cash(facts, at + 1, facts.conversion).margin) + 1
            with self.subTest(household=year.household, year=year.year, rule='step up'):
                self.assertEqual(self.outcome(year, lambda x, at=at, lift=lift: lift if x >= at else 0.0)[0],
                                 'MissedKnot')
