"""Verify the bound two-year ledger and workbook-level freshness."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import oregon_combined_credit_bound as bound
from oregon_combined_credit_path import QUOTE, SETTLEMENT
from oregon_combined_credit_settlement import SHEET as FIRST
import test_risk_oregon_combined_ordered_intake as intake
from test_risk_oregon_combined_ordered_intake import JOINT, SINGLE, SOFFICE, Workbook, build, calculate, prepare_xlsx


@skipUnless(SOFFICE, 'LibreOffice verifies the bound Oregon ledger')
class BoundCreditTests(TestCase):
    """Exercise the real ordered workbook instead of constructing a receipt in the test."""

    def test_refresh_and_invalidate(self) -> None:
        """Both years reconcile after a refresh and stay blank after scoped edits."""
        checker = intake.OregonOrderedCombinedIntakeTests()
        checker.setUpClass()
        with TemporaryDirectory(prefix='oregon-credit-bound-') as folder:
            root = Path(folder)
            source = build(root / 'build', '--test-ordered-state-catalog-combined-credit-bound')
            qualified = {}
            for sample in (SINGLE, JOINT):
                ordered = root / f'{sample.filing}-entered.xlsx'
                destination = root / f'{sample.filing}-bound.xlsx'
                prepare_xlsx(source, ordered, sample.source_edits())
                bound.refresh(ordered, destination)
                qualified[sample.filing] = destination
                with self.assertRaisesRegex(ValueError, 'new .xlsx'):
                    bound.refresh(ordered, ordered)
            cases = (
                ('single', 'Single', {}, SINGLE),
                ('joint', 'Joint', {'Inputs': {'D37': 1}}, JOINT),
                ('spending', 'Single', {'Inputs': {'E37': 19_001}}, None),
                ('owner', 'Joint', {'Inputs': {'E97': 1}}, None),
                ('year', 'Single', {'State Details': {'A8': 2027}}, None),
                ('coverage', 'Joint', {'State Details': {'E9': 0}}, None),
                ('selection', 'Single', {'Inputs': {'B4': 1}}, None),
                ('mapped', 'Single', {QUOTE: {'B28': 1}}, None),
            )

            def verify(case: tuple) -> str:
                """Check a disposable edit with real calculation and all visible financial outputs."""
                name, profile, overrides, expected = case
                seed = qualified[profile]
                saved = calculate(seed, root, name, overrides)
                with Workbook(saved) as work:
                    if expected is not None:
                        self.assertEqual(work[bound.SHEET]['B2'].value, 'Current')
                        checker.reconcile(work, expected)
                    else:
                        self.assertEqual(work[bound.SHEET]['B2'].value, bound.STALE)
                        for ledger in (FIRST, SETTLEMENT):
                            self.assertEqual(work[ledger]['B5'].value, bound.STALE)
                            for row in (13, 14, 17, 21, 22, 23, 32, 35):
                                self.assertIn(work[ledger][f'B{row}'].value, ('', None))
                return name

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(len(list(pool.map(verify, cases))), len(cases))

            edited = root / 'edited-cash.xlsx'
            rejected = root / 'rejected.xlsx'
            prepare_xlsx(qualified['Single'], edited, {'Inputs': {'E51': 99}})
            with self.assertRaisesRegex(ValueError, 'at cost'):
                bound.refresh(edited, rejected)
            self.assertFalse(rejected.exists())
