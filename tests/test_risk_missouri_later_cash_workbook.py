"""Reconcile the workbook's first required withdrawal from the actual prior close."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from missouri_later_cash_workbook import _names, author_missouri_later_cash, author_missouri_later_single_cash
from missouri_later_ira import MissouriLaterCashYear
from risk_engine.missouri_exact_cash import CashAmount, _DOLLAR_UNIT
from test_risk_missouri_2033_joint import _SOURCES
from test_risk_missouri_later_ira import prepare_later_path
import test_risk_missouri_later_single as single_fixture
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


@skipUnless(SOFFICE, 'Use Calc for the reviewed Missouri Single worksheet')
class MissouriLaterSingleCashWorkbookTests(TestCase):
    def test_dated_payments_and_owner_cash_reconcile_through_first_required_draw(self) -> None:
        """Recalculate the selected owner's funded years and refuse a changed linked budget."""
        self.addCleanup(single_fixture.MissouriLaterSingleTests.doClassCleanups)
        single_fixture.MissouriLaterSingleTests.setUpClass()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source_fixture = (Path(single_fixture._DONORS) / 'single-source.xlsx' if single_fixture._DONORS
                              else single_fixture.MissouriLaterSingleTests.generated_source)
            source, case, observed, years = single_fixture.prepare_single_path(root, source_fixture)
            raw = root / 'single-cash.xlsx'
            expected = author_missouri_later_single_cash(
                source, case, observed, years[:8], raw, baseline_inflation=Fraction(0),
            )
            saved = recalculate(raw, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(saved, expected)
            first = next(year for year in expected if year.distribution.minimum_draw_cents)
            self.assertEqual(first.distribution.minimum_draw_cents, 367_157)
            with Workbook(saved) as book:
                for row in expected:
                    inputs, _, _, _ = _names(row.rates.year)
                    self.assertTrue(all(book[inputs][cell].value is None for cell in ('C10', 'C31', 'C32', 'C40')))
            altered = root / 'edited-single-cash.xlsx'
            input_sheet, _, _, _ = _names(2037)
            write_values(raw, altered, {input_sheet: {'B24': 350_001}})
            refused = recalculate(altered, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(refused, expected, withheld_after=2036)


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

    def test_price_link_carries_ten_percent_inflation_through_age_105(self) -> None:
        """Reconcile the complete dated path and require the independently rounded cent."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, case, prefix, future = prepare_later_path(root)
            years = tuple(replace(row, rates=replace(row.rates, inflation=Decimal('.1'))) for row in future)
            years = (replace(years[0], living_budget=Decimal('2000.05')), *years[1:])
            raw = root / 'missouri-ten-percent.xlsx'
            expected = author_missouri_later_cash(source, case, prefix, years, raw)
            saved = recalculate(raw, root / 'saved', root / 'profile', SOFFICE, 90)
            verify_later_cash(saved, expected)
            self.assertEqual(expected[-1].closing.owners[0].age, 105)
            first_year = expected[0].rates.year
            inputs, _, _, cash = _names(first_year)
            medical = sum(person.cash_cost.dollars for person in years[0].medical)
            cents = 220_006 + int(medical.scaleb(2))
            with Workbook(saved) as workbook:
                self.assertEqual(workbook[cash]['B18'].value, cents)
                original_price = workbook[inputs]['B28'].value

            short = root / 'missouri-price-guards.xlsx'
            author_missouri_later_cash(source, case, prefix, years[:2], short)
            for address, edit in (
                ('B28', lambda formula: formula + '+0'),
                ('B34', lambda _: 0.11),
                ('B20', lambda formula: formula + '-0.01'),
                ('F24', lambda cents: f'={cents}'),
                ('F25', lambda cents: cents + 1),
            ):
                with self.subTest(address=address):
                    tampered = root / f'missouri-inflation-edited-{address}.xlsx'
                    book = load_workbook(short)
                    try:
                        book[inputs][address] = edit(book[inputs][address].value)
                        book.save(tampered)
                    finally:
                        book.close()
                    saved = recalculate(tampered, root / 'saved', root / 'profile', SOFFICE, 90)
                    verify_later_cash(saved, expected[:2], withheld_after=first_year - 1)
                    with Workbook(saved) as workbook:
                        if address == 'B28':
                            self.assertEqual(workbook[inputs]['B28'].value, original_price)
                        if address == 'B20':
                            self.assertEqual(workbook[cash]['B18'].value, cents - 1)
                        if address == 'F24':
                            self.assertEqual(workbook[cash]['B18'].value, cents)
                        if address == 'F25':
                            self.assertEqual(workbook[cash]['B18'].value, cents + 1)

    def test_price_rounding_uses_the_exact_cent_below_a_half_cent(self) -> None:
        """Exercise a twelve-decimal rate that places a real long-horizon bill near a half cent."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, case, prefix, future = prepare_later_path(root)
            years = tuple(replace(row, rates=replace(row.rates, inflation=Decimal('.1'))) for row in future)
            last = replace(years[-1], rates=replace(years[-1].rates, inflation=Decimal('.099999960395')),
                           living_budget=Decimal('2005.77'))
            raw = root / 'missouri-inflation-boundary.xlsx'
            expected = author_missouri_later_cash(source, case, prefix, (*years[:-1], last), raw)
            living_cents = last.living_budget * expected[-1].price_index * 100
            self.assertGreater(living_cents, Decimal('6200372.49999999'))
            self.assertLess(living_cents, Decimal('6200372.5'))
            medical = sum(person.cash_cost.dollars for person in last.medical)
            verified_cents = 6_200_372 + int(medical.scaleb(2))
            saved = recalculate(raw, root / 'saved', root / 'profile', SOFFICE, 90)
            year = expected[-1].rates.year
            inputs, _, _, cash = _names(year)
            with Workbook(saved) as workbook:
                self.assertEqual(workbook[inputs]['F24'].value, 6_200_372)
                self.assertEqual(workbook[cash]['B18'].value, verified_cents)
            verify_later_cash(saved, expected)

    def test_linked_owner_and_required_draw_are_live_formula_inputs(self) -> None:
        """Inspect the selected worksheet using the actual retained fictional source."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, case, prefix, rows = prepare_later_path(root)
            raw = root / 'missouri-live-bounds.xlsx'
            expected = author_missouri_later_cash(source, case, prefix, rows[:6], raw)
            first_rmd = next(row for row in expected if row.distribution.minimum_draw_cents)
            inputs, _, draw, _ = _names(first_rmd.rates.year)
            with Workbook(raw) as authored:
                self.assertIn('Missouri 2037 Cash', authored[inputs]['C31'].formula or '')
                self.assertEqual(authored[inputs]['C32'].formula, 'MIN(C31,$B$39)')
                self.assertEqual(authored[inputs]['B39'].value, 6_000_000)
                self.assertIn('QUOTIENT(C31*10+B37-1,B37)', authored[inputs]['B36'].formula or '')
                self.assertEqual(authored[draw]['J6'].formula, f"'{inputs}'!B36")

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
            inputs, taxes, draw, _ = _names(first.rates.year)
            for index, (sheet, address, edit) in enumerate((
                (inputs, 'B36', lambda _: first.distribution.minimum_draw_cents),
                (taxes, 'A48', lambda value: value + '+0'),
                (draw, 'U11', lambda _: '=AB11'),
                (draw, 'U11', lambda value: value + '+0'),
                (draw, 'U69', lambda _: 300_000),
            )):
                with self.subTest(sheet=sheet, address=address, case=index):
                    tampered = root / f'missouri-later-ira-{index}-{address}.xlsx'
                    book = load_workbook(raw)
                    try:
                        book[sheet][address] = edit(book[sheet][address].value)
                        book.save(tampered)
                    finally:
                        book.close()
                    saved = recalculate(tampered, root / 'saved', root / 'profile', SOFFICE, 90)
                    verify_later_cash(saved, expected, withheld_after=first.rates.year - 1)
