"""The Oregon amounts of stage S4 put back into the running engine: the test side of OR-1 undone.

Stage OR1 (unit OR-1) anchored every indexed Oregon amount on the Department of Revenue's
estimated 2026 figures (``oregon_shared_quote.amounts``). Before it, the pricers indexed the
statutory base amounts at an assumed 2026 CPI of 319.2, which reproduces the Legislative
Revenue Office figures (5,820 and 263), and rounded with no guard. ``lro_amounts`` is that
arithmetic, operation for operation, so the engine under ``undone()`` is stage S4c by hex
(``precision_moves.ENGINE``) and the counted OR1 movement is the Oregon basis change and
nothing else.

Every Oregon pricer reads its indexed amounts through ``oregon_shared_quote.amounts`` (the
quote, the schedules and the jump inventory), so one patch reaches all of them. The chart's
whole-dollar bases of the later stage OR2 are put back with them (``or2_undone``). The schedules
and the market keep priced results for reuse; ``undone()`` forgets them on entry and on exit,
so nothing priced under one basis is read under the other.

The LRO constants live here and in ``risk_engine.oregon_indexed_forecast`` (the LRO forecast
builder) only. Nothing under ``tools/`` imports this module.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from math import floor
from unittest import mock

import or2_undone
from risk_engine import market, oregon_shared_quote, state_schedules
from risk_engine.oregon_indexed_forecast import (
    _BRACKET_BASE_CPI, _EXEMPTION_BASE_CPI, _FEDERAL_CAP_BASE_CPI, _SINGLE_LOWER, _SINGLE_MIDDLE, _SINGLE_TOP,
    _STANDARD_BASE_CPI,
)
from risk_engine.oregon_shared_quote import OregonAmounts

# The v1.7.0 constants, computed as v1.7.0 computed them.
CPI_2026 = Fraction('319.2')
BRACKET_FACTOR = float(CPI_2026 / _BRACKET_BASE_CPI)
SINGLE_DEDUCTION = float(1_640 * CPI_2026 / _STANDARD_BASE_CPI)
JOINT_DEDUCTION = float(3_280 * CPI_2026 / _STANDARD_BASE_CPI)
EXEMPTION_CREDIT = float(90 * CPI_2026 / _EXEMPTION_BASE_CPI)
CAP_FACTOR = float(CPI_2026 / _FEDERAL_CAP_BASE_CPI)
CAP_STEPS = (5_500, 4_400, 3_300, 2_200, 1_100, 0)


def _floor(value: float, multiple: int) -> int:
    """Round down to a multiple with no guard, as v1.7.0 did."""
    return floor(value / multiple) * multiple


def lro_amounts(index: float) -> OregonAmounts:
    """Return the amounts of a year as stage S4 priced them: CPI-319.2 constants, no guard, v1.7.0's order."""
    scale = max(1.0, index * BRACKET_FACTOR)
    return OregonAmounts(_floor(SINGLE_DEDUCTION * index, 5), _floor(JOINT_DEDUCTION * index, 5),
                         floor(EXEMPTION_CREDIT * index + .5),
                         (min(_floor(_SINGLE_LOWER * scale, 50), _SINGLE_TOP),
                          min(_floor(_SINGLE_MIDDLE * scale, 50), _SINGLE_TOP)),
                         tuple(_floor(step * CAP_FACTOR * index, 50) for step in CAP_STEPS))


def forget() -> None:
    """Drop the Oregon schedules and the priced plans kept for reuse."""
    state_schedules.oregon_schedules.cache_clear()
    market._last_priced.clear()


@contextmanager
def undone() -> Iterator[None]:
    """Run the engine with the Oregon amounts and chart of stage S4: the engine before stage OR1.

    Stage OR2 (whole-dollar chart bases) came after OR1, so it is put back too (``or2_undone``).
    """
    forget()
    try:
        with mock.patch.object(oregon_shared_quote, 'amounts', lro_amounts), or2_undone.undone():
            yield
    finally:
        forget()
