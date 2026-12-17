"""Hold stage S3: the engine pays state tax in one form, the schedules, within the U2 bound of the plain classes.

Invariants (design CP2 PR 3, U1 and U2, with the lead's ruling of 2026-12-16 on the bound):

- U1 One state form. At every priced request the engine's state income tax is
  ``state_value`` on the request's measures by hex, and the same number priced with and
  without the return's detail, so the quote, the cash quote, the tax floor and the settled
  year read one value. Nothing under ``tools/`` imports the plain state classes' arithmetic
  (``tests/state_plain.py``) or this measurement, no state class has a ``price`` method, and
  no tool calls one.
- U2 Gap bound. At every priced request of every population,
  ``|schedule - plain| <= GAP_ULPS`` units in the last place of the request's largest
  operand (``state_gap``). ``GAP_ULPS`` is pinned at 4 and may only fall; a request above it
  stops the build.
- Owned brokerage and the Missouri at-par quote are outside the schedules, named here: an
  owned account is admitted only where the state charges no income tax (``quote._owned_scope``),
  and the Missouri at-par quote pays its exact ``Decimal`` state tax
  (``missouri_editable_tax.MissouriAtParQuote``), reading only federal fields from the year's
  tax. No recorded plan reaches either.

A pull request measures the base plans, the older plans, the 312 price paths and the 33
stress codes. The 2,000 release endings are the Example's (Texas, no income tax): on a pull
request their state is checked and their 1,822,225 requests are left to the all-stages run
(``RISK_ALL_STAGES=1``), named in the closing line.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import precision_moves as moves
import python_baseline as baseline
import saved_ledger
import state_gap
import state_plain
from risk_engine import shared_state_quote, state_quote, state_schedules
from risk_engine.shared_state_quote import SharedStateQuote

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
# Requests, those charging state tax, and those with no gap, per population; worst share of the bound. Every
# request with a gap is an Oregon one: its chart is read from each band's floor, where the return adds a step
# for each band (oregon_shared_quote.py:94); California, Kansas and Missouri equal the return by hex.
PINNED = {
    'households': (40333, 17077, 15953, 0.03125),
    'older_plans': (52, 52, 52, 0.0),
    'price_paths': (269009, 107532, 100869, 0.0625),
    'stress_codes': (32682, 0, 0, 0.0),
    moves.ENDINGS: (1822225, 0, 0, 0.0),
}
# The state-law twins the workbook generator writes: only their own law modules call them.
LAW_CALLS = {'quote_kansas_resident': {'kansas_shared_quote.py', 'kansas_tax.py'},
             '_price_kansas_year': {'kansas_tax.py'}}
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how many requests were held, so a figure in a description comes from a run."""
    print(f'\nstate gap: {SEEN["requests"]} priced requests held to U1 and U2 ({SEEN["charging"]} charging state tax, '
          f'{SEEN["exact"]} with no gap), worst share of the bound {SEEN.get("worst", 0)}; left to the all-stages run '
          f'({moves.ALL_STAGES}=1): {SEEN["left"]} requests of the release endings')


def held(case: TestCase, population: str, gaps: state_gap.Gaps) -> None:
    """Hold one population to U1, U2 and its pinned counts."""
    requests, charging, exact, worst = PINNED[population]
    case.assertEqual((gaps.u1_differs, gaps.over), (0, 0), population)
    case.assertEqual((gaps.requests, gaps.charging, gaps.exact), (requests, charging, exact), population)
    case.assertLessEqual(set(gaps.gaps_by_policy), {'or-individual-v1'}, population)
    case.assertLessEqual(gaps.worst_ratio, worst, f'{population}: the worst share of the bound may only fall')
    case.assertLessEqual(gaps.worst_ratio, 1)
    SEEN.update(requests=gaps.requests, charging=gaps.charging, exact=gaps.exact)
    SEEN['worst'] = max(SEEN.get('worst', 0), gaps.worst_ratio)


class GapTests(TestCase):
    """U1 and U2 at every priced request."""

    def test_every_request_is_one_form_within_the_bound(self) -> None:
        """The base plans, the older plans, the 312 price paths and the 33 stress codes; the endings in the full run."""
        populations = state_gap.POPULATIONS if moves.all_stages() else state_gap.POPULATIONS[:-1]
        found = state_gap.measure(populations)
        for population in populations:
            with self.subTest(population=population):
                held(self, population, found[population])
                print(f'\nstate gap {population}: {found[population].stored()}')
        if moves.ENDINGS not in populations:
            inputs = saved_ledger.plan_inputs(baseline.read(baseline.EXAMPLE))
            self.assertIn(inputs.state_policy.jurisdiction, moves.UNTAXED)
            SEEN['left'] += PINNED[moves.ENDINGS][0]

    def test_the_bound_is_pinned_and_reads_the_largest_operand(self) -> None:
        """Four units in the last place of the largest amount among the measures; the share kept is not an amount."""
        self.assertEqual(state_gap.GAP_ULPS, 4)
        measures = {'federal_agi': 4_588_257.9, 'traditional_draw': 12.0, 'eligible_federal_tax': -5_000_000.0,
                    'retained_share': 1e9}
        self.assertEqual(state_gap.bound(measures), 4 * 2.0 ** -30)


class PlantedTests(TestCase):
    """Each planted defect is seen: a state routed back to its plain class, a gap above the bound, a wider bound."""

    def one_household(self, name: str) -> state_gap.Gaps:
        """Measure one household's requests."""
        observer = state_gap.Observer()
        with state_gap.observed(observer):
            observer.at('households', name)
            moves.computed('households', name)
        return observer.gaps['households']

    def test_a_state_routed_back_through_its_plain_class_breaks_u1(self) -> None:
        """Oregon priced by the plain class again: some of its requests no longer equal ``state_value`` by hex.

        Oregon is the one state whose plain arithmetic is not the schedules' by hex (it adds a
        step a band where the schedule reads each band from its floor); California, Kansas and
        Missouri routed back would give the same numbers, so only Oregon can show the plant.
        """
        price = state_schedules.price_state

        def plain_oregon(tax, income, request, share, *, detail):  # type: ignore[no-untyped-def]
            """Price Oregon with the plain class, every other state with the schedules."""
            if isinstance(tax.state, SharedStateQuote) and tax.state.policy.version == 'or-individual-v1':
                return state_plain.price(tax.state, request, detail=detail)
            return price(tax, income, request, share, detail=detail)

        with patch.object(state_schedules, 'price_state', plain_oregon):
            found = self.one_household('or-joint')
        self.assertGreater(found.u1_differs, 0)
        self.assertEqual(self.one_household('or-joint').u1_differs, 0)

    def test_a_gap_above_the_bound_is_counted(self) -> None:
        """A plain tax five units in the last place of the largest operand away is over the bound."""
        plain = state_plain.price

        def moved(state, request, *, detail):  # type: ignore[no-untyped-def]
            """Move the plain tax by five units in the last place of the request's largest operand."""
            found = plain(state, request, detail=detail)
            limit = state_gap.bound(state_schedules.request_measures(request, 1.0))
            return found.__class__(*(getattr(found, name) for name in found.__slots__[:4]),
                                   found.income_tax + 1.25 * limit, *(getattr(found, name) for name in found.__slots__[5:]))

        with patch.object(state_plain, 'price', moved):
            found = self.one_household('ca-joint')
        self.assertEqual(found.over, found.charging)
        self.assertGreater(found.over, 0)

    def test_a_wider_bound_fails_the_pin(self) -> None:
        """Five units in the last place is refused by the pin."""
        with patch.object(state_gap, 'GAP_ULPS', 5), self.assertRaises(AssertionError):
            GapTests('test_the_bound_is_pinned_and_reads_the_largest_operand').test_the_bound_is_pinned_and_reads_the_largest_operand()


class ImportTests(TestCase):
    """The plain arithmetic is test-side only."""

    def test_nothing_under_tools_imports_the_oracle_or_calls_a_state_class_price(self) -> None:
        """No tool imports ``state_plain`` or ``state_gap``, calls ``.price(`` or a Kansas law price outside its law module."""
        imports, calls, scanned = [], [], sorted(TOOLS.rglob('*.py'))
        self.assertGreaterEqual(len(scanned), 44)
        for path in scanned:
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                           else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
                if any(module.split('.')[-1] in ('state_plain', 'state_gap') for module in modules):
                    imports.append(str(path.relative_to(TOOLS)))
                if isinstance(node, ast.Call):
                    called = getattr(node.func, 'attr', getattr(node.func, 'id', ''))
                    if called == 'price' or (called in LAW_CALLS and path.name not in LAW_CALLS[called]):
                        calls.append(f'{path.relative_to(TOOLS)}:{node.lineno} {called}')
        self.assertEqual((imports, calls), ([], []))

    def test_no_state_class_prices(self) -> None:
        """The four state classes hold facts and payroll; none has a ``price`` method."""
        for kind in (state_quote.NoStateIncomeTax, state_quote.CaliforniaQuote, state_quote.KansasQuote,
                     shared_state_quote.SharedStateQuote):
            self.assertFalse(hasattr(kind, 'price'), kind.__name__)
        self.assertFalse(hasattr(state_quote.StateQuote, 'price'))

    def test_the_oracle_put_back_is_the_engine_before_s3(self) -> None:
        """With the plain classes put back the engine is stage S2: ``precision_moves.ENGINE`` uses this."""
        self.assertIs(moves.ENGINE['S2'], state_plain.undone)
