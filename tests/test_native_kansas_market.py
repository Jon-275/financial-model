"""Check the separate Kansas market candidate and policy transaction."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from kansas_native_acceptance import CASES, check_inputs
from risk_engine.scenario import ScenarioError, load_scenario, load_state_runtime_scenario
from test_risk_kansas_standard_stresses import ALLOCATION, SETTINGS, dated
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook

from model_plan import _arguments
from package_macro import _runner_source, package_macro, verify_project


class KansasMarketRunnerTests(unittest.TestCase):
    def test_candidate_flags_are_exclusive(self) -> None:
        """Keep the native candidate out of the inspection preview and other modes."""
        paths = ['template.xlsx', 'plan.json']
        flag = '--test-kansas-native-market'
        self.assertTrue(_arguments([flag, *paths]).test_kansas_native_market)
        self.assertFalse(_arguments(paths).test_kansas_native_market)
        for other in ('--test-kansas-standard-stresses', '--test-oregon-native-market', '--test-single-native-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([flag, other, *paths])
        for other in ('oregon_market_preflight', 'state_filing_preflight', 'state_catalog_preflight'):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, 'Kansas'):
                _runner_source(False, None, kansas_market_preflight=True, **{other: True})

    def test_fiscal_receipt_is_part_of_every_transaction_boundary(self) -> None:
        """Verify preflight, capture, reuse, save and roll-back order in the exact VBA."""
        source = _runner_source(False, None, kansas_market_preflight=True)

        def ordered(*steps: str) -> None:
            """Require each exact anchor to occur after the previous one."""
            remaining = source
            for step in steps:
                before, found, remaining = remaining.partition(step)
                self.assertTrue(found, f'Missing or out of order after {before[-80:]}: {step}')

        ordered('marketCheck =', 'context = AssumptionRecord(book)', 'BeginKansasReceipt book',
                'PrepareProtection trials', 'selector.Value2 = 0', 'RequireKansasReceipt book',
                'oldReceipt = savedReceipt.Value2', 'publishing = True', 'savedReceipt.Value2 = mKansasReceipt',
                '"KansasReceiptMatches"', 'completed = True', 'If publishing Then', 'RestoreResults(',
                'RestoreKansasReceipt(savedReceipt, oldReceipt)', 'RestoreProtection(receiptSheet')
        ordered('Private Function CaptureTrial', 'FinishTrialCalculation', 'RecalculateTrialYears book',
                'RequireKansasTrialYears book', 'source.Calculate', 'RequireKansasReceipt book')
        ordered('Private Sub RestoreInspection', 'Application.CalculateFull',
                'Private Sub UpdateInactiveFunding', ':BA" & lastRow', 'CountBlank(kansas)',
                'Private Sub RecalculateTrialYears', 'Application.CalculateFull', 'FinishTrialCalculation')
        self.assertNotIn('RecalculateTrialYears(ByVal book As Workbook, Optional ByVal restoringInspection As Boolean = False)\n    Dim market', source)
        self.assertIn('"retirement-risk-native-ks-v1"', source)
        self.assertIn('RequireText inputs.Range("B136").Value2, "KS"', source)


    @unittest.skipUnless(dated.SOFFICE, 'Calc is required for the Kansas desktop preflight workbook')
    def test_packaged_gate_separates_inspection_from_batch_and_rejects_tampering(self) -> None:
        """Build the real workbook and verify the longest stress is checked before publication."""
        source = dated.ROOT / 'workbook' / 'build-template.xlsx'
        with TemporaryDirectory() as directory:
            out = Path(directory)
            plan, author, workbook = (out / name for name in ('plan.json', 'author.xlsx', 'candidate.xlsx'))
            for tool, args in (('model_plan', ('--test-kansas-native-market', source, plan)),
                               ('author_model', (plan, author)), ('package_model', (source, plan, author, workbook))):
                result = run((executable, str(dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

            with self.assertRaisesRegex(ValueError, 'dedicated preflight'):
                package_macro(workbook, out / 'wrong-runner.xlsm')
            for address, substitute in (('Q9', 999), ('A121', 'Changed household tax facts')):
                altered = out / f'altered-{address}.xlsx'
                prepare_xlsx(workbook, altered, {'Kansas_Market_Receipt': {address: substitute}})
                with self.assertRaisesRegex(ValueError, f'altered fiscal receipt at Kansas_Market_Receipt!{address}'):
                    package_macro(altered, altered.with_suffix('.xlsm'), kansas_market_preflight=True)

            saved = out / 'saved'
            saved.mkdir()
            for name, expected in (
                ('single-2', ('OK', 'OK', 11, 1, 'missing')),
                ('joint-short-only', ('Check household ages through age 105.', 'OK', 4, 1, 'invalid')),
            ):
                with self.subTest(name=name):
                    inputs, selector = CASES[name]
                    draft = out / f'{name}.xlsx'
                    prepare_xlsx(workbook, draft, {'Inputs': inputs, 'Risk_Trials': {'B3': selector},
                                                  'Risk_Settings': SETTINGS, 'Asset_Allocation': ALLOCATION})
                    macro = draft.with_suffix('.xlsm')
                    package_macro(draft, macro, kansas_market_preflight=True)
                    verify_project(macro, kansas_market_preflight=True)
                    for reader in (load_scenario, load_state_runtime_scenario):
                        with self.assertRaisesRegex(ScenarioError, 'Kansas desktop qualification'):
                            reader(macro)
                    target = recalculate(draft, saved, out / (name + '-profile'), str(dated.SOFFICE), 360)
                    with Workbook(target) as cached:
                        check_inputs(cached, name)
                        observed = tuple(cached[sheet][cell].value for sheet, cell in (
                            ('Market_Paths', 'AL3'), ('Market_Paths', 'AL4'), ('Trial_Inputs', 'B70'),
                            ('Risk_Trials', 'C7'), ('Risk_Data', 'Z1'),
                        ))
                        self.assertEqual(observed, expected)
                        self.assertIs(cached['Kansas_Market_Receipt']['B5'].value, True)
                        self.assertIs(cached['Kansas_Market_Receipt']['B7'].value, False)
                        self.assertIn(cached['Trial_Funding_Calc']['BA1232'].value, ('', None))


if __name__ == '__main__':
    unittest.main()
