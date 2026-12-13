"""Preserve earlier runners and bind the Texas package to its own preflight."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook

from package_macro import SOURCE, _runner_source, package_macro
import state_catalog
from state_policy_runner import state_policy_runner_source
from state_policy import CALIFORNIA_POLICY_V1, runner_for


class StateCatalogPreflightTests(unittest.TestCase):
    def test_v6_validates_catalog_and_typed_identity_before_writing(self) -> None:
        """Require exact state literals, selected identity and effective loss."""
        code = state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_state_catalog=True)
        self.assertEqual(code, _runner_source(False, None, state_catalog_preflight=True))
        self.assertIn(f'STATE_NATIVE_SCHEMA As String = "{state_catalog.NATIVE_SCHEMA}"', code)
        self.assertIn(f'FILING_NATIVE_CONTEXT As String = "{state_catalog.NATIVE_CONTEXT}"', code)
        self.assertNotIn('STATE_TEXAS_JURISDICTION', code)
        self.assertIn('STATE_CATALOG_COUNT As Long = 6', code)
        self.assertIn('STATE_CATALOG_HEAD As String = "tstate-policy-catalog-table-v1|n6.00000000000000E+00|"', code)
        policy = code.split('Private Function ReadWorkbookStatePolicy', 1)[1].split('End Function', 1)[0]
        self.assertIn('RequireStateCatalog tables', policy)
        self.assertIn('If .HasFormula Then RaiseRunError "Choose a state listed on Tax_Tables row 282 as a literal '
                      'state on Inputs."', policy)
        self.assertIn('If Not TableState(tables, jurisdiction) Then', policy)
        checks = code.split('Private Sub RequireStateCatalog', 1)[1].split('End Sub', 1)[0]
        for address in ('A270', 'B270', 'A271', 'A272', 'B272'):
            self.assertIn(f'RequireStateLiteral tables.Range("{address}")', checks)
        self.assertIn('With tables.Range("B271")', checks)
        self.assertIn('.HasFormula Or Not IsNumericInput(.Value2)', checks)
        self.assertIn('CDbl(.Value2) <> STATE_CATALOG_COUNT', checks)
        self.assertIn('RequireText tables.Range("B272").Value2, states, STATE_CATALOG_ERROR', checks)
        self.assertIn('If Not SameStateText(jurisdiction, STATE_JURISDICTION) Then', code)
        self.assertEqual(code.count('StateCatalogSuffix(book.Worksheets("Tax_Tables"), jurisdiction)'), 2)
        run = code.split('Public Sub RunMarketRisk()', 1)[1].split('RunFailed:', 1)[0]
        self.assertLess(run.index('ReadWorkbookStatePolicy(book)'), run.index('Application.Calculation = xlCalculationManual'))
        self.assertLess(run.index('RequireStatePolicyContext book, jurisdiction, context'),
                        run.index('PrepareProtection trials'))
        self.assertLess(run.index('RequireFilingRiskContext book, filingIdentity, jurisdiction, AssumptionRecord(book)'),
                        run.index('oldBatch = trialResults.Value2'))

    def test_all_earlier_runner_sources_are_byte_for_byte_unchanged(self) -> None:
        """Pin the five generated sources from before the catalog was added."""
        for mode, expected in (
            (None, '2bc80997e1673cfb399ba93ed6197ed1997490e1705619a54a5c1afba0c7bfbf'),
            ('state_policy_preflight', '38f352a4dfd467a63fc71541299005ad84de39b5e19fd7bf059232446855f9ea'),
            ('filing_candidate', 'a5b9189ce507a3e4447c139963a9bc4252391c15dbedf6ab0dd6c1c3fec14448'),
            ('multi_state_preflight', '79777fa5972bb8cdcce6dd85d88c925689aa28288349e5854bcd7096594eaaaf'),
            ('state_filing_preflight', 'e1d84def9338147acc4af7ac283168dba6cfb43f2652634392a9810db1afa8f3'),
        ):
            with self.subTest(mode=mode):
                args = {} if mode in (None, 'state_policy_preflight') else {mode: True}
                code = _runner_source(mode == 'state_policy_preflight', None, **args)
                # Pinned when California was ca-individual-v1; only that literal has moved since. The multi-state
                # sources now keep the placeholder funding refresh rows; packaging fits them to the workbook's bank.
                # The state step columns widened the per-year solver range from A:AO to A:AR, and the year's state
                # amounts made it A:AS after a CC:CD calculation, with a blank check of CD in inactive years.
                # ComparePaths then ranked ending balances in whole cents (EndingCents).
                # A primary capture then rechecked its unpaid chain (UnpaidChainAgree), and each later year
                # ended with a projection and checks calculation after its final cash calculation.
                # Ranked funding paths then checked the unpaid chain and their outstanding tax and spending too.
                self.assertEqual(sha256(runner_for(code, CALIFORNIA_POLICY_V1).encode('ascii')).hexdigest(), expected)

    def test_package_requires_dedicated_flag_and_raw_pairing(self) -> None:
        """Keep v6 out of older routes and validate v6 raw formulas before creating output."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'fixture.xlsx', root / 'fixture.xlsm'
            with patch('package_macro.verify_pairing', side_effect=ValueError('pairing was reached')) as verify:
                book = Workbook()
                results = book.create_sheet('Risk_Data')
                results['Z2'] = state_catalog.NATIVE_SCHEMA
                book.save(source)
                with self.assertRaisesRegex(ValueError, 'pairing was reached'):
                    package_macro(source, target, state_catalog_preflight=True)
                verify.assert_called_once_with(source, with_state_catalog=True)
                self.assertFalse(target.exists())

            for flags in ({}, {'state_policy_preflight': True}, {'filing_candidate': True},
                          {'multi_state_preflight': True}, {'state_filing_preflight': True},
                          {'test_runner_source': 'Option Explicit'}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    package_macro(source, target, **flags)
                self.assertFalse(target.exists())
            for schema in (state_catalog.PREVIEW_SCHEMA, 'retirement-risk-native-v5'):
                results['Z2'] = schema
                book.save(source)
                with self.subTest(schema=schema), self.assertRaisesRegex(ValueError, 'native v6 workbook'):
                    package_macro(source, target, state_catalog_preflight=True)
                self.assertFalse(target.exists())
            book.close()

    def test_catalog_source_refuses_other_modes(self) -> None:
        """Reject use of another preflight or test source with the catalog."""
        for mode in ('filing_candidate', 'multi_state_preflight', 'state_filing_preflight'):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                _runner_source(False, None, state_catalog_preflight=True, **{mode: True})
        for state, source in ((True, None), (False, 'Option Explicit')):
            with self.subTest(state=state, source=source), self.assertRaises(ValueError):
                _runner_source(state, source, state_catalog_preflight=True)
