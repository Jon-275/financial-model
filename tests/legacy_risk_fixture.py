"""Select the supported workbook for tests of the standalone risk engine."""

import atexit
from functools import cache
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from release_workbook import approved_workbook_receipt


ROOT = Path(__file__).resolve().parents[1]
V150_SOURCE_REVISION = '0e36a087414103c9aa194ced069eb4d04f2da115'


@cache
def _restore_release() -> Path:
    """Reuse the exact v1.5.0 artifact and checksum used by CI."""
    directory = TemporaryDirectory(prefix='legacy-risk-fixture-')
    atexit.register(directory.cleanup)
    environment = Path(directory.name) / 'fixture.env'
    subprocess.run(
        ('bash', '.github/scripts/restore-ordered-workbook.sh'),
        cwd=ROOT, env={**os.environ, 'RUNNER_TEMP': directory.name, 'GITHUB_ENV': str(environment)},
        check=True, stdout=subprocess.DEVNULL,
    )
    return Path(environment.read_text().strip().removeprefix('LEGACY_V150_WORKBOOK='))


def legacy_risk_fixture(*, use_override: bool = True) -> Path:
    """Use the restored fixture in CI and honor an explicit workbook in local tests."""
    if fixture := os.environ.get('LEGACY_V150_WORKBOOK'):
        return Path(fixture)
    if not use_override or not (fixture := os.environ.get('RISK_TEST_WORKBOOK')):
        return _restore_release()
    path = Path(fixture)
    try:
        receipt = approved_workbook_receipt(path)
    except ValueError:
        return path
    return _restore_release() if receipt.retirement_source_sha256 is not None else path
