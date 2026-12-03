"""Reconcile the workbook's first required withdrawal from the actual prior close."""

from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from missouri_later_cash_workbook import _names, author_missouri_later_cash
from missouri_later_ira import MissouriLaterCashYear
from risk_engine.missouri_exact_cash import CashAmount, _DOLLAR_UNIT
from test_risk_missouri_2033_joint import _SOURCES
from test_risk_missouri_later_ira import prepare_later_path
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')


def verify_later_cash(path: Path, expected: tuple[MissouriLaterCashYear, ...], *, withheld_after: int = 2069) -> None:
    """Check required withdrawal, owner balances and refusal in each cached year."""
    with Workbook(path) as workbook:
        if scan_errors(workbook):
            raise ValueError('The saved Missouri worksheet contains formula errors.')
        for row in expected:
            year = row.rates.year
            inputs, taxes, draw, cash = _names(year)
            accepted = year <= withheld_after
            reported = workbook[cash]['B2'].value, workbook[draw]['Z3'].value
            if reported != (('Ready', True) if accepted else ('Withheld', False)):
                raise ValueError(f'The Missouri {year} cash evidence has the wrong verification result: {reported}.')
            if not accepted:
                if workbook[cash]['B45'].value not in (None, ''):
                    raise ValueError(f'The Missouri {year} refusal retained a closing owner balance.')
                continue
            price = row.taxable_settlement
            owner = row.distribution.owner_number - 1
            opening, closing = (int(ledger.owners[owner].balance.scaleb(2)) for ledger in (row.opening, row.closing))
            selected = 0 if price is None else price.settlement.funding.owner_draw_cents[owner]
            comparisons = (
                (workbook[inputs][f'{"BC"[owner]}31'].value, opening),
                (workbook[inputs]['B36'].value, row.distribution.minimum_draw_cents),
                (workbook[cash]['B15'].value, selected),
                (workbook[cash]['B45'].value, closing),
                (workbook[taxes]['B72'].value, 0),
            )
            if any(actual != expected for actual, expected in comparisons):
                raise ValueError(f'The Missouri {year} saved required draw or owner balance changed: {comparisons}.')
            for index, amount in (
                (11, row.opening.cash), (16, row.opening.tax_payable), (17, row.opening.bills_payable),
                (40, row.closing.cash), (43, row.closing.tax_payable), (44, row.closing.bills_payable),
            ):
                reference = CashAmount.from_dollars(amount.quantize(_DOLLAR_UNIT))
                actual = workbook[cash][f'B{index}'].value, workbook[cash][f'C{index}'].value
                if actual != (reference.cents, reference.remainder):
                    raise ValueError(f'The Missouri {year} split cash differs in row {index}: {actual}.')


@skipUnless(SOFFICE and _SOURCES, 'Use Calc and the reviewed fictional Missouri source and donor')
class MissouriLaterCashWorkbookTests(TestCase):
    def test_retirement_width_carries_depleted_liabilities_through_age_105(self) -> None:
        """Reconcile the split grid past the former worksheet width after IRA depletion."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, case, prefix, rows = prepare_later_path(root)
            raw = root / 'missouri-retirement-cash.xlsx'
            expected = author_missouri_later_cash(source, case, prefix, rows, raw)
            self.assertIsNone(expected[-1].taxable_settlement)
            self.assertGreater(expected[-1].closing.bills_payable, 75_000)
            saved = recalculate(raw, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(saved, expected)

    def test_first_required_withdrawal_and_stale_prior_balance(self) -> None:
        """Check six new connected years, then withhold the first edited year and dependents."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, case, prefix, rows = prepare_later_path(root)
            raw = root / 'missouri-later-ira.xlsx'
            expected = author_missouri_later_cash(source, case, prefix, rows[:6], raw)
            saved = recalculate(raw, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(saved, expected)
            edited = root / 'missouri-later-ira-edited.xlsx'
            write_values(raw, edited, {_names(2037)[0]: {'B24': 0}})
            saved = recalculate(edited, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(saved, expected, withheld_after=2036)
            first = next(row for row in expected if row.distribution.minimum_draw_cents)
            self.assertEqual(first.rates.year, 2038)
            inputs, taxes, _, _ = _names(first.rates.year)
            for sheet, address, edit in (
                (inputs, 'B36', lambda _: first.distribution.minimum_draw_cents),
                (taxes, 'A48', lambda value: value + '+0'),
            ):
                with self.subTest(sheet=sheet, address=address):
                    tampered = root / f'missouri-later-ira-{address}.xlsx'
                    book = load_workbook(raw)
                    try:
                        book[sheet][address] = edit(book[sheet][address].value)
                        book.save(tampered)
                    finally:
                        book.close()
                    saved = recalculate(tampered, root / 'saved', root / 'profile', SOFFICE, 90)
                    verify_later_cash(saved, expected, withheld_after=first.rates.year - 1)
