"""Run a pinned shared-state fixture through Excel for Mac and reopen its save."""

from argparse import ArgumentParser
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path
import platform
from subprocess import SubprocessError, check_output
from time import perf_counter

from desktop_benchmark import digest, write_json
from mac_funding_proof_driver import MacExcel, copy_new, discard_working_copy, excel_working_copy, same_process
from six_state_release_matrix import (
    CASES, OUTCOMES, PAIRS, STALE_EDIT_STEP, case_inputs, case_route, observations, stale_edit, verified_fixture,
    verify_batch, verify_stale_transition,
)


SCRIPT = Path(__file__).with_suffix('.applescript')


class SharedMacExcel(MacExcel):
    """Dispatch only the harness's operations to the one disposable workbook."""

    def call(self, action: str, workbook: Path, *arguments: str) -> str:
        """Send the prepared Apple event with an exact file and typed arguments."""
        return check_output(['/usr/bin/osascript', str(SCRIPT), action, workbook.name, str(workbook),
                             *arguments], text=True).strip()


def live_observation(output: str, profile: str, seed: int, *, state: str, slot: int) -> tuple[str, str]:
    """Read the live matrix controls and two visible report captions from Excel."""
    values = output.splitlines()
    if len(values) != 13:
        raise ValueError('Expected 11 live matrix values and two Summary captions.')
    for index in (0, 3, 4, 7, 8, 9, 10):
        try:
            value = Decimal(values[index])
        except InvalidOperation as error:
            raise ValueError('Excel returned a nonnumeric market control.') from error
        if not value.is_finite() or value != value.to_integral_value() or not 0 <= value < 2**32:
            raise ValueError('Excel returned an invalid numeric market control.')
        values[index] = str(int(value))
    expected = (str(slot), state, profile, str(PAIRS), str(seed), 'current', 'complete', str(OUTCOMES))
    if (tuple(values[:8]) != expected or any(not 1 <= int(rank) <= PAIRS for rank in values[8:11])
            or not values[11] or values[12] != 'Risk results are current.'):
        raise ValueError('The live Excel result does not match the requested market run.')
    return '\n'.join(values[:11]) + '\n', '\n'.join(values[11:])


def run_case(bundle: Path, name: str, excel: SharedMacExcel) -> dict[str, str | float]:
    """Run an edited batch, restore the input, rerun, and verify the stale state and the saved file."""
    if name not in CASES:
        raise ValueError('Choose a case from the twelve shared-state fixtures.')
    fixture, spec = verified_fixture(bundle.resolve(), name)
    directory = fixture.parent
    first, stale, saved = (directory / filename for filename in ('first.xlsm', 'stale.xlsm', 'reopened.xlsm'))
    receipt = directory / 'native.json'
    before_path, after_path = (directory / filename for filename in ('before.txt', 'reopened.txt'))
    if any(path.exists() or path.is_symlink() for path in (first, stale, saved, receipt, before_path, after_path)):
        raise ValueError('Use a fresh fixture directory for each Excel run.')

    state, filing = case_route(name)
    case, seed = spec['cases'][name], spec['seed']
    slot = case['slot']
    address, staged = stale_edit(fixture, slot)
    source_hash = digest(fixture)
    previous_pid = excel.pid()
    working = excel_working_copy(f'{name}-session.xlsm')
    copy_new(fixture, working)

    @contextmanager
    def opened_workbook(expected_hash: str, expected_pid: str | None) -> Iterator[tuple[str, str, Callable[..., str]]]:
        """Open and close the isolated copy and preserve any error from its run."""
        response = excel.call('open', working, expected_hash)
        pid = excel.pid()
        if pid is None:
            raise ValueError('Excel did not remain open for the native run.')

        def invoke(operation: str, *arguments: str) -> str:
            """Scope each call to the verified workbook and process."""
            same_process(excel, pid)
            output = excel.call(operation, working, *arguments)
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

        def snapshot(path: Path) -> None:
            """Save through Excel and keep a copy before changing anything else."""
            invoke('save')
            copy_new(working, path)

        invoke('edit', address, str(staged + STALE_EDIT_STEP))
        if invoke('run') != 'returned':
            raise ValueError('Excel did not return from the edited market run.')
        snapshot(first)
        if invoke('edit', address, str(staged)) != 'edited|stale':
            raise ValueError(f'Restoring Plan Inputs!{address} did not withhold the completed result as stale.')
        snapshot(stale)
        started = perf_counter()
        returned = invoke('run')
        seconds = perf_counter() - started
        if returned != 'returned' or not isfinite(seconds) or seconds <= 0:
            raise ValueError('Excel did not return from a timed, completed market run.')
        before, before_summary = live_observation(invoke('inspect'), filing, seed, state=state, slot=slot)
        if not before_summary.startswith(('Base plan covers spending and taxes', 'First shortfall at age ')):
            raise ValueError('Summary does not show a current base projection.')
        snapshot(saved)
    saved_hash = digest(saved)

    with opened_workbook(saved_hash, pid) as (reopen, _, invoke):
        if reopen != response:
            raise ValueError('Reopening the completed file changed the observed Excel session.')
        after, after_summary = live_observation(invoke('inspect'), filing, seed, state=state, slot=slot)
    if before_summary != after_summary:
        raise ValueError('Reopening the completed file changed the Summary captions.')
    if digest(fixture) != source_hash or digest(working) != saved_hash:
        raise ValueError('Opening or saving the workbook changed the verified artifact.')
    ranked = verify_batch(fixture, saved, state, filing, slot, seed,
                          fixture_inputs=case_inputs(seed, name, case))
    observations(before, after, name, slot, seed, ranked)
    verify_stale_transition(fixture, slot, first, stale, saved)

    for path, report in ((before_path, before), (after_path, after)):
        with path.open('x', encoding='utf-8') as stream:
            stream.write(report)
    native = {'input_sha256': source_hash, 'first_sha256': digest(first), 'stale_sha256': digest(stale),
              'saved_sha256': saved_hash,
              'platform': 'mac', 'excel_build': build, 'seconds': seconds, 'summary_observation': after_summary}
    write_json(receipt, native)
    discard_working_copy(working)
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
        native = run_case(args.bundle, args.case, SharedMacExcel())
    except (AssertionError, SubprocessError, OSError, ValueError) as error:
        details = '\n'.join((str(error), *getattr(error, '__notes__', ())))
        parser.exit(1, f'{details}\n')
    print(f"Saved and reopened {args.case} on Excel {native['excel_build']}.")


if __name__ == '__main__':
    main()
