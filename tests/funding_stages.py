"""The engines between stage S3 and stage S4, for the three sections of the S4 movement (design CP2 part 3, section 5).

Stage S4 switched the funding search (P-5 and A8). Its movement is measured in three sections,
each an engine run against the one before, so the sections add up to S4 against S3:

- S4a, cents: ``cent_oracle_engine()`` chooses each year's draw with the cent oracle
  (``jump_inventory.oracle_answer``, every inventory jump a cutoff, whole cents plus the
  exhaustion points, a draw paying at a margin of 0 or more), measured against stage S3
  (``funding_s3.undone``), the released grid and bisection.
- S4b, whole dollars: ``legal_engine()`` chooses it with the whole-dollar enumerator
  (``jump_inventory.legal_answer``: the round-3 legal set, paying at -1e-9) and counts an
  Unfunded year's shortfall under a cent as a shortfall (owner decision of 2026-12-17, item 4).
- S4c, the walk: the engine in this checkout (``funding_direct.walk``). Nothing may move.

Each engine posts its chosen request's full quote, as ``funding._settle`` does. Owned
brokerage is outside both oracles and no population reaches it (``TypeError`` otherwise).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest import mock

import jump_inventory
from funding_s3 import released_age
from reference.cent_oracle import Answer
from risk_engine import annual, funding
from risk_engine.funding import FundingInputs, FundingResult
from risk_engine.quote import post, quote, quote_facts
from risk_engine.tax import TaxInputs, YearTax

Solver = Callable[..., FundingResult]


def _poster(answer: Callable[..., Answer], paying: Callable[[Any], bool]) -> Solver:
    """Return a solver that posts an oracle's answer with the status its paying rule gives."""
    def solve(year_tax: YearTax, income: TaxInputs, cash: FundingInputs, *, exact: bool = False) -> FundingResult:
        """Answer one year and post the chosen request's quote."""
        facts = quote_facts(year_tax, income, cash)
        found = answer(year_tax, income, cash, exact=exact, access=cash.roth_access)
        winner = quote(facts, found.draw, found.convert)
        if bool(paying(winner.cash.margin)) != found.funded:
            raise ValueError('The posted quote does not match the oracle\'s answer.')
        return post(winner, found.lower, 'Funded' if found.funded else 'Unfunded')
    return solve


cent_oracle_solve = _poster(jump_inventory.oracle_answer, lambda margin: margin >= 0)
legal_solve = _poster(jump_inventory.legal_answer, lambda margin: margin >= -1e-9)


@contextmanager
def _solving(solver: Solver, released: bool) -> Iterator[None]:
    """Run the engine with one solver choosing each year's draw, and the released or the new shortfall age."""
    with mock.patch.object(annual, 'solve_funding', solver), mock.patch.object(funding, 'solve_funding', solver):
        if released:
            with released_age():
                yield
        else:
            yield


@contextmanager
def cent_oracle_engine() -> Iterator[None]:
    """The engine of stage S4a: the cent oracle chooses each draw; the released shortfall age."""
    with _solving(cent_oracle_solve, True):
        yield


@contextmanager
def legal_engine() -> Iterator[None]:
    """The engine of stage S4b: the whole-dollar enumerator chooses each draw; the new shortfall age."""
    with _solving(legal_solve, False):
        yield
