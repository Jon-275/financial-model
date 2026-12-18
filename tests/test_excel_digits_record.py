"""Hold the record of the Excel for Mac 17-digit measurement equal to its evidence (D8).

The record (``docs/development/excel-digits.md``) is either ``not measured``, with no
figure in it, or measured: then its evidence is the summary of a verified Excel receipt
for the sources of this checkout, and every figure of the record is the evidence's.

1. ``test_the_evidence_is_a_verified_excel_receipt_summary``: skipped by name while the
   record is not measured; a later edit to a pinned source makes the record stale and
   fails this test until the run is repeated, which is intended.
2. ``test_every_figure_in_the_record_equals_the_evidence``.
3. ``test_every_moved_value_is_named_or_counted``.
4. ``test_the_record_states_the_consequence_of_each_measured_channel``.

Tests 2 to 4 also run on the evidence of two stand-in runs, one exact and one whose saves
keep 15 digits, so the record's two branches are checked before Excel has been run.
"""

from __future__ import annotations

import json
import re
import sys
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
PINNED = ('tests/ExcelDigits.bas', 'tests/excel_digits.py', 'tests/excel_digits_mac.applescript',
          'tests/excel_digits_mac.py')


def counts_in(text: str) -> dict[tuple[str, str], tuple[int, ...]]:
    """Every row of the record's table of counts: by channel and class, its seven figures."""
    return {(row[0], row[1]): tuple(int(cell) for cell in row[2:]) for row in ROW.findall(text)}


def counts_of(evidence: dict[str, Any]) -> dict[tuple[str, str], tuple[int, ...]]:
    """The same figures from the evidence."""
    return {(name, label): tuple(count[field] for field in FIELDS) for name in record.COUNTED
            for label, count in evidence['channels'][name]['classes'].items()}


def chosen(text: str) -> dict[str, str]:
    """The finding each consequence line of a record chooses, by its row."""
    return dict(re.findall(r'^- \*\*(\w+)\*\* \((R-[\w-]+)\): ', text, re.MULTILINE))


class Record(TestCase):
    """The committed record and evidence, and the record of two stand-in runs."""

    committed: dict[str, Any]
    exact: dict[str, Any]
    fifteen: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.committed = json.loads(record.EVIDENCE.read_text(encoding='utf-8'))
        with TemporaryDirectory(prefix='excel-digits-record-') as scratch:
            cls.exact = digits.summary(digits.run_route(Path(scratch) / 'exact', StandIn(), classes=SMALL))
            cls.fifteen = digits.summary(digits.run_route(
                Path(scratch) / 'fifteen', StandIn(saved=lambda value: f'{value:.15g}'), classes=SMALL))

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
        self.assertEqual(self.committed['sources'], {path: digest(ROOT / path) for path in PINNED},
                         'A pinned source changed after the run: the record is stale until the run is repeated.')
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
        for evidence in (self.exact, self.fifteen):
            text = record.render(evidence)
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
        for evidence in (self.exact, self.fifteen, *([self.committed] if self.measured() else [])):
            found = chosen(record.render(evidence))
            self.assertEqual(sorted(found), sorted(record.BRANCHES))
            for row, branch in found.items():
                self.assertIn(branch, record.BRANCHES[row])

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
