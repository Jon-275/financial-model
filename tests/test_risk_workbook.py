"""Protect the risk refresh file boundary and workbook payload."""

from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

import risk_workbook
from risk_engine.report import run_analysis
from risk_engine.scenario import load_scenario
from run_risk import _check_closed, _encode_completed_native_source, _publish
from xlsx_values import write_values


class RiskWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        default = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        workbook = Path(os.environ.get('RISK_TEST_WORKBOOK', default))
        cls.scenario = load_scenario(workbook)
        cls.report = run_analysis(cls.scenario, trials=3, seed=2**64 - 1, volatility=1,
                                  source_sha256=cls.scenario.workbook_sha256,
                                  workbook_calculation='Test')

    def test_snapshot_preserves_other_parts_and_clears_prior_horizon(self):
        with TemporaryDirectory() as root:
            source, calculated, refreshed = (Path(root) / name for name in
                                            ('source.xlsx', 'calculated.xlsx', 'refreshed.xlsx'))
            book = Workbook()
            book.active.title = 'Unchanged'
            book.active['A1'] = '=2+2'
            sheet = book.create_sheet(risk_workbook.SHEET)
            risk_workbook.configure_freshness(
                lambda name, address, value, *_: book[name].__setitem__(address, value))
            sheet['A130'] = 9999
            book.save(source)
            risk_workbook.validate_source(source)

            for row in range(2, sheet.max_row + 1):
                sheet[f'AB{row}'].value = None
            sheet['AB2'] = 0
            sheet['AB3'] = '=literal, not a formula'
            sheet['AB3'].data_type = 's'
            book.save(calculated)

            risk_workbook.write_snapshot(source, refreshed, calculated, self.scenario, self.report,
                                         run_date=date(2026, 1, 1))
            with ZipFile(source) as before, ZipFile(refreshed) as after:
                self.assertEqual(before.namelist(), after.namelist())
                differences = [part for part in before.namelist() if before.read(part) != after.read(part)]
                self.assertEqual(differences, ['xl/worksheets/sheet2.xml'])

            written = load_workbook(refreshed, read_only=False)
            try:
                sheet = written[risk_workbook.SHEET]
                self.assertEqual(sheet['AC2'].value, 0)
                self.assertEqual(sheet['AC3'].value, '=literal, not a formula')
                self.assertEqual(sheet['AC3'].data_type, 's')
                self.assertIsNone(sheet['AC4'].value)
                self.assertEqual(sheet['BB6'].value, str(2**64 - 1))
                self.assertEqual(sheet['BB2'].value, '2026-01-01')
                self.assertEqual(sheet['BB19'].value, self.report['provenance']['workbook_sha256'])
                self.assertEqual(sheet['B5'].value, self.report['timeline']['opening_age'])
                self.assertEqual(sheet['D5'].value, self.report['baseline']['opening_balance_real'])
                self.assertEqual(sheet['B6'].value, self.report['annual'][0]['age'])
                self.assertIsNone(sheet['A130'].value)
            finally:
                written.close()

    def test_legacy_snapshot_format_rejects_explicit_state_inputs(self) -> None:
        """The old freshness manifest cannot publish an explicit-state snapshot."""
        with TemporaryDirectory() as root:
            source = Path(root) / 'explicit-policy.xlsx'
            book = Workbook()
            book.active.title = 'Inputs'
            book.create_sheet('Tax_Tables')['B266'] = 'workbook-state-policy-v1'
            book.create_sheet(risk_workbook.SHEET)
            risk_workbook.configure_freshness(
                lambda name, address, value, *_: book[name].__setitem__(address, value))
            book.save(source)
            with self.assertRaisesRegex(ValueError, 'does not track explicit state tax inputs'):
                risk_workbook.validate_source(source)

    def test_snapshot_writer_checks_raw_state_formula_before_assumptions(self) -> None:
        """A calculated copy can hide the only remaining explicit-format signal."""
        with TemporaryDirectory() as root:
            source, calculated, destination = (Path(root) / name for name in (
                'partial-state-layout.xlsx', 'legacy-looking-calculated.xlsx', 'snapshot.xlsx',
            ))
            book = Workbook()
            inputs = book.active
            inputs.title = 'Inputs'
            book.create_sheet('Tax_Tables')
            book.create_sheet(risk_workbook.SHEET)
            risk_workbook.configure_freshness(
                lambda name, address, value, *_: book[name].__setitem__(address, value))
            inputs['B129'] = '=IF(EXACT($B$136,"CA"),"OK","Check state tax jurisdiction")'
            book.save(source)
            inputs['B129'] = 'Check state tax jurisdiction'
            book.save(calculated)
            book.close()

            self.assertIn('AC2', risk_workbook._assumption_values(calculated))
            with self.assertRaisesRegex(ValueError, 'does not track explicit state tax inputs'):
                risk_workbook.write_snapshot(source, destination, calculated, self.scenario, self.report)
            self.assertFalse(destination.exists())

    def test_publish_does_not_replace_output(self):
        with TemporaryDirectory() as root:
            output = Path(root) / 'report.xlsx'
            _publish(b'first', output)
            with self.assertRaises(FileExistsError):
                _publish(b'second', output)
            self.assertEqual(output.read_bytes(), b'first')

    def test_refresh_rejects_an_office_owner_lock(self):
        with TemporaryDirectory() as root:
            source = Path(root) / 'plan.xlsx'
            _check_closed(source)
            for name in ('~$plan.xlsx', '.~lock.plan.xlsx#'):
                with self.subTest(name=name):
                    lock = source.with_name(name)
                    lock.touch()
                    with self.assertRaisesRegex(ValueError, 'Save and close'):
                        _check_closed(source)
                    lock.unlink()


class NativeRiskRecalculationTests(unittest.TestCase):
    def test_untagged_workbook_keeps_the_original_calculation_input(self) -> None:
        """The native optimization does not change a workbook without native captures."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'legacy.xlsx'
            book = Workbook()
            book.save(source)
            book.close()
            self.assertEqual(_encode_completed_native_source(source, root), source)

    def test_native_cache_encoding_preserves_the_prior_run_and_rejects_corruption(self) -> None:
        """Use the completed run count after user edits and verify every stored record."""
        default = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        source = Path(os.environ.get('RISK_TEST_WORKBOOK', default))
        saved = load_workbook(source, read_only=True, data_only=True)
        try:
            if ('Risk_Data' not in saved.sheetnames or 'Funding_Path_Data' not in saved.sheetnames
                    or saved['Risk_Data']['Z6'].value != 'complete'):
                self.skipTest('A completed native workbook is required for the capture encoding check.')
            prior = saved['Risk_Data']['Z8'].value
            count = saved['Risk_Data']['Z10'].value
        finally:
            saved.close()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            edited = root / 'new-path-count.xlsx'
            write_values(source, edited, {'Risk_Settings': {'B29': 2 if count == 1 else 1}})
            encoded = _encode_completed_native_source(edited, root)
            self.assertNotEqual(encoded, edited)
            staged = load_workbook(encoded, read_only=True)
            try:
                self.assertEqual(staged['Risk_Data']['Z8'].value, prior)
                self.assertEqual(staged['Risk_Data']['Z10'].value, count)
                self.assertEqual(staged['Risk_Trials']['B8'].value, 'verified-completed-assumptions')
            finally:
                staged.close()

            tampered = root / 'different-record.xlsx'
            write_values(edited, tampered, {'Risk_Trials': {'B8': 'different captured assumptions'}})
            encoded.unlink()
            with self.assertRaisesRegex(ValueError, 'Risk_Trials!B8 has a different captured assumption record'):
                _encode_completed_native_source(tampered, root)
            self.assertFalse(encoded.exists())
