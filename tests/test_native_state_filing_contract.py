"""Protect the combined v5 assumption graph and native package dispatch."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from filing_native_candidate import CAPTURE_VALID_FORMULA
from filing_risk_identity import FilingRiskIdentity
from native_capture import CONTEXT, SIGNATURE, write_context
from native_funding_paths import DATA_SHEET, SIGNATURE as PATH_SIGNATURE
from native_results import VALID_CAPTURE_COUNT_FORMULA, _status
from package_macro import SOURCE, _runner_source, package_macro
from state_filing import FILING_SCHEMA, NATIVE_CONTEXT, NATIVE_SCHEMA, PREVIEW_MARKET_DISABLED
from state_policy_runner import _verify_state_filing_save_formulas, state_policy_runner_source


class StateFilingNativeContractTests(unittest.TestCase):
    def test_full_record_binds_effective_inputs_and_ordered_identity(self) -> None:
        """Use effective dormant amounts and append the same state and filing identity in both engines."""
        formulas = {}
        count = write_context(lambda address, value, _: formulas.update({address: value}), lambda _: None,
                              with_state_policy=True, with_state_filing_runtime=True)
        self.assertTrue(formulas['BB3'].startswith(f'="{NATIVE_CONTEXT}"&BD5'))
        self.assertEqual(formulas['BB5'], '=IF(ISBLANK(Inputs!B4),"",Inputs!B4)')
        by_label = {formulas[f'BA{row}']: formulas[f'BB{row}'] for row in range(5, count + 5)}
        self.assertIn('Inputs!$B$128', by_label['Selected input 128'])
        self.assertIn('IF(EXACT(Inputs!$B$137,"Single"),0,INDEX(', by_label['Selected input 9'])
        self.assertIn('INDEX(Inputs!D122:F122,1,Inputs!B4)', by_label['Selected input 122'])
        references = (
            'Inputs!$B$137', 'Inputs!$B$138', 'Inputs!$B$139', 'Inputs!$B$140', 'Inputs!$B$141',
            'Tax_Tables!$B$268', 'Inputs!$B$136', 'Tax_Tables!$B$266', 'Tax_Tables!$B$267', 'Tax_Tables!$B$269',
        )
        for row, reference in zip(range(count + 5 - len(references), count + 5), references, strict=True):
            self.assertEqual(formulas[f'BB{row}'], f'=IF(ISBLANK({reference}),"",{reference})')
        identity = FilingRiskIdentity(2, 'Single', 'MFJ', None, 2025, None)
        self.assertEqual(identity.state_filing_context_suffix('FL'),
                         f'tSingle|tMFJ|b|n2.02500000000000E+03|b|t{FILING_SCHEMA}|tFL|'
                         'tworkbook-state-policy-v2|tca-individual-v2|tfl-individual-v1|')

    def test_runner_checks_the_combined_identity_before_mutation_and_publish(self) -> None:
        """Match profile and state before enabling workbook mutations and before final writes."""
        baseline = SOURCE.read_text(encoding='ascii')
        code = state_policy_runner_source(baseline, with_state_filing_runtime=True)
        self.assertEqual(code, _runner_source(False, None, state_filing_preflight=True))
        self.assertIn(f'STATE_NATIVE_SCHEMA As String = "{NATIVE_SCHEMA}"', code)
        begin = code.split('Public Sub RunMarketRisk()', 1)[1].split('RunFailed:', 1)[0]
        self.assertLess(begin.index('ReadWorkbookFilingIdentity(book, False)'),
                        begin.index('Application.Calculation = xlCalculationManual'))
        self.assertLess(begin.index('RequireFilingRiskContext book, filingIdentity, jurisdiction, context'),
                        begin.index('PrepareProtection trials,'))
        self.assertLess(begin.index('RequireFilingRiskContext book, filingIdentity, jurisdiction, AssumptionRecord(book)'),
                        begin.index('oldBatch = trialResults.Value2'))
        setup = code.split('Private Sub RecalculateTrialYears(', 1)[1].split('For yearRow = 5', 1)[0]
        gates = ('market.Range("F3")', 'inputs.Range("B136:B141")', 'market.Range("AL5:AL6")',
                 'market.Range("AL4")', 'market.Range("A3:AL3")', 'inputs.Range("B4:C133")')
        self.assertEqual(sorted(gates, key=setup.index), list(gates))
        self.assertIn('projection.Range("A" & yearRow & ":CK" & yearRow)', code)
        self.assertIn('projection.Range("A" & firstUnused & ":CK130").Calculate', code)
        self.assertNotIn('RequireFilingRiskContext book', state_policy_runner_source(
            baseline, with_multi_state_runtime=True))

    def test_older_package_routes_reject_partial_v5_markers(self) -> None:
        """A v5 context or disabled preview cannot use a custom or state-only runner."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for number, (sheet, address, value) in enumerate((
                ('Risk_Data', 'Z2', NATIVE_SCHEMA),
                ('Tax_Tables', 'B268', FILING_SCHEMA),
                ('Market_Paths', 'AL3', PREVIEW_MARKET_DISABLED),
                ('Market_Paths', 'BB3', f'="{NATIVE_CONTEXT}"&BD5'),
            )):
                source = root / f'{number}.xlsx'
                workbook = Workbook()
                workbook.create_sheet(sheet)[address] = value
                workbook.save(source)
                workbook.close()
                for flags in ({}, {'multi_state_preflight': True},
                              {'test_runner_source': 'Option Explicit'}):
                    target = root / f'{number}.xlsm'
                    with self.subTest(sheet=sheet, address=address, flags=flags):
                        with self.assertRaisesRegex(ValueError, 'requires its dedicated preflight'):
                            package_macro(source, target, **flags)
                        self.assertFalse(target.exists())

    def test_capture_and_publication_checks_cannot_be_replaced(self) -> None:
        """Reject a forced current status or the preview-only capture guard."""
        book = Workbook()
        results, trials, paths = (book.create_sheet(name) for name in ('Risk_Data', 'Risk_Trials', DATA_SHEET))
        _status(lambda address, value, _: results.__setitem__(address, value))
        results['AB3'] = VALID_CAPTURE_COUNT_FORMULA
        trials['C7'], paths['C7'] = CAPTURE_VALID_FORMULA, '=Risk_Trials!$C$7'
        for sheet, trail in ((trials, SIGNATURE), (paths, PATH_SIGNATURE)):
            sheet['B7'] = sheet[f'{trail}7'] = f'={CONTEXT}'
        _verify_state_filing_save_formulas(book)
        for sheet, address, substitute in ((results, 'Z1', 'current'), (trials, 'C7', '=0')):
            old = sheet[address].value
            try:
                sheet[address] = substitute
                with self.assertRaisesRegex(ValueError, f'{sheet.title}!{address}'):
                    _verify_state_filing_save_formulas(book)
            finally:
                sheet[address] = old
        book.close()


if __name__ == '__main__':
    unittest.main()
