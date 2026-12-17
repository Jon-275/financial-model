"""Freeze what the engine gives the market after stage S1c of the precision change.

``golden/python_s1c/`` extends the stage record ``golden/python_s1b`` with its market part.
Stage S1c changed how a market path is priced and nothing else: its section of
``golden/precision_moves`` moves no base plan, so the base plans of stage S1c are those of
``golden/python_s1b``, and the manifest says so. ``market.json.gz`` holds, as hex floats:

- ``release_endings``: the Example plan's 2,000 market endings on the release run, each
  trial's first shortfall age and real ending balance, with their digests and failing trials;
- ``stress_codes``: the Example plan's 33 stress codes: first shortfall age, real ending
  balance and years with a cut;
- ``price_paths``: the 52 households of ``python_baseline`` on the six price paths of
  ``price_routes``, each in the form of ``price_routes.entry``: first shortfall age, real
  ending, count and digest of every audited amount, and a digest of the path;
- ``tapes``: the return and inflation tape fingerprints of the Example plan's release run
  (``native_bootstrap.MarketTapeReceipt``), each price factor the one the path's ledger ran
  on: the facts' ``compound`` rule, one source for the tape and the ledger.

Who may write it. The rule of ``precision_record``: the record names the code commit
(``ENGINE_COMMIT``) and its ``tools`` tree (``ENGINE_TREE``), and ``--write`` refuses unless

1. the ``tools`` folder of this checkout's ``HEAD`` is ``ENGINE_TREE``, and so is the
   ``tools`` folder of ``ENGINE_COMMIT``;
2. the working tree is clean;
3. the record's folder is absent or empty;
4. this machine is the one the market was recorded on: market numbers pass through the
   host's power function and exponential.

``test_risk_market_record`` pins the manifest's hash, requires the engine at stage S1b with
the stage S1c movement applied to equal this record by hex, and holds the engine to it.

    PYTHONPATH=tools:tests python tests/market_record.py --write
"""

from __future__ import annotations

import gzip
import json
from argparse import ArgumentParser
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

import precision_moves as moves
import precision_record
import price_routes
import python_baseline as baseline
from native_bootstrap import MarketTapeReceipt
from risk_engine.facts import assumptions
from risk_engine.market import path_model, path_specs

GOLDEN = Path(__file__).resolve().parent / 'golden' / 'python_s1c'
MANIFEST = GOLDEN / 'MANIFEST.json'
MARKET = GOLDEN / 'market.json.gz'
SCHEMA = 1
STAGE = 'S1c'
ENGINE_COMMIT = '636857b29a84f5b1c4c1063ccdd917944c187229'
ENGINE_TREE = '7cea893119b83c038d21a99fcdb83dda9920bd9b'
BASE = ('golden/python_s1b: stage S1c moves no base plan, so the base plans of this stage are that record\'s, '
        'held by test_risk_precision_record')
INPUTS = 'the entered inputs held by golden/python_v170'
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


def path_entries(figures: Mapping[str, Any]) -> dict[str, price_routes.Entry]:
    """Write one household's price-path figures in the form of ``price_routes.entry``, path by path."""
    entries: dict[str, price_routes.Entry] = {}
    for label in price_routes.LABELS:
        digest, count, prefix = sha256(), 0, f'{label}.'
        for place, value in figures.items():
            if place.startswith(prefix) and place[len(prefix):][:1].isdigit():
                digest.update(f'{place[len(prefix):]}:{value}\n'.encode())
                count += 1
        entries[label] = {'first_shortfall_age': figures[f'{label}.first_shortfall_age'], 'end': figures[f'{label}.end'],
                          'amounts': count, 'amounts_sha256': digest.hexdigest(),
                          'path_sha256': figures[f'{label}.path_sha256']}
    return entries


def tapes() -> dict[str, str]:
    """Fingerprint the Example plan's release-run tapes: each path's returns and the price factors its ledger ran on."""
    inputs = moves.example_inputs()
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=inputs.risk.pairs))
    receipt = MarketTapeReceipt()
    for index, spec in enumerate(specs):
        receipt.record(index, spec.code, tuple((period.sheet.year, period.cpi) for period in path_model(inputs, spec).periods),
                       spec.returns)
    return {'outcomes': len(specs), **receipt.fingerprints(len(specs))}


def measured(stage: str = STAGE) -> Record:
    """Run the market on the engine at a stage and return the record's contents."""
    found = moves.endings_at(stage)
    endings, _ = moves.ending_figures(found)
    stresses, _ = moves.market_at(stage, 'stress_codes', baseline.EXAMPLE)
    paths = {name: path_entries(moves.market_at(stage, 'price_paths', name)[0])
             for name in moves.market_names('price_paths')}
    with moves.ENGINE[stage]():
        tape = tapes()
    return {'release_endings': endings, 'release_digests': {**moves.endings_digests(found),
                                                            'failing_trials': moves.failing_trials(found)},
            'stress_codes': stresses, 'price_paths': paths, 'tapes': tape}


def packed(contents: Record) -> bytes:
    """Write the record's contents as the bytes it stores."""
    return json.dumps(contents, sort_keys=True, separators=(',', ':')).encode()


def read() -> Record:
    """Read the record's contents."""
    with gzip.open(MARKET, 'rt', encoding='utf-8') as stream:
        found: Record = json.load(stream)
    return found


def manifest() -> Record:
    """Read the manifest."""
    found: Record = json.loads(MANIFEST.read_text())
    return found


def counts(contents: Mapping[str, Any]) -> dict[str, int]:
    """Count what the record holds."""
    paths = contents['price_paths']
    return {'release_endings': sum(place.endswith('.end') for place in contents['release_endings']),
            'stress_codes': sum(place.endswith('.end') for place in contents['stress_codes']),
            'households': len(paths), 'price_paths': sum(len(entries) for entries in paths.values()),
            'price_path_amounts': sum(entry['amounts'] for entries in paths.values() for entry in entries.values()),
            'tape_outcomes': contents['tapes']['outcomes']}


def write() -> None:
    """Record the market on the engine in this checkout, once, if the checkout may."""
    reason = refusal(*checkout_state())
    if reason:
        raise SystemExit(reason)
    contents = measured()
    GOLDEN.mkdir(parents=True, exist_ok=True)
    with MARKET.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
        stream.write(packed(contents))
    MANIFEST.write_text(json.dumps({
        'schema': SCHEMA, 'stage': STAGE, 'engine_commit': ENGINE_COMMIT, 'engine_tools_tree': ENGINE_TREE,
        'machine': baseline.machine(), 'inputs': INPUTS, 'base_plans': BASE, 'counts': counts(contents),
        'files': {MARKET.name: precision_record.digest(MARKET)}}, indent=1, sort_keys=True) + '\n')


def main() -> None:
    """Print the record's counts, or with ``--write`` record it once."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record the engine in this checkout')
    if parser.parse_args().write:
        write()
    found = manifest()
    print(f'{GOLDEN.name}: stage {found["stage"]}, engine commit {found["engine_commit"][:8]}, on {found["machine"]}; '
          + ', '.join(f'{name} {count}' for name, count in found['counts'].items()))


if __name__ == '__main__':
    main()
