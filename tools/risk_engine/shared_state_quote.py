"""Kansas, Oregon and Missouri in the annual model: the facts of one year of the shared rows.

The workbook prices these states in its shared candidate rows from the household's own
figures, with no state-only entries. The Python twins of those rows
(``kansas_shared_quote``, ``oregon_shared_quote`` and ``missouri_shared_quote``) are the
rules the workbook generator writes and the schedules restate; since stage S3 the engine
prices a request from the schedules (``state_schedules.price_state``), and the plain
arithmetic this class priced with is a test-side oracle (``tests/state_plain.py``). Oregon's
employee payroll (transit tax and Paid Leave Oregon) is the workbook's one state payroll
line (``state_payroll``).
"""

from __future__ import annotations

from dataclasses import dataclass

from state_policy import KANSAS_SHARED_POLICY, MISSOURI_POLICY, OREGON_SHARED_POLICY, StatePolicy

from .state_payroll import NO_PAYROLL, OREGON, PayrollRates, employee_payroll
from .state_quote import LegacyGrid, SearchBoundaries


SHARED_POLICIES = (KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY, MISSOURI_POLICY)


@dataclass(frozen=True, slots=True)
class SharedStateQuote:
    """One year of Kansas, Oregon or Missouri as the shared candidate rows price it."""

    policy: StatePolicy
    year: int
    joint: bool
    primary_age: int
    spouse_age: int
    tax_index: float
    inflation: float
    federal_deduction: float
    wage_base: float

    def __post_init__(self) -> None:
        """Accept only the three shared policies."""
        if self.policy not in SHARED_POLICIES:
            raise ValueError('A shared state quote needs the Kansas, Oregon or Missouri table policy.')

    @property
    def deduction(self) -> float:
        """Deductions are priced inside each state's rows, not exposed here."""
        return 0.0

    @property
    def charges_state_tax(self) -> bool:
        """Each of these states prices income tax."""
        return True

    @property
    def payroll_rates(self) -> PayrollRates:
        """Oregon charges employee payroll; Kansas and Missouri do not."""
        return OREGON if self.policy == OREGON_SHARED_POLICY else NO_PAYROLL

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """Return the employee state payroll on the two earners' wages."""
        return employee_payroll(self.payroll_rates, primary_wages, spouse_wages, self.wage_base)

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """These states keep the released grid search, as the workbook does."""
        return LegacyGrid('the shared state rows are not yet admitted to the certified search')

    def chart_rates(self) -> tuple[float, ...]:
        """Rates are checked inside each state's own rules."""
        return ()
