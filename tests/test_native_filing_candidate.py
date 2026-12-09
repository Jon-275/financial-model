"""Exercise read-only pairing for the disposable v3 macro candidate."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from filing_native_candidate import (
    BATCH_HISTORY_FORMULA, CANDIDATE_GATE_FORMULA, CAPTURE_VALID_FORMULA, verify_filing_candidate,
)
from filing_profile import MARKET_DISABLED_REASON
from filing_risk_identity import FILING_SELECTOR_FORMULAS
from irmaa_history import workbook_status_formula
import native_capture
import native_funding_paths
from native_results import VALID_CAPTURE_COUNT_FORMULA, _status, write_rank_formulas
from native_risk import filing_inspection_formula


def candidate() -> Workbook:
    """Author the smallest workbook with real supported control formulas."""
    book = Workbook()
    inputs = book.active
    inputs.title = 'Inputs'
    inputs['B4'] = 2
    for row in (122, 123):
        inputs[f'B{row}'] = f'=INDEX($D{row}:$F{row},1,$B$4)'
    inputs['B130'] = 2026
    inputs['A136'] = 'State tax jurisdiction'
    inputs['B136'] = '=IFERROR(IF(ISBLANK(INDEX($D$136:$F$136,1,$B$4)),"",INDEX($D$136:$F$136,1,$B$4)),"")'
    inputs['A137'] = 'Household filing profile (diagnostic)'
    inputs['A142'] = 'Medicare return history check'
    for row, formula in FILING_SELECTOR_FORMULAS:
        inputs[f'B{row}'] = formula
    inputs['E122'], inputs['E123'] = 150000, 151000
    inputs['E136'], inputs['E137'] = 'CA', 'Single'
    inputs['E138'], inputs['E139'] = 'MFJ', 'Single'
    inputs['E140'], inputs['E141'] = 2025, 2026
    # Inactive scenarios are allowed to have different or incomplete facts.
    inputs['D136'], inputs['D137'], inputs['D138'] = 'NV', 'Joint', 'MFJ'
    book.create_sheet('Projection')['CH4'] = 'Household profile'
    tables = book.create_sheet('Tax_Tables')
    tables['A266'], tables['B266'] = 'State tax workbook schema', 'workbook-state-policy-v1'
    tables['A267'], tables['B267'] = 'California state tax policy version', 'ca-individual-v2'
    tables['A268'], tables['B268'] = 'Household filing workbook schema', 'workbook-filing-profile-v1'
    risk = book.create_sheet('Risk_Data')
    risk['Z2'], risk['Z4'] = 'retirement-risk-native-v3', 'Excel 1.0'
    _status(lambda address, value, _: risk.__setitem__(address, value))
    risk['AB3'] = VALID_CAPTURE_COUNT_FORMULA
    market = book.create_sheet('Market_Paths')
    market['AL3'] = '=IF(AL6="OK",AL4,AL6)'
    market['AL4'] = filing_inspection_formula(with_state_policy=True, with_irmaa_history=True)
    market['AL5'] = workbook_status_formula(end_age='$F$3', prefix='Inputs!')
    market['AL6'] = workbook_status_formula(end_age='MAX(Inputs!$B$53,105)', prefix='Inputs!')
    native_capture.write_context(lambda address, value, _: market.__setitem__(address, value),
                                 lambda address: tables[address].value,
                                 with_state_policy=True, with_filing_identity=True)
    trials = book.create_sheet('Risk_Trials')
    trials['B3'], trials['C7'] = 0, CAPTURE_VALID_FORMULA
    write_rank_formulas(lambda address, value, _: trials.__setitem__(address, value))
    book.create_sheet('Funding_Path_Data')
    return book


class NativeFilingCandidateTests(unittest.TestCase):
    def assert_edit(self, sheet: str, address: str, value: object, expected: str) -> None:
        """Change one raw field and require its location in the pairing error."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.xlsx'
            book = candidate()
            book[sheet][address] = value
            book.save(path)
            book.close()
            with self.assertRaisesRegex(ValueError, expected):
                verify_filing_candidate(path)
            self.assertTrue(path.is_file())

    def test_read_only_pairing_accepts_both_input_and_packaged_extensions(self) -> None:
        """Read raw formulas and literals without requiring a calculated cache."""
        with TemporaryDirectory() as directory:
            book = candidate()
            self.addCleanup(book.close)
            for extension in ('.xlsx', '.xlsm'):
                path = Path(directory) / ('synthetic' + extension)
                book.save(path)
                original = path.read_bytes()
                verify_filing_candidate(path)
                self.assertEqual(path.read_bytes(), original)

    def test_blank_history_and_authored_rank_formulas_are_allowed(self) -> None:
        """Defer use of optional history to the verified workbook readiness gate."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'blank-history.xlsx'
            book = candidate()
            self.addCleanup(book.close)
            for row in (122, 123, 138, 139, 140, 141):
                book['Inputs'][f'E{row}'] = None
            book.save(path)
            verify_filing_candidate(path)

    def test_unreadable_archive_error_does_not_name_the_file(self) -> None:
        """Keep paths out of parser errors from missing or malformed files."""
        with TemporaryDirectory() as directory:
            for name in ('missing.xlsx', 'malformed.xlsx'):
                path = Path(directory) / name
                if name == 'malformed.xlsx':
                    path.write_bytes(b'Not an archive')
                with self.subTest(name=name), self.assertRaisesRegex(
                    ValueError, '^Could not read the required v3 candidate workbook[.]$'
                ):
                    verify_filing_candidate(path)

    def test_candidate_capture_formula_is_the_real_native_formula(self) -> None:
        """Pin the capture check to the native worksheet compiler output."""
        cells: dict[tuple[str, str], str] = {}

        class Plan:
            def put(self, sheet: str, address: str, value: str, style: str) -> None:
                """Collect the authored workbook cells."""
                cells[sheet, address] = value

        native_capture._outputs(Plan())
        self.assertEqual(CAPTURE_VALID_FORMULA, cells['Risk_Trials', 'C7'])
        self.assertEqual(CANDIDATE_GATE_FORMULA, '=IF(AL6="OK",AL4,AL6)')
        self.assertEqual(BATCH_HISTORY_FORMULA,
                         workbook_status_formula(end_age='MAX(Inputs!$B$53,105)', prefix='Inputs!'))

    def test_reject_legacy_wrong_engine_or_nonliteral_markers(self) -> None:
        """Require the two exact workbook schemas and the real native engine."""
        for sheet, address, value in (
            ('Risk_Data', 'Z2', 'retirement-risk-native-v1'),
            ('Risk_Data', 'Z2', 'retirement-risk-native-v2'),
            ('Risk_Data', 'Z2', '="retirement-risk-native-v3"'),
            ('Risk_Data', 'Z4', 'Excel 0.9'),
            ('Tax_Tables', 'A266', None),
            ('Tax_Tables', 'B267', 'other-state-policy'),
            ('Tax_Tables', 'B268', '="workbook-filing-profile-v1"'),
            ('Inputs', 'E136', 'NV'),
        ):
            with self.subTest(sheet=sheet, address=address):
                self.assert_edit(sheet, address, value, f'{sheet}!{address}')

    def test_reject_inexact_selectors_and_formula_backed_facts(self) -> None:
        """A formula cannot impersonate a historical return input or scenario number."""
        for address, value in (
            ('B4', True), ('B4', '=2'), ('B136', '="CA"'), ('B137', '="Single"'),
            ('B138', '="MFJ"'), ('B122', '=E122'), ('E137', 'single'),
            ('E138', 'MFS'), ('E139', '="Single"'), ('E140', '2025'), ('E141', 2026.5),
            ('E122', '=150000'), ('E123', True),
        ):
            with self.subTest(address=address):
                self.assert_edit('Inputs', address, value, f'Inputs!{address}')

    def test_reject_guarded_or_forged_capture_and_partial_gates(self) -> None:
        """The fresh executable layout must have both real horizon checks."""
        for sheet, address, value in (
            ('Market_Paths', 'AL3', MARKET_DISABLED_REASON),
            ('Market_Paths', 'AL4', 'OK'),
            ('Market_Paths', 'AL5', '="OK"'),
            ('Market_Paths', 'AL6', workbook_status_formula(end_age='$F$3', prefix='Inputs!')),
            ('Market_Paths', 'BB3', '="native-risk-v2|"&BD5'),
            ('Market_Paths', 'BB3', '="native-risk-v3|"&BD50'),
            ('Market_Paths', 'BB3', 'native-risk-v3|'),
            ('Risk_Trials', 'B3', 2001),
            ('Risk_Trials', 'B3', False),
            ('Risk_Trials', 'C7', '=0'),
            ('Risk_Trials', 'C7', '=1'),
        ):
            with self.subTest(sheet=sheet, address=address):
                self.assert_edit(sheet, address, value, f'{sheet}!{address}')

    def test_reject_shortened_assumptions_and_forced_current_status(self) -> None:
        """A valid header cannot replace market inputs, readiness, or freshness."""
        for sheet, address, value in (
            ('Market_Paths', 'AL4', '="OK"'),
            ('Market_Paths', 'BB3', '="native-risk-v3|"&BD5&"frozen"'),
            ('Market_Paths', 'BD5', '=BC5'),
            ('Market_Paths', 'BC5', '="n2.00000000000000E+00|"'),
            ('Market_Paths', 'BB5', '=2'),
            ('Market_Paths', 'BB5', None),
            ('Risk_Data', 'Z1', '="current"'),
            ('Risk_Data', 'Z5', '="current"'),
            ('Risk_Data', 'AB3', '=233'),
            ('Risk_Trials', f'{native_capture.RANK}8', '=1'),
            ('Risk_Trials', f'{native_capture.FAILURE_RANK}8', '=1'),
            ('Risk_Trials', f'{native_capture.FAILURE_RANK}{native_capture.FIRST + native_capture.CAPACITY - 1}', None),
        ):
            with self.subTest(sheet=sheet, address=address):
                self.assert_edit(sheet, address, value, f'{sheet}!{address}')

    def test_reject_record_with_missing_market_settings_chunk(self) -> None:
        """Keep the initial and final identity intact while removing a middle driver."""
        book = candidate()
        self.addCleanup(book.close)
        record = str(book['Market_Paths']['BB3'].value)
        trimmed = record.replace('&BD19&', '&')
        self.assertNotEqual(record, trimmed)
        self.assert_edit('Market_Paths', 'BB3', trimmed, 'Market_Paths!BB3')

    def test_reject_results_in_metadata_or_any_stored_column(self) -> None:
        """Reject populated rows, including a single isolated payload or formula."""
        for sheet, address, value in (
            ('Risk_Data', 'Z6', 'complete'),
            ('Risk_Data', 'Z7', 0),
            ('Risk_Data', 'Z8', '=""'),
            ('Risk_Trials', 'A8', 1),
            ('Risk_Trials', f'{native_capture.SIGNATURE}{native_capture.LAST}', 'stale'),
            ('Risk_Trials', 'AB9', '=""'),
            ('Funding_Path_Data', 'AZ9', 0),
            ('Funding_Path_Data', f'{native_funding_paths.SIGNATURE}{native_funding_paths.LAST_ROW}', 'stale'),
        ):
            with self.subTest(sheet=sheet, address=address):
                self.assert_edit(sheet, address, value, f'{sheet}!{address}')
