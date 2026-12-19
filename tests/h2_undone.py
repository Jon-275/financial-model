"""Put back the brokerage income rule of the engine before H2: a test-side oracle of stage S1c.

Before H2 a year taxed the interest and dividends of the whole opening brokerage value,
whatever a sale took, and added to the basis only the share of that income the year kept
(``retained / opening value``). H2 taxes the income of what a sale leaves invested and adds
that income to the basis. ``undone()`` changes the running engine back, for the length of a
``with`` block:

- ``quote.pooled_sale`` prices a sale as H2 does, but keeps the income of a year with no
  sale and a share of one, so every draw is taxed on the whole opening value, Kansas U.S.
  obligation interest included;
- ``annual.pooled_closing`` adds to the basis the deposit and the income times the share
  kept, in the operation order of the engine before H2.

- ``python_baseline.funding`` stores each funding result without the three fields H2 added
  (``H2_FUNDING_FIELDS``), as the earlier stages' records hold it;
- the plain state arithmetic of the stages before S3 prices state tax (``state_plain``), so
  the block is the whole engine of stage S1c, not H2 alone put back on stage S3.

Nothing else of H2 is put back: the quote carries the income it taxed and the cent search
may ask for a tax floor. The floor only keeps intervals the search would otherwise discard,
so it cannot change the cent chosen. ``test_risk_precision_moves`` requires the engine
with this oracle to equal the stage S1c record by hex, less the three fields, which is what
shows the counted stage S2 movement to be the H2 rule and nothing else; with it the shipped
example and every audit case reconcile with the workbook in every year
(``test_risk_reconcile_first_sale``, ``audit_cases``).
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest import mock

import or1_undone
import python_baseline
import state_plain
from risk_engine import annual, quote
from risk_engine.quote import PooledSale

# The funding fields H2 added: the income the quote taxed and the basis the sale took.
H2_FUNDING_FIELDS = ('brokerage_basis_sold', 'dividends', 'interest')
_pooled_sale = quote.pooled_sale
_stored_funding = python_baseline.funding


def whole_income_sale(value: float, basis: float, basis_ratio: float, sale: float,
                      unsold_interest: float, unsold_dividends: float) -> PooledSale:
    """Price a sale as H2 does, keeping the income of a year with no sale: the rule before H2."""
    sold = _pooled_sale(value, basis, basis_ratio, sale, unsold_interest, unsold_dividends)
    return PooledSale(sold.sale, sold.retained, 1.0, sold.basis_sold, sold.realized_gain,
                      unsold_interest, unsold_dividends)


def share_closing(retained: float, basis: float, basis_sold: float, deposit: float, interest: float,
                  dividends: float, total_return: float) -> tuple[float, float, float]:
    """Close the pooled account as the engine before H2 did: the basis adds the income times the share kept.

    The opening value is the annual year's own ``opening_taxable``, read from the calling
    frame: the closing of the engine before H2 divided by it, and no argument carries it.
    """
    caller: dict[str, Any] = sys._getframe(1).f_locals
    opening = caller['opening_taxable']
    if not caller['self'].scenario.retained_investment_basis:
        raise ValueError('The oracle puts back the retained-basis rule only: every recorded plan keeps it.')
    value = (retained + deposit) * (1 + total_return)
    income = dividends + interest
    income *= retained / opening if opening else 0.0
    added = deposit + income if value > 0 else 0
    return value, (max(0, basis - basis_sold) + added if value > 0 else 0), added


@contextmanager
def undone() -> Iterator[None]:
    """Run the engine of stage S1c for the length of the block.

    The brokerage income rule before H2 is put back, and so is the plain state arithmetic
    of the stages before S3 (``state_plain.undone``) and the v1.7.0 Oregon amounts of the
    stages before OR1 (``or1_undone.undone``), so the block is stage S1c whole.
    """
    with mock.patch.object(quote, 'pooled_sale', whole_income_sale), \
            mock.patch.object(annual, 'pooled_closing', share_closing), \
            mock.patch.object(python_baseline, 'funding', stored_funding), state_plain.undone(), or1_undone.undone():
        yield


def stored_funding(*arguments: Any) -> list[dict[str, Any]]:
    """Store funding results as ``python_baseline.funding`` does, without the three fields H2 added."""
    return without_h2_fields(_stored_funding(*arguments))


def without_h2_fields(funding: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return stored funding results without the three fields H2 added."""
    return [{key: value for key, value in year.items() if key not in H2_FUNDING_FIELDS} for year in funding]
