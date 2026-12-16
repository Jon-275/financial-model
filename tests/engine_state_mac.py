"""Run the engine's state cases in Excel for Mac and write the receipt for the pull request.

The Runner and the Writer are Excel-only code, and Excel for Mac is the authority for
them. This driver takes the cases of ``tests/engine_state_cases.py`` through the real
Excel on a fresh copy of the fixture workbook, one workbook and one Excel process at a
time, and compares every cell of every saved copy.

    python tests/engine_state_mac.py OUT_DIR            # build the fixture, run, write OUT_DIR/receipt.json
    python tests/engine_state_mac.py --verify RECEIPT   # check a receipt against this commit

Start with no workbook open in Excel, and with Automatic calculation. The receipt holds:
the commit, the Excel build, the macOS build and the architecture; the SHA-256 of every
module source, of the files that decide what a case is (the cases, this driver, its
script and the fixture builder) and of each fixture workbook; for each case its id,
invariant, result, cells compared, cells differing and failures, and whether Excel's
settings and each sheet's protection were the same after every run, with the settings
compared, the ones not checked and every differing line (setting, value before, value
after); the name of every packaged module Excel's own save changed; what no case shows
(``engine_state_cases.UNTESTED``); and the parity counts (paths run, fields compared,
fields differing), which are zero while the kernel is a stub.

``--verify`` exits 0 only for a receipt of this commit and these files in which every
case passed with no failure listed, the settings and the protection of every fixture
sheet were compared and restored, Excel's save changed no module but the old runner
(which it is known to re-case), and the parity counts are the stub's.
"""

from __future__ import annotations

import json
import platform
import sys
from argparse import ArgumentParser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from subprocess import SubprocessError, check_output

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_fixture_workbook
import engine_state_cases
from engine_fixture_workbook import LEDGERS, STANDARD, build_fixture, read_cells, read_protection
from engine_state_cases import CASES, EXCEL, UNTESTED, Case, CaseResult, Evidence, Step, judge

SCRIPT = Path(__file__).with_suffix('.applescript')
# The files that decide what a case is and how it is judged. A receipt names the hash of each.
SOURCES = (Path(str(engine_state_cases.__file__)), Path(__file__), SCRIPT, Path(str(engine_fixture_workbook.__file__)))
# Every sheet of the fixture: the inputs, the state and each ledger. The snapshot must read them all.
SHEET_TOTAL = 2 + len(LEDGERS)
# The one module Excel's save is known to change: it re-cases identifiers of the old runner.
RECASED_ALLOWED = ('MarketRiskRunner',)
STUB_PARITY = {'paths_run': 0, 'fields_compared': 0, 'fields_differing': 0,
               'note': 'The kernel is a stub with no financial rule, so there is no parity run yet.'}
# The settings the script reads before and after every run, in its order.
SETTINGS = ('calculation', 'enable events', 'screen updating', 'display status bar', 'status bar',
            'enable cancel key')
# A setting the Runner changes that no snapshot compares. Each is named and counted in the receipt.
NOT_CHECKED = {'cursor': "Excel's AppleScript dictionary has no cursor property that reads as text, so the "
                         'mouse pointer the Runner sets and restores is not read back.'}


class Excel:
    """Send the fixed operations of the script to the one disposable workbook."""

    def pid(self) -> str | None:
        """The sole Excel process, or none."""
        from mac_funding_proof_driver import MacExcel

        return MacExcel().pid()

    def call(self, action: str, workbook: Path, *arguments: str) -> str:
        """Send one Apple event for the exact file and return its text."""
        return check_output(['/usr/bin/osascript', str(SCRIPT), action, workbook.name, str(workbook), *arguments],
                            text=True).strip()


def digest(path: Path) -> str:
    """The SHA-256 of a file."""
    return sha256(path.read_bytes()).hexdigest()


def module_hashes() -> dict[str, str]:
    """The SHA-256 of every VBA source a fixture workbook is packaged from, and of the harness."""
    from package_macro import MODULE, SOURCE
    from vba_modules import ENGINE, HARNESS

    return {MODULE: digest(SOURCE), **{module.name: digest(module.path) for module in (*ENGINE, *HARNESS)}}


def source_hashes() -> dict[str, str]:
    """The SHA-256 of each file that decides what a case is, by its path in the repository."""
    return {path.resolve().relative_to(ROOT).as_posix(): digest(path) for path in SOURCES}


def commit() -> str:
    """The commit of this checkout."""
    return check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()


def arguments(step: Step) -> tuple[str, ...]:
    """One step of a case as the action and arguments of the script. A save has none."""
    kind = step[0]
    if kind == 'run':
        return ('run', str(step[1]), str(step[2]))
    if kind == 'call':
        return ('call', str(step[1]))
    if kind == 'set':
        return ('edit', str(step[1]), str(step[2]), repr(float(str(step[3]))))
    if kind == 'text':
        return ('text', str(step[1]), str(step[2]), str(step[3]))
    if kind == 'formula':
        return ('formula', str(step[1]), str(step[2]), str(step[3]))
    if kind == 'save':
        return ('save',)
    raise ValueError(f'Unknown step {step!r}.')


def snapshot_lines(snapshot: str) -> dict[str, str]:
    """A settings snapshot as its lines by name: a setting, or ``sheet`` and a sheet's name."""
    return {name: value for name, _, value in (line.partition('=') for line in snapshot.splitlines())}


def changed_lines(before: str, after: str) -> list[str]:
    """Each line of two settings snapshots that differs, with its value before and after."""
    first, second = snapshot_lines(before), snapshot_lines(after)
    return [f'{name}: {first.get(name, "absent")!r} before, {second.get(name, "absent")!r} after'
            for name in dict.fromkeys((*first, *second)) if first.get(name) != second.get(name)]


def run_case(case: Case, fixture: Path, out: Path, excel: Excel, *,
             working_copy: Callable[[str], Path] | None = None,
             discard: Callable[[Path], None] | None = None) -> tuple[CaseResult, dict[str, object]]:
    """Run one case in Excel on a fresh copy of the fixture; return its receipt line and what was observed."""
    from mac_funding_proof_driver import copy_new, discard_working_copy, excel_working_copy

    working = (working_copy or excel_working_copy)(f'{case.id}.xlsm')
    copy_new(fixture, working)
    folder = out / case.id
    folder.mkdir(parents=True)
    opened = excel.call('open', working, digest(working))
    pid = excel.pid()
    outcomes: list[str] = []
    labels: list[str] = []
    unrestored: list[str] = []
    try:
        settings = excel.call('settings', working)
        for number, step in enumerate(case.steps, start=1):
            if excel.pid() != pid:
                raise ValueError('The run changed Excel processes.')
            action, *rest = arguments(step)
            answer = excel.call(action, working, *rest)
            if step[0] in ('run', 'call'):
                outcomes.append(answer)
                unrestored.extend(f'Excel setting or sheet protection differs after step {number}: {change}'
                                  for change in changed_lines(settings, excel.call('settings', working)))
            elif step[0] == 'save':
                labels.append(str(step[1]))
                copy_new(working, folder / f'{step[1]}.xlsm')
    finally:
        try:
            excel.call('close', working)
        finally:
            (discard or discard_working_copy)(working)
    evidence = Evidence(outcomes, {label: read_cells(folder / f'{label}.xlsm') for label in labels},
                        {label: read_protection(folder / f'{label}.xlsm') for label in labels}, EXCEL)
    result = judge(case, evidence)
    if unrestored:
        failures = (*result.failures, *unrestored)
        result = CaseResult(result.id, result.invariant, 'failed', result.cells_compared, result.cells_differing, failures)
    return result, {'opened': opened, 'last_copy': str(folder / f'{labels[-1]}.xlsm') if labels else '',
                    'settings_restored': not unrestored, 'settings_differences': unrestored,
                    'settings_read': [name for name in snapshot_lines(settings) if not name.startswith('sheet ')],
                    'sheets_read': sum(name.startswith('sheet ') for name in snapshot_lines(settings))}


def list_of(value: object) -> list[object]:
    """An observed value that is a list."""
    if not isinstance(value, list):
        raise ValueError('Expected a list in what a case observed.')
    return value


def recased_modules(saved: Path) -> list[str]:
    """The packaged modules whose text differs from their source after Excel saved the workbook."""
    from package_macro import MODULE, SOURCE
    from pyopenvba import ExcelFile
    from vba_modules import ENGINE, sources

    expected = {MODULE: SOURCE.read_text(encoding='ascii'), **sources(ENGINE)}
    with ExcelFile(saved) as workbook:
        embedded = dict(workbook.vba_modules())
    return sorted(name for name, source in expected.items()
                  if embedded.get(name, '').splitlines() != source.splitlines())


def macos_build() -> str:
    """The macOS version and build of this host, as `platform` reports them without starting a program."""
    version = platform.mac_ver()[0]
    return f'{version} ({platform.version()})' if version else f'not macOS ({platform.system()})'


def receipt(fixtures: Mapping[str, Path], results: Sequence[CaseResult], *, excel_build: str, recased: Sequence[str],
            settings_restored: bool, settings_checked: Sequence[str], sheets_checked: int,
            settings_differences: Sequence[str]) -> dict[str, object]:
    """The receipt for one run of every case."""
    return {'commit': commit(), 'excel_build': excel_build, 'macos_build': macos_build(),
            'architecture': platform.machine(), 'modules': module_hashes(), 'sources': source_hashes(),
            'fixtures': {variant or 'standard': digest(path) for variant, path in fixtures.items()},
            'tests': [{**asdict(result), 'failures': list(result.failures)} for result in results],
            'settings_restored': settings_restored, 'settings_checked': list(settings_checked),
            'sheets_checked': sheets_checked, 'settings_not_checked': dict(NOT_CHECKED),
            'settings_differences': list(settings_differences), 'untested': dict(UNTESTED),
            'modules_differing_after_excel_save': list(recased), 'parity': dict(STUB_PARITY)}


def verify(found: dict[str, object], *, workbook: Path | None = None) -> list[str]:
    """What is wrong with a receipt for this commit; an empty list when nothing is."""
    problems: list[str] = []
    if found.get('commit') != commit():
        problems.append(f'The receipt is for commit {found.get("commit")}, not this one.')
    if found.get('modules') != module_hashes():
        problems.append('A module source differs from the one the receipt was written for.')
    if found.get('sources') != source_hashes():
        problems.append('The cases, the driver, its script or the fixture builder differ from the ones the receipt '
                        'was written for.')
    fixtures = found.get('fixtures')
    wanted = sorted(case.variant or 'standard' for case in CASES)
    if not isinstance(fixtures, dict) or sorted(fixtures) != sorted(set(wanted)) or not all(fixtures.values()):
        problems.append(f'The receipt does not name the {len(set(wanted))} fixture workbooks of this commit.')
    elif workbook is not None and fixtures.get('standard') != digest(workbook):
        problems.append('The workbook is not the fixture the receipt was written for.')
    tests = found.get('tests')
    listed = [(test.get('id'), test.get('invariant')) for test in tests] if isinstance(tests, list) else []
    if listed != [(case.id, case.invariant) for case in CASES]:
        problems.append(f'The receipt lists {len(listed)} cases, not the {len(CASES)} of this commit in order.')
    if isinstance(tests, list):
        problems.extend(f'Case {test.get("id")} did not pass.' for test in tests
                        if test.get('result') != 'passed' or test.get('cells_differing') != 0
                        or not test.get('cells_compared') or test.get('failures') != [])
    if found.get('settings_restored') is not True:
        problems.append("Excel's settings or a sheet's protection were not restored.")
    if found.get('settings_differences') != []:
        problems.append('The receipt lists settings that differed after a run.')
    if found.get('settings_checked') != list(SETTINGS):
        problems.append(f'The receipt does not name the {len(SETTINGS)} settings this commit compares.')
    if found.get('settings_not_checked') != NOT_CHECKED:
        problems.append(f'The receipt does not name the {len(NOT_CHECKED)} settings this commit leaves unchecked.')
    if found.get('untested') != UNTESTED:
        problems.append(f'The receipt does not name the {len(UNTESTED)} things this commit says no case shows.')
    if found.get('sheets_checked') != SHEET_TOTAL:
        problems.append(f"The receipt compared the protection of {found.get('sheets_checked')} sheets, not the "
                        f'{SHEET_TOTAL} of the fixture.')
    recased = found.get('modules_differing_after_excel_save')
    if not isinstance(recased, list):
        problems.append("The receipt does not list the modules Excel's save changed.")
    else:
        changed = sorted(str(name) for name in recased if name not in RECASED_ALLOWED)
        if changed:
            problems.append(f"Excel's save changed {len(changed)} modules other than the old runner: "
                            f'{", ".join(changed)}.')
    if found.get('parity') != STUB_PARITY:
        problems.append('The parity counts are not those of the stub kernel: no path run, no field compared, none '
                        'differing.')
    for name in ('excel_build', 'macos_build', 'architecture'):
        if not found.get(name):
            problems.append(f'The receipt names no {name}.')
    return problems


def table(found: dict[str, object]) -> str:
    """The receipt as the Markdown table for the pull request."""
    recased = found['modules_differing_after_excel_save']
    assert isinstance(recased, list)
    rows = [f'Commit `{found["commit"]}`, Excel {found["excel_build"]}, macOS {found["macos_build"]}, '
            f'{found["architecture"]}. Modules Excel changed on save: {len(recased)}'
            f'{" (" + ", ".join(str(name) for name in recased) + ")" if recased else ""}.', '',
            '| Case | Invariant | Result | Cells compared | Cells differing |', '| --- | --- | --- | ---: | ---: |']
    tests = found['tests']
    assert isinstance(tests, list)
    rows.extend(f'| {test["id"]} | {test["invariant"]} | {test["result"]} | {test["cells_compared"]} | '
                f'{test["cells_differing"]} |' for test in tests)
    rows.extend(f'- {test["id"]}: {failure}' for test in tests for failure in test.get('failures', ()))
    parity = found['parity']
    assert isinstance(parity, dict)
    checked, skipped, moved = found['settings_checked'], found['settings_not_checked'], found['settings_differences']
    assert isinstance(checked, list) and isinstance(skipped, dict) and isinstance(moved, list)
    rows.extend(['', f'Settings compared before and after every run: {len(checked)} ({", ".join(checked)}), and the '
                     f'protection of {found["sheets_checked"]} sheets. Differing: {len(moved)}. '
                     f'Not checked: {len(skipped)} ({", ".join(skipped)}).'])
    rows.extend(f'- Not checked, {name}: {reason}' for name, reason in skipped.items())
    rows.extend(f'- Differing: {line}' for line in moved)
    untested = found.get('untested', {})
    assert isinstance(untested, dict)
    rows.extend(['', f'No case shows: {len(untested)}.'])
    rows.extend(f'- {name}: {reason}' for name, reason in untested.items())
    rows.extend(['', f'Parity: {parity["paths_run"]} paths run, {parity["fields_compared"]} fields compared, '
                     f'{parity["fields_differing"]} differing. {parity["note"]}'])
    return '\n'.join(rows) + '\n'


def excel_build(opened: str) -> str:
    """The build of the Excel application that answered ``open``."""
    from mac_funding_proof_driver import MacExcel

    app = opened.partition('|')[2]
    return str(MacExcel().environment(Path(app), 'local Excel for Mac', 'not observed')['excel_build'])


def run_all(out: Path, excel: Excel, *, build: Callable[[str], str] = excel_build,
            run: Callable[..., tuple[CaseResult, dict[str, object]]] = run_case) -> dict[str, object]:
    """Build the fixtures, run every case and return the receipt."""
    if out.exists():
        raise FileExistsError('Use a new evidence directory.')
    fixtures = {variant: build_fixture(out / 'fixture' / (variant or 'standard'), variant=variant)
                for variant in dict.fromkeys(case.variant for case in CASES)}
    results: list[CaseResult] = []
    observed: list[dict[str, object]] = []
    for case in CASES:
        result, seen = run(case, fixtures[case.variant], out, excel)
        results.append(result)
        observed.append(seen)
        print(f'{case.id}: {result.result}, {result.cells_compared} cells compared, {result.cells_differing} differing')
        for failure in result.failures:
            print(f'  {failure}')
    first = next(seen for case, seen in zip(CASES, observed) if case.variant == STANDARD)
    return receipt(fixtures, results, excel_build=build(str(first['opened'])),
                   recased=recased_modules(Path(str(first['last_copy']))),
                   settings_restored=all(seen['settings_restored'] is True for seen in observed),
                   settings_checked=[str(name) for name in list_of(first['settings_read'])],
                   sheets_checked=min(int(str(seen['sheets_read'])) for seen in observed),
                   settings_differences=[f'{case.id}: {line}' for case, seen in zip(CASES, observed)
                                         for line in list_of(seen['settings_differences'])])


def main(argv: Sequence[str] | None = None) -> int:
    """Run every case in Excel for Mac, or verify a receipt. Exit 0 only when nothing is wrong with the receipt."""
    parser = ArgumentParser(description=__doc__.split('\n', maxsplit=1)[0])
    parser.add_argument('out', type=Path, nargs='?', help='a new folder for the saved copies and receipt.json')
    parser.add_argument('--verify', type=Path, help='check this receipt against the commit')
    parser.add_argument('--workbook', type=Path, help='with --verify: the fixture workbook the receipt names')
    options = parser.parse_args(argv)
    if options.verify is not None:
        found = json.loads(options.verify.read_text(encoding='utf-8'))
        problems = verify(found, workbook=options.workbook)
        print(table(found))
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    if options.out is None:
        parser.error('Name a new evidence folder, or use --verify.')
    if platform.system() != 'Darwin':
        parser.error('The state cases run in Excel for Mac.')
    try:
        found = run_all(options.out, Excel())
    except (SubprocessError, OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    (options.out / 'receipt.json').write_text(json.dumps(found, indent=2) + '\n', encoding='utf-8')
    print(table(found))
    problems = verify(found)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT / 'tests'))
    sys.exit(main())
