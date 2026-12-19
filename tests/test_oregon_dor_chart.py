"""Hold the Oregon chart of unit OR-2 in Python, with no LibreOffice: whole-dollar bases, as the DoR prints them.

States: B1 (unit OR-1) priced the Oregon chart from exact cumulative bases (432.25 at the
Joint 9,100 floor); B2, this unit, prints them as whole dollars. The rule, found in step V0
against the Department of Revenue's printed charts: each band's tax on the year's floors is
rounded to the nearest dollar, a half up, and a base is the sum of the rounded taxes below it
(so each base is the base below plus that band's rounded tax). The tax then steps at a floor by
the rounding of the band below, which owns the floor (the chart's "not over").

Invariants (design ``design-oregon.md`` sections 3, 4 and 10):

- V0. The rule reproduces every whole-dollar chart the Department printed for 2024 to 2026:
  20 of 26 printed figures. The six it misses are the 2025 estimate's, printed to the nearest
  ten dollars on estimated floors; that is the named misfit of a planning assumption (lead
  ruling 2026-12-17). Each cumulative rounding misses more (18, 15 and 16).
- O1 for the chart: in 2026 the bases are 216 / 678 / 10,618 Single and 432 / 1,357 / 21,237
  Joint, and the steps at the floors are -0.125 / -0.375 / 0 and -0.25 / +0.25 / 0.
- O3 for the chart: over 1,001 typed rates and the years 2027 to 2105 the engine's bases equal
  the exact reference (``OregonDorIndexedForecast``): 0 mismatches.
- O4: at a tax index of 1 the quote equals the OR-ESTIMATE 2026 reference within 1e-9; in an
  indexed year it equals the exact DoR forecast within 1e-9.
- The workbook writes the same rule: table row 407 switches it on for Oregon only, nine year
  amounts hold the band roundings (guard, then a half up), and the bracket tax adds the
  roundings of the floors below the owner's income.
"""

from __future__ import annotations

import time
from fractions import Fraction
from hashlib import sha256
from math import floor
from unittest import TestCase
from unittest.mock import patch

import oregon_shared_quote as oregon_twin
import state_rules
import state_tax_table as table
from risk_engine import oregon_shared_quote as oregon
from risk_engine.facts import compound
from risk_engine.oregon_indexed_forecast import OregonDorIndexedForecast
from risk_engine.oregon_shared_quote import OregonAmounts, OregonYearFacts, amounts, price
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)

TOP = 125_000
RATES = tuple(Fraction(step) for step in ('.0475', '.0675', '.0875', '.099'))
# The saved sources of step V0 (downloaded 2026-12-18 with the owner's approval, kept outside the
# repository; law_verification.json rows 35 to 38) and the two already cited.
SOURCES = {
    'OR-ESTIMATE 2024': 'ab5ce7879644fff4273c466a8f5f2e0e6db896ccfa0ac421fdcc3f82b3bf046b',
    'OR-ESTIMATE 2025': '33959711c22665271135e4fd07f772227074558aa8728e955b3a74f043e38522',
    'OR-40 instructions 2024': '697d45e372fa352d1f4edd5e3299dc8a6b81c1b1ee91ba6217c0025489d8b1b7',
    'OR-40 instructions 2025': '4ee45bad719499e2b69977b0db15de75ed063ac631b151fdefe3db081fa1eaeb',
    'OR-ESTIMATE 2026': '6abb5d87494ce16da8f32b93b812bd95c830acb0763294b8e0bcff420bee96b1',
    'OR-17 2025 (final 2024 and 2025 floors)': '3ccfb6b46d9e221cefa0f3f867d0799bb53192005486b90446d9205f2b9cc7f6',
}
# Every chart figure the sources print, as read: (source, chart, Single floors, filers, kind, printed). A kind
# 'bases' prints the base at each of the three floors; 'return' prints the tax at 50,000 and the top base
# (Form OR-40 restarts the 8.75% band at 50,000 with a whole-dollar tax there).
PRINTED = (
    ('OR-ESTIMATE 2024', 'S', (4_300, 10_750), 1, 'bases', (204, 639, 10_636)),
    ('OR-ESTIMATE 2024', 'J', (4_300, 10_750), 2, 'bases', (409, 1_280, 21_274)),
    ('OR-40 instructions 2024', 'S', (4_300, 10_750), 1, 'return', (4_073, 10_636)),
    ('OR-40 instructions 2024', 'J', (4_300, 10_750), 2, 'return', (3_774, 21_274)),
    ('OR-ESTIMATE 2025', 'S', (4_400, 11_050), 1, 'bases', (210, 660, 10_630)),
    ('OR-ESTIMATE 2025', 'J', (4_400, 11_050), 2, 'bases', (420, 1_320, 21_260)),
    ('OR-40 instructions 2025', 'S', (4_400, 11_100), 1, 'return', (4_065, 10_627)),
    ('OR-40 instructions 2025', 'J', (4_400, 11_100), 2, 'return', (3_756, 21_256)),
    ('OR-ESTIMATE 2026', 'S', (4_550, 11_400), 1, 'bases', (216, 678, 10_618)),
    ('OR-ESTIMATE 2026', 'J', (4_550, 11_400), 2, 'bases', (432, 1_357, 21_237)),
)
# The named misfits of the rule: the 2025 estimate prints its bases to the nearest ten dollars.
MISFITS = [('OR-ESTIMATE 2025', 'S', 0, 210, 209), ('OR-ESTIMATE 2025', 'S', 1, 660, 658),
           ('OR-ESTIMATE 2025', 'S', 2, 10_630, 10_629), ('OR-ESTIMATE 2025', 'J', 0, 420, 418),
           ('OR-ESTIMATE 2025', 'J', 1, 1_320, 1_316), ('OR-ESTIMATE 2025', 'J', 2, 21_260, 21_257)]
YEARS = range(2027, 2106)
SWEEP = tuple(Fraction(step, 10_000) for step in range(1_001))


def year_amounts(floors: tuple[int, int]) -> OregonAmounts:
    """Return a year's amounts with the given Single floors; only the floors matter to the chart."""
    return OregonAmounts(2_900, 5_800, 260, floors, (8_750, 7_000, 5_250, 3_500, 1_750, 0))


def half_up(value: Fraction) -> int:
    """Round an exact amount to the nearest dollar, a half up."""
    return floor(value + Fraction(1, 2))


def cumulative(floors: tuple[int, int], filers: int, mode: str) -> tuple[int, int, int]:
    """Return the bases a cumulative convention gives: the exact tax at each floor, rounded once."""
    edges = (0, *(f * filers for f in floors), TOP * filers)
    bases, total = [], Fraction(0)
    for rate, low, high in zip(RATES, edges, edges[1:]):
        total += rate * (high - low)
        whole, rest = divmod(total, 1)
        up = rest > Fraction(1, 2) or rest == Fraction(1, 2) and (mode == 'up' or mode == 'even' and whole % 2 == 1)
        bases.append(int(whole) + int(up))
    return bases[0], bases[1], bases[2]


def predicted(bases: tuple[int, int, int], floors: tuple[int, int], filers: int, kind: str) -> tuple[int, ...]:
    """Return what a chart with these bases prints: its bases, or the return's tax at 50,000 and its top base."""
    if kind == 'bases':
        return bases
    at_50k = half_up(bases[1] + RATES[2] * (50_000 - floors[1] * filers))
    return at_50k, bases[2]


def misfits(rule: str) -> list[tuple[str, str, int, int, int]]:
    """List each printed figure a convention misses: (source, chart, place, printed, predicted)."""
    found = []
    for source, chart, floors, filers, kind, printed in PRINTED:
        bases = (oregon.chart_bases(year_amounts(floors), filers) if rule == 'band'
                 else cumulative(floors, filers, rule))
        found += [(source, chart, place, was, got)
                  for place, (was, got) in enumerate(zip(printed, predicted(bases, floors, filers, kind))) if was != got]
    return found


class V0Tests(TestCase):
    """Step V0: the chart rounding rule against every chart the Department printed for 2024 to 2026."""

    def test_the_rule_fits_every_whole_dollar_chart_and_names_its_misfit(self) -> None:
        """20 of 26 printed figures; the six misses are the 2025 estimate, printed to the nearest ten dollars."""
        printed = sum(len(row[-1]) for row in PRINTED)
        found = misfits('band')
        print(f'\nOregon V0: the chart rule fits {printed - len(found)} of {printed} printed figures; misfits {found}')
        self.assertEqual(printed, 26)
        self.assertEqual(found, MISFITS)

    def test_the_misfit_is_the_rule_to_the_nearest_ten_dollars(self) -> None:
        """On the estimate's own floors, the rule's bases rounded to tens are the printed 2025 estimate."""
        for source, chart, floors, filers, kind, printed in PRINTED:
            if source == 'OR-ESTIMATE 2025':
                bases = oregon.chart_bases(year_amounts(floors), filers)
                self.assertEqual(tuple(half_up(Fraction(base, 10)) * 10 for base in bases), printed)

    def test_each_cumulative_rounding_misses_more(self) -> None:
        """Rounding the exact cumulative tax once misses 18 (half up), 15 (half down) and 16 (half even) figures."""
        counts = {mode: len(misfits(mode)) for mode in ('up', 'down', 'even')}
        print(f'Oregon V0: cumulative rounding misses {counts} of 26')
        self.assertEqual(counts, {'up': 18, 'down': 15, 'even': 16})

    def test_the_return_restarts_the_8_75_band_within_half_a_dollar(self) -> None:
        """Form OR-40 prints a whole-dollar tax at 50,000; the rule's chart is there within 0.50 (named approximation)."""
        gaps = {}
        for source, chart, floors, filers, kind, printed in PRINTED:
            if kind == 'return':
                bases = oregon.chart_bases(year_amounts(floors), filers)
                exact = bases[1] + RATES[2] * (50_000 - floors[1] * filers)
                gaps[f'{source} {chart}'] = float(printed[0] - exact)
        print(f'\nOregon OR-40 tax at 50,000, printed less the rule\'s chart: {gaps}')
        self.assertEqual(gaps, {'OR-40 instructions 2024 S': -0.375, 'OR-40 instructions 2024 J': 0.25,
                                'OR-40 instructions 2025 S': 0.25, 'OR-40 instructions 2025 J': 0.5})

    def test_a_half_even_band_rounding_is_refused(self) -> None:
        """A half-even mutant prints 408, not 409, for the 2024 Joint lower base (8,600 x 4.75% = 408.50)."""
        def half_even(value: float) -> int:
            """Round a half to the even dollar, after the guard."""
            return round(value)
        with patch.object(oregon, '_nearest', half_even):
            self.assertIn(('OR-ESTIMATE 2024', 'J', 0, 409, 408), misfits('band'))

    def test_the_sources_are_named_by_hash(self) -> None:
        """Six documents, each by its sha256; the chart figures come from the four saved in V0 and OR-ESTIMATE 2026."""
        self.assertEqual({row[0] for row in PRINTED}, set(SOURCES) - {'OR-17 2025 (final 2024 and 2025 floors)'})
        self.assertTrue(all(len(digest) == 64 and int(digest, 16) >= 0 for digest in SOURCES.values()))


class ChartTests(TestCase):
    """The rule in the engine: the 2026 bases and steps, and the exact reference in every swept year."""

    def test_2026_bases_and_steps(self) -> None:
        """216 / 678 / 10,618 and 432 / 1,357 / 21,237; steps -0.125 / -0.375 / 0 and -0.25 / +0.25 / 0."""
        year = amounts(1.0)
        self.assertEqual(oregon.chart_bases(year, 1), (216, 678, 10_618))
        self.assertEqual(oregon.chart_bases(year, 2), (432, 1_357, 21_237))
        for filers, steps in ((1, (-0.125, -0.375, 0.0)), (2, (-0.25, 0.25, 0.0))):
            for got, want in zip(oregon.band_roundings(year, filers), steps, strict=True):
                self.assertAlmostEqual(got, want, delta=1e-9)

    def test_the_band_below_owns_the_floor(self) -> None:
        """At a floor the tax is the band below's; a cent above it, the next band's whole-dollar base."""
        year = amounts(1.0)
        for joint, floor_, base in ((False, 4_550, 216), (False, 11_400, 678), (True, 9_100, 432),
                                    (True, 22_800, 1_357)):
            filers = 2 if joint else 1
            at = oregon.chart_rounding(float(floor_), year, filers)
            above = oregon.chart_rounding(floor_ + 0.01, year, filers)
            exact_below = sum(float(rate) * (high - low) for rate, low, high in
                              zip(RATES, (0, *(f * filers for f in year.single_floors)),
                                  (*(f * filers for f in year.single_floors), TOP * filers)) if high <= floor_)
            with self.subTest(joint=joint, floor=floor_):
                self.assertAlmostEqual(exact_below + above, base, delta=1e-9)
                self.assertNotAlmostEqual(at, above, delta=1e-9)

    def test_every_swept_year_is_the_exact_reference(self) -> None:
        """1,001 typed rates x 79 years x Single and Joint: the engine's bases equal OregonDorIndexedForecast's."""
        started, compared, found = time.perf_counter(), 0, []
        for rate in SWEEP:
            exact, typed = Fraction(1), float(rate)
            for n, year in enumerate(YEARS, 1):
                exact *= 1 + rate
                engine = amounts(compound(1 + typed, n))
                reference = OregonDorIndexedForecast(year=year, tax_index=exact)
                for filers, chart in ((1, reference.single_chart), (2, reference.joint_chart)):
                    compared += 1
                    want = tuple(row[1] for row in chart[1:])
                    if oregon.chart_bases(engine, filers) != want:
                        found.append((f'{float(rate * 100):.2f}%', year, filers))
        elapsed = time.perf_counter() - started
        print(f'\nOregon chart sweep: {compared} charts, {len(found)} differ from the exact reference, {elapsed:.2f} s')
        self.assertEqual((compared, found), (1_001 * 79 * 2, []))


def facts(joint: bool, federal_agi: float, index: float = 1.0, year: int = 2026,
          federal_tax: float = 0.0) -> OregonYearFacts:
    """Return one fictional Oregon year, both owners 60, with no Social Security and no premium credit."""
    return OregonYearFacts(year=year, joint=joint, primary_age=60, spouse_age=60 if joint else 0, tax_index=index,
                           federal_agi=federal_agi, taxable_social_security=0.0, federal_tax=federal_tax,
                           premium_credit=0.0)


def reference(year: OregonYearFacts, exact: Fraction) -> float:
    """Price a year with the reference engine: OR-ESTIMATE 2026 at index 1, else the DoR forecast at the exact index.

    ``exact`` is the index the typed rate means (1.025, not the double nearest it), as O3 compares.
    """
    inputs = OregonIncomeInputs(
        federal_agi=year.federal_agi, federally_taxable_social_security=0.0,
        federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=year.federal_tax, allowable_aca_premium_credit=0.0),
        primary_age=year.primary_age, spouse_age=year.spouse_age if year.joint else None)
    status = 'MFJ' if year.joint else 'Single'
    if year.year == 2026:
        return estimate_oregon_income_tax(2026, status, inputs, basis=OregonIncomeBasis.OR_ESTIMATE_2026).income_tax
    forecast = OregonDorIndexedForecast(year=year.year, tax_index=exact)
    return estimate_oregon_income_tax(year.year, status, inputs, forecast=forecast).income_tax


class ReferenceTests(TestCase):
    """O4: the quote and the reference within float rounding, at index 1 and in indexed years."""

    def test_the_quote_is_the_reference_at_every_floor(self) -> None:
        """Every floor and a cent each side, band midpoints, cap tiers and the credit cutoff; 2026, 2027 and 2060."""
        worst, compared = 0.0, 0
        for year_, index, exact in ((2026, 1.0, Fraction(1)), (2027, 1.025, Fraction('1.025')),
                                    (2060, compound(1.03, 34), Fraction('1.03') ** 34)):
            for joint in (False, True):
                filers = 2 if joint else 1
                year = amounts(index)
                deduction = year.joint_deduction if joint else year.single_deduction
                floors = (*(f * filers for f in year.single_floors), TOP * filers)
                taxable = {0.0, 1.0, *(edge + step for edge in floors for step in (-0.01, 0.0, 0.01)),
                           *((low + high) / 2 for low, high in zip((0, *floors), (*floors, 400_000 * filers)))}
                points = [facts(joint, amount + deduction, index, year_) for amount in sorted(taxable)]
                points += [facts(joint, limit * filers + step, index, year_, 30_000.0)
                           for limit in (*oregon.CAP_TIERS, 100_000) for step in (-0.01, 0.0, 0.01)]
                for point in points:
                    with self.subTest(year=year_, joint=joint, agi=point.federal_agi):
                        gap = abs(price(point).income_tax - reference(point, exact))
                        self.assertLessEqual(gap, 1e-9)
                        worst, compared = max(worst, gap), compared + 1
        print(f'\nOregon O4 with the chart: {compared} points, largest gap to the reference {worst!r}')


def resolve(key: str) -> str:
    """Resolve a candidate or projection key to a parenthesized stand-in reference."""
    return f'(P!{key}9)'


class FormulaTests(TestCase):
    """The rule in the formulas the workbook is written with, read as text: no LibreOffice, no Excel."""

    def test_row_407_switches_the_rule_on_for_oregon_only(self) -> None:
        """Row 407, appended after the guard row: Oregon 1, every other state 0."""
        self.assertEqual(table.row_numbers()[table.CHART_ROUNDED], 407)
        row = next(row for row in table.rows() if row.name == table.CHART_ROUNDED)
        self.assertEqual({state: row.value(state) for state in table.STATE_COLUMNS},
                         {state: int(state == 'OR') for state in table.STATE_COLUMNS})

    def test_each_band_rounding_reads_the_switch_and_the_guard_and_rounds_a_half_up(self) -> None:
        """Nine year amounts, appended after the others: IF(switch=1,ROUNDDOWN(w+guard+1/2,0)-w,0)."""
        names = [f'{state_rules.BAND_ROUNDING} {n}' for n in range(2, table.BRACKETS + 1)]
        self.assertEqual(list(state_rules.AMOUNTS[-len(names):]), names)
        y = state_rules.YearAmounts('Y', 10)
        for col in (state_rules.column(), state_rules.column(table.STATE_COLUMNS['OR']), state_rules.selected_by('$Z$1')):
            written = state_rules.year_amounts(resolve, '(P!F9)="Single"', col, y)
            for n, name in enumerate(names, 2):
                with self.subTest(column=col.letter if col.index is None else col.index, amount=name):
                    formula = written[name]
                    tax = f'{y(state_rules.JOINT)}*{col(f"Bracket rate {n - 1}")}*('
                    self.assertTrue(formula.startswith(f'IF({col(table.CHART_ROUNDED)}=1,ROUNDDOWN({tax}'))
                    self.assertIn(f'+{col(table.GUARD)}+1/2,0)-{tax}', formula)
                    self.assertTrue(formula.endswith(',0)'))

    def test_the_bracket_tax_adds_the_roundings_below_the_owner(self) -> None:
        """The bracket tax reads the nine roundings once, against the floors capped at the top floor."""
        y = state_rules.YearAmounts('Y', 10)
        col = state_rules.column()
        text = state_rules.bracket_tax(resolve, col, y, '(P!ZZ9)')
        span = y.span(f'{state_rules.BAND_ROUNDING} 2', f'{state_rules.BAND_ROUNDING} {table.BRACKETS}')
        self.assertEqual(text.count(span), 1)
        self.assertTrue(text.endswith(f'*{span})'))

    def test_the_legacy_twin_rounds_each_band_after_the_guard(self) -> None:
        """Three band roundings, ROUNDDOWN(w+1E-09+1/2,0)-w, each counted above its floor."""
        text = oregon_twin.quote_fields(resolve, '(P!F9)="Single"')['AT']
        self.assertEqual(text.count('+1E-09+1/2,0)-'), 3)


class InventoryTests(TestCase):
    """The chart's floors are jumps of the year: counted and pinned at 2.5% for 2026 to 2105."""

    def test_the_steps_of_every_year_at_2_5_percent_are_pinned(self) -> None:
        """Per year and filing: how many of the three floors step, and a digest of every step to the micro-dollar."""
        lines, stepping = [], 0
        for n, year_ in enumerate(range(2026, 2106)):
            year = amounts(compound(1.025, n))
            for filers in (1, 2):
                steps = oregon.band_roundings(year, filers)
                stepping += sum(abs(step) > 1e-6 for step in steps)
                lines.append(f'{year_} {filers} ' + ' '.join(f'{step:+.6f}' for step in steps))
        digest = sha256('\n'.join(lines).encode()).hexdigest()
        print(f'\nOregon chart steps at 2.5%, 2026 to 2105: {stepping} of {len(lines) * 3} floors step; '
              f'digest {digest[:12]}')
        self.assertEqual((len(lines), stepping, digest[:12]), (160, STEPPING, STEP_DIGEST))


# Pinned by InventoryTests, printed by it.
STEPPING = 367
STEP_DIGEST = '7fafa5be98d6'
