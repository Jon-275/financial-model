"""Measure the gap between the engine's state form and the plain state classes at every priced request.

Stage S3 made the schedules the engine's one state form (``state_schedules.price_state``).
``observed()`` wraps that function for the length of a ``with`` block: each request is priced
as the engine prices it, and again by the plain state classes (``state_plain``), and
``Gaps`` keeps, for each population. ``measure`` runs at either side of the switch: at
``S3`` the requests are the ones the engine with the schedules makes; at ``S2`` the plain
classes are put back (``state_plain.undone``), the engine pays the plain tax, and each request
it makes (a funding search that moved by float dust asks for other amounts) is priced by the
schedules as well, so U1 and U2 hold at every request of both engines:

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

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from math import ulp
from typing import Any
from unittest import mock

import funding_s3
import precision_moves as moves
import python_baseline as baseline
import state_plain
from risk_engine import state_schedules
from risk_engine.state_quote import StateQuoteRequest, StateQuoteResult

# The U2 bound in units in the last place of the request's largest operand. Pinned; it may only fall.
GAP_ULPS = 4
POPULATIONS = ('households', 'older_plans', 'price_paths', 'stress_codes', moves.ENDINGS)
# The two sides of the switch: the engine after S3 prices with the schedules, the engine at S2 with the plain classes.
SIDES = ('S3', 'S2')
# The schedule form itself, kept when this module is loaded: at S2 the engine's ``price_state`` is the plain one.
SCHEDULES = state_schedules.price_state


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

    def __init__(self, side: str = 'S3') -> None:
        """Start with no population chosen, observing the engine at ``side`` (``S3`` or ``S2``)."""
        if side not in SIDES:
            raise ValueError(f'The gap is measured at {SIDES}, not {side}.')
        self.side = side
        self.gaps: dict[str, Gaps] = {}
        self.population, self.plan = '', ''

    def at(self, population: str, plan: str) -> None:
        """Name the population and plan the next requests belong to."""
        self.population, self.plan = population, plan
        self.gaps.setdefault(population, Gaps())

    def price(self, price: Any, tax: Any, income: Any, request: StateQuoteRequest, share: float, *,
              detail: bool) -> StateQuoteResult:
        """Price as the engine does, then count the request's schedule tax against the plain arithmetic.

        At ``S3`` the engine's own price is the schedule form; at ``S2`` the engine pays the
        plain tax and the request is priced by the schedules (``SCHEDULES``) for the count.
        """
        found: StateQuoteResult = price(tax, income, request, share, detail=detail)
        gaps = self.gaps[self.population]
        gaps.requests += 1
        if not tax.state.charges_state_tax:
            return found
        gaps.charging += 1
        form = price if self.side == 'S3' else SCHEDULES
        schedule = found if self.side == 'S3' else form(tax, income, request, share, detail=detail)
        measures = state_schedules.request_measures(request, share)
        other = form(tax, income, request, share, detail=not detail).income_tax
        if not schedule.income_tax.hex() == other.hex() == state_schedules.state_value(tax, income, measures).hex():
            gaps.u1_differs += 1
        plain = state_plain.price(tax.state, request, detail=False).income_tax
        gap = abs(schedule.income_tax - plain)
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


def measure(populations: tuple[str, ...] = POPULATIONS, observer: Observer | None = None,
            side: str = 'S3') -> dict[str, Gaps]:
    """Run each population on the engine at ``side`` (S3, or with the plain classes put back) and return its gaps."""
    observer = observer or Observer(side)
    # Both sides keep the stage S3 funding search (``funding_s3``): the gap is measured across the state switch.
    with state_plain.undone() if observer.side == 'S2' else funding_s3.undone(), observed(observer):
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


def main(arguments: list[str]) -> None:
    """Print each population's gaps at each side of the switch (both by default, or the side named)."""
    for side in arguments or SIDES:
        for population in POPULATIONS:
            start = time.time()
            found = measure((population,), side=side)[population]
            print(f'{side} {population}: {found.requests} requests, {found.charging} charging state tax, '
                  f'{found.exact} with no gap; U1 differs {found.u1_differs}; largest gap {found.worst_gap!r} at {found.worst_gap_at or "none"}; '
                  f'worst share of the U2 bound {found.worst_ratio!r} at {found.worst_ratio_at or "none"}; '
                  f'over the bound {found.over} ({time.time() - start:.0f} s)')


if __name__ == '__main__':
    main(sys.argv[1:])
