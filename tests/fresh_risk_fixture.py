"""Build the current workbook once for tests that read a calculated workbook."""

import atexit
from functools import cache
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = 'RISK_FRESH_WORKBOOK'
ORDERED_ENVIRONMENT = 'RISK_FRESH_ORDERED_WORKBOOK'
RUN_ENVIRONMENT = 'RISK_FRESH_RUN'


@cache
def fresh_risk_workbook(*, ordered: bool = False) -> Path:
    """Use the workbook CI built for this commit, or build one with LibreOffice.

    The plain build is the default. The ordered build adds the Plan Inputs editor with the
    state and household choices that the Missouri ordered settlement tests read.
    """
    if workbook := os.environ.get(ORDERED_ENVIRONMENT if ordered else ENVIRONMENT):
        return Path(workbook)
    directory = TemporaryDirectory(prefix='fresh-risk-fixture-')
    atexit.register(directory.cleanup)
    workbook_path = Path(directory.name) / 'retirement-model.xlsm'
    mode = ('--ordered-inputs-candidate',) if ordered else ()
    subprocess.run(
        ('bash', 'tools/build_model.sh', *mode, 'workbook/build-template.xlsx', str(workbook_path)),
        cwd=ROOT, env={'PYTHON_BIN': sys.executable, **os.environ},
        check=True, stdout=subprocess.DEVNULL,
    )
    return workbook_path


@cache
def fresh_risk_run() -> Path:
    """Use CI's run of the fresh release build, or run market risk on it with the independent runner.

    The release ships with empty market results (R1), so tests that read a completed run use this copy.
    """
    if workbook := os.environ.get(RUN_ENVIRONMENT):
        return Path(workbook)
    from release_example_run import run_release_example

    directory = TemporaryDirectory(prefix='fresh-risk-run-')
    atexit.register(directory.cleanup)
    run = Path(directory.name) / 'release-run.xlsx'
    run_release_example(fresh_risk_workbook(), run, os.environ.get('SOFFICE_BIN', 'soffice'))
    return run


FRESH_COMMIT = 'f' * 40


def git_with_fresh_workbook(*args: str) -> bytes:
    """Stand in for Git so desktop fixtures can pin the fresh build as a tracked workbook."""
    if args[0] == 'rev-parse':
        return f'{FRESH_COMMIT}\n'.encode()
    if args == ('show', f'{FRESH_COMMIT}:workbook/retirement-model.xlsm'):
        return fresh_risk_workbook().read_bytes()
    raise AssertionError(f'Unexpected Git call in the fresh workbook fixture: {args}')
