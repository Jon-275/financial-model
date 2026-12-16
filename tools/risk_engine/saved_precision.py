"""Round a calculated value the way a v1.7.0 workbook saved it.

The v1.7.0 engine read calculated cells from the saved workbook. LibreOffice Calc, which
builds the workbook, saves each calculated number as text with at most 15 significant
digits, so the engine never saw the full double. An engine that computes the same value
from inputs passes it through ``saved_precision`` at exactly the points where v1.7.0 read
a cell; nothing else may round this way.

This module exists only so that the first v1.8.0 engine change moves no figure. The next
change removes it and records the last-bit moves that follow.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from math import isfinite

SIGNIFICANT_DIGITS = 15


def saved_precision(value: float) -> float:
    """Return the double a v1.7.0 workbook held for a calculated value.

    The saved text is the shortest decimal that reads back as ``value``, rounded half away
    from zero to 15 significant digits. Formatting with ``'%.15g'`` is not the same: it
    rounds the exact binary value, which sits just below or above a decimal tie that the
    shortest text lands on exactly.
    """
    if value == 0 or not isfinite(value):
        return value
    shortest = Decimal(repr(float(value)))
    last_kept = shortest.adjusted() - (SIGNIFICANT_DIGITS - 1)
    return float(shortest.quantize(Decimal(1).scaleb(last_kept), rounding=ROUND_HALF_UP))
