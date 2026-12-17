"""Measure the gap between the engine's state form and the plain state classes at every priced request.

Stage S3 made the schedules the engine's one state form (``state_schedules.price_state``).
``observed()`` wraps that function for the length of a ``with`` block: each request is priced
as the engine prices it, and again by the plain state classes (``state_plain``), and
``Gaps`` keeps, for each population:

- ``requests``: every priced request; ``charging``: those whose state charges income tax;
- U1, ``u1_differs``: requests whose engine tax is not ``state_value`` on the request's
  measures by hex, or not the same by hex priced with and without the return's detail (the
  quote and the settled year read one number), must be 0;
- U2, the gap ``|schedule - plain|`` against ``GAP_ULPS`` units in the last place of the
  request's largest operand (federal AGI, taxable Social Security, the traditional draw,
  the conversion, the realized gain, federal capital income and the eligible federal tax):
  ``exact`` requests with no gap, ``worst_gap`` and ``worst_ratio`` (gap over the bound) with
  where each was met, ``over``, the requests above the bound (must be 0), and ``gaps_by_policy``,
  the requests with a gap counted by state policy.

The lead's ruling of 2026-12-16 names federal AGI, capacity, cash income and required
spending as the year's largest operand; capacity, cash income and required spending do not
enter the state tax, so this bound reads the request's own operands, which include the draw
and conversion that capacity bounds.

    PYTHONPATH=tools:tests python tests/state_gap.py

prints the gaps of the five populations; ``test_risk_state_gap`` holds them.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from math import ulp
from typing import Any
from unittest import mock

import precision_moves as moves
import python_baseline as baseline
import state_plain
from risk_engine import state_schedules
from risk_engine.state_quote import StateQuoteRequest, StateQuoteResult

# The U2 bound in units in the last place of the request's largest operand. Pinned; it may only fall.
GAP_ULPS = 4
POPULATIONS = ('households', 'older_plans', 'price_paths', 'stress_codes', moves.ENDINGS)


@dataclass
class Gaps:
    """What one population's priced requests show: counts, U1 differences and the U2 gap."""

    requests: int = 0
    charging: int = 0
    exact: int = 0
    u1_differs: int = 0
    worst_gap: float = 0.0
    worst_gap_at: str = ''
    worst_ratio: float = 0.0
    worst_ratio_at: str = ''
    over: int = 0
    gaps_by_policy: dict[str, int] = field(default_factory=dict)

    def stored(self) -> dict[str, Any]:
        """Return the gaps with each float by its decimal text."""
        return {name: repr(value) if isinstance(value, float) else value for name, value in vars(self).items()}


def largest_operand(measures: dict[str, float]) -> float:
    """Return the largest magnitude among the request's operands; the share kept is a ratio, not an amount."""
    return max(abs(value) for name, value in measures.items() if name != 'retained_share')


def bound(measures: dict[str, float]) -> float:
    """Return the U2 bound of one request: ``GAP_ULPS`` units in the last place of its largest operand."""
    return GAP_ULPS * ulp(largest_operand(measures))


class Observer:
    """Price each request as the engine does and keep its gaps against the plain state classes."""

    def __init__(self) -> None:
        """Start with no population chosen."""
        self.gaps: dict[str, Gaps] = {}
        self.population, self.plan = '', ''

    def at(self, population: str, plan: str) -> None:
        """Name the population and plan the next requests belong to."""
        self.population, self.plan = population, plan
        self.gaps.setdefault(population, Gaps())

    def price(self, price: Any, tax: Any, income: Any, request: StateQuoteRequest, share: float, *,
              detail: bool) -> StateQuoteResult:
        """Price as the engine does, then count the request against the plain arithmetic."""
        found: StateQuoteResult = price(tax, income, request, share, detail=detail)
        gaps = self.gaps[self.population]
        gaps.requests += 1
        if not tax.state.charges_state_tax:
            return found
        gaps.charging += 1
        measures = state_schedules.request_measures(request, share)
        other = price(tax, income, request, share, detail=not detail).income_tax
        if not found.income_tax.hex() == other.hex() == state_schedules.state_value(tax, income, measures).hex():
            gaps.u1_differs += 1
        plain = state_plain.price(tax.state, request, detail=False).income_tax
        gap = abs(found.income_tax - plain)
        gaps.exact += gap == 0
        if gap:
            policy = tax.state.policy.version
            gaps.gaps_by_policy[policy] = gaps.gaps_by_policy.get(policy, 0) + 1
        limit = bound(measures)
        ratio = gap / limit if limit else (0.0 if gap == 0 else float('inf'))
        where = f'{self.plan} {tax.tax_year}'
        if gap > gaps.worst_gap:
            gaps.worst_gap, gaps.worst_gap_at = gap, where
        if ratio > gaps.worst_ratio:
            gaps.worst_ratio, gaps.worst_ratio_at = ratio, f'{where} (largest operand {largest_operand(measures)!r})'
        gaps.over += ratio > 1
        return found


@contextmanager
def observed(observer: Observer) -> Iterator[Observer]:
    """Run the engine with every state request counted by ``observer``, for the length of the block."""
    price = state_schedules.price_state

    def counted(tax: Any, income: Any, request: StateQuoteRequest, share: float, *, detail: bool) -> StateQuoteResult:
        """Price and count one request."""
        return observer.price(price, tax, income, request, share, detail=detail)

    with mock.patch.object(state_schedules, 'price_state', counted):
        yield observer


def measure(populations: tuple[str, ...] = POPULATIONS, observer: Observer | None = None) -> dict[str, Gaps]:
    """Run each population on the engine as it is and return its gaps."""
    observer = observer or Observer()
    with observed(observer):
        for population in populations:
            observer.at(population, '')
            if population in moves.RECORDED:
                for name in moves.names(population):
                    observer.at(population, name)
                    moves.computed(population, name)
            elif population == 'price_paths':
                for name in moves.market_names(population):
                    observer.at(population, name)
                    moves.market_figures(population, name)
            elif population == 'stress_codes':
                observer.at(population, baseline.EXAMPLE)
                moves.market_figures(population, baseline.EXAMPLE)
            else:
                observer.at(population, baseline.EXAMPLE)
                for _ in moves.endings():
                    pass
    return observer.gaps


def main() -> None:
    """Print each population's gaps."""
    for population in POPULATIONS:
        start = time.time()
        found = measure((population,))[population]
        print(f'{population}: {found.requests} requests, {found.charging} charging state tax, {found.exact} with no gap; '
              f'U1 differs {found.u1_differs}; largest gap {found.worst_gap!r} at {found.worst_gap_at or "none"}; '
              f'worst share of the U2 bound {found.worst_ratio!r} at {found.worst_ratio_at or "none"}; '
              f'over the bound {found.over} ({time.time() - start:.0f} s)')


if __name__ == '__main__':
    main()
