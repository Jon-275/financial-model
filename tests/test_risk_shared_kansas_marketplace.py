"""Reconcile both fiscal branches inside one guarded ordered workbook."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from kansas_native_acceptance import references
from oregon_native_acceptance import compare_receipt, model, read_source
from state_catalog import KANSAS_MARKETPLACE_TRIAL_SCHEMA, ORDERED_PREVIEW_MARKET_DISABLED
import test_risk_kansas_standard_stresses as stresses
import test_risk_kansas_variable_cpi as kansas
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_shared_kansas_catalog import kansas_inputs
import test_risk_shared_oregon_marketplace as oregon
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_read import Workbook


OPTION = '--test-ordered-five-state-marketplace-trials'


@skipUnless(oregon.SOFFICE, 'LibreOffice Calc is required to compare the fiscal branches')
class SharedKansasMarketplaceTests(TestCase):
    def test_oregon_and_kansas_keep_their_own_facts(self) -> None:
        """Use a Marketplace cutoff and a variable paired path in the same release candidate family."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            workbook = build(root / 'build', OPTION)
            tax, divisors = references()
            kb = {'Inputs': kansas_inputs(kansas.JOINT), 'State Details': {'D17': 'Yes', 'D18': kansas.JOINT['D149']},
                  'Asset_Allocation': kansas.ALLOCATION, 'Risk_Settings': kansas.SETUP, 'Risk_Trials': {'B3': 1003}}
            active_oregon = oregon.fixture('Single')
            dormant_kansas = {'D17': 'Not confirmed', 'D18': -5}
            active_oregon['State Details'].update(dormant_kansas)
            florida = oregon.fixture('Single')
            florida['Inputs']['D136'] = 'FL'
            florida['State Details'] = dormant_kansas | {'D6': 9, 'D8': 'Bad coverage'}
            cases = {'kansas': kb, 'incoherent-index': kb, 'oregon': active_oregon, 'florida': florida}
            corrupted = root / 'corrupted-index.xlsx'
            edit_state_cell(workbook, corrupted, 'J8', value='1.5', sheet='Market_Paths')
            with ThreadPoolExecutor(max_workers=2) as executor:
                work = {name: executor.submit(calculate, corrupted if name == 'incoherent-index' else workbook,
                                              root, name, edits, compact=False) for name, edits in cases.items()}
                saved = {name: result.result() for name, result in work.items()}

            for name, path in saved.items():
                with self.subTest(name=name), Workbook(path) as book:
                    self.assertEqual(book['Risk_Data']['Z2'].value, KANSAS_MARKETPLACE_TRIAL_SCHEMA)
                    self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                    if name == 'incoherent-index':
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertEqual(book['Trial_Projection']['H7'].value, 1.5)
                        self.assertIsNone(book['Trial_Projection']['AT7'].value)
                        self.assertIsNone(book['Trial_Cash_Flow']['N7'].value)
                        continue
                    self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                    if name == 'kansas':
                        self.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
                        kansas.KansasVariableCpiTests().check_trial(
                            book, stresses.KansasStressTests(), tax, divisors, kansas.JOINT, 1003, kansas.SETUP)
                    elif name == 'oregon':
                        facts = read_source(path.read_bytes(), marketplace=True, with_kansas=True)
                        self.assertEqual(compare_receipt(book, facts.binary, facts, complete=False), 8_190)
                        oregon.SharedOregonMarketplaceTests().verify_trial(
                            book, model(facts, None), age=64, inflation=.04)
                    else:
                        self.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
                        self.assertEqual(book['Trial_Projection']['AT6'].value, 0)
