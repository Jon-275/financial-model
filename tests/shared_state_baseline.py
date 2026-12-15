"""Record and compare the released annual figures of all six states.

The baseline is the release build (the plain six-state engine) recalculated in LibreOffice for
scenario slot 3.
It is a regression oracle: it proves later changes leave these figures unchanged, not that
the figures are right. Write a case once with ``--write``; an existing file is never
overwritten, so a changed figure needs a reviewed deletion and a new file.
"""

from __future__ import annotations

import gzip
import json
import math
import os
from argparse import ArgumentParser
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory

import input_order
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests' / 'golden' / 'shared_state_v170'
SPEC = ROOT / 'docs' / 'development' / 'six-state-mac-release-spec.json'
OPTION = '--test-ordered-state-catalog-runtime'
SHEETS = ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access')
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
ABSOLUTE = 1e-7
ULPS = 8

Value = float | str
Sheets = dict[str, dict[str, Value]]


@dataclass(frozen=True)
class Case:
    """One released state and filing profile in scenario slot 3."""

    state: str
    profile: str

    @property
    def name(self) -> str:
        """Return the case file stem, for example ``ca-single``."""
        return f'{self.state.lower()}-{self.profile.lower()}'

    def overrides(self) -> dict[str, dict[str, object]]:
        """Return the release matrix inputs for this case, routed to the ordered editor."""
        cases = json.loads(SPEC.read_text())['cases']
        recorded = cases[self.name].get('overrides')
        logical = dict(recorded) if recorded else {}
        # The release has no state sheet: the old preview's State Details answers (Kansas residence
        # and pension, Oregon dated Marketplace) have no cell in it and are not applied.
        logical.pop('State Details', None)
        inputs = dict(logical.get('Inputs', {}))
        # Slot 3 is the recorded case; the release opens on slot 1, so select it explicitly.
        inputs.update({'B4': 3, 'F136': self.state, 'F137': self.profile})
        logical['Inputs'] = inputs
        return input_order.route_entries(logical, ordered=True)


CASES = tuple(Case(state, profile) for state in ('CA', 'FL', 'TX', 'KS', 'OR', 'MO') for profile in ('Single', 'Joint'))


def build_source(directory: Path, option: str | None = None) -> Path:
    """Compile and package the release source workbook (or the ``option`` build) from this checkout."""
    directory.mkdir()
    template = ROOT / 'workbook' / 'build-template.xlsx'
    plan, draft, output = (directory / name for name in ('plan.json', 'draft.xlsx', 'ready.xlsx'))
    for tool, arguments in (
        ('model_plan', (option or OPTION, template, plan)), ('author_model', (plan, draft)),
        ('package_model', (template, plan, draft, output)),
    ):
        run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, arguments)],
            check=True, capture_output=True, text=True)
    return output


def _cell(value: object) -> Value | None:
    """Keep numbers exactly as hex floats and text as text; drop blanks and booleans."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value).hex()
    return str(value)


def recalculate_case(source: Path, case: Case, directory: Path) -> Path:
    """Recalculate one case in its own LibreOffice profile and return the saved workbook."""
    if SOFFICE is None:
        raise RuntimeError('LibreOffice Calc is required: install it or set SOFFICE_BIN.')
    work = directory / case.name
    work.mkdir()
    fixture = work / 'input.xlsx'
    prepare_xlsx(source, fixture, case.overrides(), compact=True)
    saved = work / 'saved'
    saved.mkdir()
    return recalculate(fixture, saved, work / 'profile', SOFFICE, 600)


def read_sheets(calculated: Path) -> Sheets:
    """Read the annual sheets of a recalculated case."""
    sheets: Sheets = {}
    with Workbook(calculated) as book:
        for name in SHEETS:
            cells: dict[str, Value] = {}
            for row in book[name].iter_rows():
                for cell in row:
                    value = _cell(cell.value)
                    if value is not None:
                        cells[cell.coordinate] = value
            sheets[name] = cells
    return sheets


def capture(source: Path, case: Case, directory: Path) -> Sheets:
    """Recalculate one case and read the annual sheets."""
    return read_sheets(recalculate_case(source, case, directory))


WORKERS_VARIABLE = 'SHARED_STATE_BASELINE_WORKERS'


def worker_count(environ: Mapping[str, str] = os.environ) -> int:
    """Return how many Calc recalculations run at once: one unless the environment asks for more.

    Several Calc processes on this workbook exhaust a hosted CI runner's memory, which
    loses the runner; a local machine with more memory can set the variable.
    """
    workers = int(environ.get(WORKERS_VARIABLE, '1'))
    if workers < 1:
        raise ValueError(f'{WORKERS_VARIABLE} must be at least 1.')
    return workers


def capture_all(cases: Iterable[Case], *, workers: int | None = None) -> dict[str, Sheets]:
    """Build the source once and recalculate every case, one at a time unless told otherwise."""
    workers = worker_count() if workers is None else workers
    selected = tuple(cases)
    with TemporaryDirectory(prefix='shared-state-baseline-') as temporary:
        directory = Path(temporary)
        source = build_source(directory / 'build')
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = pool.map(lambda case: capture(source, case, directory), selected)
            return {case.name: sheets for case, sheets in zip(selected, results, strict=True)}


def path(case: Case) -> Path:
    """Return the stored baseline file for a case."""
    return BASELINE / f'{case.name}.json.gz'


def read(case: Case) -> Sheets:
    """Load a stored baseline case."""
    with gzip.open(path(case), 'rt', encoding='utf-8') as stream:
        return json.load(stream)['sheets']


def write(case: Case, sheets: Sheets, *, commit: str) -> Path:
    """Store a new baseline case; refuse to replace one that exists."""
    target = path(case)
    if target.exists():
        raise FileExistsError(f'{target.name} exists. Delete it in a reviewed change before recording again.')
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {'case': case.name, 'source_commit': commit, 'build_option': OPTION, 'sheets': sheets}
    payload = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
    with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as stream:
        stream.write(payload)
    return target


def manifest() -> str:
    """Hash every stored baseline file so a change to any of them shows in review."""
    digest = sha256()
    for case in CASES:
        digest.update(case.name.encode())
        digest.update(sha256(path(case).read_bytes()).digest())
    return digest.hexdigest()


def _number(value: Value) -> float | None:
    """Return the float a stored hex value encodes, or None for text."""
    if isinstance(value, str) and value.lstrip('-').startswith('0x'):
        return float.fromhex(value)
    return None


def _close(expected: float, actual: float) -> bool:
    """Accept the greater of 1e-7 dollars and 8 units in the last place."""
    if math.isnan(expected) or math.isnan(actual):
        return False
    return abs(expected - actual) <= max(ABSOLUTE, ULPS * math.ulp(max(abs(expected), abs(actual))))


def differences(expected: Mapping[str, Mapping[str, Value]],
                actual: Mapping[str, Mapping[str, Value]]) -> list[str]:
    """Name every cell that was added, removed or changed beyond the tolerance."""
    found: list[str] = []
    for sheet in SHEETS:
        if sheet not in expected or sheet not in actual:
            found.append(f'{sheet}: missing from the {"recorded" if sheet not in expected else "recalculated"} figures')
            continue
        before, after = expected[sheet], actual[sheet]
        for address in sorted(before.keys() | after.keys()):
            old, new = before.get(address), after.get(address)
            if old == new:
                continue
            numbers = (_number(old), _number(new)) if old is not None and new is not None else (None, None)
            if numbers[0] is not None and numbers[1] is not None and _close(*numbers):
                continue
            shown = [_number(v) if v is not None and _number(v) is not None else v for v in (old, new)]
            found.append(f'{sheet}!{address}: {shown[0]!r} -> {shown[1]!r}')
    return found


def main() -> None:
    """Record missing baseline cases, or compare all of them with this checkout."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='record cases that have no stored file')
    parser.add_argument('--commit', default='', help='commit the recorded build came from')
    arguments = parser.parse_args()
    if arguments.write:
        missing = [case for case in CASES if not path(case).exists()]
        for case in CASES:
            if case not in missing:
                print('kept', path(case).name)
        for name, sheets in capture_all(missing).items():
            case = next(case for case in missing if case.name == name)
            print('wrote', write(case, sheets, commit=arguments.commit))
        print('manifest', manifest())
        return
    failures = 0
    for name, sheets in capture_all(CASES).items():
        case = next(case for case in CASES if case.name == name)
        found = differences(read(case), sheets)
        failures += len(found)
        print(f'{name}: {len(found)} differences', *found[:20], sep='\n  ')
    raise SystemExit(1 if failures else 0)


if __name__ == '__main__':
    main()
