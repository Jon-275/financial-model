"""Owner rule R1: every state runs the same model, from any supported opening age through 105.

Build the release source once, then recalculate the ordinary Single and Joint household in
LibreOffice for each state and opening age. A case passes when every input check admits it (Inputs!B70
counts the plan years, zero when any check fails) and every projected year through age 105 prices state income tax as a number. The structural
checks need no recalculation: the release build has no state- or year-specific sheet, and the
desktop runner calls no state-specific routine.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory

import input_order
from shared_state_baseline import OPTION, ROOT, SOFFICE, build_source, worker_count
from six_state_release_matrix import _ordinary_controls
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


STATES = ('CA', 'FL', 'TX', 'KS', 'OR', 'MO')
OPENING_AGES = (40, 62, 70)
LAST_AGE = 105
# Sheet names that tie the workbook to one state or one year, which R1 removes.
STATE_SHEET = re.compile(r'^(Oregon|Kansas|Missouri|MS \d|MJ \d)|\b20\d\d\b')
# A runner routine named for one state is a state-specific path, which R1 removes.
STATE_ROUTINE = re.compile(r'^\s*(?:(?:Public|Private)\s+)?(?:Sub|Function)\s+(\w*(?:Oregon|Kansas|Missouri)\w*)',
                           re.IGNORECASE | re.MULTILINE)
SLOT = 'F'


@dataclass(frozen=True)
class Case:
    """One state, filing profile and opening age of the ordinary household in scenario slot 3."""

    state: str
    profile: str
    age: int

    @property
    def name(self) -> str:
        """Return a readable case name, for example ``ks-joint-40``."""
        return f'{self.state.lower()}-{self.profile.lower()}-{self.age}'

    def overrides(self) -> dict[str, dict[str, object]]:
        """The ordinary controls with this state, profile and opening age, planned through 105."""
        retire = max(67, self.age + 1)
        ages = {8: self.age, 10: retire, 45: min(70, max(68, self.age + 1)), 53: LAST_AGE}
        if self.profile == 'Joint':
            ages[9] = self.age - 2
        merged = {sheet: dict(cells) for sheet, cells in _ordinary_controls(self.profile, SLOT).items()}
        for sheet, cells in (
            # The release opens on scenario 1; select the slot these cases edit.
            *input_order.route_entries({'Inputs': {'B4': 3, 'F136': self.state, 'F137': self.profile}},
                                       ordered=True).items(),
            ('Plan Inputs', input_order.fixture_entries({f'{SLOT}{row}': value for row, value in ages.items()})),
        ):
            merged.setdefault(sheet, {}).update(cells)
        return merged


CASES = tuple(Case(state, profile, age) for state in STATES for profile in ('Single', 'Joint')
              for age in OPENING_AGES)


@dataclass(frozen=True)
class Outcome:
    """What one recalculated case shows."""

    admitted_years: object
    years: int
    unpriced: tuple[int, ...]
    last_age: int | None


def assess(source: Path, case: Case, directory: Path) -> Outcome:
    """Recalculate one case and read the input check and the state tax of every year."""
    if SOFFICE is None:
        raise RuntimeError('LibreOffice Calc is required: install it or set SOFFICE_BIN.')
    work = directory / case.name
    work.mkdir()
    fixture = work / 'input.xlsx'
    prepare_xlsx(source, fixture, case.overrides(), compact=True)
    saved = work / 'saved'
    saved.mkdir()
    calculated = recalculate(fixture, saved, work / 'profile', SOFFICE, 900)
    with Workbook(calculated) as book:
        admitted = book['Inputs']['B70'].value
        projection = book['Projection']
        years, unpriced, last_age = 0, [], None
        # Row 5 is the opening year; cash years start on row 6.
        for row in range(6, 130):
            year, age = projection[f'B{row}'].value, projection[f'C{row}'].value
            if not isinstance(year, (int, float)) or not isinstance(age, (int, float)):
                continue
            years += 1
            last_age = int(age)
            if not isinstance(projection[f'AT{row}'].value, (int, float)):
                unpriced.append(int(year))
    return Outcome(admitted, years, tuple(unpriced), last_age)


def release_sheets() -> list[str]:
    """Compile the release source plan and return its sheet order."""
    with TemporaryDirectory(prefix='r1-plan-') as folder:
        plan = Path(folder) / 'plan.json'
        run([executable, str(ROOT / 'tools' / 'model_plan.py'), OPTION, str(ROOT / 'workbook' / 'build-template.xlsx'),
             str(plan)], check=True, capture_output=True, text=True)
        return list(json.loads(plan.read_text())['order'])


def state_sheets(names: list[str]) -> list[str]:
    """Return the sheets tied to one state or one year."""
    return [name for name in names if STATE_SHEET.search(name)]


def runner_routines(source: str) -> list[str]:
    """Return every routine the runner's VBA source declares with a state in its name."""
    return sorted(set(STATE_ROUTINE.findall(source)))


def assess_all(directory: Path) -> dict[str, Outcome]:
    """Build the release source once and recalculate every case, as many at once as the environment allows."""
    source = build_source(directory / 'source')
    with ThreadPoolExecutor(max_workers=worker_count()) as pool:
        results = pool.map(lambda case: assess(source, case, directory), CASES)
        return {case.name: outcome for case, outcome in zip(CASES, results, strict=True)}
