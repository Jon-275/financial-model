"""Verify exact withdrawal selection when Missouri obligations exceed one worksheet integer."""

from pathlib import Path
from os import environ
from shutil import which
from dataclasses import replace
from decimal import Decimal
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from author_model import author
from missouri_exact_cash_workbook import cash_payment_cells
from missouri_ordered_intervals import _ordered_interval_pricing, interval_search_cells
from missouri_worksheet import _FIRST_CANDIDATE_ROW, _calculation_cells
from risk_engine.missouri_annual import (
    MissouriAnnualOpening, MissouriAnnualSettlement, MissouriOpeningOwner, settle_missouri_2027_annual,
)
from risk_engine.missouri_exact_cash import CashAmount, FINE_PER_CENT
from test_risk_missouri_2027_funding import Missouri2027FundingTests
from test_risk_missouri_worksheet import MissouriWorksheetTests
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors


SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')


class MissouriSplitIntervalTests(TestCase):
    def test_live_minimum_rebinds_each_certified_interval_and_refuses_wrong_mode(self) -> None:
        """Keep endpoints above the linked floor and preserve the authored certificate."""
        spans = ((0, 0), (1, 6), (7, 10))
        cells, anchors = interval_search_cells(
            'Case', 'Tax', spans, age65_review=True, split_obligations=True, minimum_cents="'Case'!B36",
        )
        first = _FIRST_CANDIDATE_ROW
        self.assertEqual(anchors[f'AB{first}'], 0)
        self.assertEqual(anchors[f'V{first + 2}'], 10)
        self.assertEqual(cells['J6'], "='Case'!B36")
        self.assertIn("_xlfn.ISFORMULA(J6),ISNUMBER(J6),J6='Case'!B36", cells['B3'])
        self.assertIn('MAX($J$6,AB', cells[f'U{first}'])
        self.assertIn('SUMPRODUCT', cells['Z4'])
        with self.assertRaisesRegex(ValueError, 'exact split-cash'):
            interval_search_cells('Case', 'Tax', spans, minimum_cents="'Case'!B36")

    def fixture(self, style: str) -> dict[str, object]:
        """Drive the ordinary interval formulas with independently authorized tax candidates."""
        cells, _ = interval_search_cells('Case', 'Tax', ((0, 0), (1, 6), (7, 10)),
                                         split_obligations=True)
        cells.update({'B6': 10, 'H6': 26_893_897, 'H7': 0, 'I6': 26_893_901, 'I7': 1})
        # Rows are candidate endpoints and the generated binary search. The
        # flat one-unit liability uses a reviewed synthetic quote schedule.
        for row in range(_FIRST_CANDIDATE_ROW, max(int(key[1:]) for key in cells if key.startswith('U'))):
            cells[f'E{row}'] = f'=A{row}'
            cells[f'R{row}'] = 0
        if style in ('best', 'tie'):
            cells.update({'H6': 0, 'I7': 0})
            first = _FIRST_CANDIDATE_ROW
            cells[f'R{first+1}'] = 0
            cells[f'R{first+2}'] = 4_000_000_000 + int(style == 'best')
        if style == 'invalid':
            cells['I7'] = 1_000_000_000
        if style == 'missing quote':
            cells[f'R{_FIRST_CANDIDATE_ROW + 2}'] = 'Unavailable'
        return cells

    def author_fixture(self, original: Path) -> None:
        """Link the selected candidate to the existing prior/current payment formulas."""
        cells = {'Case': {'B5': 'Single', 'B7': 1}, 'Tax': {'B2': 'Ready'}}
        cells.update({name: self.fixture(name) for name in ('funded', 'best', 'tie', 'invalid', 'missing quote')})
        cells['payments'] = cash_payment_cells() | {
            'B2': '=IF(funded!Z3,"Ready","Withheld")',
            'B11': '=funded!H6', 'C11': '=funded!H7', 'B12': 0, 'C12': 0, 'B13': 10,
            'B15': '=funded!B4', 'C15': 0,
            'B16': 50, 'C16': 1, 'B17': 100, 'C17': 0, 'B18': 26_893_751, 'C18': 0,
            'B19': 0, 'C19': 0, 'B20': 0, 'C20': 0, 'B21': 0, 'C21': 0,
        }
        author({'order': list(cells), 'cells': cells}, original)

    def author_fiscal_fixture(self, original: Path) -> MissouriAnnualSettlement:
        """Feed actual Missouri tax brackets and live candidate taxes into the split cash search."""
        factory = Missouri2027FundingTests
        factory.setUpClass()
        prior_tax, prior_bills, current_bills = (Decimal(value) for value in ('20.00000000001', '500.00000000002', '100000'))
        owner = factory.owner(0, opening=60_000, accessible=60_000)
        owner = replace(owner, income=replace(owner.income, age=62))
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal(60_000)),),
            tax_payable=prior_tax, bills_payable=prior_bills,
        )
        expected = settle_missouri_2027_annual(
            factory.brackets, factory.tables, opening, factory.income(0), (owner,),
            first_owner=1, bills_due_cents=int(current_bills * 100),
        )
        spans = _ordered_interval_pricing(factory.brackets, factory.tables, expected, 6_000_000).spans
        search, _ = interval_search_cells('Case', 'Tax', spans, age65_review=True, split_obligations=True)
        obligations = CashAmount.from_dollars(prior_tax + prior_bills + current_bills)
        search.update({'H6': 0, 'H7': 0, 'I6': obligations.cents, 'I7': obligations.remainder})
        # The shared tax calculator remains in its guarded income and draw
        # domain. The split input sheet owns the wider payable amounts.
        case = MissouriWorksheetTests().case_values({'B12': 60_000, 'B13': 60_000})
        tax = _calculation_cells(factory.brackets, automatic=True, case_sheet='Case', search_sheet='Search')
        tax['B72'] = 0
        payments = cash_payment_cells() | {
            'B2': '=IF(Search!Z3,"Ready","Withheld")', 'B11': '=Search!H6', 'C11': '=Search!H7',
            'B12': 0, 'C12': 0, 'B13': 6_000_000, 'B15': '=Search!B4', 'C15': 0,
            'B16': 2000, 'C16': 1, 'B17': 50000, 'C17': 2, 'B18': 10_000_000, 'C18': 0,
            'B19': f'=INT(Search!J4/{FINE_PER_CENT})', 'C19': f'=MOD(Search!J4,{FINE_PER_CENT})',
            'B20': 0, 'C20': 0, 'B21': 0, 'C21': 0,
        }
        sheets = {'Case': case, 'Tax': tax, 'Search': search, 'payments': payments}
        author({'order': list(sheets), 'cells': sheets}, original)
        return expected

    def check_fiscal_save(self, result: Path, expected: MissouriAnnualSettlement) -> None:
        """Reconcile the selected tax, payment order, unpaid bills and owner balance."""
        with Workbook(result) as book:
            scan_errors(book)
            self.assertEqual(book['Search']['B4'].value, expected.funding.owner_draw_cents[0])
            self.assertEqual(book['payments']['B41'].value, int(expected.next_opening.owners[0].balance * 100))
            for row, money in enumerate((expected.prior_tax_paid, expected.current_tax_paid,
                                         expected.prior_bills_paid, expected.current_bills_paid), 32):
                amount = CashAmount.from_dollars(money)
                self.assertEqual((book['payments'][f'B{row}'].value, book['payments'][f'C{row}'].value),
                                 (amount.cents, amount.remainder))
            for row, money in ((40, expected.next_opening.cash), (43, expected.next_opening.tax_payable),
                               (44, expected.next_opening.bills_payable)):
                amount = CashAmount.from_dollars(money)
                self.assertEqual((book['payments'][f'B{row}'].value, book['payments'][f'C{row}'].value),
                                 (amount.cents, amount.remainder))

    def check_saved(self, result: Path) -> None:
        """Match saved selection, guard and payouts across Calc and desktop Excel."""
        with Workbook(result) as book:
            scan_errors(book)
            self.assertEqual((book['funded']['B3'].value, book['funded']['B4'].value), ('Ready', 5))
            self.assertEqual((book['best']['B3'].value, book['best']['B4'].value), ('Ready', 6))
            self.assertEqual((book['tie']['B3'].value, book['tie']['B4'].value), ('Ready', 6))
            self.assertNotEqual(book['invalid']['B3'].value, 'Ready')
            self.assertIsNone(book['invalid']['B4'].value)
            self.assertIsNone(book['missing quote']['B4'].value)
            paid = book['payments']
            def pair(row: int) -> tuple[int, int]:
                """Read each stored component separately."""
                return paid[f'B{row}'].value, paid[f'C{row}'].value
            self.assertEqual(tuple(pair(row) for row in range(32, 36)), ((50, 1), (0, 0), (100, 0), (26_893_751, 0)))
            self.assertEqual((pair(40), pair(43), pair(44)), ((0, 999_999_999), (0, 0), (0, 0)))
            self.assertEqual(paid['B41'].value, 5)
            self.assertIs(paid['B42'].value, True)

    def test_split_search_is_opt_in(self) -> None:
        """Keep the existing narrow calculation and reserve the new margin field."""
        narrow, _ = interval_search_cells('Case', 'Tax', ((0, 10),))
        self.assertNotIn('X9', narrow)
        wide = self.fixture('funded')
        first = _FIRST_CANDIDATE_ROW
        self.assertIn(f'R{first}', wide[f'S{first}'])
        self.assertIn(f'R{first}', wide[f'X{first}'])
        self.assertNotIn('$75,000', wide['B3'])

    @skipUnless(SOFFICE, 'Calc is needed to verify the exact split candidate calculations')
    def test_large_money_first_funded_and_earliest_best_survive_recalculation(self) -> None:
        """Retain one fine unit while bisecting and ranking the candidate endpoints."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / 'split.xlsx'
            self.author_fixture(original)
            destination = root / 'saved'
            destination.mkdir()
            result = recalculate(original, destination, root / 'profile', str(SOFFICE), 360)
            self.check_saved(result)

    @skipUnless(SOFFICE, 'Calc is needed to reconcile the live Missouri tax and payment formulas')
    def test_fiscal_quote_remains_live_when_total_due_is_wider_than_one_integer(self) -> None:
        """Reprice an actual selected draw, fund taxes first and retain wider unpaid bills."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / 'fiscal.xlsx'
            expected = self.author_fiscal_fixture(original)
            destination = root / 'saved'
            destination.mkdir()
            result = recalculate(original, destination, root / 'profile', str(SOFFICE), 360)
            self.check_fiscal_save(result, expected)

    @skipUnless(SOFFICE, 'Calc is needed to recalculate the final candidate guard')
    def test_unpriced_final_candidate_withholds_draw_and_tax(self) -> None:
        """A valid search alone cannot publish when its selected draw cannot be quoted."""
        search, _ = interval_search_cells('Case', 'Tax', ((0, 10),), age65_review=True, split_obligations=True)
        selected = max(int(address[1:]) for address in search if address.startswith('R') and address[1:].isdigit())
        search.update({'H6': 0, 'H7': 0, 'I6': 10, 'I7': 0, 'B6': 10})
        for row in range(_FIRST_CANDIDATE_ROW, selected):
            if f'R{row}' in search:
                search.update({f'R{row}': 0, f'E{row}': f'=A{row}'})
        search[f'R{selected}'] = 'Unavailable'
        cells = {'Case': {'B5': 'Single', 'B7': 1}, 'Tax': {'B2': 'Ready'}, 'Search': search}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / 'missing-selected-quote.xlsx'
            author({'order': list(cells), 'cells': cells}, original)
            destination = root / 'saved'
            destination.mkdir()
            result = recalculate(original, destination, root / 'profile', str(SOFFICE), 30)
            with Workbook(result) as book:
                scan_errors(book)
                sheet = book['Search']
                self.assertIs(sheet['Z4'].value, True)
                self.assertIs(sheet['Z3'].value, False)
                for address in ('B4', 'J4', 'K4', 'L4'):
                    self.assertIn(sheet[address].value, (None, ''))
