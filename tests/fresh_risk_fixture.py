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


FRESH_COMMIT = 'f' * 40


def git_with_fresh_workbook(*args: str) -> bytes:
    """Stand in for Git so desktop fixtures can pin the fresh build as a tracked workbook."""
    if args[0] == 'rev-parse':
        return f'{FRESH_COMMIT}\n'.encode()
    if args == ('show', f'{FRESH_COMMIT}:workbook/retirement-model.xlsm'):
        return fresh_risk_workbook().read_bytes()
    raise AssertionError(f'Unexpected Git call in the fresh workbook fixture: {args}')
