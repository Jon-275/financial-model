"""Check the multi-state runner guard without opening desktop Excel."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from pyopenvba.apps.excel import ExcelApplication
from pyopenvba.exceptions import VBARuntimeError

from package_macro import SOURCE
from state_policy import WORKBOOK_STATE_POLICY_SELECTOR_FORMULA
from formula_sources import SourceBank
from state_policy_runner import state_policy_runner_source, with_source_bank


_EXERCISE = '''
Public Function ExerciseMultiState() As String
    Dim jurisdiction As String
    jurisdiction = ReadWorkbookStatePolicy(ThisWorkbook)
    RecalculateStateSelection ThisWorkbook, jurisdiction
    RequireStatePolicyContext ThisWorkbook, jurisdiction, AssumptionRecord(ThisWorkbook)
    ExerciseMultiState = jurisdiction
End Function
'''


def _fixture(state: str) -> Workbook:
    """Create the required layout and a sentinel for the prior batch."""
    workbook = Workbook()
    inputs = workbook.active
    inputs.title = 'Inputs'
    inputs['A136'], inputs['D136'], inputs['B4'] = 'State tax jurisdiction', state, 1
    inputs['B136'] = '=' + WORKBOOK_STATE_POLICY_SELECTOR_FORMULA
    inputs['B129'] = '="OK"'
    tables = workbook.create_sheet('Tax_Tables')
    tables['A266'], tables['B266'] = 'State tax workbook schema', 'workbook-state-policy-v2'
    tables['A267'], tables['B267'] = 'California state tax policy version', 'ca-individual-v2'
    tables['A269'], tables['B269'] = 'Florida state tax policy version', 'fl-individual-v1'
    risk = workbook.create_sheet('Risk_Data')
    risk['Z2'], risk['Z4'], risk['Z6'], risk['Z8'] = 'retirement-risk-native-v4', 'Excel 1.0', 'complete', 'prior'
    workbook.create_sheet('Risk_Trials')['B3'] = 17
    market = workbook.create_sheet('Market_Paths')
    market['AL3'] = '=Inputs!B129'
    market['BB3'] = ('="native-risk-v4|n1|t"&Inputs!B136&'
                     '"|tworkbook-state-policy-v2|tca-individual-v2|tfl-individual-v1|"')
    return workbook


class MultiStateRunnerTests(unittest.TestCase):
    def test_calculates_trial_state_before_the_other_trial_inputs(self) -> None:
        """Load the cloned jurisdiction before pricing any state-dependent ledger rows."""
        base = SOURCE.read_text(encoding='ascii')
        explicit = state_policy_runner_source(base, with_multi_state_runtime=True)
        annual = explicit.split('Private Sub RecalculateTrialYears(', 1)[1].split('End Sub', 1)[0]
        ordered = '    inputs.Range("B136").Calculate\n    inputs.Range("B4:C133").Calculate\n'
        self.assertEqual(annual.count(ordered), 1)
        self.assertNotIn(ordered, state_policy_runner_source(base))

    def test_leaves_the_funding_source_refresh_to_the_workbook_bank(self) -> None:
        """Keep the per-year refresh anchors so packaging fits them to the written source bank."""
        base = SOURCE.read_text(encoding='ascii')
        for source in (state_policy_runner_source(base, with_multi_state_runtime=True), state_policy_runner_source(base)):
            fitted = with_source_bank(source, SourceBank(300, 301, 37))
            self.assertEqual(fitted.count('solver.Range("BE2:BE300").Calculate'), 2)
            self.assertIn('firstSourceRow = 301 + (yearRow - 7) * 37', fitted)
            self.assertIn('(firstSourceRow + 36)).Calculate', fitted)

    def test_policy_is_validated_before_state_or_publication_writes(self) -> None:
        """Require admission first and reread policy just before capture publication."""
        source = state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_multi_state_runtime=True)
        run = source.split('Public Sub RunMarketRisk()', 1)[1].split('End Sub', 1)[0]
        markers = (
            'jurisdiction = ReadWorkbookStatePolicy(book)',
            'RecalculateStateSelection book, jurisdiction',
            'RequireStatePolicyContext book, jurisdiction, context',
            'results.Range("Z6").Value2 = "running"',
            'selector.Value2 = 0',
            'selectorRestored = True',
            'RequireText ReadWorkbookStatePolicy(book), jurisdiction',
            'RequireText AssumptionRecord(book), context',
            'publishing = True',
        )
        positions = [run.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))

    def _exercise(self, state: str, edits: dict[tuple[str, str], str], *, error: str = '') -> None:
        """Run the compiled guard and check that it did not touch saved results."""
        workbook = _fixture(state)
        for (sheet, address), value in edits.items():
            workbook[sheet][address] = value
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'multi-state.xlsx'
            workbook.save(path)
            app = ExcelApplication.open(path, with_vba=False)
            source = state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_multi_state_runtime=True)
            app.add_module(source + _EXERCISE, name='MarketRiskRunner')
            if error:
                with self.assertRaisesRegex(VBARuntimeError, error):
                    app.run('ExerciseMultiState')
            else:
                self.assertEqual(app.run('ExerciseMultiState'), state)
            self.assertEqual(app.evaluate('Worksheets("Risk_Data").Range("Z6").Value2'), 'complete')
            self.assertEqual(app.evaluate('Worksheets("Risk_Data").Range("Z8").Value2'), 'prior')
            self.assertEqual(app.evaluate('Worksheets("Risk_Trials").Range("B3").Value2'), 17)

    def test_canonical_states_are_admitted(self) -> None:
        """Read the current policy consistently in both states."""
        for state in ('CA', 'FL'):
            with self.subTest(state=state):
                self._exercise(state, {})

    def test_tampered_state_inputs_preserve_prior_metadata(self) -> None:
        """Reject invalid state, formulas and mismatched assumption records before any writes."""
        for sheet, address, value, error in (
            ('Inputs', 'D136', 'fl', 'literal state'),
            ('Inputs', 'D136', '="FL"', 'literal state'),
            ('Inputs', 'B136', '="FL"', 'selector formula is incompatible'),
            ('Risk_Data', 'Z2', 'retirement-risk-native-v2', 'same release'),
            ('Tax_Tables', 'B269', '="fl-individual-v1"', 'Florida state tax policy version'),
            ('Market_Paths', 'AL3', 'OK', 'market validation formula'),
            ('Market_Paths', 'BB3', '="native-risk-v4|n1|tCA|tworkbook-state-policy-v2|tca-individual-v2|tfl-individual-v1|"',
             'assumption record state policy'),
        ):
            with self.subTest(sheet=sheet, address=address):
                self._exercise('FL', {(sheet, address): value}, error=error)


if __name__ == '__main__':
    unittest.main()
