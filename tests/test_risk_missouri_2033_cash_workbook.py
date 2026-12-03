"""Reconcile linked Missouri cash sheets against the independent typed ledger."""

from dataclasses import replace
from decimal import Decimal
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

import input_order
from missouri_2032_cash_workbook import CASE as PRIOR_INPUTS, CASH as PRIOR_CASH, SEARCH as PRIOR_SEARCH
from missouri_2033_cash_workbook import CASE, CASH, SEARCH, TAX, author_missouri_2033_cash
from missouri_2033_joint import settle_missouri_2033_joint
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriAnnualSettlement
from risk_engine.missouri_exact_cash import CashAmount
import test_risk_missouri_2033_joint as fixtures
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


_SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')


@skipUnless(_SOFFICE and fixtures._SOURCES, 'Use Calc and the approved fictional Missouri source')
class MissouriLinkedCashWorkbookTests(TestCase):
    def check_cash(
        self, book: Workbook, sheet: str, annual: MissouriAnnualSettlement, close: MissouriAnnualOpening,
    ) -> None:
        """Reconcile the selected owner, current tax, cash flows and unpaid liabilities."""
        paid = book[sheet]
        self.assertEqual(paid['B2'].value, 'Ready')
        owner = annual.funding.first_owner - 1
        self.assertEqual(paid['B15'].value, annual.funding.owner_draw_cents[owner])
        self.assertEqual(paid['B18'].value, annual.bills_due_cents)
        self.assertEqual(paid['B45'].value, int(close.owners[owner].balance.scaleb(2)))
        for row, amount in (
            (11, annual.opening.cash), (16, annual.opening.tax_payable), (17, annual.opening.bills_payable),
            (31, annual.funding.quote.cash_tax_due), (32, annual.prior_tax_paid), (33, annual.current_tax_paid),
            (34, annual.prior_bills_paid), (35, annual.current_bills_paid), (40, close.cash),
            (43, close.tax_payable), (44, close.bills_payable),
        ):
            expected = CashAmount.from_dollars(amount.quantize(Decimal('0.00000000001')))
            self.assertEqual((paid[f'B{row}'].value, paid[f'C{row}'].value),
                             (expected.cents, expected.remainder), (sheet, row))

    def test_linked_close_reprices_both_taxes_and_refuses_an_edited_prior_year(self) -> None:
        """Calculate both linked years and withhold when the 2032 evidence changes."""
        fixture = fixtures.Missouri2033JointTests()
        fixture.setUpClass()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'approved-taxable-ira.xlsx'
            write_values(fixture.source, source, {'Plan Inputs': {input_order.ENTRIES['E26']: 250_000}})
            args = fixture.checked(source, living32='10000', living33='50000')
            proof = settle_missouri_2033_joint(*args)
            workbook = root / 'cash-proof.xlsx'
            author_missouri_2033_cash(source, proof, args[1]._tables, workbook)
            with Workbook(workbook) as authored:
                self.assertIn('B45', authored[CASE]['C31'].formula or '')
                self.assertIn('B40', authored[CASH]['B11'].formula or '')
                self.assertIn('B43', authored[CASH]['B16'].formula or '')
                self.assertIn('B44', authored[CASH]['B17'].formula or '')
            saved = recalculate(workbook, root / 'saved', root / 'profile', str(_SOFFICE), 90)
            with Workbook(saved) as book:
                self.assertFalse(scan_errors(book))
                self.assertEqual(book[PRIOR_SEARCH]['Z3'].value, True)
                self.assertEqual(book[SEARCH]['Z3'].value, True)
                self.assertEqual(book[CASE]['B35'].value, proof.required_distribution_year)
                self.assertEqual(book[CASE]['B36'].value, 0)
                self.assertEqual(book[TAX]['B72'].value, 0)
                self.assertEqual(book[CASE]['C31'].value, int(proof.annual.opening.owners[1].balance.scaleb(2)))
                self.check_cash(book, PRIOR_CASH, proof.prefix.annual, proof.prefix.annual.next_opening)
                self.check_cash(book, CASH, proof.annual, proof.closing.closing)
                self.assertGreater(proof.annual.funding.quote.federal.federal_ordinary, 0)
                self.assertGreater(proof.annual.funding.quote.missouri.tax.total_tax, 0)

            edited = root / 'edited.xlsx'
            with self.assertRaisesRegex(ValueError, 'original source'):
                author_missouri_2033_cash(fixture.source, proof, args[1]._tables, edited)
            tables = args[1]._tables
            altered_tables = replace(tables, _cells=tables._cells | {'B6': -1})
            with self.assertRaisesRegex(ValueError, 'original source federal tax tables'):
                author_missouri_2033_cash(source, proof, altered_tables, edited)
            book = load_workbook(workbook)
            try:
                book[PRIOR_INPUTS]['B24'] = 0
                book.save(edited)
            finally:
                book.close()
            saved = recalculate(edited, root / 'saved', root / 'profile', str(_SOFFICE), 90)
            with Workbook(saved) as book:
                self.assertFalse(scan_errors(book))
                self.assertEqual(book[PRIOR_CASH]['B2'].value, 'Withheld')
                self.assertEqual(book[CASH]['B2'].value, 'Withheld')
                self.assertIsNone(book[CASH]['B45'].value)
