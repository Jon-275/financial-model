"""Attacks on the reference enumerator: each test fails if the rule it names is weakened."""
from __future__ import annotations

import unittest
from collections.abc import Callable
from decimal import Decimal as D, Inexact, localcontext

from enumerator import MAX_DOMAIN, Selection, enumerate_requests, is_pure, legal_requests, uncovered_windows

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
        self.assertEqual(result, Selection(True, D(4), D('0.5'), D(3), D('-0.5'), 11, 11, 7, 0))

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

    def test_tiny_negative_margin_is_unfunded_because_there_is_no_tolerance(self) -> None:
        result = enumerate_requests(where({5}, good='-1e-7'), TEN)
        self.assertEqual((result.funded, result.request, result.margin), (False, D(5), D('-1e-7')))
        self.assertEqual((result.below, result.below_margin, result.paying_count, result.later_failures), (None, None, 0, 0))

    def test_plateau_of_failures_returns_the_smallest_request(self) -> None:
        result = enumerate_requests(lambda request: D(-2), TEN)
        self.assertEqual((result.funded, result.request, result.margin, result.priced), (False, D(0), D(-2), 11))

    def test_best_failed_tie_goes_to_the_smaller_request(self) -> None:
        result = enumerate_requests(where({3, 8}, good='-1', bad='-2'), TEN)
        self.assertEqual((result.funded, result.request, result.margin), (False, D(3), D(-1)))

    def test_one_element_domain(self) -> None:
        zero = legal_requests(D(0))
        self.assertEqual(zero, (D(0),))
        self.assertEqual(enumerate_requests(lambda request: D(0), zero), Selection(True, D(0), D(0), None, None, 1, 1, 1, 0))
        self.assertEqual(enumerate_requests(lambda request: D(-1), zero), Selection(False, D(0), D(-1), None, None, 1, 1, 0, 0))

    def test_paying_at_zero_has_nothing_below(self) -> None:
        result = enumerate_requests(lambda request: D(1), TEN)
        self.assertEqual((result.request, result.below, result.below_margin, result.paying_count), (D(0), None, None, 11))

    def test_empty_domain_and_negative_capacity_raise(self) -> None:
        for use in (enumerate_requests, is_pure):
            with self.subTest(use=use.__name__), self.assertRaisesRegex(ValueError, 'domain is empty'):
                use(lambda request: D(1), ())
        with self.assertRaisesRegex(ValueError, 'domain is empty'):
            uncovered_windows(lambda request: D(1), D(1), ())
        with self.assertRaisesRegex(ValueError, 'negative'):
            legal_requests(D(-1))

    def test_error_from_the_quote_is_not_caught(self) -> None:
        with self.assertRaises(ZeroDivisionError):
            enumerate_requests(lambda request: D(1 // 0), TEN)

    def test_margin_must_be_a_finite_decimal(self) -> None:
        for bad in (-3.5, 1, True, D('NaN'), D('Infinity'), None):
            with self.subTest(margin=bad), self.assertRaises(TypeError):
                enumerate_requests(lambda request: bad, TEN)

    def test_domain_must_be_exact_ascending_and_nonnegative(self) -> None:
        for bad in ((D(-1), D(0)), (D(2), D(1)), (D(1), D(1))):
            with self.subTest(domain=bad), self.assertRaises(ValueError):
                enumerate_requests(lambda request: request, bad)
        for bad in ((0.0, 1.0), (0, 1), (D(0), D('NaN'))):
            with self.subTest(domain=bad), self.assertRaises(TypeError):
                enumerate_requests(lambda request: D(1), bad)

    def test_capacity_between_steps_is_always_in_the_domain(self) -> None:
        domain = legal_requests(D('9.37'))
        self.assertEqual(domain[-2:], (D(9), D('9.37')))
        self.assertEqual(len(domain), 11)
        self.assertEqual(legal_requests(D('0.40')), (D(0), D('0.40')))
        result = enumerate_requests(lambda request: request - D('9.2'), domain)
        self.assertEqual((result.funded, result.request, result.below), (True, D('9.37'), D(9)))

    def test_extras_are_added_once_and_must_lie_inside_capacity(self) -> None:
        self.assertEqual(legal_requests(D(2), [D('0.5'), D(1), D(2)]), (D(0), D('0.5'), D(1), D(2)))
        with self.assertRaises(ValueError):
            legal_requests(D(5), [D(6)])
        with self.assertRaises(TypeError):
            legal_requests(D(5), [4.6])
        for capacity, step in ((10.0, D(1)), (D('NaN'), D(1)), (D(10), 1)):
            with self.subTest(capacity=capacity, step=step), self.assertRaises(TypeError):
                legal_requests(capacity, step=step)
        with self.assertRaises(ValueError):
            legal_requests(D(10), step=D(0))

    def test_window_between_dollars_is_found_only_with_an_edge_and_is_reported_without_one(self) -> None:
        self.assertFalse(enumerate_requests(window, TEN).funded)
        self.assertEqual(uncovered_windows(window, D(10), TEN), [(D('4.20'), D('4.60'))])
        high = legal_requests(D(10), [D('4.6')])
        self.assertEqual(enumerate_requests(window, high).request, D('4.6'))
        self.assertEqual(uncovered_windows(window, D(10), high), [])
        both = enumerate_requests(window, legal_requests(D(10), [D('4.2'), D('4.6')]))
        self.assertEqual((both.request, both.below, both.paying_count, both.later_failures), (D('4.2'), D(4), 2, 6))

    def test_uncovered_windows_lists_every_missed_run_and_ignores_covered_ones(self) -> None:
        def quote(request: D) -> D:
            """Pay on [1.5, 1.6], on [3, 3.2] and on the last cents up to capacity 9.37."""
            runs = ((D('1.5'), D('1.6')), (D(3), D('3.2')), (D('9.3'), D('9.37')))
            return D(0) if any(low <= request <= high for low, high in runs) else D(-1)
        self.assertEqual(uncovered_windows(quote, D('9.37'), (D(0), D(3))),
                         [(D('1.50'), D('1.60')), (D('9.30'), D('9.37'))])
        self.assertEqual(uncovered_windows(quote, D('9.37'), legal_requests(D('9.37'), [D('1.55')])), [])

    def test_uncovered_windows_sweeps_only_between_its_bounds(self) -> None:
        calls: list[D] = []

        def quote(request: D) -> D:
            """Record the request and pay on [4.2, 4.6] and on [150000.005, 150000.02]."""
            calls.append(request)
            return D(0) if D('4.2') <= request <= D('4.6') or D('150000.005') <= request <= D('150000.02') else D(-1)
        ends = (D(0), D(199_250))
        with self.assertRaisesRegex(ValueError, 'sweep of 19925001 cents exceeds 1000000'):
            uncovered_windows(quote, D(199_250), ends)
        with self.assertRaisesRegex(ValueError, 'exceeds 1000000'):
            uncovered_windows(quote, D(199_250), ends, low=D(0), high=D(10_000))
        self.assertEqual(calls, [])
        self.assertEqual(uncovered_windows(quote, D(199_250), ends, D(149_999), D('150000.015')),
                         [(D('150000.01'), D('150000.015'))])
        self.assertEqual((calls[0], calls[-1], len(calls)), (D(149_999), D('150000.015'), 103))
        self.assertEqual(uncovered_windows(quote, D(199_250), ends, D('150000.005'), D(150_001)),
                         [(D('150000.005'), D('150000.02'))])
        self.assertEqual(uncovered_windows(quote, D(199_250), ends, high=D(4)), [])
        self.assertEqual(uncovered_windows(quote, D(199_250), ends, D('4.5'), D('4.5')), [(D('4.5'), D('4.5'))])
        self.assertEqual(uncovered_windows(quote, D('9999.99'), ends[:1]), [(D('4.20'), D('4.60'))])
        for low, high in ((D(-1), D(5)), (D(6), D(5)), (D(5), D(199_251))):
            with self.subTest(low=low, high=high), self.assertRaisesRegex(ValueError, 'must lie inside'):
                uncovered_windows(quote, D(199_250), ends, low, high)
        with self.assertRaises(TypeError):
            uncovered_windows(quote, 199_250.0, ends, D(0), D(5))
        for low, high in ((0, D(5)), (D(0), 5.0), (D('NaN'), D(5))):
            with self.subTest(low=low, high=high), self.assertRaises(TypeError):
                uncovered_windows(quote, D(199_250), ends, low, high)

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
        self.assertEqual(calls, list(TEN))
        self.assertEqual((result.priced, result.domain_size), (11, 11))

    def test_domain_size_is_capped(self) -> None:
        self.assertEqual(MAX_DOMAIN, 1_000_000)
        self.assertEqual(len(legal_requests(D(MAX_DOMAIN - 1))), MAX_DOMAIN)
        for capacity, step in ((D(MAX_DOMAIN), D(1)), (D('1e30'), D(1)), (D(10001), D('0.01'))):
            with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                legal_requests(capacity, step=step)
        with self.assertRaises(ValueError):
            legal_requests(D(MAX_DOMAIN - 1), [D('0.5')])

    def test_step_arithmetic_that_would_round_raises(self) -> None:
        with localcontext() as context:
            context.prec = 5
            context.traps[Inexact] = False
            with self.assertRaises(Inexact):
                legal_requests(D(3), step=D('0.1234567'))

    def test_is_pure_detects_a_quote_that_changes_its_answer(self) -> None:
        seen: list[D] = []

        def impure(request: D) -> D:
            """Return a margin that depends on how many quotes came before."""
            seen.append(request)
            return request - len(seen)
        self.assertTrue(is_pure(lambda request: request - 5, TEN))
        self.assertFalse(is_pure(impure, TEN))


if __name__ == '__main__':
    unittest.main()
