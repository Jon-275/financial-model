"""Run a pinned shared-state fixture through Excel for Mac and reopen its save."""

from argparse import ArgumentParser
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from math import isfinite
from pathlib import Path
import platform
from subprocess import SubprocessError
from time import perf_counter

from desktop_benchmark import digest, write_json
from mac_funding_proof_driver import copy_new, discard_working_copy, excel_working_copy, same_process
from missouri_editable_mac import MissouriMacExcel, live_observation
from six_state_release_matrix import (
    CASES, SHARED_FIXTURE_MODE, case_inputs, case_route, observations, verified_fixture, verify_batch,
)


def run_case(bundle: Path, name: str, excel: MissouriMacExcel) -> dict[str, str | float]:
    """Record one fresh market batch and verify the observations against the saved file."""
    if name not in CASES:
        raise ValueError('Choose a case from the twelve shared-state fixtures.')
    fixture, spec = verified_fixture(bundle.resolve(), name)
    if spec.get('fixture_mode') != SHARED_FIXTURE_MODE:
        raise ValueError('Stage the matched shared-state workbook before running Excel.')
    directory = fixture.parent
    saved = directory / 'reopened.xlsm'
    receipt = directory / 'native.json'
    before_path, after_path = (directory / filename for filename in ('before.txt', 'reopened.txt'))
    if any(path.exists() or path.is_symlink() for path in (saved, receipt, before_path, after_path)):
        raise ValueError('Use a fresh fixture directory for each Excel run.')

    state, filing = case_route(name)
    case, seed = spec['cases'][name], spec['seed']
    slot = case['slot']
    source_hash = digest(fixture)
    previous_pid = excel.pid()
    working = excel_working_copy(f'{name}-session.xlsm')
    copy_new(fixture, working)

    @contextmanager
    def opened_workbook(expected_hash: str, expected_pid: str | None) -> Iterator[tuple[str, str, Callable[[str], str]]]:
        """Open and close the isolated copy and preserve any error from its run."""
        response = excel.call('open', working, expected_hash)
        pid = excel.pid()
        if pid is None:
            raise ValueError('Excel did not remain open for the native run.')

        def invoke(operation: str) -> str:
            """Scope each call to the verified workbook and process."""
            same_process(excel, pid)
            output = excel.call(operation, working)
            same_process(excel, pid)
            return output

        try:
            if expected_pid not in (None, pid):
                raise ValueError('Use the original isolated Excel process.')
            yield response, pid, invoke
        except BaseException as error:
            try:
                invoke('close')
            except (SubprocessError, OSError, ValueError) as cleanup:
                error.add_note(f'Excel could not close the disposable workbook: {cleanup}')
            raise
        else:
            invoke('close')

    with opened_workbook(source_hash, previous_pid) as (response, pid, invoke):
        policy, separator, app = response.partition('|')
        if policy != 'policy-unchanged' or not separator or not app:
            raise ValueError('Excel did not confirm the existing macro policy.')
        build = excel.environment(Path(app), 'local Excel for Mac', 'not observed')['excel_build']
        if not isinstance(build, str) or not build:
            raise ValueError('Record the exact Excel build for the native matrix.')
        started = perf_counter()
        returned = invoke('run')
        seconds = perf_counter() - started
        if returned != 'returned' or not isfinite(seconds) or seconds <= 0:
            raise ValueError('Excel did not return from a timed, completed market run.')
        before, before_summary = live_observation(invoke('inspect'), filing, seed, state=state, slot=slot)
        if not before_summary.startswith(('Base plan covers spending and taxes', 'First shortfall at age ')):
            raise ValueError('Summary does not show a current base projection.')
        invoke('save')
        copy_new(working, saved)
    saved_hash = digest(saved)

    with opened_workbook(saved_hash, pid) as (reopen, _, invoke):
        if reopen != response:
            raise ValueError('Reopening the completed file changed the observed Excel session.')
        after, after_summary = live_observation(invoke('inspect'), filing, seed, state=state, slot=slot)
    if before_summary != after_summary:
        raise ValueError('Reopening the completed file changed the Summary captions.')
    if digest(fixture) != source_hash or digest(working) != saved_hash:
        raise ValueError('Opening or saving the workbook changed the verified artifact.')
    discard_working_copy(working)
    ranked = verify_batch(fixture, saved, state, filing, slot, seed,
                          fixture_inputs=case_inputs(seed, name, case))
    observations(before, after, name, slot, seed, ranked)

    for path, report in ((before_path, before), (after_path, after)):
        with path.open('x', encoding='utf-8') as stream:
            stream.write(report)
    native = {'input_sha256': source_hash, 'saved_sha256': saved_hash,
              'platform': 'mac', 'excel_build': build, 'seconds': seconds, 'summary_observation': after_summary}
    write_json(receipt, native)
    return native


def main() -> None:
    """Capture one requested case from a staged matrix bundle."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('case', choices=CASES)
    args = parser.parse_args()
    if platform.system() != 'Darwin':
        parser.error('The native matrix uses Excel for Mac.')
    try:
        native = run_case(args.bundle, args.case, MissouriMacExcel())
    except (AssertionError, SubprocessError, OSError, ValueError) as error:
        details = '\n'.join((str(error), *getattr(error, '__notes__', ())))
        parser.exit(1, f'{details}\n')
    print(f"Saved and reopened {args.case} on Excel {native['excel_build']}.")


if __name__ == '__main__':
    main()
