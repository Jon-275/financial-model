"""Report whether this checkout can run the workbook checks.

Run ``python3 tools/preflight.py`` from the repository root. It compares the running
Python and the installed packages with the dependency locks, names the LibreOffice Calc
build, and prints the SHA-256 of the tracked template and workbook. It exits 1 when Python
or a locked package does not match. A missing Calc is reported, not failed: the tests that
need it are skipped.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import platform
import re
from shutil import which
from subprocess import run
import sys


ROOT = Path(__file__).resolve().parents[1]
LOCKS = (ROOT / 'tools' / 'requirements.txt', ROOT / 'tools' / 'requirements-test.txt')
TRACKED = ('workbook/build-template.xlsx', 'workbook/retirement-model.xlsm')
MINIMUM_PYTHON = (3, 11)
_PIN = re.compile(r'^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\]+)\s*(;[^\\]*)?', re.MULTILINE)
_CLAUSE = re.compile(r'''(\w+)\s*(==|!=)\s*['"]([^'"]*)['"]''')


def _name(raw: str) -> str:
    """Return a package name as the lock and the installer both spell it."""
    return re.sub(r'[-_.]+', '-', raw).lower()


def locked_versions(text: str) -> dict[str, str]:
    """Return each package a lock pins, with its one version."""
    return {_name(match[1]): match[2] for match in _PIN.finditer(text)}


def environment() -> dict[str, str]:
    """Return the facts about this interpreter and platform that a lock's conditions may name."""
    return {'platform_python_implementation': platform.python_implementation(),
            'implementation_name': sys.implementation.name, 'sys_platform': sys.platform,
            'os_name': os.name, 'platform_system': platform.system()}


def _holds(condition: str, facts: Mapping[str, str]) -> bool:
    """Say whether a lock condition is true here; one this tool cannot read counts as true."""
    for clause in condition.split(' and '):
        match = _CLAUSE.fullmatch(clause.strip())
        if not match or match[1] not in facts:
            return True
        if (facts[match[1]] == match[3]) is not (match[2] == '=='):
            return False
    return True


def not_required(text: str, facts: Mapping[str, str] | None = None) -> set[str]:
    """Return the packages a lock leaves out here because their condition is false."""
    facts = environment() if facts is None else facts
    return {_name(match[1]) for match in _PIN.finditer(text)
            if match[3] and not _holds(match[3].lstrip(';'), facts)}


def unhashed(text: str) -> list[str]:
    """Return the packages a lock pins without any hash."""
    missing = []
    pins = list(_PIN.finditer(text))
    for pin, following in zip(pins, [*pins[1:], None]):
        block = text[pin.end():following.start() if following else len(text)]
        if '--hash=sha256:' not in block:
            missing.append(_name(pin[1]))
    return missing


def source_pins(path: Path) -> dict[str, str]:
    """Return the versions a lock's source file names, following its ``-r`` includes."""
    pins: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line.startswith('-r '):
            pins.update(source_pins(path.parent / line[3:].strip()))
    pins.update(locked_versions(path.read_text()))
    return pins


def python_finding(running: Sequence[int]) -> str | None:
    """Return why the running Python cannot run the checks, if it cannot."""
    if tuple(running[:2]) >= MINIMUM_PYTHON:
        return None
    found = '.'.join(str(part) for part in running[:3])
    return f'Python {found} is running; the checks need 3.11 or later'


def package_findings(locked: Mapping[str, str], installed: Callable[[str], str | None], *,
                     optional: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Return each locked package that is missing or installed at another version."""
    findings = []
    for name, wanted in sorted(locked.items()):
        found = installed(name)
        if found is None:
            if name not in optional:
                findings.append(f'{name} is not installed; the lock names {wanted}')
        elif found != wanted:
            findings.append(f'{name} {found} is installed; the lock names {wanted}')
    return findings


def calc_version(banner: str) -> str | None:
    """Return the LibreOffice build named by ``soffice --version``."""
    match = re.search(r'LibreOffice (\d+(?:\.\d+)+)', banner)
    return match[1] if match else None


@dataclass(frozen=True)
class Report:
    """What preflight found: the Python, package findings, the Calc build and file hashes."""

    python: Sequence[int]
    packages: Sequence[str]
    calc: str | None
    hashes: Mapping[str, str]

    @property
    def findings(self) -> list[str]:
        """Return everything that blocks the checks."""
        first = python_finding(self.python)
        return [*([first] if first else []), *self.packages]

    @property
    def exit_code(self) -> int:
        """Return 1 when a finding blocks the checks, otherwise 0."""
        return 1 if self.findings else 0

    @property
    def text(self) -> str:
        """Return the report as printed."""
        lines = ['Python ' + '.'.join(str(part) for part in self.python[:3])]
        lines.append(f'LibreOffice Calc {self.calc}' if self.calc
                     else 'LibreOffice Calc was not found. Calc checks will be skipped.')
        lines.extend(f'{digest}  {path}' for path, digest in self.hashes.items())
        if self.findings:
            lines.append(f'{len(self.findings)} finding(s):')
            lines.extend(f'  {finding}' for finding in self.findings)
        else:
            lines.append('Python and every locked package match.')
        return '\n'.join(lines)


def _installed(name: str) -> str | None:
    """Return the installed version of a package, or None when it is absent."""
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _calc() -> str | None:
    """Return the Calc build on this machine, or None when there is none."""
    binary = os.environ.get('SOFFICE_BIN') or which('soffice')
    if not binary:
        return None
    try:
        result = run([binary, '--version'], capture_output=True, text=True, timeout=60, check=False)
    except OSError:
        return None
    return calc_version(result.stdout)


def inspect(root: Path = ROOT) -> Report:
    """Inspect this checkout and interpreter against the test lock."""
    lock = LOCKS[-1].read_text()
    packages = package_findings(locked_versions(lock), _installed, optional=not_required(lock))
    hashes = {path: sha256((root / path).read_bytes()).hexdigest()
              for path in TRACKED if (root / path).is_file()}
    return Report(sys.version_info[:3], packages, _calc(), hashes)


def main() -> int:
    """Print the report and return its exit code."""
    report = inspect()
    print(report.text)
    return report.exit_code


if __name__ == '__main__':
    raise SystemExit(main())
