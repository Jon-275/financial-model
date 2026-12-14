"""Where a state's tax jumps up with AGI: the twin of the workbook's drop search.

The workbook aims its drop search (``funding_search.drop_search``) at the AGI just below the
last place under full capacity where the state tax rises in a step: a California exemption
credit phase-out step, Oregon's credit cliff, or an Oregon or Missouri federal tax
subtraction tier floor (``state_rules.drop_target``). These functions give the same target,
from the same shared state table and the quote's own California credit amounts, so the
annual model evaluates the same draws as the workbook.
"""

from __future__ import annotations

from functools import cache
from math import ceil, floor

import state_rules
import state_tax_table as table
from state_policy import CALIFORNIA_POLICY_V1

from .shared_state_quote import SharedStateQuote
from .state_quote import CaliforniaQuote, StateQuote


@cache
def _number(code: str, name: str) -> float:
    """Return the state's numeric table value, 0 for a blank or a formula; the table is built once per value."""
    value = next(row for row in table.rows() if row.name == name).value(code)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _code(quote: StateQuote) -> str | None:
    """Return the table state the workbook's drop search prices for this quote, if any."""
    if isinstance(quote, CaliforniaQuote):
        return 'CA' if quote.exemption is None and quote.policy != CALIFORNIA_POLICY_V1 else None
    if isinstance(quote, SharedStateQuote):
        return quote.policy.jurisdiction
    return None


def on_state_agi(quote: StateQuote) -> bool:
    """Return whether the state's tax steps along state AGI (Missouri's tiers) rather than federal AGI."""
    code = _code(quote)
    return (code is not None and _number(code, 'Tier uses federal AGI (0 = state AGI)') != 1
            and _number(code, 'Federal tax subtraction rate 1') > 0)


def target(quote: StateQuote, agi: float) -> float:
    """Return the AGI just inside the last tax step below ``agi`` on the state's axis, or 0 when none.

    ``agi`` is the AGI at full capacity on the axis ``on_state_agi`` names. The arithmetic
    follows ``state_rules.drop_target`` term by term.
    """
    code = _code(quote)
    if code is None:
        return 0.0
    margin = state_rules.DROP_MARGIN
    # California's cliff is never reached, so only the shared states' filers matter.
    filers = 2 if isinstance(quote, SharedStateQuote) and quote.joint else 1
    multiply = _number(code, 'Tier floors multiply by the number of filers') == 1
    tiers = [0.0]
    for n in range(2, table.TIERS + 1):
        floor_n = _number(code, f'Federal tax subtraction tier floor {n}') * (filers if multiply else 1)
        tiers.append(floor_n - margin if floor_n > 0 and agi > floor_n - margin else 0.0)
    if on_state_agi(quote):
        return max(tiers)
    phase_out = 0.0
    if isinstance(quote, CaliforniaQuote):
        start, step, reduction, unit = (quote.credit_threshold, quote.credit_step, quote.credit_reduction,
                                        quote.credit)
        rounded = floor(agi + .5)
        if step > 0 and reduction > 0 and unit > 0 and rounded > start:
            steps = min(ceil((rounded - start) / step), ceil(unit / reduction))
            phase_out = start + (steps - 1) * step + (0.5 - margin)
    else:
        unit = _number(code, 'Exemption credit per exemption')
    cliff = _number(code, 'Credit ends above federal AGI per filer') * filers
    ending = cliff - margin if unit > 0 and agi > cliff else 0.0
    return max(phase_out, ending, *tiers)
