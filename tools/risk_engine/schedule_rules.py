"""The inventory of draw-dependent rules: every name a trace may emit.

Interface only: unit P-3a lists the federal, payroll and Marketplace rules here. The state
rules are listed by unit P-3b in ``state_schedules.STATE_RULES`` and joined below, so each
file has one writer.
"""

from __future__ import annotations

from .schedule import Rule
from .state_schedules import STATE_RULES

FEDERAL_RULES: tuple[Rule, ...] = ()
RULES: tuple[Rule, ...] = FEDERAL_RULES + STATE_RULES
