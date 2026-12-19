"""The Oregon chart of stage OR1 put back into the running engine: the test side of OR-2 undone.

Stage OR2 (unit OR-2) prints the Oregon chart's bases as whole dollars, as the Department of
Revenue does: each band's tax on the year's floors is rounded to the dollar, a half up, and
the tax steps at a floor by the rounding of the band below it, which owns the floor. Before
it, the bases were the exact cumulative tax and the chart had no step. Every Oregon pricer
reads the rule through one switch, ``oregon_shared_quote.CHART_ROUNDED`` (the plain quote's
``chart_rounding``, the schedules' bases and floor owner, and the jump inventory), so turning
it off is the engine of stage OR1 by hex (``precision_moves.ENGINE``).

The schedules and the market keep priced results for reuse; ``undone()`` forgets them on
entry and on exit, so nothing priced under one chart is read under the other. Nothing under
``tools/`` imports this module.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest import mock

from risk_engine import market, oregon_shared_quote, state_schedules


def forget() -> None:
    """Drop the Oregon schedules and the priced plans kept for reuse."""
    state_schedules.oregon_schedules.cache_clear()
    market._last_priced.clear()


@contextmanager
def undone() -> Iterator[None]:
    """Run the engine with the Oregon chart of stage OR1: exact bases, no step at a floor."""
    forget()
    try:
        with mock.patch.object(oregon_shared_quote, 'CHART_ROUNDED', False):
            yield
    finally:
        forget()
