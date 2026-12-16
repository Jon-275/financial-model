"""Ledger field constants, written by ``tools/ledger_fields.py``; do not edit by hand.

Interface only until unit P-1 writes the registry: the generator then adds one constant a
field (``PROJECTION_GROSS_WAGES`` for ``projection.gross_wages``) and fills the two tables.
"""

from __future__ import annotations

from collections.abc import Mapping

from ledger_fields import Field

BY_NAME: Mapping[str, Field] = {}
COLUMNS: Mapping[str, tuple[Field, ...]] = {}
