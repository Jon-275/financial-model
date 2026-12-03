"""Verify live ordered Oregon spending against independent annual pricing."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import oregon_combined_credit_bound as bound
from oregon_combined_credit_path import SETTLEMENT
from oregon_combined_credit_settlement import SHEET as FIRST
import test_risk_oregon_combined_ordered_intake as fixtures
from test_risk_oregon_combined_ordered_intake import JOINT, SINGLE, SOFFICE, Workbook, build, calculate, prepare_xlsx


@skipUnless(SOFFICE, 'LibreOffice verifies ordered Oregon live spending')
class OregonLiveSpendingTests(TestCase):
    """Use real physical editor changes and the existing independent cash engine."""

    def test_live_spending_and_refusals(self) -> None:
        """The unrefreshed edit reprices both years only if the exact domain is satisfied."""
        checker = fixtures.OregonOrderedCombinedIntakeTests()
        checker.setUpClass()
        with TemporaryDirectory(prefix='oregon-credit-live-') as temporary:
            root = Path(temporary)
            source = build(root / 'build', '--test-ordered-state-catalog-combined-credit-live-spending')
            seeds = {}
            for name, sample in (('single', SINGLE), ('joint', JOINT), ('projected', JOINT)):
                entered, prepared = (root / f'{name}-{stage}.xlsx' for stage in ('input', 'prepared'))
                edits = sample.source_edits()
                if name == 'projected':
                    edits['Inputs']['E14'] = .025
                prepare_xlsx(source, entered, edits)
                bound.refresh(entered, prepared)
                seeds[name] = prepared
            cases = (
                ('single-live', 'single', {'Inputs': {'E37': 19_007}}, replace(SINGLE, yearly=(
                    (21_210, 31_539.07, 12_240, 12_240, 0),
                    (21_422.1, 32_008.4837, 12_484.8, 12_484.8, 0),
                )), 'Current'),
                ('joint-live', 'joint', {'Inputs': {'E37': 30_489}}, replace(JOINT, yearly=(
                    (31_310, 43_033.89, 10_200, 11_628, 0),
                    (31_623.1, 43_586.6289, 12_484.8, 13_525.2, 1),
                )), 'Current'),
                ('fractional', 'single', {'Inputs': {'E37': 19_000.25}}, None, bound.INVALID_SPENDING),
                ('second-year-precision', 'projected', {'Inputs': {'E37': 30_501}}, None, bound.INVALID_SPENDING),
                ('spending-cap', 'single', {'Inputs': {'E37': 10_000_000}}, None, bound.INVALID_SPENDING),
                ('changed-ownership', 'joint', {'Inputs': {'E37': 30_489, 'E97': 1}}, None, bound.STALE),
            )

            def verify(case: tuple) -> str:
                """Recalculate without a refresh and inspect both visible financial ledgers."""
                name, seed, changes, sample, status = case
                saved = calculate(seeds[seed], root, name, changes)
                with Workbook(saved) as work:
                    self.assertEqual(work[bound.SHEET]['B2'].value, status, name)
                    if sample is not None:
                        checker.reconcile(work, sample)
                    else:
                        for ledger in (FIRST, SETTLEMENT):
                            self.assertEqual(work[ledger]['B5'].value, status, name)
                            for row in (13, 14, 17, 21, 22, 23, 32, 35):
                                self.assertIn(work[ledger][f'B{row}'].value, ('', None), f'{name} {row}')
                return name

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(verify, cases)), [case[0] for case in cases])
