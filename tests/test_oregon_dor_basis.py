"""Hold the Oregon Department of Revenue basis (unit OR-1) in Python, with no LibreOffice.

States: B0 priced Oregon from the statutory base amounts at an assumed 2026 CPI of 319.2
(the Legislative Revenue Office figures, 5,820 and 263); B1, this unit, prices every indexed
Oregon amount from the Department of Revenue's estimated 2026 figure (OR-ESTIMATE 2026 p.3).

Invariants (design ``design-oregon.md`` section 3):

- O1 One anchor. In 2026 (tax index 1) the Joint deduction is 5,800, the Single 2,900, the
  credit 260 a filer, the Single floors 4,550 / 11,400 / 125,000 (Joint doubled) and the caps
  8,750 / 7,000 / 5,250 / 3,500 / 1,750 / 0, as integers, in the quote and the schedules.
- O2 One rounding, one order: ``m * floor((A * F + g) / m)`` down, ``floor((A * F + g) + 1/2)``
  for the credit (a half rounds up; ORS 316.085(3)(b) names no tie rule), g = 1e-9.
- O3 Decimal intent. For typed inflation 0.00% to 10.00% in 0.01% steps and years 2027 to
  2105, every indexed amount equals the exact decimal oracle: 0 mismatches with the guard.
- O4 DoR reference identity. At tax index 1 the shared quote and ``oregon_tax`` on the
  OR-ESTIMATE 2026 basis agreed within 0.50 after OR-1, the rounding of the chart bases; since
  OR-2 prints whole-dollar bases they agree within 1e-9 (``test_oregon_dor_chart`` holds the
  chart itself).
- O9 No LRO or CPI on the pricing path, by name, with the named exclusions counted.
- The hand-priced H3 and E8 requests (A8 superseded by the owner on 2026-12-17): 733 and 64.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
import time
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from math import floor
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import audit_cases
import oregon_shared_quote as oregon_twin
import schedule_cases
import state_rules
import state_tax_table as table
from risk_engine import oregon_shared_quote as oregon
from risk_engine.facts import compound
from risk_engine.oregon_shared_quote import OregonYearFacts, amounts, price
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)
from state_policy import OREGON_SHARED_POLICY

ROOT = Path(__file__).resolve().parents[1]
TOP = 125_000
# The ten indexed amounts of O3: (name, 2026 anchor, multiple, mode), mode 'down', 'nearest' or 'floor' (never below
# the anchor, capped at the top floor). The zero cap is left out: it stays 0.
AMOUNTS = (('joint deduction', 5_800, 5, 'down'), ('single deduction', 2_900, 5, 'down'),
           ('credit', 260, 1, 'nearest'), ('lower floor', 4_550, 50, 'floor'), ('middle floor', 11_400, 50, 'floor'),
           *((f'cap {n}', cap, 50, 'down') for n, cap in enumerate((8_750, 7_000, 5_250, 3_500, 1_750), 1)))
RATES = tuple(Fraction(step, 10_000) for step in range(1_001))
YEARS = range(2027, 2106)
PRICING = ('tools/risk_engine/oregon_shared_quote.py', 'tools/risk_engine/state_schedules.py', 'tools/state_tax_table.py',
           'tools/state_rules.py', 'tools/oregon_shared_quote.py')
BANNED = ('BRACKET_FACTOR', 'CAP_FACTOR', 'CPI_2026', '_BRACKET_BASE_CPI', '_STANDARD_BASE_CPI', '_EXEMPTION_BASE_CPI',
          '_FEDERAL_CAP_BASE_CPI', 'LEGISLATIVE_REVENUE_2026', '_SINGLE_LOWER', '_SINGLE_MIDDLE')
# Where the LRO basis survives, each named and counted: four by the design, and the test-side S4 engine of the movement.
EXCLUSIONS = {
    'tools/risk_engine/oregon_tax.py': 'LEGISLATIVE_REVENUE_2026',
    'tools/risk_engine/oregon_indexed_forecast.py': '_STANDARD_BASE_CPI',
    'tests/reference/cash.py': "'lro'",
    'tests/reference/law.json': 'or.lro.standard_deduction.mfj',
    'tests/or1_undone.py': 'CPI_2026',
}


def engine_amount(name: str, index: float) -> int:
    """Return one of the ten amounts as the engine indexes it."""
    year = amounts(index)
    found = {'joint deduction': year.joint_deduction, 'single deduction': year.single_deduction,
             'credit': year.exemption_credit, 'lower floor': year.single_floors[0],
             'middle floor': year.single_floors[1], **{f'cap {n}': year.caps[n - 1] for n in range(1, 6)}}
    return found[name]


def exact_amount(anchor: int, multiple: int, mode: str, index: Fraction) -> int:
    """Return an amount the way the typed rate means it: exact arithmetic, the statute's rounding, a half up."""
    if mode == 'nearest':
        return floor(anchor * index + Fraction(1, 2))
    if mode == 'floor':
        return min(floor(anchor * max(Fraction(1), index) / multiple) * multiple, TOP)
    return floor(anchor * index / multiple) * multiple


def mismatches() -> tuple[list[tuple[str, int, str, int, int]], int]:
    """Compare every amount of the sweep with the exact oracle; return the mismatches and the amounts compared."""
    found, compared = [], 0
    for rate in RATES:
        exact, typed = Fraction(1), float(rate)
        for n, year in enumerate(YEARS, 1):
            exact *= 1 + rate
            index = compound(1 + typed, n)
            for name, anchor, multiple, mode in AMOUNTS:
                expected, got = exact_amount(anchor, multiple, mode, exact), engine_amount(name, index)
                compared += 1
                if got != expected:
                    found.append((f'{float(rate * 100):.2f}%', year, name, got, expected))
    return found, compared


def facts(joint: bool, ages: tuple[int, int], federal_agi: float, federal_tax: float = 0.0,
          index: float = 1.0, year: int = 2026) -> OregonYearFacts:
    """Return one fictional Oregon year with no Social Security and no premium credit."""
    return OregonYearFacts(year=year, joint=joint, primary_age=ages[0], spouse_age=ages[1] if joint else 0,
                           tax_index=index, federal_agi=federal_agi, taxable_social_security=0.0,
                           federal_tax=federal_tax, premium_credit=0.0)


def reference_tax(year: OregonYearFacts) -> float:
    """Price a 2026 year with the reference engine on the OR-ESTIMATE 2026 basis."""
    inputs = OregonIncomeInputs(
        federal_agi=year.federal_agi, federally_taxable_social_security=year.taxable_social_security,
        federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=year.federal_tax,
                                           allowable_aca_premium_credit=year.premium_credit),
        primary_age=year.primary_age, spouse_age=year.spouse_age if year.joint else None)
    return estimate_oregon_income_tax(2026, 'MFJ' if year.joint else 'Single', inputs,
                                      basis=OregonIncomeBasis.OR_ESTIMATE_2026).income_tax


class AnchorTests(TestCase):
    """O1 and O2."""

    def test_2026_is_the_department_of_revenue_estimate(self) -> None:
        """At index 1 every amount is the printed figure, an integer; the quote's deduction adds the age additions."""
        year = amounts(1.0)
        self.assertEqual((year.single_deduction, year.joint_deduction, year.exemption_credit, year.single_floors,
                          year.caps), (2_900, 5_800, 260, (4_550, 11_400), (8_750, 7_000, 5_250, 3_500, 1_750, 0)))
        for value in (year.single_deduction, year.joint_deduction, year.exemption_credit, *year.single_floors,
                      *year.caps):
            self.assertIs(type(value), int)
        for joint, ages, deduction in ((False, (64, 0), 2_900), (False, (65, 0), 4_100), (True, (64, 64), 5_800),
                                       (True, (65, 64), 6_800), (True, (65, 70), 7_800)):
            with self.subTest(joint=joint, ages=ages):
                quote = price(facts(joint, ages, 100_000.0))
                self.assertEqual(quote.standard_deduction, deduction)
        self.assertEqual(price(facts(True, (60, 60), 150_000.0)).exemption_credit, 520)
        self.assertEqual(price(facts(False, (60, 0), 60_000.0)).exemption_credit, 260)

    def test_each_amount_rounds_after_the_guard_in_one_order(self) -> None:
        """O2 at the knife edges of 2.5% in 2027 and 2028: 5,945, 2,970, 267, 4,650, 11,650 and 6,090."""
        year, later = amounts(compound(1.025, 1)), amounts(compound(1.025, 2))
        self.assertEqual(5_800 * 1.025, 5_944.999999999999)
        self.assertEqual((year.joint_deduction, year.single_deduction, year.exemption_credit, year.single_floors),
                         (5_945, 2_970, 267, (4_650, 11_650)))
        self.assertEqual(later.joint_deduction, 6_090)
        with patch.object(oregon, 'INDEX_GUARD', 0.0):
            self.assertEqual(amounts(compound(1.025, 1)).joint_deduction, 5_940, 'the guard is what makes it 5,945')

    def test_the_credit_tie_rounds_half_up(self) -> None:
        """260 x 1.025 = 266.5 exactly: the planner gives 267; a half-even rounding with no guard (266) is refused.

        The guard alone would also carry a half-even rounding past the tie, so the mutant drops both.
        """
        self.assertEqual(Fraction(260) * Fraction('1.025'), Fraction(533, 2))
        self.assertEqual(amounts(1.025).exemption_credit, 267)
        self.assertEqual(round(260 * 1.025), 266, 'Python round is half-even: the mutant this test refuses')
        with patch.object(oregon, '_nearest', round):
            self.assertEqual(amounts(1.025).exemption_credit, 266)

    def test_floors_never_fall_below_2026_and_stop_at_the_top(self) -> None:
        """A deflation year keeps 4,550 and 11,400; a large index stops at 125,000 a filer."""
        self.assertEqual(amounts(0.97).single_floors, (4_550, 11_400))
        self.assertEqual(amounts(30.0).single_floors, (TOP, TOP))
        self.assertEqual(amounts(0.97).joint_deduction, 5_625)


def just_below(target: float, anchor: int, offset: float) -> tuple[float, float]:
    """Return an index whose product with ``anchor`` lies ``offset`` below ``target``, and that product."""
    index = (target - offset) / anchor
    return index, anchor * index


class OrderTests(TestCase):
    """O2's order, pinned by values where another order rounds differently.

    The O3 sweep has no point where moving the guard after the division, or dropping it from the
    credit, changes an amount, so these points are built for it: an amount 2e-9 (2e-8 for a
    multiple of 50) below a multiple, and a credit 5e-10 below a half. Each precondition is
    checked, so the point keeps telling the orders apart.
    """

    def test_the_guard_is_added_before_the_division(self) -> None:
        """``m * floor((v + g) / m)``, not ``m * floor(v / m + g)``: just below a multiple stays below it."""
        guard = oregon.INDEX_GUARD
        for name, anchor, target, offset, multiple in (('joint deduction', 5_800, 5_945, 2e-9, 5),
                                                       ('single deduction', 2_900, 2_970, 2e-9, 5),
                                                       ('lower floor', 4_550, 4_650, 2e-8, 50),
                                                       ('middle floor', 11_400, 11_650, 2e-8, 50),
                                                       ('cap 1', 8_750, 8_950, 2e-8, 50)):
            index, value = just_below(target, anchor, offset)
            with self.subTest(name=name):
                self.assertEqual(floor((value + guard) / multiple), target // multiple - 1, 'precondition')
                self.assertEqual(floor(value / multiple + guard), target // multiple, 'precondition')
                self.assertEqual(engine_amount(name, index), target - multiple)

    def test_the_credit_adds_the_guard_before_the_half(self) -> None:
        """``floor(v + g + 1/2)``: a credit 5e-10 below 266.5 is 267 with the guard and would be 266 without it."""
        index, value = just_below(266.5, 260, 5e-10)
        self.assertEqual(floor(value + .5), 266, 'precondition')
        self.assertEqual(floor(value + oregon.INDEX_GUARD + .5), 267, 'precondition')
        self.assertEqual(amounts(index).exemption_credit, 267)


# The year amounts each state's indexed parameters round (``state_rules._rounded``), by indexing group.
ROUNDED = {**{f'{state_rules.FLOOR} {n}': 'brackets' for n in range(2, table.BRACKETS + 1)},
           state_rules.STANDARD: 'standard deduction', state_rules.UNIT: 'exemption credit',
           state_rules.START: 'credit phase-out',
           **{f'{state_rules.CAP} {n}': 'federal tax subtraction caps' for n in range(1, table.TIERS + 1)}}


def resolve(key: str) -> str:
    """Resolve a candidate or projection key to a parenthesized stand-in reference."""
    return f'(P!{key}9)'


class GuardFormulaTests(TestCase):
    """The guard in the formulas the workbook is written with, read as text: no LibreOffice, no Excel.

    Calc's FLOOR snaps a product to 15 digits, so a Calc run may not see a dropped guard; Excel
    and VBA have no such snap, and K-4 ports this order. These tests hold the order in the text.
    """

    def test_the_guard_row_is_406_and_only_oregon_has_one(self) -> None:
        """Row 406, appended after the last v1.7.0 row: Oregon one billionth of a dollar, every other state 0."""
        self.assertEqual(table.row_numbers()[table.GUARD], 406)
        row = next(row for row in table.rows() if row.name == table.GUARD)
        self.assertEqual({state: row.value(state) for state in table.STATE_COLUMNS},
                         {state: (oregon.INDEX_GUARD if state == 'OR' else 0) for state in table.STATE_COLUMNS})

    def test_every_indexed_year_amount_adds_the_guard_before_it_divides(self) -> None:
        """Each of the 20 rounded year amounts reads ``m*ROUNDDOWN((amount+guard)/m+(mode=1)/2,digits)``; no other does.

        Checked for the selected column, the Oregon column and a state picked by index (the dispatch build).
        """
        self.assertEqual(len(ROUNDED), (table.BRACKETS - 1) + 3 + table.TIERS)
        y = state_rules.YearAmounts('Y', 10)
        for col in (state_rules.column(), state_rules.column(table.STATE_COLUMNS['OR']), state_rules.selected_by('$Z$1')):
            written = state_rules.year_amounts(resolve, '(P!F9)="Single"', col, y)
            guard = col(table.GUARD)
            for name, formula in written.items():
                with self.subTest(column=col.letter if col.index is None else col.index, amount=name):
                    if name.startswith(state_rules.BAND_ROUNDING):
                        continue  # OR-2's band roundings read the guard too: test_oregon_dor_chart.FormulaTests
                    if name not in ROUNDED:
                        self.assertNotIn(guard, formula)
                        continue
                    group = ROUNDED[name]
                    multiple = f'MAX(1,{state_rules._setting(col, group, "multiple")})'
                    mode = state_rules._setting(col, group, 'mode')
                    self.assertEqual(formula.count(guard), 1)
                    self.assertIn(f'{multiple}*ROUNDDOWN((', formula)
                    self.assertIn(f'+{guard})/{multiple}+({mode}=1)/2,({mode}=0)*100)', formula)

    def test_the_legacy_twin_adds_the_guard_before_each_rounding(self) -> None:
        """The twin's deductions, cap, floors and credit each add 1E-09 before FLOOR or ROUNDDOWN rounds.

        Since OR-2 the chart's band roundings repeat the floors (10 more FLOORs) and round each band
        after the guard (3 more ROUNDDOWNs): 15 FLOORs and 4 ROUNDDOWNs in all.
        """
        guard = f'{oregon.INDEX_GUARD!r}'.upper()
        self.assertEqual(guard, '1E-09')
        text = ' '.join(oregon_twin.quote_fields(resolve, '(P!F9)="Single"').values())
        index = resolve('H')
        for rounding in (f'FLOOR(2900*{index}+1E-09,5)', f'FLOOR(5800*{index}+1E-09,5)',
                         f'FLOOR(INDEX({{8750,7000,5250,3500,1750,0}},1+', f'*{index}+1E-09,50)',
                         f'FLOOR(4550*MAX(1,{index})+1E-09,50)', f'FLOOR(11400*MAX(1,{index})+1E-09,50)',
                         f'ROUNDDOWN(260*{index}+1E-09+1/2,0)'):
            with self.subTest(rounding=rounding):
                self.assertIn(rounding, text)
        self.assertEqual(text.count('FLOOR('), text.count('+1E-09,'))
        self.assertEqual(text.count('ROUNDDOWN('), text.count('+1E-09+1/2,0)'))
        self.assertEqual((text.count('FLOOR('), text.count('ROUNDDOWN(')), (15, 4))


class DecimalIntentTests(TestCase):
    """O3: the sweep of 1,001 rates, 79 years and ten amounts."""

    def test_every_amount_is_the_exact_decimal_amount_with_the_guard(self) -> None:
        """Guarded: 0 mismatches in 790,790 amounts, in under 5 s. Unguarded: 2.50% 2027 Joint is among them."""
        started = time.perf_counter()
        found, compared = mismatches()
        elapsed = time.perf_counter() - started
        print(f'\nOregon O3 sweep: {compared} amounts, {len(found)} mismatches with the guard, {elapsed:.2f} s')
        self.assertEqual(compared, 1_001 * 79 * 10)
        self.assertEqual(found, [])
        self.assertLess(elapsed, 5 * 4, 'the sweep stays well inside a pull request run (design bound 5 s, x4 slack)')
        with patch.object(oregon, 'INDEX_GUARD', 0.0):
            unguarded, _ = mismatches()
        print(f'Oregon O3 sweep without the guard: {len(unguarded)} mismatches on this machine: {unguarded[:5]}')
        self.assertIn(('2.50%', 2027, 'joint deduction', 5_940, 5_945), unguarded)


class ReferenceTests(TestCase):
    """O4 at tax index 1: the shared quote and the OR-ESTIMATE 2026 reference within float rounding.

    After OR-1 the gap was the chart bases' rounding, 0.500000000001819 at a Single taxable income past
    11,400; OR-2 prints the bases as whole dollars, so only float order is left (bound 1e-9).
    """

    def test_the_quote_is_the_reference_within_float_rounding(self) -> None:
        """Every chart floor and a cent each side, every band's midpoint, the cap tiers and the credit cutoff."""
        worst, compared = 0.0, 0
        for joint in (False, True):
            filers = 2 if joint else 1
            deduction = 5_800 if joint else 2_900
            floors = (4_550 * filers, 11_400 * filers, TOP * filers)
            taxable = {0.0, 1.0, *(edge + step for edge in floors for step in (-0.01, 0.0, 0.01)),
                       *((low + high) / 2 for low, high in zip((0, *floors), (*floors, 400_000 * filers)))}
            points = [facts(joint, (60, 60), amount + deduction) for amount in sorted(taxable)]
            points += [facts(joint, (60, 60), limit * filers + step, 30_000.0)
                       for limit in (*oregon.CAP_TIERS, 100_000) for step in (-0.01, 0.0, 0.01)]
            for year in points:
                with self.subTest(joint=joint, agi=year.federal_agi, federal_tax=year.federal_tax):
                    gap = abs(price(year).income_tax - reference_tax(year))
                    self.assertLessEqual(gap, 1e-9)
                    worst, compared = max(worst, gap), compared + 1
        print(f'\nOregon O4: {compared} points at index 1, largest gap to the OR-ESTIMATE 2026 reference {worst!r}')


def load_law() -> object:
    """Load the reference law fixtures under a private name, as test_reference_tables does."""
    spec = importlib.util.spec_from_file_location('oregon_reference_law', ROOT / 'tests' / 'reference' / 'law.py')
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.load()


class SourceTableTests(TestCase):
    """The table the source writes holds the Department of Revenue fixtures (the saved v1.7.0 workbook does not).

    ``test_reference_tables`` compares the fixtures with the tracked release workbook, which this unit does not
    rebuild; its three open Oregon differences close when the release rebuilds it. This compares the same fixtures
    with the rows ``state_tax_table`` writes: the deduction, the credit and the cap equal the fixtures, the joint
    bounds are the Single floors doubled, and the joint chart bases equal the fixture once each band's tax is
    rounded to the dollar, as row 407 says (unit OR-2; 432.25 before it).
    """

    def test_the_source_rows_are_the_fixtures(self) -> None:
        """5,800, 260, 8,750, bounds 9,100 / 22,800 / 250,000, the four rates and chart bases 0, 432, 1,357, 21,237."""
        law = load_law()
        rows = {row.name: row.value('OR') for row in table.rows()}
        joint = rows['Joint bracket multiplier']
        self.assertEqual(Decimal(rows['Standard deduction, Joint']), law.value('or.standard_deduction.mfj'))
        self.assertEqual(Decimal(rows['Exemption credit per exemption']), law.value('or.exemption_credit'))
        self.assertEqual(Decimal(rows['Federal tax subtraction cap, Single 1']),
                         law.value('or.federal_tax_subtraction.cap.first_tier'))
        bounds = tuple(Decimal(rows[f'Bracket floor {n}']) * joint for n in (2, 3, 4))
        self.assertEqual(bounds, law.values('or.chart.upper_bounds.mfj'))
        rates = tuple(Decimal(repr(rows[f'Bracket rate {n}'])) for n in (1, 2, 3, 4))
        self.assertEqual(rates, law.values('or.chart.rates'))
        self.assertEqual(rows[table.CHART_ROUNDED], 1)
        bases, total = [Decimal(0)], Decimal(0)
        for lower, upper, rate in zip((Decimal(0), *bounds), bounds, rates):
            total += ((upper - lower) * rate).quantize(Decimal(1), ROUND_HALF_UP)
            bases.append(total)
        printed = law.values('or.chart.base_tax.mfj')
        differing = [(str(found.normalize()), str(chart)) for found, chart in zip(bases, printed) if found != chart]
        print(f'\nOregon source table against the fixtures: 6 compared, chart bases differing {differing}')
        self.assertEqual(differing, [])


LRO_SOURCE = 'https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf'
OR_ESTIMATE_SOURCE = 'https://www.oregon.gov/dor/forms/FormsPubs/publication-or-estimate_101-026_2026.pdf'


def policy_problems(before_or1: bool) -> list[str]:
    """Name what is wrong with the Oregon policy's version and source for the tracked workbook.

    Before OR-1 (no guard row) they stay as v1.7.0 saved them. After the rebuild the version is
    not v1 and the source is OR-ESTIMATE 2026.
    """
    version, source = OREGON_SHARED_POLICY.version, OREGON_SHARED_POLICY.income_source
    if before_or1:
        return [problem for problem, wrong in ((f'version {version} is not or-individual-v1', version != 'or-individual-v1'),
                                               (f'source {source} is not the LRO document', source != LRO_SOURCE)) if wrong]
    return [problem for problem, wrong in (('the version is still or-individual-v1', version == 'or-individual-v1'),
                                           (f'source {source} is not OR-ESTIMATE 2026', source != OR_ESTIMATE_SOURCE))
            if wrong]


class PricingPathTests(TestCase):
    """O9 by name, and the basis the policy names."""

    def test_no_pricer_names_an_lro_or_cpi_constant(self) -> None:
        """No module that prices Oregon or writes its table names a banned constant; each exclusion is counted."""
        for path in PRICING:
            names = {node.id for node in ast.walk(ast.parse((ROOT / path).read_text(encoding='utf-8')))
                     if isinstance(node, ast.Name)}
            names |= {alias.name for node in ast.walk(ast.parse((ROOT / path).read_text(encoding='utf-8')))
                      if isinstance(node, ast.ImportFrom) for alias in node.names}
            with self.subTest(path=path):
                self.assertEqual(names & set(BANNED), set())
        for path, name in EXCLUSIONS.items():
            with self.subTest(exclusion=path):
                self.assertIn(name, (ROOT / path).read_text(encoding='utf-8'))
        print(f'\nOregon O9: {len(PRICING)} pricing modules name no LRO or CPI constant; {len(EXCLUSIONS)} named '
              f'exclusions keep the LRO basis: {", ".join(EXCLUSIONS)}')
        self.assertEqual(len(EXCLUSIONS), 5)

    def test_the_policy_and_the_reference_default_name_the_department_of_revenue(self) -> None:
        """The table sources cite OR-ESTIMATE 2026; the reference's 2026 default basis is OR_ESTIMATE_2026.

        The policy's version and source stay as v1.7.0 saved them (or-individual-v1, the LRO document) while the
        tracked workbook predates OR-1: the saved workbook's record names the version and a saved plan's policy is
        compared whole. Once the tracked workbook has the guard row (the release rebuild), the version must move
        past v1, so a record priced on the LRO basis is refused as stale, and the source must be OR-ESTIMATE 2026.
        """
        self.assertEqual(policy_problems(audit_cases.priced_before_or1(audit_cases.WORKBOOK)), [])
        self.assertIn('OR: DoR estimated 2026 figure (OR-ESTIMATE 2026)', table._SOURCES['deductions'])
        inputs = OregonIncomeInputs(federal_agi=50_000.0, federally_taxable_social_security=0.0,
                                    federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=0.0,
                                                                       allowable_aca_premium_credit=0.0),
                                    primary_age=60)
        self.assertIs(estimate_oregon_income_tax(2026, 'Single', inputs).basis, OregonIncomeBasis.OR_ESTIMATE_2026)

    def test_the_tracked_workbook_is_replayed_on_its_own_oregon_amounts(self) -> None:
        """The tracked workbook predates OR-1 (no guard row), so the audit replay puts v1.7.0's Oregon amounts back.

        A freshly built workbook has the guard row and is replayed on the Department of Revenue basis. When the
        release rebuild adds the row to the tracked workbook, this test fails: remove it and the put-back with it.
        """
        self.assertTrue(audit_cases.priced_before_or1(audit_cases.WORKBOOK))
        with audit_cases.workbook_oregon_amounts(audit_cases.WORKBOOK):
            self.assertEqual(oregon.amounts(1.0).joint_deduction, 5_820)
        self.assertEqual(oregon.amounts(1.0).joint_deduction, 5_800)


class HandPricedRequestTests(TestCase):
    """The owner's A8 example figures on the DoR basis, before M1: 733 (other/oregon) and 64 (edge/oregon)."""

    def test_the_first_paying_whole_dollars_are_733_and_64(self) -> None:
        """The engine's first-year requests equal the reference's first paying whole dollar on the DoR basis."""
        for household, request in (('audit-other-oregon', 733.0), ('audit-edge-oregon', 64.0),
                                   ('audit-control-smaller', 733.0)):
            with self.subTest(household=household):
                year = schedule_cases.years(household)[0]
                self.assertEqual((year.year, year.result.requested_draw, year.result.lower_draw),
                                 (2027, request, request - 1))
