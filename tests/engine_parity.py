"""Run the VBA parity harness in headless LibreOffice and compare its numbers with Python.

Route A of the design record: the harness modules are installed as the Standard Basic
library of a throwaway user profile and started with a ``macro:///`` URL in a new
session. No document is opened and no macro-security setting is changed.

States of one run (``Outcome.status``), and the invariants each has a test for in
``tests/test_engine_parity.py``:

- ``done``     the macro wrote ``done.txt`` holding ``done`` during this run;
- ``failed``   the macro wrote ``failed`` (``error.txt`` says why), the process ended
               without a done-file, or the macro never started: no started-file by the
               start limit, which is how a compile error shows (LibreOffice then waits
               on a dialog nobody can see; the process is killed);
- ``timeout``  no done-file by the limit: the process group, and any process still
               holding the profile, were killed;
- ``missing``  there is no ``soffice`` to start.

1. A done-file or started-file left by an earlier run never counts: both are deleted
   before the start.
2. After ``timeout`` no process of the run is left.
3. With ``ENGINE_PARITY_REQUIRE_CALC=1`` a ``timeout`` or ``missing`` run fails the test;
   without it the test is skipped and the skip names the reason (``settle``).
4. Numbers are compared on their bits: ``-0.0`` against ``0.0`` is a difference, and so
   is one unit in the last place. No tolerance exists.
5. A value on one side only is counted as missing or extra, never dropped.
6. A comparison of no values is never exact and never passes.
7. Every field gates the run, the host-math fields ``Stub!log`` and ``Stub!exp`` included:
   Python and VBA run on the same host in the same job (parity rule 1). A field leaves
   the gate only by a recorded decision that names it and its cause (parity rule 5), as
   an entry in ``NOT_GATED_FIELDS``, which is empty. The report names and counts the
   gated and the not-gated fields, and the exit code of the command follows the gate.
8. When the run is interrupted, the process group it started is killed.
9. When the started process ends, by itself or by a crash, while a process it started is
   still there, its process group and every process holding the profile are killed.

    python tests/engine_parity.py [--count N] [--report FILE]

runs the codec round trip and the stub kernel, prints the timings and writes the report.

The ``facts`` mode compares the facts the VBA engine computes with Python's, household by
household (``compare_facts``, ``run_facts``). Its invariants, each with a test in
``tests/test_engine_parity.py``:

10. Every household the fixture lists must have its file of actual values, and no other
    folder may have one. A household without its file counts every value as missing.
11. The run passes only when every value of every household is equal bit for bit and the
    count of values compared is the total the caller pins. A fixture that lost a
    household, a year or a field therefore fails even when all that is left is equal.
12. Every difference, and every missing, extra or repeated value, is named by household,
    path, year and field.
13. Until the facts modules are in the module list, ``run_facts`` starts no process and
    answers ``failed`` with the reason ``NOT_WRITTEN``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from html import escape
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from engine_fixture import (
    REFUSALS, CellValue, Key, Manifest, bits, compare_refusals, export_values, read_ledger, read_manifest, read_values,
    write_blocks, write_ledger, write_manifest,
)
from parity_fields import FACT_FIELDS, STUB_FIELDS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from cell_numbers import is_subnormal  # noqa: E402  (tools/ is on the path from here)

SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
REQUIRE_CALC = 'ENGINE_PARITY_REQUIRE_CALC'
FOLDER_VARIABLE = 'ENGINE_PARITY_DIR'
ENTRY = 'Standard.ParityHarness.Parity_Run'
LOADER_ENTRY = 'Standard.ParityLoader.ParityLoader_Run'
FACTS_ENTRY = 'Standard.ParityFacts.ParityFacts_Run'
# The modules the facts mode needs beside the ones listed today: three of the kernel and one of the harness.
FACTS_MODULES: tuple[str, ...] = ('EnginePlan', 'EngineFacts', 'EnginePolicy', 'ParityFacts')
NOT_WRITTEN = 'the facts modules are not written'
FACTS_LIMIT = 300.0
# Fields a difference in which does not fail the run. Empty: adding a name is a decision that
# the design record must hold, with the field and the cause (parity rule 5).
NOT_GATED_FIELDS: tuple[str, ...] = ()
FIRST_DIFFERENCES = 20
# The one household whose compared facts may hold subnormal numbers: K-3's constructed edge household, which feeds
# the smallest double (5e-324) into the facts on purpose to prove both engines keep it (transport rule T3). Its
# subnormal values are counted and named in every report; in any other household one fails the comparison. Lead
# ruling of 2026-12-18 (option (a), extending the 2026-12-17 23:30 ruling that no shipped or compared value may be
# subnormal): this household is the one named exception.
SUBNORMAL_HOUSEHOLDS: tuple[str, ...] = ('constructed-signed-zero',)
# Its subnormal expected facts by field, as the ruling records them: 84 of the fixture's 656,842 compared facts.
# A test recounts them from the exported fixture (test_engine_facts_export).
SUBNORMAL_FACTS: tuple[tuple[str, int], ...] = (
    ('Year!exempt', 72), ('Year!cash_income', 8), ('Year!one_off', 2), ('Opening!basis', 2))
EXIT_GRACE = 10.0     # seconds the process may take to end after its done-file
PROFILE_LIMIT = 120.0
RUN_LIMIT = 120.0
START_LIMIT = 60.0    # seconds the macro may take to write its started-file
SUM_LIMIT = math.ldexp(1.0, 40)
EXP_LIMIT = 700.0
_XML = '<?xml version="1.0" encoding="UTF-8"?>\n'
_DTD = '<!DOCTYPE {0} PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "{1}.dtd">\n'


@dataclass(frozen=True)
class Outcome:
    """How one headless run ended: ``done``, ``failed``, ``timeout`` or ``missing``."""

    status: str
    seconds: float
    detail: str = ''


@dataclass(frozen=True)
class Difference:
    """One value that differs: where it is, and both sides as ``float.hex()``."""

    trial: int
    policy: int
    year: int
    field: str
    expected: str
    actual: str


@dataclass
class ParityReport:
    """Counts of one comparison.

    ``exact`` is true only when at least one value was compared and nothing differs or is
    absent. ``passes`` is the gate: the same, except that a difference in a field named in
    ``not_gated_fields`` does not fail it. ``fields`` is the ordered list compared against.
    """

    fields: tuple[str, ...] = ()
    not_gated_fields: tuple[str, ...] = ()
    compared: int = 0
    differing: int = 0
    by_field: dict[str, int] = field(default_factory=dict)
    compared_by_field: dict[str, int] = field(default_factory=dict)
    first: list[Difference] = field(default_factory=list)
    missing: int = 0
    extra: int = 0
    repeated: int = 0
    first_missing: list[str] = field(default_factory=list)
    first_extra: list[str] = field(default_factory=list)
    subnormal: int = 0
    subnormal_allowed: bool = False
    first_subnormal: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """True when at least one value was compared, every expected value is present exactly once and no value
        is subnormal (unless ``subnormal_allowed``: the transport's stub, whose values are the format edges,
        and the constructed edge household of ``SUBNORMAL_HOUSEHOLDS``)."""
        return self.compared > 0 and not (self.missing or self.extra or self.repeated
                                          or (self.subnormal and not self.subnormal_allowed))

    @property
    def exact(self) -> bool:
        """True when the comparison is complete and every value is equal bit for bit."""
        return self.complete and not self.differing

    @property
    def gated_fields(self) -> tuple[str, ...]:
        """The fields a difference in which fails the run: all but the not-gated ones."""
        return tuple(name for name in self.fields if name not in self.not_gated_fields)

    @property
    def passes(self) -> bool:
        """The gate: the comparison is complete and no gated field differs."""
        return self.complete and not self.differing_in(self.gated_fields)

    def differing_in(self, fields: Sequence[str]) -> int:
        """How many values differ in the named fields."""
        return sum(self.by_field.get(name, 0) for name in fields)

    def compared_in(self, fields: Sequence[str]) -> int:
        """How many values were compared in the named fields."""
        return sum(self.compared_by_field.get(name, 0) for name in fields)

    def gate_line(self) -> str:
        """One line that names and counts what gates the run and what does not."""
        gated, free = self.gated_fields, self.not_gated_fields
        return (f'gated: {self.differing_in(gated)} of {self.compared_in(gated)} values differ in {len(gated)} '
                f'fields ({", ".join(gated) or "none"}); not gated: {self.differing_in(free)} of '
                f'{self.compared_in(free)} values differ in {len(free)} fields ({", ".join(free) or "none"})')

    def summary(self) -> str:
        """One line with every count."""
        return (f'{self.compared} values compared, {self.differing} differing, {self.missing} missing, '
                f'{self.extra} extra, {self.repeated} repeated')

    def write(self, path: Path) -> None:
        """Write the report as JSON, with the gate and the counts and names on each side of it."""
        gated, free = self.gated_fields, self.not_gated_fields
        gate = {'passes': self.passes, 'gated_fields': list(gated), 'gated_compared': self.compared_in(gated),
                'gated_differing': self.differing_in(gated), 'not_gated_compared': self.compared_in(free),
                'not_gated_differing': self.differing_in(free)}
        path.write_text(json.dumps({'exact': self.exact, **gate, **asdict(self)}, indent=2) + '\n', encoding='ascii')


def soffice_version(soffice: str | None = SOFFICE) -> str:
    """The version line LibreOffice prints, or ``missing``."""
    if soffice is None:
        return 'missing'
    done = subprocess.run([soffice, '--version'], capture_output=True, text=True, timeout=60, check=False)
    return done.stdout.strip() or f'unknown (exit {done.returncode})'


def _command(soffice: str, profile: Path, *arguments: str) -> list[str]:
    """The headless command line for one throwaway profile."""
    return [soffice, f'-env:UserInstallation={profile.resolve().as_uri()}', '--headless', '--norestore', '--nologo',
            *arguments]


def holders(profile: Path) -> list[int]:
    """The processes whose command line names this profile."""
    marker = profile.resolve().as_uri()
    listed = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True, check=False).stdout
    found = []
    for row in listed.splitlines():
        pid, _, command = row.strip().partition(' ')
        if marker in command and pid.isdigit() and int(pid) != os.getpid():
            found.append(int(pid))
    return found


def _stop(process: subprocess.Popen[bytes], profile: Path) -> int:
    """Kill the run's process group and every process still holding the profile; return how many held it."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()
    held = holders(profile)
    for pid in held:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5
    while holders(profile) and time.monotonic() < deadline:
        time.sleep(0.05)
    return len(held)


def _launch(command: Sequence[str], env: Mapping[str, str], profile: Path, done: Path | None,
            limit: float, started_file: Path | None = None, start_limit: float = START_LIMIT) -> Outcome:
    """Start one process in a new session and wait for its done-file, its end or a limit."""
    started = time.monotonic()
    try:
        process = subprocess.Popen(command, env={**os.environ, **env}, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        return Outcome('missing', 0.0, f'soffice could not be started: {error}')
    seen = None
    try:
        while True:
            ended = process.poll() is not None
            if seen is None and done is not None and done.exists():
                seen = time.monotonic()
            if ended:
                break
            now = time.monotonic()
            if seen is not None and now - seen > EXIT_GRACE:
                break
            if seen is None and started_file is not None and now - started > start_limit and not started_file.exists():
                return Outcome('failed', now - started, f'The macro did not start within {start_limit:g} s: a '
                               'compile error in a module, or a missing entry point. The process group was killed.')
            if seen is None and now - started > limit:
                held = _stop(process, profile)
                return Outcome('timeout', now - started, f'No done-file after {limit:g} s. The process group was '
                               f'killed, and {held} other processes holding the profile.')
            time.sleep(0.02)
    finally:
        # Nothing of the run may stay behind: not after an interrupt or another error, and not
        # when the process ended first and left a worker in its group or one holding the profile.
        _stop(process, profile)
    seconds = (seen or time.monotonic()) - started
    if done is None:
        status = 'done' if process.returncode == 0 else 'failed'
        return Outcome(status, seconds, '' if status == 'done' else f'soffice ended with exit {process.returncode}.')
    if not done.exists():
        return Outcome('failed', seconds, f'soffice ended (exit {process.returncode}) without a done-file.')
    if done.read_text(encoding='ascii', errors='replace').strip() == 'done':
        return Outcome('done', seconds)
    error = done.with_name('error.txt')
    reason = error.read_text(encoding='ascii', errors='replace').strip() if error.exists() else 'no error.txt'
    return Outcome('failed', seconds, reason)


def create_profile(profile: Path, *, soffice: str | None = SOFFICE, limit: float = PROFILE_LIMIT) -> Outcome:
    """Let LibreOffice create a fresh profile, so that its first start cannot overwrite the library."""
    if soffice is None:
        return Outcome('missing', 0.0, 'soffice was not found (set SOFFICE_BIN).')
    shutil.rmtree(profile, ignore_errors=True)
    return _launch(_command(soffice, profile, '--terminate_after_init'), {}, profile, None, limit)


def install_profile(profile: Path, sources: Mapping[str, str]) -> None:
    """Write the modules as the profile's Standard library, replacing it. Adds ``Option VBASupport 1``.

    The option is added here and is never in the source (port rule 18). An ``Attribute``
    header line, which only the VBA importer reads, is left out.
    """
    if not (profile / 'user').is_dir():
        raise ValueError(f'{profile} is not a created profile: call create_profile first.')
    library = profile / 'user' / 'basic' / 'Standard'
    shutil.rmtree(library, ignore_errors=True)
    library.mkdir(parents=True)
    for name, source in sources.items():
        text = '\n'.join(row for row in source.splitlines() if not row.startswith('Attribute VB_')) + '\n'
        (library / f'{name}.xba').write_text(
            _XML + _DTD.format('script:module', 'module')
            + f'<script:module xmlns:script="http://openoffice.org/2000/script" script:name="{name}" '
            'script:language="StarBasic" script:moduleType="normal">'
            + escape('Option VBASupport 1\n' + text, quote=False) + '</script:module>\n', encoding='ascii')
    elements = ''.join(f'<library:element library:name="{name}"/>' for name in sources)
    (library / 'script.xlb').write_text(
        _XML + _DTD.format('library:library', 'library')
        + '<library:library xmlns:library="http://openoffice.org/2000/library" library:name="Standard" '
        f'library:readonly="false" library:passwordprotected="false">{elements}</library:library>\n',
        encoding='ascii')


def run_macro(profile: Path, entry: str, env: Mapping[str, str], *, done: Path, limit: float,
              started: Path | None = None, start_limit: float = START_LIMIT,
              soffice: str | None = SOFFICE) -> Outcome:
    """Run ``macro:///<entry>`` in a new session and report how it ended.

    ``done`` is the done-file the macro writes last; it, ``error.txt`` beside it and
    ``started`` are deleted first, so only this run's files count. At ``limit`` seconds
    without a done-file the process group is killed and the outcome is ``timeout``.
    ``started`` is the file the macro writes first: when it is given and has not
    appeared by ``start_limit``, the macro never ran and the outcome is ``failed``.
    """
    if soffice is None:
        return Outcome('missing', 0.0, 'soffice was not found (set SOFFICE_BIN).')
    for stale in (done, done.with_name('error.txt'), started):
        if stale is not None:
            stale.unlink(missing_ok=True)
    return _launch(_command(soffice, profile, f'macro:///{entry}'), env, profile, done, limit, started, start_limit)


def calc_required() -> bool:
    """True when the environment says a run that could not finish is a failure."""
    return os.environ.get(REQUIRE_CALC) == '1'


def settle(outcome: Outcome, *, required: bool) -> tuple[str, str]:
    """What a test does with an outcome: ``('run' | 'fail' | 'skip', reason)``.

    A missing ``soffice`` or a timeout fails when Calc is required and is a named skip
    otherwise. A failed run always fails. Only ``done`` goes on to the comparison.
    """
    if outcome.status == 'done':
        return 'run', ''
    reason = f'{outcome.status}: {outcome.detail}'
    if outcome.status in ('missing', 'timeout'):
        if required:
            return 'fail', f'{REQUIRE_CALC}=1 and the parity run did not finish ({reason})'
        return 'skip', f'parity run skipped ({reason}); {REQUIRE_CALC}=1 makes this a failure'
    return 'fail', reason


def _name(key: Key, fields: Sequence[str]) -> str:
    """A ledger key as text for the report."""
    return f'trial {key[0]} policy {key[1]} year {key[2]} {fields[key[3] - 1]}'


def compare_values(expected: Mapping[Key, float], actual: Mapping[Key, float], fields: Sequence[str], *,
                   repeated: int = 0, not_gated: Sequence[str] = NOT_GATED_FIELDS,
                   subnormal_allowed: bool = False) -> ParityReport:
    """Compare two ledgers bit for bit, in the order of the expected ledger.

    ``not_gated`` names the fields whose differences are reported and do not fail the gate.
    A name that is not in ``fields`` is refused. A subnormal value on either side is counted
    and named, and fails the comparison: Excel holds it as 0 in a cell, so no compared value
    may be subnormal (lead ruling of 2026-12-17 23:30). Only the transport's stub and the
    households of ``SUBNORMAL_HOUSEHOLDS`` (lead ruling of 2026-12-18) pass ``subnormal_allowed``.
    """
    unknown = sorted(set(not_gated) - set(fields))
    if unknown:
        raise ValueError(f'{len(unknown)} not-gated fields are not in the field list: {", ".join(unknown)}.')
    report = ParityReport(fields=tuple(fields), not_gated_fields=tuple(not_gated), repeated=repeated,
                          subnormal_allowed=subnormal_allowed)
    for side, ledger in (('expected', expected), ('actual', actual)):
        for key, value in ledger.items():
            if is_subnormal(value):
                report.subnormal += 1
                if len(report.first_subnormal) < FIRST_DIFFERENCES:
                    report.first_subnormal.append(f'{_name(key, fields)} {side} {value.hex()}')
    for key, want in expected.items():
        name = fields[key[3] - 1]
        if key not in actual:
            report.missing += 1
            if len(report.first_missing) < FIRST_DIFFERENCES:
                report.first_missing.append(_name(key, fields))
            continue
        got = actual[key]
        report.compared += 1
        report.compared_by_field[name] = report.compared_by_field.get(name, 0) + 1
        if bits(want) != bits(got):
            report.differing += 1
            report.by_field[name] = report.by_field.get(name, 0) + 1
            if len(report.first) < FIRST_DIFFERENCES:
                report.first.append(Difference(key[0], key[1], key[2], name, want.hex(), got.hex()))
    for key in actual:
        if key not in expected:
            report.extra += 1
            if len(report.first_extra) < FIRST_DIFFERENCES:
                report.first_extra.append(_name(key, fields))
    return report


def compare(expected: Path, actual: Path, fields: Sequence[str], *,
            not_gated: Sequence[str] = NOT_GATED_FIELDS, subnormal_allowed: bool = False) -> ParityReport:
    """Compare two ledger files bit for bit. A key written twice in either file is counted."""
    want, repeated_expected = read_ledger(expected, fields)
    got, repeated_actual = read_ledger(actual, fields)
    return compare_values(want, got, fields, repeated=len(repeated_expected) + len(repeated_actual),
                          not_gated=not_gated, subnormal_allowed=subnormal_allowed)


def changed_values(sent: Sequence[float], back: Sequence[float]) -> int:
    """How many numbers came back with other bits. A missing or extra number counts as changed."""
    return sum(bits(one) != bits(other) for one, other in zip(sent, back)) + abs(len(sent) - len(back))


def changed_lines(sent: Sequence[str], back: Sequence[str]) -> int:
    """How many text lines came back changed. A missing or extra line counts as changed."""
    return sum(one != other for one, other in zip(sent, back)) + abs(len(sent) - len(back))


def sample_values(count: int = 2001, seed: int = 2026) -> list[float]:
    """Fictional test doubles: the edges of the format, then seeded random bits, subnormals and amounts."""
    tiny, largest = math.ldexp(1.0, -1074), math.ldexp(float((1 << 53) - 1), 971)
    edges = [0.0, -0.0, tiny, -tiny, math.ldexp(1.0, -1022) - tiny, math.ldexp(1.0, -1022), largest, -largest,
             1.0, -1.0, 0.1, 0.2, 0.3, 1 / 3, math.pi, math.e, 123456.78, -0.01,
             *(float((1 << 53) + step) for step in (-3, -2, -1, 0, 2, 4)),
             *(float((1 << 26) + step) for step in (-1, 0, 1)), math.nextafter(1.0, 2.0), math.nextafter(1.0, 0.0)]
    draw = random.Random(seed)
    values = edges[:count]
    while len(values) < count:
        kind = len(values) % 4
        if kind == 0:
            value = float.fromhex(f'{draw.choice("+-")}0x1.{draw.getrandbits(52):013x}p{draw.randint(-1022, 1023)}')
        elif kind == 3:
            value = float.fromhex(f'{draw.choice("+-")}0x0.{draw.getrandbits(52):013x}p-1022')
        elif kind == 1:
            value = round(draw.uniform(-2_000_000, 2_000_000), 2)
        else:
            value = draw.uniform(-700, 700) * draw.random()
        values.append(value)
    return values


def transform_expected(values: Sequence[float]) -> dict[Key, float]:
    """The stub kernel in Python: the same operations in the same order as ``ParityHarness.RunTransform``."""
    rows: dict[Key, float] = {}
    total = 0.0
    for year, value in enumerate(values, start=1):
        size = abs(value)
        rows[(0, 0, year, 1)] = value
        rows[(0, 0, year, 2)] = math.sqrt(size)
        if size > 0:
            rows[(0, 0, year, 3)] = math.log(size)
        if size <= EXP_LIMIT:
            rows[(0, 0, year, 4)] = math.exp(value)
        if size < SUM_LIMIT:
            total = total + value
    rows[(0, 0, 0, 5)] = total
    return rows


@dataclass
class FactsReport:
    """The comparison of every household's facts.

    ``households`` holds one report a listed household, in fixture order. ``absent`` names
    the listed households that have no file of actual values, ``unlisted`` the folders that
    have one and are not listed, and ``named`` the first values that are missing, extra or
    repeated, each with its household. ``expected_total`` is the count the caller pins.
    ``refusal_cases`` counts the refusal cases the fixture holds, and ``refusals`` names
    each answer of the host that is not Python's.
    """

    expected_total: int
    households: dict[str, ParityReport] = field(default_factory=dict)
    absent: list[str] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)
    named: list[str] = field(default_factory=list)
    refusal_cases: int = 0
    refusals: list[str] = field(default_factory=list)

    def count(self, what: str) -> int:
        """One count over all households: ``compared``, ``differing``, ``missing``, ``extra``, ``repeated`` or
        ``subnormal``."""
        return sum(getattr(report, what) for report in self.households.values())

    @property
    def passes(self) -> bool:
        """The gate: every listed household exact, no other folder, the pinned count compared, every refusal alike."""
        return self.values_pass and not self.refusals

    @property
    def values_pass(self) -> bool:
        """The gate without the refusal cases: every listed household exact and the pinned count compared."""
        return (bool(self.households) and not self.absent and not self.unlisted
                and all(report.exact for report in self.households.values())
                and self.count('compared') == self.expected_total)

    def refusal_summary(self) -> str:
        """One line with the count of refusal cases and of answers that differ."""
        return f'{self.refusal_cases} refusal cases, {len(self.refusals)} answered differently'

    def summary(self) -> str:
        """One line with every count, the subnormal values included: those allowed in the constructed edge
        household (``SUBNORMAL_HOUSEHOLDS``) and those refused elsewhere."""
        allowed = sum(report.subnormal for report in self.households.values() if report.subnormal_allowed)
        subnormal = self.count('subnormal')
        return (f'{len(self.households)} households, {self.count("compared")} of {self.expected_total} values '
                f'compared, {self.count("differing")} differing, {self.count("missing")} missing, '
                f'{self.count("extra")} extra, {self.count("repeated")} repeated, {len(self.absent)} households '
                f'without a file, {len(self.unlisted)} folders not listed, {subnormal} subnormal values '
                f'({allowed} allowed in the constructed edge household, {subnormal - allowed} refused)')

    def differences(self) -> list[str]:
        """The first differences of each household, each named by household, path, year and field."""
        return [f'{name} path {one.trial} year {one.year} {one.field}: expected {one.expected}, got {one.actual}'
                for name, report in self.households.items() for one in report.first]

    def lines(self) -> list[str]:
        """Everything a reader needs to find a failure: the summary, then each named value."""
        refusals = [self.refusal_summary()] if self.refusal_cases or self.refusals else []
        subnormal = [f'{name}: {report.subnormal} subnormal values '
                     f'({"allowed, the constructed edge household" if report.subnormal_allowed else "refused"}): '
                     f'{"; ".join(report.first_subnormal)}' for name, report in self.households.items()
                     if report.subnormal]
        return [self.summary(), *self.differences(), *self.named, *subnormal, *refusals,
                *(f'refusal case: {line}' for line in self.refusals),
                *(f'{name}: no actual_facts.txt' for name in self.absent),
                *(f'{name}: has actual_facts.txt and is not a listed household' for name in self.unlisted)]


def compare_facts(folder: Path, *, total: int) -> FactsReport:
    """Compare every household's ``actual_facts.txt`` with its ``expected_facts.txt``, bit for bit.

    ``total`` is the count of values that must be compared for the run to pass. The
    households are the ones ``households.txt`` lists; the manifest must name the mode
    ``facts`` and the digest of the facts field list.
    """
    manifest = read_manifest(folder, FACT_FIELDS)
    if manifest.mode != 'facts':
        raise ValueError(f'The fixture is for mode {manifest.mode}, not facts.')
    listed = (folder / 'households.txt').read_text(encoding='ascii').splitlines()
    report = FactsReport(total)
    for name in listed:
        expected, repeated_expected = read_ledger(folder / name / 'expected_facts.txt', FACT_FIELDS)
        actual_file = folder / name / 'actual_facts.txt'
        if not actual_file.exists():
            report.absent.append(name)
            actual, repeated_actual = {}, []
        else:
            actual, repeated_actual = read_ledger(actual_file, FACT_FIELDS)
        repeated = [*repeated_expected, *repeated_actual]
        one = compare_values(expected, actual, FACT_FIELDS, repeated=len(repeated), not_gated=(),
                             subnormal_allowed=name in SUBNORMAL_HOUSEHOLDS)
        report.households[name] = one
        for label, keys in (('missing', one.first_missing), ('extra', one.first_extra),
                            ('repeated', [_name(key, FACT_FIELDS) for key in repeated[:FIRST_DIFFERENCES]])):
            report.named += [f'{name} {label}: {key.replace("trial", "path", 1).replace(" policy 0", "", 1)}'
                             for key in keys]
    report.unlisted = sorted(path.parent.name for path in folder.glob('*/actual_facts.txt')
                             if path.parent.name not in listed)
    report.refusal_cases, report.refusals = compare_refusals(folder, manifest.counts.get('refusals', 0))
    return report


def missing_facts_modules() -> list[str]:
    """The modules of the facts mode that the module list does not hold yet."""
    from vba_modules import ENGINE, HARNESS

    listed = {module.name for module in (*ENGINE, *HARNESS) if not module.pending}
    return [name for name in FACTS_MODULES if name not in listed]


def run_facts(profile: Path, folder: Path, *, total: int,
              limit: float = FACTS_LIMIT) -> tuple[Outcome, FactsReport | None]:
    """Run the VBA facts on an exported facts fixture and compare every value with Python.

    The profile must hold ``loader_sources()``: every kernel and harness module. The macro
    reads ``households.txt`` and writes ``actual_facts.txt`` into each household folder,
    and answers the refusal cases the manifest counts into ``refusals/actual.txt``.
    While a facts module is not in the module list no process is started and the outcome
    is ``failed`` with ``NOT_WRITTEN`` and the missing names.
    """
    missing = missing_facts_modules()
    if missing:
        return Outcome('failed', 0.0, f'{NOT_WRITTEN}: {", ".join(missing)}'), None
    read_manifest(folder, FACT_FIELDS)
    for stale in (*folder.glob('*/actual_facts.txt'), folder / REFUSALS / 'actual.txt'):
        stale.unlink(missing_ok=True)
    outcome = run_macro(profile, FACTS_ENTRY, {FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=limit,
                        started=folder / 'started.txt')
    if outcome.status != 'done':
        return outcome, None
    return outcome, compare_facts(folder, total=total)


def harness_sources() -> dict[str, str]:
    """The reviewed harness modules that need no engine module, read as strict ASCII.

    This set compiles by itself: the codec and transform modes run on it alone.
    """
    from vba_modules import HARNESS, sources

    return sources([module for module in HARNESS if not module.needs_engine])


def kernel_sources() -> dict[str, str]:
    """The engine's kernel modules: the ones that also run in LibreOffice beside the harness."""
    from vba_modules import ENGINE, sources

    return sources([module for module in ENGINE if module.kind == 'kernel'])


def loader_sources() -> dict[str, str]:
    """The set the loader mode is installed as: the kernel modules, then every harness module."""
    from vba_modules import HARNESS, sources

    return {**kernel_sources(), **sources(HARNESS)}


def run_loader(profile: Path, folder: Path, blocks: Mapping[str, Sequence[Sequence[CellValue]]], *,
               limit: float = RUN_LIMIT) -> tuple[Outcome, int]:
    """Send input blocks through the typed store of ``EngineInputs``; return how many lines came back changed.

    The profile must hold ``loader_sources()``: the kernel modules beside the harness and
    its loader. A missing or extra line counts as changed.
    """
    from parity_fields import FIELDS, fields_digest

    cells = sum(len(row) for rows in blocks.values() for row in rows)
    write_manifest(folder, Manifest('loader', fields_digest(FIELDS), {'blocks': len(blocks), 'cells': cells}))
    write_blocks(folder / 'inputs.txt', blocks)
    (folder / 'inputs_echo.txt').unlink(missing_ok=True)
    outcome = run_macro(profile, LOADER_ENTRY, {FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=limit,
                        started=folder / 'started.txt')
    if outcome.status != 'done':
        return outcome, 0
    sent = (folder / 'inputs.txt').read_text(encoding='ascii').splitlines()
    back = (folder / 'inputs_echo.txt').read_text(encoding='ascii').splitlines()
    return outcome, changed_lines(sent, back)


def run_codec(profile: Path, folder: Path, values: Sequence[float], *, limit: float = RUN_LIMIT) -> tuple[Outcome, int]:
    """Send numbers through the VBA reader and writer; return the outcome and how many came back changed."""
    export_values(folder, values, mode='codec', fields=STUB_FIELDS)
    (folder / 'echo.txt').unlink(missing_ok=True)
    outcome = run_macro(profile, ENTRY, {FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=limit,
                        started=folder / 'started.txt')
    if outcome.status != 'done':
        return outcome, 0
    return outcome, changed_values(values, read_values(folder / 'echo.txt'))


def run_transform(profile: Path, folder: Path, values: Sequence[float], *, entry: str = ENTRY,
                  limit: float = RUN_LIMIT, start_limit: float = START_LIMIT) -> tuple[Outcome, ParityReport | None]:
    """Run the stub kernel on the numbers and compare every value it writes with Python."""
    export_values(folder, values, mode='transform', fields=STUB_FIELDS)
    read_manifest(folder, STUB_FIELDS)
    write_ledger(folder / 'expected.txt', transform_expected(values))
    (folder / 'actual.txt').unlink(missing_ok=True)
    outcome = run_macro(profile, entry, {FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=limit,
                        started=folder / 'started.txt', start_limit=start_limit)
    if outcome.status != 'done':
        return outcome, None
    # The stub's values are the sample's format edges, subnormal numbers included: the one comparison that allows them.
    return outcome, compare(folder / 'expected.txt', folder / 'actual.txt', STUB_FIELDS, subnormal_allowed=True)


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the codec round trip and the stub kernel, print the timings and write the report.

    The exit code is 0 only when the codec returned every number unchanged and the stub
    kernel's report passes its gate; 2 for the full run, which is not built.
    """
    parser = argparse.ArgumentParser(description=__doc__.split('\n', maxsplit=1)[0])
    parser.add_argument('--count', type=int, default=2001, help='how many doubles to send (default 2001)')
    parser.add_argument('--report', type=Path, default=None, help='where to write parity-report.json')
    parser.add_argument('--full', action='store_true', help='the nightly full run: not built until the kernel is')
    options = parser.parse_args(arguments)
    if options.full:
        print('The full parity run needs the VBA kernel and the path fixtures, which are not built yet.')
        return 2
    print('LibreOffice:', soffice_version())
    with TemporaryDirectory(prefix='engine-parity-') as scratch:
        profile, folder = Path(scratch) / 'profile', Path(scratch) / 'fixture'
        created = create_profile(profile)
        verdict, reason = settle(created, required=calc_required())
        if verdict != 'run':
            print(reason)
            return 1 if verdict == 'fail' else 0
        install_profile(profile, harness_sources())
        values = sample_values(options.count)
        empty, _ = run_codec(profile, folder, [])
        codec, changed = run_codec(profile, folder, values)
        outcome, report = run_transform(profile, folder, values)
        for step in (empty, codec, outcome):
            verdict, reason = settle(step, required=calc_required())
            if verdict != 'run':
                print(reason)
                return 1 if verdict == 'fail' else 0
        assert report is not None
        if options.report is not None:
            report.write(options.report)
    per_thousand = 1000 * (codec.seconds - empty.seconds) / max(len(values), 1)
    print(f'profile creation {created.seconds:.2f} s; runner start-up (empty run) {empty.seconds:.2f} s')
    print(f'codec: {len(values)} doubles read and written back in {codec.seconds:.2f} s, {changed} changed; '
          f'{per_thousand:.3f} s per 1,000 doubles')
    print(f'stub kernel: {outcome.seconds:.2f} s; {report.summary()}')
    print(f'  {report.gate_line()}')
    for name, count in sorted(report.by_field.items()):
        print(f'  {name}: {count} of {report.compared_by_field[name]} differ')
    for difference in report.first:
        print(f'  year {difference.year} {difference.field}: expected {difference.expected}, got {difference.actual}')
    passed = report.passes and changed == 0
    print('The run passes its gate.' if passed else 'The run fails its gate.')
    return 0 if passed else 1


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
    sys.exit(main())
