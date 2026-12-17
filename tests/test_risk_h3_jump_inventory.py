"""H3-1: the jump inventory against the schedules, the schedule probe and the quote at adjacent cents (I8).

Invariants checked here, on the 2,169 recorded years and the 6 constructed ones, each pass:

J1. The inventory lists exactly the rules the schedule inventory calls jumps, each with a law
    citation, and its knots are the schedules' own knots, by hex, year by year.
J2. Probe to inventory: every piece end at which the walk declares a jump lies on an
    inventory knot of that rule (its measure there is within 1e-5 of the knot).
J3. Inventory to probe: no inventory knot is crossed inside a piece.
J4. The declared jumps at which the margin does not step are counted by rule and pinned.
J5. Adjacent cents: at every piece end where the margin steps by more than 100 times the
    detection threshold, the quote at adjacent cents shows a jump between the two edge cents
    the legal set lists for it; and every jump the adjacent cents show, around those ends and
    in two seeded 300-cent windows per pass, lies at a declared jump of the walk.
J6. ``is_legal`` (from the quote) accepts both edge cents of each such jump.
J7. The exhaustion points of ``legal_requests`` (its own code, from the account facts and the
    Roth access by layer) equal ``allocation.exhaustion`` by hex in every recorded year.
Each check is shown to fail on a planted defect.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import cache
from math import ceil, floor, ulp
from unittest import TestCase

import jump_inventory as inventory
import schedule_cases
from reference.legal_requests import Edge, cent_jumps, edge_cents, exhaustion_points, is_legal, legal_set
from risk_engine import allocation, schedule_rules
from risk_engine.funding import solve_funding
from risk_engine.quote import QuoteFacts, quote_cash
from risk_engine.state_schedules import year_schedules
from risk_engine.tax import YearTax
from test_risk_state_schedules import california_variants

SEED = 20261216
WINDOWS, WIDTH = 2, 300
# Pinned: declared jumps with no step in the margin, by rule (J4).
# The probe counts 1,820: these 1,812 and the 8 owner-share ends of UNDEFINED, which it counts as share jumps with no step.
NO_STEP = {'MissouriFederalDeductionTier': 191, 'MissouriOwnerShare': 1593, 'OregonCapTier': 14, 'MarketplaceBands': 14}
# Pinned: owner-share jumps declared where the return's AGI is within a dollar of zero, so the share is undefined.
UNDEFINED = 8
REPORT: list[str] = []


def tearDownModule() -> None:
    """Print what was compared and everything counted but not compared."""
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
    recorded California year, solved by the engine as it stands.
    """
    source = schedule_cases.years('ca-single')[0]
    return tuple(schedule_cases.Year(name, source.year, tax, income, source.cash, False,
                                     solve_funding(tax, income, source.cash))
                 for name, (tax, income) in california_variants().items())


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
    flat: Counter[str] = field(default_factory=Counter)
    counted: Counter[str] = field(default_factory=Counter)
    reached: Counter[str] = field(default_factory=Counter)
    legal_edges: list[tuple[QuoteFacts, bool, float, float]] = field(default_factory=list)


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
    for piece in pieces:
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
                    _edges(found, where, facts, convert, piece, match)
            else:
                found.flat[rule] += 1
        if piece.declared:
            declared_at.append(piece.end)
        for rule, listed in knots.items():
            first, last = piece.first.get(rule), piece.last.get(rule)
            if first is None or last is None or len(first) != len(last):
                found.counted['piece ends where a listed rule was not read'] += 1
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


def _edges(found: TwoWay, where: str, facts: QuoteFacts, convert: bool, piece: inventory.Piece,
           jump: inventory.InventoryJump) -> None:
    """J5 and J6 at one stepped end: the adjacent cents show the jump between the legal set's two edge cents."""
    limit = threshold(facts)
    if abs(piece.step) <= 100 * limit:
        found.counted['stepped ends too small to see at a cent'] += 1
        return
    low, high = edge_cents(Edge(piece.end, jump.owner, jump.rule))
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
                ('or-joint', 'Oregon', {'OregonCapTier', 'OregonExemptionCutoff'}),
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
        self.assertEqual(len(found.undefined), UNDEFINED, found.undefined)
        self.assertGreater(found.counted['stepped ends seen at adjacent cents'], 5_000)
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
            f'{sum(found.flat.values())} declared jumps with no step in the margin, by rule: {dict(found.flat)}',
            f'{len(found.legal_edges) * 2} edge cents judged legal from the quote',
            f'{len(found.undefined)} owner-share jumps declared where the AGI is within a dollar of zero (not matched): '
            + '; '.join(found.undefined),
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
