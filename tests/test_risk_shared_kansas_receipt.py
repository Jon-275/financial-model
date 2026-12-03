"""Check the active-state receipt guard and the exact Kansas source cells."""

from concurrent.futures import ThreadPoolExecutor
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import kansas_market_receipt as receipt
from state_catalog import KANSAS_RECEIPT_SCHEMA, ORDERED_PREVIEW_MARKET_DISABLED
from test_risk_kansas_market_receipt import receipt_fields
import test_risk_kansas_variable_cpi as kansas
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_shared_kansas_catalog import kansas_inputs
import test_risk_shared_oregon_marketplace as oregon
from xlsx_read import Workbook


OPTION = '--test-ordered-five-state-receipt-preflight'


@skipUnless(oregon.SOFFICE, 'LibreOffice Calc is required for the shared fiscal receipt')
class SharedKansasReceiptTests(TestCase):
    def test_active_receipt_verifies_cash_and_dormant_receipt_stays_blank(self) -> None:
        """Use live Kansas policy figures and preserve a separate Oregon receipt."""
        with TemporaryDirectory() as area:
            root = Path(area)
            source = build(root/'compiled', OPTION)
            kansas_facts = {
                'Inputs': kansas_inputs(kansas.JOINT),
                'State Details': {'D17': 'Yes', 'D18': kansas.JOINT['D149']},
                'Asset_Allocation': kansas.ALLOCATION,
                'Risk_Settings': kansas.SETUP,
                'Risk_Trials': {'B3': 1003},
            }
            bad_policy = {receipt.SHEET: {'Q9': -1}}
            cases = {
                'kansas': kansas_facts,
                'kansas-altered-policy': kansas_facts | bad_policy,
                'oregon-dormant-kansas': oregon.fixture('Single') | bad_policy,
            }
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {name: pool.submit(calculate, source, root, name, facts, compact=False)
                        for name, facts in cases.items()}
                saved = {name: result.result() for name, result in jobs.items()}

            for name, path in saved.items():
                with self.subTest(name=name), Workbook(path) as book:
                    self.assertEqual(book['Risk_Data']['Z2'].value, KANSAS_RECEIPT_SCHEMA)
                    self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                    facts = book[receipt.SHEET]
                    self.assertEqual(facts['H1'].value, receipt.SHARED_RECEIPT)
                    if name == 'kansas':
                        self.assertEqual(tuple(facts[f'B{row}'].value for row in (3,4,5,6)),
                                         (True, True, True, 'missing'))
                        self.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                        self.assertEqual(facts['E17'].value, 2027)
                        self.assertEqual(facts['G18'].value, 'tNominal forecast')
                    elif name == 'kansas-altered-policy':
                        self.assertEqual(tuple(facts[f'B{row}'].value for row in (3,4,5,6)),
                                         (False, False, False, 'invalid'))
                        self.assertIn('Restore the Kansas published tax figures', book['Inputs']['B129'].value)
                        self.assertEqual(book['Inputs']['B70'].value, 0)
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                    else:
                        self.assertEqual(tuple(facts[f'B{row}'].value for row in (3,4,5,6)),
                                         (False, False, False, 'inactive'))
                        self.assertIsNone(facts['E9'].value)
                        self.assertIsNone(facts['E17'].value)
                        self.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'missing')
                        self.assertEqual(book['Risk_Trials']['C7'].value, 1)

            names = loads((source.parent / 'plan.json').read_text(encoding='utf-8'))['native_names'][receipt.SHEET]
            self.assertEqual(names['KansasLiveReceipt'], '$E$9:$H$122')
            self.assertEqual(names['KansasSavedReceipt'], '$J$9:$M$122')
            with Workbook(saved['kansas']) as baseline:
                previous = {receipt.SHEET: receipt_fields(baseline, names)}
                original_tax = baseline['Projection']['AT6'].value
            changed = kansas_facts | {'State Details': {'D17': 'Yes', 'D18': kansas.JOINT['D149'] + 250}}
            variants = [('same-facts', kansas_facts, 'matching'), ('changed-exemption', changed, 'stale')]
            for name, address, value in (('spouse-age', 'D9', 92), ('total-pension', 'D52', 29_000),
                                         ('pension-start', 'D87', 97), ('pension-end', 'D88', 100)):
                inputs = {**kansas_facts['Inputs'], address: value}
                variants.append((name, kansas_facts | {'Inputs': inputs}, 'stale'))
            with ThreadPoolExecutor(max_workers=2) as pool:
                copies = [pool.submit(calculate, source, root, name, values | previous, compact=False)
                          for name, values, _ in variants]
                for (name, _, status), result in zip(variants, copies, strict=True):
                    with self.subTest(name=name), Workbook(result.result()) as book:
                        facts = book[receipt.SHEET]
                        self.assertEqual(tuple(facts[f'B{row}'].value for row in (3, 4, 5, 6, 7)),
                                         (True, True, True, status, status == 'matching'))
                        self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                        self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                        self.assertNotEqual(book['Risk_Data']['Z1'].value, 'current')
                        if name == 'changed-exemption':
                            self.assertLess(book['Projection']['AT6'].value, original_tax)
