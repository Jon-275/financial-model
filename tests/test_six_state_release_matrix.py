"""Check that partial or mismatched runs cannot qualify the six-state release."""

from json import dumps
from pathlib import Path
from shutil import copyfile
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook as DraftWorkbook

from prepare_report_print import report_tax_scope
from six_state_release_matrix import (
    CASES, EDITOR_SHEETS, SHARED_FIXTURE_MODE, _ordinary_controls, case_route, checked_matrix, digest, equal_package,
    independent_result, observations, ordinary_spec, run_comparison, validate_spec, verify_batch,
    verify_workbook_contents, worksheet_formulas, write_json,
)
from xlsx_read import MAIN
from xlsx_values import write_values
from fresh_risk_fixture import fresh_risk_run


RELEASE = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'


REPORT = dumps({'outcomes': 2033, 'ranked_histories': 3, 'compared_fields': 50000, 'base_years': 43,
                'base_compared_fields': 5000, 'return_tape_sha256': 'a' * 64, 'inflation_tape_sha256': 'b' * 64},
               separators=(',', ':'))


def specification() -> dict:
    """Return a complete synthetic input map without running desktop Excel."""
    return {'candidate_sha256': 'a' * 64, 'seed': 2026, 'fixture_mode': SHARED_FIXTURE_MODE,
            'cases': {name: {'slot': 1, 'verify': ['verified-comparator.py', '{saved}']}
                      for name in CASES}}


class SixStateMatrixEvidenceTests(TestCase):
    def test_ordinary_spec_checks_each_case_with_the_shared_verifier(self) -> None:
        """Pin the candidate, the ordinary household of each profile and the verifier's case."""
        with TemporaryDirectory() as temporary:
            candidate = Path(temporary) / 'candidate.xlsm'
            candidate.write_bytes(b'reviewed release')
            spec = ordinary_spec(candidate)
            self.assertEqual((spec['candidate_sha256'], spec['seed'], spec['fixture_mode']),
                             (digest(candidate), 2026, SHARED_FIXTURE_MODE))
        for name, case in spec['cases'].items():
            state, profile = case_route(name)
            self.assertEqual(case['overrides'], _ordinary_controls(profile, 'F'))
            self.assertEqual(Path(case['verify'][2]).name, 'shared_state_verify.py')
            self.assertEqual(case['verify'][3:], ['{input}', '{saved}', state, profile])

    def test_ordinary_spec_pins_the_requested_seed(self) -> None:
        """Another seed is written to both the spec and every case's market setting."""
        with TemporaryDirectory() as temporary:
            candidate = Path(temporary) / 'candidate.xlsm'
            candidate.write_bytes(b'reviewed release')
            spec = ordinary_spec(candidate, seed=7)
        self.assertEqual(spec['seed'], 7)
        self.assertEqual({case['overrides']['Risk_Settings']['B30'] for case in spec['cases'].values()}, {7})

    def test_batch_check_reads_the_release_workbook(self) -> None:
        """The check after each Excel save reads only sheets the release has (a run of its Texas Single example)."""
        with TemporaryDirectory() as temporary:
            # Excel saves each Mac case as an .xlsm, which the runner's identity check reads.
            release = Path(copyfile(fresh_risk_run(), Path(temporary) / 'release-run.xlsm'))
            source = Path(temporary) / 'input.xlsm'
            write_values(release, source, {'Risk_Data': {'Z7': 1.0}})
            self.assertEqual(len(verify_batch(source, release, 'TX', 'Single', 1, 2026)), 3)

    def test_requires_all_twelve_and_literal_slots(self) -> None:
        """Reject a missing profile or a Boolean masquerading as a scenario."""
        spec = specification()
        validate_spec(spec)
        archived = {key: value for key, value in spec.items() if key != 'fixture_mode'}
        with self.assertRaisesRegex(ValueError, 'fixture mode'):
            validate_spec(archived)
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
        full = REPORT
        self.assertEqual(independent_result(full)['compared_fields'], 50000)
        for incomplete in (full.replace('2033', '2032'), full.replace(':3,', ':2,'), full.replace(':43,', ':42,'),
                           full.replace('"' + 'b' * 64, '"' + 'b' * 63), 'Passed'):
            with self.assertRaisesRegex(ValueError, 'Independent'):
                independent_result(incomplete)

    def test_report_gate_refuses_a_bundle_without_native_receipts(self) -> None:
        """An exact candidate and all staged fixtures still require native evidence."""
        with TemporaryDirectory() as directory:
            bundle = Path(directory)
            candidate = bundle / 'candidate.xlsm'
            candidate.write_bytes(b'staged source')
            spec = specification()
            spec['candidate_sha256'] = digest(candidate)
            write_json(bundle / 'spec.json', spec)
            with (patch('six_state_release_matrix.verify_shared_editor') as editor,
                  patch('six_state_release_matrix.verify_shared_households') as households,
                  self.assertRaisesRegex(ValueError, 'Missing audited case ca-single')):
                checked_matrix(bundle)
            editor.assert_called_once()
            households.assert_called_once()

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
            recipe = [executable, '-c', f'print({REPORT!r})']
            self.assertEqual(run_comparison(directory, directory, recipe, log)['compared_fields'], 50000)
            self.assertEqual(log.read_text().strip(), REPORT)
