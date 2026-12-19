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

U1 and U2 are held on both sides of the switch: at S3, the requests the engine with the
schedules makes, and at S2, the requests the engine makes with the plain classes put back
(``state_plain.undone``), each priced by the schedules as well. A funding search whose
amounts moved by float dust asks for other amounts at S2, so the two sides' requests differ.
Every population is measured on every run (about 50 s for both sides): the base plans, the
older plans, the 312 price paths, the 33 stress codes and the 2,000 release endings. The
stress codes and the release endings are the Example's, a Texas plan: their requests charge no
state tax (pinned at 0), so U2 holds there trivially.

The plain arithmetic is off the pricing path: no module under ``tools/`` imports the oracle,
imports a state law's own pricing function (``price``, ``estimate_missouri_tax``,
``chart_tax``, ``_price_kansas_year``, ``quote_kansas_resident``) from its law module by any
name, reads one as an attribute, or names one to ``getattr``; only the law modules
themselves do (``LAW_USES``). A planted aliased re-route is refused.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import funding_s3
import precision_moves as moves
import python_baseline as baseline
import saved_ledger
import state_gap
import state_plain
from risk_engine import shared_state_quote, state_quote, state_schedules
from risk_engine.shared_state_quote import SharedStateQuote
from risk_engine.state_quote import StateQuoteRequest, StateQuoteResult
from risk_engine.tax import TaxInputs, YearTax

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
# Requests, those charging state tax, and those with no gap, per side and population; worst share of the bound.
# Every request with a gap is an Oregon one: its chart is read from each band's floor, where the return adds a
# step for each band (oregon_shared_quote.py:141-143); California, Kansas and Missouri equal the return by hex. At S2
# the price paths' funding searches ask for other amounts, so their counts differ from S3's. The stress codes and
# the release endings are the Example's, a Texas plan: none of their requests charges state tax.
# Both sides price the Oregon amounts of the engine as it is: OR-1 (the Department of Revenue basis) moved the
# counts with no gap and nothing else. Before it: S3 households 15,953 and price paths 100,869; S2 households
# 15,953 and price paths 100,825. OR-2 (whole-dollar chart bases) moved them again, up, since a whole base
# leaves less float dust: after OR-1 they were S3 15,869 and 100,803, S2 15,876 and 100,851. Requests, those
# charging and every worst share are unchanged by either.
PINNED = {
    'S3': {
        'households': (40333, 17077, 16046, 0.03125),
        'older_plans': (52, 52, 52, 0.0),
        'price_paths': (269009, 107532, 101172, 0.0625),
        'stress_codes': (32682, 0, 0, 0.0),
        moves.ENDINGS: (1822225, 0, 0, 0.0),
    },
    'S2': {
        'households': (40333, 17077, 16103, 0.03125),
        'older_plans': (52, 52, 52, 0.0),
        'price_paths': (269009, 107532, 101275, 0.0625),
        'stress_codes': (32682, 0, 0, 0.0),
        moves.ENDINGS: (1822225, 0, 0, 0.0),
    },
}
# A state law's own pricing functions: the plain twins of the schedules. Only the modules named (paths under
# tools/) may use each; the generator's ``chart_tax`` writes the workbook's formula text, not a price.
LAW_MODULES = ('kansas_shared_quote', 'oregon_shared_quote', 'missouri_shared_quote', 'missouri_tax', 'kansas_tax')
LAW_USES = {'price': {'risk_engine/kansas_shared_quote.py', 'risk_engine/oregon_shared_quote.py',
                      'risk_engine/missouri_shared_quote.py'},
            'estimate_missouri_tax': {'risk_engine/missouri_tax.py'},
            'chart_tax': {'risk_engine/missouri_shared_quote.py', 'missouri_state_quote.py'},
            '_price_kansas_year': {'risk_engine/kansas_tax.py'},
            'quote_kansas_resident': {'risk_engine/kansas_shared_quote.py', 'risk_engine/kansas_tax.py'}}
ORACLE = ('state_plain', 'state_gap')
SEEN: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how many requests were held, so a figure in a description comes from a run."""
    print(f'\nstate gap: {SEEN["requests"]} priced requests held to U1 and U2 on both sides of the switch '
          f'({SEEN["charging"]} charging state tax, {SEEN["exact"]} with no gap), worst share of the bound '
          f'{SEEN.get("worst", 0)}')


def held(case: TestCase, side: str, population: str, gaps: state_gap.Gaps) -> None:
    """Hold one population at one side to U1, U2 and its pinned counts."""
    requests, charging, exact, worst = PINNED[side][population]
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
        """All five populations, at S3 and at S2: the requests of both engines hold U1 and U2."""
        for side in state_gap.SIDES:
            found = state_gap.measure(side=side)
            self.assertEqual(tuple(found), state_gap.POPULATIONS)
            for population in state_gap.POPULATIONS:
                with self.subTest(side=side, population=population):
                    held(self, side, population, found[population])
                    print(f'\nstate gap {side} {population}: {found[population].stored()}')
        inputs = saved_ledger.plan_inputs(baseline.read(baseline.EXAMPLE))
        self.assertIn(inputs.state_policy.jurisdiction, moves.UNTAXED)

    def test_the_s2_side_pays_the_plain_tax_and_the_s3_side_the_schedules(self) -> None:
        """At S2 the observed engine is the engine with the oracle put back; at S3 the engine with the S3 funding search."""
        name = 'x-or-single-loss-late-open'
        with state_plain.undone():
            before = moves.computed('households', name)
        with funding_s3.undone():
            after = moves.computed('households', name)
        self.assertNotEqual(before, after)
        for side, expected in (('S2', before), ('S3', after)):
            observer = state_gap.Observer(side)
            with state_plain.undone() if side == 'S2' else funding_s3.undone(), state_gap.observed(observer):
                observer.at('households', name)
                self.assertEqual(moves.computed('households', name), expected, side)
            self.assertGreater(observer.gaps['households'].charging, 0)
        with self.assertRaises(ValueError):
            state_gap.Observer('S1c')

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
        with funding_s3.undone(), state_gap.observed(observer):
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

        def plain_oregon(tax: YearTax, income: TaxInputs, request: StateQuoteRequest, share: float, *,
                         detail: bool) -> StateQuoteResult:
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

        def moved(state: state_quote.StateQuote, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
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


def law_findings(name: str, source: str) -> list[str]:
    """Name each place a module puts the plain arithmetic back on the pricing path.

    That is: an import of the oracle (``state_plain``, ``state_gap``); an import of a state law's
    own pricing function from its law module, under any name, into a module ``LAW_USES`` does
    not name; an attribute read or call of one, or ``getattr`` naming one, outside those
    modules; any call or attribute read of ``price`` outside the law modules.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                   else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
        if isinstance(node, ast.ImportFrom):
            modules += [alias.name for alias in node.names]
        if any(module.split('.')[-1] in ORACLE for module in modules):
            found.append(f'{name}:{node.lineno} imports the oracle')
        if isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[-1] in LAW_MODULES:
            found += [f'{name}:{node.lineno} imports {alias.name}' for alias in node.names
                      if (alias.name in LAW_USES and name not in LAW_USES[alias.name]) or alias.name == '*']
        used = (node.attr if isinstance(node, ast.Attribute)
                else node.func.id if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else '')
        if used in LAW_USES and name not in LAW_USES[used]:
            found.append(f'{name}:{node.lineno} uses {used}')
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
                and any(isinstance(arg, ast.Constant) and arg.value in LAW_USES for arg in node.args)):
            found.append(f'{name}:{node.lineno} getattr of a law price')
    return found


class ImportTests(TestCase):
    """The plain arithmetic is test-side only."""

    def test_nothing_under_tools_imports_the_oracle_or_calls_a_state_class_price(self) -> None:
        """No tool imports the oracle or puts a state law's own price on the pricing path, by any name."""
        scanned = sorted(TOOLS.rglob('*.py'))
        self.assertGreaterEqual(len(scanned), 44)
        found = [finding for path in scanned for finding in law_findings(path.relative_to(TOOLS).as_posix(), path.read_text())]
        self.assertEqual(found, [])

    def test_a_planted_re_route_is_refused(self) -> None:
        """Each way of putting the plain arithmetic back, aliased or not, is named."""
        planted = {
            'from .oregon_shared_quote import price as oregon_price\noregon_price(facts)\n': 'imports price',
            'from .missouri_tax import estimate_missouri_tax as tax\ntax(amounts)\n': 'imports estimate_missouri_tax',
            'from .missouri_shared_quote import chart_tax\n': 'imports chart_tax',
            'from .kansas_tax import _price_kansas_year as year\n': 'imports _price_kansas_year',
            'from .kansas_tax import *\n': 'imports *',
            'from . import oregon_shared_quote as o\nplain = o.price\nplain(facts)\n': 'uses price',
            'from . import missouri_tax\nmissouri_tax.estimate_missouri_tax(amounts)\n': 'uses estimate_missouri_tax',
            'from . import oregon_shared_quote as o\ngetattr(o, "price")(facts)\n': 'getattr of a law price',
            'state.price(request)\n': 'uses price',
            'import state_plain\n': 'imports the oracle',
            'from tests import state_gap\n': 'imports the oracle',
        }
        for source, named in planted.items():
            with self.subTest(source=source):
                found = law_findings('risk_engine/state_schedules.py', source)
                self.assertTrue(any(named in finding for finding in found), found)
        # The law modules themselves may use their own pricing functions.
        self.assertEqual(law_findings('risk_engine/kansas_shared_quote.py', 'from .kansas_tax import quote_kansas_resident\n'), [])
        self.assertEqual(law_findings('risk_engine/missouri_shared_quote.py', 'chart_tax(taxable, scale)\n'), [])

    def test_no_state_class_prices(self) -> None:
        """The four state classes hold facts and payroll; none has a ``price`` method."""
        for kind in (state_quote.NoStateIncomeTax, state_quote.CaliforniaQuote, state_quote.KansasQuote,
                     shared_state_quote.SharedStateQuote):
            self.assertFalse(hasattr(kind, 'price'), kind.__name__)
        self.assertFalse(hasattr(state_quote.StateQuote, 'price'))

    def test_the_oracle_put_back_is_the_engine_before_s3(self) -> None:
        """With the plain classes put back the engine is stage S2: ``precision_moves.ENGINE`` uses this."""
        self.assertIs(moves.UNDONE['S2'], state_plain.undone)
