"""H3-2: gate CP2's remaining controls on the funding walk, each held to every cent of its domain.

Plan D.7 and gate CP2 ask for the $5 California, Oregon and Missouri sweeps of the v1.7.0 audit
(``probes.py`` of the audit evidence kit, at v1.7.0) and the combined Marketplace and Oregon case of
``docs/development/shared-oregon-benefit-funding-design.md``; and that every supported matrix
case resolves. All data is fictional.

States of one control: built from the frozen v1.7.0 tax tables of a recorded household (its
``Tax_Tables`` cells and state policy, as ``probes.py`` read them from the release workbook);
every whole cent of its domain priced; the walk's answer compared with the reference's legal
set, its jumps read from the cent sweep (``reference.legal_requests``), never from the walk.

Invariants:

G1. Each $5 sweep reproduces the v1.7.0 probe: the required spending it derives, the margins
    at $0, $2.99, $3.00, $3.01 and $5 to six places, and the first paying cent ($1.50, $1.51,
    $1.50) with its margin by hex. v1.7.0 posted these years Unfunded at $0 (the defect).
G2. On every cent of each sweep the walk equals the reference: Funded at $2 (A8), the request
    below $1, every sign change of the margin as listed; with the spending raised past the
    best margin, Unfunded at the reference's earliest best failed request.
G3. The combined case: at $25.00 Marketplace MAGI is $63,840, the credit $7,475.552 and Oregon
    taxable income $30,930; at $25.01 the credit ends and Oregon taxable income is
    $27,063.52778 (the federal tax subtraction rises at the same cent). At bills $0.50 above
    the design's two amounts (see G4), the first paying cent is $24.99 and the walk funds the
    edge cent $25.00; one cent more of bills and no cent pays, and the walk posts Unfunded at
    the best failed $25.00. Both equal the reference over every cent.
G4. The design's own figures do not reproduce, by a fixed amount per filing status: every
    margin it quotes is $0.50 below the engine's for Single and $0.25 above it for Joint. The
    offsets are pinned and printed (a named finding; the cause is not established here).
The sweeps and the combined case price Oregon on v1.7.0's Oregon amounts, the Legislative
Revenue Office figures its probes read (``or1_undone.undone``, entered for those two classes):
they reproduce v1.7.0's figures. Unit OR-1 moved the Oregon basis; its controls on the
Department of Revenue basis (733 and 64) are in ``test_oregon_dor_basis`` and
``test_risk_funding_direct``.

G5. Every supported matrix case resolves: the twelve state cases and the Texas example, base
    plan and each of their six price paths, end every year Funded or Unfunded, with no review.
"""

from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from functools import cache
from unittest import TestCase

import or1_undone
import python_baseline
import python_baseline_model
from reference.legal_requests import Edge, cent_jumps, first_legal, legal_set, pays
from risk_engine.funding import FundingInputs, solve_funding_counted
from risk_engine.quote import quote, quote_cash, quote_facts
from risk_engine.state_quote import SharedHousehold
from risk_engine.tax import TaxInputs, YearTax

REPORT: list[str] = []
# The v1.7.0 probe's lines (audit evidence kit, observed/probes.log): state, the recorded household whose
# frozen tables price it, ordinary income, derived spending, first paying cent, its margin, margins at 0, 299,
# 300, 301 and 500 cents.
SWEEPS = (
    ('CA', 'ca-joint', 529058.50, 379906.5, 150, 0.0020000000076834112,
     (-0.8785, 0.87663, -23.1175, -23.11163, -21.9435)),
    ('OR', 'or-joint', 199997.0, 160081.84, 151, 0.0031750000052852556,
     (-1.0425, 1.028075, 1.035, -524.958075, -523.58)),
    ('MO', 'mo-joint', 124997.0, 111144.95, 150, 0.0036770000024262117,
     (-1.246246, 1.245267, 1.2536, -22.46367, -20.806)),
)
PROBED = (0, 299, 300, 301, 500)
# The design's rows: household, filing, ages, ordinary income, gross benefits, bills, (draw, design margin)...
DESIGN_ROWS = (
    ('or-single', 'Single', (64, 0), 18975.0, 30000.0, 47544.01, ((25.01, -0.002563125), (25.02, 0.00487375))),
    ('or-joint', 'MFJ', (64, 62), 19975.0, 48000.0, 67751.11, ((25.01, -0.000675), (25.02, 0.00865))),
    ('or-single', 'Single', (64, 0), 74475.0, 30000.0, 90000.0, ((25.0, -3306.5),)),
)
DESIGN_OFFSET = {'Single': 0.5, 'MFJ': -0.25}
WITNESS = {'ordinary': 33815.0, 'benefits': 30000.0, 'marketplace': (10000.0, 14000.0, 15960.0),
           'design_bills': (65324.19, 65324.20)}
MATRIX = ('ca-single', 'ca-joint', 'fl-single', 'fl-joint', 'tx-single', 'tx-joint', 'ks-single', 'ks-joint',
          'or-single', 'or-joint', 'mo-single', 'mo-joint', 'texas-example')


def tearDownModule() -> None:
    """Print what each control found."""
    print('\nH3-2 gate controls: ' + '; '.join(REPORT))


@cache
def frozen_year(name: str, filing: str, ages: tuple[int, int]) -> YearTax:
    """Return 2027's tax rules from a recorded household's frozen v1.7.0 tables, with no inflation."""
    tables = python_baseline_model.model(python_baseline.read(name)).tables
    return tables.for_year(2027, 0.0, 1.0, filing, *ages)


def year(name: str, filing: str, ages: tuple[int, int], ordinary: float, benefits: float, bills: float,
         traditional: float, marketplace: tuple[float, float, float] = (0.0, 0.0, 0.0)
         ) -> tuple[YearTax, TaxInputs, FundingInputs]:
    """Return one control year: ordinary income and benefits, bills, and a traditional balance as the only draw."""
    household = SharedHousehold(wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0,
                                other_income=ordinary, account_owner=1, marketplace=marketplace)
    income = TaxInputs(ordinary, social_security=benefits, household=household)
    cash = FundingInputs(cash_income=ordinary + benefits, required_spending=bills, hsa_paid=0, opening_tax_payable=0,
                         taxable_available=0, traditional_available=traditional, roth_available=0, mandatory=0,
                         headroom=0, opening_traditional=traditional, basis_ratio=1, requested_conversion=0, order=1,
                         conversion_allowed=False, aca_actual=marketplace[0], aca_benchmark=marketplace[1],
                         aca_fpl=marketplace[2])
    return frozen_year(name, filing, ages), income, cash


def margins(tax: YearTax, income: TaxInputs, cash: FundingInputs, cents: int) -> list[float]:
    """Return the plain margin at every whole cent from 0 to ``cents``."""
    facts = quote_facts(tax, income, cash)
    return [float(quote_cash(facts, count / 100, False).margin) for count in range(cents + 1)]


def reference(tax: YearTax, income: TaxInputs, cash: FundingInputs) -> tuple[float, float, bool]:
    """Answer the year with the reference legal set over every cent, its jumps read from the cent sweep."""
    facts = quote_facts(tax, income, cash)
    capacity = float(facts.allocation.capacity)
    priced = lambda draw: float(quote_cash(facts, draw, False).margin)  # noqa: E731
    edges = [Edge((below + 0.5) / 100) for below, _, _ in cent_jumps(priced, 0, round(capacity * 100))]
    return first_legal(priced, legal_set(mandatory=0.0, capacity=capacity, jumps=edges))


def walked(tax: YearTax, income: TaxInputs, cash: FundingInputs) -> tuple[float, float, bool]:
    """Return the walk's posted request, the request below it and whether it pays."""
    result, passes = solve_funding_counted(tax, income, cash)
    assert sum(p.counters.bisection_steps + p.counters.cent_searches for p in passes) == 0
    return float(result.requested_draw), float(result.lower_draw), result.status == 'Funded'


class OnTheSavedOregonAmounts(TestCase):
    """Run a class's tests on v1.7.0's Oregon amounts, which the probes priced."""

    basis: ExitStack

    @classmethod
    def setUpClass(cls) -> None:
        """Put back the v1.7.0 Oregon amounts and drop every Oregon year built before."""
        cls.basis = ExitStack()
        cls.basis.enter_context(or1_undone.undone())
        frozen_year.cache_clear()

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the engine's Oregon amounts."""
        cls.basis.close()
        frozen_year.cache_clear()


def transitions(found: list[float]) -> list[int]:
    """Return each cent at which the margin changes between paying and failing."""
    return [count for count in range(1, len(found)) if pays(found[count]) != pays(found[count - 1])]


class FiveDollarSweepTests(OnTheSavedOregonAmounts):
    """G1 and G2: the $5 California, Oregon and Missouri sweeps of the v1.7.0 audit, every cent."""

    def test_each_sweep_reproduces_the_v170_probe(self) -> None:
        """Spending, probed margins and the first paying cent equal the probe's log; the walk funds $2."""
        for state, name, income, spending, first, first_margin, probed in SWEEPS:
            with self.subTest(state=state):
                tax, source, cash = year(name, 'MFJ', (66, 66), income, 0.0, 0.0, 5.0)
                grid = margins(tax, source, cash, 500)
                self.assertEqual(round((grid[0] + max(grid)) / 2, 2), spending)
                found = margins(tax, source, replace(cash, required_spending=spending), 500)
                self.assertEqual([round(found[count], 6) for count in PROBED], list(probed))
                paying = next(count for count, margin in enumerate(found) if margin >= 0)
                self.assertEqual((paying, found[paying].hex()), (first, first_margin.hex()))
                self.assertEqual(transitions(found), [first, 300 if state == 'CA' else 301])
                draw, lower, funded = walked(tax, source, replace(cash, required_spending=spending))
                self.assertEqual((draw, lower, funded), (2.0, 1.0, True))
                REPORT.append(f'{state} $5 sweep: first paying cent ${first / 100:.2f}, walk Funded $2 (v1.7.0 '
                              f'posted Unfunded at $0)')

    def test_each_sweep_equals_the_reference_over_every_cent(self) -> None:
        """Funded at the reference's first paying legal request; Unfunded at its earliest best failed one."""
        for state, name, income, spending, *_ in SWEEPS:
            tax, source, cash = year(name, 'MFJ', (66, 66), income, 0.0, spending, 5.0)
            best = max(margins(tax, source, cash, 500))
            for label, bills in (('funded', spending), ('unfunded', spending + best + 0.01)):
                with self.subTest(state=state, case=label):
                    shifted = replace(cash, required_spending=bills)
                    draw, _, funded = walked(tax, source, shifted)
                    expected = reference(tax, source, shifted)
                    self.assertEqual((draw.hex(), funded), (float(expected[0]).hex(), expected[2]))
                    self.assertEqual(funded, label == 'funded')


class CombinedCaseTests(OnTheSavedOregonAmounts):
    """G3 and G4: the Marketplace and Oregon crossing at $25.00 and $25.01, and the design's own figures."""

    def witness(self, bills: float) -> tuple[YearTax, TaxInputs, FundingInputs]:
        """Return the design's witness year: Single, 64, $100 traditional, the Marketplace amounts, these bills."""
        return year('or-single', 'Single', (64, 0), WITNESS['ordinary'], WITNESS['benefits'], bills, 100.0,
                    WITNESS['marketplace'])

    def test_the_crossing(self) -> None:
        """At $25.00: MAGI $63,840, credit $7,475.552, Oregon taxable $30,930; at $25.01: no credit, $27,063.52778."""
        facts = quote_facts(*self.witness(WITNESS['design_bills'][0]))
        at, after = quote(facts, 25.0, False), quote(facts, 25.01, False)
        self.assertEqual((at.cash.marketplace_magi, at.premium_credit, at.state_income[0]),
                         (63840.0, 7475.552, 30930.0))
        self.assertEqual((after.premium_credit, after.state_income[0]), (0.0, 27063.52778))
        self.assertGreater(after.tax.federal_ordinary, at.tax.federal_ordinary)

    def test_the_two_billing_amounts_fifty_cents_on(self) -> None:
        """First paying cent $24.99, the walk's edge $25.00; a cent more, Unfunded at $25.00; both by every cent."""
        low, high = (round(bills + DESIGN_OFFSET['Single'], 2) for bills in WITNESS['design_bills'])
        found = margins(*self.witness(low), 10_000)
        self.assertEqual(next(count for count, margin in enumerate(found) if pays(margin)), 2499)
        self.assertEqual(walked(*self.witness(low)), (25.0, 24.0, True))
        self.assertEqual(reference(*self.witness(low)), (25.0, found[2500], True))
        found = margins(*self.witness(high), 10_000)
        self.assertFalse(any(pays(margin) for margin in found))
        self.assertEqual(max(range(len(found)), key=lambda count: (found[count], -count)), 2500)
        draw, _, funded = walked(*self.witness(high))
        self.assertEqual((draw, funded), (25.0, False))
        self.assertEqual(reference(*self.witness(high))[::2], (25.0, False))
        REPORT.append(f'combined case: bills ${low:,.2f} fund the edge $25.00 (first paying cent $24.99); '
                      f'${high:,.2f} Unfunded at $25.00, both equal to every cent')

    def test_the_design_figures_are_off_by_a_fixed_amount(self) -> None:
        """Every margin the design quotes is the engine's less $0.50 (Single) or plus $0.25 (Joint): a named finding."""
        seen = Counter()
        for name, filing, ages, ordinary, benefits, bills, quoted in DESIGN_ROWS:
            facts = quote_facts(*year(name, filing, ages, ordinary, benefits, bills, 100.0))
            for draw, design in quoted:
                with self.subTest(filing=filing, ordinary=ordinary, draw=draw):
                    engine = float(quote_cash(facts, draw, False).margin)
                    self.assertAlmostEqual(engine - design, DESIGN_OFFSET[filing], places=9)
                    seen[filing] += 1
        self.assertEqual(seen, Counter({'Single': 3, 'MFJ': 2}))
        REPORT.append('the engine margins exceed the design figures by $0.50 (Single, 3 margins) and fall '
                      '$0.25 short of them (Joint, 2 margins); the crossing facts agree')


class MatrixResolvesTests(TestCase):
    """G5: the twelve state cases and the Texas example resolve, base plan and price paths, with no review."""

    def test_every_matrix_case_resolves(self) -> None:
        """Each year of each base plan and each of its six price paths is Funded or Unfunded."""
        import precision_moves
        import schedule_cases
        statuses: Counter[str] = Counter()
        paths = 0
        for name in MATRIX:
            with self.subTest(household=name):
                for row in schedule_cases.years(name):
                    statuses[row.result.status] += 1
                for _, path, _, _ in precision_moves.household_paths(name):
                    paths += 1
                    for row in path.years:
                        self.assertTrue(row.walk, f'{name} {row.year}')
                        statuses['Unfunded' if row.unfunded else 'Funded'] += 1
        self.assertEqual(set(statuses), {'Funded', 'Unfunded'})
        self.assertEqual(paths, 6 * len(MATRIX))
        REPORT.append(f'matrix: {len(MATRIX)} plans and {paths} price paths resolve: '
                      f'{statuses["Funded"]:,} years Funded, {statuses["Unfunded"]:,} Unfunded, none in review')

