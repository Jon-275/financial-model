"""Entered inputs and law literals of one plan, read without any calculated cell.

Interface only: the loader is written in unit P-2. The shapes below are fixed so that the
facts, market-path and quote units can be built against them at the same time.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from state_policy import StatePolicy

from .scenario import Allocation, Cell


@dataclass(frozen=True, slots=True)
class RiskSettings:
    """Market-test settings entered on ``Risk_Settings``: all literals, none calculated."""

    stress_years: int
    guardrail: tuple[float, float, float]
    return_basis: int
    stress_returns: tuple[float, ...]
    pairs: int
    seed: int
    volatility: float
    vary_inflation: bool
    inflation_sd: float
    persistence: float
    inflation_lower: float
    inflation_upper: float


@dataclass(frozen=True, slots=True)
class Conventions:
    """Workbook conventions the v1.7.0 loader read from labels and headers."""

    real_wage_growth: bool
    benefit_floor: bool
    retained_basis: bool


@dataclass(frozen=True, slots=True)
class PlanInputs:
    """Everything a plan is computed from: entered values and law literals only.

    ``values`` maps a v1.7.0 ``Inputs`` row to the literal of the selected scenario. ``law``
    maps a ``Tax_Tables`` address to its literal; a formula cell never appears in it.
    """

    values: Mapping[int, Cell]
    one_offs: Mapping[int, float]
    allocation: Allocation
    law: Mapping[str, Cell]
    risk: RiskSettings
    state_policy: StatePolicy
    conventions: Conventions
    digest: str


def load_plan_inputs(path: str | Path, *,
                     overrides: Mapping[str, Mapping[str, Cell]] | None = None) -> PlanInputs:
    """Read a workbook's entered inputs and law literals from its formula view.

    The file is opened once, with formulas, and no calculated value is read, so a workbook
    that was never recalculated loads the same as a recalculated one. ``overrides`` maps a
    sheet name to cell addresses and entered values that replace the file's own, in the form
    ``shared_state_baseline.Case.overrides()`` returns.
    """
    raise NotImplementedError('Unit P-2 writes the loader.')
