"""Verify the same private source for live Oregon cash and selected Kansas trials."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from model_plan import _arguments
from package_macro import package_macro
from state_catalog import ORDERED_PREVIEW_MARKET_DISABLED, ORDERED_SHARED_CASH_SETTLEMENT_EDITOR, ORDERED_SHARED_CASH_SETTLEMENT_SCHEMA
import test_risk_oregon_live_medicare_2029 as medicare
import test_risk_oregon_live_trial as oregon_trial
import test_risk_shared_kansas_invested_stresses as kansas
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-kansas-cash-settlement'


class SharedCashKansasSettlementTests(TestCase):
    def test_distinct_macro_free_mode(self) -> None:
        """Keep the previous Oregon and Kansas compiler options distinct."""
        arguments = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(arguments.test_ordered_oregon_kansas_cash_settlement)
        self.assertFalse(arguments.test_ordered_five_state_invested_native)
        for other in (medicare.OPTION, oregon_trial.OPTION, '--test-ordered-five-state-invested-native'):
            with self.subTest(compiler=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments((OPTION, other, 'template.xlsx', 'plan.json'))

    @skipUnless(SOFFICE, 'LibreOffice verifies the complete shared workbook')
    def test_cash_and_selected_trials_settle_independently(self) -> None:
        """Check both Oregon horizons, their admission rules, and both Kansas filing profiles."""
        with TemporaryDirectory(prefix='shared-cash-kansas-') as directory:
            root = Path(directory)
            source = build(root / 'build', OPTION)
            with ZipFile(source) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with Workbook(source) as book:
                self.assertEqual(book['Inputs']['J1'].value, ORDERED_SHARED_CASH_SETTLEMENT_EDITOR)
                self.assertEqual(book['Risk_Data']['Z2'].value, ORDERED_SHARED_CASH_SETTLEMENT_SCHEMA)
                self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                self.assertIsNone(book['Risk_Data']['Z6'].value)
                self.assertIsNone(book['Risk_Data']['Z8'].value)
            for mode, expected in (({}, 'ordered input layout'), ({'state_filing_preflight': True}, 'macro-free'),
                                   ({'ordered_five_state_invested_preflight': True}, 'matching private shared native')):
                with self.subTest(packager=mode), self.assertRaisesRegex(ValueError, expected):
                    package_macro(source, root / 'refused.xlsm', **mode)
            self.assertFalse((root / 'refused.xlsm').exists())

            base, aged = medicare.medicare_case(18_000, 35_000)
            unconfirmed = base | {'State Details': base['State Details'] | {'E27': 0}}
            selected, younger = oregon_trial.entered(oregon_trial.oregon.JOINT, 30_500, 2001)
            inputs = {name: kansas.CASES[name] for name in ('single-2201', 'joint-2201')}
            edits = {name: kansas.trial.fixture(facts, code, kansas.SETTINGS) for name, (facts, code) in inputs.items()}
            edits.update(medicare=base, medicare_unconfirmed=unconfirmed, oregon_trial=selected)
            tables, costs = kansas.oracle()
            with ThreadPoolExecutor(max_workers=3) as pool:
                files = {name: pool.submit(calculate, source, root, name, values, compact=False)
                         for name, values in edits.items()}
                for name, pending in files.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        scan_errors(book)
                        if name in inputs:
                            facts, code = inputs[name]
                            final = 5 + facts['D53'] - facts['D8']
                            self.assertIs(book['Trial_Projection'][f'CP{final}'].value, True)
                            self.assertIs(book['Kansas_Market_Receipt']['B5'].value, True)
                            self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                            self.assertIsNone(book['Oregon Trial Detail']['A6'].value)
                            path = kansas.stress_path(facts, code, kansas.SETTINGS)
                            closing = kansas.annual.check_settlement(self, book, tables, facts, path=path,
                                                                     stress=costs._replace(code=code))
                            self.assertAlmostEqual(book['Risk_Trials']['H7'].value, closing[-1], delta=.011)
                        elif name == 'oregon_trial':
                            oregon_trial.SharedOregonLiveTrialTests().reconcile(book, younger, 2001)
                        elif name == 'medicare':
                            for (tab, cell), expected in medicare.expected_2029(aged, 18_000).items():
                                actual = book[tab][cell].value
                                if isinstance(expected, str):
                                    self.assertEqual(actual, expected, f'{tab}!{cell}')
                                else:
                                    self.assertAlmostEqual(actual, expected, places=6, msg=f'{tab}!{cell}')
                            self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        else:
                            self.assertIsNone(book['Projection']['AV8'].value)
                            self.assertEqual(book['Risk_Trials']['C7'].value, 0)
