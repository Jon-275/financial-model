"""The two rules every numeric cell writer follows (lead ruling, 2026-12-17 23:30).

Excel for Mac 16.118 holds negative zero and every subnormal number as 0 in a cell
(``docs/development/excel-digits.md``). So:

1. A cell writer writes -0 as 0. Each such write is counted and named by its cell,
   so the writer's report can show it. The exact transport of the parity harness
   keeps -0; only cells change it.
2. No shipped or compared value may be subnormal: a value with
   0 < |x| < 2.2250738585072014e-308 is refused, naming the cell or field, because a
   cell would silently turn it into 0.

States: a ``CellNumbers`` starts with no negative zero written; each ``cell`` call
either returns the value unchanged, returns +0 for -0 and adds the cell's name, or
raises ``SubnormalValue`` and records nothing.
Invariant: ``len(negative_zeros)`` equals the number of -0 values passed to ``cell``
before the first refusal; no value returned by ``cell`` is -0 or subnormal.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from decimal import Decimal
from math import copysign, isfinite
from typing import TypeVar

SMALLEST_NORMAL = sys.float_info.min
Number = TypeVar('Number', float, Decimal)


class SubnormalValue(ValueError):
    """A shipped or compared value is a subnormal number, which a cell holds as 0."""


def is_subnormal(value: float | Decimal) -> bool:
    """True for a finite value other than zero whose magnitude is below the smallest normal double.

    A ``Decimal`` is compared exactly, so one a cell would hold as 0 (``Decimal('1E-400')``) is caught too.
    """
    if isinstance(value, Decimal):
        return value.is_finite() and not value.is_zero() and value.copy_abs() < SMALLEST_NORMAL
    return isinstance(value, float) and isfinite(value) and value != 0 and abs(value) < SMALLEST_NORMAL


def is_negative_zero(value: float | Decimal) -> bool:
    """True for -0.0 and ``Decimal('-0')`` only."""
    if isinstance(value, Decimal):
        return value.is_zero() and value.is_signed()
    return isinstance(value, float) and value == 0 and copysign(1.0, value) < 0


def refuse_subnormal(where: str, value: float | Decimal) -> None:
    """Raise ``SubnormalValue`` naming ``where`` when ``value`` is subnormal."""
    if is_subnormal(value):
        raise SubnormalValue(f'{where} holds the subnormal number {value!r}. Excel holds it as 0 in a cell, so no '
                             'shipped or compared value may be subnormal.')


@dataclass
class CellNumbers:
    """What a cell writer did to the numbers it wrote: the cells where it wrote -0 as 0."""

    negative_zeros: list[str] = field(default_factory=list)

    def cell(self, where: str, value: Number) -> Number:
        """The value to write in the cell ``where``: -0 becomes 0 (counted and named); a subnormal is refused."""
        refuse_subnormal(where, value)
        if is_negative_zero(value):
            self.negative_zeros.append(where)
            return abs(value)
        return value

    def text(self, where: str, value: float) -> str:
        """The ``<v>`` text of the value to write in the cell ``where``."""
        return repr(self.cell(where, value))

    def report(self) -> str:
        """One line that counts and names every cell where -0 was written as 0."""
        count = len(self.negative_zeros)
        return (f'{count} negative zero{"" if count == 1 else "s"} written as 0'
                + (f': {", ".join(self.negative_zeros)}.' if count else '.'))
