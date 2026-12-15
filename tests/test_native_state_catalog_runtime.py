"""Verify the Texas workbook and case-specific saved results use one catalog."""

from contextlib import redirect_stderr
from io import StringIO
import unittest

import model_plan
import native_capture
import package_macro
import state_catalog
from filing_risk_identity import FilingRiskIdentity
from risk_engine.scenario import (
    ScenarioError, _state_runtime_policy, validate_state_catalog_layout, validate_state_filing_layout,
    workbook_has_state_catalog,
)
import state_filing
from state_policy import TEXAS_POLICY
from test_native_texas_annual_preview import preview


class StateCatalogRuntimeTests(unittest.TestCase):
    def test_runtime_is_distinct_from_the_preview_and_other_writers(self) -> None:
        """Choose exactly one worksheet format at authoring time."""
        paths = ['baseline.xlsx', 'plan.json']
        runtime = '--test-state-catalog-runtime'
        self.assertTrue(model_plan._arguments([runtime, *paths]).test_state_catalog_runtime)
        for existing in ('--test-texas-annual-preview', '--test-state-filing-runtime',
                         '--test-single-native-candidate'):
            with self.subTest(existing=existing), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                model_plan._arguments([runtime, existing, *paths])

    def test_ordered_catalog_uses_an_explicit_writer_and_the_v6_runner(self) -> None:
        """Keep layout selection separate from the catalog and legacy receipts."""
        paths = ['baseline.xlsx', 'plan.json']
        ordered = '--test-ordered-state-catalog-runtime'
        with redirect_stderr(StringIO()):
            self.assertTrue(model_plan._arguments([ordered, *paths]).test_ordered_state_catalog_runtime)
            with self.assertRaises(SystemExit):
                model_plan._arguments([ordered, '--test-state-catalog-runtime', *paths])
        source = package_macro._runner_source(False, None, state_catalog_preflight=True, ordered=True)
        self.assertIn('"retirement-risk-native-v6"', source)
        self.assertIn('Private Function OrderedEntry(', source)
        self.assertIn('Choose scenario 1, 2 or 3 on Plan Inputs.', source)

    def test_catalog_context_uses_ordered_literal_references(self) -> None:
        """Bind the selected policy and all catalog versions without changing v5."""
        cells = []
        native_capture.write_context(
            lambda address, value, style: cells.append((address, value)),
            lambda address: None, with_state_policy=True, with_state_filing_runtime=True,
            with_state_catalog=True,
        )
        written = dict(cells)
        self.assertTrue(written['BB3'].startswith('="native-risk-v6|"&BD5&'))
        labels = [value for address, value in cells if address.startswith('BA')]
        self.assertEqual(labels[-15:-1], [
            'State policy catalog', 'State policy count',
            *(f'State {kind} {code}' for code in ('CA', 'FL', 'TX', 'KS', 'OR', 'MO') for kind in ('code', 'policy')),
        ])
        # Every state's code and version come from the shared state tax table's header and version row.
        references = [value for address, value in cells if address.startswith('BB') and 'Tax_Tables!' in value][-12:]
        self.assertEqual(references[:4], ['=IF(ISBLANK(Tax_Tables!$B$282),"",Tax_Tables!$B$282)',
                                          '=IF(ISBLANK(Tax_Tables!$B$283),"",Tax_Tables!$B$283)',
                                          '=IF(ISBLANK(Tax_Tables!$C$282),"",Tax_Tables!$C$282)',
                                          '=IF(ISBLANK(Tax_Tables!$C$283),"",Tax_Tables!$C$283)'])
        identity = FilingRiskIdentity(1, 'Single', None, None, None, None)
        self.assertEqual(identity.state_catalog_context_suffix('TX'),
                         'tSingle|b|b|b|b|tworkbook-filing-profile-v2|'
                         'tTX|tworkbook-state-policy-v3|tstate-policy-catalog-table-v1|n6.00000000000000E+00|'
                         'tCA|tca-individual-v2|tFL|tfl-individual-v1|tTX|ttx-individual-v1|'
                         'tKS|tks-individual-v1|tOR|tor-individual-v1|tMO|tmo-individual-v1|')
        for code in ('KS', 'OR', 'MO'):
            self.assertIn(f't{code}|tworkbook-state-policy-v3|', identity.state_catalog_context_suffix(code))
        for unknown in ('NV', 'ks', ''):
            with self.subTest(unknown=unknown), self.assertRaisesRegex(ValueError, 'state'):
                identity.state_catalog_context_suffix(unknown)
        self.assertEqual(state_catalog.NATIVE_SCHEMA, 'retirement-risk-native-v6')

    def test_runtime_rejects_stale_state_and_changed_policy(self) -> None:
        """Require the selected state, allowed filing facts and exact catalog in both views."""
        raw, saved = preview('TX', 'Single')
        market, cached_market = raw['Market_Paths'], saved['Market_Paths']
        for book in (raw, saved):
            book['Risk_Data']['Z2'] = state_catalog.NATIVE_SCHEMA
        market['AL3'] = state_filing.BATCH_STATUS_FORMULA
        market['BB3'] = '="native-risk-v6|"&BD5&BD6'
        for address in ('AL3', 'AL4', 'AL5', 'AL6'):
            cached_market[address] = 'OK'
        saved['Inputs']['B137'] = 'Single'
        for row in range(138, 142):
            saved['Inputs'][f'B{row}'] = None
        identity = FilingRiskIdentity(1, 'Single', None, None, None, None)
        current = ('native-risk-v6|n1.00000000000000E+00|tOther input|'
                   + identity.state_catalog_context_suffix('TX'))
        cached_market['BB3'] = current

        self.assertIs(validate_state_catalog_layout(raw), TEXAS_POLICY)
        for policy in state_catalog.POLICIES:
            other, _ = preview(policy.jurisdiction, 'Single')
            other['Risk_Data']['Z2'] = state_catalog.NATIVE_SCHEMA
            other['Market_Paths']['AL3'] = state_filing.BATCH_STATUS_FORMULA
            other['Market_Paths']['BB3'] = '="native-risk-v6|"&BD5&BD6'
            with self.subTest(state=policy.jurisdiction):
                self.assertIs(validate_state_catalog_layout(other), policy)
        refused, _ = preview('NV', 'Single')
        refused['Risk_Data']['Z2'] = state_catalog.NATIVE_SCHEMA
        refused['Market_Paths']['AL3'] = state_filing.BATCH_STATUS_FORMULA
        with self.assertRaisesRegex(ScenarioError, 'Inputs!D136'):
            validate_state_catalog_layout(refused)
        with self.assertRaises(ScenarioError):
            validate_state_filing_layout(raw)
        self.assertIs(_state_runtime_policy(raw, saved, native_market=True, with_state_filing=True,
                                            with_state_catalog=True), TEXAS_POLICY)
        for record in (current.replace('tTX|tworkbook', 'tFL|tworkbook'),
                       current.replace('ttx-individual-v1|', 'ttx-individual-v2|')):
            cached_market['BB3'] = record
            with self.subTest(record=record), self.assertRaisesRegex(ScenarioError, '!BB3'):
                _state_runtime_policy(raw, saved, native_market=True, with_state_filing=True, with_state_catalog=True)
        cached_market['BB3'] = current
        saved['Tax_Tables']['B271'] = 2
        with self.assertRaisesRegex(ScenarioError, '!B271'):
            _state_runtime_policy(raw, saved, native_market=True, with_state_filing=True, with_state_catalog=True)

    def test_context_marker_cannot_fall_through_to_an_earlier_layout(self) -> None:
        """Keep the distinct format guard if the tax table and schema label were removed."""
        raw, _ = preview('FL', 'Joint')
        raw['Risk_Data']['Z2'] = state_filing.NATIVE_SCHEMA
        raw['Market_Paths']['AL3'] = state_filing.BATCH_STATUS_FORMULA
        raw['Market_Paths']['BB3'] = '="native-risk-v6|"&BD5'
        raw['Tax_Tables']['B266'] = 'workbook-state-policy-v2'
        for coordinate, _ in state_catalog.MARKERS:
            raw['Tax_Tables'][coordinate] = None
        self.assertTrue(workbook_has_state_catalog(raw))
        with self.assertRaises(ScenarioError):
            validate_state_filing_layout(raw)


if __name__ == '__main__':
    unittest.main()
