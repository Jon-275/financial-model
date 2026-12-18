"""Freeze what the engine gives the base plans and the market after stage OR1, the Oregon Department of Revenue basis.

``golden/python_or1/`` holds, for each of the 52 households of ``python_baseline`` and the
three plans of ``older_layout_baseline``, the audited ledger and every number of every
year's funding result as hex floats, and ``market.json.gz``: the 2,000 release endings, the
33 stress codes, the 312 household price paths and the release tapes' fingerprints, all in
the form of ``golden/python_s4``. ``MANIFEST.json`` names the engine commit, its ``tools``
tree, the machine, each file's hash and the counts.

Who may write it: the rule of ``precision_record`` and ``market_record``. ``--write`` refuses
unless

1. the ``tools`` folder of this checkout's ``HEAD`` is ``ENGINE_TREE``, and so is the
   ``tools`` folder of ``ENGINE_COMMIT``;
2. the working tree is clean;
3. the record's folder is absent or empty;
4. this machine is the one the market was recorded on.

``test_risk_or1_record`` pins the manifest's hash, requires the stage S4 record
(``golden/python_s4``) with the stage OR1 movement applied to equal this record by hex, and
holds the engine to it. Only Oregon plans differ from the S4 record.

    PYTHONPATH=tools:tests python tests/or1_record.py --write
"""

from __future__ import annotations

import gzip
import json
from argparse import ArgumentParser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import market_record
import precision_moves
import precision_record
import python_baseline as baseline

GOLDEN = Path(__file__).resolve().parent / 'golden' / 'python_or1'
MANIFEST = GOLDEN / 'MANIFEST.json'
MARKET = GOLDEN / 'market.json.gz'
SCHEMA = 1
STAGE = 'OR1'
# The sections of the stage OR1 movement, applied in order; the engine of the last is the record's.
SECTIONS = ('OR1',)
# The commit that made the Department of Revenue figures the Oregon basis.
ENGINE_COMMIT = 'f7d9e582452d43b0b073509ba92125aa3d9e0643'
ENGINE_TREE = 'a035fe7717685ef087be89d649aedede78931970'
INPUTS = 'the entered inputs held by golden/python_v170 and golden/older_layout_v170'
Record = dict[str, Any]


def refusal(head_tree: str, commit_tree: str, status: str, present: Sequence[str], machine: str) -> str | None:
    """Say why the record may not be written from a checkout in this state, or return nothing."""
    if head_tree != ENGINE_TREE:
        return f'The tools folder of this checkout is tree {head_tree}; the record is of tree {ENGINE_TREE}.'
    if commit_tree != ENGINE_TREE:
        return f'The tools folder of commit {ENGINE_COMMIT} is tree {commit_tree}, not {ENGINE_TREE}.'
    if status:
        return f'The working tree is not clean:\n{status}'
    if present:
        return f'{GOLDEN.name} is not empty ({len(present)} entries). A record is never written over.'
    recorded_on = baseline.read(baseline.EXAMPLE)['market']['machine']
    if machine != recorded_on:
        return f'The market is recorded on {recorded_on}, where its host arithmetic was recorded, not on {machine}.'
    return None


def checkout_state() -> tuple[str, str, str, list[str], str]:
    """Read what ``refusal`` judges: both ``tools`` trees, the status, the folder's entries and the machine."""
    present = sorted(path.name for path in GOLDEN.iterdir()) if GOLDEN.exists() else []
    return (precision_record.git('rev-parse', 'HEAD:tools'), precision_record.git('rev-parse', f'{ENGINE_COMMIT}:tools'),
            precision_record.git('status', '--porcelain', '--untracked-files=all'), present, baseline.machine())


def path_of(population: str, name: str) -> Path:
    """Return the file of one base plan."""
    return GOLDEN / population / f'{name}.json.gz'


def read(population: str, name: str) -> precision_moves.Parts:
    """Read one base plan's recorded ledger and funding results."""
    with gzip.open(path_of(population, name), 'rt', encoding='utf-8') as stream:
        found: precision_moves.Parts = json.load(stream)
    return found


def read_market() -> Record:
    """Read the record's market part."""
    with gzip.open(MARKET, 'rt', encoding='utf-8') as stream:
        found: Record = json.load(stream)
    return found


def manifest() -> Record:
    """Read the manifest."""
    found: Record = json.loads(MANIFEST.read_text())
    return found


def _gzip(target: Path, payload: bytes) -> None:
    """Write bytes to a new gzip file, never over an existing one."""
    with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
        stream.write(payload)


def write() -> None:
    """Record every base plan and the market on the engine in this checkout, once, if the checkout may."""
    reason = refusal(*checkout_state())
    if reason:
        raise SystemExit(reason)
    files: dict[str, str] = {}
    counts: dict[str, Any] = {}
    for population in precision_moves.RECORDED:
        (GOLDEN / population).mkdir(parents=True, exist_ok=True)
        counts[population] = {'plans': 0, 'ledger_numbers': 0, 'funding_numbers': 0}
        for name in precision_moves.names(population):
            figures = precision_moves.computed(population, name)
            target = path_of(population, name)
            _gzip(target, precision_record.packed(figures))
            files[f'{population}/{target.name}'] = precision_record.digest(target)
            counts[population]['plans'] += 1
            counts[population]['ledger_numbers'] += baseline.count_numbers(figures['ledger'])
            counts[population]['funding_numbers'] += baseline.count_numbers(figures['funding'])
    contents = market_record.measured(SECTIONS[-1])
    _gzip(MARKET, market_record.packed(contents))
    files[MARKET.name] = precision_record.digest(MARKET)
    counts['market'] = market_record.counts(contents)
    MANIFEST.write_text(json.dumps({
        'schema': SCHEMA, 'stage': STAGE, 'engine_commit': ENGINE_COMMIT, 'engine_tools_tree': ENGINE_TREE,
        'machine': baseline.machine(), 'inputs': INPUTS, 'counts': counts, 'files': files},
        indent=1, sort_keys=True) + '\n')


def main() -> None:
    """Print the record's counts, or with ``--write`` record it once."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record the engine in this checkout')
    if parser.parse_args().write:
        write()
    found = manifest()
    print(f'{GOLDEN.name}: stage {found["stage"]}, engine commit {found["engine_commit"][:8]}, on {found["machine"]}; '
          + '; '.join(f'{population} ' + ', '.join(f'{name} {count}' for name, count in counts.items())
                      for population, counts in found['counts'].items()))


if __name__ == '__main__':
    main()
