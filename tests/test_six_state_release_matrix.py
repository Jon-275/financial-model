"""Check that partial or mismatched runs cannot qualify the six-state release."""

from contextlib import redirect_stderr
from io import StringIO
from json import dumps, loads
from pathlib import Path
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook as DraftWorkbook
from openpyxl.styles import Protection
from openpyxl.worksheet.datavalidation import DataValidation

from materialize_six_state_release_spec import PATHS, TEMPLATE, materialize, portable_spec
from materialize_six_state_release_spec import main as materialize_cli
from prepare_report_print import freeze_saved_print_cells, report_tax_scope
from six_state_release_matrix import (
    CASES, EDITOR_SHEETS, checked_matrix, digest, equal_package, independent_result, observations, report_match,
    report_workbook, run_comparison,
    validate_spec, verify_workbook_contents, worksheet_formulas, write_json,
)
from xlsx_read import MAIN, q, sheet_parts


def specification() -> dict:
    """Return a complete synthetic input map without running desktop Excel."""
    return {'candidate_sha256': 'a' * 64, 'seed': 2026,
            'cases': {name: {'slot': 1, 'verify': ['verified-comparator.py', '{saved}']}
                      for name in CASES}}


class SixStateMatrixEvidenceTests(TestCase):
    def test_materializes_archived_inputs_and_commands(self) -> None:
        """Substitute command paths while keeping every qualified input literal."""
        archived = portable_spec()
        paths = {
            'python': '/archive/python',
            'audit_worktree': '/archive/audit checkout',
            'neighbor_comparator': '/archive/compare_six_state_release_case.py',
            'oregon_reference': '/archive/oregon',
            'missouri_sources': '/archive/missouri',
            'missouri_python': '/archive/missouri/../python',
        }
        result = materialize(archived, paths)
        spec = loads(result)
        validate_spec(spec)
        self.assertEqual(result, (dumps(spec, indent=2) + '\n').encode())
        self.assertEqual(spec['candidate_sha256'], archived['candidate_sha256'])
        self.assertEqual(spec['seed'], archived['seed'])
        for name in CASES:
            with self.subTest(case=name):
                original, rebuilt = archived['cases'][name], spec['cases'][name]
                self.assertEqual(rebuilt['slot'], original['slot'])
                self.assertEqual(rebuilt.get('overrides'), original.get('overrides'))
                self.assertIn('{saved}', rebuilt['verify'])
                self.assertNotIn('$', ''.join(rebuilt['verify']))
        self.assertIn(paths['missouri_python'], spec['cases']['mo-single']['verify'])
        self.assertIn(paths['neighbor_comparator'], spec['cases']['ks-single']['verify'])
        self.assertIn(paths['oregon_reference'], spec['cases']['or-joint']['verify'])

    def test_materializes_corrected_candidate_without_replacing_archived_inputs(self) -> None:
        """Select the corrected spec and keep the complete historical replay intact."""
        baseline = portable_spec()
        reviewed = 'c8affba89dce940e055c4b2169e385c2cd3aa1c6f412e54c5bcc03d49700c177'
        self.assertNotEqual(reviewed, baseline['candidate_sha256'])
        self.assertNotRegex(TEMPLATE.read_text(), r'/Users/|/private/var/|file://')
        paths = {key: f'/reference archive/{key}' for key in PATHS}
        args = [arg for key, value in paths.items() for arg in ('--' + key.replace('_', '-'), value)]
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'corrected.json'
            with patch('sys.argv', ['materialize', str(output), '--candidate-sha256', reviewed, *args]):
                materialize_cli()
            self.assertEqual(output.read_bytes(), materialize(baseline, paths, candidate_sha256=reviewed))
            restored = loads(output.read_bytes())
        validate_spec(restored)
        self.assertEqual(restored['candidate_sha256'], reviewed)
        self.assertEqual(restored, {**loads(materialize(baseline, paths)), 'candidate_sha256': reviewed})

    def test_materializer_rejects_unreviewable_candidate_hash(self) -> None:
        paths = {key: '/archive/path' for key in PATHS}
        for candidate in ('', 'a' * 63, 'F' * 64):
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, 'reviewed candidate SHA-256'):
                materialize(portable_spec(), paths, candidate_sha256=candidate)

    def test_materializer_cli_leaves_output_untouched_for_invalid_candidate(self) -> None:
        """Reject a malformed override before creating or replacing an output file."""
        paths = [argument for name in PATHS for argument in ('--' + name.replace('_', '-'), '/archive/path')]
        with TemporaryDirectory() as directory:
            existing = Path(directory) / 'existing.json'
            missing = Path(directory) / 'missing.json'
            original = b'previous qualification spec'
            existing.write_bytes(original)
            for candidate in ('', 'a' * 63, 'F' * 64):
                for output in (existing, missing):
                    argv = ['materialize', str(output), '--candidate-sha256', candidate, *paths]
                    errors = StringIO()
                    with (self.subTest(candidate=candidate, output=output.name),
                          patch('sys.argv', argv), redirect_stderr(errors), self.assertRaises(SystemExit) as exit_code):
                        materialize_cli()
                    self.assertEqual(exit_code.exception.code, 2)
                    self.assertIn('reviewed candidate SHA-256', errors.getvalue())
                    self.assertEqual(existing.read_bytes(), original)
                    self.assertFalse(missing.exists())

    def test_requires_all_twelve_and_literal_slots(self) -> None:
        """Reject a missing profile or a Boolean masquerading as a scenario."""
        spec = specification()
        validate_spec(spec)
        spec['cases']['ks-single']['slot'] = True
        with self.assertRaisesRegex(ValueError, 'ks-single'):
            validate_spec(spec)
        del spec['cases']['or-joint']
        with self.assertRaisesRegex(ValueError, '12'):
            validate_spec(spec)

    def test_case_copy_ignores_zip_container_but_detects_formula_part_changes(self) -> None:
        """Accept a container rewrite only when every original package member matches."""
        with TemporaryDirectory() as directory:
            original = Path(directory) / 'original.xlsm'
            rerun = Path(directory) / 'rerun.xlsm'
            changed = Path(directory) / 'changed.xlsm'
            for path, calculation in ((original, 'same'), (rerun, 'same'), (changed, 'changed')):
                with ZipFile(path, 'x') as package:
                    package.writestr('xl/vbaProject.bin', 'macros')
                    package.writestr('xl/worksheets/sheet1.xml', calculation)
            self.assertTrue(equal_package(original, rerun))
            self.assertFalse(equal_package(original, changed))

    def test_reopen_records_a_current_capture_for_the_same_slot(self) -> None:
        """Reject stale or shortened reports and physical reopen differences."""
        fields = ['1', 'MO', 'Joint', '1000', '2026', 'current',
                  'complete', '2033', '10', '50', '90']
        line = '\n'.join(fields) + '\n'
        observations(line, line, 'mo-joint', 1, 2026, (10, 50, 90))
        with self.assertRaisesRegex(ValueError, 'reopen'):
            observations(line, line.replace('complete', 'stale'), 'mo-joint', 1, 2026, (10, 50, 90))
        with self.assertRaisesRegex(ValueError, 'requested'):
            observations(line, line, 'mo-single', 1, 2026, (10, 50, 90))

    def test_reopen_requires_unchanged_inputs_and_calculations(self) -> None:
        """Permit native serialization and status changes while refusing edits outside the overrides."""
        draft = DraftWorkbook()
        draft.remove(draft.active)
        for name in (*EDITOR_SHEETS, 'Risk_Trials', 'Projection'):
            draft.create_sheet(name)
        draft['Plan Inputs']['D25'] = 50
        draft['Projection']['B7'] = "='Tax_Tables'!B7+1e-8+0.028000000000000001+0.074999999999999997"
        with TemporaryDirectory() as directory:
            staged, reopened = (Path(directory) / f'{name}.xlsx' for name in ('staged', 'reopened'))
            draft.save(staged)
            draft['Projection']['B7'] = '=Tax_Tables!B7+0.00000001+0.028+0.0749999999999999'
            draft['Risk_Settings']['A44'] = 'Updated market paths'
            draft.save(reopened)
            verify_workbook_contents(staged, reopened)
            draft['Plan Inputs']['D25'] = 51
            draft.save(reopened)
            with self.assertRaisesRegex(ValueError, 'Plan Inputs!D25'):
                verify_workbook_contents(staged, reopened)
            draft['Plan Inputs']['D25'] = 50
            draft['Projection']['B7'] = '=Tax_Tables!B7-0.00000001+0.028+0.0749999999999999'
            draft.save(reopened)
            with self.assertRaisesRegex(ValueError, 'Projection!B7'):
                verify_workbook_contents(staged, reopened)

    def test_shared_formula_group_and_cached_values(self) -> None:
        """A Mac save may group equivalent formulas and write their results."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'shared.xlsx'
            sheet = f'<worksheet xmlns="{MAIN}"><sheetData><row r="1">' + (
                '<c r="A1"><f t="shared" si="2" ref="A1:B1">A2+1</f><v>8</v></c>'
                '<c r="B1"><f t="shared" si="2"/><v>9</v></c></row></sheetData></worksheet>'
            )
            with ZipFile(path, 'x') as archive:
                archive.writestr('sheet.xml', sheet)
            with ZipFile(path) as archive:
                self.assertEqual(worksheet_formulas(archive, 'sheet.xml'),
                                 {'A1': ('normal', None, 'A2+1'), 'B1': ('normal', None, 'B2+1')})

    def test_six_state_tax_scope_is_shared_by_the_print_and_pdf(self) -> None:
        """Use the qualified jurisdiction and filing status in both footer paths."""
        for scope in ('Joint filers · US federal and Kansas taxes', 'Single filer · US federal taxes · Texas resident'):
            self.assertEqual(report_tax_scope(scope, florida_candidate=False, state_filing_candidate=False), scope)
        self.assertEqual(report_tax_scope(None, florida_candidate=False, state_filing_candidate=False),
                         'US federal and California taxes')

    def test_financial_comparison_must_cover_the_complete_batch(self) -> None:
        """Require the verifier to report actual compared paths and positive field counts."""
        full = '{"outcomes":2033,"ranked_histories":3,"compared_fields":50000}'
        self.assertEqual(independent_result(full)['compared_fields'], 50000)
        for incomplete in (full.replace('2033', '2032'), full.replace(':3,', ':2,'), 'Passed'):
            with self.assertRaisesRegex(ValueError, 'Independent'):
                independent_result(incomplete)

    def test_disposable_report_retains_format_and_exact_caches(self) -> None:
        """Only the print copy discards formulas, leaving caches and styles intact."""
        sheet = etree.Element(q('worksheet'))
        value = etree.SubElement(sheet, q('c'), r='B4', s='2')
        etree.SubElement(value, q('f')).text = 'A1/3'
        etree.SubElement(value, q('v')).text = '326.64'
        quote = etree.SubElement(sheet, q('c'), r='B5', t='str')
        etree.SubElement(quote, q('f')).text = '"Reviewed"'
        etree.SubElement(quote, q('v')).text = 'Reviewed'
        freeze_saved_print_cells(sheet)
        self.assertIsNone(value.find(q('f')))
        self.assertIsNone(quote.find(q('f')))
        self.assertEqual((value.findtext(q('v')), value.get('s')), ('326.64', '2'))
        self.assertEqual((quote.findtext(f'{q("is")}/{q("t")}'), quote.get('t')), ('Reviewed', 'inlineStr'))

    def test_report_gate_refuses_a_bundle_without_native_receipts(self) -> None:
        """An exact candidate and all staged fixtures still require native evidence."""
        with TemporaryDirectory() as directory:
            bundle = Path(directory)
            candidate = bundle / 'candidate.xlsm'
            candidate.write_bytes(b'staged source')
            spec = specification()
            spec['candidate_sha256'] = digest(candidate)
            write_json(bundle / 'spec.json', spec)
            with self.assertRaisesRegex(ValueError, 'Missing audited case ca-single'):
                checked_matrix(bundle)

    def test_report_publication_keeps_a_concurrent_receipt_and_removes_its_own_output(self) -> None:
        """A competing receipt must not leave an unmatched report workbook behind."""
        with TemporaryDirectory() as directory:
            bundle = Path(directory)
            candidate, output = bundle / 'candidate.xlsm', bundle / 'release.xlsm'
            reopened = bundle / 'tx-single' / 'reopened.xlsm'
            reopened.parent.mkdir()
            candidate.write_bytes(b'reviewed candidate')
            reopened.write_bytes(b'audited native save')
            record = bundle / 'report-workbook.json'
            verified = ({'candidate_sha256': digest(candidate)},
                        [{'case': 'tx-single', 'artifact_sha256': {'reopened.xlsm': digest(reopened)}}])

            def competing_receipt(original: Path, source: Path, cleaned: Path, example: str) -> None:
                """Simulate another completed receipt while the temporary report is verified."""
                self.assertEqual((original, source, example), (candidate, reopened, 'tx-single'))
                write_json(record, {'first_report': 'preserved'})
                cleaned.write_bytes(b'cleaned report')

            with (patch('six_state_release_matrix.checked_matrix', return_value=verified),
                  patch('six_state_release_matrix.clean_qualified_example', side_effect=competing_receipt)):
                with self.assertRaises(FileExistsError):
                    report_workbook(bundle, 'tx-single', output)
            self.assertFalse(output.exists())
            self.assertEqual(loads(record.read_bytes()), {'first_report': 'preserved'})

    def test_report_publication_checks_native_bytes_again_before_writing(self) -> None:
        """Never publish a cleaned workbook if the candidate or audited save changes."""
        with TemporaryDirectory() as directory:
            bundle = Path(directory)
            candidate, output = bundle / 'candidate.xlsm', bundle / 'release.xlsm'
            reopened = bundle / 'tx-single' / 'reopened.xlsm'
            reopened.parent.mkdir()
            for changed in (candidate, reopened):
                with self.subTest(changed=changed.name):
                    candidate.write_bytes(b'reviewed candidate')
                    reopened.write_bytes(b'audited native save')
                    verified = ({'candidate_sha256': digest(candidate)},
                                [{'case': 'tx-single', 'artifact_sha256': {'reopened.xlsm': digest(reopened)}}])

                    def changed_input(_candidate: Path, _source: Path, cleaned: Path, _example: str) -> None:
                        """Change one of the sources after its initial evidence check."""
                        changed.write_bytes(b'altered source')
                        cleaned.write_bytes(b'cleaned report')

                    with (patch('six_state_release_matrix.checked_matrix', return_value=verified),
                          patch('six_state_release_matrix.clean_qualified_example', side_effect=changed_input)):
                        with self.assertRaisesRegex(ValueError, 'changed during release cleanup'):
                            report_workbook(bundle, 'tx-single', output)
                    self.assertFalse(output.exists())
                    self.assertFalse((bundle / 'report-workbook.json').exists())

    def test_report_preserves_inactive_missouri_presets_and_selection_controls(self) -> None:
        """A Texas report leaves both editable Missouri scenario presets and their controls intact."""
        draft = DraftWorkbook()
        draft.remove(draft.active)
        for name in (*EDITOR_SHEETS, 'Report_Data'):
            draft.create_sheet(name)
        plan = draft['Plan Inputs']
        plan['B4'], plan['D9'], plan['D10'], plan['E9'], plan['E10'] = 3, 'MO', 'Single', 'MO', 'Joint'
        plan.protection.sheet = True
        for address in ('D9', 'B5'):
            plan[address].protection = Protection(locked=False)
        choices = DataValidation(type='list', formula1='"MO"')
        choices.add('D9:E9')
        plan.add_data_validation(choices)
        with (
            TemporaryDirectory() as directory,
            patch('six_state_release_matrix.audit_package'),
            patch('six_state_release_matrix.check_native_package'),
            patch('six_state_release_matrix.vba_identity', return_value='same runner'),
            patch('six_state_release_matrix.risk_snapshot_digest', return_value='same Texas results'),
        ):
            example, released = (Path(directory) / f'{name}.xlsx' for name in ('example', 'released'))
            draft.save(example)
            draft.save(released)
            report_match(example, released)

            for address in ('D9', 'B5'):
                with self.subTest(locked=address), ZipFile(example) as original:
                    part = sheet_parts(original)['Plan Inputs']
                    sheet = etree.fromstring(original.read(part))
                    cell = sheet.find(f".//{q('c')}[@r='{address}']")
                    self.assertNotEqual(cell.get('s'), '0')
                    cell.set('s', '0')
                    with ZipFile(released, 'w') as changed:
                        for member in original.infolist():
                            payload = etree.tostring(sheet) if member.filename == part else original.read(member)
                            changed.writestr(member, payload)
                    with self.assertRaisesRegex(ValueError, 'changed the style assignments on Plan Inputs'):
                        report_match(example, released)

            plan['E10'] = 'Single'
            draft.save(released)
            with self.assertRaisesRegex(ValueError, 'changed Plan Inputs'):
                report_match(example, released)
            plan['E10'] = 'Joint'

            plan.protection.sheet = False
            draft.save(released)
            with self.assertRaisesRegex(ValueError, 'changed the protection or validation on Plan Inputs'):
                report_match(example, released)
            plan.protection.sheet = True

            choices.formula1 = '"CA,MO"'
            draft.save(released)
            with self.assertRaisesRegex(ValueError, 'changed the protection or validation on Plan Inputs'):
                report_match(example, released)

    def test_comparison_failure_keeps_diagnostic_and_allows_retry(self) -> None:
        """A failed independent command cannot install the successful audit transcript."""
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            log = directory / 'financial-audit.txt'
            failure = [executable, '-c', 'import sys; print("Difference"); sys.exit(1)']
            with self.assertRaisesRegex(ValueError, 'comparison failed'):
                run_comparison(directory, directory, failure, log)
            self.assertFalse(log.exists())
            self.assertEqual(len(tuple(directory.glob('financial-attempt-*.txt'))), 1)
            report = '{"outcomes":2033,"ranked_histories":3,"compared_fields":50000}'
            recipe = [executable, '-c', f'print({report!r})']
            self.assertEqual(run_comparison(directory, directory, recipe, log)['compared_fields'], 50000)
            self.assertEqual(log.read_text().strip(), report)
