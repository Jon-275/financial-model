"""Check the state schedules against the existing state tax, at many draws and at every jump.

Invariants:

- S1. At any draw, the tax read from a state's schedules equals the existing state tax within
  ``max(1e-9, 8 ulp of the year's scale)``. Checked at 400 draws a year and pass for every
  California, Kansas, Oregon and Missouri year in the frozen record, and on constructed
  quotes the record does not hold.
- S2. Every rule a schedule or switch names is in ``STATE_RULES`` with its measure, and a knot
  whose value jumps belongs to a rule declared a jump, on the side declared.
- S3. At a jump knot the schedules give the existing tax at the knot and one cent either
  side, and the existing tax itself jumps on the side that does not own the knot.
- S4. California's steps are evenly spaced and carry ``period``.
- S5. A state with no income tax is zero and adds nothing to a trace; what the schedules do
  not express raises ``NeedsReview``.
- S7. The schedules compute the brokerage income a sale leaves as the H2 rule writes it, the
  sale-zero amount times the share kept, in the state classes' order: California's taxable
  income and Kansas AGI reach the chart equal to the state classes' by hex, at every share.
- S6. The schedules refuse every request the state classes refuse, and more: every non-finite
  measure and every negative distribution or taxable Social Security, for every state that
  charges income tax, plus misplaced Kansas facts and years before a schedule starts. Of the
  42 constructed bad requests, the plain classes priced 22 that the schedules refuse
  (California 6, Kansas shared 5, Oregon 6, Missouri 5); each is named in
  ``NEW_REFUSALS``, a counted refusal change of stage S3. No priced request of any population,
  at either side of the switch, is one (``test_risk_state_gap`` prices them all). The rules no
  recorded household reaches are priced against the state classes at constructed points: by
  hex, but for Oregon, which is held to U2. A Missouri owner share at an exact half-percent
  tie takes the higher percent.
- S8. At one point the schedules are the return's own arithmetic, by hex: a chart band is read
  from its floor (``base + rate * (amount - floor)``); Missouri reads its 2027 chart on taxable
  income over the year's scale and splits a joint return as taxable x percent / 100, so the
  points within a few units in the last place of every scaled floor price as the state class
  does; a California formula credit is the return's formula, so a forecast table whose step
  or threshold is off whole dollars, or whose reduction is negative, still prices.

The tests in ``LocalValueTests`` need the schedule primitives, which unit P-3a builds on
another branch. They are skipped, with that reason, until the primitives exist.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import cast
from unittest import TestCase, skipUnless
from unittest.mock import patch

import python_baseline
import python_baseline_model
import state_gap
import state_plain
from risk_engine import annual, quote_local, schedule
from risk_engine.allocation import allocation_facts, plain_draws
from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.funding import FundingInputs, FundingResult, solve_funding
from risk_engine import state_schedules
from risk_engine.kansas_tax import KansasTaxQuote, resolve_kansas_year
from risk_engine.missouri_editable_tax import MissouriAtParQuote
from risk_engine.quote import QuoteFacts
from risk_engine.schedule import JUMP, Local, NeedsReview, Schedule, Trace
from risk_engine.shared_state_quote import SharedStateQuote
from risk_engine.state_quote import (
    CaliforniaQuote, KansasFacts, KansasQuote, SharedHousehold, StateQuoteRequest, StateQuoteResult,
)
from risk_engine.state_schedules import (
    EXCEPTIONS, RULE_SOURCES, SHARE, STATE_RULES, owner_percent, state_local, state_value, year_schedules,
)
from risk_engine.tax import KansasTaxInputs, TaxInputs, YearTax
from state_policy import CALIFORNIA_POLICY_V1

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'tools' / 'risk_engine'
Year = tuple[str, YearTax, TaxInputs, FundingInputs]
ZERO = {name: 0.0 for name in ('federal_agi', 'taxable_ss', 'traditional_draw', 'conversion', 'realized_gain',
                               'federal_capital', 'eligible_federal_tax')}
# Knots of the Oregon chart (OR-2) that do not step, counted over the recorded and constructed years: (rule, knot
# index) -> years. A floor steps only where the band below's tax is not a whole dollar.
OREGON_FLAT = {('OregonChart', 0): 46, ('OregonChart', 1): 50, ('OregonChart', 2): 47}
# The jump references of docs/decisions/engine-architecture.md, each with words its line must hold.
CITED = {('state_plain.py', 59): 'floor(request.federal_agi + 0.5)', ('state_plain.py', 60): 'ceil(excess',
         ('california_exemption.py', 70): 'def credit', ('california_exemption.py', 90): '.50',
         ('missouri_shared_quote.py', 70): 'bisect_left(_BOUNDS', ('missouri_tax.py', 123): '_primary_income_percent(agi)',
         ('missouri_tax.py', 147): 'bisect_left(_FEDERAL_DEDUCTION_BOUNDS',
         ('oregon_shared_quote.py', 137): 'CAP_TIERS', ('oregon_shared_quote.py', 144): 'EXEMPTION_LIMIT',
         ('oregon_shared_quote.py', 141): 'gross = (LOWER_RATE', ('oregon_shared_quote.py', 143): 'chart_rounding('}


def cited_file(name: str) -> Path:
    """Return a cited file: the test-side oracle ``state_plain.py``, or an engine module."""
    return ROOT / 'tests' / name if name == 'state_plain.py' else ENGINE / name


def primitives_built() -> bool:
    """Say whether the schedule primitives exist on this branch (unit P-3a writes them)."""
    try:
        schedule.add((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    except NotImplementedError:
        return False
    return True


PRIMITIVES = primitives_built()
WAITS = 'waits for unit P-3a: the schedule primitives are not built on this branch'


@cache
def years() -> tuple[Year, ...]:
    """Return every recorded year's tax quote, income and funding inputs, by household."""
    found: list[Year] = []
    for household in python_baseline.households():
        model = python_baseline_model.model(python_baseline.read(household.name))

        def solve(year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs, *,
                  exact: bool = False) -> FundingResult:
            """Keep the arguments, then solve the year as the engine does."""
            found.append((household.name, year_tax, tax_inputs, funding_inputs))
            return solve_funding(year_tax, tax_inputs, funding_inputs, exact=exact)

        with patch.object(annual, 'solve_funding', solve):
            model.run(model.baseline_returns, audit=True)
    return tuple(found)


def first_year(household: str) -> Year:
    """Return a household's first recorded year."""
    return next(year for year in years() if year[0] == household)


def engine(tax: YearTax, income: TaxInputs, measures: Mapping[str, float]) -> float:
    """Return the existing state income tax for plain measures, through the state quote itself.

    A ``retained_share`` measure scales the brokerage income lines as the engine's request
    does (``quote.pooled_sale``); without one nothing is sold.
    """
    return plain_result(tax, income, measures).income_tax


def plain_result(tax: YearTax, income: TaxInputs, measures: Mapping[str, float]) -> StateQuoteResult:
    """Return the state class's whole result for plain measures (see ``engine``)."""
    m = {**ZERO, **measures}
    share = m.get('retained_share', 1.0)
    interest, dividends = income.investment_interest * share, income.qualified_dividends * share
    kansas = KansasFacts(
        income.federal_taxable_kansas_exempt_retirement, income.federal_taxable_us_obligation_interest * share,
        income.federal_exempt_non_kansas_municipal_interest, income.federal_excluded_kpers_contributions,
    ) if isinstance(income, KansasTaxInputs) else None
    return state_plain.price(tax.state, StateQuoteRequest(
        ordinary_before_ss=income.ordinary_income + m['traditional_draw'] + m['conversion'] + interest,
        hsa_contribution=income.hsa_contribution, qualified_dividends=dividends,
        realized_gain=m['realized_gain'], loss_limit=tax.loss_limit, federal_agi=m['federal_agi'],
        federal_taxable_social_security=m['taxable_ss'], federal_income_tax=0.0, sdi=income.sdi,
        opening_state_loss=income.opening_ca_loss, traditional_draw=m['traditional_draw'], conversion=m['conversion'],
        kansas=kansas, interest=interest, federal_capital_income=m['federal_capital'],
        federal_tax_without_niit=max(0.0, m['eligible_federal_tax']), premium_credit=max(0.0, -m['eligible_federal_tax']),
        household=income.household), detail=False)


def at_draw(tax: YearTax, income: TaxInputs, cash: FundingInputs, draw: float, convert: bool) -> tuple[dict[str, float], float]:
    """Return the plain measures at one draw and the plain state classes' tax there, from the full tax quote.

    The full quote runs with the plain state classes put back (``state_plain.undone``): since
    stage S3 the engine itself pays the schedule value.
    """
    taxable, traditional, _, conversion = plain_draws(allocation_facts(cash), draw, convert)
    gain = taxable * (1.0 - cash.basis_ratio)
    with state_plain.undone():
        result = tax.evaluate(income, traditional, conversion, gain)
    credit = tax.premium_credit(result.aca_magi, *income.household.marketplace) if income.household is not None else 0.0
    return {'federal_agi': result.agi, 'taxable_ss': result.taxable_ss, 'traditional_draw': traditional,
            'conversion': conversion, 'realized_gain': gain, 'federal_capital': result.federal_capital_income,
            'eligible_federal_tax': result.federal_ordinary + result.federal_gains + result.amt - credit,
            }, result.state_income_tax


def tolerance(cash: FundingInputs) -> float:
    """Return the check tolerance for a year: a billionth, or eight units in the last place of its scale."""
    capacity = cash.taxable_available + cash.traditional_available + cash.roth_available
    return max(1e-9, 8 * math.ulp(max(capacity, float(cash.cash_income), float(cash.required_spending))))


def quote_facts(tax: YearTax, income: TaxInputs, cash: FundingInputs) -> QuoteFacts:
    """Build quote facts by hand; the state tax reads only the tax quote and the income."""
    return QuoteFacts(tax, income, cash, allocation_facts(cash), False, False, None, None)


def california_variants() -> dict[str, tuple[YearTax, TaxInputs]]:
    """Return constructed California and Kansas quotes the record does not hold; all figures fictional."""
    _, tax, income, _ = first_year('ca-single')
    state = cast(CaliforniaQuote, tax.state)
    _, joint_tax, joint_income, _ = first_year('ca-joint')
    joint = replace(cast(CaliforniaQuote, joint_tax.state), policy=CALIFORNIA_POLICY_V1)
    dated = CaliforniaExemptionPolicy(2026, 'Single', 1, senior=1, dependents=2)
    kansas_income = KansasTaxInputs(
        ordinary_income=41_000.0, investment_interest=900.0, tax_exempt_interest=700.0,
        full_year_kansas_resident=True, standard_deduction=True, matches_federal_capital_basis=True,
        unsupported_items=(), federal_taxable_kansas_exempt_retirement=6_000.0,
        federal_taxable_us_obligation_interest=400.0, federal_exempt_non_kansas_municipal_interest=300.0,
        federal_excluded_kpers_contributions=1_200.0)
    return {
        'California dated credit': (replace(tax, state=replace(state, exemption=dated), tax_year=2026,
                                            filing_status='Single'), income),
        'California continuous phase-out': (replace(tax, state=replace(state, policy=CALIFORNIA_POLICY_V1)), income),
        'California continuous phase-out, joint': (replace(joint_tax, state=joint), joint_income),
        'California continuous phase-out, joint with a senior': (
            replace(joint_tax, state=replace(joint, credit_count=3)), joint_income),
        'Kansas candidate, joint, one aged 65': (replace(tax, state=KansasQuote(
            resolve_kansas_year(2026), 'MFJ', 66, 60)), kansas_income),
    }


class ScheduleValueTests(TestCase):
    """S1: the schedules price the existing state tax."""

    def test_schedule_values_equal_the_state_tax_at_400_draws_a_year_and_pass(self) -> None:
        """Every taxed year of the record, both passes, from the mandatory draw to capacity."""
        compared: Counter[str] = Counter()
        kinds, worst = set(), 0.0
        for household, tax, income, cash in years():
            if not tax.state.charges_state_tax:
                continue
            kinds.add((tax.state.policy.version, tax.filing_status))
            facts, tol = allocation_facts(cash), tolerance(cash)
            for convert in (False, True):
                for step in range(400):
                    draw = facts.mandatory + (facts.capacity - facts.mandatory) * step / 399
                    measures, expected = at_draw(tax, income, cash, draw, convert)
                    gap = abs(state_value(tax, income, measures) - expected)
                    worst = max(worst, gap)
                    if gap > tol:
                        self.fail(f'{household} {tax.tax_year} draw {draw!r} convert {convert}: gap {gap!r}')
                    compared[household] += 1
        print(f'state schedules: {sum(compared.values())} values in {len(compared)} households, largest gap {worst:.3g}')
        self.assertEqual((len(compared), sum(compared.values())), (21, 671 * 800))
        self.assertEqual(len(kinds), 8, 'California, Kansas, Oregon and Missouri, each Single and joint')

    def test_constructed_quotes_the_record_does_not_hold(self) -> None:
        """A dated California credit, the continuous phase-out and a Kansas candidate, over a sweep of AGI."""
        for label, (tax, income) in california_variants().items():
            with self.subTest(case=label):
                for step in range(2_000):
                    agi = 311.37 * step
                    measures = {**ZERO, 'federal_agi': agi, 'traditional_draw': 0.9 * agi,
                                'realized_gain': 0.05 * agi - 4_000.0, 'taxable_ss': min(12_000.0, 0.02 * agi)}
                    self.assertEqual(state_value(tax, income, measures).hex(), engine(tax, income, measures).hex())

    def test_the_direct_state_quote_is_the_same_oracle_as_the_full_tax_quote(self) -> None:
        """The request the tests build by hand prices what the engine's own request prices."""
        for household in ('ca-joint', 'ks-single', 'or-joint', 'mo-joint', 'x-mo-joint-o2-conv-aca'):
            _, tax, income, cash = first_year(household)
            measures, expected = at_draw(tax, income, cash, allocation_facts(cash).capacity, False)
            self.assertEqual(engine(tax, income, measures), expected)


def with_income(income: TaxInputs, interest: float = 2_500.0, dividends: float = 1_800.0) -> TaxInputs:
    """Return the income with fictional brokerage interest and dividends, so a retained share has lines to scale."""
    return replace(income, investment_interest=interest, qualified_dividends=dividends)


def constructed_cases() -> dict[str, tuple[YearTax, TaxInputs, dict[str, float]]]:
    """Return points no recorded household reaches, each named by the rule it exercises; figures fictional."""
    cases: dict[str, tuple[YearTax, TaxInputs, dict[str, float]]] = {}
    _, tax, income, _ = first_year('ca-single')
    cases['California HSA add-back'] = (tax, replace(income, hsa_contribution=4_150.0),
                                        {'federal_agi': 90_000.0, 'traditional_draw': 60_000.0})
    for household in ('mo-single', 'mo-joint'):
        _, tax, income, _ = first_year(household)
        state = cast(SharedStateQuote, tax.state)
        aged = replace(tax, state=replace(state, primary_age=63, spouse_age=60 if state.joint else state.spouse_age))
        cases[f'{household} primary aged 63 with taxable Social Security'] = (
            aged, income, {'federal_agi': 60_000.0, 'taxable_ss': 15_000.0, 'traditional_draw': 20_000.0})
        cases[f'{household} federal deduction cap'] = (
            tax, income, {'federal_agi': 40_000.0, 'traditional_draw': 30_000.0, 'eligible_federal_tax': 80_000.0})
    _, tax, income, _ = first_year('mo-joint')
    household = cast(SharedHousehold, income.household)
    unequal = replace(household, wages=60_000.0, primary_wages=54_000.0, deferral=6_000.0, hsa_contribution=2_000.0)
    cases['mo-joint unequal wages, low-bracket owner'] = (
        tax, replace(income, household=unequal), {'federal_agi': 52_000.0})
    cases['mo-joint owner AGI above the return'] = (
        tax, income, {'federal_agi': 50_000.0, 'traditional_draw': 80_000.0})
    for household in ('or-single', 'or-joint'):
        _, tax, income, _ = first_year(household)
        cases[f'{household} credit above federal tax'] = (
            tax, income, {'federal_agi': 50_000.0, 'traditional_draw': 30_000.0, 'eligible_federal_tax': -3_000.0})
    shared = [(name, *first_year(name)[1:3]) for name in ('ca-joint', 'ks-single', 'or-joint', 'mo-single', 'mo-joint')]
    kansas_tax, kansas_income = california_variants()['Kansas candidate, joint, one aged 65']
    for name, tax, income in [*shared, ('Kansas candidate with U.S. obligation interest', kansas_tax, kansas_income)]:
        lines = income if isinstance(income, KansasTaxInputs) else with_income(income)
        # Missouri joint: the spouse stays in the low bands, so moving the owner split moves the tax.
        agi, draw = (53_100.0, 0.0) if name == 'mo-joint' else (70_000.0, 40_000.0)
        for share in (0.0, 0.37, 1.0):
            cases[f'{name} at retained share {share}'] = (tax, lines, {
                'federal_agi': agi, 'traditional_draw': draw, 'realized_gain': 3_000.0,
                'federal_capital': 3_000.0, 'eligible_federal_tax': 6_000.0, 'retained_share': share})
    return cases


# The constructed bad requests the plain state classes priced and the schedules refuse: stage S3's refusal change.
NEW_REFUSALS = {
    'ca-joint': {'infinite draw', 'negative draw', 'negative conversion', 'NaN gain', 'infinite retained share',
                 'negative taxable Social Security'},
    'ks-joint': {'infinite draw', 'negative draw', 'negative conversion', 'NaN gain', 'infinite retained share'},
    'or-joint': {'infinite draw', 'negative draw', 'negative conversion', 'NaN gain', 'infinite retained share',
                 'negative taxable Social Security'},
    'mo-single': {'negative conversion', 'NaN gain', 'infinite retained share'},
    'mo-joint': {'negative conversion', 'NaN gain'},
    'Kansas candidate': set(),
}


class ConstructedOracleTests(TestCase):
    """S1 on the rules no recorded household exercises, and the refusals the state classes make."""

    def test_constructed_points_equal_the_state_class(self) -> None:
        """California HSA, Missouri ages, wages, caps and owner AGI, Oregon's floor, and retained shares.

        Each equals the state class by hex, the Kansas candidate's U.S.-obligation interest scaled
        by the share kept included. Oregon's chart is read from each band's floor where its return
        adds a step a band, so an Oregon point is held to U2 instead, and the one that differs is
        named.
        """
        cases, gaps = constructed_cases(), []
        for label, (tax, income, measures) in cases.items():
            with self.subTest(case=label):
                point = {**ZERO, **measures}
                expected, found = engine(tax, income, point), state_value(tax, income, point)
                if isinstance(tax.state, SharedStateQuote) and tax.state.policy.version == 'or-individual-v1':
                    bound = state_gap.GAP_ULPS * math.ulp(max(abs(value) for name, value in point.items()
                                                                if name != 'retained_share'))
                    self.assertLessEqual(abs(found - expected), bound)
                    if found != expected:
                        gaps.append(f'{label}: {found!r} against {expected!r}')
                else:
                    self.assertEqual(found.hex(), expected.hex())
        self.assertEqual(len(cases), 27)
        # On the v1.7.0 Oregon amounts (before OR-1) the one gap was 3529.7500000000005 against 3529.75; on OR-1's
        # 3535.0625000000005 against 3535.0625. OR-2's whole-dollar bases take 0.25 off (the 432.25 base is 432).
        self.assertEqual(gaps, ['or-single credit above federal tax: 3534.8125000000005 against 3534.8125'])

    def test_the_schedules_refuse_what_the_state_classes_refuse(self) -> None:
        """Non-finite measures, negative distributions, misplaced Kansas facts and years before a schedule starts.

        For each bad request the plain class's own answer is read too: where it priced the
        request, the refusal is new at S3 and must be named in ``NEW_REFUSALS``. Kansas facts
        themselves are checked where ``KansasTaxInputs`` is built.
        """
        kansas_tax, kansas_income = california_variants()['Kansas candidate, joint, one aged 65']
        quotes = [(name, *first_year(name)[1:3]) for name in ('ca-joint', 'ks-joint', 'or-joint', 'mo-single', 'mo-joint')]
        quotes.append(('Kansas candidate', kansas_tax, kansas_income))
        bad = {'NaN federal AGI': {'federal_agi': math.nan}, 'infinite draw': {'traditional_draw': math.inf},
               'negative draw': {'traditional_draw': -5_000.0}, 'negative conversion': {'conversion': -1.0},
               'NaN gain': {'realized_gain': math.nan}, 'infinite retained share': {'retained_share': math.inf},
               'negative taxable Social Security': {'taxable_ss': -1.0}}
        refused, new = 0, {name: set() for name, _, _ in quotes}
        for name, tax, income in quotes:
            for label, change in bad.items():
                point = {**ZERO, 'federal_agi': 100_000.0, **change}
                with self.subTest(case=f'{name} {label}'), self.assertRaises(ValueError):
                    state_value(tax, income, point)
                refused += 1
                try:
                    engine(tax, income, point)
                except ValueError:
                    continue
                new[name].add(label)
        self.assertEqual(refused, 42)
        self.assertEqual(new, NEW_REFUSALS)
        self.assertEqual(sum(len(labels) for labels in new.values()), 22)
        _, tax, income, cash = first_year('mo-joint')
        with self.assertRaisesRegex(ValueError, 'finite measures'):
            state_local(Trace(), quote_facts(tax, income, cash), {'federal_agi': (math.nan, 0.0, 0.0)})
        ca_tax = quotes[0][1]
        with self.assertRaisesRegex(ValueError, 'Kansas income facts'):
            state_value(ca_tax, kansas_income, {**ZERO, 'federal_agi': 100_000.0})
        for name, year, first in (('or-joint', 2025, 2026), ('ks-joint', 2025, 2026), ('mo-joint', 2026, 2027)):
            _, tax, income, _ = first_year(name)
            early = replace(tax, state=replace(cast(SharedStateQuote, tax.state), year=year))
            point = {**ZERO, 'federal_agi': 90_000.0}
            with self.subTest(case=f'{name} {year}'):
                with self.assertRaisesRegex(ValueError, f'starts in {first}'):
                    engine(early, income, point)
                with self.assertRaisesRegex(ValueError, f'starts in {first}'):
                    state_value(early, income, point)


class RetainedIncomeTests(TestCase):
    """S7: the line a state chart reads is the state class's own line, by hex, whatever share a sale keeps."""

    def test_the_chart_reads_the_state_class_line_at_every_share(self) -> None:
        """California taxable income and Kansas AGI, at 101 shares kept of fictional interest and dividends."""
        read: dict[str, float] = {}
        lookup = state_schedules._Ops.lookup

        def spy(ops: state_schedules._Ops, sch: Schedule, x: Local) -> Local:
            """Keep the amount each chart reads, then read it."""
            read[sch.rule] = x[0]
            return lookup(ops, sch, x)

        kansas_tax, kansas_income = california_variants()['Kansas candidate, joint, one aged 65']
        quotes = {'CaliforniaChart': first_year('ca-joint')[1:3], 'KansasChart': (kansas_tax, kansas_income)}
        compared = 0
        with patch.object(state_schedules._Ops, 'lookup', spy):
            for chart, (tax, income) in quotes.items():
                lines = (replace(income, investment_interest=123_456.78, qualified_dividends=98_765.43,
                                 federal_taxable_us_obligation_interest=61_728.39)
                         if isinstance(income, KansasTaxInputs) else
                         with_income(income, interest=123_456.78, dividends=98_765.43))
                for step in range(101):
                    share = step / 100
                    point = {**ZERO, 'federal_agi': 431_234.56, 'traditional_draw': 98_765.43, 'conversion': 12_345.67,
                             'realized_gain': 54_321.09, 'federal_capital': 54_321.09, 'retained_share': share}
                    state_value(tax, lines, point)
                    plain = plain_result(tax, lines, point)
                    expected = plain.taxable if chart == 'CaliforniaChart' else cast(KansasTaxQuote, plain.kansas).kansas_agi
                    with self.subTest(chart=chart, share=share):
                        self.assertEqual(read[chart].hex(), expected.hex())
                    compared += 1
        self.assertEqual(compared, 202)


class MissouriShareTieTests(TestCase):
    """The primary owner's whole percent rounds a true half-percent tie up, on cent amounts."""

    def test_owner_percent_rounds_exact_ties_up(self) -> None:
        """Both pinned ties, a tie at every half percent, and the ends."""
        self.assertEqual(owner_percent(7_109.19, 43_086.0), 17)     # exactly 16.5 percent
        self.assertEqual(owner_percent(79_237.34, 80_444.0), 99)    # exactly 98.5 percent
        self.assertEqual(owner_percent(7_109.18, 43_086.0), 16)
        for n in range(100):
            self.assertEqual(owner_percent((2 * n + 1) * 2.0, 400.0), n + 1)
        self.assertEqual((owner_percent(0.0, 0.0), owner_percent(-5.0, 100.0), owner_percent(150.0, 100.0)), (0, 0, 100))

    def test_the_tax_at_a_tie_is_the_tax_one_cent_above_it(self) -> None:
        """Missouri joint, draw-only owner: the schedule reads the owners as the return does.

        7,109.19 of 43,086 is an exact half-percent tie on the owners' decimal text, so the
        primary owner takes the higher percent: the tax there is the tax one cent above. At
        79,237.34 of 80,444 the spouse's amount is 80,444 - 79,237.34 as a double, whose text is
        not 1,206.66, so there is no tie. At both, and a cent either side, the schedule prices
        the plain class's percent.
        """
        _, tax, income, _ = first_year('mo-joint')
        household = cast(SharedHousehold, income.household)
        draw_only = replace(income, investment_interest=0.0, qualified_dividends=0.0, household=replace(
            household, wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0, other_income=0.0,
            account_owner=1))
        for primary, agi in ((7_109.19, 43_086.0), (79_237.34, 80_444.0)):
            points = [{**ZERO, 'federal_agi': agi, 'traditional_draw': primary + step} for step in (0.0, 0.01, -0.01)]
            with self.subTest(primary=primary):
                at, above, below = (state_value(tax, draw_only, point) for point in points)
                for point, found in zip(points, (at, above, below), strict=True):
                    self.assertAlmostEqual(found, engine(tax, draw_only, point), delta=1e-6)
                if primary == 7_109.19:
                    self.assertEqual(at, above)
                    self.assertNotEqual(at, below)


class RuleTableTests(TestCase):
    """S2 and S4: the rule table, its code references and the shape of each schedule."""

    def test_the_table_names_29_rules_and_eight_jumps_with_their_owners(self) -> None:
        """Names are unique, a jump names its owner, and each measure is a quote measure or the owner share."""
        self.assertEqual(Counter(rule.area for rule in STATE_RULES),
                         {'California': 8, 'Kansas': 1, 'Oregon': 7, 'Missouri': 13})
        self.assertEqual(len({rule.name for rule in STATE_RULES}), 29)
        jumps = {rule.name: rule.owner for rule in STATE_RULES if rule.kind == 'J'}
        self.assertEqual(jumps, {
            'CaliforniaExemptionSteps': 'right', 'OregonCapTier': 'right', 'OregonExemptionCutoff': 'left',
            'OregonChart': 'left', 'MissouriFederalDeductionTier': 'left', 'MissouriOwnerShare': 'right',
            'MissouriChartPrimary': 'left', 'MissouriChartSpouse': 'left'})
        for rule in STATE_RULES:
            self.assertIn(rule.kind, ('K', 'J'))
            self.assertEqual(rule.owner == '', rule.kind == 'K', rule.name)
            self.assertIn(rule.measure, (*quote_local.MEASURES, SHARE), rule.name)

    def test_each_code_reference_exists_and_each_jump_reference_is_the_decision_records(self) -> None:
        """Every cited line exists; the jump lines hold the cited rule and are the ones the record lists."""
        record = (ROOT / 'docs' / 'decisions' / 'engine-architecture.md').read_text(encoding='utf-8')
        cited: set[tuple[str, int]] = set()
        for rule in STATE_RULES:
            for reference in RULE_SOURCES[rule.name].split('; '):
                file, _, lines = reference.partition(':')
                source = cited_file(file).read_text(encoding='utf-8').splitlines()
                first, _, last = lines.partition('-')
                self.assertLessEqual(int(last or first), len(source), reference)
                if rule.kind == 'J':
                    self.assertIn(f'`{reference}`', record, rule.name)
                    cited.update((file, int(number)) for number in (first, last) if number)
        self.assertEqual(cited, set(CITED))
        for (file, number), words in CITED.items():
            self.assertIn(words, cited_file(file).read_text(encoding='utf-8').splitlines()[number - 1], f'{file}:{number}')

    def test_every_schedule_is_in_the_table_and_jumps_only_where_declared(self) -> None:
        """Over every recorded year and the constructed quotes; knots of a jump rule that do not jump are named."""
        rules = {rule.name: rule for rule in STATE_RULES}
        flat: Counter[tuple[str, int]] = Counter()
        quotes = [tax for _, tax, _, _ in years()] + [tax for tax, _ in california_variants().values()]
        for tax in quotes:
            for sch in year_schedules(tax):
                rule = rules[sch.rule]
                self.assertEqual(sch.measure, rule.measure)
                for index, (jumps, owner) in enumerate(zip(sch.jumps(), sch.inclusive, strict=True)):
                    if jumps:
                        self.assertEqual((rule.kind, rule.owner), ('J', owner), sch.rule)
                    elif rule.kind == 'J':
                        flat[(sch.rule, index)] += 1
        # Missouri's first floor is continuous: tax is zero below it and starts from zero above it. An Oregon floor
        # (OR-2) steps only where the band below's tax is not a whole dollar, so in some years a floor does not
        # step; each is counted.
        print(f'\njump-rule knots with no step, by rule and knot: {dict(sorted(flat.items()))}')
        self.assertEqual(set(flat), {('MissouriChartPrimary', 0), ('MissouriChartSpouse', 0), *OREGON_FLAT})
        self.assertEqual({key: count for key, count in flat.items() if key[0] == 'OregonChart'}, OREGON_FLAT)
        self.assertEqual(year_schedules(first_year('tx-single')[1]), ())

    def test_california_steps_are_evenly_spaced_and_carry_their_period(self) -> None:
        """Each step starts 0.50 dollars past a whole interval, and the credit falls to zero on the last."""
        counts = set()
        quotes = [(tax, 6.0) for name, tax, _, _ in years() if name.startswith(('ca-', 'x-ca-'))]
        quotes.append((california_variants()['California dated credit'][0], 0.0))
        for tax, reduction in quotes:
            state = cast(CaliforniaQuote, tax.state)
            steps = year_schedules(tax)[1]
            assert steps.period is not None
            first, interval, count = steps.period
            threshold = state.exemption.threshold if state.exemption is not None else state.credit_threshold
            self.assertEqual((first, interval, count), (threshold + 0.5, 2_500.0, len(steps.knots)))
            self.assertEqual(steps.knots, tuple(first + step * interval for step in range(count)))
            self.assertEqual(set(steps.inclusive), {'right'})
            self.assertEqual(steps.pieces[-1], (0.0, 0.0))
            if reduction:
                self.assertEqual(count, math.ceil(state.credit / reduction))
                self.assertEqual(steps.pieces[0][0] - steps.pieces[1][0], reduction * state.credit_count)
            counts.add(count)
        print(f'California staircase: {len(quotes)} years, {min(counts)} to {max(counts)} steps a year')
        # The dated credit with dependents is not one progression: the step shrinks when the adult credit is gone.
        dated = year_schedules(quotes[-1][0])[1].pieces
        self.assertEqual({before[0] - after[0] for before, after in zip(dated, dated[1:])}, {24.0, 16.0, 12.0, 10.0})

    def test_the_exception_register_names_five_cases(self) -> None:
        """Three cases are not expressed; two are expressed with a stated limit. Missouri's scaled floors are exact."""
        self.assertEqual(len(EXCEPTIONS), 5)
        self.assertEqual(sum(text.startswith('Not expressed') for _, text in EXCEPTIONS), 3)
        self.assertEqual(sum(text.startswith('Expressed.') for _, text in EXCEPTIONS), 2)
        self.assertNotIn('Missouri chart floors in scaled years', dict(EXCEPTIONS))


class JumpSideTests(TestCase):
    """S3: at each jump the schedules give the existing tax on the knot and either side of it."""

    def sides(self, label: str, tax: YearTax, income: TaxInputs, measures: dict[str, float], name: str,
              sch: Schedule) -> int:
        """Check each jumping knot of one schedule by moving one measure across it; return the knots checked."""
        checked = 0
        for knot, jumps, owner in zip(sch.knots, sch.jumps(), sch.inclusive, strict=True):
            if not jumps:
                continue
            below, on, above = (engine(tax, income, {**measures, name: measures[name] + knot + offset})
                                for offset in (-0.01, 0.0, 0.01))
            for offset, expected in ((-0.01, below), (0.0, on), (0.01, above)):
                value = state_value(tax, income, {**measures, name: measures[name] + knot + offset})
                self.assertAlmostEqual(value, expected, delta=1e-9, msg=f'{label} knot {knot} {offset:+}')
            near, far = (below, above) if owner == 'left' else (above, below)
            self.assertLess(abs(on - near), 0.005, f'{label}: the {owner} side owns {knot}')
            self.assertGreater(abs(on - far), max(0.005, JUMP), f'{label}: the tax jumps at {knot}')
            checked += 1
        return checked

    def test_california_and_oregon_jump_on_the_declared_side_of_each_agi_knot(self) -> None:
        """The staircase and the cap tiers belong to the higher side; Oregon's credit cutoff to the lower."""
        _, tax, income, _ = first_year('ca-joint')
        steps = year_schedules(tax)[1]
        self.assertEqual(self.sides('California steps', tax, income, {**ZERO, 'traditional_draw': 900_000.0},
                                    'federal_agi', steps), 27)
        dated_tax, dated_income = california_variants()['California dated credit']
        self.assertEqual(self.sides('California dated steps', dated_tax, dated_income,
                                    {**ZERO, 'traditional_draw': 900_000.0}, 'federal_agi',
                                    year_schedules(dated_tax)[1]), 82)
        for household in ('or-single', 'or-joint'):
            _, tax, income, _ = first_year(household)
            tiers, _, cutoff = year_schedules(tax)
            base = {**ZERO, 'eligible_federal_tax': 30_000.0}
            self.assertEqual(self.sides(f'{household} cap tiers', tax, income, base, 'federal_agi', tiers), 5)
            self.assertEqual(self.sides(f'{household} credit cutoff', tax, income, base, 'federal_agi', cutoff), 1)

    def test_missouri_jumps_on_the_declared_side_of_each_tier_share_and_chart_floor(self) -> None:
        """Deduction tiers and chart floors belong to the lower side; a half percent of share to the higher."""
        _, tax, income, _ = first_year('mo-single')
        tiers, _, chart, _ = year_schedules(tax)
        self.assertEqual(chart.knots[0], 1_391.0, 'the first recorded Missouri year prices the unscaled chart')
        self.assertEqual(self.sides('Missouri deduction tiers', tax, income, {**ZERO, 'eligible_federal_tax': 8_000.0},
                                    'federal_agi', tiers), 4)
        deduction = tax.federal_deduction
        self.assertEqual(self.sides('Missouri chart', tax, income, {**ZERO, 'federal_agi': deduction}, 'federal_agi',
                                    chart), 6)
        # A joint return with nothing but the primary owner's draw: the draw over AGI is the owner share.
        _, tax, income, _ = first_year('mo-joint')
        household = income.household
        assert household is not None
        income = replace(income, investment_interest=0.0, qualified_dividends=0.0, household=replace(
            household, wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0, other_income=0.0,
            account_owner=1))
        share = year_schedules(tax)[1]
        agi = 200.0 * round((tax.federal_deduction + 7_000.0) / 200)
        scaled = Schedule(share.rule, share.measure, tuple((2 * percent + 1) * agi / 200 for percent in range(10, 16)),
                          share.pieces[10:17], share.inclusive[10:16])
        self.assertEqual(self.sides('Missouri owner share', tax, income, {**ZERO, 'federal_agi': agi},
                                    'traditional_draw', scaled), 6)


class StateLocalTests(TestCase):
    """S5: what ``state_local`` does without any primitive."""

    def test_a_state_with_no_income_tax_is_zero_and_adds_no_change(self) -> None:
        """Texas and Florida read no measure and leave the trace as it was."""
        for household in ('tx-single', 'tx-joint', 'fl-single', 'fl-joint', 'texas-example'):
            _, tax, income, cash = first_year(household)
            trace = Trace()
            self.assertEqual(state_local(trace, quote_facts(tax, income, cash), {}), (0.0, 0.0, 0.0))
            self.assertEqual((trace.changes, trace.quadratic), ([], False))
            self.assertEqual(state_value(tax, income, {}), 0.0)

    def test_what_the_schedules_do_not_express_needs_review(self) -> None:
        """A missing measure, the Missouri at-par quote, an unlisted state quote and off-dollar steps."""
        for household in ('ca-single', 'ks-single', 'or-single', 'mo-single', 'mo-joint'):
            _, tax, income, cash = first_year(household)
            with self.assertRaisesRegex(NeedsReview, 'federal_agi'):
                state_local(Trace(), quote_facts(tax, income, cash), {'taxable_ss': (0.0, 0.0, 0.0)})
        _, tax, income, cash = first_year('mo-single')
        at_par = replace(quote_facts(tax, income, cash), missouri_quote=cast(MissouriAtParQuote, object()))
        with self.assertRaisesRegex(NeedsReview, 'at-par'):
            state_local(Trace(), at_par, {})
        with self.assertRaisesRegex(NeedsReview, 'household'):
            state_value(tax, replace(income, household=None), ZERO)
        with self.assertRaisesRegex(NeedsReview, 'object'):
            state_value(replace(tax, state=cast(KansasQuote, object())), income, ZERO)
        _, tax, income, _ = first_year('ca-single')
        state = cast(CaliforniaQuote, tax.state)
        for changed in (replace(state, credit_threshold=267_297.25), replace(state, credit_step=2_500.5),
                        replace(state, credit_reduction=-6.0)):
            with self.assertRaisesRegex(NeedsReview, 'CaliforniaExemptionSteps'):
                year_schedules(replace(tax, state=changed))
            with self.assertRaisesRegex(NeedsReview, 'CaliforniaExemptionSteps'):
                state_local(Trace(), quote_facts(replace(tax, state=changed), income, first_year('ca-single')[3]),
                            {**{name: (value, 0.0, 0.0) for name, value in ZERO.items()}})


class ReturnArithmeticTests(TestCase):
    """S8: at one point the schedules are the return's own arithmetic, by hex."""

    def test_a_chart_band_is_read_from_its_floor(self) -> None:
        """California's chart is the return's chart by hex; Oregon's 2027 joint tie stays the exact half cent.

        At 25,430 of taxable income (or-joint's 2027 return on the v1.7.0 basis) the joint chart
        at a tax index of 1.01 is 432 + 938 + 212.625 (each band's tax rounded to the dollar, OR-2),
        so 1,582.625 before its 526 credit, 1,056.625 after: still an exact half cent. On OR-1's
        exact bases it was 432.25 + 938.25 + 212.625 = 1,583.125; on the v1.7.0 basis (floors 9,200
        and 23,000, credit 532) 1,581.125 and 1,049.125, where an intercept-plus-slope reading gave
        1,581.1249999999998, which shows 1,049.12 where the return and the workbook show 1,049.13.
        """
        compared = 0
        for name, tax, _, _ in years():
            if isinstance(tax.state, CaliforniaQuote):
                chart = year_schedules(tax)[0]
                for step in range(200):
                    amount = 4_321.37 * step + step / 7
                    self.assertEqual(chart.value_at(amount).hex(), tax.state.brackets.tax(amount).hex(), (name, amount))
                    compared += 1
        self.assertGreater(compared, 30_000)
        name, tax, _, _ = first_year('or-joint')
        self.assertEqual((name, tax.tax_year), ('or-joint', 2027))
        chart = year_schedules(tax)[1]
        self.assertEqual(chart.value_at(25_430.0), 1_582.625)
        self.assertEqual(chart.value_at(25_430.0) - 526, 1_056.625)

    def test_a_forecast_table_off_whole_dollars_still_prices(self) -> None:
        """A step of 2,500.50, a threshold of 267,297.40 and a reduction of -1: priced as the state class prices them.

        The staircase cannot hold such a table, so the trace refuses it (``NeedsReview``), but
        the point price is the return's formula. Each is priced through the engine's tax
        quote, at AGIs around every step of the table.
        """
        _, tax, income, cash = first_year('ca-single')
        state = cast(CaliforniaQuote, tax.state)
        compared = 0
        for changed in (replace(state, credit_step=2_500.5), replace(state, credit_threshold=267_297.4),
                        replace(state, credit_reduction=-1.0)):
            year = replace(tax, state=changed)
            for step in range(40):
                for offset in (-0.51, -0.5, -0.49, 0.0, 0.49, 0.5, 0.51):
                    agi = changed.credit_threshold + step * changed.credit_step + offset
                    point = {**ZERO, 'federal_agi': agi, 'traditional_draw': agi}
                    with self.subTest(table=changed, agi=agi):
                        self.assertEqual(state_value(year, income, point).hex(), engine(year, income, point).hex())
                    compared += 1
            measures, expected = at_draw(year, income, cash, allocation_facts(cash).capacity, False)
            self.assertEqual(state_value(year, income, measures).hex(), expected.hex())
            draw = allocation_facts(cash).capacity
            taxable, traditional, _, conversion = plain_draws(allocation_facts(cash), draw, False)
            priced = year.evaluate(income, traditional, conversion, taxable * (1.0 - cash.basis_ratio))
            self.assertEqual(priced.state_income_tax.hex(), expected.hex())
        self.assertEqual(compared, 3 * 40 * 7)

    def test_missouri_prices_every_point_near_a_scaled_floor_as_the_return_does(self) -> None:
        """Every recorded Missouri year, single and joint, every floor, six units in the last place either side.

        Single: taxable income is AGI less the deduction, so each AGI lands near ``floor x
        scale``. Joint, the draw-only primary owner: each point lands near the floor on the
        primary's share at the year's percent, so the split and the band are both the return's.
        """
        from risk_engine.missouri_shared_quote import _BOUNDS
        compared, kinds = 0, set()
        seen: set[tuple[str, int]] = set()
        for name, tax, income, _ in years():
            state = tax.state
            if not (isinstance(state, SharedStateQuote) and state.policy.version.startswith('mo-')):
                continue
            if (name, tax.tax_year) in seen:
                continue
            seen.add((name, tax.tax_year))
            kinds.add(state.joint)
            scale = state.tax_index / (1 + state.inflation)
            if state.joint:
                household = cast(SharedHousehold, income.household)
                income = replace(income, investment_interest=0.0, qualified_dividends=0.0, household=replace(
                    household, wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0, other_income=0.0,
                    account_owner=1))
            for bound in _BOUNDS:
                for share in ((0.37, 0.63) if state.joint else (1.0,)):
                    target = bound * scale / share + tax.federal_deduction
                    agi = target
                    for _ in range(6):
                        agi = math.nextafter(agi, -math.inf)
                    for _ in range(13):
                        point = {**ZERO, 'federal_agi': agi, 'traditional_draw': agi * share if state.joint else 0.0}
                        with self.subTest(plan=name, year=tax.tax_year, bound=bound, agi=agi):
                            self.assertEqual(state_value(tax, income, point).hex(), engine(tax, income, point).hex())
                        compared += 1
                        agi = math.nextafter(agi, math.inf)
        self.assertEqual(kinds, {False, True})
        print(f'Missouri floors: {compared} points within six units in the last place of a scaled floor, '
              f'in {len(seen)} recorded years, equal to the state class by hex')
        self.assertGreater(compared, 7_000)

    def test_missouri_private_pension_phase_out_subtracts_taxable_social_security(self) -> None:
        """Single and joint, aged 63, 20,000 of taxable Social Security and an 8,000 traditional draw.

        The phase-out starts at the limit plus taxable Social Security: a cent below it the
        whole 6,000 is subtracted, a cent above it a cent less, and 6,000 above it nothing. The
        pension subtraction is read from the return's taxable income, by hand.
        """
        checked = 0
        for household, limit in (('mo-single', 25_000.0), ('mo-joint', 32_000.0)):
            _, tax, income, _ = first_year(household)
            state = cast(SharedStateQuote, tax.state)
            aged = replace(tax, state=replace(state, primary_age=63, spouse_age=63 if state.joint else state.spouse_age))
            if state.joint:
                household_amounts = cast(SharedHousehold, income.household)
                income = replace(income, investment_interest=0.0, qualified_dividends=0.0, household=replace(
                    household_amounts, wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0,
                    other_income=0.0, account_owner=1))
            for past, pension in ((-0.01, 6_000.0), (0.0, 6_000.0), (0.01, 5_999.99), (6_000.0, 0.0), (5_000.0, 1_000.0)):
                agi = limit + 20_000.0 + past
                point = {**ZERO, 'federal_agi': agi, 'taxable_ss': 20_000.0, 'traditional_draw': 8_000.0}
                notes: dict[str, float] = {}
                found = state_schedules._state(state_schedules._Ops(None, notes), aged, income,
                                               {name: (value, 0.0, 0.0) for name, value in point.items()})[0]
                with self.subTest(household=household, past=past):
                    self.assertEqual(found.hex(), engine(aged, income, point).hex())
                    self.assertEqual(found.hex(), state_value(aged, income, point).hex())
                    hand = max(0.0, notes['state_agi'] - 20_000.0 - pension - aged.federal_deduction)
                    self.assertAlmostEqual(notes['taxable'], hand, delta=1e-6)
                checked += 1
        self.assertEqual(checked, 10)


@skipUnless(PRIMITIVES, WAITS)
class LocalValueTests(TestCase):
    """The same composition through the schedule primitives. Needs unit P-3a's primitives."""

    def local(self, year: Year, measures: Mapping[str, float], moving: str = '') -> tuple[Local, Trace]:
        """Evaluate the state tax with every measure fixed but one, which rises a dollar a dollar of draw."""
        _, tax, income, cash = year
        trace = Trace()
        value = state_local(trace, quote_facts(tax, income, cash),
                            {name: (amount, float(name == moving), 0.0) for name, amount in measures.items()})
        self.assertLessEqual({change.rule for change in trace.changes}, {rule.name for rule in STATE_RULES})
        return value, trace

    def test_the_local_value_equals_the_plain_value_at_fixed_measures(self) -> None:
        """Every taxed recorded year, eight draws and both passes: the first part is the schedule value."""
        compared = 0
        for year in years():
            _, tax, income, cash = year
            if not tax.state.charges_state_tax:
                continue
            facts = allocation_facts(cash)
            for convert in (False, True):
                for step in range(8):
                    draw = facts.mandatory + (facts.capacity - facts.mandatory) * (step + 0.37) / 8
                    measures, expected = at_draw(tax, income, cash, draw, convert)
                    value, _ = self.local(year, measures)
                    self.assertAlmostEqual(value[0], expected, delta=tolerance(cash))
                    self.assertEqual(value[1:], (0.0, 0.0))
                    compared += 1
        self.assertEqual(compared, 671 * 16)

    def test_a_jump_ahead_is_noted_with_its_distance_and_owner(self) -> None:
        """Ten dollars of AGI short of a knot, each jump rule on AGI is ten dollars ahead, on its side."""
        cases = (('ca-joint', 'CaliforniaExemptionSteps', 1, {'traditional_draw': 900_000.0}),
                 ('or-joint', 'OregonCapTier', 0, {'eligible_federal_tax': 30_000.0}),
                 ('or-joint', 'OregonExemptionCutoff', 2, {'eligible_federal_tax': 30_000.0}),
                 ('mo-single', 'MissouriFederalDeductionTier', 0, {'eligible_federal_tax': 8_000.0}))
        owners = {rule.name: rule.owner for rule in STATE_RULES}
        for household, rule, index, fixed in cases:
            year = first_year(household)
            knot = year_schedules(year[1])[index].knots[0]
            measures = {**ZERO, **fixed, 'federal_agi': knot - 10.0}
            value, trace = self.local(year, measures, moving='federal_agi')
            self.assertAlmostEqual(value[0], state_value(year[1], year[2], measures), delta=1e-9)
            first = min((change for change in trace.changes if change.rule == rule), key=lambda change: change.distance)
            self.assertEqual((first.jump, first.owner), (True, owners[rule]), rule)
            self.assertAlmostEqual(first.distance, 10.0, delta=1e-6)
            self.assertLessEqual(trace.nearest()[0], 10.0 + 1e-6)

    def test_the_missouri_owner_share_is_noted_through_the_ratio(self) -> None:
        """A draw ten dollars short of 12.5 percent of AGI: the share changes ten dollars ahead; higher owns."""
        name, tax, income, cash = first_year('mo-joint')
        household = income.household
        assert household is not None
        income = replace(income, investment_interest=0.0, qualified_dividends=0.0, household=replace(
            household, wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0, other_income=0.0,
            account_owner=1))
        agi = 200.0 * round((tax.federal_deduction + 7_000.0) / 200)
        measures = {**ZERO, 'federal_agi': agi, 'traditional_draw': 0.125 * agi - 10.0}
        value, trace = self.local((name, tax, income, cash), measures, moving='traditional_draw')
        self.assertAlmostEqual(value[0], state_value(tax, income, measures), delta=1e-9)
        first = min((change for change in trace.changes if change.rule == 'MissouriOwnerShare'),
                    key=lambda change: change.distance)
        self.assertEqual((first.jump, first.owner), (True, 'right'))
        self.assertAlmostEqual(first.distance, 10.0, delta=1e-6)
