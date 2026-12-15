"""Verify the native filing identity against the saved workbook contract."""

import unittest

from filing_risk_identity import (
    FILING_CONTEXT_REFS, FILING_NATIVE_CONTEXT, FILING_NATIVE_SCHEMA, FILING_SELECTOR_FORMULAS,
    WORKBOOK_FILING_SCHEMA, WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL,
    WORKBOOK_FILING_SCHEMA_LABEL_CELL, has_filing_layout_markers, read_selected_filing_identity,
    validate_native_filing_context,
)


LEGACY_SCHEMA = 'retirement-risk-native-v1'
STATE_SCHEMA = 'retirement-risk-native-v2'
STATE_TAIL = 'tCA|tworkbook-state-policy-v1|tca-individual-v2|'
V3_TAIL = (
    'tSingle|tMFJ|tSingle|n2.02500000000000E+03|n2.02600000000000E+03|'
    'tworkbook-filing-profile-v1|' + STATE_TAIL
)
V3_BODY = 'n2.00000000000000E+00|n1.50000000000000E+05|'


class NativeFilingRiskIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        """Use one active scenario with two different historical returns."""
        self.raw = {
            'B4': 2, 'E137': 'Single', 'E138': 'MFJ', 'E139': 'Single', 'E140': 2025, 'E141': 2026,
            'D137': 'Joint', 'F137': 'Joint',
            'B137': '=INDEX($D$137:$F$137,1,$B$4)',
            **{f'B{row}': f'=IF(ISBLANK(INDEX($D${row}:$F${row},1,$B$4)),"",INDEX($D${row}:$F${row},1,$B$4))'
               for row in range(138, 142)},
        }
        self.cached = {'B4': 2.0, 'B137': 'Single', 'B138': 'MFJ', 'B139': 'Single', 'B140': 2025.0, 'B141': 2026.0}
        self.tables = {'A268': 'Household filing workbook schema', 'B268': 'workbook-filing-profile-v1'}

    def test_active_selector_and_context_layout_match_the_authored_workbook(self) -> None:
        """Keep Excel references and text serialization in one stable order."""
        self.assertEqual(dict(FILING_SELECTOR_FORMULAS), {row: self.raw[f'B{row}'] for row in range(137, 142)})
        self.assertEqual([reference for _, reference in FILING_CONTEXT_REFS], [
            'Inputs!$B$137', 'Inputs!$B$138', 'Inputs!$B$139', 'Inputs!$B$140', 'Inputs!$B$141', 'Tax_Tables!$B$268',
        ])
        self.assertEqual(FILING_NATIVE_SCHEMA, 'retirement-risk-native-v3')
        self.assertEqual(FILING_NATIVE_CONTEXT, 'native-risk-v3|')
        self.assertEqual(WORKBOOK_FILING_SCHEMA, self.tables['B268'])
        self.assertEqual(WORKBOOK_FILING_SCHEMA_CELL, 'B268')
        self.assertEqual(WORKBOOK_FILING_SCHEMA_LABEL, self.tables['A268'])
        self.assertEqual(WORKBOOK_FILING_SCHEMA_LABEL_CELL, 'A268')

        identity = read_selected_filing_identity(self.raw, self.cached)
        self.assertEqual(identity.selected, 2)
        self.assertEqual(identity.context_suffix, V3_TAIL)
        validate_native_filing_context(
            FILING_NATIVE_SCHEMA, FILING_NATIVE_CONTEXT + V3_BODY + V3_TAIL,
            raw_tables=self.tables, filing_identity=identity,
        )

    def test_typed_blanks_are_distinct_from_zero_or_status_default(self) -> None:
        """Only core decides whether an absent historical return is needed."""
        raw = {**self.raw, 'E138': None, 'E139': '', 'E140': None, 'E141': ''}
        cached = {**self.cached, 'B138': '', 'B139': None, 'B140': '', 'B141': None}
        identity = read_selected_filing_identity(raw, cached)
        self.assertEqual(identity.context_suffix, 'tSingle|b|b|b|b|tworkbook-filing-profile-v1|' + STATE_TAIL)
        with self.assertRaisesRegex(ValueError, 'Inputs!B140'):
            read_selected_filing_identity(raw, {**cached, 'B140': 0})

    def test_reject_literal_or_cached_facts_that_do_not_match_the_active_scenario(self) -> None:
        """Reject case changes, a spoofed selector, and stale cached years."""
        for raw_changes, cached_changes, detail in (
            ({'B4': True}, {}, 'Inputs!B4'),
            ({'B4': '=2'}, {}, 'Inputs!B4'),
            ({}, {'B4': 1}, 'Inputs!B4'),
            ({'E137': 'single'}, {}, 'Inputs!E137'),
            ({'E138': '="MFJ"'}, {}, 'Inputs!E138'),
            ({'E140': '2025'}, {}, 'Inputs!E140'),
            ({'E141': 2026.5}, {}, 'Inputs!E141'),
            ({'E141': float('nan')}, {}, 'Inputs!E141'),
            ({'B137': '="Single"'}, {}, 'Inputs!B137'),
            ({'B139': '="Single"'}, {}, 'Inputs!B139'),
            ({}, {'B138': 'Single'}, 'Inputs!B138'),
            ({}, {'B140': 2024}, 'Inputs!B140'),
            ({}, {'B141': '2026'}, 'Inputs!B141'),
        ):
            with self.subTest(detail=detail), self.assertRaisesRegex(ValueError, detail):
                read_selected_filing_identity({**self.raw, **raw_changes}, {**self.cached, **cached_changes})

    def test_inactive_changes_do_not_bind_the_selected_identity(self) -> None:
        """Bind only the active scenario's literal values and saved result."""
        original = read_selected_filing_identity(self.raw, self.cached)
        changed = {**self.raw, 'D137': 'Single', 'D138': 'Single', 'F139': 'MFJ', 'F140': 2027}
        self.assertEqual(read_selected_filing_identity(changed, self.cached), original)

    def test_legacy_contexts_keep_their_original_format(self) -> None:
        """Continue accepting recognized v1 and v2 records with no filing markers."""
        validate_native_filing_context(LEGACY_SCHEMA, 'native-risk-v1|n1|', raw_tables={})
        validate_native_filing_context(STATE_SCHEMA, 'native-risk-v2|n1|' + STATE_TAIL, raw_tables={})
        with self.assertRaisesRegex(ValueError, 'California'):
            validate_native_filing_context(STATE_SCHEMA, 'native-risk-v2|n1|', raw_tables={})

    def test_reject_wrong_schema_downgrade_or_partial_layout(self) -> None:
        """The marker, selected identity, and v3 header have to agree."""
        identity = read_selected_filing_identity(self.raw, self.cached)
        v3_record = FILING_NATIVE_CONTEXT + V3_BODY + V3_TAIL
        for schema, context, raw_tables, filing, layout, detail in (
            (FILING_NATIVE_SCHEMA, v3_record, {}, identity, True, 'Tax_Tables!A268'),
            (FILING_NATIVE_SCHEMA, v3_record, {'A268': self.tables['A268']}, identity, True, 'Tax_Tables!B268'),
            (FILING_NATIVE_SCHEMA, v3_record, {**self.tables, 'B268': '="workbook-filing-profile-v1"'}, identity, True, 'Tax_Tables!B268'),
            (FILING_NATIVE_SCHEMA, v3_record, self.tables, None, True, 'selected filing'),
            (FILING_NATIVE_SCHEMA, 'native-risk-v2|n1|' + STATE_TAIL, self.tables, identity, True, 'version'),
            (STATE_SCHEMA, 'native-risk-v2|n1|' + STATE_TAIL, self.tables, None, False, 'older'),
            (LEGACY_SCHEMA, 'native-risk-v1|n1|', {}, None, True, 'older'),
            (STATE_SCHEMA, 'native-risk-v2|' + V3_BODY + V3_TAIL, {}, None, False, 'older'),
            (LEGACY_SCHEMA, 'native-risk-v1|n1|' + STATE_TAIL, {}, None, False, 'California'),
            ('retirement-risk-native-v4', v3_record, self.tables, identity, True, 'schema'),
        ):
            with self.subTest(schema=schema, detail=detail), self.assertRaisesRegex(ValueError, detail):
                validate_native_filing_context(
                    schema, context, raw_tables=raw_tables, filing_identity=filing, filing_layout_present=layout,
                )

    def test_reject_mismatched_order_selected_scenario_and_record_length(self) -> None:
        """Check exact status order, year rendering, and trailing CA identity."""
        identity = read_selected_filing_identity(self.raw, self.cached)
        for body, tail in (
            ('n1.00000000000000E+00|', V3_TAIL),
            (V3_BODY, V3_TAIL.replace('tMFJ|tSingle|', 'tSingle|tMFJ|')),
            (V3_BODY, V3_TAIL.replace('tMFJ|', 'tmfj|')),
            (V3_BODY, V3_TAIL.replace('2.02500000000000E+03', '2.025E+03')),
            (V3_BODY, V3_TAIL.replace('tCA|', 'tNV|')),
            (V3_BODY, V3_TAIL + 'b|'),
            (V3_BODY + 'n' * 32767, V3_TAIL),
        ):
            with self.subTest(body=body[:25], tail=tail), self.assertRaises(ValueError):
                validate_native_filing_context(
                    FILING_NATIVE_SCHEMA, FILING_NATIVE_CONTEXT + body + tail,
                    raw_tables=self.tables, filing_identity=identity,
                )

    def test_partial_filing_layout_counts_as_a_marker(self) -> None:
        """Detect partial removals before identifying any legacy workbook."""
        self.assertFalse(has_filing_layout_markers({'B4': 1}, {'B266': 'workbook-state-policy-v1'}))
        self.assertTrue(has_filing_layout_markers({'D139': 'Single'}, {}))
        self.assertTrue(has_filing_layout_markers({'B142': '="OK"'}, {}))
        self.assertTrue(has_filing_layout_markers({}, {'B268': '="workbook-filing-profile-v1"'}))
        self.assertTrue(has_filing_layout_markers({}, {}, projection_header='Household profile'))
