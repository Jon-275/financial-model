"""Run the engine's macros on the fixture workbook in headless LibreOffice.

The design record gives the Runner and Writer invariants to Excel for Mac, because only
Excel shows Excel's own behaviour. This runner adds what LibreOffice can show on every
pull request: the same macros, in the same workbook file, take the same state cases
(``tests/engine_state_cases.py``) through the engine's control flow.

What a LibreOffice run does not show, and the Mac run must: a write to a protected sheet
is refused (LibreOffice lets a macro write to one, so the cases pass here even if the
Writer never unprotects), the detailed protection settings are kept (LibreOffice has no
``Protection`` object; the Writer reports that on every run here, and the cases require
that note), an input cell that holds a calculation error is refused (LibreOffice reads it
as a number), Excel's settings are restored, and a ``Long`` overflow raises an error. One
more difference is measured here and pinned by the test: LibreOffice holds every cell
number exactly, but its ``Range.Value2`` returns two of the sample numbers changed
(``VALUE2_CHANGES`` below): negative zero as zero, and the double next above one as one.
Any other changed number fails the test.

LibreOffice also holds a logical value as a number. The context formula once gave a logical
value and the text that reads the same one segment in Excel; here it gave the logical value
and the number one the same segment instead. So when the flag is replaced by its text, the
result turned stale here even then, and only the Excel run shows the status stay current
without the markers. What this runner shows is that the workbook gives every kind of cell
the marker of the kind the sheet reader loads: the case checks the segment of the cell it
types, and the test of the cell kinds checks a cell of every kind.

The driver is ``tests/engine_state_calc.bas``. It is LibreOffice Basic, not VBA. One
process runs at a time, in a throwaway profile, under the time limit of
``engine_parity.run_macro``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile
from urllib.parse import quote

import engine_parity as parity
from engine_fixture import encode
from engine_fixture_workbook import read_cells, read_protection
from engine_state_cases import LIBREOFFICE, Case, Evidence, Step
from xlsx_read import address_parts

DRIVER = Path(__file__).with_suffix('.bas')
ENTRY = 'Standard.EngineStateDriver.State_Run'
FOLDER_VARIABLE = 'ENGINE_STATE_DIR'
RUN_LIMIT = 180.0


@dataclass(frozen=True)
class StateRun:
    """How one driver run ended, and each line it logged."""

    outcome: parity.Outcome
    results: tuple[str, ...]


# Every sample number LibreOffice's ``Range.Value2`` returns changed, as (sent, returned) in ``float.hex()``.
VALUE2_CHANGES: tuple[tuple[str, str], ...] = (
    ('-0x0.0p+0', '0x0.0p+0'),
    ('0x1.0000000000001p+0', '0x1.0000000000000p+0'),
)


def install(profile: Path) -> None:
    """Install the driver and the exact number codec as the profile's library."""
    parity.install_profile(profile, {'ParityCodec': parity.harness_sources()['ParityCodec'],
                                     'EngineStateDriver': DRIVER.read_text(encoding='ascii')})


def command(step: Step) -> str:
    """One step of a case as a driver command."""
    kind = step[0]
    if kind == 'run':
        return f'run {step[1]} {step[2]}'
    if kind == 'call':
        return f'call {step[1]}'
    if kind == 'save':
        return f'save {step[1]}.xlsx'
    if kind == 'set':
        row, column = address_parts(str(step[2]))
        return f'set {step[1]} {column} {row} n {encode(float(str(step[3])))}'
    if kind == 'text':
        row, column = address_parts(str(step[2]))
        if not str(step[3]).isascii():
            raise ValueError(f'The driver types ASCII text: {step[3]!r}.')
        return f'set {step[1]} {column} {row} t {quote(str(step[3]), safe="")}'
    if kind == 'formula':
        row, column = address_parts(str(step[2]))
        if ' ' in str(step[3]) or not str(step[3]).startswith('='):
            raise ValueError(f'The driver types a formula with no space: {step[3]!r}.')
        return f'formula {step[1]} {column} {row} {step[3]}'
    raise ValueError(f'Unknown step {step!r}.')


def run_commands(profile: Path, workbook: Path, folder: Path, commands: Sequence[str], *,
                 limit: float = RUN_LIMIT) -> StateRun:
    """Run driver commands on a fresh copy of the workbook in ``folder`` and return what was logged."""
    folder.mkdir(parents=True)
    copyfile(workbook, folder / workbook.name)
    (folder / 'commands.txt').write_text(''.join(f'{row}\n' for row in (workbook.name, *commands)), encoding='ascii')
    outcome = parity.run_macro(profile, ENTRY, {FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=limit,
                               started=folder / 'started.txt')
    results = folder / 'results.txt'
    logged = results.read_text(encoding='ascii').splitlines() if results.exists() else []
    return StateRun(outcome, tuple(logged))


def run_case(profile: Path, workbook: Path, folder: Path, case: Case) -> tuple[StateRun, Evidence | None]:
    """Perform one case's steps and read back every saved copy. No evidence when the run did not finish."""
    done = run_commands(profile, workbook, folder, [command(step) for step in case.steps])
    if done.outcome.status != 'done':
        return done, None
    outcomes = [row.split(' -> ', 1)[1] for row in done.results if row.startswith(('run ', 'call '))]
    labels = [str(step[1]) for step in case.steps if step[0] == 'save']
    return done, Evidence(outcomes, {label: read_cells(folder / f'{label}.xlsx') for label in labels},
                          {label: read_protection(folder / f'{label}.xlsx') for label in labels}, LIBREOFFICE)
