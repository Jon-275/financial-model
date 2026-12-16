"""Sweep every recorded year: the local quote's value is the plain quote's, and no rule change is missed.

At 400 even draws from the mandatory amount to capacity, for each conversion pass, the piece's
value at the position equals the plain cash margin within the check tolerance, except where a
declared jump lies within the probe offset ahead. Second differences of the plain margin show
no bend that no piece end explains. Every rule name a trace notes is in the inventory, with
the kind and owner listed there. Years whose state schedules are not built yet are counted
and named, not passed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

import schedule_cases
from risk_engine import schedule_rules
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.missouri_editable_tax import MissouriAtParQuote
from risk_engine.owned_brokerage import BrokerageAmounts, BrokerageOwnership
from risk_engine.quote import post, quote, quote_cash, quote_facts
from risk_engine.quote_local import MEASURES, LocalQuote, _Measures, local_quote
from risk_engine.schedule import JUMP, T0, NeedsReview, Schedule
from risk_engine.tax import TaxInputs

DRAWS = 400
BACK = 0.01   # dollars before a position at which a jump just ahead of it is looked for
REPORT: list[str] = []


def tearDownModule() -> None:
    """Print what was compared, the largest gap, and everything counted but not compared."""
    print('\nschedule sweep: ' + '; '.join(REPORT))


def grid(low: float, high: float) -> list[float]:
    """Return 400 even draws from ``low`` to ``high`` inclusive, or the one draw when they are equal."""
    if high <= low:
        return [low]
    return [low + (high - low) * step / (DRAWS - 1) for step in range(DRAWS - 1)] + [high]


class SweepTests(TestCase):
    """The traced value, the bends of the plain margin and the rule names, on every year."""

    def test_the_piece_value_is_the_plain_margin_and_no_bend_is_unexplained(self) -> None:
        """All recorded years and the constructed ones, each pass, 400 draws."""
        counted: Counter[str] = Counter()
        explained: Counter[str] = Counter()
        noted: Counter[tuple[str, bool, str]] = Counter()
        worst: tuple[float, str] = (0.0, 'none')
        listed = {rule.name: rule for rule in schedule_rules.RULES}
        years = [*schedule_cases.all_years(), *schedule_cases.constructed()]
        with schedule_cases.Tracing() as tracing:
            for year in years:
                facts = year.facts
                tol = schedule_cases.tolerance(facts)
                a = facts.allocation
                draws = grid(a.mandatory, a.capacity)
                step = draws[1] - draws[0] if len(draws) > 1 else 0.0
                for convert in schedule_cases.passes(facts):
                    where = f'{year.household} {year.year} convert={convert}'
                    found: list[LocalQuote] = []
                    for pos in draws:
                        local = tracing.local(year, facts, pos, convert)
                        if local is None:
                            break
                        found.append(local)
                        self.assertEqual(local.value, float(quote_cash(facts, pos, convert).margin), where)
                        gap = abs(local.piece[0] - local.value)
                        if gap > worst[0]:
                            worst = (gap, f'{where} at {pos!r} (tolerance {tol:.3g})')
                        if gap > tol:
                            before = tracing.local(year, facts, pos - BACK, convert) if pos - BACK >= a.mandatory else None
                            jumps = [change for change in (before.changes if before else ())
                                     if change.jump and BACK - T0 <= change.distance <= BACK + 2 * T0]
                            self.assertTrue(jumps, f'{where} at {pos!r}: piece value {local.piece[0]!r} is not the '
                                                   f'plain margin {local.value!r} and no jump is declared there')
                            for change in jumps:
                                explained[f'{change.rule} ({change.owner}-owned)'] += 1
                        for change in local.changes:
                            noted[(change.rule, change.jump, change.owner)] += 1
                            self.assertGreater(change.distance, T0, where)
                        counted['local quotes compared with the plain margin'] += 1
                    if len(found) < len(draws):
                        counted['passes waiting for the state schedules'] += 1
                        continue
                    counted['passes swept'] += 1
                    for first, middle, last in zip(found, found[1:], found[2:]):
                        if first.distance <= 2 * step + T0:
                            counted['second differences with a piece end between (not compared)'] += 1
                            continue
                        bend = first.value - 2 * middle.value + last.value
                        self.assertAlmostEqual(bend, 2 * first.piece[2] * step * step, delta=4 * tol,
                                               msg=f'{where}: a bend of {bend!r} that no piece end explains')
                        counted['second differences compared'] += 1
            names = dict(tracing.names)
            waiting = dict(tracing.waiting)
            stand_in = tracing.stand_in
        self.assertGreater(counted['local quotes compared with the plain margin'], 300_000)
        self.assertEqual(set(names) - set(listed), set(), 'a trace noted a rule that the inventory does not list')
        for (name, jump, owner), count in noted.items():
            rule = listed[name]
            self.assertNotEqual(rule.kind, 'C', name)
            if jump:
                self.assertEqual((rule.kind, rule.owner), ('J', owner), name)
            else:
                self.assertIn(owner, ('', 'left', 'right'), name)
        silent = sorted(rule.name for rule in schedule_rules.FEDERAL_RULES if rule.kind != 'C' and rule.name not in names)
        REPORT.extend([
            f'{len(years)} years ({len(schedule_cases.constructed())} constructed)',
            *(f'{count} {name}' for name, count in sorted(counted.items())),
            f'largest gap {worst[0]:.3g} in {worst[1]}',
            f'passes waiting for the state schedules, by state quote: {waiting or "none"}',
            f'mismatches explained by a declared jump just ahead: {dict(explained) or "none"}',
            f'{len(names)} rule names noted, all listed',
            f'{len(silent)} listed federal rules never noted: {", ".join(silent) or "none"}',
            f'account draws from {"the test stand-in (the allocation unit is a shell here)" if stand_in else "allocation.local_draws"}',
        ])


class InventoryTests(TestCase):
    """The inventory is well formed and the register's entries are real."""

    def test_each_rule_is_listed_once_with_a_kind_and_an_owner_only_for_a_jump(self) -> None:
        """Names are unique; a jump names its owner; payroll is constant and nothing else is."""
        rules = schedule_rules.RULES
        self.assertEqual(rules, schedule_rules.FEDERAL_RULES + schedule_rules.STATE_RULES)
        self.assertEqual(len({rule.name for rule in rules}), len(rules))
        for rule in rules:
            self.assertIn(rule.kind, ('K', 'J', 'C'), rule.name)
            self.assertEqual(rule.owner in ('left', 'right'), rule.kind == 'J', rule.name)
        federal = Counter((rule.area, rule.kind) for rule in schedule_rules.FEDERAL_RULES)
        self.assertEqual(federal, {('Allocation', 'K'): 6, ('Federal', 'K'): 23, ('Payroll', 'C'): 2,
                                   ('Marketplace', 'J'): 3, ('Marketplace', 'K'): 2})
        measures = {rule.measure for rule in schedule_rules.FEDERAL_RULES if rule.kind != 'C'}
        self.assertEqual(measures - set(MEASURES), set())
        allocation = schedule_cases.allocation
        if not schedule_cases.allocation_is_a_shell():
            self.assertEqual(tuple(rule.name for rule in rules if rule.area == 'Allocation'),
                             (*allocation.ACCOUNT_RULES, *allocation.CONVERSION_RULES))
        REPORT.append(f'{len(schedule_rules.FEDERAL_RULES)} federal, payroll, Marketplace and allocation rules and '
                      f'{len(schedule_rules.STATE_RULES)} state rules listed')

    def test_the_register_names_five_cases(self) -> None:
        """Each exception is named once and says where, why and what happens."""
        register = schedule_rules.EXCEPTION_REGISTER
        self.assertEqual([entry.name for entry in register], [
            'Owned brokerage', 'Missouri at-par quote', 'Marketplace interior band',
            'California exemption credit steps', 'Degree above two or an undeclared measure'])
        for entry in register:
            self.assertTrue(entry.where and entry.why and entry.treatment, entry.name)
        REPORT.append(f'{len(register)} register entries: ' + ', '.join(entry.name for entry in register))

    def test_owned_brokerage_and_the_at_par_quote_need_review_and_price_as_before(self) -> None:
        """Register entries 1 and 2: the local quote refuses; the plain quote and the selector still price."""
        year = schedule_cases.years('texas-example')[0]
        filers = 1 if year.tax.filing_status == 'Single' else 2
        accounts = (BrokerageAmounts(Decimal('10.005'), Decimal('12.006')),
                    BrokerageAmounts(Decimal('9.995'), Decimal('3.998')))[:filers]
        owned = BrokerageOwnership(accounts, 1, filers)
        pool = owned.pool
        cash = FundingInputs(0, 10.005, 0, 0, float(pool.value), 0, 0, 0, 0, 0, float(pool.basis / pool.value), 0, 1,
                             False, opening_brokerage_basis=float(pool.basis), brokerage_ownership=owned)
        facts = quote_facts(year.tax, TaxInputs(0), cash)
        with self.assertRaisesRegex(NeedsReview, 'Owned brokerage'):
            local_quote(facts, 5.0, False)
        result = solve_funding(year.tax, TaxInputs(0), cash)
        self.assertEqual((result.status, Decimal(str(result.requested_draw))), ('Funded', Decimal('10.005')))
        self.assertEqual(post(quote(facts, result.requested_draw, False), result.lower_draw, result.status), result)

        at_cost = BrokerageOwnership(tuple(BrokerageAmounts(Decimal(10), Decimal(10)) for _ in range(filers)), 1, filers)
        fixed = MissouriAtParQuote(year.tax.evaluate(TaxInputs(0), 0.0, 0.0, 0.0), Decimal('1.00'), Decimal(5),
                                   Decimal('0.50'))
        par = replace(facts, ownership=at_cost, missouri_quote=fixed)
        with self.assertRaisesRegex(NeedsReview, 'Missouri at-par'):
            local_quote(par, 5.0, False)
        priced = quote(par, Decimal('5.00'), False)
        self.assertEqual((priced.exact_tax_due, priced.cash.tax, priced.state_income),
                         (Decimal('1.50'), Decimal('1.50'), (Decimal(5), Decimal('0.50'))))

    def test_a_rising_marketplace_band_gives_a_curved_piece(self) -> None:
        """Register entry 3: inside an interior band the margin has a curvature term, and it is said so."""
        curved = straight = 0
        with schedule_cases.Tracing() as tracing:
            for year in (*schedule_cases.years('x-tx-single-aca'), *schedule_cases.constructed()):
                facts = year.facts
                if not facts.marketplace:
                    continue
                for pos in grid(facts.allocation.mandatory, facts.allocation.capacity)[::8]:
                    local = tracing.local(year, facts, pos, False)
                    assert local is not None
                    self.assertEqual(local.quadratic, local.piece[2] != 0.0)
                    curved += local.quadratic
                    straight += not local.quadratic
        self.assertGreater(curved, 0)
        self.assertGreater(straight, 0)
        REPORT.append(f'{curved} curved and {straight} straight pieces in Marketplace years')

    def test_the_california_steps_carry_a_period_once_the_state_unit_lists_them(self) -> None:
        """Register entry 4: the shape can carry repeating knots; the rule itself is the state unit's."""
        steps = Schedule('steps', 'federal_agi', (10.5, 2510.5), ((3.0, 0.0), (2.0, 0.0), (1.0, 0.0)),
                         ('right', 'right'), period=(10.5, 2500.0, 2))
        self.assertEqual((steps.period, steps.jumps()), ((10.5, 2500.0, 2), (True, True)))
        listed = [rule for rule in schedule_rules.STATE_RULES if rule.area == 'California' and rule.kind == 'J']
        if not schedule_rules.STATE_RULES:
            REPORT.append('California step rule not compared: the state unit lists no rule here yet')
            return
        self.assertEqual([(rule.measure, rule.owner) for rule in listed], [('federal_agi', 'right')])

    def test_an_undeclared_or_unfilled_measure_needs_review(self) -> None:
        """Register entry 5: a name outside the declared measures, or one read before it is filled, raises."""
        measures = _Measures()
        with self.assertRaisesRegex(NeedsReview, 'household_size'):
            measures.put('household_size', (1.0, 0.0, 0.0))
        with self.assertRaisesRegex(NeedsReview, 'federal_agi'):
            measures.need('federal_agi')
        self.assertEqual(measures.put('federal_agi', (1.0, 0.0, 0.0)), measures.need('federal_agi'))
        self.assertGreater(JUMP, 0.0)
