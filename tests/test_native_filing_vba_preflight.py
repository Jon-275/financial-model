"""Check optional v3 VBA composition without requiring desktop Excel."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from pyopenvba.apps.excel import ExcelApplication
from pyopenvba.exceptions import VBARuntimeError

from filing_policy_runner import filing_policy_runner_source
from filing_risk_identity import (
    FILING_NATIVE_CONTEXT, FILING_NATIVE_SCHEMA, FILING_SELECTOR_FORMULAS, FilingRiskIdentity,
    WORKBOOK_FILING_SCHEMA, WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL, WORKBOOK_FILING_SCHEMA_LABEL_CELL,
)
from irmaa_history import HISTORY_CHECK_ROW
from native_risk import BATCH_HISTORY_ADDRESS, BATCH_HISTORY_HORIZON, INSPECTION_HISTORY_ADDRESS
from package_macro import SOURCE, package_macro
from state_policy import WORKBOOK_STATE_POLICY_NATIVE_SUFFIX
from test_native_policy_preflight import fixture as make_state_fixture


PREFIX = f'{FILING_NATIVE_CONTEXT}n1.00000000000000E+00|financial|'
MARKERS = f't{WORKBOOK_FILING_SCHEMA}|{WORKBOOK_STATE_POLICY_NATIVE_SUFFIX}'
TAIL = 'tSingle|tMFJ|tSingle|n2.02400000000000E+03|n2.02500000000000E+03|' + MARKERS
EXERCISE = '''
Public Function ExerciseFilingPolicy() As String
    Dim filing As String, jurisdiction As String
    jurisdiction = ReadWorkbookStatePolicy(ThisWorkbook)
    filing = ReadWorkbookFilingIdentity(ThisWorkbook, False)
    RequireStatePolicyContext ThisWorkbook, jurisdiction, AssumptionRecord(ThisWorkbook)
    RequireFilingRiskContext ThisWorkbook, filing, AssumptionRecord(ThisWorkbook)
    ExerciseFilingPolicy = filing
End Function

Public Sub ExerciseFilingCacheMismatch()
    RequireFilingCache 138, "MFJ", "Single"
End Sub

Public Sub ExerciseFilingChangedBeforePublication()
    Dim filing As String
    filing = ReadWorkbookFilingIdentity(ThisWorkbook, False)
    ThisWorkbook.Worksheets("Inputs").Range("D139").Value2 = "MFJ"
    Application.Calculate
    RequireFilingRiskContext ThisWorkbook, filing, AssumptionRecord(ThisWorkbook)
End Sub

Public Sub ExerciseFilingBatchHorizonBeforePublication()
    Dim filing As String
    filing = ReadWorkbookFilingIdentity(ThisWorkbook, False)
    ThisWorkbook.Worksheets("Market_Paths").Range("AL6").Formula = _
        "=IF(MAX(Inputs!$B$53,105)>=105,""Review opening-year return"",""OK"")"
    Application.Calculate
    RequireFilingRiskContext ThisWorkbook, filing, AssumptionRecord(ThisWorkbook)
End Sub
'''


def record_formula(context: str) -> str:
    """Produce the authoring prefix and a separate fixture body."""
    prefix, body = context.split('|', 1)
    return f'="{prefix}|"&"{body}"'


def fixture() -> Workbook:
    """Create a small v3 workbook with explicit California and return facts."""
    book = make_state_fixture(explicit=True)
    book['Risk_Data']['Z2'] = FILING_NATIVE_SCHEMA
    book['Tax_Tables'][WORKBOOK_FILING_SCHEMA_LABEL_CELL] = WORKBOOK_FILING_SCHEMA_LABEL
    book['Tax_Tables'][WORKBOOK_FILING_SCHEMA_CELL] = WORKBOOK_FILING_SCHEMA
    inputs = book['Inputs']
    inputs['B53'] = 104
    for (row, formula), value in zip(FILING_SELECTOR_FORMULAS, ('Single', 'MFJ', 'Single', 2024, 2025), strict=True):
        inputs[f'B{row}'] = formula
        inputs[f'D{row}'] = value
    inputs[f'B{HISTORY_CHECK_ROW}'] = '=IF(B138="MFJ","OK","Review history")'
    book['Market_Paths'][INSPECTION_HISTORY_ADDRESS] = f'=Inputs!B{HISTORY_CHECK_ROW}'
    book['Market_Paths'][BATCH_HISTORY_ADDRESS] = f'=IF({BATCH_HISTORY_HORIZON}>=105,Inputs!B{HISTORY_CHECK_ROW},"Review history")'
    book['Market_Paths']['BB3'] = record_formula(PREFIX + TAIL)
    return book


class FilingVbaPreflightTests(unittest.TestCase):
    def open_fixture(
        self, root: Path, edits: dict[tuple[str, str], object], *, book: Workbook | None = None,
    ) -> ExcelApplication:
        """Open a fixture and install only the isolated v3 source in the interpreter."""
        if book is None:
            book = fixture()
        for (sheet, address), value in edits.items():
            book[sheet][address] = value
        path = root / 'fixture.xlsx'
        book.save(path)
        app = ExcelApplication.open(path, with_vba=False)
        app.add_module(filing_policy_runner_source(SOURCE.read_text(encoding='ascii')) + EXERCISE,
                       name='MarketRiskRunner')
        return app

    def test_v3_rejects_wrong_types_order_gate_and_mixed_identity(self) -> None:
        """Check exact markers, a changed raw value, ordered facts and both gates."""
        cases = (
            ({('Inputs', 'D137'): 'single'}, 'Joint or Single'),
            ({('Inputs', 'D138'): '="MFJ"'}, 'literal'),
            ({('Inputs', 'D140'): '2024'}, 'calendar year'),
            ({('Inputs', 'D140'): True}, 'calendar year'),
            ({('Inputs', 'B139'): '="Single"'}, 'canonical'),
            ({('Inputs', 'B142'): 'OK'}, 'history'),
            ({('Market_Paths', 'AL5'): '="Review"'}, 'history'),
            ({('Tax_Tables', 'B268'): '="workbook-filing-profile-v1"'}, 'literal filing schema'),
            ({('Risk_Data', 'Z2'): 'retirement-risk-native-v2'}, 'older native risk schema'),
            ({('Market_Paths', 'BB3'): record_formula(PREFIX + TAIL.replace("tMFJ|tSingle|", "tSingle|tMFJ|"))}, 'filing and California identity'),
            ({('Market_Paths', 'BB3'): record_formula(PREFIX.replace("n1.", "n2.") + TAIL)}, 'filing and California identity'),
            ({('Market_Paths', 'BB3'): record_formula(PREFIX.replace('financial|', '') + TAIL)}, 'incomplete'),
        )
        for edits, diagnostic in cases:
            with self.subTest(edits=edits), TemporaryDirectory() as directory:
                app = self.open_fixture(Path(directory), edits)
                with self.assertRaisesRegex(VBARuntimeError, diagnostic):
                    app.run('ExerciseFilingPolicy')

    def test_v3_composition_rechecks_before_publish_and_preserves_old_batch(self) -> None:
        """Confirm both boundaries and retain batch metadata on raw rejection."""
        source = filing_policy_runner_source(SOURCE.read_text(encoding='ascii'))
        run = source.split('Public Sub RunMarketRisk()', 1)[1].split('End Sub', 1)[0]
        preflight = run.index('RequireFilingRiskContext')
        self.assertLess(preflight, run.index('runBegan = True'))
        recheck = run.index('RequireFilingRiskContext', preflight + 1)
        self.assertLess(run.index('selectorRestored = True'), recheck)
        self.assertLess(recheck, run.index('publishing = True'))
        with TemporaryDirectory() as directory:
            app = self.open_fixture(Path(directory), {('Inputs', 'D137'): 'single'})
            app.run('RunMarketRisk')
            self.assertIn('Joint or Single', app.interpreter.dialogs[-1][1])
            self.assertEqual(app.evaluate('Worksheets("Risk_Data").Range("Z6").Value2'), 'complete')
            self.assertEqual(app.evaluate('Worksheets("Risk_Data").Range("Z8").Value2'), 'prior-record')
            self.assertEqual(app.evaluate('Worksheets("Risk_Trials").Range("B3").Value2'), 17)

    def test_v3_positive_case_and_cache_type_check(self) -> None:
        """Confirm text, blank and numeric typed identity records."""
        self.assertEqual(FilingRiskIdentity(1, 'Single', 'MFJ', 'Single', 2024, 2025).context_suffix, TAIL)
        with TemporaryDirectory() as directory:
            app = self.open_fixture(Path(directory), {})
            self.assertEqual(app.run('ExerciseFilingPolicy'), 'n1.00000000000000E+00|' + TAIL)
            with self.assertRaisesRegex(VBARuntimeError, 'effective filing value'):
                app.run('ExerciseFilingCacheMismatch')
            with self.assertRaisesRegex(VBARuntimeError, 'changed during the run'):
                app.run('ExerciseFilingChangedBeforePublication')
            blank_tail = 'tSingle|b|b|b|b|' + MARKERS
            edits = {('Inputs', f'D{row}'): None for row in range(138, 142)}
            edits['Inputs', 'B142'] = '=IF(AND(B138="",B139="",B140="",B141=""),"OK","Review")'
            edits['Market_Paths', 'BB3'] = record_formula(PREFIX + blank_tail)
            blank = self.open_fixture(Path(directory), edits)
            self.assertEqual(blank.run('ExerciseFilingPolicy'), 'n1.00000000000000E+00|' + blank_tail)

    def test_optional_runner_dispatches_v1_and_v2_without_filing_state(self) -> None:
        """Preserve the earlier policies and reject a filing tail under a v2 header."""
        for explicit in (False, True):
            with self.subTest(explicit=explicit), TemporaryDirectory() as directory:
                app = self.open_fixture(Path(directory), {}, book=make_state_fixture(explicit=explicit))
                self.assertEqual(app.run('ExerciseFilingPolicy'), '')
        with TemporaryDirectory() as directory:
            mixed = record_formula('native-risk-v2|n1|' + TAIL)
            app = self.open_fixture(Path(directory), {('Market_Paths', 'BB3'): mixed},
                                    book=make_state_fixture(explicit=True))
            with self.assertRaisesRegex(VBARuntimeError, 'older native risk schema'):
                app.run('ExerciseFilingPolicy')

    def test_v3_requires_history_through_the_longest_trial(self) -> None:
        """Require a separate batch formula even when the inspection history is ready."""
        for formula in (None, 'OK', '=AL5', '="OK"'):
            with self.subTest(formula=formula), TemporaryDirectory() as directory:
                app = self.open_fixture(Path(directory), {('Market_Paths', 'AL6'): formula})
                self.assertEqual(app.evaluate('Worksheets("Market_Paths").Range("AL5").Value2'), 'OK')
                with self.assertRaisesRegex(VBARuntimeError, 'full-batch Medicare'):
                    app.run('ExerciseFilingPolicy')
        with TemporaryDirectory() as directory:
            edits = {('Inputs', 'D141'): None, ('Market_Paths', 'BB3'): record_formula(
                PREFIX + TAIL.replace('n2.02500000000000E+03|', 'b|')),
                ('Market_Paths', 'AL6'): '=IF(AND(MAX(Inputs!$B$53,105)>=105,Inputs!B141=""),"Review opening-year return","OK")'}
            app = self.open_fixture(Path(directory), edits)
            self.assertEqual(app.evaluate('Worksheets("Market_Paths").Range("AL5").Value2'), 'OK')
            with self.assertRaisesRegex(VBARuntimeError, 'full-batch Medicare'):
                app.run('ExerciseFilingPolicy')
        with TemporaryDirectory() as directory:
            app = self.open_fixture(Path(directory), {})
            with self.assertRaisesRegex(VBARuntimeError, 'full-batch Medicare'):
                app.run('ExerciseFilingBatchHorizonBeforePublication')

    def test_no_existing_packager_admits_v3_or_partial_filing_layout(self) -> None:
        """Refuse controlled packaging with a complete or partially removed filing identity."""
        for marker in ('schema', 'Inputs!B142', 'Market_Paths!AL6'):
            for candidate in (False, True):
                with self.subTest(marker=marker, candidate=candidate), TemporaryDirectory() as directory:
                    book = make_state_fixture(explicit=marker != 'schema')
                    if '!' in marker:
                        sheet, address = marker.split('!', 1)
                        book[sheet][address] = '="OK"'
                    else:
                        book['Risk_Data']['Z2'] = 'retirement-risk-native-v3'
                    root = Path(directory)
                    source, destination = root / 'source.xlsx', root / 'candidate.xlsm'
                    book.save(source)
                    with self.assertRaisesRegex(ValueError, 'filing-profile workbook'):
                        package_macro(source, destination, state_policy_preflight=candidate)
                    self.assertFalse(destination.exists())
