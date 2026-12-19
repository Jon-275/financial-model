"""The funding search of stage S3 put back into the running engine: the test side of the walk undone.

Stage S4 (P-5) replaced the search in the engine with the interval walk
(``risk_engine.funding_direct``). The search itself is the workbook's own request rule, and
until unit K-5 it lives in ``tools`` as ``risk_engine.workbook_cent_requests``, which only
``annual.reconcile`` may call. This module re-exports it for three test-side readers:

- ``undone()`` puts it back into the running engine, which is then stage S3 by hex
  (``precision_moves.ENGINE``), so the counted S4 movement is the funding switch and nothing else;
- the cent oracle (``jump_inventory.oracle_answer``) reads its structural draws, and
  ``test_risk_h3_cent_oracle`` holds ``reference/cent_oracle.py`` to ``select_funding_cent`` by hex;
- the tests of the released search's own behaviour (grid, bisection, the certified cent search).

A test that replaces a function of the search patches it in ``workbook_cent_requests``, where
the search looks its names up; a patch of a name re-exported here reaches nothing.

``undone()`` also puts back the released shortfall age (a cent or more unpaid), which stage
S4b changed (owner decision of 2026-12-17, item 4).

Nothing under ``tools/`` imports this module (``test_risk_funding_direct``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest import mock

from risk_engine import annual, funding
from risk_engine.workbook_cent_requests import (
    FundingCutoff, LegacyGrid, SearchBoundaries, _FundingSearch, _regions, _Selection, funding_requirements,
    search_boundaries, select_funding_cent, solve_funding, tax_floor,
)

__all__ = ['FundingCutoff', 'LegacyGrid', 'SearchBoundaries', '_FundingSearch', '_Selection', '_regions', 'funding_requirements',
           'released_age', 'released_short', 'search_boundaries', 'select_funding_cent', 'solve_funding', 'tax_floor',
           'undone']


def released_short(row: annual.YearResult) -> bool:
    """The released shortfall rule: a cent or more unpaid, whatever the year's status."""
    return row.nominal_shortfall >= annual.SHORTFALL


@contextmanager
def released_age() -> Iterator[None]:
    """Count a year short at a cent or more unpaid, as every stage before S4b did."""
    with mock.patch.object(annual.YearResult, 'short', property(released_short)):
        yield


@contextmanager
def undone() -> Iterator[None]:
    """Run the engine with the stage S3 funding search choosing each year's draw: the engine before stage S4."""
    with mock.patch.object(annual, 'solve_funding', solve_funding), \
            mock.patch.object(funding, 'solve_funding', solve_funding), released_age():
        yield
