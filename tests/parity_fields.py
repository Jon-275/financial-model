"""The ordered ledger fields the parity harness compares.

Provisional until the field registry of CP2 exists (``tools/risk_engine/registry.py``): this
module then becomes an import of that list. The order is the contract: the VBA harness
writes a 1-based index into this list, and the fixture manifest carries a digest of the
ordered names, so a stale list on either side fails instead of comparing the wrong field.
The VBA harness holds the digests as constants and refuses a manifest that carries another:
``harness_constants`` writes those lines, ``python tests/parity_fields.py`` prints them, and
``tests/test_engine_parity.py`` fails when ``ParityHarness.bas`` holds anything else.

Today the list is the 96 audited ``Sheet!Column`` keys that ``risk_engine.annual`` emits for
the published Texas example with ``audit=True``, then the two result fields. Keys that the
engine emits only for some plans (payroll, a state income tax, California) are not listed
yet, and ``engine_fixture.ledger_by_name`` refuses a key that is not listed.
"""

from __future__ import annotations

from collections.abc import Sequence
from hashlib import sha256

_AUDITED: dict[str, str] = {
    'Projection': 'M P R S T U V W X Y Z AA AC AE AF AI AK AL AR AU AV AZ BA BB BC BD BE BF BG BH BJ BL BN BW BY '
                  'CE CF',
    'Cash_Flow': 'C D E F G H I J M N O P Q R S T V X Y AB AC AR AS AT AU AV AW',
    'Healthcare': 'L P Q R AC AE',
    'Roth_Access': 'N O P Q R S U V W X Y Z AA AB AC AD AE AF AG AH AI AJ AK AL AN AO',
}

SHEETS: tuple[str, ...] = tuple(_AUDITED)
RESULT_FIELDS: tuple[str, ...] = ('Result!real_balance', 'Result!nominal_shortfall')
FIELDS: tuple[str, ...] = (
    *(f'{sheet}!{column}' for sheet, columns in _AUDITED.items() for column in columns.split()),
    *RESULT_FIELDS,
)


# The fields of the stub kernel, which the codec and transform modes of the harness use.
STUB_FIELDS: tuple[str, ...] = ('Stub!echo', 'Stub!sqr', 'Stub!log', 'Stub!exp', 'Stub!sum')
STUB_MODES: tuple[str, ...] = ('codec', 'transform')


def fields_digest(fields: Sequence[str] = FIELDS) -> str:
    """SHA-256 of the ordered field names, one per line."""
    return sha256(''.join(f'{name}\n' for name in fields).encode('ascii')).hexdigest()


def mode_fields(mode: str) -> tuple[str, ...]:
    """The field list a parity mode writes its 1-based indexes into."""
    return STUB_FIELDS if mode in STUB_MODES else FIELDS


def harness_constants() -> list[str]:
    """The two lines of ``ParityHarness.bas`` that hold the digests of the two field lists."""
    return [f'Private Const FIELDS_DIGEST As String = "{fields_digest(FIELDS)}"',
            f'Private Const STUB_FIELDS_DIGEST As String = "{fields_digest(STUB_FIELDS)}"']


if __name__ == '__main__':
    print('\n'.join(harness_constants()))
