"""Freeze movement S3a: each recorded year's stage S2 request against the cent oracle's, at the year's own question.

For every year of the 52 recorded households' base plans, the engine (stage S2) answered a
funding question with the released grid search: no recorded year is on the certified cent
search (``LegacyGrid`` for every state quote). The cent oracle (``jump_inventory.oracle_answer``)
answers the same question with every jump of the year's inventory, over whole cents plus the
year's exhaustion points, each Roth access layer included. A year moves when the
request, the status or the conversion differs. Each moved year is listed by name with
both requests as hex floats, the move, and whether the displayed cent or whole dollar of the
request flips. Years are compared at their own opening state, so a move does not carry into
later years here; the compounded effect belongs to the stage that switches the funding search.

What it is, and what becomes of it. The council design (``design-cp2-pr-3.md`` sections 0
and 8) gives H3-1 no stage and no record; its first cent-oracle movement is S4a (S3 against
the cent oracle), written at the switch. This record departs from that, so the oracle's
moves are named early (among them 2 status flips and 3 moves of a dollar or more): it is the
forerunner of S4a, not a sub-stage of S3. Its ``s2_*`` fields are the live engine of this
checkout (``schedule_cases`` runs ``solve_funding``), not the frozen S2 record, so:

- PR C (the state arithmetic in one form, stage S3) moves state tax and so this record's
  engine side; that PR re-made the record against the S3 engine under the recorder rule
  below, naming the S3 commit (0440851d), and ``test_risk_h3_s3a_moves`` holds the re-made
  record to the first one plus S3's movement, which is empty on every recorded year;
- PR D (the direct funding search) retires it: S4a, S3 against the cent oracle, is measured
  from the S3 re-make and replaces this file, and ``LegacyGrid`` goes with it.

Who may write it (the recorder rule of ``s2_record``): ``--write`` refuses unless

1. the ``tools`` folder of this checkout's ``HEAD`` is ``ENGINE_TREE``, and so is the ``tools``
   folder of ``ENGINE_COMMIT``;
2. the working tree is clean;
3. the record's folder is absent or empty.

``test_risk_h3_s3a_moves`` pins the file's hash and recomputes it.

    PYTHONPATH=tools:tests python tests/s3a_record.py --write
"""

from __future__ import annotations

import json
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import jump_inventory as inventory
import precision_record
import schedule_cases
from risk_engine.quote import quote

GOLDEN = Path(__file__).resolve().parent / 'golden' / 's3a_moves'
RECORD = GOLDEN / 'MOVES.json'
SCHEMA = 1
STAGE = 'S3a'
# Stage S3 (one state form, PR C) merged with integration/1.8.0 (the money-input cap and H3-1).
# The first record was of commit 2d4086fc, re-made at 44f5857d (H2 merged) and here at S3; neither moved a
# recorded year (``test_risk_h3_s3a_moves``).
ENGINE_COMMIT = '0440851d'
ENGINE_TREE = '09434e0c317517779f3645363fd3600e402e0f9a'
Record = dict[str, Any]


def refusal(head_tree: str, commit_tree: str, status: str, present: Sequence[str]) -> str | None:
    """Say why the record may not be written from a checkout in this state, or return nothing."""
    if head_tree != ENGINE_TREE:
        return f'The tools folder of this checkout is tree {head_tree}; the record is of tree {ENGINE_TREE}.'
    if commit_tree != ENGINE_TREE:
        return f'The tools folder of commit {ENGINE_COMMIT} is tree {commit_tree}, not {ENGINE_TREE}.'
    if status:
        return f'The working tree is not clean:\n{status}'
    if present:
        return f'{GOLDEN.name} is not empty ({len(present)} entries). A record is never written over.'
    return None


def checkout_state() -> tuple[str, str, str, list[str]]:
    """Read what ``refusal`` judges: both ``tools`` trees, the status and the folder's entries."""
    present = sorted(path.name for path in GOLDEN.iterdir()) if GOLDEN.exists() else []
    return (precision_record.git('rev-parse', 'HEAD:tools'), precision_record.git('rev-parse', f'{ENGINE_COMMIT}:tools'),
            precision_record.git('status', '--porcelain', '--untracked-files=all'), present)


def _shown(amount: float, places: str) -> Decimal:
    """Return an amount as displayed: rounded half up to cents ('0.01') or whole dollars ('1')."""
    return Decimal(repr(amount)).quantize(Decimal(places), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Side:
    """One answer to a year's funding question: the request, the status and the Roth conversion it carries."""
    request: float
    status: str
    conversion: float


def year_move(household: str, year: int, state_quote: str, s2: Side, oracle: Side) -> Record | None:
    """Return the record of one year whose request, status or conversion moves, or ``None`` when none does.

    A conversion that moves while the request and status stay is a move: the conversion is a
    financial outcome of its own (rounding the request up cuts an order-2 conversion one for one).
    """
    if s2.request == oracle.request and s2.status == oracle.status and s2.conversion == oracle.conversion:
        return None
    move = oracle.request - s2.request
    return {
        'household': household, 'year': year, 'state_quote': state_quote,
        's2_request': s2.request.hex(), 's2_status': s2.status, 's2_converted': s2.conversion > 0,
        'oracle_request': oracle.request.hex(), 'oracle_status': oracle.status,
        'oracle_converted': oracle.conversion > 0,
        'move': move.hex(), 'move_dollars': f'{move:.6f}',
        'cent_flip': _shown(s2.request, '0.01') != _shown(oracle.request, '0.01'),
        'dollar_flip': _shown(s2.request, '1') != _shown(oracle.request, '1'),
        'status_flip': oracle.status != s2.status,
        'conversion_flip': (oracle.conversion > 0) != (s2.conversion > 0),
        'conversion_moved': oracle.conversion != s2.conversion,
        'conversion_move': (oracle.conversion - s2.conversion).hex(),
    }


def measured() -> Record:
    """Compare every recorded year's stage S2 answer with the cent oracle's and return the movement."""
    moves: list[Record] = []
    counts: Counter[str] = Counter()
    by_state: dict[str, Counter[str]] = {}
    everything = sha256()
    for year in schedule_cases.all_years():
        result = year.result
        answer = inventory.oracle_answer(year.tax, year.income, year.cash, exact=year.exact,
                                         access=inventory.year_access(year))
        kind = inventory.state_quote(year.tax)
        before, after = float(result.requested_draw), float(answer.draw)
        status = 'Funded' if answer.funded else 'Unfunded'
        conversion = quote(year.facts, answer.draw, answer.convert).conversion
        everything.update(f'{year.household} {year.year} {before.hex()} {result.status} {after.hex()} {status} '
                          f'{float(result.conversion).hex()} {float(conversion).hex()}\n'.encode())
        counts['years compared'] += 1
        state = by_state.setdefault(kind, Counter())
        state['years'] += 1
        entry = year_move(year.household, year.year, kind, Side(before, result.status, float(result.conversion)),
                          Side(after, status, float(conversion)))
        if entry is None:
            continue
        moves.append(entry)
        move = after - before
        size = 'under a cent' if abs(move) < 0.01 else 'a cent to a dollar' if abs(move) < 1 else 'a dollar or more'
        for name in ('years moved', f'moves of {size}', *(name for name in ('cent_flip', 'dollar_flip', 'status_flip', 'conversion_flip', 'conversion_moved')
                                                         if entry[name])):
            counts[name] += 1
            state[name] += 1
    return {'schema': SCHEMA, 'stage': STAGE, 'engine_commit': ENGINE_COMMIT, 'engine_tools_tree': ENGINE_TREE,
            'compared': 'every year of the 52 recorded households at its own funding question',
            'digest': everything.hexdigest(), 'counts': dict(sorted(counts.items())),
            'by_state_quote': {kind: dict(sorted(found.items())) for kind, found in sorted(by_state.items())},
            'moves': moves}


def packed(record: Record) -> bytes:
    """Return the record as the bytes written to the file."""
    return (json.dumps(record, indent=1, sort_keys=True) + '\n').encode()


def read() -> Record:
    """Read the frozen record."""
    found: Record = json.loads(RECORD.read_text())
    return found


def write() -> None:
    """Record the movement once, if the checkout may."""
    reason = refusal(*checkout_state())
    if reason:
        raise SystemExit(reason)
    GOLDEN.mkdir(parents=True, exist_ok=True)
    with RECORD.open('xb') as stream:
        stream.write(packed(measured()))


def main() -> None:
    """Print the record's counts, or with ``--write`` record it once."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record the movement of the engine in this checkout')
    if parser.parse_args().write:
        write()
    found = read()
    print(f'{RECORD.name}: stage {found["stage"]}, engine commit {found["engine_commit"]}; {found["counts"]}')


if __name__ == '__main__':
    main()
