"""Freeze what the engine gives each base plan after stage S1b of the precision change.

``golden/python_s1b/`` holds, for each of the 52 households of ``python_baseline`` and the
three plans of ``older_layout_baseline``, the audited ledger and every number of every
year's funding result, as hex floats, in the same form as the v1.7.0 records. The inputs are
the entered inputs those records hold. ``MANIFEST.json`` names the engine commit, the
engine's ``tools`` tree, each file's hash and the counts.

The market part is left out, and the manifest says so: a market path is still priced by
``native_annual.price_path``, which stage S1c deletes, so its record is written then.

Who may write it. The record is committed after the code it records, so it cannot be
written "at" that commit. It names the code commit (``ENGINE_COMMIT``) and that commit's
``tools`` tree (``ENGINE_TREE``), and the recorder compares trees, as the v1.7.0 recorder
does: ``--write`` refuses unless

1. the ``tools`` folder of this checkout's ``HEAD`` is ``ENGINE_TREE``, and so is the
   ``tools`` folder of ``ENGINE_COMMIT``: a later commit may write the record only if it
   changed nothing under ``tools``;
2. the working tree is clean: no changed, staged or untracked file anywhere, so the
   ``tools`` on disk is the tree that was compared;
3. the record's folder is absent or empty: a record is never written over.

``test_risk_precision_record`` holds the manifest's hash, requires the v1.7.0 records with
the movement sections of ``golden/precision_moves`` applied to equal this record by hex, and
holds the engine to it.

    PYTHONPATH=tools:tests python tests/precision_record.py --write
"""

from __future__ import annotations

import gzip
import json
import subprocess
from argparse import ArgumentParser
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

import precision_moves
import python_baseline as baseline

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = Path(__file__).resolve().parent / 'golden' / 'python_s1b'
MANIFEST = GOLDEN / 'MANIFEST.json'
SCHEMA = 1
STAGE = 'S1b'
ENGINE_COMMIT = '6950e386a8178039e439a03072ddd1ee0c949c61'
ENGINE_TREE = '21f68613d7e44436ad42e558a0cd0b555ea59d80'
MARKET = ('not recorded: a market path is priced by native_annual.price_path until stage S1c deletes it; '
          'the market record is written with that stage')
INPUTS = 'the entered inputs held by golden/python_v170 and golden/older_layout_v170'


def git(*arguments: str) -> str:
    """Run one read-only git command in this checkout and return its output."""
    return subprocess.run(('git', *arguments), cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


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
    """Read what ``refusal`` judges: both ``tools`` trees, the working tree's status and the folder's entries."""
    present = sorted(path.name for path in GOLDEN.iterdir()) if GOLDEN.exists() else []
    return (git('rev-parse', 'HEAD:tools'), git('rev-parse', f'{ENGINE_COMMIT}:tools'),
            git('status', '--porcelain', '--untracked-files=all'), present)


def path_of(population: str, name: str) -> Path:
    """Return the file of one plan."""
    return GOLDEN / population / f'{name}.json.gz'


def packed(figures: precision_moves.Parts) -> bytes:
    """Write one plan's figures as the bytes the record stores."""
    return json.dumps(figures, sort_keys=True, separators=(',', ':')).encode()


def read(population: str, name: str) -> precision_moves.Parts:
    """Read one plan's recorded ledger and funding results."""
    with gzip.open(path_of(population, name), 'rt', encoding='utf-8') as stream:
        found: precision_moves.Parts = json.load(stream)
    return found


def manifest() -> dict[str, Any]:
    """Read the manifest."""
    found: dict[str, Any] = json.loads(MANIFEST.read_text())
    return found


def digest(path: Path) -> str:
    """Hash a file."""
    return sha256(path.read_bytes()).hexdigest()


def write() -> None:
    """Record every base plan on the engine in this checkout, once, if the checkout may."""
    reason = refusal(*checkout_state())
    if reason:
        raise SystemExit(reason)
    files: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    for population in precision_moves.RECORDED:
        (GOLDEN / population).mkdir(parents=True, exist_ok=True)
        counts[population] = {'plans': 0, 'ledger_numbers': 0, 'funding_numbers': 0}
        for name in precision_moves.names(population):
            figures = precision_moves.computed(population, name)
            target = path_of(population, name)
            with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
                stream.write(packed(figures))
            files[f'{population}/{target.name}'] = digest(target)
            counts[population]['plans'] += 1
            counts[population]['ledger_numbers'] += baseline.count_numbers(figures['ledger'])
            counts[population]['funding_numbers'] += baseline.count_numbers(figures['funding'])
    MANIFEST.write_text(json.dumps({
        'schema': SCHEMA, 'stage': STAGE, 'engine_commit': ENGINE_COMMIT, 'engine_tools_tree': ENGINE_TREE,
        'inputs': INPUTS, 'market': MARKET, 'counts': counts, 'files': files}, indent=1, sort_keys=True) + '\n')


def main() -> None:
    """Print the record's counts, or with ``--write`` record it once."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record the engine in this checkout')
    if parser.parse_args().write:
        write()
    found = manifest()
    for population, counts in found['counts'].items():
        print(f'{GOLDEN.name} {population}: {counts["plans"]} plans, {counts["ledger_numbers"]} ledger numbers and '
              f'{counts["funding_numbers"]} funding numbers, stage {found["stage"]}, engine commit '
              f'{found["engine_commit"][:8]}; market: {found["market"].split(":")[0]}')


if __name__ == '__main__':
    main()
