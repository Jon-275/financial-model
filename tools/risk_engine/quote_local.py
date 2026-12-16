"""The quote near one draw: its value, slope, curvature and distance to the next rule change.

Interface only: unit P-3a writes the body. ``STEPS`` and ``MEASURES`` are shared with the
VBA kernel and fix the order of evaluation and the names a rule may read.
"""

from __future__ import annotations

from dataclasses import dataclass

from .quote import QuoteFacts
from .schedule import Change, Local

STEPS = ('Allocation', 'Income', 'SocialSecurity', 'OrdinaryTax', 'GainsTax', 'Niit', 'Amt', 'Magi',
         'PremiumCredit', 'StateTax', 'Total', 'Margin')
MEASURES = ('draw', 'taxable_draw', 'traditional_draw', 'roth_draw', 'conversion', 'realized_gain',
            'federal_capital', 'provisional', 'taxable_ss', 'ordinary', 'federal_agi', 'ordinary_taxable',
            'amt_income', 'marketplace_magi', 'marketplace_ratio', 'eligible_federal_tax', 'state_agi',
            'state_taxable', 'mo_owner_taxable_1', 'mo_owner_taxable_2')


@dataclass(frozen=True, slots=True)
class LocalQuote:
    """The cash margin at one draw and its shape up to the next rule change.

    ``value`` is the plain ``quote_cash`` margin at the position. ``piece`` describes the
    margin on ``(pos, pos + distance)``. ``changes`` are the nearest rule changes.
    """

    value: float
    piece: Local
    distance: float
    changes: tuple[Change, ...]
    quadratic: bool


def local_quote(facts: QuoteFacts, pos: float, convert: bool, side: int = 1) -> LocalQuote:
    """Evaluate the quote at ``pos`` and describe the piece just after it (or before, ``side=-1``).

    Raises ``NeedsReview`` for owned brokerage, the Missouri at-par quote, a term above
    degree two and an undeclared measure.
    """
    raise NotImplementedError('Unit P-3a writes the local quote.')
