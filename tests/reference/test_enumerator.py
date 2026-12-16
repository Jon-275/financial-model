"""Attacks on the reference enumerator: each test fails if the rule it names is weakened."""
from __future__ import annotations

import inspect
import math
import unittest
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal as D, Inexact, localcontext
from fractions import Fraction as F

from enumerator import (ALLOWANCE, MAX_DOMAIN, Jump, LegalDraws, Selection, enumerate_non_contract_domain,
                        enumerate_requests, is_pure, legal_draws, legal_requests, non_contract_grid, paying_runs, pays,
                        uncovered_windows, unlisted_jumps)

TEN = legal_requests(D(10))


def where(paying: set[int], good: str = '1', bad: str = '-1') -> Callable[[D], D]:
    """Return a quote paying `good` at the listed requests and `bad` elsewhere."""
    return lambda request: D(good) if request in paying else D(bad)


def window(request: D) -> D:
    """Pay only on [4.2, 4.6]: no whole dollar lies inside."""
    return D(1) if D('4.2') <= request <= D('4.6') else D(-1)


class EnumeratorTest(unittest.TestCase):
    def setUp(self) -> None:
        """Run every test under an explicit context that traps inexact arithmetic."""
        manager = localcontext()
        context = manager.__enter__()
        context.prec = 50
        context.traps[Inexact] = True
        self.addCleanup(manager.__exit__, None, None, None)

    def test_linear_margin_returns_smallest_paying_and_the_one_below(self) -> None:
        result = enumerate_requests(lambda request: request - D('3.5'), TEN)
        self.assertEqual(result, Selection(True, D(4), D('0.5'), D(3), D('-0.5'), 11, 11, 7, 0, contract=True))

    def test_cliff_where_a_larger_request_fails_is_funded_and_counted(self) -> None:
        result = enumerate_requests(where({4}), TEN)
        self.assertEqual((result.funded, result.request, result.paying_count, result.later_failures), (True, D(4), 1, 6))

    def test_two_islands_choose_the_smaller_and_count_later_failures(self) -> None:
        result = enumerate_requests(where({2, 7}), TEN)
        self.assertEqual((result.request, result.below, result.below_margin), (D(2), D(1), D(-1)))
        self.assertEqual((result.paying_count, result.later_failures), (2, 7))

    def test_margin_of_exactly_zero_pays(self) -> None:
        result = enumerate_requests(lambda request: request - 5, TEN)
        self.assertEqual((result.funded, result.request, result.margin, result.below), (True, D(5), D(0), D(4)))

    def test_negative_zero_pays(self) -> None:
        result = enumerate_requests(where({5}, good='-0'), TEN)
        self.assertEqual((result.funded, result.request), (True, D(5)))
        self.assertTrue(result.margin.is_signed())

    def test_margin_of_minus_1e_7_is_unfunded_because_the_only_allowance_is_1e_9(self) -> None:
        result = enumerate_requests(where({5}, good='-1e-7'), TEN)
        self.assertEqual((result.funded, result.request, result.margin), (False, D(5), D('-1e-7')))
        self.assertEqual((result.below, result.below_margin, result.paying_count, result.later_failures), (None, None, 0, 0))
        self.assertEqual((result.allowance_count, result.allowance_requests, result.by_allowance), (0, (), False))

    def test_plateau_of_failures_returns_the_smallest_request(self) -> None:
        result = enumerate_requests(lambda request: D(-2), TEN)
        self.assertEqual((result.funded, result.request, result.margin, result.priced), (False, D(0), D(-2), 11))

    def test_best_failed_tie_goes_to_the_smaller_request(self) -> None:
        result = enumerate_requests(where({3, 8}, good='-1', bad='-2'), TEN)
        self.assertEqual((result.funded, result.request, result.margin), (False, D(3), D(-1)))

    def test_one_element_domain(self) -> None:
        zero = legal_requests(D(0))
        self.assertEqual(zero.requests, (D(0),))
        self.assertEqual(enumerate_requests(lambda request: D(0), zero),
                         Selection(True, D(0), D(0), None, None, 1, 1, 1, 0, contract=True))
        self.assertEqual(enumerate_requests(lambda request: D(-1), zero),
                         Selection(False, D(0), D(-1), None, None, 1, 1, 0, 0, contract=True))

    def test_paying_at_zero_has_nothing_below(self) -> None:
        result = enumerate_requests(lambda request: D(1), TEN)
        self.assertEqual((result.request, result.below, result.below_margin, result.paying_count), (D(0), None, None, 11))

    def test_empty_domain_and_negative_capacity_raise(self) -> None:
        for use in (enumerate_non_contract_domain, is_pure):
            with self.subTest(use=use.__name__), self.assertRaisesRegex(ValueError, 'domain is empty'):
                use(lambda request: D(1), ())
        for build in (legal_requests, non_contract_grid):
            with self.subTest(build=build.__name__), self.assertRaisesRegex(ValueError, 'negative'):
                build(D(-1))

    def test_error_from_the_quote_is_not_caught(self) -> None:
        with self.assertRaises(ZeroDivisionError):
            enumerate_requests(lambda request: D(1 // 0), TEN)

    def test_margin_must_be_a_finite_decimal(self) -> None:
        for bad in (-3.5, 1, True, D('NaN'), D('Infinity'), None):
            with self.subTest(margin=bad), self.assertRaises(TypeError):
                enumerate_requests(lambda request: bad, TEN)

    def test_non_contract_domain_must_be_exact_ascending_and_nonnegative(self) -> None:
        for bad in ((D(-1), D(0)), (D(2), D(1)), (D(1), D(1))):
            with self.subTest(domain=bad), self.assertRaises(ValueError):
                enumerate_non_contract_domain(lambda request: request, bad)
        for bad in ((0.0, 1.0), (0, 1), (D(0), D('NaN'))):
            with self.subTest(domain=bad), self.assertRaises(TypeError):
                enumerate_non_contract_domain(lambda request: D(1), bad)

    def test_capacity_between_steps_is_always_in_the_domain(self) -> None:
        domain = legal_requests(D('9.37'))
        self.assertEqual(domain.requests[-2:], (D(9), D('9.37')))
        self.assertEqual(len(domain.requests), 11)
        self.assertEqual(legal_requests(D('0.40')).requests, (D(0), D('0.40')))
        result = enumerate_requests(lambda request: request - D('9.2'), domain)
        self.assertEqual((result.funded, result.request, result.below), (True, D('9.37'), D(9)))

    def test_non_contract_grid_adds_extras_once_and_keeps_them_inside_capacity(self) -> None:
        self.assertEqual(non_contract_grid(D(2), [D('0.5'), D(1), D(2)]), (D(0), D('0.5'), D(1), D(2)))
        self.assertEqual(non_contract_grid(D(10)), TEN.requests)
        with self.assertRaises(ValueError):
            non_contract_grid(D(5), [D(6)])
        with self.assertRaises(TypeError):
            non_contract_grid(D(5), [4.6])
        for capacity, step in ((10.0, D(1)), (D('NaN'), D(1)), (D(10), 1)):
            with self.subTest(capacity=capacity, step=step), self.assertRaises(TypeError):
                non_contract_grid(capacity, step=step)
        with self.assertRaises(ValueError):
            non_contract_grid(D(10), step=D(0))

    def test_window_between_dollars_is_found_only_with_an_edge_and_is_reported_without_one(self) -> None:
        self.assertFalse(enumerate_requests(window, TEN).funded)
        self.assertEqual(uncovered_windows(window, TEN), [(D('4.20'), D('4.60'))])
        high = legal_draws(D(0), D(10), exhaustion=[D('4.6')])
        self.assertEqual(enumerate_requests(window, high).request, D('4.6'))
        self.assertEqual(uncovered_windows(window, high), [])
        both = enumerate_requests(window, legal_draws(D(0), D(10), exhaustion=[D('4.2'), D('4.6')]))
        self.assertEqual((both.request, both.below, both.paying_count, both.later_failures), (D('4.2'), D(4), 2, 6))

    def test_uncovered_windows_lists_every_missed_run_and_ignores_covered_ones(self) -> None:
        def quote(request: D) -> D:
            """Pay on [1.5, 1.6], on [3, 3.2] and on the last cents up to capacity 9.37."""
            runs = ((D('1.5'), D('1.6')), (D(3), D('3.2')), (D('9.3'), D('9.37')))
            return D(0) if any(low <= request <= high for low, high in runs) else D(-1)
        plain = legal_requests(D('9.37'))
        self.assertEqual(paying_runs(quote, plain),
                         [(D('1.50'), D('1.60')), (D('3.00'), D('3.20')), (D('9.30'), D('9.37'))])
        self.assertEqual(uncovered_windows(quote, plain), [(D('1.50'), D('1.60'))])
        self.assertEqual(uncovered_windows(quote, legal_draws(D(0), D('9.37'), exhaustion=[D('1.55')])), [])

    def test_uncovered_windows_sweeps_only_between_its_bounds(self) -> None:
        calls: list[D] = []

        def quote(request: D) -> D:
            """Record the request and pay on [4.2, 4.6] and on [150000.005, 150000.02]."""
            calls.append(request)
            return D(0) if D('4.2') <= request <= D('4.6') or D('150000.005') <= request <= D('150000.02') else D(-1)
        legal = legal_requests(D(199_250))
        with self.assertRaisesRegex(ValueError, 'sweep of 19925001 cents exceeds 1000000'):
            uncovered_windows(quote, legal)
        with self.assertRaisesRegex(ValueError, 'exceeds 1000000'):
            uncovered_windows(quote, legal, low=D(0), high=D(10_000))
        self.assertEqual(calls, [])
        self.assertEqual(uncovered_windows(quote, legal, D(149_999), D('150000.015')),
                         [(D('150000.01'), D('150000.015'))])
        self.assertEqual((calls[0], calls[-1], len(calls)), (D(149_999), D('150000.015'), 103))
        self.assertEqual(uncovered_windows(quote, legal, D('150000.005'), D(150_001)),
                         [(D('150000.005'), D('150000.02'))])
        self.assertEqual(uncovered_windows(quote, legal, high=D(4)), [])
        self.assertEqual(uncovered_windows(quote, legal, D('4.5'), D('4.5')), [(D('4.5'), D('4.5'))])
        self.assertEqual(uncovered_windows(quote, legal_requests(D('9999.99'))), [(D('4.20'), D('4.60'))])
        for low, high in ((D(-1), D(5)), (D(6), D(5)), (D(5), D(199_251))):
            with self.subTest(low=low, high=high), self.assertRaisesRegex(ValueError, 'must lie inside'):
                uncovered_windows(quote, legal, low, high)
        for low, high in ((0, D(5)), (D(0), 5.0), (D('NaN'), D(5))):
            with self.subTest(low=low, high=high), self.assertRaises(TypeError):
                uncovered_windows(quote, legal, low, high)

    def test_quadratic_margin_from_the_plan(self) -> None:
        def quad(shift: int) -> Callable[[D], D]:
            """Return margin -0.01 x^2 + 2x - 75 - shift, which pays on a middle interval only."""
            return lambda request: D('-0.01') * request * request + 2 * request - 75 - shift
        result = enumerate_requests(quad(0), legal_requests(D(200)))
        self.assertEqual((result.request, result.margin, result.below, result.below_margin), (D(50), D(0), D(49), D('-1.01')))
        self.assertEqual((result.paying_count, result.later_failures), (101, 50))
        failed = enumerate_requests(quad(26), legal_requests(D(200)))
        self.assertEqual((failed.funded, failed.request, failed.margin), (False, D(100), D(-1)))

    def test_every_request_is_quoted_exactly_once_in_ascending_order(self) -> None:
        calls: list[D] = []

        def quote(request: D) -> D:
            """Record the request and pay from the first element on."""
            calls.append(request)
            return request
        result = enumerate_requests(quote, TEN)
        self.assertEqual(calls, list(TEN.requests))
        self.assertEqual((result.priced, result.domain_size), (11, 11))

    def test_domain_size_is_capped(self) -> None:
        self.assertEqual(MAX_DOMAIN, 1_000_000)
        self.assertEqual(len(legal_requests(D(MAX_DOMAIN - 1)).requests), MAX_DOMAIN)
        for capacity in (D(MAX_DOMAIN), D('1e30')):
            with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                legal_requests(capacity)
        for capacity, step in ((D(MAX_DOMAIN), D(1)), (D('1e30'), D(1)), (D(10001), D('0.01'))):
            with self.subTest(capacity=capacity, step=step), self.assertRaises(ValueError):
                non_contract_grid(capacity, step=step)
        with self.assertRaises(ValueError):
            non_contract_grid(D(MAX_DOMAIN - 1), [D('0.5')])
        with self.assertRaises(ValueError):
            legal_draws(D(0), D(MAX_DOMAIN - 1), exhaustion=[D('0.5')])

    def test_step_arithmetic_that_would_round_raises(self) -> None:
        with localcontext() as context:
            context.prec = 5
            context.traps[Inexact] = False
            with self.assertRaises(Inexact):
                non_contract_grid(D(3), step=D('0.1234567'))

    def test_a_cent_that_would_round_raises(self) -> None:
        """At a low precision a whole cent of the total draw is never rounded away: the edge raises."""
        with localcontext() as context:
            context.prec = 5
            context.traps[Inexact] = False
            with self.assertRaises(Inexact):
                legal_draws(D('1000'), D('1'), jumps=[D('1000.015')])

    def test_is_pure_detects_a_quote_that_changes_its_answer(self) -> None:
        seen: list[D] = []

        def impure(request: D) -> D:
            """Return a margin that depends on how many quotes came before."""
            seen.append(request)
            return request - len(seen)
        self.assertTrue(is_pure(lambda request: request - 5, TEN))
        self.assertFalse(is_pure(impure, TEN))


MC = D('100.25')
CAP = D(10)
BEYOND = math.nextafter(-ALLOWANCE, -math.inf)
KINDS = ((D, TEN), (F, legal_requests(F(10))), (float, legal_requests(10.0)))


def marked(margins: dict[D, D], other: D = D(-1)) -> Callable[[D], D]:
    """Return a quote with the listed margins at the listed draws and `other` elsewhere."""
    return lambda draw: margins.get(draw, other)


def sliver(low: str, high: str) -> Callable[[D], D]:
    """Return a quote that pays 1 strictly inside [low, high] bounds given as text, and -1 elsewhere."""
    return lambda draw: D(1) if D(low) <= draw <= D(high) else D(-1)


class FundingContractTest(unittest.TestCase):
    """The funding contract of the design record: the allowance, the legal set and the sweeps."""

    def test_margin_of_exactly_minus_1e_9_pays_and_is_counted_in_every_arithmetic(self) -> None:
        for kind, domain in KINDS:
            edge = kind(-ALLOWANCE)
            with self.subTest(kind=kind.__name__):
                result = enumerate_requests(lambda draw: edge if draw == 5 else kind(-1), domain)
                self.assertEqual((result.funded, result.request, result.margin, result.below, result.below_margin),
                                 (True, 5, edge, 4, -1))
                self.assertEqual((result.paying_count, result.allowance_count, result.allowance_requests,
                                  result.by_allowance), (1, 1, (kind(5),), True))

    def test_margin_just_beyond_minus_1e_9_does_not_pay(self) -> None:
        for kind, domain in KINDS:
            beyond = kind(BEYOND)
            with self.subTest(kind=kind.__name__):
                result = enumerate_requests(lambda draw: beyond if draw == 5 else kind(-1), domain)
                self.assertEqual((result.funded, result.request, result.margin), (False, 5, beyond))
                self.assertEqual((result.paying_count, result.allowance_count, result.by_allowance), (0, 0, False))

    def test_decimal_threshold_is_the_double_1e_9_and_not_the_decimal_1e_9(self) -> None:
        self.assertGreater(D(ALLOWANCE), D('1e-9'))
        self.assertTrue(pays(D('-1e-9')))
        self.assertTrue(pays(D('-1.00000000000000003e-9')))
        self.assertTrue(pays(D(-ALLOWANCE)))
        self.assertFalse(pays(D('-1.0000000000000001e-9')))
        self.assertFalse(pays(D(BEYOND)))
        self.assertTrue(pays(F(-ALLOWANCE)))
        self.assertFalse(pays(F(-ALLOWANCE) - F(1, 10 ** 40)))
        with self.assertRaises(TypeError):
            pays(0)

    def test_allowance_cases_are_counted_whether_or_not_one_is_chosen(self) -> None:
        later = enumerate_requests(marked({D(2): D(1), D(7): D('-5e-10'), D(9): D('-0')}), TEN)
        self.assertEqual((later.request, later.paying_count, later.later_failures), (D(2), 3, 6))
        self.assertEqual((later.allowance_count, later.allowance_requests, later.by_allowance), (1, (D(7),), False))
        first = enumerate_requests(marked({D(3): D('-5e-10'), D(4): D(1), D(6): D(-ALLOWANCE)}), TEN)
        self.assertEqual((first.request, first.margin, first.by_allowance), (D(3), D('-5e-10'), True))
        self.assertEqual((first.allowance_count, first.allowance_requests), (2, (D(3), D(6))))
        below = enumerate_requests(marked({D(4): D(BEYOND), D(5): D(0)}), TEN)
        self.assertEqual((below.request, below.below, below.below_margin, below.allowance_count),
                         (D(5), D(4), D(BEYOND), 0))

    def test_float_edge_is_k_over_100_and_never_the_mandatory_amount_plus_a_request(self) -> None:
        mandatory, cents = 1234.56, 533062
        self.assertEqual(repr(cents / 100), '5330.62')
        self.assertEqual(repr(mandatory + (cents / 100 - mandatory)), '5330.619999999999')
        legal = legal_draws(mandatory, 5000.0, jumps=[5330.615])
        self.assertEqual((legal.edges, legal.dropped_edges), ((5330.61, 5330.62), ()))
        self.assertIn(cents / 100, legal.requests)
        self.assertNotIn(mandatory + (cents / 100 - mandatory), legal.requests)
        self.assertEqual((legal.requests[:2], legal.requests[-1], len(legal.requests)),
                         ((mandatory, mandatory + 1), mandatory + 5000.0, 5003))
        result = enumerate_requests(lambda draw: 1.0 if draw >= 5330.62 else -1.0, legal)
        self.assertEqual((result.request, result.below), (5330.62, 5330.61))

    def test_whole_dollars_are_the_mandatory_amount_plus_n_and_capacity_is_always_legal(self) -> None:
        legal = legal_draws(MC, D('9.5'))
        self.assertEqual(legal.requests, tuple(MC + n for n in range(10)) + (D('109.75'),))
        self.assertEqual((legal.mandatory, legal.top, legal.edges), (MC, D('109.75'), ()))

    def test_edge_cent_outside_the_range_is_dropped_and_named_without_raising(self) -> None:
        legal = legal_draws(MC, CAP, jumps=[D('100.253'), D('110.251'), Jump(D(500), 'left'), D('99.999')])
        self.assertEqual(legal.edges, (D('100.26'), D('110.25')))
        self.assertEqual(legal.dropped_edges, (D('99.99'), D(100), D('100.25'), D('110.26'), D(500), D('500.01')))
        self.assertEqual(len(legal.requests), 12)
        self.assertEqual((legal.requests[0], legal.requests[1], legal.requests[-1]), (MC, D('100.26'), D('110.25')))

    def test_exhaustion_points_that_are_not_whole_cents_are_legal(self) -> None:
        legal = legal_draws(MC, CAP, exhaustion=[D('103.4567891'), MC, D('110.25')])
        self.assertEqual(len(legal.requests), 12)
        result = enumerate_requests(lambda draw: draw - D('103.4'), legal)
        self.assertEqual((result.request, result.margin, result.below), (D('103.4567891'), D('0.0567891'), D('103.25')))
        thirds = legal_draws(F(401, 4), F(10), exhaustion=[F(310, 3)])
        self.assertIn(F(310, 3), thirds.requests)
        for point in (D('110.26'), D('100.24')):
            with self.subTest(point=point), self.assertRaisesRegex(ValueError, 'exhaustion point .* is outside'):
                legal_draws(MC, CAP, exhaustion=[point])
        with self.assertRaises(TypeError):
            legal_draws(MC, CAP, exhaustion=[103.45])

    def test_jump_on_a_cent_needs_an_owner_and_the_owner_picks_the_two_cents(self) -> None:
        def edges(jump: object) -> tuple[D, ...]:
            """Return the edges kept for one jump."""
            return legal_draws(MC, CAP, jumps=[jump]).edges
        self.assertEqual(edges(Jump(D('104.20'), 'left')), (D('104.20'), D('104.21')))
        self.assertEqual(edges(Jump(D('104.20'), 'right')), (D('104.19'), D('104.20')))
        self.assertEqual(edges(Jump(D('104.20000005'), 'right')), (D('104.19'), D('104.20')))
        self.assertEqual(edges(Jump(D('104.19999995'), 'left')), (D('104.20'), D('104.21')))
        self.assertEqual(edges(D('104.2000002')), (D('104.20'), D('104.21')))
        self.assertEqual(edges(D('104.1999998')), (D('104.19'), D('104.20')))
        for bare in (D('104.20'), D('104.20000005'), D('104.19999995')):
            with self.subTest(bare=bare), self.assertRaisesRegex(ValueError, 'which piece owns the cent'):
                edges(bare)
        with self.assertRaisesRegex(ValueError, 'jump owner'):
            edges(Jump(D('104.203'), 'middle'))
        on_cent = F(10420, 100) + F(1e-7)
        with self.assertRaisesRegex(ValueError, 'which piece owns the cent'):
            legal_draws(F(401, 4), F(10), jumps=[on_cent])
        self.assertEqual(legal_draws(F(401, 4), F(10), jumps=[on_cent + F(1, 10 ** 20)]).edges,
                         (F(10420, 100), F(10421, 100)))

    def test_two_jumps_under_a_cent_apart_share_edges_and_a_window_between_them_is_not_seen(self) -> None:
        legal = legal_draws(MC, CAP, jumps=[D('104.203'), D('104.207')])
        self.assertEqual((legal.edges, len(legal.requests)), ((D('104.20'), D('104.21')), 13))
        quote = sliver('104.204', '104.206')
        result = enumerate_requests(quote, legal)
        self.assertEqual((result.funded, result.request), (False, MC))
        self.assertEqual(uncovered_windows(quote, legal), [])
        self.assertEqual(unlisted_jumps(quote, legal_draws(MC, CAP)), [])

    def test_window_narrower_than_a_cent_is_funded_only_when_an_edge_lies_inside(self) -> None:
        mandatory = D('100.253')
        quote = sliver('104.258', '104.262')
        self.assertFalse(any(pays(quote(mandatory + D(cents).scaleb(-2))) for cents in range(1001)))
        with_edges = legal_draws(mandatory, CAP, jumps=[D('104.258'), D('104.262')])
        self.assertEqual(with_edges.edges, (D('104.25'), D('104.26'), D('104.27')))
        funded = enumerate_requests(quote, with_edges)
        self.assertEqual((funded.funded, funded.request, funded.below, funded.paying_count),
                         (True, D('104.26'), D('104.253'), 1))
        self.assertEqual(uncovered_windows(quote, with_edges), [])
        self.assertEqual(unlisted_jumps(quote, with_edges), [])
        plain = legal_draws(mandatory, CAP)
        self.assertFalse(enumerate_requests(quote, plain).funded)
        self.assertEqual(uncovered_windows(quote, plain), [(D('104.26'), D('104.26'))])
        self.assertEqual(unlisted_jumps(quote, plain),
                         [(D('104.25'), D('104.26'), F(2)), (D('104.26'), D('104.27'), F(-2))])
        self.assertEqual(unlisted_jumps(quote, legal_draws(mandatory, CAP, jumps=[D('104.258')])),
                         [(D('104.26'), D('104.27'), F(-2))])

    def test_sweep_runs_over_cents_of_the_total_draw_between_m_and_m_plus_c(self) -> None:
        calls: list[D] = []

        def quote(draw: D) -> D:
            """Record the draw and never pay."""
            calls.append(draw)
            return D(-1)
        mandatory = D('100.253')
        domain = legal_draws(mandatory, D(1))
        self.assertEqual(uncovered_windows(quote, domain), [])
        self.assertEqual((calls[0], calls[1], calls[-2], calls[-1], len(calls)),
                         (mandatory, D('100.26'), D('101.25'), D('101.253'), 102))
        for low, high in ((D(100), None), (None, D('101.26')), (D('101.2'), D('101.1'))):
            with self.subTest(low=low, high=high), self.assertRaisesRegex(ValueError, 'must lie inside'):
                uncovered_windows(quote, domain, low, high)
        for low, high in ((100.3, None), (None, F(101))):
            with self.subTest(low=low, high=high), self.assertRaises(TypeError):
                uncovered_windows(quote, domain, low, high)

    def test_sweep_uses_the_same_allowance_as_the_selection(self) -> None:
        domain = legal_draws(MC, CAP)

        def inside(margin: D) -> Callable[[D], D]:
            """Return a quote with the given margin on [104.4, 104.6] and -1 elsewhere."""
            return lambda draw: margin if D('104.4') <= draw <= D('104.6') else D(-1)
        self.assertEqual(uncovered_windows(inside(D(-ALLOWANCE)), domain), [(D('104.40'), D('104.60'))])
        self.assertEqual(uncovered_windows(inside(D(BEYOND)), domain), [])

    def test_positive_jump_is_funded_at_the_cent_above_it_and_is_reported_when_unlisted(self) -> None:
        def quote(draw: D) -> D:
            """Fail by about six dollars up to 104.337, then pay from there on."""
            return draw - 110 if draw <= D('104.337') else draw - D('104.3')
        with_jump = legal_draws(MC, CAP, jumps=[D('104.337')])
        listed = enumerate_requests(quote, with_jump)
        self.assertEqual((listed.request, listed.margin, listed.below, listed.below_margin),
                         (D('104.34'), D('0.04'), D('104.33'), D('-5.67')))
        plain = legal_draws(MC, CAP)
        self.assertEqual(enumerate_requests(quote, plain).request, D('105.25'))
        self.assertEqual(uncovered_windows(quote, plain), [])
        self.assertEqual(unlisted_jumps(quote, plain), [(D('104.33'), D('104.34'), F('5.71'))])
        self.assertEqual(unlisted_jumps(quote, with_jump), [])

    def test_unlisted_jumps_tolerance_slope_limit_and_blind_spot(self) -> None:
        def step(size: str) -> Callable[[D], D]:
            """Return a quote that is -1 up to 104.30 and -1 plus `size` above it."""
            return lambda draw: D(-1) if draw <= D('104.30') else D(-1) + D(size)

        def missed(quote: Callable[[D], D], jumps: list[object], *rest: object) -> list[tuple[D, D, F]]:
            """Return the unlisted jumps of a quote over a legal set built from the given jumps."""
            return unlisted_jumps(quote, legal_draws(MC, CAP, jumps=jumps), *rest)
        found = [(D('104.30'), D('104.31'), F(2))]
        self.assertEqual(missed(step('2'), [D('104.203')]), found)
        self.assertEqual(missed(step('2'), [D('104.31001')]), found)
        for jump in (Jump(D('104.30'), 'left'), D('104.305'), Jump(D('104.29999995'), 'left'),
                     Jump(D('104.31000005'), 'left')):
            with self.subTest(jump=jump):
                self.assertEqual(missed(step('2'), [jump]), [])
        self.assertEqual(missed(step('0.02'), []), [])
        self.assertEqual(missed(step('0.0201'), []), [(D('104.30'), D('104.31'), F('0.0201'))])
        steep = missed(lambda draw: 3 * draw - 320, [], D(104), D('104.05'))
        self.assertEqual(len(steep), 5)
        self.assertEqual(missed(lambda draw: 3 * draw - 320, [], D(104), D('104.05'), F(3)), [])
        self.assertEqual(missed(lambda draw: draw - 105, []), [])

    def test_no_draw_is_needed_when_the_mandatory_amount_pays(self) -> None:
        only = legal_draws(MC, D(0))
        self.assertEqual(only.requests, (MC,))
        self.assertEqual(enumerate_requests(lambda draw: D(0), only),
                         Selection(True, MC, D(0), None, None, 1, 1, 1, 0, contract=True))
        result = enumerate_requests(lambda draw: draw - MC, legal_draws(MC, CAP))
        self.assertEqual((result.request, result.margin, result.below, result.paying_count), (MC, D(0), None, 11))

    def test_best_failed_is_the_largest_margin_and_ties_go_to_the_smaller_legal_request(self) -> None:
        domain = legal_draws(MC, CAP, exhaustion=[D('103.5')], jumps=[D('107.777')])
        tie = enumerate_requests(marked({D('103.5'): D(-1), D('107.78'): D(-1)}, D(-2)), domain)
        self.assertEqual((tie.funded, tie.request, tie.margin), (False, D('103.5'), D(-1)))
        near = enumerate_requests(marked({D('103.5'): D(-1), D('107.78'): D('-0.9999999999')}, D(-2)), domain)
        self.assertEqual((near.request, near.margin), (D('107.78'), D('-0.9999999999')))
        flat = enumerate_requests(lambda draw: D(BEYOND), domain)
        self.assertEqual((flat.funded, flat.request), (False, MC))

    def test_returned_request_is_legal_and_no_smaller_legal_request_pays(self) -> None:
        legal = legal_draws(MC, CAP, exhaustion=[D('103.4567891')], jumps=[D('104.337'), D('107.777')])
        domain = legal.requests
        quotes = (sliver('104.33', '104.34'), sliver('0', '1'), lambda draw: draw - D('103.4'),
                  marked({D('107.78'): D(-ALLOWANCE), D('109.25'): D(1)}), lambda draw: D(BEYOND))
        funded = 0
        for index, quote in enumerate(quotes):
            with self.subTest(quote=index):
                result = enumerate_requests(quote, legal)
                self.assertTrue(result.contract)
                self.assertIn(result.request, domain)
                smaller = [draw for draw in domain if draw < result.request]
                self.assertFalse(any(pays(quote(draw)) for draw in (smaller if result.funded else domain)))
                self.assertEqual(result.funded, pays(result.margin))
                self.assertEqual(result.below, (smaller[-1] if smaller else None) if result.funded else None)
                funded += result.funded
        self.assertEqual(funded, 3)

    def test_one_call_uses_one_arithmetic_and_rejects_the_rest(self) -> None:
        self.assertEqual(legal_requests(3.0).requests, (0.0, 1.0, 2.0, 3.0))
        self.assertEqual(enumerate_requests(lambda draw: draw - 1.5, legal_requests(3.0)).request, 2.0)
        self.assertEqual(legal_draws(F(1, 3), F(2)).requests, (F(1, 3), F(4, 3), F(7, 3)))
        for mandatory, capacity in ((D(1), 10.0), (1, D(10)), (F(1), D(10)), (float('nan'), 1.0), (True, D(1))):
            with self.subTest(mandatory=mandatory, capacity=capacity), self.assertRaises(TypeError):
                legal_draws(mandatory, capacity)
        with self.assertRaises(TypeError):
            legal_draws(MC, CAP, jumps=[104.337])
        with self.assertRaises(TypeError):
            enumerate_requests(lambda draw: D(1), legal_requests(3.0))
        for mandatory, capacity in ((D(-1), D(1)), (D(1), D(-1))):
            with self.subTest(mandatory=mandatory, capacity=capacity), self.assertRaisesRegex(ValueError, 'negative'):
                legal_draws(mandatory, capacity)
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            legal_draws(D(0), D(MAX_DOMAIN))
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            legal_draws(D(0), D(MAX_DOMAIN - 1), jumps=[D('0.555')])
        with localcontext() as context:
            context.prec = 5
            with self.assertRaises(Inexact):
                legal_draws(D('100.2534'), D(3))

    def test_sweep_range_comes_from_the_legal_set_so_the_mandatory_amount_cannot_be_left_out(self) -> None:
        legal = legal_draws(D(1000), D(5))
        quote = marked({D('1002.50'): D(1)})
        self.assertFalse(enumerate_requests(quote, legal).funded)
        only = [(D('1002.50'), D('1002.50'))]
        self.assertEqual(uncovered_windows(quote, legal), only)
        self.assertEqual(paying_runs(quote, legal), only)
        self.assertEqual(unlisted_jumps(quote, legal),
                         [(D('1002.49'), D('1002.50'), F(2)), (D('1002.50'), D('1002.51'), F(-2))])
        for sweep in (uncovered_windows, paying_runs, unlisted_jumps):
            self.assertNotIn('mandatory', inspect.signature(sweep).parameters)
            self.assertNotIn('capacity', inspect.signature(sweep).parameters)
            for bad in (legal.requests, D(5), replace(legal, mandatory=D(0), top=D(5))):
                with self.subTest(sweep=sweep.__name__, bad=type(bad).__name__):
                    with self.assertRaisesRegex(TypeError, 'built by legal_draws'):
                        sweep(quote, bad)
            with self.subTest(sweep=sweep.__name__), self.assertRaises(TypeError):
                sweep(quote, D(5), legal.requests)

    def test_only_a_legal_set_built_by_legal_draws_gives_a_contract_answer(self) -> None:
        quote = marked({D('2.5'): D(1)})
        legal = legal_requests(D(5))
        self.assertIsInstance(legal, LegalDraws)
        self.assertEqual(legal, legal_draws(D(0), D(5)))
        self.assertEqual(list(inspect.signature(legal_requests).parameters), ['capacity'])
        self.assertEqual(list(inspect.signature(legal_draws).parameters), ['mandatory', 'capacity', 'exhaustion', 'jumps'])
        answer = enumerate_requests(quote, legal)
        self.assertEqual((answer.funded, answer.contract), (False, True))
        with self.assertRaises(TypeError):
            legal_requests(D(5), step=D('0.01'))
        with self.assertRaises(TypeError):
            legal_requests(D(5), [D('2.5')])
        cents = non_contract_grid(D(5), step=D('0.01'))
        extra = non_contract_grid(D(5), [D('2.5')])
        forged = (replace(legal, requests=extra), LegalDraws(extra, (), (), D(0), D(5)))
        for grid in (cents, extra, legal.requests, list(legal.requests)) + forged:
            with self.subTest(grid=type(grid).__name__, size=len(getattr(grid, 'requests', grid))):
                with self.assertRaisesRegex(TypeError, 'built by legal_draws'):
                    enumerate_requests(quote, grid)
        for copy in forged:
            with self.assertRaisesRegex(TypeError, 'built by legal_draws'):
                is_pure(quote, copy)
        for grid in (cents, extra):
            free = enumerate_non_contract_domain(quote, grid)
            self.assertEqual((free.funded, free.request, free.contract), (True, D('2.5'), False))
        self.assertFalse(Selection(True, D(1), D(0), None, None, 1, 1, 1, 0).contract)

    def test_window_is_covered_only_by_a_legal_request_that_pays(self) -> None:
        legal = legal_draws(D('0.005'), D(3))
        self.assertIn(D('2.005'), legal.requests)
        failing = marked({D('2.00'): D(1), D('2.01'): D(1)})
        self.assertFalse(enumerate_requests(failing, legal).funded)
        self.assertEqual(uncovered_windows(failing, legal), [(D('2.00'), D('2.01'))])
        paying = marked({D('2.00'): D(1), D('2.005'): D(-ALLOWANCE), D('2.01'): D(1)})
        self.assertEqual(enumerate_requests(paying, legal).request, D('2.005'))
        self.assertEqual(uncovered_windows(paying, legal), [])
        self.assertEqual(paying_runs(paying, legal), [(D('2.00'), D('2.01'))])
        calls: list[D] = []

        def counted(draw: D) -> D:
            """Record the draw, then price it with the failing quote."""
            calls.append(draw)
            return failing(draw)
        uncovered_windows(counted, legal)
        self.assertEqual((len(calls), calls.count(D('2.005')), calls[-1]), (303, 1, D('2.005')))

    def test_float_whole_dollar_and_cent_can_differ_by_one_unit_and_report_a_false_window(self) -> None:
        mandatory, cent = 252.84, 25984 / 100
        dollar = mandatory + 7
        self.assertEqual((repr(dollar), repr(cent)), ('259.84000000000003', '259.84'))
        self.assertEqual(dollar, math.nextafter(cent, math.inf))

        def quote(draw: float) -> float:
            """Pay within a millionth of 259.84, so the whole dollar and the cent both pay."""
            return 1.0 if abs(draw - cent) < 1e-6 else -1.0
        plain = legal_draws(mandatory, 10.0)
        self.assertIn(dollar, plain.requests)
        self.assertNotIn(cent, plain.requests)
        funded = enumerate_requests(quote, plain)
        self.assertEqual((funded.funded, funded.request, funded.paying_count), (True, dollar, 1))
        self.assertEqual(uncovered_windows(quote, plain), [(cent, cent)])
        edged = legal_draws(mandatory, 10.0, jumps=[259.843])
        self.assertEqual(edged.edges, (cent, 259.85))
        self.assertEqual(len(edged.requests), len(plain.requests) + 2)
        both = enumerate_requests(quote, edged)
        self.assertEqual((both.request, both.paying_count), (cent, 2))
        self.assertEqual(uncovered_windows(quote, edged), [])
        exact = legal_draws(D('252.84'), D(10), jumps=[D('259.843')])
        self.assertEqual(len(exact.requests), len(plain.requests) + 1)
        self.assertEqual(uncovered_windows(lambda draw: D(1) if draw == D('259.84') else D(-1),
                                           legal_draws(D('252.84'), D(10))), [])


if __name__ == '__main__':
    unittest.main()
