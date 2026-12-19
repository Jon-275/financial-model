"""Run the facts parity in Excel for Mac and write the receipt for the pull request.

LibreOffice runs the VBA facts on every pull request (``FactsInLibreOffice``). Excel is the
host the engine ships in, and it differs where it matters here: a ``Double`` that
overflows stops Excel's VBA with error 6, where LibreOffice gives infinity. This driver
runs the same facts mode on the same fixture in the real Excel, one workbook and one Excel
process at a time, and compares every value with Python's bit for bit.

    python tests/engine_facts_mac.py OUT_DIR            # package, export, run in Excel, write OUT_DIR/receipt.json
    python tests/engine_facts_mac.py --calc OUT_DIR     # the same route with LibreOffice in Excel's place
    python tests/engine_facts_mac.py --verify RECEIPT   # check a receipt against this commit

The route, step by step:

1. Package a test workbook (``engine-facts.xlsm``): the engine fixture workbook of
   ``engine_fixture_workbook`` with every engine module, and beside them the four harness
   modules. The facts read their inputs from the fixture files through the typed store,
   as in LibreOffice; the workbook's sheets are not read.
2. Export the facts fixture of every household (``engine_fixture.export_facts``) into a
   new session folder inside Excel's container, where Excel opens files without asking.
3. Open the workbook in Excel through ``engine_state_mac.applescript`` (``open`` checks
   the file's SHA-256), call ``ParityFacts_RunIn`` with the fixture folder (``facts``)
   and close the workbook without saving it.
4. Read ``done.txt``, ``error.txt`` and ``errors.txt`` (one line a household that stopped
   with a run-time error, an overflow included: household, path and error), compare
   every household's ``actual_facts.txt`` with ``expected_facts.txt`` and the host's answer
   to every refusal case with Python's (``engine_parity.compare_facts``), copy the fixture
   and the workbook into OUT_DIR and remove the session folder.

The receipt holds the commit, the host (Excel's build, macOS's build, the architecture),
the SHA-256 of every module source, of the files that decide the route (this driver, the
script, the fixture exporter, the comparison and the fixture builder), of the packaged
workbook and of the fixture files; the households; the values expected, compared,
differing, missing, extra and repeated; the refusal cases and each answered differently
from Python; every difference and every household error by name; and the time the run
took. ``--verify`` exits 0 only for a receipt that names Excel for Mac, this commit and
these files, with the run done, no household error, the pinned households and values
compared and none differing, missing, extra or repeated, the pinned refusal cases all
answered as Python answers them, and whose counts, differences, refusal answers, outcome,
fixture digest, workbook digest and module text the files saved beside it give again
(``check_evidence``). The host, its build and the time are the
run's own statement: no saved file can show which host wrote the values, so an edited
host name is not caught.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from argparse import ArgumentParser
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from shutil import copytree, rmtree
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import engine_fixture
import engine_fixture_workbook
import engine_parity as parity
import engine_state_mac
from engine_state_mac import commit, digest, macos_build, module_hashes

# The fixture this commit compares: test_engine_facts_export pins the same counts.
HOUSEHOLDS = 71
VALUES = 656_842
REFUSALS = 29
EXCEL = 'Excel for Mac'
WORKBOOK = 'engine-facts.xlsm'
FIXTURE = 'fixture'
# The files of one household that decide what is compared. Run files (actual values, done) are not hashed.
HOUSEHOLD_FILES = ('inputs.txt', 'identity.txt', 'expected_facts.txt')
SOURCES = (Path(__file__), engine_state_mac.SCRIPT, Path(str(engine_fixture.__file__)),
           Path(str(parity.__file__)), Path(str(engine_fixture_workbook.__file__)))
SHOWN = 20


class HostDidNotFinish(ValueError):
    """LibreOffice was missing or did not finish in time: a test settles it by the fail-not-skip rule."""

    def __init__(self, outcome: parity.Outcome) -> None:
        super().__init__(f'LibreOffice did not finish: {outcome.status}: {outcome.detail}')
        self.outcome = outcome


class Host(Protocol):
    """Where the facts macro runs: Excel for Mac, or LibreOffice in its place."""

    name: str

    def session(self, out: Path) -> Path:
        """A new, empty folder the host can open files in."""

    def run(self, workbook: Path, folder: Path) -> str:
        """Run ``ParityFacts_RunIn`` of the workbook on the fixture folder; return the host's build."""

    def discard(self, session: Path) -> None:
        """Remove the session folder."""


class ExcelHost:
    """The real Excel for Mac, driven through the state cases' AppleScript launcher."""

    name = EXCEL

    def session(self, out: Path) -> Path:
        """A new folder inside Excel's container, so Excel asks for no file access."""
        from mac_funding_proof_driver import excel_working_copy

        return excel_working_copy(WORKBOOK).parent

    def run(self, workbook: Path, folder: Path) -> str:
        """Open the one workbook, run the facts mode, close it unsaved; one Excel process throughout."""
        excel = engine_state_mac.Excel()
        opened = excel.call('open', workbook, digest(workbook))
        pid = excel.pid()
        try:
            excel.call('facts', workbook, str(folder))
            if excel.pid() != pid:
                raise ValueError('The run changed Excel processes.')
        finally:
            excel.call('close', workbook)
        return engine_state_mac.excel_build(opened)

    def discard(self, session: Path) -> None:
        """Remove the session folder: only one the harness made in Excel's container."""
        from mac_funding_proof_driver import discard_working_copy

        discard_working_copy(session / WORKBOOK)


class CalcHost:
    """Headless LibreOffice in Excel's place: the modules packaged in the workbook, run by ``engine_parity``."""

    name = 'LibreOffice'

    def __init__(self, limit: float = parity.FACTS_LIMIT) -> None:
        self.limit = limit

    def session(self, out: Path) -> Path:
        """A new folder in the output folder."""
        folder = out / 'session'
        folder.mkdir()
        return folder

    def run(self, workbook: Path, folder: Path) -> str:
        """Install the packaged text of every module LibreOffice runs, and run the facts mode."""
        packaged = packaged_sources(workbook)
        with TemporaryDirectory(prefix='engine-facts-mac-calc-') as scratch:
            profile = Path(scratch) / 'profile'
            created = parity.create_profile(profile)
            if created.status != 'done':
                raise HostDidNotFinish(created)
            parity.install_profile(profile, {name: packaged[name] for name in parity.loader_sources()})
            outcome = parity.run_macro(profile, parity.FACTS_ENTRY, {parity.FOLDER_VARIABLE: str(folder)},
                                       done=folder / 'done.txt', limit=self.limit, started=folder / 'started.txt')
        if outcome.status in ('timeout', 'missing'):
            raise HostDidNotFinish(outcome)
        return parity.soffice_version()

    def discard(self, session: Path) -> None:
        """Remove the session folder."""
        rmtree(session)


def harness_texts() -> dict[str, str]:
    """The harness modules as the workbook holds them: each with its own name line first."""
    from vba_modules import HARNESS, sources

    return {name: f'Attribute VB_Name = "{name}"\n{text}' for name, text in sources(HARNESS).items()}


def package(folder: Path) -> Path:
    """Build the fixture workbook with the engine modules and add the harness modules; return it."""
    from pyopenvba import ExcelFile

    built = engine_fixture_workbook.build_fixture(folder / 'build')
    workbook = folder / WORKBOOK
    workbook.write_bytes(built.read_bytes())
    with ExcelFile(workbook) as book:
        project = book.vba_project()
        for name, text in harness_texts().items():
            project.add_module(name, text.replace('\n', '\r\n'))
        book.save()
    rmtree(folder / 'build')
    return workbook


def packaged_sources(workbook: Path) -> dict[str, str]:
    """Every standard module of a packaged workbook, as source text: line ends LF, the name line removed."""
    from pyopenvba import ExcelFile

    with ExcelFile(workbook) as book:
        modules = dict(book.vba_modules())
    texts: dict[str, str] = {}
    for name, text in modules.items():
        lines = text.replace('\r\n', '\n').split('\n')
        if lines[:1] == [f'Attribute VB_Name = "{name}"']:
            texts[name] = '\n'.join(lines[1:])
        else:
            texts[name] = '\n'.join(lines)
    return texts


def expected_sources() -> dict[str, str]:
    """What ``packaged_sources`` must give for every engine and harness module."""
    from vba_modules import ENGINE, HARNESS, sources

    return {name: text.split('\n', 1)[1] if text.startswith('Attribute VB_Name') else text
            for name, text in sources((*ENGINE, *HARNESS)).items()}


def fixture_files(folder: Path) -> list[str]:
    """The files of a fixture that decide what is compared, by relative path, in a fixed order."""
    listed = (folder / 'households.txt').read_text(encoding='ascii').splitlines()
    refusals = [f'{engine_fixture.REFUSALS}/{file}' for file in engine_fixture.REFUSAL_FILES
                if (folder / engine_fixture.REFUSALS).is_dir()]
    return ['manifest.txt', 'households.txt', *(f'{name}/{file}' for name in listed for file in HOUSEHOLD_FILES),
            *refusals]


def fixture_digest(folder: Path) -> str:
    """One SHA-256 over the path and SHA-256 of every file ``fixture_files`` names."""
    total = sha256()
    for relative in fixture_files(folder):
        total.update(f'{relative} {digest(folder / relative)}\n'.encode('ascii'))
    return total.hexdigest()


def source_hashes() -> dict[str, str]:
    """The SHA-256 of each file that decides the route, by its path in the repository."""
    return {path.resolve().relative_to(ROOT).as_posix(): digest(path) for path in SOURCES}


def export(folder: Path, households: Mapping[str, Any] | None = None) -> engine_fixture.Manifest:
    """Export the facts fixture of the given households, or of every household of the fixture set."""
    return engine_fixture.export_facts(folder, engine_fixture.fixture_households() if households is None
                                       else households)


def read_text(path: Path) -> str:
    """A file's text without its last line end, or empty when there is no file."""
    return path.read_text(encoding='ascii').rstrip('\n') if path.exists() else ''


def outcome_of(folder: Path) -> tuple[str, str, list[str]]:
    """How the macro ended (``done``, ``failed`` or ``no done-file``), error.txt, and each line of errors.txt."""
    done = read_text(folder / 'done.txt') or 'no done-file'
    errors = [line for line in read_text(folder / 'errors.txt').splitlines() if line]
    return done, read_text(folder / 'error.txt'), errors


def run_route(out: Path, host: Host, *, households: Mapping[str, Any] | None = None,
              total: int = VALUES) -> dict[str, Any]:
    """Package, export, run on the host, compare and return the receipt; keep the fixture in ``out``."""
    if out.exists():
        raise FileExistsError('Use a new evidence directory.')
    out.mkdir(parents=True)
    session = host.session(out)
    try:
        workbook = package(session)
        folder = session / FIXTURE
        manifest = export(folder, households)
        started = time.monotonic()
        build = host.run(workbook, folder)
        seconds = time.monotonic() - started
        status, detail, errors = outcome_of(folder)
        report = parity.compare_facts(folder, total=total)
        found = receipt(host.name, build, workbook, folder, manifest, report, status=status, detail=detail,
                        errors=errors, seconds=seconds)
        copytree(folder, out / FIXTURE)
        (out / WORKBOOK).write_bytes(workbook.read_bytes())
    finally:
        host.discard(session)
    return found


def receipt(host: str, build: str, workbook: Path, folder: Path, manifest: engine_fixture.Manifest,
            report: parity.FactsReport, *, status: str, detail: str, errors: Sequence[str],
            seconds: float) -> dict[str, Any]:
    """The receipt of one run."""
    size = sum(path.stat().st_size for path in (folder / relative for relative in fixture_files(folder)))
    return {
        'commit': commit(), 'host': host, 'host_build': build, 'macos_build': macos_build(),
        'architecture': platform.machine(), 'modules': module_hashes(), 'sources': source_hashes(),
        'workbook': digest(workbook), 'workbook_bytes': workbook.stat().st_size,
        'fixture': fixture_digest(folder), 'fixture_bytes': size,
        'households': len(report.households),
        'values': {'expected': manifest.counts['values'], 'compared': report.count('compared'),
                   'differing': report.count('differing'), 'missing': report.count('missing'),
                   'extra': report.count('extra'), 'repeated': report.count('repeated')},
        'households_without_values': list(report.absent), 'folders_not_listed': list(report.unlisted),
        'differences': [*report.differences(), *report.named][:SHOWN],
        'refusals': {'cases': report.refusal_cases, 'differing': list(report.refusals)},
        'outcome': status, 'detail': detail, 'household_errors': list(errors), 'seconds': round(seconds, 1),
    }


def current_fixture_digest() -> str:
    """The digest of the fixture this commit exports, from a fresh export."""
    with TemporaryDirectory(prefix='engine-facts-mac-verify-') as scratch:
        folder = Path(scratch) / FIXTURE
        export(folder)
        return fixture_digest(folder)


def verify(found: Mapping[str, Any], *, fixture: Callable[[], str] | None = None) -> list[str]:
    """What is wrong with a receipt for this commit; an empty list when nothing is.

    ``fixture`` gives the digest the receipt must name; by default ``current_fixture_digest``,
    looked up when ``verify`` runs, so that a test can replace it.
    """
    if fixture is None:
        fixture = current_fixture_digest
    problems: list[str] = []
    if found.get('host') != EXCEL:
        problems.append(f'The receipt is from {found.get("host")}, not {EXCEL}.')
    if found.get('commit') != commit():
        problems.append(f'The receipt is for commit {found.get("commit")}, not this one.')
    if found.get('modules') != module_hashes():
        problems.append('A module source differs from the one the receipt was written for.')
    if found.get('sources') != source_hashes():
        problems.append('The driver, its script, the exporter, the comparison or the fixture builder differ from the '
                        'ones the receipt was written for.')
    if found.get('fixture') != fixture():
        problems.append('The fixture files differ from the ones this commit exports.')
    if found.get('outcome') != 'done' or found.get('detail') != '':
        problems.append(f'The run did not finish done: {found.get("outcome")} {found.get("detail")}'.rstrip() + '.')
    if found.get('household_errors') != []:
        problems.append(f'{len(found.get("household_errors") or [])} households stopped with an error.')
    if found.get('households') != HOUSEHOLDS:
        problems.append(f'The receipt compared {found.get("households")} households, not {HOUSEHOLDS}.')
    values = found.get('values') if isinstance(found.get('values'), dict) else {}
    if values.get('expected') != VALUES or values.get('compared') != VALUES:
        problems.append(f'The receipt compared {values.get("compared")} of {values.get("expected")} values, not the '
                        f'pinned {VALUES}.')
    for count in ('differing', 'missing', 'extra', 'repeated'):
        if values.get(count) != 0:
            problems.append(f'{values.get(count)} values {count}.')
    if found.get('households_without_values') != [] or found.get('folders_not_listed') != []:
        problems.append('A household has no values, or a folder that is not listed has some.')
    refusals = found.get('refusals') if isinstance(found.get('refusals'), dict) else {}
    if refusals != {'cases': REFUSALS, 'differing': []}:
        problems.append(f'The receipt holds {refusals.get("cases")} refusal cases with '
                        f'{len(refusals.get("differing") or [])} answered differently, not the pinned {REFUSALS} with none.')
    for name in ('host_build', 'macos_build', 'architecture', 'workbook'):
        if not found.get(name):
            problems.append(f'The receipt names no {name}.')
    return problems


def check_evidence(out: Path, found: Mapping[str, Any]) -> list[str]:
    """What the files a run left beside its receipt contradict in it; an empty list when nothing does.

    The receipt's counts, differences, outcome and household errors are recomputed from the
    saved fixture (each household's ``actual_facts.txt``, ``done.txt``, ``error.txt`` and
    ``errors.txt``), the fixture digest from the saved files, and the workbook digest and
    module text from the saved workbook. The host's name and build, macOS's build, the
    architecture and the time are the run's own statement: no saved file holds them.
    """
    folder, workbook = out / FIXTURE, out / WORKBOOK
    missing = [name for name, path in ((FIXTURE, folder / 'households.txt'), (WORKBOOK, workbook))
               if not path.is_file()]
    if missing:
        return [f'The evidence folder holds no {" and no ".join(missing)} beside the receipt.']
    problems: list[str] = []
    if fixture_digest(folder) != found.get('fixture'):
        problems.append('The saved fixture is not the one the receipt names.')
    if digest(workbook) != found.get('workbook') or workbook.stat().st_size != found.get('workbook_bytes'):
        problems.append('The saved workbook is not the one the receipt names.')
    packaged = packaged_sources(workbook)
    if {name: packaged.get(name) for name in expected_sources()} != expected_sources():
        problems.append('The saved workbook does not hold every module as this commit writes it.')
    report = parity.compare_facts(folder, total=VALUES)
    recounted = {count: report.count(count) for count in ('compared', 'differing', 'missing', 'extra', 'repeated')}
    stated = found.get('values') if isinstance(found.get('values'), dict) else {}
    if {count: stated.get(count) for count in recounted} != recounted or found.get('households') != len(
            report.households):
        problems.append('The saved actual values give other counts than the receipt: '
                        + ', '.join(f'{value} {count}' for count, value in recounted.items()) + '.')
    if (found.get('households_without_values') != list(report.absent)
            or found.get('folders_not_listed') != list(report.unlisted)
            or found.get('differences') != [*report.differences(), *report.named][:SHOWN]):
        problems.append('The saved actual values name other differences than the receipt.')
    if found.get('refusals') != {'cases': report.refusal_cases, 'differing': list(report.refusals)}:
        problems.append(f'The saved refusal answers give {report.refusal_summary()}, not what the receipt says.')
    status, detail, errors = outcome_of(folder)
    if (found.get('outcome'), found.get('detail'), found.get('household_errors')) != (status, detail, errors):
        problems.append(f'The saved run files say {status} {detail}'.rstrip()
                        + f' with {len(errors)} household errors, not what the receipt says.')
    return problems


def table(found: Mapping[str, Any]) -> str:
    """The receipt as the lines for the pull request."""
    values = found['values']
    refusals = found.get('refusals') or {'cases': 0, 'differing': []}
    rows = [f'Commit `{found["commit"]}`, {found["host"]} {found["host_build"]}, macOS {found["macos_build"]}, '
            f'{found["architecture"]}.',
            f'Facts parity: {found["households"]} households, {values["compared"]} of {values["expected"]} values '
            f'compared, {values["differing"]} differing, {values["missing"]} missing, {values["extra"]} extra, '
            f'{values["repeated"]} repeated, in {found["seconds"]} s. Run: {found["outcome"]}'
            f'{" (" + found["detail"] + ")" if found["detail"] else ""}. Household errors: '
            f'{len(found["household_errors"])}.',
            f'Refusals: {refusals["cases"]} cases, {len(refusals["differing"])} answered differently from Python.',
            f'Fixture {found["fixture_bytes"]:,} bytes, workbook {found["workbook_bytes"]:,} bytes.']
    rows.extend(f'- error: {line}' for line in found['household_errors'])
    rows.extend(f'- refusal case: {line}' for line in refusals['differing'])
    rows.extend(f'- {line}' for line in found['differences'])
    return '\n'.join(rows) + '\n'


def main(argv: Sequence[str] | None = None) -> int:
    """Run the facts in Excel for Mac (or LibreOffice), or verify a receipt. Exit 0 only for a receipt that passes."""
    parser = ArgumentParser(description=(__doc__ or '').split('\n', maxsplit=1)[0])
    parser.add_argument('out', type=Path, nargs='?', help='a new folder for the fixture, the workbook and receipt.json')
    parser.add_argument('--calc', action='store_true', help='run in headless LibreOffice in place of Excel')
    parser.add_argument('--verify', type=Path, help='check this receipt against the commit')
    options = parser.parse_args(argv)
    if options.verify is not None:
        found = json.loads(options.verify.read_text(encoding='utf-8'))
        problems = [*verify(found), *check_evidence(options.verify.parent, found)]
        print(table(found), end='')
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    if options.out is None:
        parser.error('Name a new evidence folder, or use --verify.')
    if not options.calc and platform.system() != 'Darwin':
        parser.error('The facts parity runs in Excel for Mac.')
    host: Host = CalcHost() if options.calc else ExcelHost()
    try:
        found = run_route(options.out, host)
    except (SubprocessError, OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    (options.out / 'receipt.json').write_text(json.dumps(found, indent=2) + '\n', encoding='utf-8')
    print(table(found), end='')
    problems = [*verify(found), *check_evidence(options.out, found)]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
