"""Pin generated v1/v2 worksheet formulas and verify the opt-in v3 record."""

from collections import defaultdict
import hashlib
import json
import unittest

from openpyxl import Workbook

from filing_risk_identity import FILING_CONTEXT_REFS, FILING_NATIVE_CONTEXT, FILING_NATIVE_SCHEMA
from filing_profile import MARKET_DISABLED_REASON
from irmaa_history import workbook_status_formula
import native_capture
import native_results
import native_risk


class WorksheetPlan:
    """Collect the workbook compiler's formulas, styles and named ranges."""

    def __init__(self) -> None:
        """Create an empty in-memory compiler target."""
        self.cells: dict[str, dict[str, object]] = defaultdict(dict)
        self.styles: dict[str, dict[str, str]] = defaultdict(dict)
        self.native_names: dict[str, dict[str, str]] = {}

    def put(self, sheet: str, address: str, value: object, style: str) -> None:
        """Capture the same fields written by the production workbook compiler."""
        self.cells[sheet][address] = value
        self.styles[sheet][address] = style

    def digest(self) -> str:
        """Fingerprint the generated cells, styles and names for this small fixture."""
        encoded = json.dumps((self.cells, self.styles, self.native_names),
                             sort_keys=True, ensure_ascii=True, separators=(',', ':'))
        return hashlib.sha256(encoded.encode('ascii')).hexdigest()


def fixture_baseline() -> Workbook:
    """Exercise a literal number, a formula, and excluded tax table text."""
    baseline = Workbook()
    tables = baseline.active
    tables.title = 'Tax_Tables'
    tables['A6'], tables['B6'], tables['C6'] = 'Ordinary income', 12400, '=B6*0.1'
    return baseline


class NativeFilingRiskWorksheetTests(unittest.TestCase):
    def setUp(self) -> None:
        """Create the same workbook baseline for each native record version."""
        self.baseline = fixture_baseline()
        self.addCleanup(self.baseline.close)

    def test_v1_and_v2_keep_the_pinned_previous_output(self) -> None:
        """Pin the complete compiler output without filing identity, including the spouse credit start age."""
        # The rank formulas compare ending balances in whole cents since the residue fix.
        previous = (
            (False, 'd7879893e883865a9ce244287eb28f7b21076874021dc2237afb1cc97e1cc6c0'),
            (True, '006387eff433d38b188c48d31b6065c1e185d720e011f4228ac5577fbf3a5c1a'),
        )
        for california, digest in previous:
            with self.subTest(california=california):
                plan = WorksheetPlan()
                native_capture.configure(plan, self.baseline, with_state_policy=california)
                native_results.configure(plan, with_state_policy=california)
                self.assertEqual(plan.digest(), digest)

                explicit_opt_out = WorksheetPlan()
                native_capture.configure(explicit_opt_out, self.baseline, with_state_policy=california,
                                         with_filing_identity=False)
                native_results.configure(explicit_opt_out, with_state_policy=california, with_filing_identity=False)
                self.assertEqual(explicit_opt_out.digest(), digest)

    def test_v3_adds_only_its_identity_drivers_and_literal_version(self) -> None:
        """Bind the selected filing facts before the unchanged California tail."""
        common = WorksheetPlan()
        native_capture.configure(common, self.baseline, with_state_policy=True)
        native_results.configure(common, with_state_policy=True)

        v3 = WorksheetPlan()
        native_capture.configure(v3, self.baseline, with_state_policy=True, with_filing_identity=True)
        native_results.configure(v3, with_state_policy=True, with_filing_identity=True)
        old_results = common.cells['Risk_Data']
        self.assertEqual(v3.cells['Risk_Data'], {**old_results, 'Z2': FILING_NATIVE_SCHEMA})
        self.assertEqual(common.cells['Risk_Trials'], v3.cells['Risk_Trials'])
        self.assertEqual(common.cells['Trial_Projection'], v3.cells['Trial_Projection'])
        self.assertEqual(common.styles['Risk_Data'], v3.styles['Risk_Data'])
        self.assertEqual(common.native_names, v3.native_names)

        old_context = common.cells['Market_Paths']
        new_context = v3.cells['Market_Paths']
        self.assertTrue(str(new_context['BB3']).startswith(f'="{FILING_NATIVE_CONTEXT}"&'))
        old_drivers = context_drivers(old_context)
        new_drivers = context_drivers(new_context)
        self.assertEqual(new_drivers, old_drivers[:-3] + [label for label, _ in FILING_CONTEXT_REFS] + old_drivers[-3:])
        for row, (_, reference) in enumerate(FILING_CONTEXT_REFS, 5 + len(old_drivers) - 3):
            self.assertEqual(new_context[f'BB{row}'], f'=IF(ISBLANK({reference}),"",{reference})')
            self.assertEqual(
                new_context[f'BC{row}'],
                f'=IF(ISNUMBER(BB{row}),"n"&TEXT(BB{row},"0.00000000000000E+00"),'
                f'IF(BB{row}="","b","t"&BB{row}))&"|"',
            )
        self.assertTrue(all('D137:F137' not in str(value) for value in new_context.values()))

    def test_v3_requires_explicit_state_policy_before_writing(self) -> None:
        """Refuse a mixed legacy filing authoring invocation without side effects."""
        capture = WorksheetPlan()
        with self.assertRaisesRegex(ValueError, 'California'):
            native_capture.configure(capture, self.baseline, with_filing_identity=True)
        self.assertFalse(capture.cells)
        results = WorksheetPlan()
        with self.assertRaisesRegex(ValueError, 'California'):
            native_results.configure(results, with_filing_identity=True)
        self.assertFalse(results.cells)

    def test_only_v3_authors_the_full_batch_history_formula(self) -> None:
        """Keep inspection history distinct and leave guarded batches disabled."""
        for filing_identity in (False, True):
            with self.subTest(filing_identity=filing_identity):
                plan = WorksheetPlan()
                native_risk._calendar_and_returns(plan, with_state_policy=True, with_single_native_profile=True,
                                                  with_irmaa_history=True, with_filing_identity=filing_identity)
                market = plan.cells['Market_Paths']
                self.assertEqual(market['AL3'], MARKET_DISABLED_REASON)
                self.assertEqual(market['AL5'], workbook_status_formula(end_age='$F$3', prefix='Inputs!'))
                if filing_identity:
                    self.assertEqual(market['AL6'],
                                     workbook_status_formula(end_age='MAX(Inputs!$B$53,105)', prefix='Inputs!'))
                else:
                    self.assertNotIn('AL6', market)

    def test_native_author_cannot_enable_v3_without_the_verify_only_guard(self) -> None:
        """Require the history and the inspection-only native trial call path."""
        for profile, history in ((False, True), (True, False)):
            with self.subTest(profile=profile, history=history):
                plan = WorksheetPlan()
                with self.assertRaisesRegex(ValueError, 'guarded California diagnostic'):
                    native_risk.configure(plan, self.baseline, with_state_policy=True, with_filing_identity=True,
                                          with_single_native_profile=profile, with_irmaa_history=history)
                self.assertFalse(plan.cells)


def context_drivers(cells: dict[str, object]) -> list[object]:
    """Read the ordered worksheet context labels, excluding section headings."""
    return [value for address, value in cells.items() if address.startswith('BA') and int(address[2:]) >= 5]
