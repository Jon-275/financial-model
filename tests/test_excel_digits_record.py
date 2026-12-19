"""Hold the record of the Excel for Mac 17-digit measurement equal to its evidence (D8).

The record (``docs/development/excel-digits.md``) is either ``not measured``, with no
figure in it, or measured: then its evidence is the summary of a verified Excel receipt
for the sources of this checkout, and every figure of the record is the evidence's.

1. ``test_the_evidence_is_a_verified_excel_receipt_summary``: skipped by name while the
   record is not measured. A later edit to a file the host ran makes the record stale and
   fails this test until the run is repeated; a later edit to the scoring fails it until
   the receipt is verified and summarised again. Both are intended.
   ``test_the_measured_figures_are_the_ones_pinned_here`` holds the figures of the run.
2. ``test_every_figure_in_the_record_equals_the_evidence``.
3. ``test_every_moved_value_is_named_or_counted``.
4. ``test_the_record_states_the_consequence_of_each_measured_channel``.
5. ``test_the_kept_receipt_verifies_here_or_the_record_says_it_is_stale``: runs ``--verify``
   on the kept receipt (``record.RECEIPT``) when this machine has it, and fails, not skips,
   when the record says the receipt verifies and it does not (or the other way round).
   Skipped by name when the receipt is absent. Its SHA-256 and the evidence's are pinned.
6. ``test_the_record_says_how_the_m6_gate_changed_and_what_the_ruling_amends``.

Tests 2 to 4 also run on the evidence of three stand-in runs: one exact, one whose saves
keep 15 digits and one whose saves hold negative zero and the subnormal numbers as zero,
so each branch of the record is checked without Excel.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from hashlib import sha256
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import excel_digits as digits
import excel_digits_mac as mac
import excel_digits_record as record
from engine_state_mac import digest
from test_excel_digits import SMALL, StandIn

ROW = re.compile(r'^\| (M\d+(?:-\w+)?) \| `(\w+)` \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|$',
                 re.MULTILINE)
FIELDS = ('n', 'exact', 'moved', 'refused', 'cent_flips', 'dollar_flips', 'max_ulp')
# The SHA-256 of the committed evidence with `verified_at` left out (it names the commit that verified it).
EVIDENCE_SHA256 = '6bdf554b71cddda24cab03a6940e0e1f3eafb65342cb2a49d2941370b06e610d'
PINNED = ('tests/ExcelDigits.bas', 'tests/excel_digits.py', 'tests/excel_digits_mac.applescript',
          'tests/excel_digits_mac.py')


def counts_in(text: str) -> dict[tuple[str, str], tuple[int, ...]]:
    """Every row of the record's table of counts: by channel and class, its seven figures."""
    return {(row[0], row[1]): tuple(int(cell) for cell in row[2:]) for row in ROW.findall(text)}


def counts_of(evidence: dict[str, Any]) -> dict[tuple[str, str], tuple[int, ...]]:
    """The same figures from the evidence."""
    return {(name, label): tuple(count[field] for field in FIELDS) for name in record.COUNTED
            for label, count in evidence['channels'][name]['classes'].items()}


def evidence_digest(evidence: dict[str, Any]) -> str:
    """The SHA-256 of the evidence as canonical JSON, without ``verified_at``."""
    kept = {key: value for key, value in evidence.items() if key != 'verified_at'}
    return sha256(json.dumps(kept, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def kept_receipt() -> Path | None:
    """The kept receipt in this checkout or, from a worktree, in the main checkout; None when neither has it."""
    places = [ROOT]
    found = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=ROOT,
                           capture_output=True, text=True, check=False)
    if found.returncode == 0 and found.stdout.strip():
        places.append(Path(found.stdout.strip()).parent)
    return next((place / record.RECEIPT for place in places if (place / record.RECEIPT).is_file()), None)


def chosen(text: str) -> dict[str, str]:
    """The finding each consequence line of a record chooses, by its row."""
    return dict(re.findall(r'^- \*\*(\w+)\*\* \((R-[\w-]+)\): ', text, re.MULTILINE))


class Record(TestCase):
    """The committed record and evidence, and the record of two stand-in runs."""

    committed: dict[str, Any]
    exact: dict[str, Any]
    fifteen: dict[str, Any]
    flushed: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.committed = json.loads(record.EVIDENCE.read_text(encoding='utf-8'))
        with TemporaryDirectory(prefix='excel-digits-record-') as scratch:
            cls.exact = digits.summary(digits.run_route(Path(scratch) / 'exact', StandIn(), classes=SMALL))
            cls.fifteen = digits.summary(digits.run_route(
                Path(scratch) / 'fifteen', StandIn(saved=lambda value: f'{value:.15g}'), classes=SMALL))
            cls.flushed = digits.summary(digits.run_route(
                Path(scratch) / 'flushed',
                StandIn(saved=lambda value: '0' if digits.is_tiny(value) else repr(value)), classes=SMALL))

    def measured(self) -> bool:
        """True when the committed evidence is a measurement."""
        return self.committed.get('state') == 'measured'

    def test_the_evidence_is_a_verified_excel_receipt_summary(self) -> None:
        if not self.measured():
            self.assertEqual(self.committed, record.NOT_MEASURED)
            self.skipTest('the record says "not measured": the driver has not been run in Excel for Mac')
        self.assertEqual(digits.verify_summary(self.committed), [])
        self.assertEqual((self.committed['host'], self.committed['outcome'], self.committed['values'],
                          self.committed['sample']), (digits.EXCEL, 'done', digits.TOTAL, digits.SAMPLE_DIGEST))
        now = {path: digest(ROOT / path) for path in PINNED}
        self.assertEqual(sorted(self.committed['sources']), sorted(PINNED))
        self.assertEqual({path: sha for path, sha in self.committed['sources'].items() if path not in digits.RESCORED},
                         {path: sha for path, sha in now.items() if path not in digits.RESCORED},
                         'A file the host ran changed after the run: the record is stale until the run is repeated.')
        self.assertEqual(self.committed['scoring'], {path: now[path] for path in digits.RESCORED},
                         'The scoring changed after the receipt was verified: verify and summarise the receipt again.')
        self.assertEqual(sorted(self.committed['shown']), ['tools/vba/harness/ParityCodec.bas', 'tools/xlsx_values.py'])
        self.assertTrue(self.committed['host_build'] and self.committed['locale'] and self.committed['commit'])

    def test_every_figure_in_the_record_equals_the_evidence(self) -> None:
        text = record.RECORD.read_text(encoding='utf-8')
        self.assertEqual(text, record.render(self.committed))
        if self.measured():
            self.assertEqual(counts_in(text), counts_of(self.committed))
            for name in ('host_build', 'macos_build', 'locale', 'commit'):
                self.assertIn(str(self.committed[name]), text)
        else:
            self.assertIn('Not measured.', text)
            self.assertEqual((counts_in(text), chosen(text), '## What it means' in text), ({}, {}, False))
        self.assertEqual(sorted(PINNED),
                         sorted(path.relative_to(ROOT).as_posix()
                                for path in (*digits.CORE_SOURCES, *mac.ExcelHost.sources)))
        for evidence in (self.exact, self.fifteen, self.flushed):
            text = record.render(evidence)
            self.assertIn(f'verified at commit `{evidence["verified_at"]}`', text)
            self.assertEqual(counts_in(text), counts_of(evidence))
            self.assertEqual(len(counts_in(text)), 20)
            for name in ('M4-written', 'M4-scratch'):
                for shown, count in evidence['channels'][name]['digits'].items():
                    self.assertIn(f'| {name} | {shown} | {count} |', text)
            for phase in evidence['phases']:
                self.assertIn(f'| {phase["name"]} | {phase["seconds"]} | {phase["budget"]} |', text)
            zero = ' | '.join(evidence['channels'][name]['edges']['2 -0.0'] for name in record.CELLS)
            self.assertIn(f'| `-0.0` | {zero} |', text)
        self.assertNotEqual(counts_of(self.exact), counts_of(self.fifteen))

    def test_every_moved_value_is_named_or_counted(self) -> None:
        self.assertIn('- None: no value moved and none was refused.', record.render(self.exact))
        text = record.render(self.fifteen)
        for name in ('M4-written', 'M4-scratch', 'M5-written', 'M5-scratch'):
            # 1,300 of the 2,001 need more than 15 digits; the largest double and its negative read back as
            # infinity from 15 digits, so they are refused, not moved.
            channel = self.fifteen['channels'][name]
            self.assertEqual((channel['moved_total'], channel['refused_total']), (1_298, 2))
            self.assertIn(f'- {name}: 1,298 moved, listed in the evidence (the first {digits.SHOWN}; ', text)
            self.assertEqual(len([row for row in text.splitlines() if row.startswith(f'- {name} refused: `')]), 2)
        few = json.loads(json.dumps(self.exact))
        few['channels']['M2']['moved'] = ['2 edge 8000000000000000 0000000000000000']
        few['channels']['M2']['moved_total'] = 1
        self.assertIn('- M2 moved: `2 edge 8000000000000000 0000000000000000`', record.render(few))

    def test_the_record_states_the_consequence_of_each_measured_channel(self) -> None:
        self.assertEqual(chosen(record.render(self.exact)), {
            'M2': 'R-cells-exact', 'M3': 'R-cells-exact', 'M5': 'R-cells-exact', 'M4': 'R-save-exact',
            'M4b': 'R-second-save-same', 'M10': 'R-parse-exact', 'M11': 'R-parse-exact',
            'A10': 'R-a10-exact-if-excel-saves-first'})
        text = record.render(self.fifteen)
        self.assertEqual(chosen(text), {
            'M2': 'R-cells-exact', 'M3': 'R-cells-exact', 'M5': 'R-cells-move', 'M4': 'R-save-moves',
            'M4b': 'R-second-save-same', 'M10': 'R-parse-exact', 'M11': 'R-parse-exact', 'A10': 'R-a10-not-exact'})
        self.assertIn('M4-written `edge`: 12 of 29 moved (5 cent flips, 5 dollar flips), 2 refused', text)
        text = record.render(self.flushed)
        self.assertEqual(chosen(text), {
            'M2': 'R-cells-exact', 'M3': 'R-cells-exact', 'M5': 'R-cells-exact-above-subnormal',
            'M4': 'R-save-exact-above-subnormal', 'M4b': 'R-second-save-same', 'M10': 'R-parse-exact',
            'M11': 'R-parse-exact', 'A10': 'R-a10-exact-above-subnormal-if-excel-saves-first'})
        self.assertIn('M4-written: 1 negative zero and 496 subnormal numbers of 2,001 values; M4-scratch: 1 negative '
                      'zero and 496 subnormal numbers of 2,001 values. No cent and no dollar flipped', text)
        self.assertIn('- M4-scratch: 497 moved, listed in the evidence (the first 200; the receipt lists every one). '
                      'By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the '
                      'negative zero and the subnormal numbers of the sample (497 values). The same values, moved to '
                      'the same bits, as M4-written.', text)
        # The decision: 1,300 of the 2,001 need 16 or 17 digits, 370 of them subnormal.
        self.assertIn('counted 0 cent flips and 0 dollar flips, so shipped money cells keep full precision and are '
                      'not rounded.', text)
        self.assertIn('1,300 of the 2,001 sampled values need 16 or 17 digits. Excel kept 930 of them bit for bit',
                      text)
        text = record.render(self.fifteen)
        self.assertIn('counted 896 cent flips and 888 dollar flips, so shipped money cells are rounded to cents', text)
        self.assertIn('not every one of them stayed exact, so the K-6 rule', text)
        for evidence in (self.exact, self.fifteen, self.flushed, *([self.committed] if self.measured() else [])):
            found = chosen(record.render(evidence))
            self.assertEqual(sorted(found), sorted(record.BRANCHES))
            for row, branch in found.items():
                self.assertIn(branch, record.BRANCHES[row])

    def test_the_record_states_the_line_end_gate_and_names_its_limit(self) -> None:
        text = record.render(self.exact)
        self.assertIn('Gated: `ReadLines` returned the eight lines of 3 of the 3 files whose lines end with LF or '
                      'CRLF (`ends-lf.txt`, `ends-crlf.txt`, `ends-nofinal.txt`). The files that end a line with CR '
                      'alone were read as their eight lines too.', text)
        self.assertIn('Here `Line Input` did not end a piece at LF and ended one at a CR alone.', text)
        limited = json.loads(json.dumps(self.exact))
        for name, lines in (('cr', ['\r'.join(digits.LINES)]), ('mixed', ['line-1'])):
            limited['channels']['M6']['files'][name].update(lines_exact=False, lines=lines)
        limited['channels']['M6']['files']['cr']['pieces'] = [[56, '\r'.join(digits.LINES) + '\r']]
        limited['channels']['M6']['files']['lf']['pieces'] = [[6, line] for line in digits.LINES]
        text = record.render(limited)
        self.assertIn('| `ends-cr.txt` | no | 1 | 8 |', text)
        self.assertIn('CRLF (`ends-lf.txt`, `ends-crlf.txt`, `ends-nofinal.txt`). M6 limit, named and not gated: '
                      '`ReadLines` did not return the eight lines of ends-cr.txt and ends-mixed.txt (2 of 2 files '
                      'that end a line with CR alone). No writer of the harness ends a line with CR alone.', text)
        self.assertIn('Here `Line Input` ended a piece at LF and did not end one at a CR alone.', text)
        self.assertEqual(digits.verify_summary(limited, classes=SMALL,
                                               budgets=digits.timed(StandIn.phase_names, StandIn.budgets)), [])

    def test_the_measured_figures_are_the_ones_pinned_here(self) -> None:
        if not self.measured():
            self.skipTest('the record says "not measured": the driver has not been run in Excel for Mac')
        channels = self.committed['channels']
        self.assertEqual((self.committed['host_build'], self.committed['commit'][:8], self.committed['tiny_values']),
                         ('16.118.26121439', '51981fa4', 497))
        for name in ('M1', 'M7', 'M10', 'M11'):
            self.assertEqual((record.total(channels[name], 'exact'), channels[name]['moved_total'],
                              channels[name]['refused_total']), (136_001, 0, 0), name)
        for name in record.CELLS:
            channel = channels[name]
            self.assertEqual({label: count['moved'] for label, count in channel['classes'].items() if count['moved']},
                             {'edge': 4, 'sample': 493}, name)
            self.assertEqual((record.total(channel, 'exact'), channel['moved_total'], channel['refused_total'],
                              record.total(channel, 'cent_flips'), record.total(channel, 'dollar_flips'),
                              channel['moved_kinds'], channel['moved_is_every_tiny'], channel['moved_like']),
                             (135_504, 497, 0, 0, 0,
                              {'negative zero to zero': 1, 'subnormal to zero': 496, 'other': 0}, True, 'M2'), name)
        self.assertEqual(channels['M4b'], {'rewritten': True, 'written_changed': 0, 'scratch_changed': 0})
        self.assertEqual((channels['M4-written']['digits'], channels['M4-written']['shortest']),
                         (channels['M4-scratch']['digits'], channels['M4-scratch']['shortest']))
        self.assertEqual((channels['M4-written']['digits']['16'], channels['M4-written']['digits']['17'],
                          channels['M4-written']['shortest'], channels['M11']['differs_from_val']),
                         (9_398, 94_883, 81_982, 0))
        lines = channels['M6']
        self.assertEqual(({name: (entry['lines_exact'], len(entry['pieces'])) for name, entry in
                           lines['files'].items()}, lines['print_end'], lines['print_line_read']),
                         ({'lf': (True, 8), 'cr': (False, 1), 'crlf': (True, 8), 'mixed': (False, 6),
                           'nofinal': (True, 8)}, 'LF', True))
        self.assertEqual(chosen(record.RECORD.read_text(encoding='utf-8')), {
            'M2': 'R-cells-exact-above-subnormal', 'M3': 'R-cells-exact-above-subnormal',
            'M5': 'R-cells-exact-above-subnormal', 'M4': 'R-save-exact-above-subnormal', 'M4b': 'R-second-save-same',
            'M10': 'R-parse-exact', 'M11': 'R-parse-exact', 'A10': 'R-a10-exact-above-subnormal-if-excel-saves-first'})
        text = record.RECORD.read_text(encoding='utf-8')
        self.assertIn('79,719 of the 136,001 sampled values need 16 or 17 digits. Excel kept 79,349 of them bit for '
                      'bit', text)
        self.assertIn('counted 0 cent flips and 0 dollar flips, so shipped money cells keep full precision', text)
        self.assertIn('No value of 6 of the 8 classes moved or was refused on any of these channels: `dollars`, '
                      '`cents`, `engine17`, `grown`, `unit`, `tie` (134,000 values).', text)

    def test_the_kept_receipt_verifies_here_or_the_record_says_it_is_stale(self) -> None:
        if not self.measured():
            self.skipTest('the record says "not measured": there is no receipt to verify')
        text = record.RECORD.read_text(encoding='utf-8')
        self.assertIn(f'The receipt is kept at `{record.RECEIPT}`', text)
        self.assertIn(record.RECEIPT_SHA256, text)
        self.assertEqual(evidence_digest(self.committed), EVIDENCE_SHA256,
                         'The evidence changed without a new run: summarise the receipt again and pin its digest.')
        receipt = kept_receipt()
        if receipt is None:
            self.skipTest(f'the kept receipt {record.RECEIPT} is not on this machine, so --verify cannot run here')
        self.assertEqual(sha256(receipt.read_bytes()).hexdigest(), record.RECEIPT_SHA256)
        problems = mac.checked(json.loads(receipt.read_text(encoding='utf-8')), receipt.parent, calc=False)
        if record.STALE is None:
            self.assertEqual(problems, [], 'The record says the receipt verifies here and it does not: name the '
                                           'change in record.STALE and run Excel again.')
            self.assertIn('It verifies at this commit.', text)
        else:
            self.assertEqual(problems, [record.STALE['problem']], 'The record names another reason than --verify.')
            self.assertIn(f'It does not verify after {record.STALE["since"]}', text)

    def test_the_record_says_how_the_m6_gate_changed_and_what_the_ruling_amends(self) -> None:
        if not self.measured():
            self.skipTest('the record says "not measured": the driver has not been run in Excel for Mac')
        text = record.RECORD.read_text(encoding='utf-8')
        self.assertIn('The run failed the designed M6 gate (all five files) at its own commit, `51981fa4`', text)
        self.assertIn('narrowed afterwards, at `db54ab19`', text)
        self.assertIn('The lead ruling of 2026-12-17 23:30 accepted the narrowing as a named limit, because no product '
                      'module reads a text file and Python never writes a line ended by CR alone.', text)
        self.assertIn('Design amendment.', text)
        self.assertIn('drops R-cells-move and R-save15', text)
        self.assertIn('`tests/test_cell_numbers.py`', text)
        self.assertTrue((ROOT / 'tests' / 'test_cell_numbers.py').is_file())
        self.assertIn('Not yet enforced in the VBA engine\'s writer', text)
        # A sample shows what it shows: no claim about values it did not hold (design, F3).
        self.assertNotIn('any other value bit for bit', text)
        self.assertEqual(text.count('any other sampled value bit for bit'), 3)
        self.assertIn('Question 1: Excel wrote at most 17 significant digits, not always the shortest exact text, '
                      'and read every saved text back as the double it names.', text)
        self.assertIn('`tools/vba/harness/ParityCodec.bas` is compared, through the workbook', text)
        self.assertNotIn('shown, not compared: later work may change them', text)
        self.assertNotIn('are to be corrected', text)
        self.assertIn('both were corrected after the run (the K-3 follow-up)', text)

    def test_the_command_refuses_evidence_that_does_not_verify(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'evidence.json'
            path.write_text(json.dumps(self.exact), encoding='utf-8')
            before = record.RECORD.read_bytes(), record.EVIDENCE.read_bytes()
            with redirect_stdout(StringIO()) as printed:
                self.assertEqual(record.main([str(path)]), 1)
            self.assertIn('The evidence is not for the classes', printed.getvalue())
            self.assertEqual((record.RECORD.read_bytes(), record.EVIDENCE.read_bytes()), before)


if __name__ == '__main__':
    main()
