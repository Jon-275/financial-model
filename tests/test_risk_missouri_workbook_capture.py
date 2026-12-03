"""Exercise the Missouri same-file audit table in disposable saved workbook copies."""

from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from openpyxl import Workbook

from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_market_trials import (
    MissouriMarketTrials, expected_missouri_market_trial, prepare_missouri_market_trials, verify_missouri_market_trials,
)
from missouri_workbook_capture import (
    BODY_COLUMNS, HEADER_COLUMNS, SCHEMA, SHEET, read_missouri_workbook_capture, workbook_capture_rows,
)
from package_model import CT, PKG, R, pack, paths, q, read, x
from test_risk_missouri_reusable_trial import prepare_case
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_SAVES = environ.get('PLANNER_MISSOURI_NAMED_FIXED_SAVES')


def _add_capture(source: Path, output: Path, rows: tuple[tuple[object, ...], ...]) -> None:
    """Deposit values in a standalone tab without resaving or recalculating any source sheet."""
    standalone, buffer = Workbook(), BytesIO()
    tab = standalone.active
    tab.title = SHEET
    for row in rows:
        tab.append(row)
    standalone.save(buffer)
    with ZipFile(source) as book, ZipFile(buffer) as authored:
        captured_part = authored.read(paths(authored)[SHEET])
        main = read(book, 'xl/workbook.xml')
        sheets = main.find(x('sheets'))
        rel = read(book, 'xl/_rels/workbook.xml.rels')
        types = read(book, '[Content_Types].xml')
        target = 'worksheets/missouriMarketCapture.xml'
        identifier = 'rIdMissouriMarketCapture'
        sheet_id = max(int(sheet.get('sheetId')) for sheet in sheets) + 1
        ET.SubElement(sheets, x('sheet'), name=SHEET, sheetId=str(sheet_id), attrib={q(R, 'id'): identifier})
        ET.SubElement(rel, q(PKG, 'Relationship'), Id=identifier, Type=R + '/worksheet', Target=target)
        ET.SubElement(types, q(CT, 'Override'), PartName=f'/xl/{target}',
                      ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
        changes = {
            'xl/workbook.xml': pack(main), 'xl/_rels/workbook.xml.rels': pack(rel),
            '[Content_Types].xml': pack(types), f'xl/{target}': captured_part,
        }
        with ZipFile(output, 'x', ZIP_DEFLATED) as copy:
            for part in book.namelist():
                copy.writestr(part, changes.pop(part) if part in changes else book.read(part))
            for part, payload in changes.items():
                copy.writestr(part, payload)


def _changed_row(rows: tuple[tuple[object, ...], ...], index: int, column: int, value: object) -> tuple[tuple[object, ...], ...]:
    """Change only one literal in a copied candidate table."""
    target = rows[index]
    return (*rows[:index], (*target[:column], value, *target[column + 1:]), *rows[index + 1:])


@skipUnless(_SOURCES and _SAVES, 'Supply the exact shared fiction and Calc or Mac named saves')
class MissouriWorkbookCaptureTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Stage two actual named-save controls and independently approved requests."""
        files, saves = Path(str(_SOURCES)), Path(str(_SAVES))
        cls.source, cls.aged = (files / f'zero-{kind}.xlsx' for kind in ('source', 'aged'))
        cls.case = prepare_case(cls.source)
        cls.pin = sha256(cls.aged.read_bytes()).hexdigest()
        cls.saved, cls.variable = (saves / f'{tag}.xlsx' for tag in ('fixed-17', 'variable-69'))
        cls.fixed = cls._prepare(MissouriFixedTrialControls(2026, Decimal(0), False))
        cls.varied = cls._prepare(MissouriFixedTrialControls(2028, Decimal(1), True))

    @classmethod
    def _prepare(cls, controls: MissouriFixedTrialControls) -> MissouriMarketTrials:
        """Bind nonconsecutive fixed IDs, an early pair, CPI and confirmed medical stresses."""
        fixed = prepare_missouri_fixed_batch(cls.source, cls.aged, cls.case, (17, 69), controls,
                                             approved_aged_sha256=cls.pin)
        return prepare_missouri_market_trials(
            cls.source, fixed, (2001, 2101, 2201, 2206, 2207), confirm_gross_healthcare=True,
        )

    def _stage(
        self, saved: Path, request: MissouriMarketTrials, anchor: int, folder: Path,
    ) -> tuple[Path, tuple[tuple[object, ...], ...]]:
        """Generate a test deposit from independent prices and retain the exact engine-saved anchor."""
        witnesses = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        verified = verify_missouri_market_trials(request, witnesses)
        rows = workbook_capture_rows(request, verified, anchor_id=anchor)
        saved_capture = folder / f'capture-{anchor}.xlsx'
        _add_capture(saved, saved_capture, rows)
        return saved_capture, rows

    def test_reads_two_real_named_reopens_with_full_literal_pairs_and_stresses(self) -> None:
        """Cross-check a fixed and varied named anchor in the same captured bytes."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            for saved, request, anchor in ((self.saved, self.fixed, 17), (self.variable, self.varied, 69)):
                with self.subTest(anchor=anchor):
                    candidate, rows = self._stage(saved, request, anchor, folder)
                    capture = read_missouri_workbook_capture(candidate, request, anchor_id=anchor)
                    self.assertEqual(capture.workbook_sha256, sha256(candidate.read_bytes()).hexdigest())
                    self.assertEqual(capture.anchor.trial_id, anchor)
                    self.assertEqual(capture.receipt.snapshot_sha256, request.snapshot_sha256)
                    self.assertEqual(tuple(row.trial_id for row in capture.receipt.trials), request.trial_ids)
                    self.assertEqual(rows[1][:2], (SCHEMA, 'Complete'))
                    self.assertEqual(len(rows[4:]), len(request.trial_ids) * 5)
                    self.assertEqual(tuple(rows[4][:3]), (17, 17, 2027))

    def test_single_preserves_blank_second_owner_and_reconciles_working_stresses(self) -> None:
        """Separate absent owner information from a real zero balance or tax."""
        source, aged = (self.source.with_name(f'single-{kind}.xlsx') for kind in ('source', 'aged'))
        case = prepare_case(source, single=True)
        fixed = prepare_missouri_fixed_batch(source, aged, case, (2,), self.varied._fixed.controls,
                                             approved_aged_sha256=sha256(aged.read_bytes()).hexdigest())
        request = prepare_missouri_market_trials(source, fixed, (2206, 2207), confirm_gross_healthcare=True)
        with TemporaryDirectory() as directory:
            saved = self.saved.with_name('variable-single-2.xlsx')
            capture_file, rows = self._stage(saved, request, 2, Path(directory))
            capture = read_missouri_workbook_capture(capture_file, request, anchor_id=2)
            self.assertEqual(capture.anchor.trial_id, 2)
            for row in rows[4:]:
                self.assertIsNone(row[BODY_COLUMNS.index('Owner 2 IRA draw cents')])
                self.assertIsNone(row[BODY_COLUMNS.index('Missouri owner 2 tax')])

    def test_rejects_missing_stale_incomplete_or_wrong_anchor(self) -> None:
        """Bind both the live named anchor and the exact completed table."""
        with self.assertRaisesRegex(ValueError, 'capture sheet'):
            read_missouri_workbook_capture(self.saved, self.fixed, anchor_id=17)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            candidate, rows = self._stage(self.saved, self.fixed, 17, folder)
            with self.assertRaisesRegex(ValueError, 'capture header'):
                read_missouri_workbook_capture(candidate, self.varied, anchor_id=17)
            with self.assertRaisesRegex(ValueError, 'capture header'):
                read_missouri_workbook_capture(candidate, self.fixed, anchor_id=69)
            copied, _ = self._stage(self.saved, self.fixed, 69, folder)
            with self.assertRaisesRegex(ValueError, 'fixed trial'):
                read_missouri_workbook_capture(copied, self.fixed, anchor_id=69)
            cases = (
                (_changed_row(rows, 1, HEADER_COLUMNS.index('Status'), 'Staging'), 'capture header'),
                (rows[:-1], 'row count'),
                ((*rows, rows[-1]), 'row count'),
            )
            for index, (changed, reason) in enumerate(cases):
                path = folder / f'negative-{index}.xlsx'
                _add_capture(self.saved, path, changed)
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                    read_missouri_workbook_capture(path, self.fixed, anchor_id=17)

    def test_rejects_late_financial_change_and_substituted_market_evidence(self) -> None:
        """A typed body must reconcile every named dated field before it is available."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            _, rows = self._stage(self.variable, self.varied, 69, folder)
            cases = (
                (-1, 'Closing bills due', rows[-1][BODY_COLUMNS.index('Closing bills due')] + Decimal('.01'),
                 'Closing bills due'),
                (4, 'Trial ID', 69, 'Trial ID'),
                (9, 'RNG word 1', 0, 'random word'),
                (4, 'Traditional return', 0, 'market rates'),
                (4, 'Inflation', rows[4][BODY_COLUMNS.index('Inflation')] + Decimal('.0000000000005'),
                 '12-place grid'),
                (4, 'Federal income tax', '=0', 'literal'),
                (4, 'Fiscal year', '2027', 'Fiscal year'),
            )
            for index, (row, column, value, reason) in enumerate(cases):
                cell_row = row % len(rows)
                path = folder / f'negative-{index}.xlsx'
                _add_capture(self.variable, path, _changed_row(rows, cell_row, BODY_COLUMNS.index(column), value))
                with self.subTest(column=column), self.assertRaisesRegex(ValueError, reason):
                    read_missouri_workbook_capture(path, self.varied, anchor_id=69)

    def test_rejects_changed_dated_policy_with_original_cached_totals(self) -> None:
        """A saved Ready flag cannot authorize a changed 2031 tax chart."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            checked, _ = self._stage(self.saved, self.fixed, 17, folder)
            altered = folder / 'changed-chart.xlsx'
            write_values(checked, altered, {'MO Trial 2031 Calc': {'B57': 36}})
            with self.assertRaisesRegex(ValueError, '2031 fiscal basis'):
                read_missouri_workbook_capture(altered, self.fixed, anchor_id=17)
