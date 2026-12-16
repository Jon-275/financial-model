"""Market paths, the 33 stresses and the guardrail, each run on facts from entered inputs.

Interface only: unit P-7 writes the bodies. Path codes are v1.7.0's: 1 to n for fixed
spending, 1001 to 1000 + n for flexible spending, 2001 to 2013 and 2101 to 2113 for the
return stresses and 2201 to 2207 for the fixed stresses.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .annual import PathResult
from .facts import Assumptions
from .paths import ReturnPath
from .plan_inputs import PlanInputs


@dataclass(frozen=True, slots=True)
class PathSpec:
    """One market path: its code, account returns and inflation by year, and its policy."""

    code: int
    returns: ReturnPath
    inflation: tuple[float, ...]
    end_age: int
    medical_floor: float
    flexible: bool


def path_specs(inputs: PlanInputs, base: Assumptions, *, pairs: int) -> Iterator[PathSpec]:
    """Yield every path of a run in code order, with the v1.7.0 generator, seed and codes."""
    raise NotImplementedError('Unit P-7 writes the market paths.')


def run_path(inputs: PlanInputs, spec: PathSpec, planned_openings: Sequence[float] | None) -> PathResult:
    """Compute the path's facts and roll the annual ledger over it.

    ``planned_openings`` is the base plan's opening balance of each year; a flexible path
    needs it for the guardrail and a fixed path passes ``None``.
    """
    raise NotImplementedError('Unit P-7 writes the market paths.')
