"""Exercise the Missouri same-file audit table in disposable saved workbook copies."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from openpyxl import Workbook, load_workbook

import input_order
from missouri_age65_followup_workbook import build_missouri_shared_aged_horizon_donor
from missouri_fixed_batch import (
    MissouriFixedTrialControls, _named_annual_inputs, _named_dated_basis,
    expected_missouri_fixed_trial, prepare_missouri_fixed_batch,
    read_missouri_fixed_trial_witness,
)
from missouri_market_trials import (
    MissouriMarketTrials, expected_missouri_market_trial, prepare_missouri_market_trials, verify_missouri_market_trials,
)
from missouri_reusable_trial import author_missouri_reusable_trial1
from missouri_trial1_inspection import _append_sheets
from missouri_workbook_capture import (
    BODY_COLUMNS, HEADER_COLUMNS, SCHEMA, SHEET, _audit_capture_body, _read_rows,
    read_missouri_workbook_capture, workbook_capture_rows,
)
from native_capture import CAPACITY
from package_model import CT, PKG, R, pack, paths, q, read, x
import test_risk_missouri_aged_horizon as aged_examples
from test_risk_missouri_reusable_trial import prepare_case
from test_risk_ordered_state_catalog_preflight import build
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


def fictional_named_request(
    root: Path, *, controls: MissouriFixedTrialControls, retirement_budget: int = 47_000,
) -> tuple[Path, Path, MissouriMarketTrials]:
    """Build a fresh, approved fictional Joint source and exact dated donor using the checked-in compiler."""
    shared = build(root / 'compiled', '--test-ordered-five-state-receipt-preflight')
    source, aged = root / 'joint-source.xlsx', root / 'joint-aged.xlsx'
    values = {
        **aged_examples.JOINT_INPUTS, 'E37': retirement_budget,
        'A75': 'Fictional roof repair', 'B75': 2028, 'C75': 100.01,
        'A76': 'Fictional kitchen repair', 'B76': 2029, 'C76': 125.55,
        'A77': 'Fictional 2030 repair', 'B77': 2030, 'C77': 432.10,
        'A78': 'Fictional 2031 repair', 'B78': 2031, 'C78': 789.01,
    }
    write_values(shared, source, {input_order.SHEET: input_order.fixture_entries(values)})
    examples = aged_examples.MissouriAgedHorizonTests
    examples.setUpClass()
    sample, facts = examples.ex, examples.cases
    build_missouri_shared_aged_horizon_donor(
        source, aged, facts.policy, sample.joint_2027, sample.joint_2028, facts.joint_2029, examples.joint_years,
        access_2028=Decimal(60_000), access_2029=Decimal(55_000),
    )
    case = prepare_case(source)
    fixed = prepare_missouri_fixed_batch(
        source, aged, case, (17, 69), controls, approved_aged_sha256=sha256(aged.read_bytes()).hexdigest(),
    )
    return source, aged, prepare_missouri_market_trials(source, fixed)


class MissouriCaptureBodyTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Share one build of the checked-in fictional source and aligned dated donor."""
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        controls = MissouriFixedTrialControls(2028, Decimal(1), True)
        cls.root = Path(temporary.name)
        cls.source, cls.aged, cls.request = fictional_named_request(cls.root, controls=controls)

    def test_generated_workbook_body_checks_types_anchor_and_late_money(self) -> None:
        """Reconcile re-read literals against the approved dated case with no external fixtures."""
        root, source, request = self.root, self.source, self.request
        anchor = expected_missouri_fixed_trial(request._fixed, 69)
        witnesses = tuple(expected_missouri_market_trial(request, code) for code in request.trial_ids)
        verified = verify_missouri_market_trials(request, witnesses)
        rows = workbook_capture_rows(request, verified, anchor_id=69)
        without_anchor = replace(request, trial_ids=tuple(code for code in request.trial_ids if code != 69))
        partial = replace(verified, trials=tuple(trial for trial in verified.trials if trial.trial_id != 69))
        with self.assertRaisesRegex(ValueError, 'approved fixed ID in the capture request'):
            workbook_capture_rows(without_anchor, partial, anchor_id=69)
        with self.assertRaisesRegex(ValueError, 'fixed trial IDs'):
            prepare_missouri_fixed_batch(
                source, self.aged, request._fixed._case, (CAPACITY + 1,), request._fixed.controls,
                approved_aged_sha256=request._fixed.aged_sha256,
            )
        candidate = root / 'complete.xlsx'
        _add_capture(source, candidate, rows)
        body = _read_rows(candidate.read_bytes(), len(rows) - 4)[4:]
        self.assertEqual(_audit_capture_body(request, anchor, body), verified)
        first = expected_missouri_fixed_trial(request._fixed, 17)
        with self.assertRaisesRegex(ValueError, 'named fixed workbook anchor'):
            _audit_capture_body(request, replace(anchor, words=first.words), body)
        closing = BODY_COLUMNS.index('Closing bills due')
        for name, edited, message in (
            ('boolean', _changed_row(rows, 4, 0, True), 'finite numeric and text literals'),
            ('formula', _changed_row(rows, 4, 0, '=17'), 'literal values'),
            ('changed-close', _changed_row(rows, len(rows) - 1, closing, rows[-1][closing] + Decimal('.01')),
             'Closing bills due'),
        ):
            with self.subTest(name=name):
                changed = root / f'{name}.xlsx'
                _add_capture(source, changed, edited)
                with self.assertRaisesRegex(ValueError, message):
                    body = _read_rows(changed.read_bytes(), len(rows) - 4)[4:]
                    _audit_capture_body(request, anchor, body)


    def test_authored_dated_schedule_checks_tax_and_annual_inputs(self) -> None:
        """Bind the actual authored source and fiscal charts before opening an archived save."""
        donor = self.root / 'named-donor.xlsx'
        case = self.request._fixed._case
        author_missouri_reusable_trial1(case, self.source, self.aged, donor, named=True)
        mounted = self.root / 'trusted-chart.xlsx'
        with ZipFile(self.source) as source, ZipFile(donor) as dated, ZipFile(mounted, 'x') as output:
            additions = _append_sheets(source, dated, paths(dated))
            for part in source.namelist():
                output.writestr(part, additions.pop(part) if part in additions else source.read(part))
            for part, data in additions.items():
                output.writestr(part, data)
        with closing(load_workbook(mounted, read_only=True, keep_links=False)) as saved:
            _named_dated_basis(saved, case)
            _named_annual_inputs(saved, case)
        for check, sheet, address, value, reason in (
            (_named_dated_basis, 'MO Trial 2031 Calc', 'B57', 36, '2031 fiscal basis'),
            (_named_annual_inputs, 'MO Trial 2031 Inputs', 'B11', 1, '2031 annual input at B11'),
            (_named_annual_inputs, 'MO Trial 2031 Inputs', 'B10', '66', '2031 annual input at B10'),
        ):
            with self.subTest(address=address):
                altered = self.root / f'changed-{address}.xlsx'
                write_values(mounted, altered, {sheet: {address: value}})
                with closing(load_workbook(altered, read_only=True, keep_links=False)) as saved:
                    with self.assertRaisesRegex(ValueError, reason):
                        check(saved, case)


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
            direct = read_missouri_fixed_trial_witness(self.saved, self.fixed._fixed, trial_id=17)
            self.assertEqual(direct, expected_missouri_fixed_trial(self.fixed._fixed, 17))
            with self.assertRaisesRegex(ValueError, '2031 fiscal basis'):
                read_missouri_fixed_trial_witness(altered, self.fixed._fixed, trial_id=17)

    def test_rejects_changed_annual_facts_with_original_cached_totals(self) -> None:
        """Recheck the annual source facts before trusting the saved Ready and cash caches."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            checked, _ = self._stage(self.saved, self.fixed, 17, folder)
            for address, value in (('B11', 1), ('C39', 1750), ('B10', 65), ('B5', 'Single')):
                with self.subTest(address=address):
                    altered = folder / f'annual-{address}.xlsx'
                    write_values(checked, altered, {'MO Trial 2031 Inputs': {address: value}})
                    with self.assertRaisesRegex(ValueError, f'2031 annual input at {address}'):
                        read_missouri_workbook_capture(altered, self.fixed, anchor_id=17)
