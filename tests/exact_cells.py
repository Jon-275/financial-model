"""The cell writer of the tests that measure what a host does to -0 and subnormal numbers.

The product's writers write -0 as 0 and refuse a subnormal value (``tools/cell_numbers.py``).
Two measurements must write them as they are, because what the host does with them is
what they measure: the Excel 17-digit measurement (``excel_digits.py``) and LibreOffice's
sheet reader (``test_engine_state_calc.py``, parity rule 8c). ``test_cell_numbers`` holds
that no other module uses it.
"""

from __future__ import annotations

from cell_numbers import CellNumbers


class ExactCells(CellNumbers):
    """Every value as its shortest exact text, -0 and subnormal numbers included."""

    def cell(self, where: str, value: float) -> float:
        """The value unchanged."""
        return value
