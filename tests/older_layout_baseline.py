"""Record what the v1.7.0 Python engine computes for three older-layout plans with detailed healthcare.

An older workbook has no dated Medicare return history (``Inputs`` rows 138 to 142). A
formula (ledger field ``healthcare.irmaa_lookback_filing_status``) gave the filing status of the
return two years before a premium year, and the v1.7.0 engine read that saved cell. The engine now computes the status from
entered inputs (``facts.older_return_status``); this record holds it to the v1.7.0 figures.

The record is ``tests/golden/older_layout_v170/``: one file a plan, in the form
``tests/python_baseline.py`` gives a household, and ``MANIFEST.json``. The plans are
fictional. Two are the layout ``model_plan.py`` builds with no option, one a couple with
survivor years and one a couple both living throughout; the third is a one-person plan on
the ``--test-single-filing-profile`` layout. In each the income that sets the Medicare
surcharge lies between the Single and the joint thresholds in several years, so the filing
status decides the surcharge.

Recording runs the v1.7.0 generator, loader and engine and nothing later, under the rule of
``tests/python_baseline.py``: ``--write`` refuses unless the checkout's ``tools`` folder is
the v1.7.0 tree with no uncommitted change. In a scratch checkout of the manifest's
``engine_commit``, copy in ``tests/python_baseline.py`` and this file, and run there with
LibreOffice Calc, one process at a time:

    PYTHONPATH=tools:tests python tests/older_layout_baseline.py --write [--workbooks FOLDER]

Then copy ``tests/golden/older_layout_v170`` back and change ``MANIFEST`` in
``tests/test_risk_older_layout.py`` in the same reviewed change. A file is never overwritten.
"""

from __future__ import annotations

import json
import subprocess
import sys
from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, which
from tempfile import TemporaryDirectory
from typing import Any

import python_baseline as baseline
from risk_engine.scenario import Scenario, load_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / 'tests' / 'golden' / 'older_layout_v170'
MANIFEST_FILE = 'MANIFEST.json'
KIND = 'older-layout'

_HEALTH = {'D101': 1, 'D102': 1, 'D103': 1, 'D106': 8000, 'D107': 7000, 'D108': 2500, 'D109': 2400,
           'D110': 1500, 'D111': 1400, 'D112': 1000, 'D113': 900, 'D114': 300, 'D115': 200, 'D121': 1}
_COUPLE = {'B4': 1, 'D8': 62, 'D9': 60, 'D10': 63, 'D25': 400000, 'D51': 300000, 'D26': 1500000,
           'D27': 100000, 'D30': 60000, 'D37': 90000, 'D44': 50000, 'D45': 67, 'D52': 130000,
           'D55': 0.6, 'D56': 0.7, 'D57': 0.6, **_HEALTH, 'D104': 63, 'D105': 65,
           'D122': 190000, 'D123': 190000}
_SPOUSE_ROWS = (9, 11, 90, 91, 92, 94, 96, 103, 105, 107, 109, 111, 113, 115, 117, 118, 120, 126)


@dataclass(frozen=True)
class Plan:
    """One recorded plan: the generator option of its layout, the reader's permission and its entries."""

    option: str | None
    diagnostic: bool
    inputs: dict[str, int | float | str | None]


PLANS: dict[str, Plan] = {
    # The primary has Medicare from 63 and the spouse from 65; the primary is the survivor from 67 to 72.
    'older-joint-survivor': Plan(None, False, {**_COUPLE, 'D53': 72, 'D54': 66}),
    # Both live to the end of the plan, so every lookback return is a joint one.
    'older-joint-both-living': Plan(None, False, {**_COUPLE, 'D53': 70, 'D54': 999}),
    # One person, on the layout that names the household: every lookback return is a Single one.
    'older-single-profile': Plan('--test-single-filing-profile', True, {
        **{f'D{row}': None for row in _SPOUSE_ROWS}, **{f'D{row}': 'Unused' for row in (54, 55, 56, 57)},
        'B4': 1, 'D137': 'Single', 'D8': 62, 'D10': 63, 'D13': 0, 'D25': 300000, 'D51': 200000, 'D26': 900000,
        'D37': 60000, 'D44': 40000, 'D45': 67, 'D52': 125000, 'D53': 70,
        **{name: value for name, value in _HEALTH.items() if int(name[1:]) not in _SPOUSE_ROWS},
        'D104': 63, 'D122': 118000, 'D123': 118000}),
}


def household(name: str) -> baseline.Household:
    """Return a plan as the household the recorder stores."""
    return baseline.Household(name, KIND, name)


def made(plan: Plan) -> dict[str, Any]:
    """Say how a plan's workbook is made from files in this repository, before recalculation."""
    option = plan.option or 'no option'
    return {'workbook': f'model_plan.py ({option}), author_model.py and package_model.py on workbook/build-template.xlsx',
            'overrides': {'Inputs': dict(plan.inputs)}, 'allow_household_diagnostic': plan.diagnostic}


def load(workbook: Path, plan: Plan) -> Scenario:
    """Read a recalculated older-layout workbook with the scenario reader that admits it."""
    return load_scenario(workbook, allow_household_diagnostic=plan.diagnostic)


def draft(option: str | None, folder: Path) -> Path:
    """Build the uncalculated workbook of one layout with this checkout's generator."""
    folder.mkdir(parents=True)
    template = ROOT / 'workbook' / 'build-template.xlsx'
    plan, authored, built = (folder / name for name in ('plan.json', 'authored.xlsx', 'draft.xlsx'))
    steps: tuple[tuple[str | Path, ...], ...] = (
        ('model_plan.py', template, plan, *((option,) if option else ())),
        ('author_model.py', plan, authored), ('package_model.py', template, plan, authored, built))
    for tool, *arguments in steps:
        subprocess.run([sys.executable, str(ROOT / 'tools' / tool), *map(str, arguments)], check=True, capture_output=True)
    return built


def calculated(name: str, work: Path, office: str, drafts: dict[str | None, Path]) -> Path:
    """Enter one plan in its layout's draft and recalculate it in one Calc process."""
    plan = PLANS[name]
    if plan.option not in drafts:
        drafts[plan.option] = draft(plan.option, work / f'draft-{len(drafts)}')
    source, output = work / f'{name}.xlsx', work / name
    output.mkdir()
    prepare_xlsx(drafts[plan.option], source, {'Inputs': dict(plan.inputs)}, compact=True)
    return recalculate(source, output, output / 'profile', office, 600)


def manifest(engine_commit: str, tools_tree: str) -> dict[str, Any]:
    """Describe the stored record: who wrote it, and each file's hash and counts."""
    entries = []
    for name in PLANS:
        record = baseline.read(name, GOLDEN)
        entries.append({'plan': name, 'sha256': sha256((GOLDEN / f'{name}.json.gz').read_bytes()).hexdigest(),
                        'input_digest': record['input_digest'], **baseline.counts(record)})
    return {'schema': baseline.SCHEMA, 'baseline': 'v1.7.0', 'engine_commit': engine_commit, 'tools_tree': tools_tree,
            'plans': entries}


def manifest_digest() -> str:
    """Hash the manifest file, which names the hash of every plan file."""
    return sha256((GOLDEN / MANIFEST_FILE).read_bytes()).hexdigest()


def main() -> None:
    """Record the plans that have no stored file, then write the manifest."""
    parser = ArgumentParser(description=(__doc__ or '').split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record plans that have no stored file')
    parser.add_argument('--workbooks', type=Path, help='keep and reuse recalculated workbooks in this folder')
    arguments = parser.parse_args()
    if not arguments.write:
        for entry in json.loads((GOLDEN / MANIFEST_FILE).read_text())['plans']:
            print(entry['plan'], entry['years'], entry['ledger_numbers'], entry['funding_numbers'])
        print('manifest', manifest_digest())
        return
    refused = baseline.refusal(baseline._git('rev-parse', 'HEAD:tools'), baseline._git('status', '--porcelain', '--', 'tools'))
    if refused:
        raise SystemExit(refused)
    office = which('soffice')
    if office is None:
        raise SystemExit('LibreOffice Calc is required to record the older-layout plans.')
    missing = [name for name in PLANS if not (GOLDEN / f'{name}.json.gz').exists()]
    drafts: dict[str | None, Path] = {}
    with TemporaryDirectory(prefix='older-layout-') as temporary:
        for name in missing:
            kept = None if arguments.workbooks is None else arguments.workbooks / f'{name}.xlsx'
            if kept is not None and kept.is_file():
                workbook = kept
            else:
                workbook = calculated(name, Path(temporary), office, drafts)
                if kept is not None:
                    kept.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(workbook, kept)
            plan = PLANS[name]
            record = baseline.capture(workbook, household(name), load=lambda path: load(path, plan), made=made(plan))
            print('wrote', baseline.write(record, GOLDEN).name, flush=True)
    target = GOLDEN / MANIFEST_FILE
    if missing or not target.exists():
        described = manifest(baseline._git('rev-parse', 'HEAD'), baseline._git('rev-parse', 'HEAD:tools'))
        target.write_text(json.dumps(described, indent=1) + '\n')
    print('manifest', manifest_digest())


if __name__ == '__main__':
    main()
