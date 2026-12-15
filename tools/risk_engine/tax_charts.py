"""Bracket charts and capital loss carry shared by the federal and state tax quotes."""

from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal

from .cash_precision import decimal_product, decimal_sum


@dataclass(frozen=True, slots=True)
class _Brackets:
    floors: tuple[float, ...]
    rates: tuple[float, ...]
    bases: tuple[float, ...]

    @classmethod
    def from_slopes(cls, floors: tuple[float, ...], slopes: tuple[float, ...]) -> "_Brackets":
        """Accumulate the workbook's incremental slopes at the bracket floors."""
        if floors[0] != 0 or any(a > b for a, b in zip(floors, floors[1:])):
            raise ValueError("Tax bracket floors must start at zero and ascend.")
        rates = [slopes[0]]
        bases = [0.0]
        for lo, hi, slope in zip(floors, floors[1:], slopes[1:]):
            bases.append(bases[-1] + (hi - lo) * rates[-1])
            rates.append(rates[-1] + slope)
        return cls(floors, tuple(rates), tuple(bases))

    def tax(self, amount: float) -> float:
        """Price a non-negative taxable amount on the cumulative chart."""
        band = bisect_right(self.floors, amount) - 1
        return self.bases[band] + (amount - self.floors[band]) * self.rates[band]

    def decimal_tax(self, amount: Decimal, rates: tuple[Decimal, ...]) -> Decimal:
        """Price a validated exact rate chart without binary cumulative bases."""
        floors = tuple(Decimal(str(floor)) for floor in self.floors)
        band = bisect_right(floors, amount) - 1
        if band < 0:
            raise ValueError("Decimal taxable income is below the first bracket floor.")
        width = (decimal_sum(upper, lower.copy_negate())
                 for lower, upper in zip(floors[:band + 1], (*floors[1:band + 1], amount), strict=True))
        return decimal_sum(*(decimal_product(rate, part) for rate, part in zip(rates[:band + 1], width, strict=True)))


def _closing_loss(realized: float, opening: float, capital_income: float, agi: float, deduction: float) -> float:
    """Carry forward the unused capital loss after this year's gain and allowed deduction."""
    claim = max(0.0, -capital_income)
    used = min(claim, max(0.0, agi - deduction + claim))
    return max(0.0, opening - realized - used)
