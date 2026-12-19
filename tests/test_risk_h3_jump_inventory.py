"""H3-1: the jump inventory against the schedules, the schedule probe and the quote at adjacent cents (I8).

Invariants checked here, on the 2,169 recorded years, the 6 constructed ones and the state-quote
variants (California dated and Kansas also widened so their draws cross every dated step), each pass:

J1. The inventory lists exactly the rules the schedule inventory calls jumps, each with a law
    citation, and its knots are the schedules' own knots, by hex, year by year.
J2. Probe to inventory: every piece end at which the walk declares a jump lies on an
    inventory knot of that rule (its measure there is within 1e-5 of the knot).
J3. Inventory to probe: no inventory knot is crossed inside a piece. A piece end where a listed
    rule is not read at both ends is not checked; each is counted and named in the report.
J4. The declared jumps at which the margin does not step are pinned by rule and household, and
    the full list (household, year, pass, rule, piece end) by its digest.
J5. Adjacent cents: at every piece end where the margin steps by more than 100 times the
    detection threshold, the quote at adjacent cents shows a jump between the two edge cents
    the legal set lists for it (the rule's owner turned to the draw's side by the direction of
    its measure over the piece, counted rising or falling; a level measure is counted and must
    not occur); and every jump the adjacent cents show, around those ends and
    in two seeded 300-cent windows per pass, lies at a declared jump of the walk. Every piece
    end (other than capacity) where the probe sees the margin step declares a jump.
J6. ``is_legal`` (from the quote) accepts both edge cents of each such jump.
J8. The cent oracle's cutoffs: at every stepped end of J5, the oracle's cutoff for that rule and
    knot (``jump_inventory.oracle_cutoffs``: its measure reader and its owner-to-inclusive
    mapping) puts the fence of ``cent_oracle._first_changed_cent`` on the upper edge cent, where
    the quote jumps. A dropped state cutoff, a flipped owner or a wrong measure reader is caught.
J7. The exhaustion points of ``legal_requests`` (its own code, from the account facts and the
    Roth access by layer) equal ``allocation.exhaustion`` by hex in every recorded year.
Each check is shown to fail on a planted defect.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import cache
from hashlib import sha256
from math import ceil, floor, ulp
from types import SimpleNamespace
from typing import Any
from unittest import TestCase, mock

import jump_inventory as inventory
import schedule_cases
from reference import cent_oracle
from reference.legal_requests import Edge, cent_jumps, draw_owner, edge_cents, exhaustion_points, is_legal, legal_set
from risk_engine import allocation, schedule, schedule_rules
from risk_engine.funding import solve_funding
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.state_schedules import year_schedules
from risk_engine.tax import YearTax
from test_risk_state_schedules import california_variants

SEED = 20261216
WINDOWS, WIDTH = 2, 300
# Pinned: declared jumps with no step in the margin, by rule (J4).
# The probe counts 1,820: 1,811 of these and the 9 owner-share ends of UNDEFINED, which it counts as share jumps with no
# step; the probe stops before capacity, so it does not count the one at capacity below.
# Counted moves, all in mo-joint: Missouri owner-share ends with no step were 1,593 at stage S2 (mo-joint 560, with
# 8 undefined), 1,594 on stage S3's opening states (one state form moves the piece ends by a few units in the last
# place: mo-joint 2054 and 2055 leave UNDEFINED and 2056 joins it; mo-joint 561, with 7 undefined) and are 1,592 on
# stage S4's (the walk's whole-dollar draws; mo-joint 559, with 9 undefined). The 1,820 the probe prints never changes.
# Counted move (fix/cp2-walk-w1-w2): ``jump_inventory.walk`` declares a jump at capacity, as the walk lists its cents
# (PR 476). One is reached: audit-control-smaller 2027 meets the Oregon exemption cutoff at its $750 capacity, owned
# by the left side, so the margin takes no step inside the range: OregonExemptionCutoff 0 -> 1, 1,811 -> 1,812.
# Counted move (unit OR-2): the Oregon chart's floors are jump knots once its bases are whole dollars, and 84 of
# them take no step in the margin, all at the lower floor, where the year's whole tax before the credit (at most
# the lower base, 216 Single or 432 Joint in 2026 dollars) is under the exemption credit, so the tax after the
# credit is zero on both sides: 1,812 -> 1,896.
NO_STEP = {'MissouriFederalDeductionTier': 191, 'MissouriOwnerShare': 1592, 'OregonCapTier': 14, 'MarketplaceBands': 14,
           'OregonExemptionCutoff': 1, 'OregonChart': 84}
# Pinned: the same 1,896 named by rule and household; NO_STEP_DIGEST is the SHA-256 of their sorted list, one line
# (household, year, pass, rule, piece end) each, as ``no_step_named`` builds it.
NO_STEP_BY_HOUSEHOLD = {
    'MarketplaceBands': {'c-small-premium': 2, 'x-mo-joint-o2-conv-aca': 12},
    'MissouriFederalDeductionTier': {'mo-joint': 58, 'mo-single': 35, 'x-mo-joint-o2-conv-aca': 64,
                                     'x-mo-joint-survivor-sales': 34},
    'MissouriOwnerShare': {'mo-joint': 559, 'x-mo-joint-o2-conv-aca': 725, 'x-mo-joint-survivor-sales': 308},
    'OregonCapTier': {'x-or-joint-o2-conv': 3, 'x-or-single-loss-late-open': 11},
    'OregonChart': {'or-joint': 18, 'or-single': 26, 'x-or-joint-o2-conv': 15, 'x-or-joint-retry': 2,
                    'x-or-single-loss-late-open': 10, 'x-or-single-o2-conv': 13},
    'OregonExemptionCutoff': {'audit-control-smaller': 1},
}
# Counted move: the list adds one line, 'audit-control-smaller 2027 convert=False OregonExemptionCutoff
# 0x1.7700000000000p+9'; without it the list hashes to the old digest by test. OR-1 (the Oregon Department of
# Revenue basis) moved the OregonCapTier piece ends (the indexed caps) of the 14 Oregon lines and no count, so that
# old digest is d49a7776d71b... on OR-1's Oregon amounts (443220bbc861... on stage S4's). OR-2 adds the 84
# OregonChart lines and moves the same 14 OregonCapTier piece ends again in their last digits (the walked pieces
# price the rounded chart), no count: the list was 7e89e0b82228... after OR-1, and the old digest is 8f298e4436fa... on
# OR-2's chart, with the OregonChart lines left out as well.
NO_STEP_DIGEST = '1cb47eab82cd7a7cd4209deb4538e7dcb003d0da8bd2c5c942cb92cb109d1cbb'
NO_STEP_DIGEST_BEFORE = '8f298e4436fa3f01cd8906f4f536f8326cf9fe2df3be6daf11e39027045b3f86'
NO_STEP_ADDED = (('audit-control-smaller 2027 convert=False', 'OregonExemptionCutoff', '0x1.7700000000000p+9'),)
# Pinned: owner-share jumps declared where the return's AGI is within a dollar of zero, so the share is undefined.
# Counted moves: 8 on the H3-1 branch's opening states, 7 on stage S3's, 9 on stage S4's (mo-joint ends).
UNDEFINED = 9
# The variants whose draw range is widened by a $600,000 traditional account (no brokerage, no Roth), so that
# their federal AGI runs about $600,000 and the walk crosses the dated California steps (Kansas has none).
WIDENED = ('California dated credit', 'Kansas candidate, joint, one aged 65')
WIDE_TRADITIONAL = 600_000.0
# Pinned: dated California step knots the widened year reaches, each declared, stepped and seen at adjacent cents.
DATED_KNOTS = 82
REPORT: list[str] = []
LEVEL = 'stepped ends on a level measure (measure-side owner kept)'


# The side-before reads (E3) when the module starts, so its own are printed.
SIDE_START: Counter[str] = Counter()


def setUpModule() -> None:
    """Note the side-before reads made before this module runs."""
    SIDE_START.update(inventory.SIDE_BEFORE)


def tearDownModule() -> None:
    """Print what was compared and everything counted but not compared."""
    REPORT.append(inventory.side_before_line(SIDE_START))
    print('\njump inventory: ' + '; '.join(REPORT))


def threshold(facts: QuoteFacts) -> float:
    """Return the adjacent-cent detection threshold: a millionth, or 64 last places of the year's scale."""
    cash = facts.cash
    scale = max(facts.allocation.capacity, abs(float(cash.cash_income)), abs(float(cash.required_spending)))
    return max(1e-6, 64 * ulp(scale))


@cache
def variants() -> tuple[schedule_cases.Year, ...]:
    """Return fictional years of the state quotes no recorded year holds: California dated and continuous, and Kansas.

    Each is ``test_risk_state_schedules.california_variants`` on the cash of the first
    recorded California year, solved by the engine as it stands. On that cash the federal AGI
    moves only a few hundred dollars, so California dated and Kansas are also given a widened
    year (``WIDENED``) whose draws reach the dated steps.
    """
    source = schedule_cases.years('ca-single')[0]
    wide = replace(source.cash, traditional_available=WIDE_TRADITIONAL, opening_traditional=WIDE_TRADITIONAL,
                   taxable_available=0.0, roth_available=0.0, roth_access=())
    chosen = [(name, tax, income, source.cash) for name, (tax, income) in california_variants().items()]
    chosen += [(f'{name} widened', tax, income, wide) for name, tax, income, _ in chosen if name in WIDENED]
    return tuple(schedule_cases.Year(name, source.year, tax, income, cash, False, solve_funding(tax, income, cash))
                 for name, tax, income, cash in chosen)


def years() -> list[schedule_cases.Year]:
    """Return every recorded year, the constructed ones and the state-quote variants."""
    return [*schedule_cases.all_years(), *schedule_cases.constructed(), *variants()]


@dataclass
class TwoWay:
    """What the walk and the inventory say of each other over a set of years (J2 to J5)."""

    unlisted: list[str] = field(default_factory=list)
    crossed: list[str] = field(default_factory=list)
    unseen: list[str] = field(default_factory=list)
    unexplained: list[str] = field(default_factory=list)
    undefined: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    flat: Counter[str] = field(default_factory=Counter)
    flat_at: list[tuple[str, str, str]] = field(default_factory=list)
    counted: Counter[str] = field(default_factory=Counter)
    reached: Counter[str] = field(default_factory=Counter)
    legal_edges: list[tuple[QuoteFacts, bool, float, float]] = field(default_factory=list)
    fenced: list[tuple[QuoteFacts, bool, int, int, inventory.InventoryJump]] = field(default_factory=list)


def _close(value: float, knot: float) -> bool:
    """Say whether a measure stands on a knot."""
    return abs(value - knot) <= inventory.MEASURE_TOLERANCE


def check_pass(found: TwoWay, where: str, facts: QuoteFacts, convert: bool, pieces: tuple[inventory.Piece, ...],
               jumps: tuple[inventory.InventoryJump, ...], rng: random.Random, cents: bool = True) -> None:
    """Hold one walked pass to the inventory, both ways, and to the quote at adjacent cents."""
    knots: dict[str, list[inventory.InventoryJump]] = defaultdict(list)
    for jump in jumps:
        knots[jump.rule].append(jump)
    declared_at: list[float] = []
    for index, piece in enumerate(pieces):
        for rule in piece.declared:
            values = (*piece.last.get(rule, ()),)
            match = next((jump for jump in knots.get(rule, ()) if any(_close(value, jump.knot) for value in values)), None)
            if match is None and any(abs(den) < 1.0 for den in piece.last.get(f'{rule} denominator', ())):
                found.undefined.append(f'{where}: {rule} declared at {piece.end!r}, where the return\'s AGI is '
                                       f'{piece.last[f"{rule} denominator"]}')
                continue
            if match is None:
                found.unlisted.append(f'{where}: {rule} declared at {piece.end!r} with its measure at {values}')
                continue
            found.reached[rule] += 1
            if piece.stepped:
                found.counted['declared jumps with a step'] += 1
                if cents:
                    _edges(found, where, facts, convert, pieces[index:index + 2], match)
            else:
                found.flat[rule] += 1
                found.flat_at.append((where, rule, piece.end.hex()))
        if piece.declared:
            declared_at.append(piece.end)
        elif piece.stepped and piece.end < facts.allocation.capacity:
            found.unexplained.append(f'{where}: the margin steps by {piece.step!r} at the piece end {piece.end!r}, '
                                     f'where the walk declares no jump')
        for rule, listed in knots.items():
            first, last = piece.first.get(rule), piece.last.get(rule)
            if first is None or last is None or len(first) != len(last):
                found.counted['piece ends where a listed rule was not read'] += 1
                found.unread.append(f'{where}: {rule} read {first} at the piece start {piece.start!r} and {last} '
                                    f'at its end {piece.end!r}')
                continue
            if any(abs(den) < 1.0 for den in (*piece.first.get(f'{rule} denominator', ()),
                                              *piece.last.get(f'{rule} denominator', ()))):
                found.counted[f'{rule} pieces reaching an AGI within a dollar of zero (ratio not compared)'] += 1
                continue
            for a, b in zip(first, last):
                low, high = min(a, b), max(a, b)
                for jump in listed:
                    if low + inventory.MEASURE_TOLERANCE < jump.knot < high - inventory.MEASURE_TOLERANCE:
                        found.crossed.append(f'{where}: {rule} knot {jump.knot!r} crossed inside the piece '
                                             f'{piece.start!r} to {piece.end!r}')
    if cents:
        _windows(found, where, facts, convert, declared_at, rng)


def rising(pieces: tuple[inventory.Piece, ...], jump: inventory.InventoryJump) -> bool | None:
    """Say whether the jump's measure rises with the draw at the knot: over the piece ending there, else the next one.

    ``pieces`` is the piece that ends at the knot and the piece after it, if any. ``None``
    means the measure is level over both, so the draw cannot say which side owns the knot.
    """
    at = next(number for number, value in enumerate(pieces[0].last[jump.rule]) if _close(value, jump.knot))
    for piece in pieces:
        first, last = piece.first.get(jump.rule), piece.last.get(jump.rule)
        if first is not None and last is not None and len(first) == len(last) > at and first[at] != last[at]:
            return last[at] > first[at]
    return None


def _edges(found: TwoWay, where: str, facts: QuoteFacts, convert: bool, pieces: tuple[inventory.Piece, ...],
           jump: inventory.InventoryJump) -> None:
    """J5 and J6 at one stepped end: the adjacent cents show the jump between the legal set's two edge cents.

    The rule's owner is on its measure's side; it is turned round for a measure that falls as
    the draw rises (``draw_owner``), so the pair is right whichever way the measure runs. The
    piece end is the knot as the local quote reports it, and ``edge_cents`` reads it by the exact
    rule, not the walk's I13: a knot a rounding error off its cent would be listed as unseen
    (red), never passed. None is met in the recorded years.
    """
    piece = pieces[0]
    limit = threshold(facts)
    if abs(piece.step) <= 100 * limit:
        found.counted['stepped ends too small to see at a cent'] += 1
        return
    up = rising(pieces, jump)
    found.counted[{True: 'stepped ends on a rising measure', False: 'stepped ends on a falling measure',
                   None: LEVEL}[up]] += 1
    owner = jump.owner if up is None else draw_owner(jump.owner, rising=up)
    low, high = edge_cents(Edge(piece.end, owner, jump.rule))
    first, last = ceil(facts.allocation.mandatory * 100), floor(facts.allocation.capacity * 100)
    if low - 2 < first or high + 2 > last:
        found.counted['stepped ends within two cents of the range ends (not compared)'] += 1
        return
    seen = [pair[:2] for pair in cent_jumps(lambda draw: float(quote_cash(facts, draw, convert).margin),
                                            low - 2, high + 2, limit)]
    if (low, high) not in seen:
        found.unseen.append(f'{where}: {jump.rule} at {piece.end!r} steps by {piece.step!r}, but the cents show {seen}')
        return
    found.counted['stepped ends seen at adjacent cents'] += 1
    found.legal_edges.append((facts, convert, low / 100, high / 100))
    found.fenced.append((facts, convert, low, high, jump))


def _windows(found: TwoWay, where: str, facts: QuoteFacts, convert: bool, declared: list[float],
             rng: random.Random) -> None:
    """J5 the other way: every jump two seeded windows of adjacent cents show lies at a declared jump."""
    first, last = ceil(facts.allocation.mandatory * 100), floor(facts.allocation.capacity * 100)
    if last - first < WIDTH:
        return
    for _ in range(WINDOWS):
        low = rng.randrange(first, last - WIDTH + 1)
        for below, above, size in cent_jumps(lambda draw: float(quote_cash(facts, draw, convert).margin),
                                             low, low + WIDTH, threshold(facts)):
            if not any(below / 100 - 1e-7 <= at <= above / 100 + 1e-7 for at in declared):
                found.unexplained.append(f'{where}: the margin jumps by {size!r} between {below / 100} and '
                                         f'{above / 100}, where the walk declares no jump')
        found.counted['cents swept in seeded windows'] += WIDTH + 1


def two_way(chosen: Iterable[schedule_cases.Year],
            jumps_of: Callable[[QuoteFacts], tuple[inventory.InventoryJump, ...]] = inventory.jump_inventory,
            cents: bool = True) -> TwoWay:
    """Walk every pass of the chosen years and hold it to the inventory both ways."""
    found, measures, rng = TwoWay(), inventory.Measures(), random.Random(SEED)
    for year in chosen:
        facts = year.facts
        for convert in schedule_cases.passes(facts):
            where = f'{year.household} {year.year} convert={convert}'
            pieces = inventory.walk(facts, convert, measures, schedule_cases.tolerance(facts))
            check_pass(found, where, facts, convert, pieces, jumps_of(facts), rng, cents)
            found.counted['passes walked'] += 1
            found.counted['pieces'] += len(pieces)
    return found


def no_step_named(found: TwoWay) -> tuple[dict[str, dict[str, int]], str]:
    """J4: name the declared jumps with no step by rule and household, and digest the full list."""
    named: dict[str, Counter[str]] = defaultdict(Counter)
    for where, rule, _ in found.flat_at:
        named[rule][where.rsplit(' ', 2)[0]] += 1
    listed = ''.join(f'{where} {rule} {end}\n' for where, rule, end in sorted(found.flat_at))
    return {rule: dict(sorted(named[rule].items())) for rule in sorted(named)}, sha256(listed.encode()).hexdigest()


def knot_differences(tax: YearTax, listed: tuple[inventory.InventoryJump, ...], compared: Counter[str]) -> list[str]:
    """List each state jump rule whose inventory knots or step flags differ from its schedule's.

    A single Missouri return builds the owner share and spouse chart schedules but never reads
    them, and the inventory leaves them out; that is counted, not compared.
    """
    ours: dict[str, list[inventory.InventoryJump]] = defaultdict(list)
    for jump in listed:
        ours[jump.rule].append(jump)
    found = []
    jumps = {rule.name for rule in schedule_rules.STATE_RULES if rule.kind == 'J'}
    for sch in year_schedules(tax):
        if sch.rule not in jumps:
            continue
        if not ours[sch.rule] and sch.rule in ('MissouriOwnerShare', 'MissouriChartSpouse') and not tax.state.joint:
            compared['single-return Missouri schedules never read'] += 1
            continue
        if ([jump.knot.hex() for jump in ours[sch.rule]] != [knot.hex() for knot in sch.knots]
                or tuple(jump.steps for jump in ours[sch.rule]) != sch.jumps()):
            found.append(sch.rule)
        compared[sch.rule] += len(sch.knots)
    return found


def widened_reach() -> dict[str, int]:
    """Count, for each widened variant, the dated knots its walk declares, steps at and sees at adjacent cents.

    Each count must equal the knots of the year's inventory that lie inside its federal AGI range,
    so every dated knot is crossed by the walk and compared with the quote.
    """
    reached: dict[str, int] = {}
    for year in variants():
        if not year.household.endswith(' widened'):
            continue
        facts = year.facts
        found = two_way([year])
        low, high = sorted(quote_cash(facts, draw, False).federal_agi
                           for draw in (facts.allocation.mandatory, facts.allocation.capacity))
        inside = [jump for jump in inventory.jump_inventory(facts)
                  if jump.rule == 'CaliforniaExemptionSteps' and low < jump.knot < high]
        seen = found.counted['stepped ends seen at adjacent cents']
        assert found.reached['CaliforniaExemptionSteps'] == seen == len(inside), (year.household, found.counted)
        assert not (found.unlisted or found.crossed or found.unseen or found.unexplained), year.household
        reached[year.household] = seen
    return reached


def fence_problems(fenced: Iterable[tuple[QuoteFacts, bool, int, int, inventory.InventoryJump]],
                   cutoffs_of: Callable[[QuoteFacts, bool], tuple[object, ...]] = inventory.oracle_cutoffs,
                   checked: Counter[str] | None = None) -> list[str]:
    """J8: list each stepped end whose oracle cutoff is missing or fences a cent other than the upper edge cent."""
    problems: list[str] = []
    built: dict[tuple[int, bool], tuple[object, ...]] = {}
    for facts, convert, low, high, jump in fenced:
        key = (id(facts), convert)
        if key not in built:
            built[key] = cutoffs_of(facts, convert)
        cutoff = next((item for item in built[key]
                       if getattr(item, 'rule', None) == jump.rule and getattr(item, 'knot', None) == jump.knot), None)
        if cutoff is None:
            problems.append(f'{jump.rule} at {jump.knot!r}: the oracle has no cutoff')
            continue

        def priced(cent: int, facts: QuoteFacts = facts, convert: bool = convert) -> inventory._Priced:
            """Price one whole cent as the oracle does."""
            return inventory._Priced(cent / 100, quote_cash(facts, cent / 100, convert))
        fence = cent_oracle._first_changed_cent(priced, low - 2, high + 2, cutoff)
        if fence != high:
            problems.append(f'{jump.rule} at {jump.knot!r}: the quote jumps between cents {low} and {high}, '
                            f'the oracle fences {fence}')
        elif checked is not None:
            checked[jump.rule] += 1
    return problems


def _state(cutoff: Any) -> bool:
    """Say whether an oracle cutoff is a state rule's."""
    return not cutoff.rule.startswith('Marketplace')


# Planted defects of the oracle's cutoffs (J8): each maps one cutoff to its planted form, or to None to drop it.
PLANTED_CUTOFFS: dict[str, Callable[[Any], Any]] = {
    'state cutoffs dropped': lambda cutoff: None if _state(cutoff) else cutoff,
    'owner flipped': lambda cutoff: replace(cutoff, inclusive=not cutoff.inclusive),
    'state measure read as federal AGI': lambda cutoff: replace(cutoff, read=lambda priced: priced.federal_agi)
    if _state(cutoff) and not cutoff.rule.startswith('California') else cutoff,
}


def planted_cutoffs(change: Callable[[Any], Any]) -> Callable[[QuoteFacts, bool], tuple[object, ...]]:
    """Return the inventory's oracle cutoffs with one planted change applied to each."""
    def cutoffs(facts: QuoteFacts, convert: bool) -> tuple[object, ...]:
        """Build the year's cutoffs and plant the change."""
        return tuple(changed for changed in map(change, inventory.oracle_cutoffs(facts, convert)) if changed is not None)
    return cutoffs


class InventoryTests(TestCase):
    """J1 and the per-state counts."""

    def test_the_inventory_lists_the_jump_rules_with_their_law(self) -> None:
        """J1: the rules are the schedule inventory's jumps, and each has a law citation and its owner."""
        listed = {rule.name: rule for rule in schedule_rules.RULES if rule.kind == 'J'}
        self.assertEqual(set(inventory.LAW), set(listed))
        for name, rule in listed.items():
            self.assertTrue(inventory.LAW[name], name)
        for year in years():
            for jump in inventory.jump_inventory(year.facts):
                self.assertEqual((jump.owner, jump.measure), (listed[jump.rule].owner, listed[jump.rule].measure), jump)

    def test_the_knots_are_the_schedules_knots(self) -> None:
        """J1: year by year, each state jump rule's knots equal its schedule's, by hex; a planted shift is caught."""
        compared: Counter[str] = Counter()
        by_state: dict[str, Counter[str]] = defaultdict(Counter)
        for year in years():
            facts = year.facts
            kind = inventory.state_quote(year.tax)
            listed = inventory.jump_inventory(facts)
            differences = knot_differences(year.tax, listed, compared)
            self.assertEqual(differences, [], (year.household, year.year))
            counts = by_state[kind]
            counts['years'] += 1
            counts['jump knots'] += len(listed)
            counts['jump knots that step'] += sum(jump.steps for jump in listed)
            counts['jump knots on a cent'] += sum(jump.on_cent for jump in listed)
            counts['continuous state knots'] += len(inventory.knot_inventory(facts))
        oregon = schedule_cases.years('or-joint')[0]
        shifted = tuple(replace(jump, knot=jump.knot + 0.01) if jump.rule == 'OregonExemptionCutoff' else jump
                        for jump in inventory.jump_inventory(oregon.facts))
        self.assertEqual(len(knot_differences(oregon.tax, shifted, Counter())), 1)
        self.assertGreater(sum(compared.values()), 10_000)
        planted = replace(inventory.jump_inventory(schedule_cases.years('or-joint')[0].facts)[0], knot=250_000.01)
        self.assertNotEqual(planted.knot, year_schedules(schedule_cases.years('or-joint')[0].tax)[0].knots[0])
        REPORT.append('knots equal to the schedules by hex, by rule: ' + str(dict(sorted(compared.items()))))
        REPORT.append('inventory by state quote: ' + '; '.join(
            f'{kind} ' + ', '.join(f'{count} {name}' for name, count in counts.items())
            for kind, counts in sorted(by_state.items())))
        recorded = {inventory.state_quote(year.tax) for year in schedule_cases.all_years()}
        REPORT.append('state quotes with no recorded year (constructed only): '
                      + ', '.join(kind for kind in inventory.STATE_QUOTES if kind not in recorded))

    def test_each_of_the_six_state_quotes_gives_its_jumps(self) -> None:
        """A year of each state quote; Kansas and the no-tax states have no state jump."""
        for name, kind, rules in (
                ('tx-joint', 'no tax', set()), ('ca-joint', 'California forecast', {'CaliforniaExemptionSteps'}),
                ('California dated credit', 'California dated', {'CaliforniaExemptionSteps'}),
                ('California continuous phase-out', 'California continuous', set()),
                ('Kansas candidate, joint, one aged 65', 'Kansas', set()), ('ks-joint', 'Kansas shared', set()),
                ('or-joint', 'Oregon', {'OregonCapTier', 'OregonExemptionCutoff', 'OregonChart'}),
                ('mo-joint', 'Missouri', {'MissouriFederalDeductionTier', 'MissouriOwnerShare', 'MissouriChartPrimary',
                                          'MissouriChartSpouse'})):
            year = next(year for year in years() if year.household == name)
            self.assertEqual(inventory.state_quote(year.tax), kind)
            self.assertEqual({jump.rule for jump in inventory.jump_inventory(year.facts)
                              if not jump.rule.startswith('Marketplace')}, rules, name)


class TwoWayTests(TestCase):
    """J2 to J6 on every year, and planted defects."""

    def test_the_inventory_and_the_probe_agree_both_ways(self) -> None:
        """J2 to J6."""
        found = two_way(years())
        self.assertEqual(found.unlisted, [], found.unlisted[:5])
        self.assertEqual(found.crossed, [], found.crossed[:5])
        self.assertEqual(found.unseen, [], found.unseen[:5])
        self.assertEqual(found.unexplained, [], found.unexplained[:5])
        self.assertEqual(dict(found.flat), NO_STEP)
        self.assertEqual(no_step_named(found), (NO_STEP_BY_HOUSEHOLD, NO_STEP_DIGEST))
        before = replace(found, flat_at=[row for row in found.flat_at
                                         if row not in NO_STEP_ADDED and row[1] != 'OregonChart'])
        self.assertEqual(no_step_named(before)[1], NO_STEP_DIGEST_BEFORE,
                         'old list + the named added line + the counted OregonChart lines = new list')
        self.assertEqual(len(found.undefined), UNDEFINED, found.undefined)
        self.assertEqual(len(found.unread), found.counted['piece ends where a listed rule was not read'])
        self.assertEqual(found.counted[LEVEL], 0)
        self.assertGreater(found.counted['stepped ends seen at adjacent cents'], 5_000)
        fences: Counter[str] = Counter()
        self.assertEqual(fence_problems(found.fenced, checked=fences), [])
        self.assertEqual(sum(fences.values()), found.counted['stepped ends seen at adjacent cents'])
        planted = {name: len(fence_problems(found.fenced, planted_cutoffs(change)))
                   for name, change in PLANTED_CUTOFFS.items()}
        self.assertTrue(all(planted.values()), planted)
        self.assertEqual(widened_reach(), {'California dated credit widened': DATED_KNOTS,
                                           'Kansas candidate, joint, one aged 65 widened': 0})
        for facts, convert, low, high in found.legal_edges:
            measured = exhaustion_points(taxable=facts.cash.taxable_available,
                                         traditional=facts.cash.traditional_available, roth=facts.cash.roth_available,
                                         mandatory=facts.cash.mandatory, headroom=facts.cash.headroom,
                                         order=facts.cash.order)
            for edge in (low, high):
                self.assertTrue(is_legal(edge, mandatory=facts.allocation.mandatory, capacity=facts.allocation.capacity,
                                         exhaustion=measured,
                                         quote=lambda draw: float(quote_cash(facts, draw, convert).margin),
                                         threshold=threshold(facts)), edge)
            legal = legal_set(mandatory=facts.allocation.mandatory, capacity=facts.allocation.capacity,
                              jumps=[Edge((low + high) / 2)], window=(low, low))
            self.assertIn(low, legal)
            self.assertIn(high, legal)
        REPORT.extend([
            *(f'{count} {name}' for name, count in sorted(found.counted.items())),
            f'declared jumps reached on an inventory knot, by rule: {dict(sorted(found.reached.items()))}',
            f'{sum(found.flat.values())} declared jumps with no step in the margin, by rule: {dict(found.flat)}; '
            f'by rule and household: {no_step_named(found)[0]} (digest {no_step_named(found)[1][:12]})',
            f'{len(found.legal_edges) * 2} edge cents judged legal from the quote',
            f'oracle cutoffs fencing the upper edge cent of each stepped end, by rule: {dict(sorted(fences.items()))}',
            f'stepped ends a planted oracle cutoff defect fences wrongly or not at all: {planted}',
            f'{len(found.undefined)} owner-share jumps declared where the AGI is within a dollar of zero (not matched): '
            + '; '.join(found.undefined),
            f'{len(found.unread)} piece ends where a listed rule was not read (no knot-crossing check): '
            + '; '.join(found.unread),
        ])

    def test_planted_defects_are_caught(self) -> None:
        """A knot left out, a knot added inside a piece, and a declared jump forgotten by the cent check."""
        oregon = [year for year in schedule_cases.all_years() if inventory.state_quote(year.tax) == 'Oregon']

        def without_cutoff(facts: QuoteFacts) -> tuple[inventory.InventoryJump, ...]:
            """Leave out the Oregon exemption credit cutoff."""
            return tuple(jump for jump in inventory.jump_inventory(facts) if jump.rule != 'OregonExemptionCutoff')

        def with_extra_knot(facts: QuoteFacts) -> tuple[inventory.InventoryJump, ...]:
            """Add an exemption cutoff a quarter of the way up each year's AGI range."""
            listed = inventory.jump_inventory(facts)
            low, high = (quote_cash(facts, draw, False).federal_agi
                         for draw in (facts.allocation.mandatory, facts.allocation.capacity))
            extra = replace(next(jump for jump in listed if jump.rule == 'OregonExemptionCutoff'),
                            knot=low + (high - low) / 4)
            return (*listed, extra)

        self.assertTrue(two_way(oregon, without_cutoff, cents=False).unlisted)
        self.assertTrue(two_way(oregon, with_extra_knot, cents=False).crossed)
        found, measures = TwoWay(), inventory.Measures()
        for year in oregon:
            facts = year.facts
            pieces = inventory.walk(facts, False, measures, schedule_cases.tolerance(facts))
            stepped = [piece for piece in pieces if piece.stepped]
            if not stepped:
                continue
            forgotten = tuple(replace(piece, declared=()) if piece is stepped[0] else piece for piece in pieces)
            _windows(found, year.household, facts, False, [piece.end for piece in forgotten if piece.declared],
                     _Fixed(stepped[0].end))
        self.assertTrue(found.unexplained)

    def test_a_stepped_end_with_no_declared_jump_is_caught_at_every_end(self) -> None:
        """A walk whose one stepped end has its declared jumps emptied is reported, with no window to find it."""
        def walked(year: schedule_cases.Year) -> tuple[inventory.Piece, ...]:
            """Walk the year's pass without a conversion."""
            return inventory.walk(year.facts, False, inventory.Measures(), schedule_cases.tolerance(year.facts))
        year, pieces = next((year, pieces) for year in schedule_cases.all_years()
                            if inventory.state_quote(year.tax) == 'Oregon' for pieces in [walked(year)]
                            if any(piece.stepped and piece.declared for piece in pieces))
        facts = year.facts
        stepped = [piece for piece in pieces if piece.stepped and piece.declared]
        found = TwoWay()
        check_pass(found, 'clean', facts, False, pieces, inventory.jump_inventory(facts), random.Random(SEED), cents=False)
        self.assertEqual(found.unexplained, [])
        forgotten = tuple(replace(piece, declared=()) if piece is stepped[0] else piece for piece in pieces)
        check_pass(found, 'planted', facts, False, forgotten, inventory.jump_inventory(facts), random.Random(SEED),
                   cents=False)
        self.assertEqual(found.unexplained, [f'planted: the margin steps by {stepped[0].step!r} at the piece end '
                                             f'{stepped[0].end!r}, where the walk declares no jump'])


class MeasureDirectionTests(TestCase):
    """J5's owner turn: the direction of a jump's measure at its knot, read from the walk's pieces."""

    def test_the_direction_is_read_over_the_piece_then_the_next(self) -> None:
        """A falling piece, a level piece before a rising one, and two level pieces (no direction)."""
        jump = inventory.InventoryJump('Fictional', 'measure', 87.5, 'right', True, True, 'fictional law')

        def piece(first: float, last: float) -> inventory.Piece:
            """A piece whose measure runs from ``first`` to ``last``."""
            return inventory.Piece(0.0, 1.0, {'Fictional': (first,)}, {'Fictional': (last,)}, ('Fictional',), True, 5.0)
        self.assertIs(rising((piece(90.0, 87.5), piece(87.5, 85.0)), jump), False)
        self.assertIs(rising((piece(80.0, 87.5),), jump), True)
        self.assertIs(rising((piece(87.5, 87.5), piece(87.5, 90.0)), jump), True)
        self.assertIsNone(rising((piece(87.5, 87.5), piece(87.5, 87.5)), jump))
        self.assertEqual(draw_owner(jump.owner, rising=False), 'left')


class SideBeforeTests(TestCase):
    """E3: a state measure is read on the piece before only for a ratio's denominator just before a split knot."""

    def test_the_piece_before_is_read_only_just_before_a_split_knot(self) -> None:
        """A denominator refusal just ahead of a knot reads the piece before, counting every rule read there.

        The same refusal far from a knot, and any other refusal just ahead of one, are raised.
        """

        class Refusing:
            """Measures whose piece after every draw needs review; the piece before reads two rules."""

            def __init__(self, reason: str = 'a ratio needs a positive denominator.') -> None:
                """Keep the reason the piece after is refused."""
                self.reason = reason

            @contextmanager
            def active(self) -> Iterator[Refusing]:
                """Record nothing."""
                yield self

            def at(self, facts: Any, draw: float, convert: bool,
                   side: int = 1) -> tuple[None, dict[str, tuple[float, ...]]]:
                """Refuse the piece after; give the piece before's measures."""
                if side == 1:
                    raise schedule.NeedsReview(f'Fictional: {self.reason}')
                return None, {'Fictional': (0.5,), 'Other': (7.0,)}
        facts: Any = SimpleNamespace(allocation=SimpleNamespace(), cash=None)
        knot = 2_600_000.0
        draw = 2_599_999.999998999  # 1.0012e-6 short of the knot: past one probe offset, within two (seed v4-10405)
        with mock.patch.object(inventory, 'split_knots', lambda allocation, convert: (knot,)):
            memo: dict[float, Any] = {}
            refusing: Any = Refusing()
            fictional = inventory._reader(facts, False, 'Fictional', 'fictional', refusing, memo)
            other = inventory._reader(facts, False, 'Other', 'other', refusing, memo)
            before = Counter(inventory.SIDE_BEFORE)
            priced: Any = SimpleNamespace(draw=draw)
            self.assertEqual((fictional(priced), other(priced), fictional(priced)), (0.5, 7.0, 0.5))
            self.assertEqual(inventory.SIDE_BEFORE - before, Counter({'Fictional': 1, 'Other': 1}))  # once per draw
            far: Any = SimpleNamespace(draw=2_599_999.999997)  # 3e-6 short: past two probe offsets
            with self.assertRaises(schedule.NeedsReview):
                fictional(far)
            cubic: Any = Refusing('a cubic term.')
            other_reason = inventory._reader(facts, False, 'Fictional', 'fictional', cubic, {})
            with self.assertRaises(schedule.NeedsReview):
                other_reason(priced)
        self.assertIn('2 (draw, rule) reads, Fictional 1, Other 1', inventory.side_before_line(before))
        inventory.SIDE_BEFORE.clear()
        inventory.SIDE_BEFORE.update(before)  # the fictional reads are not figures of the run


class _Fixed(random.Random):
    """A planted window generator: every window starts 100 cents before one draw."""

    def __init__(self, at: float) -> None:
        """Remember the draw."""
        super().__init__(0)
        self.at = at

    def randrange(self, start: int, stop: int | None = None, step: int = 1) -> int:  # type: ignore[override]
        """Return the cent 100 cents before the draw, within the range."""
        assert stop is not None
        return min(max(start, floor(self.at * 100) - 100), stop - 1)


class ExhaustionTests(TestCase):
    """J7."""

    def test_the_exhaustion_points_equal_the_allocation_s_by_hex(self) -> None:
        """Every recorded year with its Roth access by layer; a planted missing layer is caught."""
        compared = layers = caught = 0
        names = {'all': 'capacity'}
        for household in schedule_cases.names():
            access = inventory.roth_access(household)
            for year, layered in zip(schedule_cases.years(household), access, strict=True):
                cash = year.cash
                ours = exhaustion_points(taxable=cash.taxable_available, traditional=cash.traditional_available,
                                         roth=cash.roth_available, mandatory=cash.mandatory, headroom=cash.headroom,
                                         order=cash.order, access=layered)
                theirs = allocation.exhaustion(year.facts.allocation, layered)
                self.assertEqual(sorted((point.name, float(point.draw).hex()) for point in ours),
                                 sorted((names.get(point.account, point.account), float(point.draw).hex()) for point in theirs),
                                 (household, year.year))
                compared += len(ours)
                layers += len(layered)
                without = exhaustion_points(taxable=cash.taxable_available, traditional=cash.traditional_available,
                                            roth=cash.roth_available, mandatory=cash.mandatory, headroom=cash.headroom,
                                            order=cash.order)
                caught += sorted(point.draw for point in without) != sorted(point.draw for point in theirs)
        self.assertGreater(caught, 0, 'no year shows a planted set without the Roth layers differing')
        REPORT.append(f'{compared} exhaustion points equal by hex, {layers} of them Roth access layers; '
                      f'{caught} years where leaving the layers out is caught')
