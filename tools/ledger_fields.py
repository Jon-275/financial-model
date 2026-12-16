"""The registry of annual ledger fields: one owner for every sheet, column and header.

``contracts/ledger_fields.json`` names each field of the annual sheets once. This module
loads and checks that file and writes ``tools/risk_engine/ledger.py``, the constants the
engine uses in place of column letters. ``python tools/ledger_fields.py --check`` fails when
the committed constants differ from a fresh write.

Interface only: unit P-1 writes the registry file and the bodies.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'contracts' / 'ledger_fields.json'
GENERATED = ROOT / 'tools' / 'risk_engine' / 'ledger.py'
SHEETS = ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access', 'Checks')
UNITS = ('usd_nominal', 'index', 'rate', 'age', 'year', 'count', 'flag', 'text')
TYPES = ('number', 'integer', 'text')
WRITERS = ('facts', 'policy', 'funding', 'settle', 'identity')


@dataclass(frozen=True, slots=True)
class Field:
    """One ledger field.

    ``name`` is ``<sheet>.<snake_case>``, unique and ASCII. ``column`` is where the field is
    in the current workbook and ``index`` its position from 1. ``v170_column`` is where it
    was in v1.7.0 and never changes, so a v1.7.0 record can always be read; it is empty for
    a field added later. ``header`` is the row-4 text. ``written_by`` names the step that
    computes the field.
    """

    name: str
    sheet: str
    column: str
    v170_column: str
    index: int
    header: str
    unit: str
    type: str
    written_by: str


def load(path: Path = REGISTRY) -> tuple[Field, ...]:
    """Read the registry file and return its fields in sheet and column order.

    Raises ``ValueError`` naming every problem ``problems`` finds.
    """
    raise NotImplementedError('Unit P-1 writes the registry.')


def problems(fields: Sequence[Field]) -> list[str]:
    """Name every way the fields break the registry's rules; an empty list passes.

    The rules: unique names of the stated form, a known sheet, unit, type and writer, one
    field a column on each sheet, and a ``v170_column`` that no two fields of a sheet share.
    """
    raise NotImplementedError('Unit P-1 writes the registry.')


def emit(fields: Sequence[Field]) -> str:
    """Return the text of ``tools/risk_engine/ledger.py`` for these fields."""
    raise NotImplementedError('Unit P-1 writes the registry.')


def stale(path: Path = REGISTRY, generated: Path = GENERATED) -> bool:
    """Say whether the committed constants differ from a fresh write of the registry."""
    raise NotImplementedError('Unit P-1 writes the registry.')


def main(arguments: Sequence[str] | None = None) -> int:
    """Write the constants, or with ``--check`` fail when the committed file is stale."""
    raise NotImplementedError('Unit P-1 writes the registry.')


if __name__ == '__main__':
    raise SystemExit(main())
