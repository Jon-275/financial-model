"""Run the 17-digit measurement in Excel for Mac and write the receipt.

    python tests/excel_digits_mac.py OUT_DIR                 # prepare, probe, package, measure, save, reopen, score
    python tests/excel_digits_mac.py --calc --classes edge,sample OUT_DIR   # LibreOffice in Excel's place
    python tests/excel_digits_mac.py --verify RECEIPT        # check a receipt and the files beside it
    python tests/excel_digits_mac.py --summary RECEIPT       # print the evidence of a receipt that verifies
    python tests/excel_digits_mac.py --clear-stale OUT_DIR   # after a timeout, once Excel has been quit

Start with one Excel process at most, no workbook open, Automatic calculation and "Set
precision as displayed" off. The driver never quits Excel and closes only the workbook it
opened. It works in a new ``session-*`` folder of
``~/Library/Containers/com.microsoft.Excel/Data/Documents/financial-model-runs``, where
Excel opens files without asking, and writes its evidence to OUT_DIR, which must be new
and outside the repository.

The route (``excel_digits.run_route``; the states and invariants are listed there):

1. ``ready``: refuse a session folder an earlier run of this driver left behind, more than
   one Excel process, or an open workbook, before anything is written. A running Excel is
   asked once whether a workbook is open; that question is not a timed phase of the run.
2. ``probe``: open and close ``edges-probe.xlsx``, the 29 edge doubles alone. When Excel
   itself refuses the file the edges are left out of the workbook and counted as refused.
3. ``measure``: open ``excel-digits.xlsm`` (its SHA-256 is checked), run
   ``ExcelDigits_Measure``, save and close. The saved copy is kept as ``save1.xlsm``.
4. ``readback``: open the saved copy, run ``ExcelDigits_ReadBack``, save again and close.
   The second save is kept as ``save2.xlsm``.

Every Apple event has a limit (``TIMEOUTS``). One that passes it puts the run in the state
``timed-out``: nothing is closed and nothing is removed, because a macro may still be
writing; ``OUT_DIR/timeout.json`` names the phase, the session folder and the Excel
process; the command exits 2; and the next run refuses until Excel has been quit and
``--clear-stale OUT_DIR`` has copied the session into OUT_DIR and removed it.

D6 (Excel left as found): each ``open`` requires an empty session, Automatic calculation and
an unchanged automation security setting; each macro refuses precision as displayed; one
Excel process runs every phase; every phase ends with the one workbook closed. Not
restored: nothing is known to change, and ``open`` asks Excel not to list the file as recent.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from argparse import ArgumentParser
from collections.abc import Callable, Sequence
from pathlib import Path
from shutil import copytree, rmtree
from subprocess import CalledProcessError, SubprocessError, TimeoutExpired, run
from tempfile import TemporaryDirectory, mkdtemp
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import engine_parity as parity
import excel_digits as digits
from engine_state_mac import digest
from excel_digits import EXCEL, MARKER, TimedOut
from xlsx_values import X

LIBREOFFICE = 'LibreOffice'
SCRIPT = Path(__file__).with_suffix('.applescript')
CALC_DRIVER = Path(__file__).with_name('excel_digits_calc.bas')
CALC_ENTRY = 'Standard.ExcelDigitsCalc.Digits_Run'
CALC_VARIABLE = 'EXCEL_DIGITS_DIR'
# Seconds an Apple event may take, by action.
TIMEOUTS = {'ready': 60, 'open': 60, 'close': 60, 'save': 60, 'measure': 120, 'readback': 60}
# Seconds osascript may take beyond its own limit before the driver stops waiting.
GRACE = 15.0
TIMED_OUT = '-1712'
# Seconds a phase may take in a receipt that verifies (D10). Excel's table is ``excel_digits.EXCEL_TIMED``.
CALC_BUDGETS = {'probe': 120.0, 'measure': 120.0, 'readback': 120.0}
CALC_PHASES = ('probe', 'measure', 'readback')
CALC_TIMED = digits.timed(CALC_PHASES, CALC_BUDGETS)
CALC_LIMIT = 120.0
CODE_NAME = 'ThisWorkbook'


class ScriptError(ValueError):
    """The launcher script ended with an error: its own refusal, or one Excel gave."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.refused = 'refused:' in message


def osascript(arguments: Sequence[str], limit: float) -> str:
    """Send one action of the launcher script and return its answer."""
    return run(['/usr/bin/osascript', str(SCRIPT), *arguments], capture_output=True, text=True, timeout=limit,
               check=True).stdout.strip()


def excel_pid() -> str | None:
    """The one Excel process, none, or a refusal when there is more than one."""
    from mac_funding_proof_driver import MacExcel

    return MacExcel().pid()


def excel_runs() -> Path:
    """The folder in Excel's container that holds every harness session."""
    from mac_funding_proof_driver import EXCEL_DOCUMENTS, RUNS

    return EXCEL_DOCUMENTS / RUNS


def excel_build(opened: str) -> str:
    """The build of the Excel application that answered ``open``."""
    import engine_state_mac

    return engine_state_mac.excel_build(opened)


class ExcelHost:
    """The real Excel for Mac, one process and one workbook at a time, through the launcher script."""

    name = EXCEL
    budgets = digits.EXCEL_BUDGETS
    phase_names = digits.EXCEL_PHASES
    sources = (Path(__file__), SCRIPT)

    def __init__(self, *, send: Callable[[Sequence[str], float], str] | None = None,
                 pid: Callable[[], str | None] | None = None, runs: Path | None = None,
                 build: Callable[[str], str] | None = None) -> None:
        self.send, self.pid, self.build_of = send or osascript, pid or excel_pid, build or excel_build
        self.runs = runs if runs is not None else excel_runs()
        self.phases: list[tuple[str, float]] = []
        self.same_process = True
        self.process: str | None = None
        self.opened = ''

    def stale(self) -> list[Path]:
        """The session folders an earlier run of this driver left in Excel's container."""
        return sorted(path.parent for path in self.runs.glob(f'session-*/{MARKER}'))

    def ready(self) -> None:
        """Refuse a stale session, more than one Excel process, or an open workbook.

        The question to a running Excel is asked before the run begins and under its own
        limit (``TIMEOUTS``), so it is not one of the run's timed phases.
        """
        stale = self.stale()
        if stale:
            raise ValueError(f'An earlier run left {len(stale)} session folders: {", ".join(map(str, stale))}. Quit '
                             'Excel and run --clear-stale on that run\'s evidence folder first.')
        if self.pid() is not None:
            self.event('ready', 'ready', self.runs)
            self.phases.clear()

    def session(self, out: Path) -> Path:
        """A new folder inside Excel's container, so Excel asks for no file access."""
        self.runs.mkdir(parents=True, exist_ok=True)
        return Path(mkdtemp(prefix='session-', dir=self.runs)).resolve(strict=True)

    def event(self, phase: str, action: str, workbook: Path, *arguments: str) -> str:
        """Send one Apple event under its limit, timed under the phase, in the one Excel process."""
        if self.process is not None and self.pid() != self.process:
            self.same_process = False
            raise ValueError('The run changed Excel processes.')
        limit = TIMEOUTS[action]
        started = time.monotonic()
        try:
            answer = self.send([action, workbook.name, str(workbook), str(limit), *arguments], limit + GRACE)
        except TimeoutExpired:
            raise TimedOut(phase, time.monotonic() - started, self.process) from None
        except CalledProcessError as error:
            message = (error.stderr or '').strip() or f'osascript ended with exit {error.returncode}.'
            if TIMED_OUT in message:
                raise TimedOut(phase, time.monotonic() - started, self.process) from None
            raise ScriptError(message) from None
        finally:
            seconds = time.monotonic() - started
            if self.phases and self.phases[-1][0] == phase:
                self.phases[-1] = (phase, self.phases[-1][1] + seconds)
            else:
                self.phases.append((phase, seconds))
        if self.process is None:
            self.process = self.pid()
        elif self.pid() != self.process:
            self.same_process = False
            raise ValueError('The run changed Excel processes.')
        return answer

    def probe(self, workbook: Path) -> str:
        """Open and close the edges alone. Excel's own refusal of the file is returned; the script's is raised."""
        try:
            self.opened = self.event('probe', 'open', workbook, digest(workbook))
        except ScriptError as error:
            if error.refused:
                raise
            return str(error)
        self.event('probe', 'close', workbook)
        return ''

    def within(self, number: int, workbook: Path, macro: str, folder: Path) -> None:
        """Open the workbook, run the macro, save and close. After a timeout nothing more is sent."""
        self.opened = self.event(f'open-{number}', 'open', workbook, digest(workbook))
        try:
            self.event(macro, macro, workbook, str(folder))
            self.event(f'save-{number}', 'save', workbook)
        except TimedOut:
            raise
        except BaseException:
            self.event(f'close-{number}', 'close', workbook)
            raise
        self.event(f'close-{number}', 'close', workbook)

    def measure(self, workbook: Path, folder: Path) -> None:
        """Phase 1 and the first save."""
        self.within(1, workbook, 'measure', folder)

    def readback(self, workbook: Path, folder: Path) -> None:
        """Phase 3 and the second save, on the copy the first save left."""
        self.within(2, workbook, 'readback', folder)

    def build(self) -> str:
        """Excel's build, from the application that answered the last ``open``."""
        return self.build_of(self.opened) if self.opened else ''

    def discard(self, session: Path) -> None:
        """Remove the session folder: only one a harness made in Excel's container."""
        if session.parent != self.runs.resolve() or not session.name.startswith('session-'):
            raise ValueError("Only a harness session folder in Excel's container can be removed.")
        rmtree(session)


def restore_code_name(workbook: Path) -> bool:
    """Write the workbook's code name back into a copy LibreOffice saved; True when it was missing.

    LibreOffice 26.8.3 saves a macro workbook without ``codeName="ThisWorkbook"``, and on
    reopening such a copy its Basic finds no ``ThisWorkbook.Worksheets`` (error 423). Only
    ``xl/workbook.xml`` changes: every sheet part keeps the bytes LibreOffice saved.
    """
    with ZipFile(workbook) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    root = etree.fromstring(parts['xl/workbook.xml'])
    properties = root.find(X + 'workbookPr')
    if properties is None:
        properties = etree.Element(X + 'workbookPr')
        root.insert(0, properties)
    if properties.get('codeName') == CODE_NAME:
        return False
    properties.set('codeName', CODE_NAME)
    parts['xl/workbook.xml'] = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
    workbook.unlink()
    with ZipFile(workbook, 'x', ZIP_DEFLATED, compresslevel=1) as output:
        for name, content in parts.items():
            output.writestr(name, content)
    return True


class CalcHost:
    """Headless LibreOffice in Excel's place: one process a phase, the workbook's own modules run by a driver.

    After each save the workbook's code name is written back (``restore_code_name``), so
    the second phase can run the workbook's own module on the copy LibreOffice saved.
    """

    name = LIBREOFFICE
    budgets = CALC_BUDGETS
    phase_names = CALC_PHASES
    sources = (Path(__file__), CALC_DRIVER)

    def __init__(self, limit: float = CALC_LIMIT) -> None:
        self.limit = limit
        self.phases: list[tuple[str, float]] = []
        self.same_process = True
        self.scratch: TemporaryDirectory[str] | None = None

    def ready(self) -> None:
        """Refuse when there is no LibreOffice to start."""
        if parity.SOFFICE is None:
            raise ValueError('missing: soffice was not found (set SOFFICE_BIN).')

    def session(self, out: Path) -> Path:
        """A new folder in the output folder."""
        folder = out / 'work'
        folder.mkdir()
        return folder

    def profile(self) -> Path:
        """The throwaway profile with the driver installed, created at the first phase."""
        if self.scratch is None:
            self.scratch = TemporaryDirectory(prefix='excel-digits-calc-')
            created = parity.create_profile(Path(self.scratch.name) / 'profile')
            if created.status != 'done':
                raise ValueError(f'{created.status}: {created.detail}')
            parity.install_profile(Path(self.scratch.name) / 'profile',
                                   {'ExcelDigitsCalc': CALC_DRIVER.read_text(encoding='ascii')})
        return Path(self.scratch.name) / 'profile'

    def phase(self, name: str, workbook: Path, macro: str) -> None:
        """Open the workbook in one LibreOffice process, run the macro and keep the copy it saved."""
        folder = workbook.parent
        (folder / 'calc-command.txt').write_text(f'{workbook.name} {macro} calc-saved.xlsm\n', encoding='ascii')
        (folder / 'calc-error.txt').unlink(missing_ok=True)
        outcome = parity.run_macro(self.profile(), CALC_ENTRY, {CALC_VARIABLE: str(folder)},
                                   done=folder / 'calc-done.txt', limit=self.limit,
                                   started=folder / 'calc-started.txt')
        self.phases.append((name, outcome.seconds))
        if outcome.status != 'done':
            raise ValueError(f'{outcome.status}: {digits.read_line(folder / "calc-error.txt") or outcome.detail}')
        if macro != '-':
            (folder / 'calc-saved.xlsm').replace(workbook)
            restore_code_name(workbook)

    def probe(self, workbook: Path) -> str:
        """Open and close the edges alone."""
        self.phase('probe', workbook, '-')
        return ''

    def measure(self, workbook: Path, folder: Path) -> None:
        """Phase 1 and the first save."""
        self.phase('measure', workbook, 'ExcelDigits_Measure')

    def readback(self, workbook: Path, folder: Path) -> None:
        """Phase 3 and the second save."""
        self.phase('readback', workbook, 'ExcelDigits_ReadBack')

    def build(self) -> str:
        """The version line LibreOffice prints."""
        return parity.soffice_version()

    def discard(self, session: Path) -> None:
        """Remove the session folder and the profile."""
        rmtree(session)
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None


def clear_stale(out: Path, host: ExcelHost) -> str:
    """After a timeout: copy the session a run left into its evidence folder and remove it.

    Refused while the Excel process of that run is still there, or while any Excel process
    is when the run never learned its process: a macro may still be writing.
    """
    late = json.loads((out / 'timeout.json').read_text(encoding='utf-8'))
    session, process = Path(late['session']), host.pid()
    if process is not None and (late['pid'] is None or process == late['pid']):
        raise ValueError(f'Excel process {process} is still running. Quit Excel first.')
    if not (session / MARKER).is_file():
        raise ValueError(f'{session} is not a session folder of this driver, or is already removed.')
    copytree(session, out / digits.SESSION)
    host.discard(session)
    return f'Copied {session.name} into {out / digits.SESSION} and removed it.'


def checked(found: dict[str, Any], out: Path, *, calc: bool) -> list[str]:
    """What is wrong with a receipt: for Excel on every class, or for the Calc route on the classes it names."""
    if calc:
        return digits.verify(found, out, host=LIBREOFFICE, classes=found.get('classes') or digits.CLASSES,
                             sources=CalcHost.sources, budgets=CALC_TIMED)
    return digits.verify(found, out, sources=ExcelHost.sources)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurement, verify a receipt, print its evidence or clear a timed-out session.

    Exit 0 only for a receipt that verifies; 2 after a timeout.
    """
    parser = ArgumentParser(description=(__doc__ or '').split('\n', maxsplit=1)[0])
    parser.add_argument('out', type=Path, nargs='?', help='a new folder outside the repository for the evidence')
    parser.add_argument('--calc', action='store_true', help='run in headless LibreOffice in place of Excel')
    parser.add_argument('--classes', default=','.join(digits.CLASSES), help='the classes to run, with --calc')
    parser.add_argument('--verify', type=Path, help='check this receipt and the files beside it')
    parser.add_argument('--summary', type=Path, help='print the evidence of this receipt, when it verifies')
    parser.add_argument('--clear-stale', type=Path, help='the evidence folder of a run that timed out')
    options = parser.parse_args(argv)
    try:
        if options.clear_stale is not None:
            print(clear_stale(options.clear_stale, ExcelHost()))
            return 0
        if options.verify is not None or options.summary is not None:
            path = options.verify or options.summary
            found = json.loads(path.read_text(encoding='utf-8'))
            problems = checked(found, path.parent, calc=options.calc)
            if options.summary is not None and not problems:
                print(json.dumps(digits.summary(found), indent=1))
                return 0
            print(digits.table(found), end='', file=sys.stderr if options.summary else sys.stdout)
            for problem in problems:
                print(problem, file=sys.stderr if options.summary else sys.stdout)
            return 1 if problems else 0
        if options.out is None:
            parser.error('Name a new evidence folder, or use --verify, --summary or --clear-stale.')
        if not options.calc and platform.system() != 'Darwin':
            parser.error('The measurement runs in Excel for Mac.')
        if not options.calc and options.classes != ','.join(digits.CLASSES):
            parser.error('In Excel the measurement runs every class.')
        found = digits.run_route(options.out, CalcHost() if options.calc else ExcelHost(),
                                 classes=options.classes.split(','))
    except TimedOut as late:
        print(f'timed-out: {late} Nothing was closed or removed. Quit Excel, then run --clear-stale '
              f'{options.out} and start again with a new folder.')
        return 2
    except (SubprocessError, OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    (options.out / 'receipt.json').write_text(json.dumps(found, indent=1) + '\n', encoding='utf-8')
    print(digits.table(found), end='')
    problems = checked(found, options.out, calc=options.calc)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
